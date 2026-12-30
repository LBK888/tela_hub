"""CPU tests for prompt publication, manual edits, recovery and CLI contracts."""
from contextlib import nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import vlm_prompts as writer
from batch_render import prompt_for, SECTIONS


FACTS = {
    'subject': 'One anthropomorphic orange cat with short orange fur, green eyes, a white muzzle, a blue jacket and dark trousers. The reference depicts one character.',
    'scene': 'A daytime pedestrian street with red brick shop fronts, a grey stone sidewalk and green potted plants beside the entrance. The light is soft and overcast.',
    'subject_invariants': ['orange fur', 'white muzzle', 'blue jacket'],
    'scene_invariants': ['red brick shops', 'grey stone sidewalk'],
    'uncertain_details': [],
}


class FakeVLM:
    instances = []
    response = json.dumps(FACTS)
    reason = 'stop'

    def __init__(self, config):
        self.config, self.closed, self.calls = config, False, 0
        self.instances.append(self)

    def analyze(self, url, correction=''):
        self.calls += 1
        return self.response, self.reason

    def close(self):
        self.closed = True


class WriterTests(unittest.TestCase):
    def setUp(self):
        # These tests mock resource readings; psutil belongs to the external
        # VLM environment and must not become a scheduler/test dependency.
        stub = types.ModuleType('psutil')
        stub.virtual_memory = lambda: types.SimpleNamespace(available=128 * 1024**3)
        modules = patch.dict('sys.modules', {'psutil': stub})
        modules.start()
        self.addCleanup(modules.stop)
        parent = Path(__file__).resolve().parents[1] / 'work/vlm-script-validation'
        parent.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=parent)
        self.root = Path(self.tmp.name).resolve()
        assert self.root.is_relative_to(parent.resolve())
        for name in ['ref_char', 'ref_pics']:
            (self.root / name).mkdir()
        self.job = dict(machine=dict(root=str(self.root)))
        runtime = self.root / '.hub/muse'
        runtime.mkdir(parents=True)
        (runtime/'model-dir.txt').write_text(str(runtime), encoding='utf8')
        for name in ['llama-server.exe', 'llama-server', 'muse.jinja',
                     'Muse-Glimmer-1.5-30B-heretic-v2.mmproj-Q8_0.gguf',
                     'Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive-Q5_K_P.gguf',
                     'Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive-Q6_K_P.gguf',
                     'mmproj-Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive-f16.gguf']:
            (runtime/name).write_bytes(b'GGUFfake model')
        (runtime/'llama-server').chmod(0o755)
        self.image = self.root / 'ref_pics/新圖 & !.png'
        self.image.write_bytes(b'image contents')
        self.config = writer.settings(writer.checked_profile(self.job), 'motion', True)
        FakeVLM.instances = []
        FakeVLM.response, FakeVLM.reason = json.dumps(FACTS), 'stop'

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, *extra):
        with patch.object(writer, 'LocalVLM', FakeVLM), patch.object(writer, 'check_memory'), \
             patch.object(writer, 'image_url', return_value='data:image/jpeg;base64,test'), redirect_stdout(io.StringIO()):
            return writer.main(['motion', '--root', str(self.root), '--cpu', *extra])

    def test_schema_fences_and_incomplete_output(self):
        self.assertEqual(writer.parse_analysis('```json\n' + json.dumps(FACTS) + '\n```', 'motion'), FACTS)
        bad = dict(FACTS, scene='')
        with self.assertRaises(ValueError):
            writer.parse_analysis(json.dumps(bad), 'motion')
        with self.assertRaises(ValueError):
            writer.parse_analysis(json.dumps(FACTS)[:-7], 'motion')
        self.assertEqual(writer.parse_analysis(json.dumps(FACTS), 'swap')['scene'], '')

    def test_extra_note_is_ignored_but_required_fields_remain_validated(self):
        raw = dict(FACTS, uncertain_details_note='Not a key; see uncertain_details above.')
        self.assertEqual(writer.parse_analysis(json.dumps(raw), 'motion'), FACTS)
        del raw['scene']
        with self.assertRaisesRegex(ValueError, 'Missing VLM JSON fields: scene'):
            writer.parse_analysis(json.dumps(raw), 'motion')

    def test_schema_retry_then_continue_after_an_individual_failure(self):
        with patch.object(FakeVLM, 'analyze', side_effect=[('{}', 'stop'), (json.dumps(FACTS), 'stop')]) as analyze:
            self.assertEqual(self.run_main(), 0)
        self.assertIn('Fix this validation error', analyze.call_args.args[1])
        self.assertEqual(analyze.call_count, 2)

        other = self.root / 'ref_pics/another.png'
        other.write_bytes(b'another image')
        with patch.object(FakeVLM, 'analyze', side_effect=[('{}', 'stop'), ('{}', 'stop'), (json.dumps(FACTS), 'stop')]):
            self.assertEqual(self.run_main('--refresh'), 1)
        progress = json.loads((self.root / '.vlm-prompts/progress.json').read_text())
        self.assertEqual((2, 1), (progress['done'], len(progress['errors'])))
        receipt = json.loads((self.root / '.vlm-prompts/completed.json').read_text(encoding='utf-8'))
        self.assertEqual([self.image.name], receipt['images'])
        saved = writer.output_paths(self.root, 'motion', self.image)['description'].read_bytes()
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(saved, writer.output_paths(self.root, 'motion', self.image)['description'].read_bytes())

    def test_new_motion_is_read_automatically_and_audio_is_separate(self):
        self.assertEqual(self.run_main(), 0)
        paths = writer.output_paths(self.root, 'motion', self.image)
        prompt, source = prompt_for('motion', self.image, None, 'the main performer in <Video 1>', None)
        self.assertIn(FACTS['subject'], prompt)
        self.assertIn(FACTS['scene'], prompt)
        self.assertIn('.scene.txt', source)
        self.assertEqual(prompt, paths['prompt'].read_text())
        silent, _ = prompt_for('motion', self.image, None, 'the main performer in <Video 1>', None, False)
        self.assertEqual(silent, paths['silent'].read_text())
        self.assertNotIn('<Audio 1>', paths['silent'].read_text())
        self.assertIn('<Audio 1>', paths['prompt'].read_text())
        self.assertTrue(FakeVLM.instances[0].closed)
        swap, _ = prompt_for('swap', self.image, None, 'guide', None)
        self.assertNotIn('red brick shops', swap)
        self.assertNotIn(FACTS['scene'], swap)
        lip, _ = prompt_for('lip', self.image, None, 'guide', None)
        self.assertNotIn(FACTS['scene'], lip)

    def test_manual_bom_crlf_and_profiles_are_preserved_until_refresh(self):
        paths = writer.output_paths(self.root, 'motion', self.image)
        original = b'\xef\xbb\xbfA manually reviewed orange cat wearing a green coat.\r\n'
        paths['description'].write_bytes(original)
        paths['prompt'].parent.mkdir(parents=True)
        paths['prompt'].write_bytes(b'Manually edited complete prompt.\r\n')
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(paths['description'].read_bytes(), original)
        self.assertEqual(paths['prompt'].read_bytes(), b'Manually edited complete prompt.\r\n')
        self.assertNotIn('blue jacket', paths['silent'].read_text())
        self.assertEqual(self.run_main('--refresh'), 0)
        self.assertIn(FACTS['subject'], paths['description'].read_text())
        backups = list((self.root / '.vlm-prompts').rglob(self.image.name + '.description.txt'))
        self.assertTrue(any(p.read_bytes() == original for p in backups))

    def test_cached_result_skips_model_and_changed_image_requires_refresh(self):
        self.run_main()
        FakeVLM.instances = []
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(FakeVLM.instances, [])
        self.image.write_bytes(b'different image')
        self.assertEqual(self.run_main(), 2)
        self.assertEqual([], json.loads((self.root / '.vlm-prompts/completed.json').read_text(encoding='utf-8'))['images'])
        self.assertEqual(FakeVLM.instances, [])
        self.assertEqual(self.run_main('--refresh'), 0)
        self.assertEqual(len(FakeVLM.instances), 1)

    def test_dry_run_no_writes_limit_and_extension_collisions(self):
        (self.root / 'ref_pics/second.jpg').write_bytes(b'another image')
        before = sorted(str(p) for p in self.root.rglob('*'))
        self.assertEqual(self.run_main('--dry-run'), 0)
        self.assertEqual(before, sorted(str(p) for p in self.root.rglob('*')))
        self.assertEqual(FakeVLM.instances, [])
        self.assertEqual(self.run_main('--limit', '1'), 0)
        self.assertEqual(FakeVLM.instances[0].calls, 1)
        a = writer.output_paths(self.root, 'motion', Path('portrait.png'))
        b = writer.output_paths(self.root, 'motion', Path('portrait.jpg'))
        self.assertNotEqual(a['prompt'], b['prompt'])

    @patch.object(writer.time, 'time_ns', new=lambda: 123456789)
    def test_bad_or_truncated_json_preserves_original_and_closes_model(self):
        paths = writer.output_paths(self.root, 'motion', self.image)
        paths['description'].write_text('Manually reviewed character.', encoding='utf-8')
        for response, reason in [('not JSON', 'stop'), (json.dumps(FACTS), 'length')]:
            FakeVLM.response, FakeVLM.reason = response, reason
            self.assertEqual(self.run_main('--refresh'), 1)
            self.assertEqual(paths['description'].read_text(), 'Manually reviewed character.')
            self.assertFalse(paths['scene'].exists())
            self.assertTrue(FakeVLM.instances[-1].closed)
        self.assertEqual(len(list((self.root / '.vlm-prompts').rglob('raw-*.txt'))), 4)

    def test_interrupted_publication_resumes_and_external_edit_is_preserved(self):
        plan = writer.plan_image(self.root, 'motion', self.image, self.config, False)
        state = writer.prepare_publication(plan, dict(FACTS), self.config)
        writer.save(plan['cache'] / 'state.json', state)
        original = writer.atomic_text
        count = 0

        def interrupted(path, text):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError('simulated interruption')
            original(path, text)

        with patch.object(writer, 'atomic_text', side_effect=interrupted):
            with self.assertRaises(OSError):
                writer.publish(self.root, plan['cache'], state)
        resumed = writer.plan_image(self.root, 'motion', self.image, self.config, False)
        self.assertEqual(resumed['action'], 'recover')
        writer.publish(self.root, plan['cache'], resumed['state'])
        self.assertEqual(json.loads((plan['cache'] / 'state.json').read_text())['status'], 'complete')
        changed = writer.plan_image(self.root, 'motion', self.image, self.config, True)
        state = writer.prepare_publication(changed, dict(FACTS, subject=FACTS['subject'] + ' New details.'), self.config)
        changed['paths']['description'].write_text('User changed this while VLM was running.', encoding='utf-8')
        with self.assertRaises(RuntimeError):
            writer.publish(self.root, plan['cache'], state)
        self.assertEqual(changed['paths']['description'].read_text(), 'User changed this while VLM was running.')

    def test_invalid_image_fails_before_loading_model(self):
        with patch.object(writer, 'check_memory'), patch.object(writer, 'LocalVLM') as loader, redirect_stdout(io.StringIO()):
            with self.assertRaises(Exception):
                writer.main(['motion', '--root', str(self.root), '--cpu'])
            loader.assert_not_called()

    def test_cpu_and_cuda_memory_checks(self):
        with patch('psutil.virtual_memory', return_value=types.SimpleNamespace(available=40 * 1024**3)):
            writer.check_memory(True)
        with patch('psutil.virtual_memory', return_value=types.SimpleNamespace(available=4 * 1024**3)):
            with self.assertRaises(RuntimeError):
                writer.check_memory(True)
        with patch.object(writer.subprocess, 'run', return_value=types.SimpleNamespace(stdout='NVIDIA GeForce RTX 5090, 3000, 0\n')):
            with self.assertRaises(RuntimeError):
                writer.check_memory(False)
        with patch.object(writer.subprocess, 'run', return_value=types.SimpleNamespace(stdout='NVIDIA GeForce RTX 5090, 30000, 0\n')):
            writer.check_memory(False)

    def test_gb10_shared_memory_requires_idle_gpu_and_available_ram(self):
        with patch.object(writer.subprocess, 'run', return_value=types.SimpleNamespace(stdout='NVIDIA GB10, [N/A], 0\n')):
            with patch('psutil.virtual_memory', return_value=types.SimpleNamespace(available=90 * 1024**3)):
                with redirect_stdout(io.StringIO()):
                    writer.check_memory(False)
            with patch('psutil.virtual_memory', return_value=types.SimpleNamespace(available=4 * 1024**3)):
                with self.assertRaisesRegex(RuntimeError, 'shared RAM'):
                    writer.check_memory(False)
        for status in ['NVIDIA GB10, N/A, 80', 'NVIDIA GB10, N/A, [N/A]',
                       'NVIDIA RTX 5090, N/A, 0', 'invalid status', 'NVIDIA GB10, ?, 0']:
            with patch.object(writer.subprocess, 'run', return_value=types.SimpleNamespace(stdout=status)):
                with self.assertRaises(RuntimeError):
                    writer.check_memory(False)

    def test_corrupt_cache_and_changed_configuration(self):
        plan = writer.plan_image(self.root, 'motion', self.image, self.config, False)
        plan['cache'].mkdir(parents=True)
        (plan['cache'] / 'state.json').write_text('{broken', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Corrupt cache'):
            writer.plan_image(self.root, 'motion', self.image, self.config, False)
        self.assertEqual(writer.plan_image(self.root, 'motion', self.image, self.config, True)['action'], 'analyze')

    def test_manual_profile_never_becomes_owned_again(self):
        self.run_main()
        paths = writer.output_paths(self.root, 'motion', self.image)
        paths['prompt'].write_text('My manually edited complete prompt.', encoding='utf-8')
        for scene in ['A manually corrected room with green walls and a round table.',
                      'A second corrected room description with blue walls and a desk.']:
            paths['scene'].write_text(scene, encoding='utf-8')
            self.assertEqual(self.run_main(), 0)
            self.assertEqual(paths['prompt'].read_text(), 'My manually edited complete prompt.')
            self.assertIn(scene, paths['silent'].read_text())

    def test_corrupt_publication_or_changed_source_cannot_be_published(self):
        plan = writer.plan_image(self.root, 'motion', self.image, self.config, False)
        state = writer.prepare_publication(plan, dict(FACTS), self.config)
        bad = json.loads(json.dumps(state))
        bad['writes'][0]['text'] = 'Corrupt cache payload'
        with self.assertRaisesRegex(ValueError, 'checksum'):
            writer.publish(self.root, plan['cache'], bad)
        self.assertFalse(plan['paths']['description'].exists())
        self.image.write_bytes(b'replaced source')
        with self.assertRaisesRegex(RuntimeError, 'Image changed'):
            writer.publish(self.root, plan['cache'], state)
        self.assertFalse(plan['paths']['description'].exists())

    def test_refresh_can_abandon_conflicting_pending_publication(self):
        plan = writer.plan_image(self.root, 'motion', self.image, self.config, False)
        state = writer.prepare_publication(plan, dict(FACTS), self.config)
        writer.save(plan['cache'] / 'state.json', state)
        plan['paths']['description'].write_text('My new manual description.', encoding='utf-8')
        fresh = writer.plan_image(self.root, 'motion', self.image, self.config, True)
        self.assertEqual(fresh['action'], 'analyze')
        self.assertEqual(fresh['contents']['description'], 'My new manual description.')

    def test_model_content_and_sampling_are_in_analysis_identity(self):
        first = self.config
        self.job['muse_files'] = first['models']
        model = Path(first['models']['model']['path'])
        model.write_bytes(b'GGUFan updated model')
        with self.assertRaisesRegex(ValueError,'changed'):
            writer.checked_profile(self.job)
        self.job.pop('muse_files')
        second = writer.settings(writer.checked_profile(self.job), 'motion', True)
        self.assertNotEqual(first['models'], second['models'])
        with patch.dict(writer.SAMPLING, temperature=0.5):
            third = writer.settings(writer.checked_profile(self.job), 'motion', True)
        self.assertNotEqual(second['sampling'], third['sampling'])

    def test_worker_profiles_distinguish_quantizations_and_reject_draft(self):
        from tela_hub.motion_muse import profile
        for windows,model,projector in [(True,'Q5_K_P','Q8_0'),(False,'Q6_K_P','f16')]:
            with patch('os.access',return_value=True):
                files=profile(self.job['machine'],windows=windows)
            self.assertTrue(files['model']['path'].endswith(model+'.gguf'))
            self.assertTrue(files['projector']['path'].endswith(projector+'.gguf'))
        Path(files['model']['path']).rename(Path(files['model']['path']).with_name('dflash-test.gguf'))
        with self.assertRaises(FileNotFoundError),patch('os.access',return_value=True):
            profile(self.job['machine'],windows=False)

    def test_snapshot_pose_is_not_an_appearance_constraint(self):
        observed = dict(FACTS)
        observed['subject'] += ' Both arms are extended outward. Its mouth is open with the tongue visible.'
        observed['subject_invariants'] = FACTS['subject_invariants'] + ['Open mouth with visible tongue', 'Upright posture']
        cleaned = writer.parse_analysis(json.dumps(observed), 'motion')
        self.assertNotIn('arms are extended', cleaned['subject'])
        self.assertNotIn('mouth is open', cleaned['subject'])
        self.assertEqual(cleaned['subject_invariants'], FACTS['subject_invariants'])
        self.assertTrue(cleaned['uncertain_details'])
        observed['scene'] += ' The subject is seated on a stool. The floor is possibly marble.'
        cleaned = writer.parse_analysis(json.dumps(observed), 'motion')
        self.assertNotIn('seated', cleaned['scene'])
        self.assertNotIn('possibly marble', cleaned['scene'])


if __name__ == '__main__':
    unittest.main()
