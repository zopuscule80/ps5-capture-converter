import sys, os, unittest, tempfile, subprocess, shutil, pathlib, json, hashlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from converter import command, probe, properties, verify, parse_time, preceding_keyframe
from hardware import attempts, encoder_args
from i18n import set_language, tr, mode_labels
FF=shutil.which('ffmpeg'); FP=shutil.which('ffprobe')

class UnitTests(unittest.TestCase):
    def test_hardware(self):
        for b in ('nvidia','intel','amd','cpu'):
            for hdr in (False,True):
                a=encoder_args(b,hdr,16,'p6'); self.assertIn('main10' if hdr else 'high',a)
        self.assertEqual(attempts('auto','compact',True,True,{('nvidia',True):False,('intel',True):True,('amd',True):False}),[('intel',True),('intel',False),('cpu',False)])
        self.assertEqual(attempts('amd','copy',True,True),[('cpu',False)])
    def test_translation(self):
        set_language('fr'); self.assertEqual(tr('Add files'),'Ajouter des fichiers'); self.assertIn('compact',mode_labels().values()); set_language('en'); self.assertEqual(tr('Add files'),'Add files')
    def test_timecode(self):
        self.assertEqual(parse_time('00:01:02.500'),62.5)
        for x in ('nan','-1','abc'):
            with self.assertRaises(ValueError): parse_time(x)

@unittest.skipUnless(FF and FP,'FFmpeg missing')
class Integration(unittest.TestCase):
    def test_formats(self):
        with tempfile.TemporaryDirectory() as d:
            d=pathlib.Path(d)
            for hdr in (False,True):
                source=d/('hdr.webm' if hdr else 'sdr.webm')
                col=['-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc'] if hdr else ['-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709']
                subprocess.run([FF,'-v','error','-y','-f','lavfi','-i','testsrc2=size=128x72:rate=30','-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','1','-c:v','libvpx-vp9','-pix_fmt','yuv420p10le' if hdr else 'yuv420p','-deadline','realtime','-cpu-used','6','-threads','2','-g','15',*col,'-c:a','libopus',str(source)],check=True,capture_output=True)
                tagged=d/('tagged_'+source.name)
                subprocess.run([FF,'-v','error','-y','-i',str(source),'-c','copy',*col,str(tagged)],check=True,capture_output=True)
                source=tagged
                v,a,duration=probe(source,FP); self.assertEqual(properties(v)[1],hdr); self.assertIn('color_primaries',v)
                for mode in ('copy','audio','compact','lt','prores'):
                    with self.subTest(hdr=hdr,mode=mode):
                        target=d/(str(hdr)+mode+('.mov' if mode in ('lt','prores') else '.mp4'))
                        args=command(FF,source,target,v,a,mode,'cpu',16,False,None,False,'p6'); args[1:1]=['-filter_threads','1']; args[-1:-1]=['-threads','2']
                        if mode=='compact' and hdr: args[-1:-1]=['-x265-params','pools=1:frame-threads=1']
                        proc=subprocess.run(args,capture_output=True,timeout=60); self.assertEqual(proc.returncode,0,proc.stderr.decode(errors='replace'))
                        ov,oa,od=probe(target,FP); self.assertEqual(properties(ov)[1],hdr); self.assertGreaterEqual(properties(ov)[0],properties(v)[0]); self.assertEqual(ov['color_primaries'],v['color_primaries']); self.assertEqual(ov['color_transfer'],v['color_transfer']); self.assertEqual(ov['codec_name'], {'copy':'vp9','audio':'vp9','compact':'hevc' if hdr else 'h264','lt':'prores','prores':'prores'}[mode]); self.assertTrue(oa)
                        if mode in ('copy','audio'):
                            def hashes(p,stream):
                                cmd=[FP,'-v','error','-select_streams',stream,'-show_packets','-show_data_hash','sha256','-show_entries','packet=data_hash','-of','json',str(p)]
                                return [x['data_hash'] for x in json.loads(subprocess.check_output(cmd))['packets']]
                            self.assertEqual(hashes(source,'v:0'),hashes(target,'v:0'))
                            if mode=='copy': self.assertEqual(hashes(source,'a:0'),hashes(target,'a:0'))
                out=d/(str(hdr)+'trim.mp4'); args=command(FF,source,out,v,a,'compact','cpu',16,False,(.2,.7),False,'p6'); args[-1:-1]=['-threads','2'];
                if hdr: args[-1:-1]=['-x265-params','pools=1:frame-threads=1']
                p=subprocess.run(args,capture_output=True,timeout=60); self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace')); self.assertAlmostEqual(probe(out,FP)[2],.5,delta=.10)

if __name__=='__main__': unittest.main()
