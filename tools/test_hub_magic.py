"""No GPU, Comfy installation or SSH server required."""
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import test_tela_hub as fixtures
from tela_hub import agent, enhance_worker, magic_prompt, model_store, native_job
from tela_hub.service import Service


class MagicTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.HubTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.h = self.f.h

    def test_edit_and_t2i_proposals(self):
        engine = Mock()
        for kind in ('ideogram', 'ideogram_edit'):
            edit = kind == 'ideogram_edit'
            req = dict(kind=kind, machine='local', prompt='red cup', image_count=1)
            if edit:
                req.update(images=[self.f.image], secondary_images=[self.f.character])
            b = self.h.plan(req)
            w = self.h.enhance(b['id'], route='magic', brief='reflection')['jobs'][0]
            cfg = w['config']
            item, = cfg['items']
            data = ({'instruction_caption': {'high_level_instruction':'紅色'}} if edit else
                    dict(high_level_description='紅色',compositional_deconstruction=dict(background='table',elements=[])))
            engine.ask.return_value = json.dumps(data)
            with patch.object(magic_prompt, 'image_url', side_effect=lambda p:p.name):
                proposal = magic_prompt.expand(engine, item, cfg, self.h.data, Mock())
            system, parts = engine.ask.call_args.args
            self.assertEqual(magic_prompt.EDIT if edit else magic_prompt.T2I,system)
            self.assertIn('red cup\nreflection', parts[0]['text'])
            self.assertIn(item['size'], parts[0]['text'])
            self.assertEqual([self.h.asset(k)['blob'] for k in (self.f.image,self.f.character)] if edit else [],
                             [p['image_url']['url'] for p in parts if p['type']=='image_url'])
            self.assertEqual(w['id'], self.h.claim('local')['id'])
            self.h.update_job(w['id'], 'succeeded', dict(suggestions=[proposal]))
            self.h.claim('local')
            final = self.h.batch(b['id'])['jobs'][0]['config']
            self.assertEqual(data, json.loads(final['prompt']))
            self.assertNotIn('lora',final['options'])
        with self.assertRaises(ValueError):
            self.h.enhance(self.f.plan()['id'],route='magic')

    def test_muse_worker_for_every_route(self):
        p = self.h.data
        for route in ('auto','magic','muse','identity'):
            config = dict(machine={}, items=[dict(id='a')], route=route)
            (p/'config.json').write_text(json.dumps(config))
            with patch.object(enhance_worker,'check_memory',return_value=False), patch.object(
                    enhance_worker,'checked_profile',return_value={}), patch.object(
                    enhance_worker,'Muse') as muse, patch.object(magic_prompt,'expand') as magic, patch.object(
                    enhance_worker,'enhance_one') as general:
                handler=magic if route=='magic' else general
                handler.return_value=dict(id='a',prompts=['{}'])
                enhance_worker.main(p,p)
                self.assertIs(handler.call_args.args[0], muse.return_value)
                muse.return_value.close.assert_called_once()

    def test_profiles_and_text_only_lora(self):
        m = self.h.machine('local')
        root = self.h.data
        m.update(env=dict(TELA_MODELS=str(root)),comfy_root=str(root/'ComfyUI'),
                 model_policy=dict(checkpoint='a_h3.safetensors',profile_overrides=['pi']))
        self.h.machine_save(m)
        for path in ('diffusion_models/h3_image','diffusion_models/a_h3','diffusion_models/h3_controlnet',
                     'diffusion_models/viggle-remake-edit','diffusion_models/h3_fl2va_int4',
                     'loras/pi_h3_dwd_adapter','loras/anyflow2_h3_ref2va','loras/anyflow2_h3_t2va'):
            p = root/(path+'.safetensors')
            p.parent.mkdir(exist_ok=True)
            p.touch()
        groups=Service(self.h).call('machines.profile_models',dict(id='local'))
        self.assertEqual(['a_h3.safetensors','h3_fl2va_int4.safetensors'],groups['video'])
        self.assertEqual([],groups['viggle_swap'])
        for group in ('image','viggle_edit','pi','dwd_adapter','anyflow_lora'):
            self.assertEqual(1,len(groups[group]))
        m['model_profiles']={'pi':dict(checkpoint=groups['pi'][0],dwd_adapter=groups['dwd_adapter'][0])}
        options=native_job.merged_options('pi_video',m,{})
        self.assertEqual(groups['pi'][0],options['checkpoint'])
        self.assertEqual(native_job.VIDEO_INT8,options['video_vae'])
        self.assertEqual(options['video_vae'],options['video_vae_decode'])
        adapter=root/'ComfyUI/models/loras/ideogram/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors'
        adapter.parent.mkdir(parents=True)
        header=json.dumps({'test.lora_A.weight':{}}).encode()
        adapter.write_bytes(len(header).to_bytes(8,'little')+header)
        self.assertEqual([],model_store.lora_models(m))

    def test_gb10_context_recovery_is_bounded(self):
        driver=Mock()
        driver.cuInit.return_value=0
        driver.cuDevicePrimaryCtxRetain.side_effect=[2,0]
        with patch('ctypes.CDLL',return_value=driver),patch('time.sleep'),patch.object(enhance_worker,'check_memory'):
            self.assertIs(driver,enhance_worker.prepare_gb10(self.h.data))
            driver.cuDevicePrimaryCtxRetain.side_effect=[2]*4
            with self.assertRaisesRegex(RuntimeError,'CUDA 2'):
                enhance_worker.prepare_gb10(self.h.data)

    def test_abort_retry_only_before_first_item(self):
        p=self.h.data
        cfg=dict(kind='enhance_prompt')
        for stage,done,retry in [('loading',0,False),('ready',0,False),('gb10_loading',1,False),('gb10_loading',0,True)]:
            agent.atomic(p/'enhance-progress.json',dict(stage=stage,done=done))
            self.assertEqual(retry,agent.gb10_load_abort(cfg,p,-6))
        self.assertFalse(agent.gb10_load_abort(cfg,p,-9))
        self.assertFalse(agent.gb10_load_abort(dict(kind='motion'),p,-6))
        agent.atomic(p/'suggestions.json',[{}])
        self.assertFalse(agent.gb10_load_abort(cfg,p,-6))
