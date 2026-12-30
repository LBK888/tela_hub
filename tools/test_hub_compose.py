# Multi-prompt drafts, historical input counts and automatic worker checks.
import unittest
from unittest.mock import patch

import test_tela_hub as fixtures
from tela_hub.dispatch import Dispatcher
from tela_hub.service import Service
from tela_hub.transport import check_machine


class ComposeTests(unittest.TestCase):
    def setUp(self):
        f=self.f=fixtures.HubTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.h=f.h
        self.call=Service(self.h).call
        self.inputs=[f.image,f.character]
        self.prompts=['Open the gate.','Walk home.','Wave goodbye.']
        self.req=dict(kind='multi_reference',machine='local',images=self.inputs,prompts=self.prompts)

    def test_multi_reference_three_prompts_two_inputs(self):
        batch=self.call('batches.plan',self.req)
        self.assertEqual(batch['status'],'draft')
        configs=[j['config'] for j in batch['jobs']]
        self.assertEqual(self.prompts,[c['prompt'] for c in configs])
        for c in configs:
            self.assertEqual([a['id'] for a in c['images']],self.inputs)
            self.assertNotIn('story_ref',c)
        self.assertEqual(3,len({c['seed'] for c in configs}))
        self.assertEqual(1,len(self.h.batches()))
        self.assertFalse(self.call('stories.runs'))

    def test_prompt_expansion_preserves_existing_rules(self):
        b=self.call('batches.plan',dict(self.req,kind='image'))
        self.assertEqual([(p,i) for p in self.prompts for i in self.inputs],
                         [(j['config']['prompt'],j['config']['images'][0]['id']) for j in b['jobs']])

    def test_reject_invalid_lists_atomically(self):
        for extra in [dict(prompts=[]),dict(prompts=['one',' ']),dict(prompts='oops'),
                      dict(prompt='extra'),dict(kind='upscale'),dict(prompt_seconds=[1,2,3]),
                      dict(kind='native_long_video',prompt_seconds=[1,2])]:
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                self.call('batches.plan',dict(self.req,**extra))
        self.assertFalse(self.h.batches())

    def test_long_video_separate_or_chained(self):
        with self.h.db(True) as db:
            db.execute("UPDATE machines SET config=json_set(config,'$.engine_version','0.6.1')")
        req=dict(self.req,kind='native_long_video',megapixels=.2)
        self.assertEqual(3,len(self.call('batches.plan',req)['jobs']))
        for latent in [True,False]:
            job,=self.call('batches.plan',dict(req,options={'latent_chain':latent},prompt_seconds=[4,3,3]))['jobs']
            c=job['config']
            self.assertEqual(c['prompt'].split('\n||\n'),self.prompts)
            self.assertEqual([a['id'] for a in c['images']],self.inputs)
            self.assertEqual(job['window_plan']['latent_chain'],latent)
            self.assertEqual(len(job['window_plan']['frames']),3)

    def test_history_includes_segments_and_excludes_prompt_helpers(self):
        for kind in ('motion','multi_reference','motion_prompt'):
            b=self.f.plan(kind=kind,sources=[] if kind=='motion_prompt' else [self.f.source])
            self.h.update_job(b['jobs'][0]['id'],'succeeded',{})
        self.f.plan(kind='multi_reference')
        counts={a['id']:a['usage_count'] for a in self.call('assets.list')}
        self.assertEqual((2,2,0),(counts[self.f.image],counts[self.f.source],counts[self.f.character]))

    @patch('tela_hub.transport.Transport')
    def test_auto_check_save_and_failure(self,transport):
        doctor=transport.return_value.rpc
        doctor.return_value=dict(ok=True,vlm_ready=True,host='test')
        self.call('machines.save',dict(config=self.h.machine('local')))
        self.assertEqual('doctor',doctor.call_args.args[0]['action'])
        self.assertTrue(self.h.machine('local')['health']['vlm_ready'])
        self.call('machines.set_default_vram',dict(id='local',vram_gb=18))
        self.assertEqual(doctor.call_count,2)
        doctor.side_effect=OSError('worker offline')
        self.call('machines.set_comfy_root',dict(id='local',comfy_root=''))
        machine=self.h.machine('local')
        self.assertFalse(machine['health']['ok'])
        self.assertIn('offline',machine['health']['checks']['connection']['detail'])
        self.assertTrue(machine['checked'])

    @patch('tela_hub.transport.Transport')
    def test_stale_check_cannot_replace_new_settings(self,transport):
        def change(request):
            self.h.machine_save(dict(self.h.machine('local'),name='new'))
            return dict(ok=True,host='stale')
        transport.return_value.rpc.side_effect=change
        check_machine(self.h,'local',automatic=True)
        self.assertIsNone(self.h.machine('local')['health'])

    @patch('tela_hub.dispatch.Transport')
    @patch('tela_hub.transport.Transport')
    def test_check_after_activation(self,admin,worker):
        for kind in ['install_tela','update_tela','install_models']:
            with self.subTest(kind=kind):
                admin.return_value.rpc.return_value={'ok':True,'options':{}}
                preview=self.h.maintenance_prepare(kind,'local',{})
                self.h.maintenance_enqueue(preview['id'])
                job=self.h.claim('local')
                activation={'tela':kind} if kind!='install_models' else {'model_profiles':{'test':{}}}
                def answer(request):
                    if request['action']=='snapshot':
                        return dict(status='succeeded',log='',activation=activation)
                    return {}
                worker.return_value.rpc.side_effect=answer
                admin.return_value.rpc.return_value=dict(ok=True,vlm_ready=True,host='test')
                Dispatcher(self.h).tick(job)
                probe=admin.return_value.rpc.call_args.args[0]
                self.assertEqual(probe['action'],'doctor')
                self.assertEqual(probe['machine']['tela'],activation.get('tela','update_tela'))
                self.assertTrue(self.h.machine('local')['health']['vlm_ready'])
                self.assertEqual(self.h.job(job['id'])['status'],'succeeded')
                self.assertIsNone(self.h.claim('local'))  # close the finished group
