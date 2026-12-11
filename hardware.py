"""Encoder-specific settings and runtime fallback (no third-party dependencies)."""
import subprocess

BACKENDS = ('nvidia', 'intel', 'amd')
LEVELS = {'maximum': ('p7',12), 'high': ('p6',16), 'balanced': ('p5',20), 'compact': ('p5',25)}


def encoder(backend, high):
    if backend == 'cpu': return 'libx265' if high else 'libx264'
    return ('hevc' if high else 'h264') + '_' + {'nvidia':'nvenc','intel':'qsv','amd':'amf'}[backend]


def encoder_args(backend, high, quality, preset, hw=False):
    args=['-c:v',encoder(backend,high)]
    if not (backend == 'nvidia' and hw):
        pix = ('p010le' if backend != 'cpu' else 'yuv420p10le') if high else ('nv12' if backend in ('intel','amd') else 'yuv420p')
        args += ['-pix_fmt',pix]
    if backend=='nvidia': args += ['-preset',preset,'-tune','hq','-rc','vbr','-cq',str(quality),'-b:v','0']
    elif backend=='intel': args += ['-preset',{'p1':'veryfast','p2':'faster','p3':'fast','p4':'medium','p5':'medium','p6':'slow','p7':'slower'}[preset],'-global_quality',str(quality)]
    elif backend=='amd': args += ['-quality', 'quality' if preset in ('p6','p7') else 'balanced' if preset in ('p4','p5') else 'speed','-rc','cqp','-qp_i',str(quality),'-qp_p',str(quality)]
    else: args += ['-preset',{'p1':'ultrafast','p2':'veryfast','p3':'fast','p4':'medium','p5':'medium','p6':'medium','p7':'slow'}[preset],'-crf',str(quality)]
    return args+['-profile:v','main10' if high else 'high']


def decode_args(backend, hw):
    if not hw: return []
    if backend=='nvidia': return ['-hwaccel','cuda','-hwaccel_output_format','cuda']
    # D3D11VA uses GPU decoding with download to system memory for AMF/QSV.
    if backend in ('amd','intel'): return ['-hwaccel','d3d11va']
    return []


def detect(ffmpeg, flags=0):
    """Test real device initialization, separately for 8-bit and Main10.
    Tests encoding only. Actual source decoding is tested by the conversion itself.
    """
    result={}
    for backend in BACKENDS:
        for high in (False,True):
            args=[ffmpeg,'-hide_banner','-loglevel','error','-nostdin','-f','lavfi','-i','color=size=128x128:rate=30','-frames:v','2']+encoder_args(backend,high,16,'p6')+['-f','null','-']
            try:
                p=subprocess.run(args,capture_output=True,timeout=12,creationflags=flags)
                result[backend,high]=p.returncode==0
            except (OSError,subprocess.TimeoutExpired): result[backend,high]=False
    return result


def attempts(backend, mode, hw, high, detected=None):
    if mode!='compact' or backend=='cpu': return [('cpu',False)]
    detected=detected or {}
    candidates=[b for b in BACKENDS if detected.get((b,high),True)] if backend=='auto' else [backend]
    return [(b,h) for b in candidates for h in ((True,False) if hw else (False,))]+[('cpu',False)]
