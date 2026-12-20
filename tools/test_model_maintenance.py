"""Model publication, task contracts and direct maintenance queue regression tests."""
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import time
import sys
import shutil
import quiet_process as subprocess
import unittest
from unittest.mock import patch
import zipfile

import test_tela_hub as fixtures
from tela_hub import maintenance, model_store, native_job
from tela_hub.catalog import TASKS


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.HubTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.h = self.f.h
        self.folder = Path(self.f.temp.name)

    def test_task_contract_rejects_hidden_media_and_unused_options(self):
        for kind, fields in [('image', {'segments', 'duration', 'audio'}),
                             ('upscale', {'resolution', 'seed', 'duration', 'audio', 'prompt'}),
                             ('refmod_build', {'resolution', 'seed', 'duration', 'audio', 'prompt'})]:
            self.assertFalse(fields.intersection(TASKS[kind]['form']['fields']))
        for request in [dict(kind='image', images=[self.f.image], voices=[self.f.voice]),
                        dict(kind='reference_video', images=[self.f.image], sources=[self.f.source]),
                        dict(kind='upscale', images=[self.f.image], options={'audio':'none'})]:
            with self.subTest(request=request), self.assertRaises(ValueError):
                self.h.plan(dict(request, machine='local'))

    def test_profile_precedence_and_locked_audio_occurs_once(self):
        machine = self.h.machine('local')
        machine['model_profiles'] = {'pi': {'checkpoint':'base', 'dwd_adapter':'decoder', 'steps':2}}
        self.h.machine_save(machine)
        # A real six-section prompt comes from an existing segmented draft.
        prompt = self.f.plan()['jobs'][0]['config']['prompt']
        request = dict(kind='pi_video',machine='local',images=[],prompt=prompt)
        job = self.h.plan(request)['jobs'][0]['config']
        self.assertEqual(2, job['options']['steps'])
        self.assertEqual(8, self.h.plan(dict(request,options={'steps':8}))['jobs'][0]['config']['options']['steps'])
        b = self.h.plan(dict(kind='talking_video',machine='local',images=[self.f.image],
                            voices=[self.f.voice],options={'audio':'asset:'+self.f.voice}))
        folder=self.folder/'command';folder.mkdir()
        args,_=native_job.command(b['jobs'][0]['config'],self.folder,folder,False)
        audio = str(self.folder/'blobs'/self.h.asset(self.f.voice)['blob'])
        self.assertEqual(1,args.count(audio))
        self.assertEqual(audio,args[args.index('--audio')+1])

    def test_direct_maintenance_queue_is_atomic_and_idempotent(self):
        preview = {'ok':True,'target_version':'v0.5.19',
                   'options':{'version':'v0.5.19','release_data':{'tag_name':'v0.5.19','assets':[]}}}
        with patch('tela_hub.transport.Transport') as transport:
            transport.return_value.rpc.return_value=preview
            plan=self.h.maintenance_prepare('install_tela','local',{})
        batch=self.h.maintenance_enqueue(plan['id'])
        self.assertEqual('queued',batch['status'])
        self.assertEqual('queued',batch['jobs'][0]['status'])
        self.assertEqual('v0.5.19',batch['jobs'][0]['config']['options']['version'])
        self.assertEqual(batch['id'],self.h.maintenance_enqueue(plan['id'])['id'])
        self.assertEqual(1,len(self.h.batches()))

    def test_inspection_rejects_changed_machine(self):
        with patch('tela_hub.transport.Transport') as transport:
            transport.return_value.rpc.return_value={'ok':True,'options':{}}
            plan=self.h.maintenance_prepare('install_models','local',{})
        machine=self.h.machine('local');machine['name']='Changed';self.h.machine_save(machine)
        with self.assertRaisesRegex(ValueError,'settings changed'):
            self.h.maintenance_enqueue(plan['id'])
        self.assertEqual([],self.h.batches())

    def test_anyflow_loads_one_adapter_without_implicit_preset(self):
        machine=self.h.machine('local')
        checkpoint=self.folder/'base.safetensors';checkpoint.touch()
        adapter=self.folder/'anyflow.safetensors';adapter.touch()
        machine['model_profiles']={'anyflow':{'checkpoint':str(checkpoint),'lora':[str(adapter)+':1:branch']}}
        self.h.machine_save(machine)
        job=self.h.plan(dict(kind='anyflow_video',machine='local',images=[self.f.image]))['jobs'][0]['config']
        args,_=native_job.command(job,self.folder,self.folder)
        self.assertNotIn('--preset',args)
        self.assertEqual(1,args.count('--lora'))
        self.assertEqual(1,args.count(str(adapter)+':1:branch'))

    def test_dwd_rejects_low_bit_base_and_facefix_locks_source_audio(self):
        prompt=self.f.plan()['jobs'][0]['config']['prompt']
        for quant in ('nvfp4','int4'):
            with self.assertRaisesRegex(ValueError,'INT8/BF16'):
                self.h.plan(dict(kind='pi_video',machine='local',images=[],prompt=prompt,
                                 options={'checkpoint':'base-'+quant+'.safetensors','dwd_adapter':'decoder'}))
        mask=self.f.add_asset('ref_masks','mask.png','e'*64+'.png')
        job=self.h.plan(dict(kind='facefix',machine='local',images=[self.f.image],
                            megapixels=1.2,options={'canvas_id':self.f.source,'mask_id':mask,'audio':'forced'}))['jobs'][0]['config']
        self.assertEqual('810x1440',job['final_size'])
        args,_=native_job.command(job,self.folder,self.folder,False)
        self.assertEqual(str(self.folder/'blobs'/self.h.asset(self.f.source)['blob']),args[args.index('--audio')+1])

    @patch('tela_hub.model_store.blackwell',return_value=False)
    def test_read_only_shared_models(self, gpu):
        tela=self.folder.resolve()/'primary'
        comfy=self.folder.resolve()/'ComfyUI'
        m=dict(self.h.machine('local'),comfy_root=str(comfy),env=dict(TELA_MODELS=str(tela),COMFYUI_MODELS='off'))
        spec=dict(name='test_h3.safetensors',category='diffusion_models',repo='example')
        header=json.dumps({'x.lora_A.weight':{'data_offsets':[0,1]}}).encode()
        raw=struct.pack('<Q',len(header))+header+b'Z'
        shared=comfy/'models'/'diffusion_models'/'nested'/spec['name']
        with patch.dict(model_store.MODELS,fixture=spec):
            def check():return model_store.inspect(m,['fixture'])['items'][0]
            self.assertEqual(check()['status'],'download')
            shared.parent.mkdir(parents=True)
            shared.write_bytes(raw)
            self.assertEqual(model_store.model_env(m)['COMFYUI_MODELS'],str(comfy/'models'))
            self.assertEqual(check()['status'],'installed')
            self.assertEqual(check()['location'],'ComfyUI')
            self.assertEqual(native_job.model(spec['name'],m),str(shared))
            self.assertIn(spec['name'],model_store.h3_models(m))
            with patch.object(model_store,'publish') as publish:
                model_store.install(m,['fixture'])
                publish.assert_not_called()
            self.assertEqual(list(shared.parent.iterdir()),[shared])
            primary=tela/'diffusion_models'/spec['name']
            primary.parent.mkdir(parents=True)
            primary.write_bytes(raw)
            self.assertEqual(check()['location'],'Tela')
            self.assertEqual(native_job.model(spec['name'],m),str(primary))
            primary.write_bytes(b'invalid')
            self.assertEqual(check()['status'],'conflict')
            for root in (tela,comfy/'models'):
                (root/'loras').mkdir()
                (root/'loras'/'same.safetensors').write_bytes(raw)
            self.assertEqual([x['path'] for x in model_store.lora_models(m)],[str(tela/'loras'/'same.safetensors')])
            self.assertEqual(model_store.model_env(dict(m,comfy_root=''))['COMFYUI_MODELS'],'off')

    def test_copy_resume_checksum_and_conflict_preserve_files(self):
        header=json.dumps({'x':{'dtype':'U8','shape':[1],'data_offsets':[0,1]}}).encode()
        raw=struct.pack('<Q',len(header))+header+b'Z'
        source=self.folder/'source.safetensors';source.write_bytes(raw)
        target=self.folder/'models'/'target.safetensors';target.parent.mkdir()
        target.with_name(target.name+'.partial').write_bytes(raw[:20])
        item=dict(name=target.name,target=str(target),source=str(source),status='copy',bytes=len(raw),
                  source_mtime=source.stat().st_mtime_ns,sha256=hashlib.sha256(raw).hexdigest())
        model_store.publish(item)
        self.assertEqual(raw,target.read_bytes())
        self.assertFalse(target.with_name(target.name+'.partial').exists())
        with self.assertRaises(ValueError):model_store.publish(dict(item,sha256='0'*64))
        self.assertEqual(raw,target.read_bytes())
        target.write_bytes(b'conflicting original')
        with self.assertRaises(ValueError):model_store.publish(item)
        self.assertEqual(b'conflicting original',target.read_bytes())

    def test_complete_partial_is_verified_without_downloading_again(self):
        header=json.dumps({'x':{'dtype':'U8','shape':[1],'data_offsets':[0,1]}}).encode()
        raw=struct.pack('<Q',len(header))+header+b'Z'
        target=self.folder/'recovered.safetensors'
        target.with_name(target.name+'.partial').write_bytes(raw)
        item=dict(target=str(target),name=target.name,status='download',bytes=len(raw),
                  sha256=hashlib.sha256(raw).hexdigest(),repo='fixture/repo',revision='fixed',file='weights')
        with patch('tela_hub.model_store.urllib.request.urlopen',side_effect=AssertionError('Completed data should be reused')):
            model_store.publish(item)
        self.assertEqual(raw,target.read_bytes())

    def test_killed_model_installer_releases_lock_for_retry(self):
        lock=self.folder/'install.lock';ready=self.folder/'ready'
        code='from pathlib import Path;import time;from tela_hub.model_store import model_lease\nwith model_lease(Path('+repr(str(lock))+')):\n Path('+repr(str(ready))+').touch()\n time.sleep(90)\n'
        child=subprocess.Popen([sys.executable,'-c',code])
        try:
            for _ in range(100):
                if ready.exists():break
                time.sleep(.03)
            self.assertTrue(ready.exists())
            with self.assertRaises(RuntimeError):
                with model_store.model_lease(lock):self.fail('Concurrent installer entered')
            child.terminate();child.wait(timeout=10)
            with model_store.model_lease(lock):pass
        finally:
            if child.poll() is None:child.kill();child.wait()

    def test_changed_local_source_invalidates_confirmed_plan(self):
        item=dict(id='private',name='custom.safetensors',revision=None,sha256=None,target='target',
                  bytes=100,status='copy',source='original',source_mtime=1)
        plan={'ok':True,'items':[item]}
        current={'ok':True,'items':[dict(item,source_mtime=2)]}
        with patch('tela_hub.model_store.inspect',return_value=current),patch('tela_hub.model_store.publish') as publish:
            with self.assertRaisesRegex(ValueError,'source changed'):model_store.install({},plan=plan)
            publish.assert_not_called()

    def test_native_survivor_keeps_slot_after_both_parent_processes_exit(self):
        from tela_hub import agent
        base=self.folder/'orphan';job=base/'jobs'/'test';job.mkdir(parents=True)
        agent.atomic(job/'status.json',{'status':'running','pid':2147483647,'child_pid':2147483646,'updated':time.time()-60})
        agent.atomic(job/'native-child.json',{'pid':os.getpid(),'pid_stamp':agent.process_stamp(os.getpid())})
        result=agent.rpc(base,{'action':'snapshot','id':'test'})
        self.assertEqual('orphaned',result['status'])
        with self.assertRaisesRegex(ValueError,'still alive'):agent.rpc(base,{'action':'retry','id':'test'})

    def test_refmod_blob_can_be_uploaded_through_real_transport(self):
        from tela_hub.transport import Transport
        header=json.dumps({'x':{'dtype':'U8','shape':[1],'data_offsets':[0,1]}}).encode()
        source=self.folder/'reference.safetensors';source.write_bytes(struct.pack('<Q',len(header))+header+b'Z')
        asset=self.h.asset_import(source,'ref_mods')
        machine=self.h.machine('local');machine['root']=str(self.folder/'target')
        transport=Transport(machine,self.h.data);transport.deploy();transport.upload([asset['blob']])
        self.assertEqual({asset['blob']:True},transport.rpc({'action':'have','blobs':[asset['blob']]}))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_canvas_and_mask_share_cover_crop_and_padding(self):
        base=self.folder/'geometry';(base/'blobs').mkdir(parents=True);job=self.folder/'geometry-job';job.mkdir()
        canvas=base/'blobs/canvas.png';mask=base/'blobs/mask.png'
        for target,filters in [(canvas,'color=blue:s=128x64'),(mask,'color=black:s=128x64,drawbox=x=0:y=0:w=32:h=64:color=white:t=fill')]:
            subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i',filters,'-frames:v','1',str(target)],check=True)
        config=dict(kind='facefix',options={'canvas_id':'c','mask_id':'m'},size='96x64',final_size='64x64',frames=1,
                    asset_map={'c':{'blob':'canvas.png'},'m':{'blob':'mask.png'}})
        native_job.prepare_canvas(config,base,job)
        raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',config['_prepared_media']['mask_id'],'-f','rawvideo','-pix_fmt','gray','-'])
        self.assertEqual(96*64,len(raw))
        self.assertEqual({0},set(raw),'The left strip should be cropped away, not stretched into the mask')

    @unittest.skipUnless(os.name=='nt','Windows archive installer layout')
    def test_release_variant_identity_and_nested_install_retry(self):
        payload=io.BytesIO()
        with zipfile.ZipFile(payload,'w') as archive:archive.writestr('nested/tela.exe',b'fixture')
        raw=payload.getvalue();machine=self.h.machine('local');machine['engine_home']=str(self.folder/'engine')
        real_replace=os.replace
        def publish(source,target):
            if Path(source).is_dir():self.assertTrue((Path(source)/'installation.json').is_file())
            return real_replace(source,target)
        installed=[]
        for cuda in ('cu128','cu134'):
            name='tela-windows-x86_64-'+cuda+'.zip'
            release={'tag_name':'v0.5.19','assets':[{'name':name,'browser_download_url':'https://example.invalid/fixture',
                       'digest':'sha256:'+hashlib.sha256(raw).hexdigest()}]}
            config={'machine':machine,'options':{'cuda':cuda,'release_data':release}}
            with patch('tela_hub.maintenance.platform.machine',return_value='AMD64'), \
                 patch('tela_hub.maintenance.subprocess.run'), \
                 patch('tela_hub.maintenance.subprocess.check_output',return_value='tela 0.5.19'), \
                 patch('tela_hub.maintenance.urllib.request.urlopen',return_value=io.BytesIO(raw)), \
                 patch('tela_hub.maintenance.os.replace',side_effect=publish), \
                 patch('tela_hub.maintenance.fetch_json',side_effect=AssertionError('Must use frozen release')):
                first=maintenance.install_engine(config,self.folder)
            with patch('tela_hub.maintenance.subprocess.check_output',return_value='tela 0.5.19'), \
                 patch('tela_hub.maintenance.urllib.request.urlopen',side_effect=AssertionError('Should reuse verified layout')):
                retry=maintenance.install_engine(config,self.folder)
            self.assertEqual(first['tela'],retry['tela']);installed.append(first['tela'])
        self.assertNotEqual(*installed)


if __name__=='__main__':unittest.main()
