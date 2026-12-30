"""Native H3 timeline contracts shared by the Hub, enhancement and worker."""
from pathlib import Path
import unittest
from unittest.mock import patch

import test_tela_hub as fixtures
from tela_hub import agent,continuity as cw,native_job


class WindowTests(unittest.TestCase):
    def test_catalog_defaults_leave_advanced_windows_unset(self):
        from tela_hub.catalog import catalog
        task=catalog()['tasks']['native_long_video']
        self.assertFalse({'window_frames','window_overlap'} & task['defaults'].keys())
        self.assertEqual(3,self.plan(target_segments=3,options=task['defaults'])['window_plan']['count'])

    def setUp(self):
        self.f=fixtures.HubTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.h=self.f.h
        with self.h.db(True) as db:
            db.execute("UPDATE machines SET health=json_set(health,'$.gpu_total_mib',32768)")

    def plan(self,**args):
        request=dict(machine='local',kind='native_long_video',seconds=20)
        request.update(args)
        return self.h.plan(request)['jobs'][0]

    def test_auto_and_targeted_plans_reach_native_command(self):
        for target,lengths in [(None,[141,119,119,102]),(3,[175,153,153]),(5,[141]+[85]*4)]:
            with self.subTest(target=target):
                job=self.plan(target_segments=target,options={'latent_chain':False})
                p=job['window_plan']
                self.assertEqual(lengths,p['frames'])
                self.assertEqual(len(lengths),p['count'])
                self.assertFalse(p['adjusted'])
                self.assertEqual(32,p['budget_gb'])
                args,_=native_job.command(job['config'],self.h.data,Path(self.f.temp.name),False)
                for flag in ('window_frames','window_overlap'):
                    self.assertEqual(str(p[flag]),args[args.index('--'+flag.replace('_','-'))+1])
                self.assertNotIn('--target-segments',args)

    def test_budget_and_resolution_adjustments_propagate_to_vlm(self):
        job=self.plan(target_segments=2,vram_gb=8)
        p=job['window_plan']
        self.assertTrue(p['adjusted'])
        self.assertEqual(8,p['budget_gb'])
        self.assertGreater(p['count'],2)
        worker=self.h.enhance(job['batch'])['jobs'][0]
        self.assertEqual(p['frames'],worker['config']['items'][0]['plan_frames'])
        self.assertGreater(self.plan(target_segments=2,megapixels=5)['window_plan']['count'],2)
        self.assertEqual(8,self.plan(options={'vram_budget':'8192mb'})['window_plan']['budget_gb'])
        self.assertEqual(32,self.plan(vram_gb=48)['window_plan']['budget_gb'])

    def test_resource_changes_preserve_script_and_recalculate_shared_story(self):
        self.h.machine_vram('local',8)
        j=self.plan(target_segments=3)
        self.assertTrue(j['window_plan']['adjusted'])
        restored=self.h.batch_resources(j['batch'],None)['jobs'][0]
        self.assertEqual(3,restored['window_plan']['count'])
        script=self.plan(prompt='enter || wave || exit',vram_gb=32,options={'latent_chain':False})
        with self.assertRaises(ValueError):self.h.batch_resources(script['batch'],8)
        self.assertEqual(script['config'],self.h.job(script['id'])['config'])
        worker=self.h.enhance(script['batch'])['jobs'][0]
        windows=worker['config']['items'][0]['windows']
        self.assertEqual([175,153,153],[w['frames'] for w in windows])
        self.assertEqual(['enter','wave','exit'],[w['prompt'] for w in windows])

    def test_explicit_overrides_and_validation(self):
        manual=dict(window_frames=141,window_overlap=39)
        job=self.plan(options=manual)
        self.assertEqual([141,102,102,102,34],job['window_plan']['frames'])
        self.assertNotIn('window_planning',job['config'])
        for value in (0,-1,1.25,True,'4'):
            with self.assertRaises(ValueError):self.plan(target_segments=value)
        with self.assertRaises(ValueError):self.plan(kind='image',target_segments=2)
        with self.assertRaises(ValueError):self.plan(target_segments=2,options=manual)
        self.assertEqual([39],self.plan(seconds=1)['window_plan']['frames'])
        self.assertLessEqual(sum(self.plan(seconds=600)['window_plan']['frames']),14400)

    def test_capacity_probe_and_remote_fallback(self):
        with patch.object(agent.subprocess,'check_output',return_value='RTX, 24576\n'):
            self.assertEqual({'gpu_total_mib':24576},agent.gpu_capacity())
        with patch.object(agent.subprocess,'check_output',return_value='NVIDIA GB10, [N/A]\n'),\
                patch.object(Path,'read_text',return_value='MemTotal: 134217728 kB\n'):
            health=agent.gpu_capacity()
        with patch.object(agent,'gpu_capacity',side_effect=AssertionError('must not probe the Hub host')):
            ctx=cw.memory_context(dict(transport='ssh',health=health),[],[])
            self.assertEqual(96,ctx['capacity_gb'])
            fallback=cw.memory_context(dict(transport='ssh'),[],[])
            self.assertEqual('fallback',fallback['memory_source'])

    def test_native_grid_roundtrip(self):
        for k in range(0,847,7):
            frames=5+17*k
            for cap in (39,73,141,396):
                for goal in (None,1,5,20):
                    w,o,n=cw.balanced_windows(frames,cap,goal)
                    lengths=cw.window_lengths(frames,dict(window_frames=w,window_overlap=o))
                    self.assertEqual((n,frames),(len(lengths),sum(lengths)))
                    self.assertGreater(min(lengths),0)
                    self.assertLessEqual(w,min(cap,frames))
                    if goal is None and cap>=73:
                        self.assertGreaterEqual(lengths[-1],.5*frames/n)
