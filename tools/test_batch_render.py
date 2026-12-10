"""CPU orchestration/media tests; the fake native executable never loads a model."""
import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

from batch_render import build_jobs, display_ratio, files, geometry, IMAGES, lease, prompt_for, SECTIONS
from long_render import assemble, prepare, probe


class BatchTests(unittest.TestCase):
    def test_selection_empty_sort_and_exact_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(files(root, IMAGES), [])
            for name in ['b.png', 'A.jpg', 'a.png', 'notes.txt', '.hidden.png']:
                (root / name).touch()
            self.assertEqual([p.name for p in files(root, IMAGES)], ['A.jpg', 'a.png', 'b.png'])
            # Keep the selected spelling so linked images retain their sidecars.
            # resolve() also expands Windows 8.3 temp paths on hosted runners.
            self.assertEqual(files(root, IMAGES, 'A.jpg'), [(root / 'A.jpg').absolute()])
            with self.assertRaises(ValueError):
                files(root, IMAGES, 'A')
            with self.assertRaises(ValueError):
                files(root / 'missing', IMAGES)
            if os.name == 'posix':
                target = root / 'nested/target.png'
                target.parent.mkdir()
                target.touch()
                alias = root / 'alias.png'
                alias.symlink_to(target)
                self.assertEqual(files(root, IMAGES, 'alias.png'), [alias])
                alias.with_name('alias.png.description.txt').write_text('The linked cat', encoding='utf-8')
                self.assertIn('linked cat', prompt_for('lip', alias, None, 'actor', None)[0])

    def test_display_ratio_and_bounded_canvas(self):
        for ratio in [Fraction(9, 16), Fraction(16, 9), Fraction(4, 3), Fraction(1), Fraction(239, 100)]:
            result = geometry(ratio)
            w, h = result['native']
            fw, fh = result['final']
            self.assertEqual(w % 32 + h % 32, 0)
            self.assertLessEqual(w * h, 1_200_000)
            self.assertEqual(Fraction(fw, fh), ratio)
            self.assertLessEqual(fw, w)
            self.assertLessEqual(fh, h)
        result = geometry(Fraction(9, 16))
        self.assertEqual(result['native'], [832, 1440])
        self.assertEqual(result['final'], [810, 1440])
        info = {'streams': [{'codec_type': 'video', 'width': 720, 'height': 576,
                            'sample_aspect_ratio': '16:15', 'side_data_list': [{'rotation': -90}]}]}
        self.assertEqual(display_ratio(info), Fraction(3, 4))
        info['streams'][0]['side_data_list'][0]['rotation'] = 45
        with self.assertRaises(ValueError):
            display_ratio(info)
        approximate = geometry(Fraction(1600016, 900000))
        self.assertLessEqual(approximate['aspect_error_percent'], 0.2)

    def test_prompt_precedence_species_and_performer(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / 'cat.png'
            image.touch()
            description = image.with_name(image.name + '.description.txt')
            description.write_text('The anthropomorphic orange cat in the center, wearing a blue coat.', encoding='utf-8')
            for mode in ('motion', 'swap', 'lip'):
                text, source = prompt_for(mode, image, None, 'the Asian woman at the center of <Video 1>', None)
                self.assertIn('anthropomorphic orange cat', text)
                self.assertTrue(all(s + ':' in text for s in SECTIONS))
                if mode != 'lip':
                    self.assertIn('Asian woman at the center', text)
                self.assertEqual(source, str(description))
            text, _ = prompt_for('lip', image, 'custom subject', 'actor', None)
            self.assertIn('custom subject', text)
            silent, _ = prompt_for('motion', image, None, 'central performer', None, False)
            self.assertNotIn('<Audio 1>', silent)
            self.assertIn('Silent clip', silent)
            complete = '\n'.join(s + ': exact override' for s in SECTIONS)
            image.with_name(image.name + '.prompt.txt').write_text(complete, encoding='utf-8')
            self.assertEqual(prompt_for('lip', image, 'ignored', 'actor', None)[0], complete)
            override = Path(directory) / 'override.txt'
            override.write_text(complete + '\nverbatim', encoding='utf-8')
            self.assertEqual(prompt_for('lip', image, 'ignored', 'actor', override)[0], complete + '\nverbatim')
            override.write_text(complete + '\n<Video 1>', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'unavailable <Video 1>'):
                prompt_for('lip', image, None, 'actor', override)
            override.write_text(complete + '\n<Audio 1>', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'unavailable <Audio 1>'):
                prompt_for('swap', image, None, 'actor', override, False)

    def test_single_gpu_lease(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / 'gpu.lock'
            with lease(lock):
                with self.assertRaises(RuntimeError):
                    with lease(lock):
                        self.fail('Second runner acquired the lock')
            self.assertFalse(lock.exists())


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class MediaTests(unittest.TestCase):
    def test_non_square_pixels_padding_and_final_crop(self):
        ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.mp4'
            subprocess.run([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=64x64:rate=24:duration=1',
                            '-vf', 'setsar=2', '-c:v', 'libx264', str(source)], check=True)
            video, audio = prepare(source, root, 'motion', 24, 96, 64, probe(source, ffprobe), ffmpeg, (96, 48))
            prepared = probe(video, ffprobe)['streams'][0]
            self.assertEqual(prepared['sample_aspect_ratio'], '1:1')
            shutil.copyfile(video, root / 'core_00000.mp4')
            final = root / 'final.mp4'
            assemble([root / 'core_00000.mp4'], audio, root, final, 24, 96, 64, ffmpeg, ffprobe, (96, 48))
            stream = probe(final, ffprobe)['streams'][0]
            self.assertEqual((stream['width'], stream['height'], stream['nb_frames']), (96, 48, '24'))
            self.assertEqual(stream['display_aspect_ratio'], '2:1')
            rotated = root / 'rotated.mp4'
            subprocess.run([ffmpeg, '-v', 'error', '-display_rotation', '90', '-i', str(source),
                            '-c', 'copy', str(rotated)], check=True)
            info = probe(rotated, ffprobe)
            self.assertEqual(display_ratio(info), Fraction(1, 2))
            rotated_work = root / 'rotated_work'
            rotated_work.mkdir()
            prepared, _ = prepare(rotated, rotated_work, 'swap', 24, 96, 192, info, ffmpeg)
            self.assertEqual(display_ratio(probe(prepared, ffprobe)), Fraction(1, 2))

    def test_pair_ids_selection_and_empty_voice_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('ref_pics', 'ref_voice', 'ref_char', 'ref_vids'):
                (root / name).mkdir()
            source = root / 'ref_vids/影片.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=72x128:r=24:d=1',
                            '-c:v', 'libx264', str(source)], check=True)
            images = [root / 'ref_pics/a.png', root / 'ref_pics/b.png']
            for image in images:
                image.write_bytes(b'image-identity-only')
            args = argparse.Namespace(root=root, output_dir=None, mode='motion', size='832x1504',
                  subject=None, performer='the central performer in <Video 1>', prompt=None,
                  ref_mp=Fraction(92, 100), guide_mp=Fraction(28, 100), chunk_seconds=Fraction(10),
                  context_seconds=Fraction(1, 2), seed=42, checkpoint=None, vram_budget=None,
                  max_pixels=1_200_000, long_render=Path(__file__).with_name('long_render.py'),
                  preset=root/'preset.txt', tela=sys.executable, resume=False, stop_after=None)
            jobs = build_jobs(args, [source], images, {}, shutil.which('ffprobe'))
            self.assertEqual(len(jobs), 2)
            self.assertNotEqual(jobs[0]['id'], jobs[1]['id'])
            initial = jobs[0]['id']
            args.mode = 'swap'
            self.assertNotEqual(initial, build_jobs(args, [source], images[:1], {}, shutil.which('ffprobe'))[0]['id'])
            args.mode = 'motion'
            images[0].with_name('a.png.description.txt').write_text('A cat', encoding='utf-8')
            self.assertNotEqual(initial, build_jobs(args, [source], images[:1], {}, shutil.which('ffprobe'))[0]['id'])
            completed = subprocess.run([sys.executable, str(Path(__file__).with_name('batch_render.py')), 'lip',
                '--root', str(root)], text=True, capture_output=True)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn('No jobs', completed.stdout)
            self.assertFalse((root / 'outputs').exists())


