#!/usr/bin/env python3
"""Serial Cartesian-product jobs for tela; dry runs never render or write jobs."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import time

from long_render import FPS, atomic_json, fingerprint, model_stamps, plan, probe, run

IMAGES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}
VIDEOS = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v', '.ts'}
AUDIOS = {'.wav', '.mp3', '.flac', '.m4a', '.aac', '.ogg', '.opus', '.aiff'}
SECTIONS = ('subject_definitions', 'summary', 'retention_analysis',
            'detailed_description', 'overall_soundscape', 'non_diegetic_music')


def files(folder: Path, extensions: set[str], selection: str = 'all') -> list[Path]:
    if not folder.is_dir():
        raise ValueError(f'Missing material directory: {folder}')
    result = sorted((p.absolute() for p in folder.iterdir()
                     if p.is_file() and not p.name.startswith('.') and p.suffix.lower() in extensions),
                    key=lambda p: (p.name.casefold(), p.name))
    if selection != 'all':
        matches = [p for p in result if p.name == selection]
        if len(matches) != 1:
            raise ValueError(f'Use an exact filename including extension in {folder}: {selection!r}')
        return matches
    if len({p.name.casefold() for p in result}) != len(result):
        raise ValueError(f'Case-ambiguous filenames in {folder}; rename or select one exact file.')
    return result


def display_ratio(info: dict) -> Fraction:
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    raw = video.get('sample_aspect_ratio', '1:1')
    sar = Fraction(raw.replace(':', '/')) if raw not in ('N/A', '0:1', '0/1') else Fraction(1)
    if sar <= 0:
        raise ValueError('Invalid sample aspect ratio.')
    angle = next((float(s['rotation']) for s in video.get('side_data_list', []) if 'rotation' in s),
                 float(video.get('tags', {}).get('rotate', 0)))
    if not math.isclose(angle / 90, round(angle / 90), abs_tol=1e-6):
        raise ValueError('Non-right-angle rotation needs an explicit pre-normalized source.')
    ratio = Fraction(video['width'], video['height']) * sar
    return 1 / ratio if round(angle / 90) % 2 else ratio


def geometry(ratio: Fraction, cap: int = 1_200_000) -> dict:
    """Exact even DAR where possible; native ceil32 canvas also obeys the cap."""
    for candidate in dict.fromkeys((ratio, ratio.limit_denominator(128))):
        n, d = candidate.numerator, candidate.denominator
        maximum = math.isqrt(cap // (4 * n * d))
        for k in range(maximum, 0, -1):
            final = (2 * n * k, 2 * d * k)
            native = tuple((x + 31) // 32 * 32 for x in final)
            if min(final) >= 32 and native[0] * native[1] <= cap:
                error = abs(float(candidate / ratio) - 1)
                if error > 0.002:
                    break
                return {'native': list(native), 'final': list(final), 'source_dar': str(ratio),
                        'output_dar': str(candidate), 'aspect_error_percent': error * 100,
                        'policy': 'fit_display_aspect_then_pad_and_crop'}
    raise ValueError(f'Cannot represent aspect {ratio} within {cap} pixels; set --size explicitly.')


def segment_roles(mode: str, has_audio: bool) -> dict[str, str]:
    """Only these three paired tasks have fixed input roles and numbering."""
    if mode not in ('motion', 'swap', 'lip'):
        return {}
    roles = {'<Picture 1>': '<Subject 1> takes identity and outfit from <Picture 1>.'}
    if mode == 'motion':
        roles['<Video 1>'] = '<Video 1>: Motion data only. Read joint paths, expression changes, timing and camera movement.'
    elif mode == 'swap':
        roles['<Video 1>'] = '<Video 1>: Source of the performance, environment, timing and camera movement.'
    if has_audio:
        roles['<Audio 1>'] = '<Audio 1>: Original recording preserved with its exact timing.'
    return roles


def template_prompt(mode: str, detail: str, performer: str, has_audio: bool = True,
                    scene_detail: str | None = None) -> str:
    """Compose the same H3 template for rendering and local VLM prompt writing."""
    roles = segment_roles(mode, has_audio)
    subject_line = f'<Subject 1>: {detail}' if '<Picture 1>' in detail else f'<Subject 1> from <Picture 1>: {detail}'
    identity = '<Subject 1> (throughout [Shot 1]): identity, species, face, hair or fur, rendering style and entire outfit fully_preserved from <Picture 1>.'
    audio_retention = '\n<Audio 1>: source soundtrack fully_copy.' if has_audio else ''
    if mode == 'lip':
        summary = '[reference generation] Animate <Subject 1> in the scene of <Picture 1>, lip-syncing to the supplied recording <Audio 1>.'
        retention = identity + '\n<Scene 1>: background and setting fully_preserved from <Picture 1>.\n<Audio 1>: exact words, voice, breaths and timing fully_copy.'
        scene = '[Shot 1] A continuous view of the reference subject and scene. <Subject 1> (S1) articulates the actual phonemes in <Audio 1>, relaxing the jaw at pauses with natural blinks and restrained body motion. Keep the face visible with stable framing.'
    elif mode == 'motion':
        summary = ('[reference generation] Bring <Picture 1> to life. Render every frame as a new view of '
                   '<Subject 1> in <Scene 1>. <Picture 1> is the sole visual source, including the first and last frames.')
        retention = (identity +
                     '\n<Scene 1>: layout, props, palette, lighting and background fully_preserved from <Picture 1>.'
                     f'\n<Video 1>: attribute_transfer of motion only from {performer}. Retarget joint rotations, '
                     'weight shifts, gaze and lip motion to the pictured anatomy at the original timing. '
                     'Discard the guide face, body shape, clothing, people and scenery. Never copy or blend guide frames.'
                     + audio_retention)
        scene = ('[Shot 1] <Subject 1> is already present in <Scene 1> at the opening. The pictured face, '
                 'body proportions, hair or fur, clothing and materials remain recognizable through turns and occlusions. '
                 'Hands and feet make contact with surfaces in the pictured space. Follow the guide camera path '
                 'in one continuous take, revealing natural extensions of <Scene 1> in the style of <Picture 1>. '
                 'Keep other pictured subjects consistent.')
    else:
        summary = f'[reference generation] Replace {performer} in <Video 1> with <Subject 1>, including the exact outfit from <Picture 1>.'
        retention = identity + f'\n<Video 1>: body motion, head turns, gestures, expression, lens perspective and camera trajectory attribute_transfer from {performer}. Background, scene, lighting and timing fully_preserved from <Video 1>; replace only the selected performer and their outfit.' + audio_retention
        scene = f'[Shot 1] The original scene fills the frame edge to edge. <Subject 1> performs the same gestures, body motion and visible lip movements as {performer}, at their exact timing. Preserve the reference face or species, rendering style and entire reference outfit in every frame. Preserve the source environment, camera motion, lighting, cuts and other people.'
    scene_source = '<Video 1>' if mode == 'swap' else '<Picture 1>'
    sound = 'Only the supplied original recording plays, verbatim and in sync.' if has_audio else 'Silent clip.'
    scene_definition = scene_detail if mode == 'motion' and scene_detail else f'The environment visible in {scene_source}.'
    definitions = f'{subject_line}\n<Scene 1>: {scene_definition}'
    for label, role in roles.items():
        if label not in definitions:
            definitions += '\n' + role
    text = f'subject_definitions:\n{definitions}\nsummary:\n{summary}\nretention_analysis:\n{retention}\ndetailed_description:\n{scene}\noverall_soundscape:\n{sound}\nnon_diegetic_music:\nN/A\n'
    validate_prompt(text, 'automatic template', mode, has_audio)
    return text


def validate_prompt(text: str, source: str, mode: str, has_audio: bool) -> None:
    if not isinstance(text,str) or not text.strip():
        raise ValueError(f'Prompt must not be empty: {source}')
    available = {'Picture': 1, 'Video': int(mode != 'lip'), 'Audio': int(has_audio)}
    for kind, index in re.findall(r'<(Picture|Video|Audio)\s+([0-9]+)>', text):
        if not 1 <= int(index) <= available[kind]:
            raise ValueError(f'Prompt references unavailable <{kind} {index}>: {source}')


def prompt_for(mode: str, image: Path, subject: str | None, performer: str,
               override: Path | None, has_audio: bool = True) -> tuple[str, str]:
    sidecar = image.with_name(image.name + '.prompt.txt')
    description = image.with_name(image.name + '.description.txt')
    if override or sidecar.is_file():
        path = (override or sidecar).resolve(strict=True)
        text, source = path.read_text(encoding='utf-8-sig'), str(path)
        validate_prompt(text, source, mode, has_audio)
    else:
        detail = subject or (description.read_text(encoding='utf-8-sig').strip() if description.is_file() else
                            'the main visible subject from <Picture 1>, keeping its identity, species, appearance and outfit')
        source = '--subject' if subject else str(description) if description.is_file() else 'built-in template'
        scene_path = image.with_name(image.name + '.scene.txt')
        scene_detail = None
        if mode == 'motion' and scene_path.is_file():
            scene_detail = scene_path.read_text(encoding='utf-8-sig').strip()
            if not scene_detail:
                raise ValueError(f'Empty scene description: {scene_path}')
            source += ' + ' + str(scene_path)
        text = template_prompt(mode, detail, performer, has_audio, scene_detail)
    return text, source


@contextmanager
def lease(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise RuntimeError(f'Another batch holds {path}. After an abnormal shutdown, confirm the runner is stopped before manually removing it.') from None
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        json.dump({'pid': os.getpid(), 'host': socket.gethostname(), 'started': time.time()}, stream)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def size(text: str) -> list[int]:
    try:
        w, h = map(int, text.lower().split('x'))
    except ValueError:
        raise ValueError('--size must be WIDTHxHEIGHT.') from None
    if min(w, h) < 32 or w % 32 or h % 32:
        raise ValueError('Native output dimensions must be positive multiples of 32.')
    return [w, h]


def build_jobs(args, inputs: list[Path], images: list[Path], environment: dict, ffprobe: str) -> list[dict]:
    source_info = {p: probe(p, ffprobe) for p in inputs}
    identities = {p: dict(fingerprint(p), resolved_path=str(p.resolve(strict=True))) for p in inputs + images}
    jobs = []
    output_dir = (args.output_dir or args.root / 'outputs' / args.mode).resolve()
    for source in inputs:
        info = source_info[source]
        stream = next((s for s in info['streams'] if s['codec_type'] == ('audio' if args.mode == 'lip' else 'video')), None)
        if stream is None:
            raise ValueError(f'Missing required media stream: {source}')
        duration = Fraction(str(stream.get('duration', info['format'].get('duration', '0'))))
        schedule = plan(math.ceil(duration * FPS), max(1, round(args.chunk_seconds * FPS)), round(args.context_seconds * FPS))
        geo = geometry(display_ratio(info), args.max_pixels) if args.mode == 'swap' and args.size == 'auto' else {'native': size(args.size), 'final': size(args.size), 'policy': 'uniform_cover_center_crop'}
        for image in images:
            prompt, prompt_source = prompt_for(args.mode, image, args.subject, args.performer, args.prompt,
                                               any(s['codec_type'] == 'audio' for s in info['streams']))
            identity = {'schema': 1, 'mode': args.mode, 'source': identities[source], 'image': identities[image],
                        'prompt': prompt, 'geometry': geo, 'image_ref_mp': str(args.ref_mp),
                        'guide_ref_mp': str(args.guide_mp), 'chunk_seconds': str(args.chunk_seconds),
                        'context_seconds': str(args.context_seconds), 'seed': args.seed,
                        'checkpoint': args.checkpoint, 'vram_budget': args.vram_budget, 'environment': environment}
            digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]
            short = lambda p: re.sub(r'[^\w-]+', '_', p.stem, flags=re.UNICODE)[:36].strip('_') or 'asset'
            job_id = f'{short(source)}__{short(image)}__{digest}'
            output = output_dir / f'{job_id}.mp4'
            job_dir = output_dir / '.jobs' / job_id
            command = [sys.executable, str(args.long_render), args.mode, '--tela', args.tela,
                       '--preset', str(args.preset), '--ref', str(image), '--input', str(source),
                       '--output', str(output), '--size', 'x'.join(map(str, geo['native'])),
                       '--ref-size', f'{float(args.ref_mp):g}mp', '--guide-size', f'{float(args.guide_mp):g}mp',
                       '--chunk-seconds', str(args.chunk_seconds), '--context-seconds', str(args.context_seconds),
                       '--seed', str(args.seed), '--prompt', str(job_dir / 'prompt.txt')]
            if geo['final'] != geo['native']:
                command += ['--final-size', 'x'.join(map(str, geo['final']))]
            for key in ('checkpoint', 'vram_budget', 'stop_after'):
                if getattr(args, key) is not None:
                    command += ['--' + key.replace('_', '-'), str(getattr(args, key))]
            if args.resume:
                command.append('--resume')
            jobs.append({'id': job_id, 'output': str(output), 'job_dir': str(job_dir), 'identity': identity,
                         'source': str(source), 'image': str(image), 'geometry': geo,
                         'prompt_source': prompt_source, 'frames': math.ceil(duration * FPS),
                         'segments': len(schedule), 'max_render_seconds': max(s.render_frames for s in schedule) / FPS,
                         'command': command})
    return jobs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('motion', 'swap', 'lip'))
    parser.add_argument('--root', type=Path, default=Path.home() / 'tela-gb10-works')
    parser.add_argument('--image', default='all', help='Exact filename including extension, or all.')
    parser.add_argument('--size', help='Native WIDTHxHEIGHT; swap defaults to auto aspect at <=1.2M pixels.')
    parser.add_argument('--max-pixels', type=int, default=1_200_000, help='Native canvas cap for swap auto sizing.')
    parser.add_argument('--preset', type=Path, default=Path.home() / '.local/presets/gb10-sulphur.txt')
    parser.add_argument('--tela', default=str(Path.home() / '.local/bin/tela'))
    parser.add_argument('--long-render', type=Path, default=Path(__file__).with_name('long_render.py'))
    parser.add_argument('--ref-mp', type=Fraction, default=Fraction(92, 100), help='Image encoding budget, <=1 Mi-pixel; keep the entire image.')
    parser.add_argument('--guide-mp', type=Fraction, default=Fraction(28, 100))
    parser.add_argument('--chunk-seconds', type=Fraction, default=Fraction(10))
    parser.add_argument('--context-seconds', type=Fraction, default=Fraction(1, 2))
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--subject', help='Target subject description; otherwise use image.ext.description.txt.')
    parser.add_argument('--performer', default='the main performer in <Video 1>', help='Which guide-video actor supplies the motion.')
    parser.add_argument('--prompt', type=Path, help='Verbatim prompt, overriding image sidecars.')
    parser.add_argument('--checkpoint')
    parser.add_argument('--vram-budget')
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--limit', type=int, help='Number of complete source-image pairs, not number of segments.')
    parser.add_argument('--stop-after', type=int, help='Pause the batch after this many new segments of the current pair.')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    args.root = args.root.expanduser().resolve(strict=True)
    args.size = args.size or ('auto' if args.mode == 'swap' else '832x1504')
    if (args.limit is not None and args.limit < 1) or (args.stop_after is not None and args.stop_after < 1):
        parser.error('--limit and --stop-after must be at least 1.')
    if not (0 < args.ref_mp <= 1 and 0 < args.guide_mp <= 1):
        parser.error('Reference budgets must be positive and at most 1 Mi-pixel.')
    if args.chunk_seconds <= 0 or args.context_seconds < 0 or args.seed < 0 or args.max_pixels < 1024:
        parser.error('Invalid timeline, seed or pixel budget.')
    if args.mode != 'swap' and args.size == 'auto':
        parser.error('Motion/lip need an explicit --size.')
    images = files(args.root / ('ref_char' if args.mode == 'swap' else 'ref_pics'), IMAGES, args.image)
    sources = files(args.root / ('ref_voice' if args.mode == 'lip' else 'ref_vids'), AUDIOS if args.mode == 'lip' else VIDEOS)
    if not sources or not images:
        print(f'No jobs: {len(sources)} sources x {len(images)} images. Add material to the relevant folders.')
        return 0
    args.preset = args.preset.expanduser().resolve(strict=True)
    args.long_render = args.long_render.expanduser().resolve(strict=True)
    ffprobe, tela = shutil.which('ffprobe'), shutil.which(args.tela)
    if not ffprobe or not tela or not shutil.which('ffmpeg'):
        parser.error('Native tela, ffmpeg and ffprobe are required.')
    args.tela = str(Path(tela).resolve())
    environment = {'preset': fingerprint(args.preset), 'models': model_stamps(args.preset, args.checkpoint),
                   'tela': args.tela, 'tela_version': subprocess.check_output([args.tela, '--version'], text=True).strip(),
                   'pipeline_sha256': fingerprint(args.long_render)['sha256'],
                   'ffmpeg_version': subprocess.check_output(['ffmpeg', '-version'], text=True).splitlines()[0]}
    jobs = build_jobs(args, sources, images, environment, ffprobe)
    total = len(jobs)
    jobs = jobs[:args.limit] if args.limit is not None else jobs
    print(json.dumps({'mode': args.mode, 'root': str(args.root), 'total_pairs': total, 'selected_pairs': len(jobs),
                      'dry_run': args.dry_run}, ensure_ascii=False), flush=True)
    for job in jobs:
        print(json.dumps({key: job[key] for key in ('id', 'source', 'image', 'geometry', 'segments',
                                                  'max_render_seconds', 'prompt_source', 'output', 'command')}, ensure_ascii=False), flush=True)
    if args.dry_run:
        return 0
    with lease(Path.home() / '.cache/tela/batch-gpu0.lock'):
        for i, job in enumerate(jobs, 1):
            folder = Path(job['job_dir'])
            manifest = folder / 'job.json'
            if folder.exists() and not manifest.exists() and any(folder.iterdir()):
                raise RuntimeError(f'Unrecognized nonempty job directory; preserving its contents: {folder}')
            folder.mkdir(parents=True, exist_ok=True)
            if manifest.exists():
                previous = json.loads(manifest.read_text(encoding='utf-8'))
                if not isinstance(previous, dict) or previous.get('identity') != job['identity'] or previous.get('id') != job['id']:
                    raise RuntimeError(f'Job identity conflict: {folder}')
                if not args.resume:
                    raise RuntimeError(f'Job already exists; add --resume or choose a new output directory: {folder}')
            prompt = folder / 'prompt.txt'
            prompt.write_text(job['identity']['prompt'], encoding='utf-8')
            atomic_json(manifest, dict(job, status='running'))
            log = folder / f'batch_{time.time_ns()}.log'
            print(f'[{i}/{len(jobs)}] Rendering {job["id"]}; log: {log}', flush=True)
            try:
                run(job['command'], log)
                state = json.loads(Path(job['output']).with_suffix('.work').joinpath('state.json').read_text(encoding='utf-8'))
                atomic_json(manifest, dict(job, status=state['status'], log=str(log)))
                if state['status'] != 'complete':
                    print('Paused. Re-run the identical batch command with --resume.', flush=True)
                    return 0
            except BaseException:
                atomic_json(manifest, dict(job, status='interrupted_or_failed', log=str(log)))
                raise
    print(f'Completed/verified {len(jobs)} pairs.', flush=True)
    return 0


if __name__ == '__main__':
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('Stopped; completed segments are saved. Continue with --resume.', file=sys.stderr)
        raise SystemExit(130)
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        raise SystemExit(1)
