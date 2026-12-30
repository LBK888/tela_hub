"""Offline studio, automatic pipeline and worker failure boundaries."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import unittest
from unittest.mock import patch

import test_tela_hub as fixtures
from tela_hub import agent, bridge, comfy_job, stories, story_flow
from tela_hub.service import Service


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.HubTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.h=self.f.h
        self.call=Service(self.h).call
        self.p2=self.f.add_asset('ref_pics','other.png','1'*64+'.png')
        self.b=self.f.plan(images=[self.f.image,self.p2],seed=42)
        self.a,self.z=self.b['jobs']
        self.args=dict(id=self.b['id'],revisions={j['id']:j['revision'] for j in self.b['jobs']})

    @patch('tela_hub.service.check_machine')
    def test_worker_root_only_update(self,check):
        before=self.h.machine('local')
        args=dict(id='local',comfy_root=str(self.h.data/'ComfyUI'),expected=before['comfy_root'])
        self.assertEqual(self.call('machines.set_comfy_root',args)['comfy_root'],args['comfy_root'])
        check.assert_called_once_with(self.h,'local',automatic=True)
        after=self.h.machine('local')
        self.assertEqual(after['env'],before['env'])
        self.assertEqual(after['preset'],before['preset'])
        with self.assertRaises(ValueError):self.call('machines.set_comfy_root',args)
        self.assertEqual(self.call('machines.set_comfy_root',dict(id='local',comfy_root=''))['comfy_root'],'')

    def test_sharing_conflict_retries_without_truncation(self):
        p=self.h.data/'status.json'
        agent.atomic(p,dict(stage=1))
        real=os.replace
        seen=[]
        def transient(src,dst):
            seen.append(agent.read(p))
            if len(seen)==1:
                exc=PermissionError('Sharing violation')
                exc.winerror=5
                raise exc
            real(src,dst)
        with patch.object(agent.os,'replace',side_effect=transient):
            agent.atomic(p,dict(stage=2))
        self.assertEqual([{'stage':1}]*2,seen)
        self.assertEqual({'stage':2},agent.read(p))
        with patch.object(agent.os,'replace',side_effect=PermissionError('permanent')),self.assertRaises(PermissionError):
            agent.atomic(p,{})
        self.assertFalse(list(p.parent.glob('status.json.*.tmp')))

    def test_bulk_is_atomic_and_preserves_unselected(self):
        self.h.job_edit(self.z['id'],1,'new')
        with self.assertRaises(ValueError):self.call('batches.bulk',dict(self.args,prompt='modified'))
        self.assertEqual(1,self.h.job(self.a['id'])['revision'])
        req=dict(self.args,revisions={self.a['id']:1})
        modified=self.call('batches.bulk',dict(req,seed=0,prompt='A change',mode='append',vram_gb=16))
        c=modified['jobs'][0]['config']
        self.assertEqual((0,16),(c['seed'],c['vram_gb']))
        self.assertTrue(c['prompt'].endswith('\nA change'))
        sent=self.call('batches.bulk',dict(req,revisions={self.a['id']:2},action='enqueue'))
        self.assertEqual('queued',sent['status'])
        self.assertEqual([self.a['id']],[j['id'] for j in sent['jobs']])
        self.assertEqual('draft',self.h.batch(self.b['id'])['status'])
        self.assertEqual('new',self.h.job(self.z['id'])['config']['prompt'])

    def test_reseed_makes_a_new_job(self):
        for k in (self.f.image,self.f.source):
            (self.h.data/'blobs'/self.h.asset(k)['blob']).write_bytes(b'fixture')
        self.h.enqueue(self.b['id'])
        job=self.h.claim('local')
        self.h.update_job(job['id'],'succeeded',{})
        new=self.call('jobs.regenerate',dict(id=job['id'],enqueue=True))['jobs'][0]
        self.assertNotEqual(42,new['config']['seed'])
        self.assertEqual(job['config']['prompt'],new['config']['prompt'])
        self.assertEqual('queued',new['status'])
        self.assertEqual(42,self.h.job(job['id'])['config']['seed'])
        self.assertNotEqual(job['id'],new['id'])

    def test_notes_and_gallery(self):
        key=self.a['id']
        self.h.update_job(key,'succeeded',dict(files={'output.mp4':{}}))
        (self.h.data/'results'/(key+'.mp4')).write_bytes(b'movie')
        self.call('media.notes',dict(scope='result',ids=[key],favorite=True,rating=4,tags='blue'))
        self.assertEqual(4,self.call('gallery.list')[0]['notes']['rating'])
        self.call('media.notes',dict(scope='asset',ids=[self.p2],collection='city'))
        self.assertTrue(any(x['notes'].get('collection')=='city' for x in self.h.assets()))

    def test_gallery_recycles_only_verified_results_and_remembers(self):
        key=self.a['id']
        path=self.h.data/'results'/(key+'.mp4')
        path.write_bytes(b'original')
        meta=dict(bytes=8,sha256=agent.digest(path))
        self.h.update_job(key,'succeeded',dict(files={'output.mp4':meta}))
        args=dict(ids=[key])
        with patch('tela_hub.studio.recycle',side_effect=OSError('No bin')):
            self.assertTrue(self.call('gallery.recycle',args)['errors'])
        self.assertTrue(path.exists())
        self.assertNotIn('recycled',self.h.job(key)['remote'])
        path.write_bytes(b'modified')
        with patch('tela_hub.studio.recycle') as move:
            self.assertTrue(self.call('gallery.recycle',args)['errors'])
            move.assert_not_called()
        path.write_bytes(b'original')
        dest=path.with_suffix('.trash')
        with patch('tela_hub.studio.recycle',side_effect=lambda p:p.rename(dest)):
            r=self.call('gallery.recycle',dict(ids=[key,key,'../escape',self.z['id']]))
        self.assertEqual([key],r['recycled'])
        self.assertEqual(2,len(r['errors']))
        self.assertEqual([],self.call('gallery.list'))
        self.assertEqual(['output.mp4'],self.h.job(key)['recycled'])
        dest.rename(path)
        self.assertFalse(self.h.job(key)['recycled'])

    def test_dismiss_only_current_failure(self):
        key=self.a['id']
        self.h.update_job(key,'failed',{})
        issue=self.call('state')['issues'][0]
        args={k:issue[k] for k in ('id','occurrence')}
        self.call('issues.dismiss',args)
        self.assertFalse(self.call('state')['issues'])
        self.assertEqual('failed',self.h.job(key)['status'])
        self.call('issues.dismiss',dict(args,undo=True))
        self.assertTrue(self.call('state')['issues'])
        self.call('issues.dismiss',args)
        with self.h.db(True) as db:db.execute('UPDATE jobs SET updated=updated+1 WHERE id=?',(key,))
        self.assertTrue(self.call('state')['issues'])

    def test_story_delete_revision_and_reimport(self):
        key=self.call('stories.save',dict(name='demo',positive='story'))['id']
        with self.assertRaises(ValueError):self.call('stories.delete',dict(revisions={key:1,'other':1}))
        self.assertEqual(1,self.call('stories.list')['total'])
        self.call('stories.delete',dict(revisions={key:1}))
        self.assertEqual(0,self.call('stories.list')['total'])
        self.assertNotEqual(key,self.call('stories.save',dict(name='demo',positive='story'))['id'])

    def test_h3_choice_and_segment_override(self):
        m=self.h.machine('local')
        name='custom_h3.safetensors'
        m.update(env=dict(TELA_MODELS=str(self.h.data)),model_policy=dict(checkpoint=name))
        folder=self.h.data/'diffusion_models'
        folder.mkdir()
        for file in (name,'viggle.safetensors','seedvr2.safetensors'):(folder/file).touch()
        self.h.machine_save(m)
        self.assertEqual([name],self.call('machines.h3_models',dict(id='local')))
        cfg=dict(self.a['config'],machine=m)
        cmd=agent.segment_command(cfg,self.h.data,self.h.data,self.h.data)
        self.assertEqual(name,cmd[cmd.index('--checkpoint')+1])
        self.assertNotIn('model_policy',self.h.job(self.a['id'])['config']['machine'])

    def test_import_roundtrip_and_dedup(self):
        text='positive: \nA\nB\nnegative: C\nname: n1\n---\npositive: D\nnegative:\nname: n1\n---\n'
        for n in [2,0]:
            self.assertEqual(n,self.call('stories.import',dict(text=text))['added'])
        items=self.call('stories.list',dict(search='n1'))['items']
        ids=[x['id'] for x in items]
        self.assertEqual(2,len(ids))
        self.assertIn('A\nB',self.call('stories.export',dict(ids=ids)))
        archive=self.call('stories.export',dict(ids=ids,format='json'))
        self.assertEqual(0,self.call('stories.import',dict(text=archive,filename='backup.json'))['added'])
        x=self.call('stories.get',dict(id=ids[0]))
        self.call('stories.save',dict(x,positive='revised'))
        with self.assertRaises(ValueError):self.call('stories.save',x)

    def sequence(self):
        a=dict(machine='local',images=[self.f.image],name='pair',auto=True,continuous=False)
        selected=[]
        for name in ['a','b']:
            selected.append(dict(name=name,positive=name,id=stories.save(self.h,dict(name=name,positive=name))['id'],seconds=5))
        with patch.object(story_flow.threading.Thread,'start',lambda t:t.run()):
            self.call('stories.start',dict(a,ids=[x['id'] for x in selected]))
        run=story_flow.runs(self.h)[0]
        self.assertEqual('enhancing',run['phase'],run)
        return run

    def finish_enhance(self,run,fail=False):
        worker=self.h.claim('local')
        results=[{'id':k,'prompts':['optimized '+k]} for k in run['targets']]
        if fail:results[-1]={'id':run['targets'][-1],'error':'bad format'}
        self.h.update_job(worker['id'],'failed' if fail else 'succeeded',dict(suggestions=results))
        self.h.claim('local')
        story_flow.step(self.h)

    def test_auto_requires_success_and_keeps_links(self):
        run=self.sequence()
        self.finish_enhance(run)
        b=self.h.batch(run['batch'])
        self.assertEqual('queued',b['status'])
        self.assertEqual(['a','b'],[j['config']['story_ref']['name'] for j in b['jobs']])
        self.assertEqual(2,stories.search(self.h,dict(asset=self.f.image))['total'])
        self.assertEqual(4,stories.search(self.h,{})['total'])

    def test_auto_stops_on_edits_or_failures(self):
        run=self.sequence()
        self.h.job_edit(run['targets'][0],1,'manual')
        self.finish_enhance(run)
        self.assertEqual('draft',self.h.batch(run['batch'])['status'])
        self.assertEqual('manual',self.h.job(run['targets'][0])['config']['prompt'])
        run=self.sequence()
        self.finish_enhance(run,True)
        self.assertEqual('draft',self.h.batch(run['batch'])['status'])

    def test_vap_mapping_uses_spoken_text_and_timing(self):
        part=dict(id='s1',title='first',duration_seconds=8,summary='Scene',
                  dialogue=[dict(speaker_id='S1',original_text='你好',spoken_text='Hi',language='Chinese')])
        with patch.object(bridge,'api',return_value=dict(id='demo',segments=[part])):
            s=bridge.storyboard(dict(project='demo'),[],None)[0]
        self.assertEqual(8,s['seconds'])
        self.assertIn('<d>[Chinese] 你好</d>',s['positive'])

    def test_continuous_vap_cuts_and_window_variants(self):
        project=dict(id='demo',blueprint=dict(continuity_bible=dict(global_visual_rules=['blue coat']),
                     sound_bible=dict(ambience='wind')),segments=[
            dict(id=str(i),prompt=prompt,duration_seconds=5,continuity_from_previous=link)
            for i,(prompt,link) in enumerate([('Set down the key.',False),('Look at the key.',True),('A train.',False)])])
        with patch.object(bridge,'api',return_value=project),patch.object(story_flow.threading.Thread,'start',lambda t:t.run()):
            self.call('stories.start',dict(machine='local',project='demo',continuous=True,latent_chain=False,auto=True))
        run=story_flow.runs(self.h)[0]
        self.assertEqual('enhancing',run['phase'],run)
        batch=self.h.batch(run['batch'])
        self.assertEqual('native_long_video',batch['kind'])
        first,cut=[j['config'] for j in batch['jobs']]
        self.assertEqual('Set down the key.\n||\nLook at the key.',first['prompt'])
        self.assertEqual('pin',first['options']['window_blend'])
        self.assertEqual(2*first['options']['window_frames']-39,first['frames'])
        self.assertEqual('',first['story_ref']['following'])
        self.assertEqual('',cut['story_ref']['previous'])
        self.assertIn('blue coat',cut['story_ref']['canon']['global_visual_rules'])
        self.assertEqual(3,len(run['stories']))
        with self.assertRaisesRegex(ValueError,'Keep all'):
            self.h.job_edit(run['targets'][0],1,'Dropped a prompt')
        worker=self.h.claim('local')
        self.assertEqual(2,len(worker['config']['items'][0]['windows']))
        self.h.update_job(worker['id'],'succeeded',dict(suggestions=[
            dict(id=run['targets'][0],prompts=['first improved\n||\nsecond improved']),
            dict(id=run['targets'][1],prompts=['train improved'])]))
        self.h.claim('local')
        story_flow.step(self.h)
        self.assertEqual('queued',self.h.batch(run['batch'])['status'])
        self.assertEqual(6,stories.search(self.h,{})['total'])

    def test_vap_cut_isolates_independent_prompts(self):
        parts=[dict(id=str(i),prompt=prompt,duration_seconds=5,continuity_from_previous=False)
               for i,prompt in enumerate(['At sea','At home'])]
        with patch.object(bridge,'api',return_value=dict(id='demo',segments=parts)),patch.object(story_flow.threading.Thread,'start',lambda t:t.run()):
            self.call('stories.start',dict(machine='local',project='demo'))
        run=story_flow.runs(self.h)[0]
        self.assertEqual('review',run['phase'],run)
        for j in self.h.batch(run['batch'])['jobs']:
            self.assertEqual('',j['config']['story_ref']['previous'])
            self.assertEqual('',j['config']['story_ref']['following'])

    def test_cross_platform_workflow_preserves_models(self):
        graph={'1':dict(class_type='LoRA',inputs={'lora_name':r'minimax\light.safetensors'})}
        nodes={'LoRA':{'input':{'required':{'lora_name':['COMBO',{'options':['minimax/light.safetensors']}]}}}}
        comfy_job.resolve_nodes(graph,nodes)
        self.assertEqual('minimax/light.safetensors',graph['1']['inputs']['lora_name'])
        graph['1']['inputs']['lora_name']='unknown.safetensors'
        with self.assertRaisesRegex(ValueError,'missing models'):comfy_job.resolve_nodes(graph,nodes)

    def test_timeout_does_not_resubmit(self):
        agent.atomic(self.h.data/'comfy-request.json',dict(pending=True))
        with patch.object(comfy_job,'request') as mock,self.assertRaisesRegex(RuntimeError,'Unconfirmed'):
            comfy_job.run({'comfy':{'port':8188}},self.h.data,self.h.data)
        mock.assert_not_called()

    def test_story_filename_and_txt_export(self):
        row=stories.parse("positive: Test\nnegative:\nname: s\n---\n","prompts_GF_20s_i2v.txt")[0]
        self.assertEqual(20,row['seconds'])
        with self.assertRaisesRegex(ValueError,'positive'):
            stories.parse('positive: missing fields','bad.txt')

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_join_and_compare_real_media(self):
        source=self.h.data/'blobs'/self.h.asset(self.f.source)['blob']
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=128x96:duration=1:rate=24',
                        '-threads','1','-pix_fmt','yuv420p',str(source)],check=True)
        meta={'sha256':agent.digest(source),'bytes':source.stat().st_size}
        key=self.a['id']
        shutil.copyfile(source,self.h.data/'results'/(key+'.mp4'))
        self.h.update_job(key,'failed',dict(files={'output.mp4':meta}))
        repaired=self.call('jobs.compare',dict(id=key))
        self.assertIn('comparison.mp4',repaired['remote']['files'])
        with self.assertRaises(ValueError):self.call('jobs.compare',dict(id=key))
        run=self.sequence()
        self.finish_enhance(run)
        for _ in range(2):
            j=self.h.claim('local')
            shutil.copyfile(source,self.h.data/'results'/(j['id']+'.mp4'))
            self.h.update_job(j['id'],'succeeded',dict(files={'output.mp4':meta}))
        self.h.claim('local')
        story_flow.step(self.h)
        for _ in range(150):
            result=story_flow.runs(self.h)[0]
            if result['phase']!='joining':break
            time.sleep(.05)
        self.assertIn('path',result,result)
        self.assertEqual(48,int(story_flow.media_info(result['path'])['streams'][0]['nb_frames']))

    def test_restart_refuses_active_queue(self):
        self.h.enqueue(self.b['id'])
        with self.assertRaises(ValueError):self.call('hub.restart_idle')

    def test_paused_restart_requires_no_active_worker(self):
        self.h.enqueue(self.b['id'])
        self.h.claim('local')
        self.h.pause('local',True)
        with self.assertRaises(ValueError):self.call('hub.restart_idle')
        self.h.update_job(self.b['jobs'][0]['id'],'succeeded')
        self.assertTrue(self.call('hub.restart_idle')['requested'])

    def test_stale_worker_does_not_drive_auto_and_join(self):
        run=self.sequence()
        self.finish_enhance(run,True)
        self.assertEqual('review',story_flow.runs(self.h)[0]['phase'])
        self.assertEqual('draft',self.h.batch(run['batch'])['status'])

    def test_comfy_pins_workflow_and_reuses_receipt(self):
        root=self.h.data
        graph={'1':dict(class_type='MockNode',inputs={k:'[['+k+']]' for k in
                ['REF_IMG0','PROMPT','WIDTH','HEIGHT','SEED','TASK_TYPE','OUTPUT_PREFIX','DURATION']})}
        (root/'mock.json').write_text(json.dumps(graph))
        with patch.object(comfy_job,'WORKFLOWS',root):
            request=dict(machine='local',kind='multi_reference',images=[self.f.image],seconds=15.5,seed=0,comfy=dict(name='mock.json'))
            c=self.h.plan(request)['jobs'][0]['config']
            with self.assertRaisesRegex(ValueError,'mismatch'):self.h.plan(dict(request,voices=[self.f.voice]))
            with self.assertRaisesRegex(ValueError,'Unknown ComfyUI'):self.h.plan(dict(request,comfy=dict(name='../mock.json')))
        submitted=[]
        def mock(port,path,data=None,upload=None,download=None):
            if path=='/object_info':return {'MockNode':{}}
            if upload:return {'name':'input.png'}
            if path=='/prompt':
                submitted.append(data['prompt']['1']['inputs'])
                return {'prompt_id':'abc'}
            if path=='/history/abc':return {'abc':{'outputs':{'1':{'gifs':[{'type':'output','filename':'final.mp4'}]}}}}
            if download:download.write_bytes(b'output')
        with patch.object(comfy_job,'request',mock):
            for _ in range(2):self.assertEqual(b'output',comfy_job.run(c,root,root).read_bytes())
        self.assertEqual(1,len(submitted))
        self.assertEqual('input.png',submitted[0]['REF_IMG0'])
        self.assertEqual(15.5,submitted[0]['DURATION'])
        self.assertEqual(0,submitted[0]['SEED'])
