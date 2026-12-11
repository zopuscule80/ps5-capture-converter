"""PS5 Capture Converter 2.1 — Python standard library only."""
import json, os, queue, re, shutil, subprocess, sys, threading
from pathlib import Path
from fractions import Fraction
from concurrent.futures import ThreadPoolExecutor, as_completed
import math, time, uuid
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from hardware import encoder_args, decode_args, detect, attempts, LEVELS
from i18n import tr, set_language, mode_labels, quality_labels, gpu_labels

ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
BG='#17191e'; PANEL='#242a33'; FG='#e9edf4'; BLUE='#0055b8'
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def executable(name):
    suffix = '.exe' if os.name == 'nt' else ''
    for folder in (ROOT, ROOT/'bin', ROOT/'ffmpeg'/'bin', Path(os.environ.get('LOCALAPPDATA',''))/'Microsoft'/'WinGet'/'Links'):
        p = folder/(name+suffix)
        if p.is_file(): return str(p)
    return shutil.which(name)


def probe(path, ffprobe):
    p = subprocess.run([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(path)], capture_output=True, encoding='utf-8', errors='replace', creationflags=FLAGS, timeout=60)
    if p.returncode: raise RuntimeError(p.stderr.strip() or tr('FFprobe failed.'))
    data = json.loads(p.stdout)
    v = next((s for s in data['streams'] if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic')), None)
    if not v: raise RuntimeError(tr('No video stream.'))
    a = [s for s in data['streams'] if s['codec_type']=='audio']
    duration = float(data.get('format',{}).get('duration') or v.get('duration') or 0)
    return v, a, duration


def properties(v):
    pix = v.get('pix_fmt','')
    raw = str(v.get('bits_per_raw_sample',''))
    m = re.search(r'(?:p|gray|gbrp)(10|12|14|16)(?:le|be)?$', pix)
    depth = int(raw) if raw.isdigit() and int(raw)>0 else int(m.group(1)) if m else 10 if pix.startswith(('p010','p210')) else 8
    transfer = v.get('color_transfer','unknown')
    hdr = transfer in ('smpte2084','arib-std-b67')
    return depth, hdr, transfer


def rate(v):
    for k in ('avg_frame_rate','r_frame_rate'):
        try:
            x = Fraction(v.get(k,'0/0'))
            if x>0: return f'{float(x):.3f} fps ({x})'
        except (ValueError, ZeroDivisionError): pass
    return tr('Unknown frame rate')


def color_args(v):
    args=[]
    for key, option in [('color_primaries','-color_primaries'),('color_transfer','-color_trc'),('color_space','-colorspace'),('color_range','-color_range')]:
        val=v.get(key)
        if val and val not in ('unknown','unspecified','reserved'): args += [option,val]
    return args


def command(ffmpeg, src, dst, v, audio, mode, gpu, quality, cfr, clip=None, hw=False, preset="p6"):
    depth,hdr,_=properties(v)
    high = hdr or depth>8
    if mode in ('copy','audio') and v.get('codec_name')!='vp9':
        raise ValueError(tr('Remux requires VP9. Choose Compact or ProRes.'))
    if mode=='copy' and any(a.get('codec_name')!='opus' for a in audio):
        raise ValueError(tr('Full remux expects Opus. Choose AAC mode.'))
    if mode in ('compact','lt','prores') and depth>10:
        raise ValueError(tr('Source >10 bits: choose remux to avoid reducing bit depth.'))
    args=[ffmpeg,'-hide_banner','-nostdin','-loglevel','warning','-progress','pipe:1','-nostats','-y']
    if clip: args += ['-ss',f'{clip[0]:.6f}']
    backend = 'nvidia' if gpu is True else 'cpu' if gpu is False else gpu
    if mode=='compact': args += decode_args(backend,hw)
    args += ['-i',str(src),'-map',f"0:{v['index']}",'-map','0:a?','-map_metadata','0','-map_chapters','-1','-sn','-dn']
    if clip: args += ['-t',f'{clip[1]-clip[0]:.6f}']
    if mode in ('copy','audio'):
        args+=['-c:v','copy','-tag:v','vp09']
    elif mode=='compact':
        args+=encoder_args(backend,high,quality,preset,hw)
        if high: args+=['-tag:v','hvc1']
        args+=color_args(v)
    elif mode in ('lt','prores'):
        args+=['-c:v','prores_ks','-profile:v','1' if mode=='lt' else '2','-pix_fmt','yuv422p10le','-vendor','apl0']+color_args(v)
        if v.get('color_range')=='pc': args+=['-vf','scale=in_range=full:out_range=limited','-color_range','tv']
    if mode not in ('copy','audio'):
        args+=['-r','60000/1001','-fps_mode','cfr'] if cfr else ['-fps_mode','passthrough']
    if mode=='copy': args+=['-c:a','copy']
    elif mode in ('lt','prores'): args+=['-c:a','pcm_s24le']
    else: args+=['-c:a','aac','-b:a','320k']
    if mode not in ('lt','prores'): args+=['-movflags','+faststart']
    else: args+=['-movflags','+write_colr']
    return args+[str(dst)]


def verify(v,a,out_v,out_a,mode):
    warnings=[]
    for k in ('width','height','color_primaries','color_transfer','color_space','color_range'):
        if v.get(k) not in (None,'unknown','unspecified') and v.get(k)!=out_v.get(k):
            warnings.append(f'{k}: {v.get(k)} → {out_v.get(k)}')
    if properties(out_v)[0]<properties(v)[0]: warnings.append(tr('Video bit depth reduced.'))
    if len(a)!=len(out_a): warnings.append(tr('Audio stream count changed.'))
    if mode in ('copy','audio') and v['codec_name']!=out_v['codec_name']: warnings.append(tr('Video codec changed!'))
    if mode=='copy' and [s['codec_name'] for s in a]!=[s['codec_name'] for s in out_a]: warnings.append(tr('Audio codec changed!'))
    for k in ('Mastering display metadata','Content light level metadata'):
        before=[s for s in v.get('side_data_list',[]) if s.get('side_data_type')==k]
        after=[s for s in out_v.get('side_data_list',[]) if s.get('side_data_type')==k]
        if before and before!=after: warnings.append(f'{tr("Metadata")} {k}: {tr("check in editing software")}')
    return warnings


class Tooltip:
    def __init__(self,widget,text):
        self.widget=widget; self.text=text; self.win=None; self.pending=None
        widget.bind('<Enter>',self.schedule); widget.bind('<Leave>',self.hide); widget.bind('<Button-1>',self.show); widget.bind('<Destroy>',self.hide)
    def schedule(self,event=None): self.pending=self.widget.after(350,self.show)
    def show(self,event=None):
        if self.win: return
        self.win=tk.Toplevel(self.widget); self.win.wm_overrideredirect(True)
        self.win.wm_geometry(f'+{self.widget.winfo_rootx()+18}+{self.widget.winfo_rooty()+20}')
        tk.Label(self.win,text=self.text,bg='#303949',fg=FG,wraplength=420,justify='left',padx=12,pady=9).pack()
    def hide(self,event=None):
        if self.pending:
            try: self.widget.after_cancel(self.pending)
            except tk.TclError: pass
            self.pending=None
        if self.win: self.win.destroy(); self.win=None

class App(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('PS5 Capture Converter 2.1'); self.geometry('1080x870'); self.minsize(890,740)
        self.configure(bg=BG); self.protocol('WM_DELETE_WINDOW',self.close)
        self.events=queue.Queue(); self.cancel=threading.Event(); self.running=False; self.processes=set(); self.lock=threading.Lock(); self.files=[]; self.clips={}; self.reserved=set(); self.detected={}; self.led_state='idle'
        self.pref_path=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.config')/'PS5CaptureConverter'/'settings.json'
        try: prefs=json.loads(self.pref_path.read_text(encoding='utf-8'))
        except (OSError,ValueError): prefs={}
        self.language=tk.StringVar(value=prefs.get('language','en') if prefs.get('language') in ('en','fr') else 'en'); set_language(self.language.get())
        self.mode=tk.StringVar(value=next(k for k,v in mode_labels().items() if v=='compact')); self.gpu=tk.StringVar(value=next(iter(gpu_labels()))); self.cfr=tk.BooleanVar(value=False); self.quality=tk.StringVar(value='16'); self.dest=tk.StringVar(); self.status=tk.StringVar(value=tr('Ready. Add WebM captures.')); self.progress=tk.DoubleVar(); self.parallel=tk.StringVar(value='2'); self.hw=tk.BooleanVar(value=True); self.preset=tk.StringVar(value='p6'); self.quality_level=tk.StringVar(value=next(k for k,v in quality_labels().items() if v=='high')); self.hw_status=tk.StringVar(value=tr('Hardware detection pending…'))
        self.build(); self.after(100,self.poll); self.after(40,self.pulse); self.scan_hardware()

    t=staticmethod(tr)
    def scan_hardware(self):
        ff=executable('ffmpeg')
        if ff:
            def run(): self.send('hardware',detect(ff,FLAGS))
            threading.Thread(target=run,daemon=True).start()
        else: self.hw_status.set(tr('FFmpeg missing'))

    def hardware_text(self):
        if not self.detected: return tr('Hardware detection pending…') if executable('ffmpeg') else tr('FFmpeg missing')
        parts=[]
        for b in ('nvidia','intel','amd'):
            depths=[tr('8-bit') for _ in [0] if self.detected.get((b,False))]+[tr('10-bit') for _ in [0] if self.detected.get((b,True))]
            if depths: parts.append(b.upper()+': '+', '.join(depths))
        return '  •  '.join(parts) or tr('No compatible hardware encoder detected; CPU remains available.')

    def switch_language(self,event=None):
        if self.running: return
        new='fr' if self.lang_picker.current()==1 else 'en'
        if new==self.language.get(): return
        selected=[mode_labels()[self.mode.get()],gpu_labels()[self.gpu.get()],quality_labels()[self.quality_level.get()]]
        oldlog=self.log.get('1.0','end-1c'); rows={str(p):self.tree.set(str(p),'state') for p in self.files}; old_pending=tr('Pending'); old_status=self.status.get(); old_ready=tr('Ready. Add WebM captures.')
        self.language.set(new); set_language(new)
        self.mode.set(next(k for k,v in mode_labels().items() if v==selected[0])); self.gpu.set(next(k for k,v in gpu_labels().items() if v==selected[1])); self.quality_level.set(next(k for k,v in quality_labels().items() if v==selected[2])); self.status.set(tr('Ready. Add WebM captures.') if old_status==old_ready else old_status); self.hw_status.set(self.hardware_text())
        try:
            self.pref_path.parent.mkdir(parents=True,exist_ok=True); self.pref_path.write_text(json.dumps({'language':new}),encoding='utf-8')
        except OSError: pass
        self.panel.destroy(); self.build()
        for p in self.files: self.tree.insert('', 'end',iid=str(p),values=(p.name,tr('Pending') if rows[str(p)]==old_pending else rows[str(p)]))
        if oldlog: self.append(oldlog)

    def draw_flag(self):
        # Draw simple original flag icons; Windows Tk does not reliably render emoji flags.
        for y in range(16):
            for x in range(24):
                if self.language.get()=='fr': c=('#0055a4','#ffffff','#ef4135')[min(2,x//8)]
                else:
                    d=min(abs(y-x*15/23),abs(y-(15-x*15/23)))
                    c='#15366d'
                    if d<2 or abs(x-11.5)<3 or abs(y-7.5)<3: c='#ffffff'
                    if d<.65 or abs(x-11.5)<1.5 or abs(y-7.5)<1.5: c='#ce233c'
                self.flag.put(c,(x,y))

    def pulse(self):
        color={'idle':(255,255,255),'working':(255,143,32),'done':(33,130,255)}[self.led_state]
        level=.1+.9*(.5+.5*math.cos(time.monotonic()*2*math.pi/3.2))
        base=(23,25,30); rgb=tuple(round(a+(b-a)*level) for a,b in zip(base,color)); self.led.configure(bg='#%02x%02x%02x'%rgb)
        self.after(40,self.pulse)

    def info_label(self,parent,text,helptext):
        row=ttk.Frame(parent); row.pack(fill='x',pady=(4,0)); ttk.Label(row,text=tr(text),font=('Segoe UI',10,'bold')).pack(side='left')
        w=ttk.Label(row,text='ⓘ',foreground='#8db9ff',cursor='hand2'); w.pack(side='left',padx=7); Tooltip(w,tr(helptext)); return row

    def build(self):
        st=ttk.Style(self); st.theme_use('clam'); st.configure('.',font=('Segoe UI',10),background=BG,foreground=FG); st.configure('TFrame',background=BG); st.configure('TLabel',background=BG,foreground=FG); st.configure('TCheckbutton',background=BG,foreground=FG); st.map('TCheckbutton',background=[('active',PANEL)],foreground=[('disabled','#828995')]); st.configure('TButton',padding=(9,6),background='#164a87',foreground=FG,borderwidth=0); st.map('TButton',background=[('active','#286fc0'),('disabled','#252a32')],foreground=[('disabled','#838995')]); st.configure('Treeview',rowheight=29,background=PANEL,fieldbackground=PANEL,foreground=FG,borderwidth=0); st.map('Treeview',background=[('selected','#204b8e')]); st.configure('Treeview.Heading',font=('Segoe UI',10,'bold'),background='#2d3542',foreground=FG); st.configure('Accent.TButton',background=BLUE,foreground='white',font=('Segoe UI',10,'bold')); st.map('Accent.TButton',background=[('active','#2879df'),('disabled','#263950')]); st.configure('TProgressbar',background=BLUE,troughcolor=PANEL); st.configure('TCombobox',fieldbackground=PANEL,background='#2d3542',foreground=FG,arrowcolor=FG); st.map('TCombobox',fieldbackground=[('readonly',PANEL),('disabled','#22262c')],foreground=[('readonly',FG),('disabled','#838995')]); st.configure('TEntry',fieldbackground=PANEL,foreground=FG); self.option_add('*TCombobox*Listbox.background',PANEL); self.option_add('*TCombobox*Listbox.foreground',FG); self.option_add('*TCombobox*Listbox.selectBackground',BLUE)
        f=ttk.Frame(self,padding=18); f.pack(fill='both',expand=True); self.panel=f
        header=ttk.Frame(f); header.pack(fill='x'); ttk.Label(header,text='PS5  /  CAPTURE CONVERTER',font=('Segoe UI',21,'bold')).pack(side='left'); self.lang_picker=ttk.Combobox(header,values=['English','Français'],width=12,state='readonly'); self.lang_picker.current(1 if self.language.get()=='fr' else 0); self.lang_picker.pack(side='right'); self.lang_picker.bind('<<ComboboxSelected>>',self.switch_language); self.flag=tk.PhotoImage(width=24,height=16); self.draw_flag(); ttk.Label(header,image=self.flag).pack(side='right',padx=6)
        self.led=tk.Frame(f,bg='white',height=4); self.led.pack(fill='x',pady=(6,8)); ttk.Label(f,text=tr('WebM to editing formats • HDR / SDR • GPU acceleration')+'  •  v2.1',foreground='#a9b5c5').pack(anchor='w',pady=(0,12))
        bar=ttk.Frame(f); bar.pack(fill='x'); self.controls=[]
        for text,fn in [('Add files',self.add),('Add folder',self.folder),('Remove selected',self.remove),('Clear list',self.clear),('Trim clips',self.edit)]:
            b=ttk.Button(bar,text=tr(text),command=fn); b.pack(side='left',padx=(0,6)); self.controls.append(b)
        tf=ttk.Frame(f); tf.pack(fill='both',expand=True,pady=8)
        self.tree=ttk.Treeview(tf,columns=('name','state'),show='headings',selectmode='extended',height=5); self.tree.heading('name',text=tr('Source file')); self.tree.heading('state',text=tr('Status')); self.tree.column('name',width=510); self.tree.column('state',width=280); self.tree.pack(side='left',fill='both',expand=True); sc=ttk.Scrollbar(tf,command=self.tree.yview); sc.pack(side='right',fill='y'); self.tree.configure(yscrollcommand=sc.set)
        self.info_label(f,'Output profile','Remux is fastest and avoids video loss, but check import support in Resolve. Compact uses H.264/HEVC for Premiere and Resolve. ProRes is intraframe, easier to edit, but uses more disk space.')
        self.combo=ttk.Combobox(f,textvariable=self.mode,values=list(mode_labels()),state='readonly'); self.combo.pack(fill='x',pady=(3,5)); self.combo.bind('<<ComboboxSelected>>',lambda _:self.update_mode())
        self.hint=ttk.Label(f,text='',wraplength=900,foreground='#aacbff'); self.hint.pack(anchor='w',pady=4)
        self.compact_panel=ttk.Frame(f); self.compact_panel.pack(fill='x')
        self.info_label(self.compact_panel,'Compression quality','Maximum minimizes compression loss; High is recommended for editing; Balanced trades quality for size; Compact reduces size; Custom exposes encoder settings. Sizes vary by content.')
        self.levelbox=ttk.Combobox(self.compact_panel,textvariable=self.quality_level,values=list(quality_labels()),state='readonly'); self.levelbox.pack(fill='x',pady=3); self.levelbox.bind('<<ComboboxSelected>>',lambda _:self.update_mode())
        self.info_label(self.compact_panel,'Hardware acceleration','Auto tests available encoders. NVIDIA NVENC, Intel QSV, AMD AMF. If hardware fails, the CPU takes over. HDR must remain 10-bit. AMD and Intel need real-world validation.')
        self.gpu_box=ttk.Combobox(self.compact_panel,textvariable=self.gpu,values=list(gpu_labels()),state='readonly'); self.gpu_box.pack(fill='x',pady=3); self.gpu_box.bind('<<ComboboxSelected>>',lambda _:self.update_mode())
        ttk.Label(self.compact_panel,textvariable=self.hw_status,foreground='#a9b5c5',wraplength=900).pack(anchor='w')
        self.hw_box=ttk.Checkbutton(self.compact_panel,text=tr('Automatic hardware decoding'),variable=self.hw); self.hw_box.pack(anchor='w')
        self.custom_panel=ttk.Frame(self.compact_panel); self.custom_panel.pack(fill='x'); self.info_label(self.custom_panel,'Speed / efficiency','P1 = fastest, P7 = best compression efficiency. Mapped to the selected encoder; not identical across vendors.'); self.pbox=ttk.Combobox(self.custom_panel,textvariable=self.preset,values=['p'+str(x) for x in range(1,8)],state='readonly'); self.pbox.pack(fill='x'); self.info_label(self.custom_panel,'Quality value','Lower values generally preserve more detail and increase file size. NVENC uses CQ, QSV global quality, AMF CQP and CPU CRF. Values are not directly comparable.'); self.qbox=ttk.Combobox(self.custom_panel,textvariable=self.quality,values=[str(x) for x in range(10,36)],state='readonly'); self.qbox.pack(fill='x')
        self.general=ttk.Frame(f); self.general.pack(fill='x',pady=5); self.cfr_box=ttk.Checkbutton(self.general,text=tr('Force 59.94 fps CFR'),variable=self.cfr); self.cfr_box.pack(side='left'); ttk.Label(self.general,text=tr('Parallel conversions')).pack(side='left',padx=(15,3)); i=ttk.Label(self.general,text='ⓘ',foreground='#8db9ff'); i.pack(side='left',padx=3); Tooltip(i,tr('Multiple jobs may improve total throughput. Start with two; high values may exhaust GPU resources.')); self.parbox=ttk.Combobox(self.general,textvariable=self.parallel,values=['1','2','3','4'],width=4,state='readonly'); self.parbox.pack(side='left')
        row=ttk.Frame(f); row.pack(fill='x',pady=5); ttk.Label(row,text=tr('Destination')).pack(side='left'); self.entry=ttk.Entry(row,textvariable=self.dest); self.entry.pack(side='left',fill='x',expand=True,padx=8); b=ttk.Button(row,text=tr('Browse'),command=self.choose_dest); b.pack(side='left'); self.controls += [b,self.entry]
        ttk.Label(f,text=tr('Empty destination = Converted folder beside each source. Originals are never modified.'),foreground='#a9b5c5',wraplength=900).pack(anchor='w')
        row=ttk.Frame(f); row.pack(fill='x',pady=8); self.start_btn=ttk.Button(row,text=tr('Start conversion'),style='Accent.TButton',command=self.start); self.start_btn.pack(side='left'); self.stop_btn=ttk.Button(row,text=tr('Cancel'),command=self.stop,state='disabled'); self.stop_btn.pack(side='left',padx=8); ttk.Button(row,text=tr('Open destination'),command=self.open_dest).pack(side='left'); ttk.Progressbar(row,variable=self.progress,maximum=100).pack(side='left',fill='x',expand=True,padx=10)
        ttk.Label(f,textvariable=self.status,wraplength=900).pack(anchor='w'); self.log=tk.Text(f,height=5,bg='#101318',fg='#d1d5db',font=('Consolas',9),wrap='word',state='disabled'); self.log.pack(fill='both',expand=True,pady=(5,0)); self.update_mode()

    def update_mode(self):
        m=mode_labels()[self.mode.get()]; hints={'copy':'Copy video and audio without recompression. Resolve compatibility depends on version and system.','audio':'Copy VP9 video; only audio is converted to AAC. For compatible Resolve versions.','compact':'H.264 for 8-bit SDR; HEVC Main10 for HDR or 10-bit sources. Premiere / Resolve; hardware decoding recommended.','prores':'ProRes 422 + PCM. Higher bitrate than LT; CPU encoding.','lt':'ProRes 422 LT + PCM. Easier timeline navigation, larger files; CPU encoding.'}; self.hint.config(text=tr(hints[m]))
        if m=='compact': self.compact_panel.pack(fill='x',before=self.general)
        else: self.compact_panel.pack_forget()
        custom=quality_labels()[self.quality_level.get()]=='custom'
        if custom: self.custom_panel.pack(fill='x')
        else: self.custom_panel.pack_forget()
        for w in (self.gpu_box,self.levelbox,self.qbox,self.pbox,self.parbox): w.config(state='disabled' if self.running else 'readonly')
        self.cfr_box.config(state='normal' if m not in ('copy','audio') and not self.running else 'disabled'); self.hw_box.config(state='normal' if gpu_labels()[self.gpu.get()]!='cpu' and not self.running else 'disabled'); self.lang_picker.config(state='disabled' if self.running else 'readonly')
    def edit(self):
        sel=self.tree.selection()
        if len(sel)!=1: return messagebox.showinfo(tr('Trim'),tr('Select exactly one source file.'))
        src=Path(sel[0]); ff,fp=executable('ffmpeg'),executable('ffprobe')
        if not ff or not fp: return messagebox.showerror('FFmpeg',tr('FFmpeg and FFprobe are required.'))
        try: v,a,d=probe(src,fp)
        except Exception as e: return messagebox.showerror(tr('Analysis'),str(e))
        if not math.isfinite(d) or d<=0: return messagebox.showerror(tr('Trim'),tr('Unknown duration.'))
        ClipEditor(self,src,d,ff,v)

    def add_paths(self,paths):
        for p in paths:
            p=Path(p).resolve()
            if p.is_file() and p.suffix.lower()=='.webm' and p not in self.files:
                self.files.append(p); self.tree.insert('', 'end',iid=str(p),values=(p.name,tr('Pending')))
    def add(self): self.add_paths(filedialog.askopenfilenames(filetypes=[('WebM','*.webm'),(tr('All files'),'*.*')]))
    def folder(self):
        d=filedialog.askdirectory()
        if d: self.add_paths(sorted(p for p in Path(d).iterdir() if p.suffix.lower()=='.webm'))
    def remove(self):
        for i in self.tree.selection(): self.files.remove(Path(i)); self.clips.pop(Path(i),None); self.tree.delete(i)
        if not self.files: self.led_state='idle'; self.progress.set(0); self.status.set(tr('Ready. Add WebM captures.'))
    def clear(self): self.files.clear(); self.clips.clear(); self.tree.delete(*self.tree.get_children()); self.led_state='idle'; self.progress.set(0); self.status.set(tr('Ready. Add WebM captures.'))
    def choose_dest(self):
        d=filedialog.askdirectory()
        if d: self.dest.set(d)
    def open_dest(self):
        d=Path(self.dest.get()) if self.dest.get().strip() else self.files[0].parent/'Converted' if self.files else None
        if d and d.is_dir():
            if os.name=='nt': os.startfile(str(d))
            else: subprocess.Popen(['xdg-open',str(d)])
        else: messagebox.showinfo('Destination',tr('The output directory does not exist yet.'))
    def append(self,s): self.log.config(state='normal'); self.log.insert('end',s+'\n'); self.log.see('end'); self.log.config(state='disabled')
    def start(self):
        if not self.files: return messagebox.showinfo(tr('Files'),tr('Add at least one WebM file.'))
        ff,fp=executable('ffmpeg'),executable('ffprobe')
        if not ff or not fp: return messagebox.showerror(tr('FFmpeg missing'),tr('Run Installer_FFmpeg.cmd, then restart the app. Or place ffmpeg.exe and ffprobe.exe in bin.'))
        mode=mode_labels()[self.mode.get()]
        if mode in ('copy','audio') and self.clips and not messagebox.askyesno(tr('Lossless trim'),tr('Remux can start at the previous keyframe. Start/end and duration may differ. Choose Compact or ProRes for precise boundaries. Continue?')): return
        self.running=True; self.led_state='working'; self.cancel.clear(); self.progress.set(0); self.start_btn.config(state='disabled'); self.stop_btn.config(state='normal'); self.combo.config(state='disabled'); self.update_mode()
        for w in self.controls: w.config(state='disabled')
        level=quality_labels()[self.quality_level.get()]; preset,quality=(self.preset.get(),int(self.quality.get())) if level=='custom' else LEVELS[level]
        settings=(list(self.files),dict(self.clips),self.dest.get().strip(),mode,gpu_labels()[self.gpu.get()],quality,self.cfr.get(),ff,fp,int(self.parallel.get()),self.hw.get(),preset)
        threading.Thread(target=self.worker,args=settings,daemon=True).start()
    def stop(self):
        self.cancel.set(); self.status.set(tr('Cancellation requested…'))
        with self.lock: processes=list(self.processes)
        for p in processes:
            if p.poll() is None:
                try: p.terminate()
                except OSError: pass
    def close(self):
        if self.running: messagebox.showinfo(tr('Processing'),tr('Cancel conversion and wait for it to stop before closing.')); return
        self.destroy()
    def send(self,*msg): self.events.put(msg)
    def poll(self):
        try:
            while True:
                kind,*args=self.events.get_nowait()
                if kind=='log': self.append(args[0])
                elif kind=='status': self.status.set(args[0])
                elif kind=='row': self.tree.set(args[0],'state',args[1])
                elif kind=='progress': self.progress.set(args[0])
                elif kind=='hardware': self.detected=args[0]; self.hw_status.set(self.hardware_text())
                elif kind=='done':
                    self.led_state='done' if args[1] else 'idle'; self.running=False; self.start_btn.config(state='normal'); self.stop_btn.config(state='disabled'); self.combo.config(state='readonly'); self.update_mode()
                    for w in self.controls: w.config(state='normal')
                    self.status.set(args[0])
        except queue.Empty: pass
        self.after(100,self.poll)
    def run_ff(self,cmd,duration,job,progress):
        self.send('log',subprocess.list2cmdline(cmd)); lines=[]
        p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=FLAGS)
        with self.lock: self.processes.add(p)
        try:
            if self.cancel.is_set(): p.terminate()
            for line in p.stdout:
                line=line.strip()
                if line.startswith('out_time_us='):
                    try:
                        t=float(line.split('=',1)[1])/1e6
                        if duration>0: progress(job,min(.99,max(0,t/duration)))
                    except ValueError: pass
                elif line.startswith('speed='): self.send('log',f'[{job+1}] {line}')
                elif not re.match(r'^(frame|fps|stream_.*|bitrate|total_size|out_time_ms|out_time|dup_frames|drop_frames|progress)=',line) and line: lines.append(line); self.send('log',line)
                if self.cancel.is_set() and p.poll() is None: p.terminate()
            return p.wait(), '\n'.join(lines[-8:])
        finally:
            with self.lock: self.processes.discard(p)

    def worker(self,paths,clips,dest,mode,gpu,quality,cfr,ff,fp,parallel,hw,preset):
        jobs=[(src,idx,clip) for src in paths for idx,clip in enumerate(clips.get(src) or [None],1)]
        states={src:[0,0,0,len(clips.get(src) or [None])] for src in paths}; fractions=[0.0]*len(jobs); self.reserved=set()
        guard=threading.Lock(); started=time.monotonic()
        def progress(i,value):
            with guard:
                fractions[i]=value; self.send('progress',100*sum(fractions)/len(jobs))
        def run(i,src,idx,clip):
            if self.cancel.is_set(): return 'cancel'
            temp=None; result='failed'
            self.send('row',str(src),tr('Processing…'))
            try:
                v,a,duration=probe(src,fp); depth,hdr,transfer=properties(v)
                if clip and not (0<=clip[0]<clip[1]<=duration+.05): raise ValueError(tr('Clip outside source duration.'))
                target=clip[1]-clip[0] if clip else duration
                if clip and mode in ('copy','audio'):
                    k=preceding_keyframe(src,fp,clip[0],v['index'])
                    if k is not None:
                        self.send('log',f'[{i+1}] {tr("Requested IN")} {timecode(clip[0])} → {tr("keyframe")} {timecode(k)}')
                        clip=(k,clip[1]); target=clip[1]-clip[0]
                    else: self.send('log',tr('Keyframe not found; remux may be approximate. Check output.'))
                self.send('log',f'[{i+1}] {src.name} | {depth} bits | {transfer} | {rate(v)} | {target:.3f}s')
                if transfer in ('unknown','unspecified',None) or v.get('color_primaries') in ('unknown','unspecified',None): self.send('log',tr('Source color metadata incomplete; no HDR transfer assumed.'))
                outdir=Path(dest) if dest else src.parent/'Converted'; outdir.mkdir(parents=True,exist_ok=True)
                ext='.mov' if mode in ('lt','prores') else '.mp4'; suffix={'copy':'_remux','audio':'_aac','compact':'_edit','lt':'_proresLT','prores':'_prores422'}[mode]
                base=src.stem+(f'_clip{idx:02d}' if clip else '')+suffix
                with guard:
                    dst=outdir/(base+ext); n=2
                    while dst.exists() or dst in self.reserved: dst=outdir/(base+f'_{n}'+ext); n+=1
                    self.reserved.add(dst)
                temp=outdir/(f'.ps5_{uuid.uuid4().hex}.partial'+ext)
                plans=attempts(gpu,mode,hw,hdr or depth>8,self.detected)
                for j,(g,h) in enumerate(plans):
                    if self.cancel.is_set(): return 'cancel'
                    self.send('log',f'[{i+1}] {tr("Fallback") if j else tr("Encoder")}: {g.upper()} / {"HW decode" if h else "CPU decode"}')
                    rc,err=self.run_ff(command(ff,src,temp,v,a,mode,g,quality,cfr,clip,h,preset),target,i,progress)
                    if rc==0:
                        candidate,_,_=probe(temp,fp)
                        if properties(candidate)[0]>=depth and (not hdr or (properties(candidate)[2]==transfer and all(v.get(k) in (None,'unknown','unspecified') or v.get(k)==candidate.get(k) for k in ('color_primaries','color_space')))): break
                        rc,err=1,tr('Output depth or HDR transfer mismatch')
                        self.send('log',err)
                if self.cancel.is_set(): return 'cancel'
                if rc: raise RuntimeError(err or f'FFmpeg : code {rc}')
                ov,oa,od=probe(temp,fp); warnings=verify(v,a,ov,oa,mode)
                if target and od and abs(target-od)>.25: warnings.append(f'{tr("Requested duration")} {target:.3f}s / {tr("output")} {od:.3f}s.')
                if clip and mode in ('copy','audio'): warnings.append(tr('Trimmed remux: approximate boundaries; check timing and sync.'))
                if self.cancel.is_set(): return 'cancel'
                if dst.exists(): raise RuntimeError(tr('Destination already exists.'))
                temp.rename(dst); self.send('log',f'{tr("Created")}: {dst} ({dst.stat().st_size/1048576:.1f} MiB)')
                for w in warnings: self.send('log',tr('Warning')+': '+w)
                result='warning' if warnings else 'ok'; return result
            except Exception as e:
                self.send('log',f'{tr("Error")} {src.name}: {e}'); return 'failed'
            finally:
                if temp and temp.exists():
                    try: temp.unlink()
                    except OSError: pass
        counts={'ok':0,'warning':0,'failed':0,'cancel':0}
        try:
            with ThreadPoolExecutor(max_workers=parallel) as pool:
                futures={pool.submit(run,i,*job):(i,job[0]) for i,job in enumerate(jobs)}
                for future in as_completed(futures):
                    i,src=futures[future]; result=future.result(); counts[result]+=1; progress(i,1)
                    st=states[src]; st[0]+=1; st[1]+=result=='failed'; st[2]+=result=='warning'
                    status=f'{st[0]}/{st[3]} {tr("processed")}'
                    if st[1]: status+=f' — {st[1]} {tr("failed")}'
                    if st[2]: status+=' — '+tr('check log')
                    if self.cancel.is_set(): status+=' — '+tr('cancelling')
                    self.send('row',str(src),status); self.send('status',f'{sum(counts.values())}/{len(jobs)} {tr("jobs processed")}')
        except Exception as e: self.send('log',f'{tr("Global error")}: {e}')
        success=not self.cancel.is_set() and counts['failed']==0 and counts['ok']+counts['warning']==len(jobs)
        status=tr('Cancelled') if self.cancel.is_set() else tr('Completed') if success else tr('Failed')
        self.send('done',f'{status} — {counts["ok"]+counts["warning"]} {tr("succeeded")}, {counts["failed"]} {tr("failed")}, {counts["cancel"]} {tr("cancelled")} — {time.monotonic()-started:.1f}s',success)


def preceding_keyframe(src,fp,start,video_index):
    # Matroska seek normally lands on a cue at or before the requested timestamp.
    # Read a short interval beyond the requested position, extending back if needed.
    for lookback in (0,10,60):
        begin=max(0,start-lookback)
        cmd=[fp,'-v','error','-select_streams',str(video_index),'-read_intervals',f'{begin:.6f}%{start+1:.6f}','-show_packets','-show_entries','packet=pts_time,flags','-of','json',str(src)]
        p=subprocess.run(cmd,capture_output=True,encoding='utf-8',errors='replace',creationflags=FLAGS,timeout=60)
        if p.returncode: continue
        keys=[]
        for pkt in json.loads(p.stdout).get('packets',[]):
            try:
                t=float(pkt['pts_time'])
                if 'K' in pkt.get('flags','') and 0<=t<=start+.000001: keys.append(t)
            except (KeyError,ValueError): pass
        if keys: return max(keys)
        if begin==0: break
    return None

def timecode(t):
    ms=max(0,round(t*1000)); h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); sec,ms=divmod(ms,1000)
    return f'{h:02d}:{m:02d}:{sec:02d}.{ms:03d}'

def parse_time(s):
    parts=s.strip().replace(',','.').split(':')
    if len(parts)>3 or any(not x for x in parts): raise ValueError(tr('Invalid timecode.'))
    vals=[float(x) for x in parts]
    if any(not math.isfinite(x) or x<0 for x in vals): raise ValueError(tr('Invalid timecode.'))
    return sum(x*60**i for i,x in enumerate(reversed(vals)))

class ClipEditor(tk.Toplevel):
    def __init__(self,app,src,duration,ff,v):
        super().__init__(app); self.app=app; self.src=src; self.duration=duration; self.ff=ff; self.v=v; self.items=list(app.clips.get(src,[])); self.title(tr('Trim — ')+src.name); self.geometry('850x760'); self.minsize(700,650); self.configure(bg=BG); self.transient(app); self.grab_set()
        self.position=tk.DoubleVar(value=0); self.start=tk.StringVar(value=timecode(0)); self.end=tk.StringVar(value=timecode(duration)); self.tc=tk.StringVar(value=timecode(0)); self.msg=tk.StringVar(value=tr('Still preview: move the slider. HDR preview is SDR and not color accurate.')); self.pending=None; self.preview_queue=queue.Queue(); self.preview_busy=False; self.request=None; self.player=None
        f=ttk.Frame(self,padding=14); f.pack(fill='both',expand=True)
        ttk.Label(f,text=src.name,font=('Segoe UI',13,'bold')).pack(anchor='w'); self.image_label=tk.Label(f,bg='black',fg='white',text=tr('Preview'),height=12); self.image_label.pack(fill='both',expand=True,pady=5)
        self.timeline=tk.Canvas(f,height=30,bg=PANEL,highlightthickness=0); self.timeline.pack(fill='x',pady=(4,0)); self.timeline.bind('<Configure>',lambda _:self.draw_timeline()); self.timeline.bind('<Button-1>',lambda e:self.seek(self.duration*e.x/max(1,self.timeline.winfo_width()))); self.timeline.bind('<B1-Motion>',lambda e:self.seek(self.duration*e.x/max(1,self.timeline.winfo_width()))); ttk.Scale(f,from_=0,to=duration,variable=self.position,command=self.changed).pack(fill='x'); row=ttk.Frame(f); row.pack(fill='x')
        ttk.Label(row,textvariable=self.tc).pack(side='left'); ttk.Label(row,text=' / '+timecode(duration)).pack(side='left')
        for label,delta in [('-5 s',-5),(tr('-1 frame'),-self.frame_step()),(tr('+1 frame'),self.frame_step()),('+5 s',5)]: ttk.Button(row,text=label,command=lambda d=delta:self.seek(self.position.get()+d)).pack(side='left',padx=3)
        row=ttk.Frame(f); row.pack(fill='x',pady=5)
        for label,var in [('IN',self.start),('OUT',self.end)]:
            ttk.Button(row,text=tr('Mark ')+label,command=lambda x=var:x.set(timecode(self.position.get()))).pack(side='left'); ttk.Entry(row,textvariable=var,width=16).pack(side='left',padx=5); ttk.Button(row,text=tr('Go'),command=lambda x=var:self.go(x)).pack(side='left',padx=(0,8))
        row=ttk.Frame(f); row.pack(fill='x'); ttk.Button(row,text=tr('Add clip'),command=self.add_clip).pack(side='left'); ttk.Button(row,text=tr('Replace selected'),command=self.replace_clip).pack(side='left',padx=5); ttk.Button(row,text=tr('Play IN → OUT (ffplay)'),command=self.play).pack(side='left'); ttk.Button(row,text=tr('Stop playback'),command=self.stop_play).pack(side='left',padx=5)
        self.list=tk.Listbox(f,height=5,bg=PANEL,fg='white',selectmode='extended',exportselection=False); self.list.pack(fill='x',pady=5); self.list.bind('<Double-Button-1>',self.load_clip); self.refresh()
        ttk.Label(f,textvariable=self.msg,wraplength=790).pack(anchor='w'); row=ttk.Frame(f); row.pack(fill='x',pady=5); ttk.Button(row,text=tr('Remove clip(s)'),command=self.remove_clip).pack(side='left'); ttk.Button(row,text=tr('Whole file'),command=self.full).pack(side='left',padx=4); ttk.Button(row,text=tr('Cancel'),command=self.close).pack(side='right'); ttk.Button(row,text=tr('Apply clips to queue'),style='Accent.TButton',command=self.save).pack(side='right',padx=6)
        self.protocol('WM_DELETE_WINDOW',self.close); self.bind('<KeyPress>',self.keyboard); self.changed(); self.preview_timer=self.after(80,self.poll_preview)
    def keyboard(self,event):
        if isinstance(event.widget,(ttk.Entry,tk.Entry)): return
        k=event.keysym.lower()
        if k=='i': self.start.set(timecode(self.position.get()))
        elif k=='o': self.end.set(timecode(self.position.get()))
        elif k=='left': self.seek(self.position.get()-self.frame_step())
        elif k=='right': self.seek(self.position.get()+self.frame_step())
        elif k=='space':
            if self.player and self.player.poll() is None: self.stop_play()
            else: self.play()
        else: return
        return 'break'
    def frame_step(self):
        try: return float(1/Fraction(self.v['avg_frame_rate']))
        except Exception: return 1001/60000
    def seek(self,t): self.position.set(max(0,min(self.duration,t))); self.changed()
    def go(self,var):
        try: self.seek(parse_time(var.get()))
        except ValueError as e: messagebox.showerror('Timecode',str(e),parent=self)
    def draw_timeline(self):
        w=max(1,self.timeline.winfo_width()); self.timeline.delete('all')
        for i,(a,b) in enumerate(self.items,1):
            x0,x1=w*a/self.duration,w*b/self.duration; self.timeline.create_rectangle(x0,3,max(x0+2,x1),27,fill=BLUE,outline='');
            if x1-x0>18: self.timeline.create_text((x0+x1)/2,15,text=str(i),fill='white')
        x=w*self.position.get()/self.duration; self.timeline.create_line(x,0,x,30,fill='#ffb150',width=2)
    def changed(self,*_):
        self.tc.set(timecode(self.position.get())); self.draw_timeline()
        if self.pending: self.after_cancel(self.pending)
        self.pending=self.after(200,self.preview)
    def preview(self):
        self.pending=None; self.request=min(max(0,self.duration-self.frame_step()),self.position.get())
        if self.preview_busy: return
        self.launch_preview()
    def launch_preview(self):
        if self.request is None: return
        t=self.request; self.request=None; self.preview_busy=True
        def run():
            try:
                cmd=[self.ff,'-v','error','-ss',str(t),'-i',str(self.src),'-an','-frames:v','1','-vf','scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2','-threads','1','-f','image2pipe','-vcodec','png','pipe:1']
                p=subprocess.run(cmd,capture_output=True,timeout=20,creationflags=FLAGS); self.preview_queue.put(p.stdout if p.returncode==0 and p.stdout else None)
            except Exception: self.preview_queue.put(None)
        threading.Thread(target=run,daemon=True).start()
    def poll_preview(self):
        try:
            data=self.preview_queue.get_nowait(); self.preview_busy=False
            if data:
                import base64
                self.photo=tk.PhotoImage(data=base64.b64encode(data).decode('ascii')); self.image_label.configure(image=self.photo,text='',height=0)
            else: self.image_label.configure(text=tr('Preview unavailable'),image='',height=16)
            if self.request is not None: self.launch_preview()
        except queue.Empty: pass
        self.preview_timer=self.after(80,self.poll_preview)
    def bounds(self):
        a,b=parse_time(self.start.get()),parse_time(self.end.get())
        if not 0<=a<b<=self.duration+.001: raise ValueError(tr('Required: 0 ≤ IN < OUT ≤ duration.'))
        return a,min(b,self.duration)
    def refresh(self):
        self.list.delete(0,'end')
        for i,(a,b) in enumerate(self.items,1): self.list.insert('end',f'{i:02d}   {timecode(a)}  →  {timecode(b)}   ({timecode(b-a)})')
        self.draw_timeline()
    def add_clip(self):
        try: self.items.append(self.bounds()); self.refresh()
        except ValueError as e: messagebox.showerror(tr('Range'),str(e),parent=self)
    def replace_clip(self):
        sel=self.list.curselection()
        if len(sel)!=1: return
        try: self.items[sel[0]]=self.bounds(); self.refresh()
        except ValueError as e: messagebox.showerror(tr('Range'),str(e),parent=self)
    def load_clip(self,_):
        sel=self.list.curselection()
        if len(sel)==1:
            a,b=self.items[sel[0]]; self.start.set(timecode(a)); self.end.set(timecode(b)); self.seek(a)
    def remove_clip(self):
        for i in reversed(self.list.curselection()): self.items.pop(i)
        self.refresh()
    def stop_play(self):
        if self.player and self.player.poll() is None: self.player.terminate()
    def play(self):
        fp=executable('ffplay')
        if not fp: return messagebox.showinfo(tr('Playback'),tr('ffplay is optional. Install an FFmpeg build that includes it, or use the still preview.'),parent=self)
        try:
            a,b=self.bounds(); self.stop_play(); self.player=subprocess.Popen([fp,'-autoexit','-ss',str(a),'-t',str(b-a),'-i',str(self.src),'-x','800','-y','450'],creationflags=FLAGS,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except Exception as e: messagebox.showerror(tr('Playback'),str(e),parent=self)
    def full(self): self.items=[]; self.start.set(timecode(0)); self.end.set(timecode(self.duration)); self.refresh(); self.msg.set(tr('No clips: the entire file will be converted.'))
    def save(self):
        if not self.items and (self.start.get()!=timecode(0) or self.end.get()!=timecode(self.duration)):
            if messagebox.askyesno(tr('Unsaved range'),tr('Add the current IN/OUT as the only clip?'),parent=self):
                try: self.items.append(self.bounds())
                except ValueError as e: return messagebox.showerror(tr('Range'),str(e),parent=self)
        if self.items: self.app.clips[self.src]=list(self.items)
        else: self.app.clips.pop(self.src,None)
        self.app.tree.set(str(self.src),'state',f'{len(self.items)} {tr("clip(s)")}' if self.items else tr('Whole file')); self.close()
    def close(self):
        self.stop_play()
        if getattr(self,"preview_timer",None): self.after_cancel(self.preview_timer)
        if self.pending: self.after_cancel(self.pending)
        self.destroy()

if __name__=='__main__': App().mainloop()
