"""External input routing, stable copies and CLI compound planning without GPU work."""
import base64,contextlib,copy,io,json,os,shutil,struct,subprocess,sys,tempfile,unittest,wave,zlib
from pathlib import Path
from unittest.mock import patch
import test_tela_hub as fixtures
from tela_hub import cli
from tela_hub.service import Service


def png(path,color):
    def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',16,16,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+bytes(color)*16)*16))+chunk(b'IEND',b''))


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'Media import requires FFmpeg/FFprobe')
class ExternalPlanningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.media=tempfile.TemporaryDirectory(prefix='tela-external-');cls.root=Path(cls.media.name)/'external spaces 測試';cls.root.mkdir()
        cls.images=[];cls.videos=[];cls.audio=[]
        for i,color in enumerate(((255,0,0),(0,0,255))):
            picture=cls.root/f'person {i}.png';png(picture,color);picture.with_name(picture.name+'.description.txt').write_text('An adult performer in a red coat.',encoding='utf-8');cls.images.append(str(picture))
            video=cls.root/f'motion {i}.mp4'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i',f'color=c={"red" if i else "black"}:s=16x16:r=8:d=1','-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(video)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));cls.videos.append(str(video))
            audio=cls.root/f'voice {i}.wav'
            with wave.open(str(audio),'wb') as stream:
                stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(16000);stream.writeframes(bytes((i,0))*16000)
            cls.audio.append(str(audio))

    @classmethod
    def tearDownClass(cls):cls.media.cleanup()

    def setUp(self):
        self.f=fixtures.HubTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.h=self.f.h

    def plan(self,kind,files,**rest):return self.h.plan(dict(kind=kind,machine='local',files=files,seed=42,**rest))

    def test_library_round_trip_from_agent(self):
        service=Service(self.h)
        def run(*argv,expected=0):
            out,err=io.StringIO(),io.StringIO()
            with patch.object(sys,'argv',['tela-hub','--data',str(self.h.data),*argv]),contextlib.redirect_stdout(out),contextlib.redirect_stderr(err),patch.object(cli,'call',side_effect=lambda data,port,op,args:service.call(op,args)):
                code=cli.main()
            self.assertEqual(expected,code,err.getvalue())
            return json.loads(err.getvalue() if code else out.getvalue())
        asset=run('assets','add',self.images[0],'--category','ref_pics','--description','紅色外套','--scene','窗邊')
        key=asset['id']
        again=run('assets','import',self.images[0],'--category','ref_pics','--description','duplicate')
        self.assertEqual((again['id'],again['description']),(key,'紅色外套'))
        service.call('media.notes',dict(scope='asset',ids=[key],tags='portrait'))
        for term in ('紅色','窗邊','PORTRAIT'):
            self.assertEqual([key],[a['id'] for a in run('assets','list','--category','ref_pics','--search',term)])
        target=self.h.data/'agent copy.png'
        info=run('assets','read',key,'--output',str(target))
        self.assertEqual(info['media_path'],'/media/asset/'+key)
        self.assertEqual(info['notes']['tags'],'portrait')
        self.assertEqual(target.read_bytes(),Path(self.images[0]).read_bytes())
        run('assets','read',key,'--output',str(target),expected=1)
        self.assertEqual(target.read_bytes(),Path(self.images[0]).read_bytes())
        plan=run('batches','plan','--kind','image','--machine','local','--image-id',key,'--prompt','Edit the portrait')
        self.assertEqual(plan['jobs'][0]['config']['images'][0]['id'],key)

    def test_cli_edit_and_guide_paths(self):
        def plan(kind,*flags):
            args=cli.parser().parse_args(['batches','plan','--kind',kind,'--machine','local','--prompt','Follow the pose',*flags])
            return self.h.plan(cli.plan_request(args))['jobs']
        for kind in ('ideogram_edit','image_edit'):
            jobs=plan(kind,'--image',self.images[0],'--secondary-image',self.images[1],'--image-count','3','--seed','1')
            self.assertEqual([1,2,3],[j['config']['seed'] for j in jobs])
            self.assertEqual([Path(x).name for x in self.images],[a['name'] for a in jobs[0]['config']['images']])
        job,=plan('controlnet','--control-image',self.images[0],'--image',self.images[1],'--control-strength','0.8')
        self.assertEqual(job['config']['source']['name'],Path(self.images[0]).name)
        self.assertEqual(job['config']['options']['control_strength'],.8)
        with self.assertRaises(ValueError):plan('controlnet','--control-image',self.images[0],'--video',self.videos[0])

    def test_task_only_face_cartesian_and_mixed_upscale(self):
        before=self.h.asset_counts()
        face=self.plan('facefix',dict(images=self.images,videos=self.videos),task_only=True)
        pairs=set()
        for job in face['jobs']:
            c=job['config']
            self.assertEqual(len(c['refs']),1)
            self.assertEqual(c['source']['id'],c['options']['canvas_id'])
            pairs.add((c['images'][0]['id'],c['source']['id']))
        self.assertEqual(len(pairs),4)
        up=self.plan('upscale',dict(images=self.images,videos=self.videos),task_only=True)
        self.assertEqual([j['config']['output_ext'] for j in up['jobs']],['png','png','mp4','mp4'])
        self.assertEqual(before,self.h.asset_counts())
        key=up['jobs'][0]['config']['images'][0]['id']
        self.assertTrue(self.h.asset(key)['task_only'])
        self.assertEqual(self.h.asset_import(self.images[0],'ref_pics')['id'],key)
        self.h.asset_import(self.images[0],'ref_pics',task_only=True)
        self.assertFalse(self.h.asset(key)['task_only'])
        self.assertIn(key,[a['id'] for a in self.h.assets()])

    def test_inpaint_keyword_canvas_batch_and_cli(self):
        args=cli.parser().parse_args(['batches','plan','--kind','inpaint','--machine','local',
            '--canvas',self.images[0],'--canvas',self.videos[0],'--task-only','--mask-prompt','red coat'])
        q=self.h.plan(cli.plan_request(args))
        self.assertEqual(['png','mp4'],[j['config']['output_ext'] for j in q['jobs']])
        for j in q['jobs']:
            o=j['config']['options']
            self.assertEqual('sam3',o['auto_mask'])
            self.assertEqual('red coat',o['mask_prompt'])
            self.assertNotIn('mask_id',o)
        for options in [dict(mask_prompt='  '),dict(auto_mask='sam3',mask_prompt='car',sam3_threshold=2),
                        dict(auto_mask='sam3',mask_prompt='dog',mask_id='invalid')]:
            with self.assertRaises(ValueError):
                self.plan('inpaint',{'canvas':self.images[0]},options=options)

    def test_completion_survives_later_result_updates(self):
        q=self.plan('upscale',{'images':self.images[0]})
        self.h.enqueue(q['id'])
        j=self.h.claim('local')
        self.h.update_job(j['id'],'succeeded',{})
        self.h.claim('local')
        stamp=self.h.batch(q['id'])['completed_at']
        self.assertGreaterEqual(stamp,q['created'])
        self.h.update_job(j['id'],'succeeded',{'imported':True})
        self.assertEqual(stamp,self.h.batches()[0]['completed_at'])
        other=self.plan('upscale',{'images':self.images[1]})
        self.assertIsNotNone(self.h.cancel(other['id'])['completed_at'])

    def test_motion_paths_expand_all_pairs_and_keep_request_unchanged(self):
        request=dict(kind='motion',machine='local',files={'images':self.images,'videos':self.videos},seed=42)
        before=copy.deepcopy(request);batch=self.h.plan(request)
        self.assertEqual(request,before);self.assertEqual(4,len(batch['jobs']))
        for j in batch['jobs']:
            self.assertNotIn('files',j['config']);self.assertTrue((self.h.data/'blobs'/j['config']['images'][0]['blob']).is_file());self.assertEqual(42,j['config']['seed'])
        again=self.h.plan(request);self.assertEqual(4,len(again['jobs']))
        self.assertEqual(2,len([a for a in self.h.assets('ref_pics') if a['original']]))

    def test_lip_audio_routes_to_sources_and_talking_audio_to_voices(self):
        lip=self.plan('lip',{'images':self.images,'audio':self.audio})
        self.assertEqual(4,len(lip['jobs']))
        self.assertTrue(all(self.h.asset(j['config']['source']['id'])['category']=='ref_voice' for j in lip['jobs']))
        talk=self.plan('talking_video',{'images':self.images,'audio':self.audio},options={'audio':'selected'})
        self.assertEqual(4,len(talk['jobs']))
        self.assertEqual(2,len({j['config']['options']['audio'] for j in talk['jobs']}))
        self.assertTrue(all(j['config']['options']['audio'].startswith('asset:') for j in talk['jobs']))

    def test_swap_and_character_vlm_import_into_ref_char(self):
        swap=self.plan('swap',{'images':self.images[0],'videos':self.videos[0]})
        self.assertEqual('ref_char',self.h.asset(swap['jobs'][0]['config']['images'][0]['id'])['category'])
        vlm=self.plan('character_prompt',{'images':self.images})
        self.assertEqual(1,len(vlm['jobs']));self.assertEqual(2,len(vlm['jobs'][0]['config']['images']))

    def test_native_multi_reference_combines_files_and_existing_ids(self):
        batch=self.plan('multi_reference',{'images':self.images,'videos':self.videos,'audio':self.audio},images=[self.f.image])
        self.assertEqual(1,len(batch['jobs']));c=batch['jobs'][0]['config']
        self.assertEqual(7,len(c['refs']));self.assertEqual(self.f.image,c['images'][0]['id'])

    def test_keyframes_mix_legacy_id_and_paths(self):
        batch=self.plan('keyframe_video',{'first_frames':self.images,'last_frames':self.images},options={'first_frame_id':self.f.image})
        self.assertEqual(6,len(batch['jobs']))
        self.assertTrue(all('first_frame_id' in j['config']['options'] and 'last_frame_id' in j['config']['options'] for j in batch['jobs']))

    def test_canvas_mask_facefix_and_upscale_roles(self):
        paint=self.plan('inpaint',{'videos':self.videos[0],'mask':self.images[0]},prompt='Repair the masked area.')
        c=paint['jobs'][0]['config'];self.assertEqual('ref_masks',self.h.asset(c['options']['mask_id'])['category']);self.assertEqual('ref_vids',self.h.asset(c['options']['canvas_id'])['category'])
        face=self.plan('facefix',{'images':self.images[0],'videos':self.videos[0]})['jobs'][0]['config'];self.assertEqual(face['source']['id'],face['options']['canvas_id']);self.assertEqual('sam3',face['options']['auto_mask'])
        up=self.plan('upscale',{'images':self.images[0]});self.assertEqual('png',up['jobs'][0]['config']['output_ext'])

    def test_deduplicated_paths_preserve_existing_manual_description(self):
        first=self.plan('image',{'images':[self.images[0],self.images[0]]})
        image=self.h.asset(first['jobs'][0]['config']['images'][0]['id']);self.h.asset_edit(image['id'],image['revision'],'Manually edited.','Studio.')
        second=self.plan('image',{'images':self.images[0]})
        self.assertEqual(image['id'],second['jobs'][0]['config']['images'][0]['id']);self.assertEqual('Manually edited.',self.h.asset(image['id'])['description'])

    def test_preflight_rejects_missing_path_before_any_import(self):
        with patch.object(self.h,'asset_import') as importing,self.assertRaises(FileNotFoundError):self.plan('motion',{'images':self.images,'videos':str(self.root/'missing.mp4')})
        importing.assert_not_called();self.assertEqual([],self.h.batches())

    def test_invalid_schema_roles_and_urls_do_not_import(self):
        cases=[('motion',{'audio':self.audio}),('pi_video',{'images':self.images}),('motion',{'canvas':self.images[0]}),('image',{'typo':self.images}),('image',{'images':'https://example.invalid/a.png'}),('image',{'images':'relative.png'}),('inpaint',{'canvas':self.videos}),('motion',{'images':self.audio})]
        for kind,files in cases:
            with self.subTest(kind=kind,files=files),patch.object(self.h,'asset_import') as importing,self.assertRaises((ValueError,FileNotFoundError)):self.plan(kind,files)
            importing.assert_not_called()
        self.assertEqual([],self.h.batches())

    def test_json_relative_files_use_request_directory_and_flags_append(self):
        request=self.root/'plan.json';request.write_text(json.dumps({'kind':'motion','machine':'local','images':[self.f.image],'files':{'images':['person 0.png'],'videos':['motion 0.mp4']}}),encoding='utf-8')
        args=cli.parser().parse_args(['batches','plan','--file',str(request),'--image',self.images[1],'--vram-gb','8'])
        payload=cli.plan_request(args);self.assertEqual([Path(p).resolve() for p in self.images],[Path(p).resolve() for p in payload['files']['images']]);self.assertEqual(8,payload['vram_gb'])
        batch=self.h.plan(payload);self.assertEqual(3,len(batch['jobs']))
        self.assertEqual({'8gb'},{j['config']['vram_budget'] for j in batch['jobs']})
        request.unlink()

    def test_missing_prompt_can_create_a_draft_without_changing_the_asset(self):
        image=self.root/'without-description.png';png(image,(0,128,0))
        draft=self.plan('motion',{'images':str(image),'videos':self.videos[0]},task_only=True)
        self.assertEqual('draft',draft['status'])
        c=draft['jobs'][0]['config']
        self.assertIn('<Picture 1>',c['prompt'])
        self.assertIn('sole visual source',c['prompt'])
        self.assertIn('Never copy or blend guide frames',c['prompt'])
        self.assertNotIn('<Audio 1>',c['prompt'])
        asset=self.h.asset(c['images'][0]['id'])
        self.assertEqual('',asset['description'])
        self.assertTrue(asset['task_only'])
        batch=self.plan('motion',{'images':str(image),'videos':self.videos[0]},prompt='An adult follows the motion reference.')
        self.assertEqual('draft',batch['status'])


