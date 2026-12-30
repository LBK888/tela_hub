"""Image editing and durable starting-pose preparation, without GPU models."""
import hashlib
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import test_tela_hub as fixtures
from tela_hub import native_job, pose_alignment
from tela_hub.service import Service


class ImageEditTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.HubTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.h=self.f.h;self.call=Service(self.h).call

    def test_independent_images_and_text_only_default_to_two_mp(self):
        b=self.h.plan(dict(kind='image',machine='local',images=[self.f.image,self.f.character],prompt='Four views of {{character}}'))
        self.assertEqual(2,len(b['jobs']))
        self.assertEqual([[self.f.image],[self.f.character]],[[a['id'] for a in j['config']['images']] for j in b['jobs']])
        for j in b['jobs']:
            c=j['config'];self.assertEqual(2.0,c['megapixels']);self.assertEqual(1,c['frames'])
            self.assertNotIn('{{character}}',c['prompt'])
        self.assertEqual([],self.h.plan(dict(kind='image',machine='local'))['jobs'][0]['config']['images'])

    def test_multi_image_candidates_preserve_reference_order_and_change_seed(self):
        b=self.h.plan(dict(kind='image_edit',machine='local',images=[self.f.image],secondary_images=[self.f.character],seed=2**32-1))
        self.assertEqual([2**32-1,0],[j['config']['seed'] for j in b['jobs']])
        for job in b['jobs']:
            c=job['config'];self.assertEqual('png',c['output_ext']);self.assertEqual(2.0,c['megapixels'])
            self.assertEqual([self.f.image,self.f.character],[r['id'] for r in c['refs']])
            args,_=native_job.command(c,self.h.data,self.h.data,False)
            refs=[args[i+1] for i,x in enumerate(args) if x=='--ref']
            self.assertTrue(refs[0].endswith('a'*64+'.png:0.92mp'))
            self.assertTrue(refs[1].endswith('b'*64+'.png:0.92mp'))
        single=self.h.plan(dict(kind='image_edit',machine='local',images=[self.f.image],image_count=1))
        self.assertEqual(1,len(single['jobs']))
        self.assertEqual('draft',single['status'])

    def test_multi_image_validation(self):
        base=dict(kind='image_edit',machine='local',images=[self.f.image])
        for invalid in (dict(images=[]),dict(images=[self.f.image,self.f.character]),dict(secondary_images=[self.f.image]),dict(image_count=0),dict(image_count=True),dict(image_count=101),dict(sources=[self.f.source])):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):self.h.plan(dict(base,**invalid))

    def test_regenerate_defaults_to_editable_draft(self):
        b=self.f.plan(seed=42);j=b['jobs'][0]
        for a in [*j['config']['images'],j['config']['source']]:(self.h.data/'blobs'/a['blob']).write_bytes(b'fixture')
        self.h.update_job(j['id'],'succeeded',{})
        copy=self.call('jobs.regenerate',dict(id=j['id']))
        self.assertEqual('draft',copy['status']);self.assertNotEqual(42,copy['jobs'][0]['config']['seed'])
        job=copy['jobs'][0];self.h.job_edit(job['id'],job['revision'],'Edited prompt')
        self.assertEqual('Edited prompt',self.h.job(job['id'])['config']['prompt'])

    def schedule(self):
        self.original=self.f.plan()['jobs'][0]
        with patch.object(pose_alignment,'extract_start_frame',return_value=14),patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
            return self.call('jobs.align_pose',dict(id=self.original['id'],revision=self.original['revision'],method='h3'))

    def complete(self,worker):
        path=self.h.data/'results'/(worker['id']+'.png');path.write_bytes(b'aligned image')
        self.h.update_job(worker['id'],'succeeded',dict(files={'output.png':dict(bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())}))

    def test_alignment_queues_h3_then_applies_once_without_changing_prompt(self):
        b=self.schedule();worker=b['jobs'][0];original=self.original
        self.assertEqual(('queued','image_edit',1),(b['status'],b['kind'],len(b['jobs'])))
        self.assertIn('<Picture 2>',worker['config']['prompt'])
        with self.assertRaises(ValueError):self.h.enqueue(original['batch'])
        with self.assertRaises(ValueError):self.call('batches.bulk',dict(id=original['batch'],revisions={original['id']:1},action='enqueue'))
        with self.assertRaises(ValueError):self.call('jobs.align_pose',dict(id=original['id'],revision=1))
        self.complete(worker)
        with self.assertRaises(ValueError):self.h.enqueue(original['batch'])
        with patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
            pose_alignment.step(self.h);pose_alignment.step(self.h)
        j=self.h.batch(original['batch'])['jobs'][0]
        self.assertEqual(2,j['revision']);self.assertEqual(1,j['pose_alignment']['applied'])
        self.assertEqual(self.f.character,j['config']['images'][0]['id'])
        self.assertEqual(original['config']['prompt'],j['config']['prompt'])
        self.assertEqual(original['config']['images'],j['config']['original_images'])
        self.assertEqual('queued',self.h.enqueue(original['batch'])['status'])

    def test_selected_pose_enhance_and_enqueue(self):
        b=self.f.plan(images=[self.f.image,self.f.add_asset('ref_pics','second.png','a2'*32+'.png')])
        first,second=b['jobs']
        detector=Path(self.f.temp.name)/'models/detection/vitpose-l-wholebody.onnx'
        detector.parent.mkdir(parents=True,exist_ok=True)
        detector.touch()
        m=self.h.machine('local')
        m['comfy_root']=self.f.temp.name
        self.h.machine_save(m)
        with self.h.db(True) as db:
            db.execute('UPDATE machines SET health=?', ('{"vlm_ready":true}',))
        with patch.object(pose_alignment,'extract_start_frame',return_value=10),patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
            helpers=self.call('batches.align_pose',dict(id=b['id'],revisions={first['id']:1},method='ideogram',enhance=True,auto_enqueue=True))
            self.assertEqual(helpers['kind'],'ideogram_edit')
            self.assertIn('rendering style from the first image',helpers['jobs'][0]['config']['prompt'])
            self.assertEqual(helpers['jobs'][0]['config']['options']['snapback'],'off')
            worker=self.h.claim('local')
            self.complete(worker)
            self.h.claim('local')
            pose_alignment.step(self.h)
            pose_alignment.step(self.h)
            with self.assertRaises(ValueError):self.h.enqueue(b['id'])
            enhance=self.h.claim('local')
            self.assertEqual(enhance['config']['kind'],'enhance_prompt')
            self.assertIn(self.f.character,enhance['config']['asset_map'])
            self.h.update_job(enhance['id'],'succeeded',dict(suggestions=[dict(id=first['id'],prompts=['improved'])]))
            self.h.claim('local')
            pose_alignment.step(self.h)
            pose_alignment.step(self.h)
            j=self.h.job(first['id'])
            self.assertEqual('queued',j['status'])
            self.assertNotEqual(b['id'],j['batch'])
            self.assertEqual('improved',j['config']['prompt'])
            self.assertEqual('draft',self.h.job(second['id'])['status'])

    def test_pose_auto_queue_aborts_on_edit_or_worker_failure(self):
        for edit in (True,False):
            job=self.f.plan()['jobs'][0]
            with patch.object(pose_alignment,'extract_start_frame',return_value=10),patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
                b=self.call('batches.align_pose',dict(id=job['batch'],revisions={job['id']:1},method='h3',auto_enqueue=True))
                with self.assertRaises(ValueError):self.h.enhance(job['batch'])
                worker=self.h.claim('local')
                if edit:
                    self.h.job_edit(job['id'],1,'changed')
                    self.complete(worker)
                else:self.h.update_job(worker['id'],'failed')
                self.h.claim('local')
                pose_alignment.step(self.h)
                target=self.h.batch(job['batch'])['jobs'][0]
                self.assertEqual('draft',target['status'])
                self.assertEqual('stopped',target['pose_alignment']['phase'])
                self.assertEqual(self.f.image,target['config']['images'][0]['id'])

    def test_pose_whole_batch_uses_one_frame_and_waits_for_last(self):
        other=self.f.add_asset('ref_pics','other.png','b2'*32+'.png')
        b=self.f.plan(images=[self.f.image,other])
        revisions={j['id']:j['revision'] for j in b['jobs']}
        with patch.object(pose_alignment,'extract_start_frame',return_value=10) as extract,patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
            result=self.call('batches.align_pose',dict(id=b['id'],revisions=revisions,method='h3',auto_enqueue=True))
            self.assertEqual(1,extract.call_count)
            self.assertEqual(2,len(result['jobs']))
            self.complete(self.h.claim('local'))
            pose_alignment.step(self.h)
            self.assertEqual('draft',self.h.batch(b['id'])['status'])
            self.complete(self.h.claim('local'))
            self.h.claim('local')
            pose_alignment.step(self.h)
            self.assertEqual('queued',self.h.batch(b['id'])['status'])

    def test_lora_scan_and_segment_command(self):
        from tela_hub import model_store,agent
        import struct,json
        folder=Path(self.f.temp.name)/'models/loras/test'
        folder.mkdir(parents=True,exist_ok=True)
        header=json.dumps({'__metadata__':{'ss_base_model_version':'minimax_h3_ref2va'},'layer.lora_A.weight':{}}).encode()
        weight=folder/'sample.safetensors'
        weight.write_bytes(struct.pack('<Q',len(header))+header)
        def write_adapter(name,keys):
            header=json.dumps({'__metadata__':{'ss_base_model_version':'ideogram4.6'},**dict.fromkeys(keys,{})}).encode()
            (folder/name).write_bytes(struct.pack('<Q',len(header))+header)
        layer='diffusion_model.layers.0.attention.qkv'
        write_adapter('realism.safetensors',[layer+'.lokr_w1',layer+'.lokr_w2',layer+'.alpha'])
        write_adapter('incomplete.safetensors',[layer+'.lokr_w1','other.lokr_w2'])
        write_adapter('checkpoint.safetensors',[layer+'.weight'])
        (folder/'bad.safetensors').write_bytes(b'bad')
        m=self.h.machine('local')
        m['comfy_root']=self.f.temp.name
        models=model_store.lora_models(m)
        lokr=next(x for x in models if x['name']=='test/realism.safetensors')
        self.assertEqual(('LoKr','ideogram4.6','ComfyUI'),(lokr['format'],lokr['family'],lokr['source']))
        self.assertFalse(any(x['name'] in ('test/incomplete.safetensors','test/checkpoint.safetensors') for x in models))
        self.assertEqual('minimax_h3_ref2va',next(x for x in models if x['name']=='test/sample.safetensors')['family'])
        self.assertFalse(any(x['name']=='test/bad.safetensors' for x in models))
        value=str(weight)+':0.35:fold'
        c=self.f.plan(options=dict(lora=[value]))['jobs'][0]['config']
        cmd=agent.segment_command(c,folder,folder,folder)
        self.assertEqual(value,cmd[cmd.index('--lora')+1])
        with self.assertRaises(ValueError):self.f.plan(options=dict(lora=value))

    def test_compare_revert_and_reapply_are_revision_bound(self):
        worker=self.schedule()['jobs'][0]
        self.complete(worker)
        with patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
            pose_alignment.step(self.h)
        key=self.original['id']
        batch=self.original['batch']
        j=self.h.batch(batch)['jobs'][0]
        self.assertEqual(self.f.character,j['pose_alignment']['guide_id'])
        args=dict(id=key,revision=2,choice='original')
        with patch.object(Path,'is_file',return_value=True):
            restored=self.call('jobs.pose_image',args)
            with self.assertRaises(ValueError):self.call('jobs.pose_image',args)
            self.assertEqual(3,restored['revision'])
            self.assertEqual(self.original['config']['images'],restored['config']['images'])
            self.assertEqual(self.original['config']['prompt'],restored['config']['prompt'])
            self.assertEqual(self.original['config']['seed'],restored['config']['seed'])
            self.assertNotIn('pose_alignment',restored['config'])
            self.assertEqual(j['config']['images'],restored['config']['aligned_images'])
            reapplied=self.call('jobs.pose_image',dict(id=key,revision=3,choice='aligned'))
            self.assertEqual(j['config']['images'],reapplied['config']['images'])
            self.h.enqueue(batch)
            with self.assertRaises(ValueError):self.call('jobs.pose_image',dict(id=key,revision=4,choice='original'))

    def test_restore_stops_pending_automatic_queue(self):
        j=self.f.plan()['jobs'][0]
        with patch.object(pose_alignment,'extract_start_frame',return_value=10),patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
            self.call('batches.align_pose',dict(id=j['batch'],revisions={j['id']:1},method='h3',auto_enqueue=True))
            self.complete(self.h.claim('local'))
            pose_alignment.step(self.h)
            with patch.object(Path,'is_file',return_value=True):
                self.call('jobs.pose_image',dict(id=j['id'],revision=2,choice='original'))
            self.h.claim('local')
            pose_alignment.step(self.h)
            current=self.h.batch(j['batch'])['jobs'][0]
            self.assertEqual('draft',current['status'])
            self.assertEqual('stopped',current['pose_alignment']['phase'])
            self.assertEqual(self.f.image,current['config']['images'][0]['id'])

    def test_retry_uses_original(self):
        worker=self.schedule()['jobs'][0]
        self.complete(worker)
        with patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
            pose_alignment.step(self.h)
        with patch.object(pose_alignment,'extract_start_frame',return_value=10),patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):
            retry=self.call('jobs.align_pose',dict(id=self.original['id'],revision=2,method='h3'))
            self.assertEqual(self.f.image,retry['jobs'][0]['config']['images'][0]['id'])

    def test_alignment_does_not_overwrite_changed_or_cancelled_draft(self):
        for cancel in (False,True):
            with self.subTest(cancel=cancel):
                b=self.schedule();worker=b['jobs'][0];j=self.original
                if cancel:self.h.cancel(j['batch'])
                else:self.h.job_edit(j['id'],j['revision'],'User changed this prompt')
                self.complete(worker)
                with patch.object(self.h,'asset_import',return_value=self.h.asset(self.f.character)):pose_alignment.step(self.h)
                current=self.h.job(j['id'])
                self.assertEqual(j['config']['images'],current['config']['images'])
                if not cancel:self.assertEqual('User changed this prompt',current['config']['prompt'])

    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg required')
    def test_frame_ten_and_black_intro_fallback(self):
        folder=Path(self.f.temp.name);source=folder/'guide.mp4';output=folder/'pose.png'
        def video(filter):
            subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i',filter,'-c:v','libx264','-pix_fmt','yuv420p',str(source)],check=True,capture_output=True)
        video('testsrc2=size=96x128:rate=24:duration=1')
        self.assertEqual(10,pose_alignment.extract_start_frame(source,output))
        video("testsrc2=size=96x128:rate=24:duration=1,drawbox=color=black:t=fill:enable='lt(n,12)'")
        self.assertEqual(13,pose_alignment.extract_start_frame(source,output))
        video('color=white:size=96x128:rate=24:duration=1')
        with self.assertRaisesRegex(ValueError,'blank'):pose_alignment.extract_start_frame(source,output)


if __name__=='__main__':unittest.main()
