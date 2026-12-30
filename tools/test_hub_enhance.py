"""Prompt enhancement contracts. No dependency on GPUs, SSH, or external models."""
import json
import unittest
from unittest.mock import Mock,patch
from pathlib import Path

import test_tela_hub as fixtures
from batch_render import template_prompt
from tela_hub import enhance_worker as w
from tela_hub.catalog import catalog
from tela_hub.core import Hub
from tela_hub.service import Service
from tela_hub.story_skills import ROUTES
from tela_hub.transport import BUNDLE
from vlm_prompts import LocalVLM, settings
from tela_hub.motion_muse import Muse, answer


class EnhancementTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.HubTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.h=self.f.h
        self.service=Service(self.h)
        self.second=self.f.add_asset('ref_pics','second.png','e'*64+'.png')
        self.b=self.f.plan(images=[self.f.image,self.second],seed=42)

    def propose(self,b,prompts=None,auto_apply=True):
        q=self.service.call('batches.enhance',dict(id=b['id'],auto_apply=auto_apply))
        worker=self.h.claim('local')
        self.assertEqual(worker['id'],q['jobs'][0]['id'])
        self.h.update_job(worker['id'],'succeeded',dict(suggestions=[
            dict(id=j['id'],prompts=prompts or ['proposal '+str(i)]) for i,j in enumerate(b['jobs'])]))
        self.h.claim('local')
        return self.h.batch(b['id'])

    def test_auto_enqueue_only_complete_unchanged_batch(self):
        k=self.b['id']
        with self.assertRaises(ValueError):self.h.enhance(k,auto_apply=False,auto_enqueue=True)
        with self.assertRaises(ValueError):self.h.enhance(k,ids=[self.b['jobs'][0]['id']],auto_enqueue=True)
        self.service.call('batches.enhance',dict(id=k,auto_enqueue=True))
        worker=self.h.claim('local')
        remote=dict(suggestions=[dict(id=j['id'],prompts=['improved']) for j in self.b['jobs']])
        Hub(self.h.data).update_job(worker['id'],'succeeded',remote)
        self.assertEqual('queued',self.h.batch(k)['status'])
        for j in self.h.batch(k)['jobs']:
            self.assertEqual('queued',j['status'])
            self.assertEqual('improved',j['config']['prompt'])

    def test_auto_enqueue_waits_for_all_workers_and_respects_edits(self):
        images=[self.f.add_asset('ref_pics',str(i)+'.png',format(i+100,'064x')+'.png') for i in range(9)]
        batch=self.f.plan(images=images,seed=42)
        workers=self.h.enhance(batch['id'],auto_enqueue=True)['jobs']
        self.assertEqual(2,len(workers))
        for i,worker in enumerate(workers):
            self.assertEqual(self.h.claim('local')['id'],worker['id'])
            remote=dict(suggestions=[dict(id=t['id'],prompts=['updated']) for t in worker['config']['items']])
            self.h.update_job(worker['id'],'succeeded',remote)
            draft=self.h.batch(batch['id'])
            self.assertEqual('draft',draft['status'])
            if not i:
                first=draft['jobs'][0]
                self.h.job_edit(first['id'],first['revision'],prompt='manual')
        self.assertEqual('manual',draft['jobs'][0]['config']['prompt'])

    def test_optional_vlm_never_blocks_manual_drafts(self):
        from tela_hub import agent
        m=self.h.machine('local')
        m.update(vlm_enabled=False,vlm_python='',comfy_root='')
        self.h.machine_save(m)
        with patch.object(agent.subprocess,'run',return_value=Mock(returncode=0,stdout='ok',stderr='')) as run,patch.object(agent.subprocess,'check_output',return_value='gpu'):
            report=agent.rpc(self.h.data,dict(action='doctor',machine=self.h.machine('local')))
            self.assertEqual(4,run.call_count)
            self.assertTrue(report['ok'])
            self.assertFalse(report['vlm_ready'])
            missing=agent.rpc(self.h.data,dict(action='doctor',machine=dict(m,vlm_enabled=True,root=str(self.h.data/'unconfigured'))))
            self.assertTrue(missing['ok'])
            self.assertFalse(missing['vlm_ready'])
        with self.assertRaisesRegex(ValueError,'Optional VLM'):self.h.enhance(self.b['id'])
        with self.assertRaisesRegex(ValueError,'Optional VLM'):self.f.plan(kind='motion_prompt')
        self.assertEqual('queued',self.h.enqueue(self.b['id'])['status'])
        self.assertEqual('Manual',self.f.plan(kind='multi_reference',prompt='Manual')['jobs'][0]['config']['prompt'])

    def test_kyoto_previs_script_and_reference_roles(self):
        from tela_hub.service import SAMPLES
        prompt=(SAMPLES/'prompt.txt').read_text(encoding='utf-8')
        self.assertTrue(w.previs(dict(kind='multi_reference',prompt=prompt)))
        self.assertFalse(w.previs(dict(kind='multi_reference',prompt='A 3D animated film')))
        lines=w.LINE.findall(prompt)
        self.assertEqual(len(lines),7)
        got=w.normalize(prompt,'Ref2VA',dict(Video=1,Picture=1,Audio=1),20,prompt,kind='multi_reference')
        self.assertEqual(lines,w.LINE.findall(got))
        with self.assertRaises(ValueError):w.restore_lines(prompt.replace(lines[1],lines[0]),lines)

    def test_partial_enhancement_does_not_auto_enqueue(self):
        self.h.enhance(self.b['id'],auto_enqueue=True)
        w=self.h.claim('local')
        self.h.update_job(w['id'],'succeeded',dict(suggestions=[dict(id=self.b['jobs'][0]['id'],prompts=['improved'])]))
        self.assertEqual('draft',self.h.batch(self.b['id'])['status'])

    def test_uncaptioned_visual_draft(self):
        with self.h.db(True) as db:
            db.execute("UPDATE assets SET description='' WHERE id=?",(self.f.image,))
        with self.assertRaises(ValueError):self.f.plan(visual_draft=False)
        b=self.f.plan()
        self.assertIn('<Picture 1>',b['jobs'][0]['config']['prompt'])
        self.assertEqual('queued',self.h.enhance(b['id'])['status'])

    def test_shot_media_is_local(self):
        assets={k:self.h.asset(k) for k in (self.f.image,self.second)}
        with patch.object(w,'image_url',side_effect=lambda p:p.name):
            media,counts,mode=w.shot_inputs(dict(output='mp4',shared=[],audio='none',refmods=[]),
                dict(first_frame='prev',last_frame='asset:'+self.second),assets,Path('.'))
        self.assertEqual('FL2VA',mode)
        self.assertEqual(2,counts['Picture'])
        self.assertIsNone(media[0][1])
        self.assertEqual(assets[self.second]['blob'],media[1][1])

    def test_coverage(self):
        tasks=catalog()['tasks']
        supported={k for k,v in tasks.items() if v.get('adapter')=='segments' or
                   set(v.get('form',{}).get('fields',[])) & {'prompt','shots','designer'}}
        self.assertEqual(supported,set(ROUTES))
        for k in supported:
            choices=tasks[k]['story_routes']
            self.assertGreaterEqual(len(choices),4)
            self.assertTrue(all((c['id']=='magic' or c['label'].startswith('故事-')) and c['label_en'] for c in choices))
            self.assertEqual(k in ('ideogram','ideogram_edit'),any(c['id']=='magic' for c in choices))

    def test_designer_enhances_only_appearance_note(self):
        b=self.h.plan(dict(kind='character_designer',machine='local',images=[self.f.image],image_count=1,prompt='Blue hat.'))
        original=b['jobs'][0]['config']['prompt']
        worker=self.h.enhance(b['id'])['jobs'][0]
        cfg=worker['config']
        self.h.claim('local')
        with patch.object(w,'image_url',return_value='image'),patch.object(w,'ask',side_effect=['hat','plan','Blue felt hat.']):
            proposal=w.enhance_one(None,cfg['items'][0],cfg,self.h.data,Mock())
        self.h.update_job(worker['id'],'succeeded',dict(suggestions=[proposal]))
        c=self.h.batch(b['id'])['jobs'][0]['config']
        self.assertEqual(original.removesuffix('Blue hat.')+'Blue felt hat.',c['prompt'])
        self.assertEqual('Blue felt hat.',c['sheet_note'])

    def test_pair_selection_and_snapshot(self):
        k=self.b['id']
        j=self.b['jobs'][1]
        b=self.h.enhance(k,ids=[j['id']],route='performance',brief='Focus on the lead')
        self.assertEqual('queued',b['status'])
        cfg=b['jobs'][0]['config']
        self.assertEqual({self.second,self.f.source},set(cfg['asset_map']))
        self.assertEqual(b['id'],Hub(self.h.data).batch(k)['jobs'][1]['enhancement']['batch'])
        self.assertNotIn('machine',cfg['items'][0])
        self.assertIn('enhance_worker.py',BUNDLE)
        self.assertTrue((self.h.data/'bundles'/cfg['machine']['bundle']/'story_skills.py').is_file())
        with self.assertRaises(ValueError):self.h.enhance(k)
        self.assertEqual(2,len(self.h.batches()))
        with self.assertRaises(ValueError):self.h.enhance(k,route='comedy18')

    def test_auto_apply_survives_restart_and_dispatches_new_prompts(self):
        k=self.b['id']
        q=self.service.call('batches.enhance',dict(id=k))
        self.assertTrue(q['jobs'][0]['config']['auto_apply'])
        with self.assertRaisesRegex(ValueError,'Wait for'):
            self.h.enqueue(k)
        worker=self.h.claim('local')
        hub=Hub(self.h.data)
        remote=dict(suggestions=[dict(id=j['id'],prompts=['new '+str(i)]) for i,j in enumerate(self.b['jobs'])])
        hub.update_job(worker['id'],'collecting',remote)
        self.assertEqual(1,hub.batch(k)['jobs'][0]['revision'])
        hub.update_job(worker['id'],'succeeded',remote)
        hub.update_job(worker['id'],'succeeded',remote)
        draft=hub.batch(k)
        self.assertEqual('draft',draft['status'])
        for i,j in enumerate(draft['jobs']):
            self.assertTrue(j['enhancement']['applied'])
            self.assertFalse(j['enhancement']['stale'])
            self.assertEqual(2,j['revision'])
            self.assertEqual('new '+str(i),j['config']['prompt'])
            self.assertEqual(42,j['config']['seed'])
        hub.claim('local')
        hub.enqueue(k)
        self.assertEqual('new 0',hub.claim('local')['config']['prompt'])

    def test_auto_apply_preserves_edits_and_partial_success(self):
        k=self.b['id']
        a,b=self.b['jobs']
        with self.assertRaises(ValueError):self.h.enhance(k,auto_apply='false')
        w=self.h.enhance(k)['jobs'][0]
        self.h.job_edit(a['id'],a['revision'],prompt='manual')
        self.h.update_job(w['id'],'succeeded',dict(suggestions=[
            dict(id=a['id'],prompts=['stale']),dict(id=b['id'],prompts=['new'])]))
        x,y=self.h.batch(k)['jobs']
        self.assertTrue(x['enhancement']['stale'])
        self.assertEqual('manual',x['config']['prompt'])
        self.assertEqual('new',y['config']['prompt'])
        w=self.h.enhance(k)['jobs'][0]
        self.h.update_job(w['id'],'failed',dict(suggestions=[
            dict(id=a['id'],prompts=['valid']),dict(id=b['id'],error='failed')]))
        x,y=self.h.batch(k)['jobs']
        self.assertTrue(x['enhancement']['applied'])
        self.assertEqual('valid',x['config']['prompt'])
        self.assertFalse(y['enhancement']['applied'])
        self.assertEqual('new',y['config']['prompt'])

    def test_auto_apply_skips_invalid_and_skipped_items(self):
        a,b=self.b['jobs']
        w=self.h.enhance(self.b['id'])['jobs'][0]
        self.h.job_stop(a['id'],a['revision'])
        self.h.update_job(w['id'],'succeeded',dict(suggestions=[
            dict(id=a['id'],prompts=['late']),dict(id=b['id'],prompts=[''])]))
        x,y=self.h.batch(self.b['id'])['jobs']
        self.assertEqual(a['config'],x['config'])
        self.assertEqual(b['config'],y['config'])
        self.assertIn('error',y['enhancement']['result'])

    def test_apply_only_reviewed(self):
        b=self.propose(self.b,auto_apply=False)
        self.assertEqual(self.b['jobs'][0]['config'],b['jobs'][0]['config'])
        j=b['jobs'][1]
        with self.assertRaises(ValueError):
            self.h.apply_enhancements(b['id'],[j['id']],{j['id']:'replaced'})
        applied=self.service.call('batches.apply_enhancements',dict(id=b['id'],ids=[j['id']]))
        self.assertEqual('draft',applied['status'])
        self.assertEqual(1,applied['jobs'][0]['revision'])
        self.assertEqual('proposal 1',applied['jobs'][1]['config']['prompt'])
        self.assertEqual(42,applied['jobs'][1]['config']['seed'])
        with self.assertRaises(ValueError):self.h.apply_enhancements(b['id'],[j['id']])

    def test_concurrent_edit_and_enqueue(self):
        b=self.propose(self.b,auto_apply=False)
        j=b['jobs'][1]
        self.h.job_edit(j['id'],j['revision'],prompt='manual')
        with self.assertRaises(ValueError):self.h.apply_enhancements(b['id'])
        self.assertEqual(self.b['jobs'][0]['config'],self.h.job(b['jobs'][0]['id'])['config'])
        self.assertEqual('manual',self.h.job(j['id'])['config']['prompt'])
        self.h.enqueue(b['id'])
        with self.assertRaises(ValueError):self.h.enhance(b['id'])
        with self.assertRaises(ValueError):self.h.apply_enhancements(b['id'])

    def test_skips_and_wrong_batch(self):
        j=self.b['jobs'][0]
        self.h.job_stop(j['id'],j['revision'])
        with self.assertRaises(ValueError):self.h.enhance(self.b['id'],ids=[j['id']])
        with self.assertRaises(ValueError):self.h.enhance(self.b['id'],ids=['other'])
        self.assertEqual(1,len(self.h.enhance(self.b['id'])['jobs'][0]['config']['items']))

    def test_storyboard_only_replaces_prompts(self):
        shots=[dict(prompt='A',seconds=4),dict(prompt='B',first_frame='prev',seconds=5)]
        b=self.h.plan(dict(kind='storyboard',machine='local',options=dict(shots=shots)))
        before=b['jobs'][0]['config']['options']['shots']
        after=self.propose(b,['first','second'])['jobs'][0]['config']['options']['shots']
        self.assertEqual([dict(s,prompt=p) for s,p in zip(before,['first','second'])],after)

    def test_window_prompt_geometry_and_validation(self):
        from tela_hub.continuity import window_lengths,scene_geometry
        for count in range(1,20):
            for seconds in (1,4,5,15,24):
                frames,options=scene_geometry([dict(seconds=seconds)]*count)
                lengths=window_lengths(frames,options)
                self.assertEqual((count,frames),(len(lengths),sum(lengths)))
        request=dict(machine='local',kind='native_long_video',seconds=20,options={'latent_chain':False})
        with self.h.db(True) as db:
            db.execute("UPDATE machines SET health=json_set(health,'$.gpu_total_mib',32768)")
        script='Blue coat.\n'+'\n'.join(f'[Chunk {i}]\nBeat {i}' for i in range(1,6))
        c=self.h.plan(dict(request,prompt=script))['jobs'][0]['config']
        self.assertEqual([141,85,85,85,85],window_lengths(c['frames'],c['options']))
        self.assertEqual(5,c['prompt'].count('Blue coat.'))
        self.assertNotIn('[Chunk',c['prompt'])
        for wrong in ('a ||   || b','a||b','[Chunk 1] inline',script.replace('Chunk 3','Chunk 1'),'<d>repeat</d>\n'+script,script+'\n[Chunk 6]'):
            with self.assertRaises(ValueError):self.h.plan(dict(request,prompt=wrong))
        with self.assertRaisesRegex(ValueError,'target_segments'):
            self.h.plan(dict(request,target_segments=4,prompt='a || b'))

    def test_single_story_enhances_to_native_windows_before_enqueue(self):
        with self.h.db(True) as db:
            db.execute("UPDATE machines SET health=json_set(health,'$.gpu_total_mib',32768)")
        line='<d>[Chinese]鑰匙給你。</d>'
        b=self.h.plan(dict(machine='local',kind='native_long_video',seconds=20,target_segments=5,options={'latent_chain':False},prompt='A complete plot.'))
        self.assertTrue(b['jobs'][0]['window_plan']['shared'])
        self.h.enhance(b['id'],brief='The entire brief. '+line,auto_enqueue=True)
        worker=self.h.claim('local')
        cfg=worker['config']
        item=cfg['items'][0]
        self.assertEqual([141,85,85,85,85],item['plan_frames'])
        beats=['She approaches.','She sets the key down. '+line,'He looks at it.','He takes it.','She smiles.']
        plan='setting: Blue coat.\noverall_soundscape: Wind.\nnon_diegetic_music: N/A\n'+'\n'.join(f'[Chunk {i}]\n{beat}' for i,beat in enumerate(beats,1))
        answers=['integrated_multimodal_description: [Shot 1] Blue coat.\n'+beat+
                 '\noverall_soundscape: Wind.\nnon_diegetic_music: N/A' for beat in beats]
        with patch.object(w,'ask',return_value=plan.replace(line,'[[HUB_LINE_1]]')) as ask:
            result=w.enhance_one(None,item,cfg,self.h.data,Mock())
        self.assertEqual(1,ask.call_count)
        self.assertIn('16.50–20.04s',ask.call_args.args[1])
        self.h.update_job(worker['id'],'succeeded',dict(suggestions=[result]))
        final=self.h.batch(b['id'])['jobs'][0]
        self.assertEqual('queued',final['status'])
        self.assertFalse(final['window_plan']['shared'])
        self.assertEqual(5,final['window_plan']['prompts'])
        self.assertEqual([answer.replace('\noverall','\n\noverall').replace('\nnon_diegetic','\n\nnon_diegetic')
                          for answer in answers],final['config']['prompt'].split('\n||\n'))

    def test_auto_story_locks_character_voices_after_object_reference(self):
        item=dict(id='job',kind='native_long_video',output='mp4',controls={},audio='generate',has_audio=None,
                  reference_numbers={'car':'<Picture 1>','driver':'<Picture 2>','guest':'<Picture 3>',
                                     'driver~voice':'<Audio 1>','guest~voice':'<Audio 2>'},
                  plan_frames=[141,102],prompt='Drive away.')
        plan=('setting: <Picture 1> car, <Picture 2> driver, <Picture 3> guest.\n'
              'overall_soundscape: Wind.\nnon_diegetic_music: N/A\n[Chunk 1]\nDriver sits.\n[Chunk 2]\n5.88–10.12s: Guest waves at 0.2s.')
        with patch.object(w,'ask',side_effect=[plan.replace('driver','driver <Audio 2>'),plan]):
            result=w.plan_windows(None,item,dict(brief='',route='auto'),[],dict(Picture=3,Video=0,Audio=2),Mock())
        a,b=result['prompts'][0].split('\n||\n')
        self.assertNotIn('sits',b)
        self.assertNotIn('5.88',b)
        self.assertIn('Guest waves at 0.2s',b)
        self.assertNotIn('waves',a)
        for prompt in (a,b):
            self.assertIn('<Audio 1> reference voice for the character in <Picture 2>',prompt)
            self.assertIn('<Audio 2> reference voice for the character in <Picture 3>',prompt)

    def test_bad_window_plan_or_single_proposal_never_auto_queues(self):
        b=self.h.plan(dict(machine='local',kind='native_long_video',seconds=10,prompt='Move to the door.'))
        self.h.enhance(b['id'],auto_enqueue=True)
        worker=self.h.claim('local')
        cfg=worker['config']
        item=cfg['items'][0]
        with patch.object(w,'ask',return_value='[Chunk 1]\nReplay\n[Chunk 2]\nReplay'):
            with self.assertRaisesRegex(ValueError,'distinct'):
                w.enhance_one(None,item,cfg,self.h.data,Mock())
        self.h.update_job(worker['id'],'succeeded',dict(suggestions=[dict(id=item['id'],prompts=['Replay'])]))
        final=self.h.batch(b['id'])['jobs'][0]
        self.assertEqual('draft',final['status'])
        self.assertTrue(final['window_plan']['shared'])
        self.assertIn('2',final['enhancement']['result']['error'])

    def test_per_window_enhancement_hands_off_state_without_repeating_dialogue(self):
        line='<d>[English] Take it.</d>'
        b=self.h.plan(dict(machine='local',kind='native_long_video',frames=243,
                          prompt='A brass key.\n[Chunk 1]\nSet it down. '+line+'\n[Chunk 2]\nLook at it.'))
        cfg=self.h.enhance(b['id'])['jobs'][0]['config']
        item=cfg['items'][0]
        self.assertEqual([141,102],[x['frames'] for x in item['windows']])
        def answer(text):
            return 'integrated_multimodal_description: [Shot 1] '+text+'\noverall_soundscape: Wind.\nnon_diegetic_music: N/A'
        with patch.object(w,'ask',side_effect=['plan',answer('Key rests on the desk. '+line),'plan',answer('Looks down.')]) as ask:
            result=w.enhance_one(None,item,cfg,self.h.data,Mock())
        final=ask.call_args.args[1]
        self.assertIn('Key rests on the desk.',final)
        self.assertNotIn('Take it.',final)
        self.assertEqual(1,result['prompts'][0].count(line))
        self.assertEqual(1,result['prompts'][0].count('||'))
        with patch.object(w,'ask',side_effect=['plan',answer('Key rests on the desk. '+line),'plan',answer('Looks down. '+line)]):
            with self.assertRaisesRegex(ValueError,'repeated dialogue'):
                w.enhance_one(None,item,cfg,self.h.data,Mock())

    def test_text_and_frame_modes(self):
        for kind,opts,expected in [('image',{},'T2I'),('pi_video',{},'T2VA'),
            ('keyframe_video',dict(first_frame_id=self.f.image),'I2VA'),
            ('keyframe_video',dict(last_frame_id=self.f.image),'L2VA'),
            ('keyframe_video',dict(first_frame_id=self.f.image,last_frame_id=self.f.image),'FL2VA')]:
            b=self.h.plan(dict(kind=kind,machine='local',options=opts))
            c=self.h.enhance(b['id'])['jobs'][0]['config']
            with patch.object(w,'image_url',return_value='image'):
                media,counts,_=w.inputs(c['items'][0],c['asset_map'],self.h.data)
            self.assertEqual(expected,w.mode_for(c['items'][0],counts))
            if expected=='FL2VA':self.assertEqual(2,len(media))

    def test_sampling_uses_video_duration_even_when_audio_runs_longer(self):
        meta=dict(format=dict(duration='6.871701'),streams=[
            dict(codec_type='audio',duration='6.871701'),
            dict(codec_type='video',duration='6.733333')])
        with patch.object(w,'media_command',side_effect=lambda args:json.dumps(meta)):
            self.assertEqual(w.inspect_clip('video.mp4'),(6.733333,True))
            meta['streams'][1]['duration']='N/A'
            self.assertEqual(w.inspect_clip('video.mp4'),(6.871701,True))
            meta['streams'][1].update(duration='0.04',disposition=dict(attached_pic=1))
            self.assertEqual(w.inspect_clip('audio.mp3'),(6.871701,True))
            meta['format']={}
            self.assertEqual(w.inspect_clip('audio.mp3'),(6.871701,True))

    def test_tail_sample_recovers_from_ffmpeg_error_and_empty_pipe(self):
        err=w.subprocess.CalledProcessError(4294967274,'ffmpeg',stderr=b'encoder error')
        for response in (err,b''):
            with patch.object(w,'media_command',side_effect=[response,b'picture']) as run:
                when,url=w.frame('clip.mp4',6.752)
                self.assertEqual(when,6.502)
                self.assertTrue(url.startswith('data:image/jpeg;base64,'))
                self.assertEqual(['6.752','6.502'],[c.args[0][4] for c in run.call_args_list])
        with patch.object(w,'media_command',side_effect=err) as run:
            with self.assertRaisesRegex(ValueError,'encoder error'):
                w.frame('bad.mp4',0)
            self.assertEqual(1,run.call_count)

    def test_ref2va_samples_and_sound(self):
        cfg=self.h.enhance(self.b['id'])['jobs'][0]['config']
        with patch.object(w,'inspect_clip',return_value=(10,True)),patch.object(w,'frame',side_effect=lambda path,t:(t,'frame')), \
             patch.object(w,'pauses',return_value='start=1'),patch.object(w,'image_url',return_value='image'):
            media,counts,duration=w.inputs(cfg['items'][0],cfg['asset_map'],self.h.data)
        self.assertEqual((6,10),(len(media),duration))
        self.assertIn('start=1',media[1][0])
        self.assertEqual(dict(Picture=1,Video=1,Audio=1),counts)

    def test_motion_reuses_source_evidence_without_rewatching_or_rewriting(self):
        cfg=self.h.enhance(self.b['id'])['jobs'][0]['config']
        for asset in cfg['asset_map'].values():
            (self.h.data/asset['blob']).write_bytes(asset['id'].encode())
        settings_for_cache=settings({},'motion',False)
        folder=self.h.data/'evidence'
        def answer(engine, instruction, media, budget):
            if instruction==w.PICTURE_FACTS:
                return '{"subject":"Cat","scene":"Park"}'
            self.assertTrue(instruction.startswith(w.MOTION_FACTS))
            return '{"visible":[true,true,true],"motion":"Raises hand."}'
        with patch.object(w,'inspect_clip',return_value=(20,True)) as inspect, \
             patch.object(w,'frame',side_effect=lambda p,t:(t,'frame')) as frame, \
             patch.object(w,'pauses',return_value='start=1') as pauses, \
             patch.object(w,'image_url',side_effect=lambda p:p.name),patch.object(w,'ask',side_effect=answer) as ask:
            for item in cfg['items']:
                result=w.enhance_one(None,item,cfg,self.h.data,Mock(),w.EvidenceCache(folder,settings_for_cache))
                self.assertIn('[Motion 2 @240-480]',result['prompts'][0])
            self.assertEqual([1,3,3,1],[len(c.args[2]) for c in ask.call_args_list])
            self.assertEqual(ask.call_args_list[1].args[2][-1],ask.call_args_list[2].args[2][0])
            self.assertEqual(1,inspect.call_count)
            self.assertEqual(5,frame.call_count)
            pauses.assert_not_called()
            ask.reset_mock()
            w.enhance_one(None,item,cfg,self.h.data,Mock(),w.EvidenceCache(folder,settings_for_cache))
            ask.assert_not_called()
            changed=dict(settings_for_cache,max_tokens=512)
            w.enhance_one(None,cfg['items'][0],cfg,self.h.data,Mock(),w.EvidenceCache(folder,changed))
            self.assertEqual(3,ask.call_count)
            self.assertEqual(5,frame.call_count)

    def test_motion_guards_and_options(self):
        self.assertTrue(self.b['jobs'][0]['config']['motion_tail'])
        self.assertFalse(self.f.plan(motion_tail=False)['jobs'][0]['config']['motion_tail'])
        with self.assertRaisesRegex(ValueError,'motion_tail'):
            self.f.plan(kind='swap',motion_tail=True)
        cfg=self.h.enhance(self.b['id'],route='muse')['jobs'][0]['config']
        self.assertTrue(cfg['items'][0]['motion_performer'])
        for bad in ('{}','broken','{"visible":[false,false,false],"motion":"Jump"}',
                    '{"visible":[true,false,false],"motion":"Run"}',
                    '{"visible":[true,true,true],"motion":"[Motion 2] Run"}'):
            with patch.object(w,'ask',return_value=bad):
                self.assertEqual(w.FOLLOW_GUIDE,w.motion_facts(None,None,'task',[]))

    def test_evidence_cache_rejects_corruption_and_changed_media(self):
        path=self.h.data/'clip.mp4'
        path.write_bytes(b'first clip')
        folder=self.h.data/'evidence'
        cfg=settings({},'motion',False)
        produce=Mock(return_value='sample')
        cache=w.EvidenceCache(folder,cfg)
        cache.sample('frame',path,dict(when=0),produce)
        self.assertEqual(1,produce.call_count)
        for record in (folder/'frame').glob('*.json'):
            record.write_text('{corrupt',encoding='utf-8')
        w.EvidenceCache(folder,cfg).sample('frame',path,dict(when=0),produce)
        self.assertEqual(2,produce.call_count)
        path.write_bytes(b'different clip')
        cache.sample('frame',path,dict(when=0),produce)
        cache.sample('frame',path,dict(when=5),produce)
        self.assertEqual(4,produce.call_count)

    def test_text_only_without_attached_picture(self):
        b=self.h.plan(dict(kind='image',machine='local',prompt='Poster'))
        c=self.h.enhance(b['id'])['jobs'][0]['config']
        with patch.object(w,'ask',side_effect=['Composition','Describe a poster.']) as ask:
            r=w.enhance_one(None,c['items'][0],c,self.h.data,Mock())
        self.assertEqual([1536,2304],[i.args[3] for i in ask.call_args_list])
        self.assertEqual('layout',r['route'])
        self.assertEqual(['T2I'],r['modes'])


