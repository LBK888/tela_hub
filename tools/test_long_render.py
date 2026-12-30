"""Frame/sample correctness checks; these do not emulate or benchmark tela."""
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave
import os

from long_render import assemble, extract, model_stamps, native_frames, plan, prepare, prepared_stamps, probe, publish


class TimelineTests(unittest.TestCase):
    def test_motion_clock_and_prompt_scope(self):
        from long_render import motion_samples, motion_text
        self.assertEqual(motion_samples(144,3),[0,36,72,108,143])
        self.assertEqual(motion_samples(148,3),[0,36,72,108,144,146,147])
        a,b=schedule=plan(144,72,18,motion_tail=True)
        self.assertEqual(b.keep_start,22)
        self.assertEqual(b.render_start,50)
        prompt='subject_definitions:\n<Picture 1>\nsummary:\nx\n[Motion 1 @0-72] raise\n[Motion 2 @72-144] turn\n'
        first=motion_text(prompt,schedule,a)
        second=motion_text(prompt,schedule,b,Path('tail.png'))
        self.assertIn('raise',first)
        self.assertNotIn('turn',first)
        self.assertNotIn('<Picture 2>',first)
        self.assertIn('<Picture 2>',second)
        self.assertIn('turn',second)
        self.assertNotIn('raise',second)
        self.assertNotIn('[Motion',second)
        with self.assertRaisesRegex(ValueError,'chunk duration'):
            motion_text(prompt,plan(144,60,18),a)

    def test_motion_anchor_never_changes_kept_timeline(self):
        for core in (1,4,5,18,22,37,72,312):
            for context in (0,1,4,5,13,18,36,60,120):
                segments=plan(643,core,context,motion_tail=True)
                self.assertEqual(sum(s.core_count for s in segments),643)
                for s in segments[1:]:
                    self.assertEqual(s.render_start+s.keep_start,s.core_start)
                    self.assertLessEqual(s.keep_start,core)
                    if s.keep_start>=5:
                        self.assertEqual(s.keep_start%17,5)
                    self.assertLessEqual(s.keep_start+s.core_count,s.render_frames)

    def test_tail_sharpness(self):
        from long_render import sharpness
        sharp=bytes((255 if i%160>80 else 0) for i in range(160*160))
        blur=bytes(min(255,max(0,(i%160-70)*12)) for i in range(160*160))
        self.assertGreater(sharpness(sharp),sharpness(blur))

    def test_publication_never_replaces_an_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            pending, output = Path(directory) / 'pending', Path(directory) / 'output'
            pending.write_bytes(b'new')
            output.write_bytes(b'preserve')
            with self.assertRaises(OSError):
                publish(pending, output)
            self.assertEqual(output.read_bytes(), b'preserve')
            self.assertTrue(pending.exists())

    def test_model_roots_and_explicit_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / 'models'
            (root / 'diffusion_models').mkdir(parents=True)
            model = root / 'diffusion_models/model.safetensors'
            model.write_bytes(b'actual')
            (base / 'model.safetensors').write_bytes(b'decoy')
            preset = base / 'preset.txt'
            preset.write_text('checkpoint=model.safetensors\n')
            previous = Path.cwd()
            try:
                os.chdir(base)
                with patch.dict(os.environ, {'TELA_MODELS': str(root), 'COMFYUI_MODELS': 'off'}):
                    self.assertEqual(model_stamps(preset, None)[0]['path'], str(model.resolve()))
                    preset.write_text('checkpoint=./model.safetensors\n')
                    self.assertEqual(model_stamps(preset, None)[0]['path'], str((base / 'model.safetensors').resolve()))
                    preset.write_text(f'models={root}\ncheckpoint=model.safetensors\n')
                    os.environ['TELA_MODELS'] = str(base / 'other')
                    self.assertEqual(model_stamps(preset, None)[0]['path'], str(model.resolve()))
            finally:
                os.chdir(previous)

    def test_prepared_audio_changes_are_detectable(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / 'source.wav'
            def write(value):
                with wave.open(str(audio), 'wb') as stream:
                    stream.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
                    stream.writeframes(bytes([value, 0, value, 0]) * 4000)
            write(0)
            original = prepared_stamps(None, audio, 2, 64, 64, '')
            write(1)
            self.assertNotEqual(original, prepared_stamps(None, audio, 2, 64, 64, ''))

    def test_every_source_frame_is_kept_exactly_once(self):
        for total in (1, 5, 17, 240, 398, 14400):
            for core, context in ((240, 12), (17, 4), (360, 24)):
                segments = plan(total, core, context)
                actual = [frame for s in segments for frame in range(s.core_start, s.core_start + s.core_count)]
                self.assertEqual(actual, list(range(total)))
                for s in segments:
                    self.assertEqual(s.render_frames % 17, 5)
                    self.assertGreaterEqual(s.render_frames, s.keep_start + s.core_count)
                    self.assertLessEqual(s.render_start + s.read_frames, total)
                    self.assertEqual(s.render_start + s.keep_start, s.core_start)

    def test_native_padding(self):
        self.assertEqual([native_frames(n) for n in (1, 5, 6, 22, 23, 360)], [5, 5, 22, 22, 39, 362])
        with self.assertRaises(ValueError):
            plan(0, 10, 1)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class MediaRoundTrip(unittest.TestCase):
    def test_context_padding_sample_offsets_and_join(self):
        ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
        with tempfile.TemporaryDirectory(prefix="tela #timeline '測試-") as directory:
            work = Path(directory)
            source = work / 'source.mkv'
            subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=64x64:rate=24:duration=2',
                            '-itsoffset', '0.125', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=1.875',
                            '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-qp', '0', '-c:a', 'pcm_s16le', str(source)], check=True)
            info = probe(source, ffprobe)
            video, audio = prepare(source, work, 'swap', 48, 64, 64, info, ffmpeg)
            with wave.open(str(audio)) as stream:
                original = stream.readframes(stream.getnframes())
                channels, width = stream.getnchannels(), stream.getsampwidth()
                self.assertEqual(stream.getnframes(), 48 * 2000)
            frame_bytes = channels * width
            self.assertEqual(original[:6000 * frame_bytes], bytes(6000 * frame_bytes))
            self.assertNotEqual(original[6500 * frame_bytes:7000 * frame_bytes], bytes(500 * frame_bytes))
            cores = []
            for segment in plan(48, 17, 4):
                folder = work / str(segment.index)
                folder.mkdir()
                guide, voice = extract(segment, folder, video, audio, ffmpeg)
                v = next(s for s in probe(guide, ffprobe)['streams'] if s['codec_type'] == 'video')
                self.assertEqual(int(v['nb_frames']), segment.render_frames)
                with wave.open(str(voice)) as stream:
                    samples = stream.readframes(stream.getnframes())
                    self.assertEqual(stream.getnframes(), segment.render_frames * 2000)
                start = segment.render_start * 2000 * frame_bytes
                expected = original[start:start + len(samples)]
                expected += bytes(len(samples) - len(expected))
                self.assertEqual(samples, expected)
                core = work / f'core_{segment.index:05d}.mp4'
                subprocess.run([ffmpeg, '-v', 'error', '-y', '-i', str(video), '-an', '-vf',
                                f'trim=start_frame={segment.core_start}:end_frame={segment.core_start + segment.core_count},setpts=PTS-STARTPTS',
                                '-c:v', 'libx264', '-qp', '0', str(core)], check=True)
                cores.append(core)
            final = work / 'final.mp4'
            try:
                assemble(cores, audio, work, final, 48, 64, 64, ffmpeg, ffprobe)
            except RuntimeError:
                self.fail((work / 'assemble.log').read_text(encoding='utf-8'))
            def frame_hashes(path):
                result = subprocess.run([ffmpeg, '-v', 'error', '-i', str(path), '-map', '0:v:0', '-f', 'framemd5', '-'], capture_output=True, text=True, check=True)
                return [line.split(',')[-1].strip() for line in result.stdout.splitlines() if not line.startswith('#')]
            self.assertEqual(frame_hashes(video), frame_hashes(final))
            v = next(s for s in probe(final, ffprobe)['streams'] if s['codec_type'] == 'video')
            self.assertEqual(Fraction(v['r_frame_rate']), 24)


if __name__ == '__main__':
    unittest.main()
