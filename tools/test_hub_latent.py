"""Offline coverage for the 0.6.1 planner and worker. No Tela binary or GPU needed."""
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import shutil
import hashlib
from unittest.mock import MagicMock,patch

import test_tela_hub as fixtures
from tela_hub import continuity,latent,native_job,stories,story_flow
from tela_hub.catalog import catalog


def write_latent(path,frames,audio=False):
    t=1 if frames==1 else 2+5*((frames-5)//17)
    size=24*t*2*2*2
    header={'video':dict(shape=[24,t,2,2],dtype='F16',data_offsets=[0,size])}
    if audio:
        ticks=round(frames*40/24)
        end=size+ticks*32*2*2
        header['audio']=dict(shape=[32,2,ticks],dtype='F16',data_offsets=[size,end])
        size=end
    encoded=json.dumps(header).encode()
    path.write_bytes(struct.pack('<Q',len(encoded))+encoded+bytes(size))


class LatentPlanning(unittest.TestCase):
    def setUp(self):
        f=fixtures.HubTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.h=f.h
        self.source=f.source
        self.root=Path(f.temp.name)
        with self.h.db(True) as db:
            db.execute("""UPDATE machines SET config=json_set(config,'$.engine_version','0.6.1'),
                          health=json_set(health,'$.gpu_total_mib',32768)""")

    def plan(self,kind,**kw):
        return self.h.plan(dict(machine='local',kind=kind,**kw))['jobs'][0]

    def test_catalog_and_tail(self):
        tasks=catalog()['tasks']
        self.assertIn('ref_latents',tasks['extend']['form']['roles']['source']['categories'])
        self.assertIn('latent_chain',tasks['native_long_video']['latent_options']['fields'])
        options=dict(anchor_side='tail',anchor_frames=39,prefix_noise_aug=.1)
        c=self.plan('extend',sources=[self.source],seconds=5,options=options)['config']
        cmd,_=native_job.command(c,self.root,self.root,False)
        self.assertTrue(cmd[cmd.index('--extend')+1].endswith(':39:tail:no-audio'))
        self.assertEqual(cmd[cmd.index('--prefix-noise-aug')+1],'0.1')
        with self.assertRaises(ValueError):
            native_job.requirements('extend',options,dict(engine_version='0.5.26'))
        with self.assertRaises(ValueError):
            self.plan('extend',sources=[self.source],options=dict(prefix_noise_aug=.51))

    def test_decode_in_selection_order_and_external_files(self):
        a,b=self.root/'a.safetensors',self.root/'b.safetensors'
        write_latent(a,90)
        write_latent(b,56)
        c=self.plan('latent_decode',files={'latents':[str(b),str(a)]},
                    options=dict(decode_format='safetensors',decode_overlap=39))['config']
        self.assertEqual(c['frames'],107)
        self.assertEqual(c['size'],'32x32')
        self.assertEqual([x['name'] for x in c['refs']],[b.name,a.name])
        self.assertEqual(c['output_ext'],'safetensors')
        cmd,_=native_job.command(c,self.root,self.root,False)
        self.assertEqual(cmd[1],'decode')
        self.assertTrue(cmd[3].endswith(':overlap=39'))
        key=c['refs'][1]['id']
        extend=self.plan('extend',sources=[key],seconds=5)['config']
        self.assertEqual(extend['size'],'32x32')
        self.assertEqual(extend['options']['anchor_side'],'tail')
        with self.assertRaises(ValueError):
            self.plan('latent_decode',sources=[key,key],options=dict(decode_overlap=90))
        with self.assertRaises(ValueError):
            self.plan('latent_decode',sources=[self.source])

    def test_story_cuts_and_variable_timing(self):
        stories=[dict(seconds=4),dict(seconds=8),dict(seconds=3,continuous=False)]
        groups=story_flow.scene_groups(stories,True)
        self.assertEqual([len(g) for g in groups],[2,1])
        frames,o=continuity.latent_scene_geometry(groups[0])
        o.update(latent_chain=True,audio='generate')
        j=self.plan('native_long_video',frames=frames,options=o,prompt='first\n||\nsecond')
        durations=j['window_plan']['frames']
        self.assertGreater(durations[1],durations[0])
        self.assertEqual(sum(durations),frames)
        self.assertEqual(j['window_plan']['prompts'],2)
        with self.assertRaises(ValueError):
            self.plan('native_long_video',frames=frames,options=dict(o,audio='forced'),prompt='script')

    def test_latent_choices_have_pinned_downloads_and_worker_arguments(self):
        from tela_hub import model_store
        tasks=catalog()['tasks']
        still=tasks['image']['latent_options']['upscalers']
        video=tasks['multi_reference']['latent_options']['upscalers']
        self.assertEqual([x['id'] for x in still],['latent_h3_bf16','latent_h3_fp16'])
        self.assertEqual(video[:-1],still)
        machine={'env':{'TELA_MODELS':str(self.root/'models')}}
        with patch.object(model_store,'blackwell',return_value=False):
            report=model_store.inspect(machine,[x['id'] for x in video])
        self.assertEqual([i['id'] for i in report['items']],[x['id'] for x in video]+['refvsr_adapter'])
        for item in report['items']:
            self.assertEqual(item['status'],'download')
            self.assertRegex(item['sha256'],r'^[0-9a-f]{64}$')
            self.assertRegex(item['revision'],r'^[0-9a-f]{40}$')
        for choice in still:
            c=self.plan('image',megapixels=1.2,options={'latent_upscaler':choice['spec']})['config']
            cmd,_=native_job.command(c,self.root,self.root,False)
            self.assertEqual(c['options']['latent_upscaler'],choice['spec'])
            self.assertEqual(cmd[cmd.index('--size')+1],'416x736')
            self.assertEqual(cmd[cmd.index('--latent-upscaler')+1],choice['spec'].replace(':x2',':size=832x1440'))
            self.assertEqual(c['final_size'],'810x1440')
        c=self.plan('multi_reference',sources=[self.source],options={'latent_upscaler':video[-1]['spec'],'spark_warmup':0})['config']
        cmd,_=native_job.command(c,self.root,self.root,False)
        self.assertIn('taomate_refvsr_adapter.safetensors:1.0',cmd)
        self.assertNotIn('none',[cmd[i+1] for i,v in enumerate(cmd) if v=='--lora'])
        with self.assertRaisesRegex(ValueError,'Missing'):
            native_job.latent_arguments(dict(c['options']),machine,True)
        for item in report['items']:
            path=Path(item['target'])
            path.parent.mkdir(exist_ok=True,parents=True)
            if item.get('aliases'):path=path.with_name(item['aliases'][0])
            path.touch()
        args=native_job.latent_arguments({'latent_upscaler':still[0]['spec']},machine,True)
        self.assertIn('minimax_h3_latent_upscaler_3d_v1_bf16.safetensors:denoise=0.3:x2',args[1])
        options=dict(c['options'],lora=['none'])
        args=native_job.latent_arguments(options,machine,True)
        self.assertIn(report['items'][2]['target'],args[1])
        self.assertEqual(options['lora'],[report['items'][3]['target']+':1.0'])

    def test_upscale_targets_the_same_mp_and_ratio_as_single_stage(self):
        image=self.h.assets('ref_pics')[0]['id']
        for kind,mp,aspect,factor in [
            ('image',2,'16:9','x2'),('image_edit',1.2,'original','x1.5'),
            ('multi_reference',1.2,'9:16','x2'),('reference_video',0.5,'1:1','x3'),
            ('talking_video',0.8,'4:3','x2')]:
            with self.subTest(kind=kind):
                args=dict(megapixels=mp,aspect_ratio=aspect,images=[image])
                plain=self.plan(kind,**args)['config']
                spec='model.safetensors:'+factor+':denoise=0.3'
                c=self.plan(kind,options={'latent_upscaler':spec},**args)['config']
                self.assertEqual((plain['size'],plain['final_size']),(c['latent_target_size'],c['final_size']))
                self.assertEqual(c['megapixels'],mp)
                for field in ('latent_target_size','final_size'):
                    w,h=map(int,c[field].split('x'))
                    self.assertLessEqual(w*h,mp*1e6)
                for small,big in zip(map(int,c['size'].split('x')),map(int,plain['size'].split('x'))):
                    self.assertEqual(small%32,0)
                    self.assertLessEqual(abs(small-big/float(factor[1:])),16)
                cmd,_=native_job.command(c,self.root,self.root,False)
                self.assertEqual(cmd[cmd.index('--latent-upscaler')+1],'model.safetensors:denoise=0.3:size='+plain['size'])

    def test_regenerating_an_old_job_applies_cap_only_on_the_new_draft(self):
        from tela_hub.studio import regenerate
        j=self.plan('image',megapixels=1.2,options={'latent_upscaler':'example.safetensors:x2'})
        old=j['config']
        old['size']=old.pop('latent_target_size')
        old['final_size']='1664x2880'
        with self.h.db(True) as db:
            db.execute("UPDATE jobs SET status='succeeded', config=? WHERE id=?",(json.dumps(old),j['id']))
        copy=regenerate(self.h,{'id':j['id']})['jobs'][0]['config']
        self.assertEqual((copy['size'],copy['final_size']),('416x736','810x1440'))
        self.assertEqual(self.h.job(j['id'])['config'],old)

    def test_custom_target_and_in_place_refinement(self):
        def plan(spec):
            return self.plan('image',options={'latent_upscaler':spec},megapixels=1.2)['config']
        explicit=plan('model.safetensors:size=1280x704')
        self.assertEqual((explicit['size'],explicit['final_size']),('640x352','1280x704'))
        with self.assertRaisesRegex(ValueError,'MP limit'):plan('model.safetensors:size=1920x1088')
        with self.assertRaises(ValueError):plan('model.safetensors:x2:size=512x512')
        same=plan('none:denoise=0.5')
        self.assertEqual(same['latent_target_size'],same['size'])
        self.assertEqual(latent.target_spec('none:denoise=0.5',same['size']),'none:denoise=0.5')
        self.assertEqual(latent.target_spec('legacy.safetensors:x2',None),'legacy.safetensors:x2')

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_stage_two_is_cropped_from_the_second_canvas(self):
        for kind,ext in [('image','png'),('multi_reference','mp4')]:
            c=self.plan(kind,megapixels=1.2,options={'latent_upscaler':'example.safetensors:x2'},
                        sources=[self.source] if ext=='mp4' else [])['config']
            pending=self.root/('native.pending.'+ext)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=size='+c['latent_target_size'],
                            '-frames:v','1',str(pending)],check=True)
            result=native_job.finish(c,self.root,pending)
            actual=subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
                'stream=width,height','-of','csv=p=0:s=x',str(result)],text=True)
            self.assertEqual(actual.strip(),'810x1440')

    def test_h3_second_stage_and_legacy_mode(self):
        o={'latent_upscaler':'example.safetensors:6+2:x2','spark_warmup':.125}
        c=self.plan('image',options=o,megapixels=1.2)['config']
        cmd,_=native_job.command(c,self.root,self.root,False)
        self.assertEqual(cmd[cmd.index('--latent-upscaler')+1],'example.safetensors:6+2:size=832x1440:spark-warmup=0.125')
        self.assertTrue(catalog()['tasks']['native_long_video']['defaults']['latent_chain'])
        new=self.plan('native_long_video',seconds=20)
        self.assertTrue(new['window_plan']['latent_chain'])
        self.assertEqual([158,119,119,85],new['window_plan']['frames'])
        self.assertEqual(39,new['config']['options']['window_overlap'])
        old=self.plan('native_long_video',seconds=20,options={'latent_chain':False})
        self.assertFalse(old['window_plan']['latent_chain'])
        self.assertFalse(old['config']['options']['latent_chain'])

    def test_story_default_and_manual_modes(self):
        ids=[stories.save(self.h,dict(name=s,positive=s,seconds=4))['id'] for s in ('enter','exit')]
        for opts,count,chain in [({},1,True),({'continuous':True,'latent_chain':False},1,False),
                                 ({'continuous':False},2,False)]:
            with patch.object(story_flow.threading.Thread,'start',lambda t:t.run()):
                result=story_flow.start(self.h,dict(machine='local',ids=ids,**opts))
            run=next(x for x in story_flow.runs(self.h) if x['id']==result['id'])
            self.assertEqual('review',run['phase'],run)
            self.assertEqual(chain,run['latent_chain'])
            jobs=self.h.batch(run['batch'])['jobs']
            self.assertEqual(count,len(jobs))
            for job in jobs:
                self.assertEqual(chain,job['config']['options'].get('latent_chain',False))
                self.assertEqual(count==1,job['config']['kind']=='native_long_video')

    def test_older_worker_keeps_legacy_default(self):
        old={'engine_version':'0.5.26'}
        self.assertFalse(native_job.merged_options('native_long_video',old,{})['latent_chain'])
        with self.assertRaisesRegex(ValueError,'0.6.1'):
            native_job.requirements('native_long_video',{'latent_chain':True},old)


