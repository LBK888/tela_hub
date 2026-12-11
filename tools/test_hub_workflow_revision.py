"""Batch, free-prompt and reusable RefMod acceptance without occupying a GPU."""
import copy
import hashlib
import unittest
from unittest.mock import patch
import test_tela_hub as fixtures
from tela_hub import native_job
from tela_hub.catalog import TASKS
from tela_hub.dispatch import Dispatcher
from tela_hub.service import Service
from tela_hub.cli import parser

class WorkflowRevisionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.HubTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.h=self.f.h;self.api=Service(self.h)

    def plan(self,kind,**kwargs):
        return self.h.plan(dict(kind=kind,machine='local',**kwargs))

    def test_first_last_cartesian_product_freezes_each_pair_and_seed(self):
        a,b=self.f.image,self.f.character
        request=dict(kind='keyframe_video',machine='local',options={'first_frame_ids':[a,b,a],'last_frame_ids':[b,a]},prompt='Move smoothly.',seed=42)
        before=copy.deepcopy(request)
        jobs=self.h.plan(request)['jobs']
        self.assertEqual(request,before)
        self.assertEqual(4,len(jobs))
        self.assertEqual({(x,y) for x in (a,b) for y in (a,b)}, {(j['config']['options']['first_frame_id'],j['config']['options']['last_frame_id']) for j in jobs})
        self.assertTrue(all(j['config']['seed']==42 and j['config']['prompt']=='Move smoothly.' for j in jobs))
        with patch('tela_hub.core.secrets.randbits',side_effect=[11,12,13,14]):
            random=self.h.plan(dict(request,seed=None))
        self.assertEqual([11,12,13,14],[j['config']['seed'] for j in random['jobs']])
        for j in jobs:self.assertNotIn('first_frame_ids',j['config']['options'])

    def test_keyframe_one_side_compatibility_and_atomic_rejection(self):
        a,b=self.f.image,self.f.character
        self.assertEqual(2,len(self.plan('keyframe_video',options={'last_frame_ids':[a,b]})['jobs']))
        self.assertEqual(1,len(self.plan('keyframe_video',options={'first_frame_id':a})['jobs']))
        self.assertEqual(1,len(self.plan('pi_video')['jobs']))
        before=len(self.h.batches())
        for options in ({},{'first_frame_ids':[a,'missing']},{'first_frame_id':a,'first_frame_ids':[b]},{'first_frame_ids':'wrong'}):
            with self.assertRaises(ValueError):self.plan('keyframe_video',options=options)
        self.assertEqual(before,len(self.h.batches()))
        with self.assertRaises(ValueError):list(native_job.expand_requests(dict(kind='keyframe_video',options={'first_frame_ids':list(map(str,range(101))),'last_frame_ids':list(map(str,range(100)))})))

    def test_plain_prompts_plan_edit_and_storyboard_keep_reference_checks(self):
        text='A person waves to the camera.'
        for kind,extra in [('image',{}),('motion',{'images':[self.f.image],'sources':[self.f.source],'pose_priority':False})]:
            j=self.plan(kind,prompt=text,**extra)['jobs'][0]
            self.assertEqual(text,j['config']['prompt'])
            edited=self.h.job_edit(j['id'],j['revision'],'A subtle smile.')
            self.assertEqual('A subtle smile.',edited['config']['prompt'])
            with self.assertRaises(ValueError):self.h.job_edit(j['id'],edited['revision'],' ')
        j=self.plan('motion',images=[self.f.image],sources=[self.f.source],prompt=text)['jobs'][0]
        self.assertIn('Performance and starting-pose priority',j['config']['prompt'])
        with self.assertRaises(ValueError):self.h.job_edit(j['id'],j['revision'],'Use <Picture 2>.')
        j=self.plan('storyboard',options={'shots':[{'prompt':text,'seconds':2}]})['jobs'][0]
        self.h.job_edit(j['id'],j['revision'],shots=[{'prompt':'A second shot.','seconds':3}])
        with self.assertRaises(ValueError):native_job.validate_shots([{'prompt':' '}])

    def test_templates_resolve_per_image_and_locked_audio_has_no_invented_dialogue(self):
        self.h.asset_edit(self.f.character,1,'A blue robot.','A bright laboratory.')
        jobs=self.plan('reference_video',images=[self.f.image,self.f.character],voices=[self.f.voice],options={'audio':'selected'},prompt=TASKS['reference_video']['prompt_template_locked'])['jobs']
        for j in jobs:
            a=self.h.asset(j['config']['images'][0]['id'])
            self.assertIn(a['description'],j['config']['prompt']);self.assertIn(a['scene'],j['config']['prompt'])
            self.assertNotIn('{{',j['config']['prompt'])
        self.assertIn('supplied audio',self.plan('talking_video',images=[self.f.image],voices=[self.f.voice],options={'audio':'selected'})['jobs'][0]['config']['prompt'])
        for kind,t in TASKS.items():
            if 'prompt' in t.get('form',{}).get('fields',[]):self.assertTrue(t.get('prompt_template'),kind)

    def test_editing_old_undispatched_draft_refreshes_reader_without_changing_old_bundle(self):
        import json
        j=self.plan('motion',images=[self.f.image],sources=[self.f.source])['jobs'][0]
        old=self.h.data/'bundles'/'legacy';old.mkdir();marker=old/'batch_render.py';marker.write_text('legacy reader')
        config=j['config'];config['machine']['bundle']='legacy'
        with self.h.db(True) as db:db.execute('UPDATE jobs SET config=? WHERE id=?',(json.dumps(config),j['id']))
        edited=self.h.job_edit(j['id'],j['revision'],'A natural wave.')
        self.assertNotEqual('legacy',edited['config']['machine']['bundle'])
        self.assertEqual('legacy reader',marker.read_text())
        reader=self.h.data/'bundles'/edited['config']['machine']['bundle']/'batch_render.py'
        self.assertNotIn('Prompt must contain all six',reader.read_text())

    def completed_refmod(self,name='測試角色'):
        j=self.plan('refmod_build',images=[self.f.image],options={'name':name})['jobs'][0]
        path=self.h.data/'results'/(j['id']+'.safetensors');raw=b'fixture-refmod';path.write_bytes(raw)
        remote=dict(status='succeeded',files={'output.safetensors':dict(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())})
        self.h.update_job(j['id'],'succeeded',remote)
        return j,path,remote

    def test_refmod_naming_idempotency_cas_and_independent_library_copy(self):
        j,path,remote=self.completed_refmod()
        a=self.api.call('jobs.import_refmod',{'id':j['id'],'name':'我的角色'})
        self.assertEqual('我的角色.safetensors',a['name'])
        self.assertEqual(a['id'],self.h.job(j['id'])['remote']['refmod_asset_id'])
        self.assertEqual(a['id'],self.api.call('jobs.import_refmod',{'id':j['id']})['id'])
        renamed=self.api.call('assets.rename',dict(id=a['id'],revision=a['revision'],name='紅衣角色'))
        with self.assertRaises(ValueError):self.h.asset_rename(a['id'],a['revision'],'Stale')
        with self.assertRaises(ValueError):self.h.asset_rename(a['id'],renamed['revision'],'../bad')
        path.unlink()
        self.assertTrue((self.h.data/'blobs'/a['blob']).is_file())
        with self.assertRaises(ValueError):self.h.import_refmod(j['id'])
        self.assertEqual(1,len(self.h.assets('ref_mods')))
        c=self.plan('refmod_render',options={'refmods':[a['id']]})['jobs'][0]['config']
        self.assertEqual(a['blob'],c['asset_map'][a['id']]['blob'])

    def test_completed_refmod_is_automatically_registered_by_dispatcher(self):
        j,path,remote=self.completed_refmod()
        self.h.update_job(j['id'],'collecting',remote)
        with patch('tela_hub.dispatch.Transport') as factory:
            factory.return_value.rpc.return_value=dict(remote,log='')
            Dispatcher(self.h).tick(self.h.job(j['id']))
        job=self.h.job(j['id'])
        self.assertEqual('succeeded',job['status'])
        self.assertEqual('測試角色.safetensors',self.h.asset(job['remote']['refmod_asset_id'])['name'])
        path.write_bytes(b'changed')
        with self.assertRaises(ValueError):self.h.import_refmod(j['id'])
        with self.assertRaises(ValueError):self.plan('refmod_build',images=[self.f.image],options={'name':'../bad'})

    def test_cli_has_same_refmod_and_asset_operations(self):
        args=parser().parse_args(['jobs','import-refmod','id','--name','角色'])
        self.assertEqual(('import-refmod','角色'),(args.action,args.name))
        args=parser().parse_args(['assets','rename','id','--name','角色','--revision','2'])
        self.assertEqual(2,args.revision)

if __name__=='__main__':unittest.main()
