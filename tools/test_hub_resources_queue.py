"""VRAM propagation and per-job queue operations; never launch GPU work."""
import base64
import concurrent.futures
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import wave
from unittest.mock import Mock,patch

import test_tela_hub as fixtures
from tela_hub.core import Hub
from tela_hub import agent,native_job
from tela_hub.dispatch import Dispatcher
from tela_hub.service import Service
from tela_hub.cli import parser


class ResourceQueueTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.HubTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.h=self.f.h
        self.second=self.f.add_asset('ref_pics','second.png','e'*64+'.png')

    def batch(self,**kwargs):return self.f.plan(images=[self.f.image,self.second],**kwargs)

    def test_machine_default_is_inherited_only_by_new_drafts(self):
        service=Service(self.h)
        for value in (0,True,'4gb',float('nan'),-5):
            with self.assertRaises(ValueError):
                service.call('machines.set_default_vram',dict(id='local',vram_gb=value))
        service.call('machines.set_default_vram',dict(id='local',vram_gb=12.5))
        b=self.batch()
        self.assertEqual('12.5gb',b['jobs'][0]['config']['vram_budget'])
        self.h.enqueue(b['id'])
        service.call('machines.set_default_vram',dict(id='local',vram_gb=21))
        self.assertEqual(12.5,self.h.batch(b['id'])['jobs'][0]['config']['vram_gb'])
        def budget(**options):
            return self.h.plan(dict(kind='image',machine='local',**options))['jobs'][0]['config']['options']['vram_budget']
        self.assertEqual('21gb',budget())
        self.assertEqual('auto',budget(vram_gb=None))
        self.assertEqual('4gb',budget(vram_gb=4))
        self.assertEqual('9gb',budget(options={'vram_budget':'9gb'}))
        self.assertEqual(21,self.batch()['jobs'][0]['config']['vram_gb'])
        service.call('machines.set_default_vram',dict(id='local',vram_gb=None))
        self.assertEqual('auto',budget())

    def test_budget_plan_edit_clear_and_command_propagation(self):
        b=self.batch(vram_gb=12.5);j=b['jobs'][0]
        args=agent.segment_command(j['config'],self.h.data,self.h.data/'job',Path('scripts'))
        self.assertEqual('12.5gb',args[args.index('--vram-budget')+1])
        edited=self.h.job_edit(j['id'],j['revision'],vram_gb=None)
        self.assertEqual('auto',edited['config']['vram_budget'])
        self.assertEqual(j['config']['prompt'],edited['config']['prompt'])
        args=agent.segment_command(edited['config'],self.h.data,self.h.data/'job',Path('scripts'))
        self.assertEqual('auto',args[args.index('--vram-budget')+1])
        n=self.h.plan({'kind':'image','machine':'local','images':[self.f.image],'vram_gb':8})['jobs'][0]
        folder=self.h.data/'native';folder.mkdir()
        args,_=native_job.command(n['config'],self.h.data,folder,False)
        self.assertEqual('8gb',args[args.index('--vram-budget')+1])
        self.assertIsNone(self.batch()['jobs'][0]['config'].get('vram_gb'))
        self.assertEqual('auto',self.batch()['jobs'][0]['config']['vram_budget'])

    def test_bulk_budget_changes_only_undispatched_jobs(self):
        b=self.batch();self.h.enqueue(b['id']);first=self.h.claim('local');before=copy.deepcopy(first['config'])
        changed=self.h.batch_resources(b['id'],16)
        self.assertEqual(before,changed['jobs'][0]['config'])
        second=changed['jobs'][1]
        self.assertEqual('16gb',second['config']['vram_budget'])
        self.assertEqual(b['jobs'][1]['config']['seed'],second['config']['seed'])
        with self.assertRaises(ValueError):self.h.job_edit(first['id'],first['revision'],vram_gb=4)
        cleared=self.h.batch_resources(b['id'],None)
        self.assertEqual('auto',cleared['jobs'][1]['config']['vram_budget'])
        self.assertEqual(before,cleared['jobs'][0]['config'])

    def test_invalid_budget_rolls_back_and_unsupported_modes_reject(self):
        b=self.batch();before=self.h.batch(b['id'])
        for value in (True,0,-1,float('nan'),float('inf'),'8'):
            with self.subTest(value=value),self.assertRaises(ValueError):self.h.batch_resources(b['id'],value)
            self.assertEqual(before,self.h.batch(b['id']))
        for kind in ('character_prompt','refmod_build'):
            images=[self.f.character] if kind=='character_prompt' else [self.f.image]
            with self.assertRaises(ValueError):self.h.plan(dict(kind=kind,machine='local',images=images,vram_gb=8))

    def test_storyboard_resource_only_edit_preserves_shots(self):
        b=self.h.plan(dict(kind='storyboard',machine='local',images=[self.f.image],options={'shots':[{'prompt':'A person speaking.','seconds':2}]}))
        j=b['jobs'][0];shots=copy.deepcopy(j['config']['options']['shots'])
        edited=self.h.job_edit(j['id'],j['revision'],vram_gb=9)
        self.assertEqual(shots,edited['config']['options']['shots'])
        self.assertEqual('9gb',edited['config']['options']['vram_budget'])

    def test_skip_restore_and_finish_remaining_jobs(self):
        b=self.batch();j=b['jobs'][0]
        skipped=self.h.job_stop(j['id'],j['revision'])
        self.assertEqual(('cancelled',1,0),tuple(skipped[x] for x in ('status','skipped','elapsed_seconds')))
        with patch('tela_hub.transport.Transport') as transport:
            restored=self.h.retry(j['id']);transport.assert_not_called()
        self.assertEqual(('draft',0),(restored['status'],restored['skipped']))
        self.h.job_stop(restored['id'],restored['revision']);self.h.enqueue(b['id'])
        next_job=self.h.claim('local');self.assertEqual(b['jobs'][1]['id'],next_job['id'])
        self.h.update_job(next_job['id'],'succeeded',{'elapsed_seconds':1});self.h.claim('local')
        self.assertEqual('succeeded',self.h.batch(b['id'])['status'])
        self.assertEqual('cancelled',self.h.job(j['id'])['status'])

    def test_skip_all_does_not_render_and_has_terminal_history(self):
        b=self.batch()
        for j in b['jobs']:self.h.job_stop(j['id'],j['revision'])
        self.h.enqueue(b['id']);self.assertIsNone(self.h.claim('local'))
        self.assertEqual('cancelled',self.h.batch(b['id'])['status'])
        self.assertEqual(2,len(self.h.batch(b['id'])['jobs']))

    def test_interrupt_one_job_collects_partial_output_and_continues(self):
        b=self.batch();self.h.enqueue(b['id']);j=self.h.claim('local')
        with self.assertRaises(ValueError):self.h.job_stop(j['id'],j['revision'])
        self.h.job_stop(j['id'],j['revision'],active=True)
        self.h.update_job(j['id'],'running',{'status':'running'})
        self.assertEqual('cancelling',self.h.job(j['id'])['status'])
        with patch('tela_hub.dispatch.Transport') as factory:
            transport=factory.return_value;transport.rpc.return_value={'status':'running'}
            Dispatcher(self.h).tick(self.h.job(j['id']))
            self.assertIn(({'action':'cancel','id':j['id']},),[c.args for c in transport.rpc.call_args_list])
            transport.rpc.return_value={'status':'cancelled','files':{'output.mp4':{'bytes':1,'sha256':'a'*64}}}
            Dispatcher(self.h).tick(self.h.job(j['id']))
            transport.download.assert_called_once_with(j['id'],'output.mp4',{'bytes':1,'sha256':'a'*64})
        self.assertEqual('cancelled',self.h.job(j['id'])['status'])
        self.assertEqual(b['jobs'][1]['id'],self.h.claim('local')['id'])
        self.assertEqual('running',self.h.batch(b['id'])['status'])

    def test_skip_and_claim_are_atomic(self):
        b=self.batch();self.h.enqueue(b['id']);j=b['jobs'][0]
        def skip():
            try:return Hub(self.h.data).job_stop(j['id'],j['revision'])
            except ValueError:return None
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            claiming=pool.submit(Hub(self.h.data).claim,'local');skipping=pool.submit(skip)
            claimed,skipped=claiming.result(),skipping.result()
        if skipped:self.assertEqual(b['jobs'][1]['id'],claimed['id'])
        else:self.assertEqual(j['id'],claimed['id'])
        with self.assertRaises(ValueError):self.h.job_stop(j['id'],0)

    def test_whole_group_cancel_remains_cancelled_after_individual_skip(self):
        b=self.batch();self.h.enqueue(b['id']);first=self.h.claim('local')
        self.h.update_job(first['id'],'succeeded',{'elapsed_seconds':1})
        second=self.h.claim('local');self.h.job_stop(second['id'],second['revision'],active=True)
        self.h.cancel(b['id']);self.h.update_job(second['id'],'cancelled',{'status':'cancelled'})
        self.h.claim('local');self.assertEqual('cancelled',self.h.batch(b['id'])['status'])

    def test_cli_resource_and_job_flags(self):
        args=parser().parse_args(['batches','resources','id','--unlimited-vram']);self.assertIsNone(args.vram_gb)
        args=parser().parse_args(['jobs','edit','id','--revision','1','--vram-gb','8.5']);self.assertEqual(8.5,args.vram_gb)
        for action in ('skip','cancel'):
            args=parser().parse_args(['jobs',action,'id','--revision','2']);self.assertEqual(2,args.revision)
        caps=Service(self.h).call('capabilities')
        self.assertTrue(caps['catalog']['tasks']['motion']['vram_budget_supported'])
        self.assertFalse(caps['catalog']['tasks']['refmod_build']['vram_budget_supported'])

    @unittest.skipUnless(shutil.which('ffprobe'),'Media import requires ffprobe')
    def test_external_files_need_no_preexisting_library_entry(self):
        external=Path(self.f.temp.name)/'external';external.mkdir()
        image=external/'external.png'
        image.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j5XcAAAAASUVORK5CYII='))
        voice=external/'speech.wav'
        with wave.open(str(voice),'wb') as stream:
            stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(16000);stream.writeframes(b'\0\0'*16000)
        api=Service(self.h)
        a=api.call('assets.import',{'path':str(image),'category':'ref_pics'})
        v=api.call('assets.import',{'path':str(voice),'category':'ref_voice'})
        remote=self.h.machine('local');remote.update(id='external-ssh',transport='ssh',address='user@192.0.2.1',root='/home/test/tela',python='python3',vlm_python='python3',comfy_root='/opt/ComfyUI',tela='/opt/tela/bin/tela',preset='/opt/tela/preset.txt',engine_home='/opt/tela',env={})
        self.h.machine_save(remote)
        b=api.call('batches.plan',{'kind':'lip','machine':'external-ssh','images':[a['id']],'sources':[v['id']],'prompt':'A person speaking in sync with the supplied audio.'})
        image.unlink();voice.unlink()
        c=b['jobs'][0]['config']
        self.assertTrue((self.h.data/'blobs'/c['images'][0]['blob']).is_file())
        self.assertTrue((self.h.data/'blobs'/c['source']['blob']).is_file())
        self.assertNotIn('original',c['images'][0])
        self.h.enqueue(b['id']);claimed=self.h.claim('external-ssh')
        with patch('tela_hub.dispatch.Transport') as factory:
            transport=factory.return_value;transport.rpc.return_value={'status':'running'}
            Dispatcher(self.h).tick(claimed)
            self.assertEqual({c['images'][0]['blob'],c['source']['blob']},set(transport.upload.call_args.args[0]))
            self.assertEqual('ssh',factory.call_args.args[0]['transport'])

if __name__=='__main__':unittest.main()
