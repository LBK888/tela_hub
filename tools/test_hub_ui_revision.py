"""Regression coverage for Hub background subprocesses and UI planning options."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from tela_hub.core import media_info
from tela_hub.transport import Transport
from tela_hub.core import Hub
import test_tela_hub as hub_tests
import quiet_process


class QuietWindowTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows console behavior')
    def test_thumbnail_probe_and_ssh_poll_do_not_allocate_consoles(self):
        calls = []
        def fake_process(command, **kwargs):
            calls.append(kwargs)
            process = Mock(args=command)
            process.__enter__ = Mock(return_value=process)
            process.__exit__ = Mock(return_value=False)
            process.communicate.return_value = (b'{"streams":[],"result":{"status":"running"}}', b'')
            process.poll.return_value = 0
            return process
        with tempfile.TemporaryDirectory() as data, patch('subprocess.Popen', side_effect=fake_process):
            media_info(Path('reference.png'))
            transport = Transport(dict(transport='ssh', python='python3', root='/tmp/tela', address='user@host'), data)
            transport.rpc(dict(action='snapshot', id='job'))
        self.assertEqual(2, len(calls))
        for options in calls:
            self.assertTrue(options.get('creationflags', 0) & subprocess.CREATE_NO_WINDOW,
                            'Thumbnail/progress subprocesses must not allocate a Windows console')
            self.assertTrue(options['startupinfo'].dwFlags & subprocess.STARTF_USESHOWWINDOW)
            self.assertEqual(subprocess.SW_HIDE, options['startupinfo'].wShowWindow)

    @unittest.skipUnless(os.name == 'nt', 'Windows console behavior')
    def test_nested_worker_process_has_no_console_and_preserves_process_group(self):
        options = quiet_process.options({'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP})
        self.assertTrue(options['creationflags'] & subprocess.CREATE_NEW_PROCESS_GROUP)
        code = 'import ctypes,json;print(json.dumps({"console":int(ctypes.windll.kernel32.GetConsoleWindow())}))'
        with quiet_process.Popen([sys.executable, '-c', code], stdout=quiet_process.PIPE,
                                 creationflags=subprocess.CREATE_NEW_PROCESS_GROUP) as child:
            out,_ = child.communicate(timeout=10)
        self.assertEqual({'console': 0}, json.loads(out))


class PlanningRevisionTests(unittest.TestCase):
    def setUp(self):
        self.fixture=hub_tests.HubTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.h=self.fixture.h

    def plan(self, **kwargs):
        return self.fixture.plan(**kwargs)

    def test_resolution_budget_and_overlap_defaults(self):
        job=self.plan()['jobs'][0]['config']
        self.assertEqual(('832x1440','810x1440'),(job['size'],job['final_size']))
        self.assertEqual((10,3,1.5),(job['chunk_seconds'],job['overlap_seconds'],job['context_seconds']))
        for aspect in ('9:16','16:9','1:1','3:4','4:3','2:3','3:2','21:9','original'):
            job=self.plan(megapixels=.8,aspect_ratio=aspect)['jobs'][0]['config']
            w,h=map(int,job['size'].split('x'))
            self.assertLessEqual(w*h,800000)
            self.assertEqual((0,0),(w%32,h%32))
        legacy=self.plan(size='832x1504',context_seconds=.5)['jobs'][0]['config']
        self.assertEqual(('832x1504',.5),(legacy['size'],legacy['context_seconds']))
        for invalid in ({'size':'832x1504','megapixels':1.2},{'overlap_seconds':3,'context_seconds':1.5},{'megapixels':-1}):
            with self.assertRaises(ValueError):self.plan(**invalid)

    def test_missing_prompt_plans_both_categories_without_overwriting_existing_fields(self):
        pic=self.h.asset(self.fixture.image)
        char=self.h.asset(self.fixture.character)
        self.h.asset_edit(pic['id'],pic['revision'],'Manual character',' ')
        self.h.asset_edit(char['id'],char['revision'],'','Manual unused background')
        result=self.h.plan_missing_prompts({'machine':'local'})
        self.assertEqual((2,2),(len(result['batches']),result['images']))
        configs={b['kind']:b['jobs'][0]['config'] for b in result['batches']}
        m=configs['motion_prompt']['images'][0];c=configs['character_prompt']['images'][0]
        self.assertEqual(['scene'],m['missing_fields'])
        self.assertEqual('Manual character',m['description'])
        self.assertEqual(['description'],c['missing_fields'])
        # A manual edit to a different field must not block safely filling scene.
        current=self.h.asset(m['id'])
        self.h.asset_edit(m['id'],current['revision'],'New manual character','')
        with self.h.db(True) as db:
            self.h.merge_prompt(db,dict(m,description='VLM replacement',scene='New scene'),True)
            self.h.merge_prompt(db,dict(c,description='New character',scene=''),True)
        self.assertEqual(('New manual character','New scene'),tuple(self.h.asset(m['id'])[k] for k in ('description','scene')))
        self.assertEqual(('New character','Manual unused background'),tuple(self.h.asset(c['id'])[k] for k in ('description','scene')))
        self.assertEqual(0,self.h.plan_missing_prompts({'machine':'local'})['images'])

    def test_fill_never_replaces_field_filled_while_waiting(self):
        a=self.h.asset(self.fixture.image)
        self.h.asset_edit(a['id'],a['revision'],'','Manual scene')
        job=self.plan(kind='motion_prompt',missing_only=True)['jobs'][0]['config']
        item=job['images'][0]
        now=self.h.asset(a['id']);self.h.asset_edit(a['id'],now['revision'],'Human filled while waiting','Manual scene')
        with self.h.db(True) as db:self.h.merge_prompt(db,dict(item,description='VLM',scene='VLM scene'),True)
        self.assertEqual('Human filled while waiting',self.h.asset(a['id'])['description'])

    def test_legacy_bundle_deployment_and_new_worker_policy(self):
        from tela_hub.transport import freeze_bundle
        key=freeze_bundle(self.h.data)
        source=self.h.data/'bundles'/key
        self.assertIn('import quiet_process as subprocess',(source/'long_render.py').read_text())
        self.assertNotIn('import quiet_process',(Path(__file__).parent/'long_render.py').read_text())
        old=self.h.data/'bundles'/'old';old.mkdir()
        for name in ('agent.py','batch_render.py','long_render.py','vlm_prompts.py'):(old/name).write_text('legacy')
        machine=self.h.machine('local');machine.update(root=str(Path(self.fixture.temp.name)/'worker'),bundle='old')
        Transport(machine,self.h.data).deploy()
        self.assertTrue((Path(machine['root'])/'.hub/bin/old/agent.py').is_file())


if __name__ == '__main__':
    unittest.main()
