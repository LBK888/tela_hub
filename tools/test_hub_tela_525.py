"""Native 0.5.25 recipes, worker snapshots and paused dispatch."""
import unittest
import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch
import test_tela_hub as fixtures
from tela_hub import native_job, model_store
from tela_hub.catalog import catalog
from tela_hub.service import Service


class Native525(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.HubTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.h=self.f.h
        self.service=Service(self.h)
        self.root=Path(self.f.temp.name)

    def plan(self,kind,**kw):
        return self.service.call('batches.plan',dict(kind=kind,machine='local',seed=42,**kw))

    def command(self,b):
        return native_job.command(b['jobs'][0]['config'],self.root,self.root,False)[0]

    def test_character_sheets(self):
        from tela_hub.sheet_guide import png
        from tela_hub.designer import choices
        api=self.service.call
        extra=self.f.add_asset('ref_char','face.png','f'*64+'.png')
        spec={'state':dict(views=list(choices()['presets']['detail'])), 'use_layout_image':True}
        p=api('designer.preview',dict(designer=spec,references=1))
        self.assertEqual(13,len(p['semantic_layout']['panels']))
        self.assertEqual([1,2,3],[r['picture_number'] for r in p['reference_plan']])
        b=self.plan('character_designer',images=[self.f.image],secondary_images=[extra],image_count=2,options={'designer':spec})
        self.assertEqual([42,43],[j['config']['seed'] for j in b['jobs']])
        c=b['jobs'][0]['config']
        self.assertEqual(c['prompt'],p['prompt'])
        self.assertEqual(c['size'],str(p['width'])+'x'+str(p['height']))
        self.assertEqual('png',c['output_ext'])
        self.assertEqual(b'\x89PNG',png(c['sheet_guide'])[:4])
        cmd=self.command(b)
        refs=[cmd[i+1] for i,x in enumerate(cmd) if x=='--ref']
        self.assertEqual(3,len(refs))
        self.assertIn('layout.png',refs[1])
        spec['use_layout_image']=False
        spec['state'].update(expression_sheet=True,view_prompts={'expression_joy':'Smile with closed eyes.'})
        b=self.plan('character_designer',images=[self.f.image],options={'designer':spec})
        self.assertIn('Smile with closed eyes.',b['jobs'][0]['config']['prompt'])
        self.assertEqual(1,self.command(b).count('--ref'))
        for opts in [dict(images=[]),dict(images=[self.f.image],secondary_images=[extra]*4),
                     dict(images=[self.f.image],options={'designer':{'state':{'views':['unknown']}}})]:
            with self.assertRaises(ValueError):self.plan('character_designer',**opts)

    def test_face_pro(self):
        from tela_hub.artifacts import result_path
        opts=dict(preview_only=True)
        j=self.plan('facefix_pro',images=[self.f.image],sources=[self.f.source],options=opts)['jobs'][0]
        c=j['config']
        self.assertTrue(c['options']['preview_only'])
        self.assertTrue(c['options']['vosr2'])
        self.assertEqual(c['options']['max_face_px'],200)
        self.assertEqual(c['source']['id'],c['options']['canvas_id'])
        self.assertEqual(c['final_size'],'1080x1920')
        self.assertEqual(c['frames'],504)
        self.assertIn('<Picture 1>',c['prompt'])
        self.assertEqual(result_path(self.root,j['id'],'mask.mp4').name,j['id']+'_mask.mp4')
        for invalid in ({},{'face_target':'largest','steps':1.5},{'face_target':'center','tracking_id':'../'},{'face_target':'center','crop_mp':0}):
            with self.assertRaises(ValueError):
                self.plan('facefix_pro',sources=[self.f.source],options=invalid)
        c=self.plan('facefix_pro',sources=[self.f.source],options={'face_target':'center'})['jobs'][0]['config']
        self.assertNotIn('<Picture 1>',c['prompt'])

    def test_face_closeups_and_cli(self):
        from tela_hub.cli import parser,plan_request
        opts=plan_request(parser().parse_args(['batches','plan','--kind','facefix_pro','--preview-only',
               '--machine','local','--mask-prompt','face','--max-face-px','200','--no-split-scenes']))['options']
        self.assertEqual(opts,dict(preview_only=True,mask_prompt='face',max_face_px=200,split_scenes=False))
        part=dict(active=True,coords=[[0,0,0,400,0,0,.25,d/400] for d in [140,175,210]])
        native_job.protect_closeups(dict(parts=[part]),200)
        self.assertEqual(part['weights'],[1,.5,0])
        with self.assertRaises(ValueError):native_job.protect_closeups(dict(parts=[part]),100)

    def test_pro_tracking_reuse(self):
        job=self.plan('facefix_pro',images=[self.f.image],sources=[self.f.source],options={'preview_only':True})['jobs'][0]
        c=job['config']
        src=self.root/'jobs'/job['id']
        (src/'0').mkdir(parents=True)
        (src/'config.json').write_text(json.dumps(c))
        (src/'tracks.json').write_text(json.dumps({'parts':[{}]}))
        for f in ['0/crop.mp4','0/mask.mp4','canvas.prepared.mp4','native-state.json']:(src/f).touch()
        c['options'].update(tracking_id=job['id'],preview_only=False,denoise=.4,max_face_px=200)
        dest=self.root/'copy'
        dest.mkdir()
        self.assertTrue(native_job.reuse_tracking(c,self.root,dest))
        self.assertTrue((dest/'0/mask.mp4').is_file())
        c['options']['crop_mp']=.5
        self.assertFalse(native_job.reuse_tracking(c,self.root,dest))
        c['options']['crop_mp']=1
        (src/'0/crop.mp4').unlink()
        self.assertFalse(native_job.reuse_tracking(c,self.root,dest))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'requires FFmpeg')
    def test_comparison_with_short_aac_tail(self):
        from tela_hub.agent import comparison
        src=self.root/'source.mp4'
        dest=self.root/'side.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=r=24:s=64x64:d=19.333',
                        '-f','lavfi','-i','anullsrc=r=32000:d=19.328','-c:v','libx264','-c:a','aac',str(src)],check=True)
        comparison(src,src,dest,self.root/'side.log')
        self.assertEqual(native_job.video_info(dest)[0],464)
        streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(dest)]))['streams']
        self.assertAlmostEqual(float(streams[0]['duration']),float(streams[1]['duration']),delta=.05)

    def test_face_schedule(self):
        values=list(map(float,native_job.face_schedule(.5,8).split(',')))
        self.assertAlmostEqual(values[0],.923360467)
        self.assertEqual(values[-1],0)
        self.assertEqual(len(values),9)
        self.assertTrue(all(a>b for a,b in zip(values,values[1:])))

    def test_reuse_segment_pairs(self):
        image=self.f.add_asset('ref_pics','aligned.png','e'*64+'.png')
        source=self.f.add_asset('ref_vids','next.mp4','f'*64+'.mp4')
        batch=self.f.plan(sources=[self.f.source,source])
        with self.h.db(True) as db:
            db.execute("UPDATE jobs SET config=json_set(config,'$.images[0].id',?) WHERE id=?",
                       (image,batch['jobs'][1]['id']))
        form=dict(images=[self.f.image,image],sources=[self.f.source,source])
        self.assertEqual(4,len(self.f.plan(**form)['jobs']))
        reused=self.f.plan(reuse_pairs=batch['id'],**form)
        self.assertEqual([(self.f.image,self.f.source),(image,source)],
                         [(j['config']['images'][0]['id'],j['config']['source']['id']) for j in reused['jobs']])

    def test_custom_seedvr_scale(self):
        for scale in ('1','1.5','1.6','8'):
            spec='seedvr2-7b:x'+scale
            cmd=self.command(self.plan('upscale',images=[self.f.image],options=dict(upscaler=spec)))
            self.assertEqual(cmd[cmd.index('--upscaler')+1],spec)
        for spec in ('seedvr2:x0','seedvr2-7b:x9','seedvr2:xnan','relayvsr:x1.6'):
            with self.assertRaises(ValueError):
                self.plan('upscale',images=[self.f.image],options=dict(upscaler=spec))

    def test_seedvr_windows_keep_every_frame_once(self):
        self.assertFalse(native_job.seed_windows(10,1440,810,2))
        for count,scale in [(464,2),(465,1.6),(91,8),(301,1)]:
            kept=[]
            for start,end,first,length in native_job.seed_windows(count,1440,810,scale):
                self.assertTrue(0<=start<=first<first+length<=end<=count)
                self.assertLessEqual(end-start,max(5,int(128_000_000/(1440*810*scale**2))))
                kept.extend(range(first,first+length))
            self.assertEqual(kept,list(range(count)))

    def test_image_modes_ignore_video_policy(self):
        machine=self.h.machine('local')
        machine['model_policy']=dict(checkpoint=native_job.SULPHUR)
        self.h.machine_save(machine)
        b=self.plan('ideogram',image_count=2)
        self.assertEqual([42,43],[j['config']['seed'] for j in b['jobs']])
        cmd=self.command(b)
        for k in ('--preset','--video-vae','--frames','--ref','--audio'):
            self.assertNotIn(k,cmd)
        self.assertIn('ideogram_4.6_int8_convrot.safetensors',cmd)
        self.assertIn('flux2-vae.safetensors',cmd)
        self.assertIn('qwen3vl_8b_int8_convrot.safetensors',cmd)
        with self.assertRaises(ValueError):self.plan('ideogram',images=[self.f.image])
        with self.assertRaises(ValueError):self.plan('ideogram_edit',images=[])
        with self.assertRaises(ValueError):self.plan('ideogram',options={'audio':'none'})

    def test_ordered_refs_and_snapback(self):
        b=self.plan('ideogram_edit',images=[self.f.image],secondary_images=[self.f.character])
        self.assertEqual(2,len(b['jobs']))
        cmd=self.command(b)
        refs=[cmd[i+1] for i,v in enumerate(cmd) if v=='--ref']
        self.assertEqual([self.h.asset(k)['blob'] for k in (self.f.image,self.f.character)],[Path(x).name for x in refs])
        self.assertEqual('off',cmd[cmd.index('--snapback')+1])
        snap=self.plan('ideogram_edit',images=[self.f.image],options=dict(snapback='on'))
        self.assertNotIn('--size',self.command(snap))
        self.assertEqual('1080x1920',snap['jobs'][0]['config']['final_size'])
        with self.assertRaises(ValueError):
            self.plan('ideogram_edit',images=[self.f.image],secondary_images=[self.f.image])

    def test_controlnet_and_dub(self):
        for src in (self.f.source,self.f.image):
            b=self.plan('controlnet',sources=[src],images=[self.f.character],options=dict(control_strength=1.2,control_end=.8))
            cmd=self.command(b)
            self.assertEqual(1,cmd.count('--ref'))
            self.assertTrue(cmd[cmd.index('--controlnet')+1].endswith(':1.2:0.0:0.8'))
            self.assertTrue(cmd[cmd.index('--control')+1].endswith(self.h.asset(src)['blob']))
        with self.assertRaises(ValueError):self.plan('controlnet',sources=[self.f.source],options=dict(control_start=.9,control_end=.1))
        cmd=self.command(self.plan('dub',sources=[self.f.source]))
        self.assertIn('--dub',cmd)
        for key in ('--size','--frames','--ref'):self.assertNotIn(key,cmd)

    def test_dub_batch_keeps_each_video_and_duration(self):
        second=self.f.add_asset('ref_vids','second.mp4','f'*64+'.mp4')
        with self.h.db(True) as db:
            db.execute("UPDATE assets SET info=json_set(info,'$.format.duration','8.5','$.streams[0].width',1280) WHERE id=?",(second,))
        ids=[second,self.f.source]
        jobs=self.plan('dub',sources=ids+[second],prompt='Rain')['jobs']
        configs=[j['config'] for j in jobs]
        self.assertEqual(ids,[c['source']['id'] for c in configs])
        self.assertEqual([8.5,21],[c['seconds'] for c in configs])
        self.assertEqual([204,504],[c['frames'] for c in configs])
        self.assertEqual(['1280x1920','1080x1920'],[c['size'] for c in configs])
        self.assertTrue(all(c['prompt']=='Rain' and len(c['asset_map'])==1 for c in configs))
        with self.assertRaises(ValueError):self.plan('dub',sources=[])
        with self.assertRaises(ValueError):self.plan('dub',sources=[second,self.f.image])

    def test_extend_and_spectral_constraints(self):
        cmd=self.command(self.plan('extend',sources=[self.f.source],options=dict(anchor_frames=22)))
        self.assertTrue(cmd[cmd.index('--extend')+1].endswith(':22:no-audio'))
        with self.assertRaises(ValueError):self.plan('extend',sources=[self.f.source],options=dict(anchor_frames=22,anchor_audio=True))
        with self.assertRaises(ValueError):self.plan('dub',sources=[self.f.source],options=dict(spectral='speed'))
        with self.assertRaises(ValueError):self.plan('image',options=dict(spectral='speed',sampler='er_sde'))
        cmd=self.command(self.plan('image',options=dict(spectral='on')))
        self.assertEqual('on',cmd[cmd.index('--spectral')+1])
        self.assertEqual('speed',self.f.plan(options=dict(spectral='speed'))['jobs'][0]['config']['spectral'])
        cmd=self.command(self.plan('upscale',images=[self.f.image],options=dict(upscaler='seedvr2-7b:x2')))
        self.assertIn('seedvr2-7b:x2',cmd)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'needs ffmpeg')
    def test_comparison_preserves_continuation_for_still_and_clip(self):
        from tela_hub import agent
        def generate(name,frames):
            path=self.root/name
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=red:size=64x64:rate=24',
                            '-frames:v',str(frames),str(path)],check=True)
            return path
        output=generate('final.mp4',24)
        for source in (generate('still.png',1),generate('clip.mp4',12)):
            comparison=source.with_suffix('.compare.mp4')
            agent.comparison(source,output,comparison,self.root/'comparison.log')
            info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(comparison)]))
            self.assertEqual('24',info['streams'][0]['nb_frames'])

    def test_catalog_and_models(self):
        tasks=catalog()['tasks']
        self.assertTrue({'controlnet','dub','extend','ideogram','ideogram_edit'}<=tasks.keys())
        with patch.object(model_store,'blackwell',return_value=True):
            models={x['id']:x for x in model_store.specifications(dict(model_policy={'checkpoint':native_job.SULPHUR}))}
        for key in ('ideogram','ideogram_text','ideogram_vae','controlnet','seedvr2_7b'):
            self.assertEqual(64,len(models[key]['sha256']))
        with self.assertRaises(ValueError):native_job.requirements('ideogram',{},dict(engine_version='0.5.19'))

    def test_cancel_before_once_claim_restores_dispatch(self):
        self.h.pause('local',True)
        for i in range(2):
            probe=self.plan('ideogram')
            self.h.enqueue(probe['id'])
            self.h.run_once(probe['id'])
            self.h.cancel(probe['id'])
            self.assertIsNone(self.h.claim('local'))
            self.assertTrue(self.h.machine('local')['paused'])

    def test_once_returns_to_paused_group(self):
        other=self.f.add_asset('ref_pics','other.png','e'*64+'.png')
        original=self.f.plan(images=[self.f.image,other])
        self.h.enqueue(original['id'])
        active=self.h.claim('local')
        self.h.pause('local',True)
        probe=self.plan('ideogram')
        self.h.enqueue(probe['id'])
        with self.assertRaises(ValueError):self.h.run_once(probe['id'])
        self.h.update_job(active['id'],'succeeded')
        self.service.call('batches.run_once',dict(id=probe['id']))
        job=self.h.claim('local')
        self.assertEqual(probe['id'],job['batch'])
        self.h.update_job(job['id'],'succeeded')
        self.assertIsNone(self.h.claim('local'))
        self.assertIsNone(self.h.claim('local'))
        self.assertEqual('running',self.h.batch(original['id'])['status'])
        self.assertTrue(self.h.machine('local')['paused'])
        self.h.pause('local',False)
        self.assertEqual(original['id'],self.h.claim('local')['batch'])