class DirectCliTests(unittest.TestCase):
    def test_long_video_manual_windows_passes_explicit_false(self):
        code,_,err,calls=self.invoke(['batches','plan','--kind','native_long_video','--machine','local',
                                      '--no-latent-chain'])
        self.assertEqual(0,code,err)
        self.assertIs(calls.call_args.args[-1]['options']['latent_chain'],False)

    def test_segment_target_is_passed_to_the_draft_before_enhancement(self):
        code,_,err,calls=self.invoke(['batches','plan','--kind','native_long_video','--machine','local',
                                      '--seconds','20','--target-segments','3','--enhance'])
        self.assertEqual(0,code,err)
        self.assertEqual(3,calls.call_args_list[0].args[-1]['target_segments'])
        self.assertEqual('batches.enhance',calls.call_args.args[2])

    def invoke(self,argv,effects=None):
        out,err=io.StringIO(),io.StringIO()
        with patch.object(sys,'argv',['tela-hub',*argv]),contextlib.redirect_stdout(out),contextlib.redirect_stderr(err),patch.object(cli,'call',side_effect=effects,return_value={'id':'batch','status':'draft'}) as calling:
            code=cli.main()
        return code,out.getvalue(),err.getvalue(),calling

    def test_motion_pipeline_defers_render_and_preserves_parent(self):
        argv=['batches','plan','--kind','motion','--machine','local','--image','person.png','--video','ref.mp4',
              '--performer','actor on left','--align-pose','--pose-method','outline','--pose-hint','raised hand',
              '--enhance','--enhance-machine','vlm','--route','identity','--brief','red coat','--enqueue']
        draft=dict(id='original',status='draft',jobs=[dict(id='a',revision=1),dict(id='b',revision=3)])
        code,out,err,calls=self.invoke(argv,[draft,dict(id='pose')])
        self.assertEqual((0,''),(code,err))
        self.assertEqual(2,calls.call_count)
        self.assertEqual('actor on left',calls.call_args_list[0].args[-1]['performer'])
        self.assertEqual(('batches.align_pose',dict(id='original',revisions={'a':1,'b':3},method='outline',
            hint='raised hand',enhance=True,machine='vlm',route='identity',brief='red coat',auto_enqueue=True)),calls.call_args.args[2:])
        result=json.loads(out)
        self.assertEqual('original',result['id'])
        self.assertEqual('pose',result['preparation']['batch_id'])
        code,_,err,calls=self.invoke(argv,[draft,RuntimeError('No detector')])
        self.assertEqual((1,'original','align_pose',2),(code,json.loads(err)['batch_id'],json.loads(err)['phase'],calls.call_count))

    def test_every_prompt_kind_can_enhance_without_rendering(self):
        from tela_hub.catalog import catalog
        for kind,task in catalog()['tasks'].items():
            if not task['story_routes']:continue
            with self.subTest(kind=kind):
                code,out,err,calls=self.invoke(['batches','plan','--kind',kind,'--machine','local','--enhance'])
                self.assertEqual(0,code,err)
                self.assertEqual(('batches.enhance',dict(id='batch',auto_apply=True,auto_enqueue=False)),calls.call_args.args[2:])

    def test_preparation_preflight_and_pose_text_only(self):
        for kind,flags in [('swap',['--align-pose']),('lip',['--pose-priority']),('motion',['--pose-method','h3']),
                           ('image',['--route','identity']),('image',['--enhance','--route','speech']),('upscale',['--enhance'])]:
            code,_,err,calls=self.invoke(['batches','plan','--kind',kind,'--machine','local',*flags,'--enqueue'])
            self.assertEqual(1,code,err)
            calls.assert_not_called()
        code,_,err,calls=self.invoke(['batches','plan','--kind','motion','--machine','local','--no-pose-priority','--enhance','--enqueue'])
        self.assertEqual(0,code,err)
        self.assertFalse(calls.call_args_list[0].args[-1]['pose_priority'])
        self.assertTrue(calls.call_args.args[-1]['auto_enqueue'])

    def test_flags_plan_without_ids_or_json_file(self):
        code,out,err,calling=self.invoke(['batches','plan','--kind','lip','--machine','gb10','--image','person.png','--audio','speech.wav','--prompt','Speak naturally.'])
        self.assertEqual((0,''),(code,err));op,payload=calling.call_args.args[2:]
        self.assertEqual('batches.plan',op);self.assertEqual('lip',payload['kind'])
        self.assertEqual(str(Path('person.png').resolve()),payload['files']['images'][0]);self.assertNotIn('images',payload)

    def test_enqueue_is_opt_in_and_failure_reports_existing_batch_id(self):
        argv=['batches','plan','--kind','image','--machine','local','--prompt','A landscape.','--enqueue']
        code,out,err,calling=self.invoke(argv,[{'id':'created','status':'draft'},{'id':'created','status':'queued'}])
        self.assertEqual(0,code);self.assertEqual('queued',json.loads(out)['status']);self.assertEqual(('batches.enqueue',{'id':'created'}),calling.call_args.args[2:])
        code,out,err,calling=self.invoke(argv,[{'id':'created','status':'draft'},RuntimeError('Connection lost')])
        self.assertEqual((1,''),(code,out));self.assertEqual('created',json.loads(err)['batch_id']);self.assertEqual(2,calling.call_count)

    def test_json_plan_preparation_uses_service_operations(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'request.json'
            request=dict(machine='local',kind='motion',align_pose=True,pose_method='h3',enhance=True,brief='rain')
            path.write_text(json.dumps(request),encoding='utf-8')
            code,out,err,calls=self.invoke(['batches','plan','--file',str(path)],[dict(id='draft',jobs=[dict(id='j',revision=1)]),dict(id='p')])
            self.assertEqual(0,code,err)
            self.assertEqual(dict(machine='local',kind='motion'),calls.call_args_list[0].args[-1])
            self.assertEqual(('batches.align_pose',dict(id='draft',revisions={'j':1},method='h3',brief='rain',enhance=True,auto_enqueue=False)),calls.call_args.args[2:])
            path.write_text(json.dumps(dict(request,align_pose='false')),encoding='utf-8')
            code,_,_,calls=self.invoke(['batches','plan','--file',str(path)])
            self.assertEqual(1,code)
            calls.assert_not_called()

    def test_generic_call_resolves_json_file_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'plan.json';path.write_text(json.dumps({'kind':'image','machine':'local','files':{'images':'relative.png'}}),encoding='utf-8-sig')
            for argv in (['call','batches.plan','--file',str(path)],['call','batches.plan','@'+str(path)]):
                code,_,err,calling=self.invoke(argv);self.assertEqual((0,''),(code,err));self.assertEqual((Path(temp)/'relative.png').resolve(),Path(calling.call_args.args[-1]['files']['images'][0]).resolve())

    def test_missing_kind_and_machine_are_json_errors_without_dispatch(self):
        code,out,err,calling=self.invoke(['batches','plan','--image','a.png']);self.assertEqual((1,''),(code,out));self.assertIn('kind',json.loads(err)['error']);calling.assert_not_called()

if __name__=='__main__':unittest.main()