class LatentWorker(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'ffmpeg required')
    def test_story_join_keeps_video_clock_and_audio_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            h=MagicMock()
            h.data=Path(tmp)
            (h.data/'results').mkdir()
            h.db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value=('batch',)
            jobs=[]
            for name,frames in [('first',73),('second',56)]:
                path=h.data/'results'/(name+'.mp4')
                story_flow.subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=32x32:r=24',
                         '-f','lavfi','-i','anullsrc=r=32000:cl=stereo','-t',str(frames/24),
                         '-c:v','mpeg4','-c:a','aac',str(path)],check=True)
                raw=path.read_bytes()
                meta=dict(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
                jobs.append(dict(id=name,status='succeeded',remote=dict(files={'output.mp4':meta})))
            h.batch.return_value=dict(status='succeeded',jobs=jobs)
            result=story_flow.join(h,'test')
            video,audio=story_flow.media_info(result['path'])['streams']
            self.assertEqual('24/1',video['avg_frame_rate'])
            self.assertEqual(129,int(video['nb_frames']))
            for stream in (video,audio):
                self.assertEqual(0,float(stream['start_time']))
                self.assertAlmostEqual(129/24,float(stream['duration']),delta=.002)

    def test_retry_reuses_only_completed_segments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            cfg=dict(kind='native_long_video',machine={'tela':'tela','preset':'base'},
                     options=dict(latent_chain=True,window_frames=90,window_overlap=39,
                                  prefix_noise_aug=.1,keep_latent=True,audio='generate'),
                     frames=141,seed=42,prompt='walk\n||\nturn',output_ext='mp4',size='32x32',refs=[])
            calls=[]
            def command(*args):
                return native_job.command(*args,resolve_models=False)
            def tracked(cmd,folder):
                calls.append(cmd)
                path=Path(cmd[cmd.index('-o')+1])
                if len(calls)==2:
                    raise RuntimeError('interrupted')
                if cmd[1]=='render':
                    write_latent(path,int(cmd[cmd.index('--frames')+1]),True)
                elif path.suffix=='.safetensors':
                    write_latent(path,141,True)
                else:
                    path.write_bytes(b'media')
            with self.assertRaises(RuntimeError):
                latent.run(cfg,root,root,command,tracked)
            latent.run(cfg,root,root,command,tracked)
            self.assertEqual([c[1] for c in calls],['render','render','render','decode','decode'])
            self.assertNotIn('--extend',calls[0])
            self.assertNotIn('--prefix-noise-aug',calls[0])
            self.assertIn('--prefix-noise-aug',calls[2])
            self.assertTrue(calls[2][calls[2].index('--extend')+1].endswith(':39:tail'))
            self.assertEqual(calls[1],calls[2])
            self.assertTrue(calls[3][3].endswith(':overlap=39'))
            self.assertEqual(latent.inspect_latent(root/'output.safetensors')['frames'],141)
            (root/'latent-work'/'0000.safetensors').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'committed latent'):
                latent.run(cfg,root,root,command,tracked)
            self.assertEqual(len(calls),5)

    def test_bad_headers_and_audio_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'clip.safetensors'
            write_latent(p,90)
            a=latent.inspect_latent(p)
            write_latent(p,90,True)
            b=latent.inspect_latent(p)
            with self.assertRaises(ValueError):
                latent.decode_plan([{'info':a},{'info':b}],dict(decode_format='mp4'))
            p.write_bytes(p.read_bytes()[:-1])
            with self.assertRaises(ValueError):latent.inspect_latent(p)
            p.write_bytes(struct.pack('<Q',2)+b'{}')
            with self.assertRaises(ValueError):latent.inspect_latent(p)
