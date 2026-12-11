"""Official feature recipes are validated without loading GPU models."""
import json,os,sys,unittest,tempfile,hashlib,struct
from pathlib import Path
from unittest.mock import patch
import test_tela_hub as fixtures
from tela_hub.catalog import TASKS
from tela_hub import native_job,maintenance
from tela_hub.dispatch import Dispatcher

class NativeRecipeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.HubTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.h=self.f.h
        self.mask=self.f.add_asset('ref_masks','mask.png','e'*64+'.png')
        self.mod=self.f.add_asset('ref_mods','character.safetensors','f'*64+'.safetensors')
        self.folder=Path(self.f.temp.name)/'job';self.folder.mkdir()
        self.prompt='\n'.join(s+':\nFixture prompt text.' for s in ('subject_definitions','summary','retention_analysis','detailed_description','overall_soundscape','non_diegetic_music'))

    def plan(self,kind,options=None,**kwargs):
        return self.h.plan(dict({'kind':kind,'machine':'local','images':[self.f.image],'sources':[],
                                 'prompt':self.prompt,'options':options or {},'seed':42},**kwargs))

    def cmd(self,batch):
        return native_job.command(batch['jobs'][0]['config'],Path(self.f.temp.name),self.folder,False)[0]

    def test_all_twelve_official_sections_have_schedulable_entries(self):
        self.assertEqual(set(range(1,13)),{t['section'] for t in TASKS.values() if t['section']})
        cases=[('multi_reference',{},dict(sources=[self.f.source],voices=[self.f.voice])),
         ('native_long_video',{},{}),('image',{},{}),('reference_video',{},{}),('talking_video',{},{}),
         ('pi_video',{'checkpoint':'base.safetensors','dwd_adapter':'dwd.safetensors'},dict(images=[])),
         ('keyframe_video',{'first_frame_id':self.f.image,'last_frame_id':self.f.character},dict(images=[])),
         ('reference_cache',{},{}),('viggle_swap',{},dict(sources=[self.f.source])),('viggle_edit',{},dict(sources=[self.f.source])),
         ('refmod_build',{},{}),('refmod_render',{'refmods':[self.mod]},{}),
         ('inpaint',{'canvas_id':self.f.source,'mask_id':self.mask},{}),
         ('facefix',{'canvas_id':self.f.source,'mask_id':self.mask},{}),
         ('flow_sampler',{'sampler':'euler'},{}),('anyflow_video',{},{}),('upscale',{},dict(images=[],sources=[self.f.source]))]
        for kind,options,kwargs in cases:
            with self.subTest(kind=kind):
                b=self.plan(kind,options,**kwargs);args=self.cmd(b)
                self.assertEqual('draft',b['status']);self.assertEqual(42,b['jobs'][0]['config']['seed'])
                self.assertEqual('refmod' if kind=='refmod_build' else 'render',args[1])
        image=self.plan('image')['jobs'][0]['config']
        self.assertEqual((1,'png'),(image['frames'],image['output_ext']))

    def test_storyboard_omits_outer_prompt_and_resolves_ordered_assets(self):
        shots=[{'prompt':self.prompt,'frames':73,'ref':['asset:'+self.f.image+':0.92mp']},
               {'prompt':self.prompt,'frames':73,'first_frame':'prev'}]
        b=self.plan('storyboard',{'shots':shots});args=self.cmd(b)
        self.assertIn('--shots',args);self.assertNotIn('--prompt',args)
        data=json.loads((self.folder/'shots.json').read_text())
        self.assertTrue(data[0]['ref'][0].endswith('.png:0.92mp'))
        self.assertEqual([42,43],[s['seed'] for s in data])

    def test_sampler_comparison_freezes_identical_seed_and_inputs(self):
        b=self.plan('flow_sampler',{'samplers':['euler','er_sde','dpmpp_2m']})
        self.assertEqual(3,len(b['jobs']))
        self.assertEqual({42},{j['config']['seed'] for j in b['jobs']})
        self.assertEqual(['euler','er_sde','dpmpp_2m'],[j['config']['options']['sampler'] for j in b['jobs']])

    def test_invalid_model_combinations_fail_before_dispatch(self):
        for kind,options in [('keyframe_video',{}),('facefix',{}),('refmod_render',{}),
            ('native_long_video',{'sampler':'dpmpp_2m','window_blend':'average'}),
            ('pi_video',{'dwd_adapter':'test','cfg':2}),('reference_video',{'invented_option':1})]:
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.plan(kind,options)
        with self.assertRaises(ValueError):
            native_job.requirements('anyflow_video',{},dict(health={'checks':{'tela':{'detail':'tela 0.5.4'}}}))

    def test_delete_remote_after_collection_never_launches_again(self):
        b=self.f.plan();self.h.enqueue(b['id']);j=self.h.claim('local')
        root=self.h.data/'results'/j['id'];root.mkdir();raw=b'archived artifact';(root/'output.mp4').write_bytes(raw)
        previous=dict(status='succeeded',offset=0,log_bytes=100,files={'output.mp4':{'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}})
        self.h.update_job(j['id'],'collecting',previous)
        with patch('tela_hub.dispatch.Transport') as factory:
            factory.return_value.rpc.return_value={'status':'missing'}
            Dispatcher(self.h).tick(self.h.job(j['id']))
            self.assertFalse(any(c.args[0].get('action')=='launch' for c in factory.return_value.rpc.call_args_list))
        self.assertEqual('succeeded',self.h.job(j['id'])['status'])
        (self.h.data/'results'/(j['id']+'.mp4')).unlink();self.h.update_job(j['id'],'collecting',previous)
        with patch('tela_hub.dispatch.Transport') as factory:
            factory.return_value.rpc.return_value={'status':'missing'}
            Dispatcher(self.h).tick(self.h.job(j['id']))
        self.assertEqual('failed',self.h.job(j['id'])['status'])

    def test_installer_rejects_traversal_before_activation(self):
        import zipfile
        archive=self.folder/'bad.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('../escape.txt','bad')
        with self.assertRaises(ValueError):maintenance.extract(archive,self.folder/'extract')
        self.assertFalse((self.folder/'escape.txt').exists())

    def test_cli_results_includes_native_artifacts(self):
        from tela_hub.service import Service
        job = self.plan('image')['jobs'][0]
        folder = self.h.data / 'results' / job['id']
        folder.mkdir(parents=True)
        names = ['output.png', 'output.wav', 'output.safetensors', 'comparison.mp4']
        for name in names + ['run.log', 'output.uncommitted.mp4']:
            (folder / name).write_bytes(b'collected fixture')
        result = Service(self.h).call('jobs.results', {'id': job['id']})
        self.assertEqual({job['id']+'.png',job['id']+'.wav',job['id']+'.safetensors',job['id']+'_compare.mp4'}, {Path(p).name for p in result['files']})
        self.assertEqual(job['id'], result['job']['id'])

if __name__=='__main__':unittest.main()