@unittest.skipUnless(os.name == 'posix' and shutil.which('ffmpeg'), 'POSIX executable integration on GB10')
class PipelineTests(unittest.TestCase):
    def test_actual_batch_stop_resume_and_all_three_modes(self):
        with tempfile.TemporaryDirectory(prefix="tela-batch '測試-") as directory:
            root = Path(directory)
            for name in ('ref_pics', 'ref_voice', 'ref_char', 'ref_vids'):
                (root / name).mkdir()
            image = root / 'ref_pics/cat #1.png'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=32x32', '-frames:v', '1', str(image)], check=True)
            shutil.copyfile(image, root / 'ref_char/cat #1.png')
            source = root / 'ref_vids/clip.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=72x128:r=24:d=2',
                '-f', 'lavfi', '-i', 'sine=frequency=600:duration=2', '-c:v', 'libx264', '-c:a', 'aac', str(source)], check=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-i', str(source), '-vn', str(root / 'ref_voice/speech.wav')], check=True)
            native = root / 'fake-tela'
            native.write_text('''#!/usr/bin/env python3
import json, os, subprocess, sys
a=sys.argv[1:]
if a == ['--version']:
    print('fake tela for CPU tests only'); sys.exit(0)
def get(key): return a[a.index(key)+1]
with open(os.environ['FAKE_CALLS'], 'a') as f: f.write(json.dumps(a)+'\\n')
subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s='+get('--size')+':r=24',
    '-frames:v',get('--frames'),'-c:v','libx264','-pix_fmt','yuv420p',get('-o')],check=True)
''', encoding='utf-8')
            native.chmod(0o755)
            preset = root / 'preset.txt'
            preset.write_text('# No weights: CPU integration fixture\n')
            calls = root / 'calls.jsonl'
            env = dict(os.environ, FAKE_CALLS=str(calls))
            with wave.open(str(root / 'ref_voice/speech.wav')) as stream:
                # AAC decode may include padding; the lip source is the entire
                # decoded WAV, including a partial final video frame.
                lip_frames = math.ceil(Fraction(stream.getnframes(), stream.getframerate()) * 24)
            expected_calls = 0
            common = [sys.executable, str(Path(__file__).with_name('batch_render.py')), '--root', str(root),
                      '--preset', str(preset), '--tela', str(native), '--chunk-seconds', '1',
                      '--context-seconds', '0.25', '--limit', '1']
            for mode in ('motion', 'swap', 'lip'):
                cli = [*common, mode]
                cli += ['--max-pixels', '16384'] if mode == 'swap' else ['--size', '64x96']
                dry = subprocess.run(cli + ['--dry-run'], env=env, capture_output=True, text=True)
                self.assertEqual(dry.returncode, 0, dry.stderr)
                self.assertFalse((root / 'outputs' / mode).exists())
                if mode == 'motion':
                    row = json.loads(dry.stdout.splitlines()[1])
                    command = row['command']
                    folder = Path(command[command.index('--prompt') + 1]).parent
                    folder.mkdir(parents=True)
                    unrelated = folder / 'prompt.txt'
                    unrelated.write_text('preserve unrelated user file', encoding='utf-8')
                    blocked = subprocess.run(cli, env=env, capture_output=True, text=True)
                    self.assertNotEqual(blocked.returncode, 0)
                    self.assertIn('Unrecognized nonempty job directory', blocked.stderr)
                    self.assertEqual(unrelated.read_text(), 'preserve unrelated user file')
                    unrelated.unlink()
                    folder.rmdir()
                first = subprocess.run(cli + ['--stop-after', '1'], env=env, capture_output=True, text=True)
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                states = list((root / 'outputs' / mode).glob('*.work/state.json'))
                self.assertEqual(len(states), 1)
                state = json.loads(states[0].read_text())
                self.assertEqual(state['status'], 'partial')
                core = states[0].parent / 'core_00000.mp4'
                stamp = core.stat().st_mtime_ns
                resumed = subprocess.run(cli + ['--resume'], env=env, capture_output=True, text=True)
                self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
                self.assertEqual(core.stat().st_mtime_ns, stamp)
                count = len(calls.read_text().splitlines())
                again = subprocess.run(cli + ['--resume'], env=env, capture_output=True, text=True)
                self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
                self.assertEqual(len(calls.read_text().splitlines()), count)
                output = next((root / 'outputs' / mode).glob('*.mp4'))
                streams = probe(output, shutil.which('ffprobe'))['streams']
                video = next(s for s in streams if s['codec_type'] == 'video')
                expected_frames = lip_frames if mode == 'lip' else 48
                self.assertEqual(int(video['nb_frames']), expected_frames)
                expected_calls += math.ceil(expected_frames / 24)
                if mode == 'swap':
                    self.assertEqual(video['display_aspect_ratio'], '9:16')
                self.assertTrue(any(s['codec_type'] == 'audio' for s in streams))
            self.assertEqual(len(calls.read_text().splitlines()), expected_calls)


if __name__ == '__main__':
    unittest.main()