class PromptTests(unittest.TestCase):
    def test_segment_templates_pass_enhancement_checks(self):
        for kind in ('motion','swap','lip'):
            for audio in ([True] if kind=='lip' else [False,True]):
                with self.subTest(kind=kind,audio=audio):
                    raw=template_prompt(kind,'A cat','the guide',audio,'An empty studio')
                    counts=dict(Picture=1,Video=int(kind!='lip'),Audio=int(audio))
                    w.normalize(raw,'Ref2VA',counts,10,'')
                    self.assertNotRegex(raw.lower(),r'subtitles?|overlays?|captions?')
                    self.assertEqual(audio,'<Audio 1>' in raw)

    def test_legacy_motion_missing_video_in_definitions(self):
        raw=('subject_definitions: <Subject 1> from <Picture 1>\n<Audio 1>: Original sound.\n'
             'summary: [reference generation] Follow the guide.\n'
             'retention_analysis: <Video 1> motion attribute_transfer.\n'
             'detailed_description: [Shot 1] A cat walks.\noverall_soundscape: Original.\nnon_diegetic_music: N/A')
        counts=dict(Picture=1,Video=1,Audio=1)
        item=dict(id='one',kind='motion',controls={},output='mp4',audio='generate',has_audio=True,
                  frames=None,chunk=12,prompt=raw,size='810x1440',refmods=[])
        config=dict(route='auto',brief='',asset_map={})
        with patch.object(w,'inputs',return_value=([('guide',None)],counts,10)), \
             patch.object(w,'ask',side_effect=['inventory','plan',raw,raw]) as ask:
            result=w.enhance_one(None,item,config,Path('.'),Mock())
        self.assertEqual(3,ask.call_count)
        definitions=result['prompts'][0].split('summary:')[0]
        for label in ('<Picture 1>','<Video 1>','<Audio 1>'):
            self.assertEqual(1,definitions.count(label))
        self.assertIn('fully_copy',ask.call_args.args[1])
        with self.assertRaisesRegex(ValueError,'<Video 1>.*subject_definitions'):
            w.normalize(raw,'Ref2VA',counts,10,'')
        with self.assertRaisesRegex(ValueError,'Unavailable Video 2'):
            w.normalize(raw.replace('<Video 1>','<Video 2>'),'Ref2VA',counts,10,'')

    def test_spoken_lines_only_in_shots_and_only_as_often_as_supplied(self):
        line='<d>[Chinese] 字幕呢？</d>'
        raw=('integrated_multimodal_description: [Shot 1] (S1) '+line+
             '\noverall_soundscape: Wind.\nnon_diegetic_music: N/A')
        self.assertIn(line,w.normalize(raw,'T2VA',{},5,line))
        twice=raw.replace(line,line+' (S1) '+line)
        self.assertIn(line,w.normalize(twice,'T2VA',{},5,line+line))
        for bad,source in [(twice,line),(raw,line+line),(raw.replace('Wind.',line),line),
                           (raw.replace(line,'').replace('Wind.',line),line)]:
            with self.subTest(bad=bad,source=source),self.assertRaisesRegex(ValueError,'dialogue'):
                w.normalize(bad,'T2VA',{},5,source)

    def test_locked_script_and_clean_repair(self):
        a='<d>[Chinese] 你好。<scenetrans></d>'
        b='<d>[English] Good morning.</d>'
        ids='(S1) [[HUB_LINE_1]] (S2) [[HUB_LINE_2]]'
        script='(S1) '+a+' (S2) '+b
        self.assertEqual(script,w.restore_lines(ids,[a,b]))
        self.assertEqual(script,w.restore_lines(script.replace('] ',']').replace('<scenetrans>',''),[a,b]))
        for bad in [ids.replace('2]]','1]]'),ids.replace('1]]','3]]'),a,b+a,a+a,script.replace('好','壞'),script+b]:
            with self.assertRaisesRegex(ValueError,'dialogue'):w.restore_lines(bad,[a,b])
        item=dict(id='one',kind='multi_reference',controls={},output='mp4',audio='generate',
                  has_audio=None,frames=120,chunk=None,prompt=script,size='810x1440',refmods=[],
                  assets=[],shared=[],story_ref={'name':'test'})
        raw=('integrated_multimodal_description: [Shot 1] '+ids+
             '\noverall_soundscape: Wind.\nnon_diegetic_music: N/A')
        with patch.object(w,'ask',side_effect=['plan','bad previous message',raw]) as ask:
            result=w.enhance_one(None,item,dict(route='scene',brief='',asset_map={}),Path('.'),Mock())
        self.assertNotIn('bad previous message',ask.call_args.args[1])
        self.assertIn('[[HUB_LINE_1]]',ask.call_args.args[1])
        self.assertIn(script,result['prompts'][0])

    def test_talking_template_has_no_example_speech(self):
        self.assertNotIn('<d>',catalog()['tasks']['talking_video']['prompt_template'])

    def test_sound_policy_matches_connected_inputs(self):
        for audio,has_audio,n,expected,rule in [
            ('generate',True,1,'locked','fully_copy'),('generate',False,0,'silent','Silent'),
            ('asset:voice',None,1,'locked','fully_copy'),('forced',None,1,'locked','fully_copy'),
            ('none',None,0,'silent','Silent'),('generate',None,0,'generate','No audio input'),
            ('generate',None,1,'generate','timbre only')]:
            with self.subTest(audio=audio,has_audio=has_audio,n=n):
                mode,policy=w.sound_policy(audio,has_audio,dict(Audio=n))
                self.assertEqual(expected,mode)
                self.assertIn(rule,policy)
                if mode=='generate':
                    self.assertIn('<scenetrans>',policy)
                else:
                    self.assertNotIn('<d>',policy)
        line='<d>[English] Hello.</d>'
        raw=('integrated_multimodal_description: [Shot 1] (S1) '+line+
             '\noverall_soundscape: Room.\nnon_diegetic_music: N/A')
        for policy in ('locked','silent'):
            with self.assertRaisesRegex(ValueError,'dialogue'):
                w.normalize(raw,'T2VA',{},5,'',policy=policy)
        self.assertIn(line,w.normalize(raw,'T2VA',{},5,line,brief=line,policy='locked'))

    def test_storyboard_audio_is_local_and_brief_dialogue_is_not_replayed(self):
        line='<d>[English] Hello.</d>'
        raw=('integrated_multimodal_description: [Shot 1] A wave.\n'
             'overall_soundscape: N/A\nnon_diegetic_music: N/A')
        speaking=raw.replace('A wave.','(S1) '+line)
        shots=[dict(prompt='Wave',audio='none'),dict(prompt='Reply',audio='generate')]
        item=dict(id='one',kind='storyboard',controls=dict(shots=shots),output='mp4',audio='generate',
                  has_audio=None,frames=None,chunk=None,prompt='',size='810x1440',refmods=[],assets=[],shared=[])
        config=dict(route='scene',brief=line,asset_map={})
        with patch.object(w,'ask',side_effect=['plan',raw,speaking]) as ask:
            result=w.enhance_one(None,item,config,Path('.'),Mock())
        self.assertIn('Silent track',ask.call_args_list[1].args[1])
        self.assertIn('Generate synchronized sound',ask.call_args_list[2].args[1])
        self.assertEqual(1,''.join(result['prompts']).count(line))
        shots[0]['audio']='generate'
        with patch.object(w,'ask',side_effect=['plan',speaking,speaking]),self.assertRaisesRegex(ValueError,'dialogue'):
            w.enhance_one(None,item,config,Path('.'),Mock())

    def test_muse_only_publishes_completed_visible_text(self):
        def visible(text, reason='stop'):
            return answer(dict(message=dict(content=text,reasoning_content='private'),finish_reason=reason))
        self.assertEqual('result',visible('hidden</think>more</THINK>result'))
        self.assertEqual('final',visible('final'))
        for text in ('hidden</think>','<think>open',None,''):
            with self.assertRaises(ValueError):
                visible(text)
        for reason in ('length','abort'):
            with self.assertRaises(ValueError):
                visible('partial', reason)

    def test_retry_only_truncated_stage_once_with_a_fresh_seed(self):
        engine = Muse(settings({}, 'motion'))
        engine.process = Mock()
        engine.process.poll.return_value = None
        engine.url,engine.token = 'http://127.0.0.1','fake'
        from io import BytesIO
        def result(reason):
            return BytesIO(json.dumps(dict(choices=[dict(message=dict(content='complete'),
                                                        finish_reason=reason)])).encode())
        with patch.object(engine.http,'open',side_effect=[result('length'),result('stop')]) as request:
            self.assertEqual('complete',engine.ask('system',[]))
            first,retry=[json.loads(c.args[0].data) for c in request.call_args_list]
            self.assertEqual((42,43),(first['seed'],retry['seed']))
            self.assertIn('Length limit',retry['messages'][1]['content'][-1]['text'])
        with patch.object(engine.http,'open',side_effect=[result('abort')]) as request:
            with self.assertRaisesRegex(ValueError,'interrupted'):
                engine.ask('system',[])
            request.assert_called_once()

    def test_video_samples_do_not_add_extra_picture_labels(self):
        counts=dict(Picture=1,Video=1,Audio=0)
        rules=w.reference_rules(counts)
        self.assertIn('<Picture 1>, <Video 1>',rules)
        self.assertNotIn('<Picture 2>',rules)
        self.assertNotIn('<Audio 1>',rules)
        with self.assertRaisesRegex(ValueError,'Unavailable Picture 2'):
            w.normalize('bad <Picture 2>','Ref2VA',counts,4,'')

    def test_alignment_and_cuts(self):
        text='integrated_multimodal_description: [Shot 1] Cat. [Shot 2] At 00:02.000, turn.\noverall_soundscape: Outside.\nnon_diegetic_music: N/A'
        result=w.normalize(text,'FL2VA',{},5.1667,'')
        self.assertIn('Picture 2 (from Shot 2) aligns with the 5.17-second',result)
        self.assertTrue(w.normalize(text,'I2VA',{},5,'').startswith('For the target video'))
        with self.assertRaises(ValueError):w.normalize(text,'T2VA',{},1,'')
        with self.assertRaises(ValueError):w.normalize(text,'T2VA',{},5,'<d>[Chinese] 好</d>')

    def test_reference_and_edit(self):
        counts=dict(Picture=1,Audio=0,Video=0)
        text='\n'.join(x+': '+y for x,y in zip(w.REF,['<Subject 1> from <Picture 1>','[reference generation] A cat','fully_preserved','Realistic. [Shot 1] Cat.','Quiet','N/A']))
        self.assertIn('Cat.',w.normalize(text,'Ref2VA',counts,4,''))
        with self.assertRaises(ValueError):w.normalize(text+' <Audio 1>','Ref2VA',counts,4,'')
        with self.assertRaises(ValueError):w.normalize(text,'Edit',counts,0,'')
        self.assertIn('<Subject 1>',w.normalize('The cat in <Picture 1> is <Subject 1>.','Edit',counts,0,''))

    def test_muse_startup_retry_is_bounded(self):
        engine = Muse(dict(n_ctx=65536, unified=True))
        engine.process = Mock(returncode=-6)
        with patch.object(engine,'_start_once',side_effect=RuntimeError('aborted')) as start, patch('time.sleep'):
            with self.assertRaisesRegex(RuntimeError,'aborted'):
                engine.start()
            self.assertEqual([65536,32768],[c.args[0] for c in start.call_args_list])

    def test_muse_asset_and_worker_contexts(self):
        models={k:dict(path=k) for k in ('server','template','model','projector')}
        engine=LocalVLM(settings(models,'swap',True))
        engine.token='fake'
        cmd=engine.command(1234)
        self.assertIn('--no-mmproj-offload',cmd)
        self.assertIn('none',cmd)
        self.assertIn('16384',cmd)
        with patch.object(engine,'ask',return_value='facts') as ask:
            self.assertEqual(('facts','stop'),engine.analyze('url'))
            self.assertEqual('url',ask.call_args.args[1][-1]['image_url']['url'])
        cfg=settings(models,'motion',long_context=True)
        self.assertEqual((65536,8192),(cfg['n_ctx'],cfg['max_tokens']))
        engine=Muse(cfg)
        engine.token='fake'
        self.assertNotIn('--no-mmproj-offload',engine.command(1234))
        self.assertIsNone(engine.process)
