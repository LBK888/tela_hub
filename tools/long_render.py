#!/usr/bin/env python3
"""Bounded, resumable tela renders for portrait+audio and character+video.

All timeline coordinates are integer 24 fps frames. Context is conditioning,
not a guarantee of seamless motion. The final audio is encoded once.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from fractions import Fraction
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import time
import uuid
import wave

FPS = 24
SAMPLE_RATE = 48000
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS

PROMPTS = {
    'lip': '''subject_definitions:
<Subject 1>: The adult person from <Picture 1>, preserving exact facial identity, hair and clothing.
<Audio 1>: The supplied speech recording; preserve its words, voice, breaths and timing verbatim.
summary:
[reference generation] A continuous natural portrait of <Subject 1> lip-syncing to <Audio 1>.
retention_analysis:
<Subject 1>: identity, face, hair and clothing fully_preserved from <Picture 1>.
<Audio 1>: speech and timing fully_copy from the supplied recording. Add no new spoken words.
detailed_description:
[Shot 1] A steady eye-level smartphone portrait matching <Picture 1>. Deep focus and matte natural exposure. <Subject 1> (S1) articulates the actual phonemes and pauses in <Audio 1>, with natural blinks and restrained head motion. Keep the face centered and consistent. No cuts, subtitles or overlays.
overall_soundscape:
Preserve the supplied recording exactly; no additional voice or music.
non_diegetic_music:
N/A''',
    'swap': '''subject_definitions:
<Subject 1>: The adult person from <Picture 1>, preserving exact facial identity, hair and clothing.
summary:
[reference generation] Replace the performer in <Video 1> with <Subject 1>.
retention_analysis:
<Subject 1>: identity, hair and outfit fully_preserved from <Picture 1>.
<Video 1>: performance, body pose, gestures, expression, camera motion, scene and timing fully_preserved; replace only the performer identity and outfit.
detailed_description:
[Shot 1] Live-action footage matching the source video. <Subject 1> follows the source performer's actions, expressions and visible lip movements at their exact timing. Preserve perspective, background, lighting and camera motion. Keep anatomy and clothing consistent. Do not invent new actions, dialogue, subtitles or overlays.
overall_soundscape:
Preserve the original source soundtrack when present, without new dialogue or music.
non_diegetic_music:
N/A''',
}


@dataclass(frozen=True)
class Segment:
    index: int
    core_start: int
    core_count: int
    render_start: int
    render_frames: int
    read_frames: int
    keep_start: int


def native_frames(frames: int) -> int:
    return 5 + 17 * max(0, (frames - 5 + 16) // 17)


def plan(total: int, core: int, context: int, *, motion_tail=False) -> list[Segment]:
    if total < 1 or core < 1 or context < 0:
        raise ValueError('Frame counts must be positive; context must be nonnegative.')
    result = []
    for index, start in enumerate(range(0, total, core)):
        count = min(core, total - start)
        read_start = max(0, start - context)
        if motion_tail and index and context:
            # Locked video-only anchors must be 5+17k frames. Only change
            # the discarded lead-in, never a kept frame or the audio clock.
            limit = min(context, core)
            if limit >= 5:
                lead = min(5+17*((limit-5+8)//17), 5+17*((core-5)//17))
                read_start = start - lead
            else:
                read_start = start - limit
        required_end = min(total, start + count + context)
        frames = native_frames(required_end - read_start)
        result.append(Segment(index, start, count, read_start, frames,
                              min(total - read_start, frames), start - read_start))
    assert sum(s.core_count for s in result) == total
    assert all(s.keep_start + s.core_count <= s.render_frames for s in result)
    return result


def motion_samples(total, chunk):
    """Core boundaries in the same 24 fps clock as plan(). Share the seam."""
    points = [0]
    for s in plan(total, max(1, round(Fraction(str(chunk)) * FPS)), 0):
        points.extend((s.core_start + s.core_count // 2, min(total - 1, s.core_start + s.core_count)))
    return points


MOTION_LINE = re.compile(r'^\[Motion (\d+) @(\d+)-(\d+)\] (.+)$', re.M)


def motion_text(prompt, schedule, segment, tail=None):
    cues = MOTION_LINE.findall(prompt)
    if cues:
        ranges = [(int(i), int(a), int(b)) for i, a, b, _ in cues]
        if ranges != [(s.index+1, s.core_start, s.core_start+s.core_count) for s in schedule]:
            raise ValueError('Motion guide or chunk duration changed. Clear the [Motion ...] lines or enhance again.')
        cue = cues[segment.index][3]
        local = (f'Within this continuous take, from {segment.keep_start/FPS:.3f}s to '
                 f'{(segment.keep_start+segment.core_count)/FPS:.3f}s of this guide: {cue} '
                 'Follow the guide in the margins. Do not repeat the action.')
        prompt = MOTION_LINE.sub(lambda m: local if int(m[1]) == segment.index+1 else '', prompt)
        prompt = re.sub(r'\n{2,}', '\n', prompt)
    if tail is not None:
        rule = ('<Picture 2>: same performer, continuity reference for the opening only. '
                f'Carry the pose, position and framing through the join at {segment.keep_start/FPS:.3f}s. '
                'Continue the movement in <Video 1> without returning to the still pose. '
                'Only <Picture 1> defines identity, outfit, style and environment.')
        prompt = prompt.replace('\nsummary:', '\n'+rule+'\nsummary:', 1) if '\nsummary:' in prompt else prompt+'\n'+rule
    return prompt


def sharpness(pixels, size=160):
    # Laplacian energy in the inner frame, excluding borders and letterboxing.
    lo = size // 6
    return sum((4*pixels[k]-pixels[k-1]-pixels[k+1]-pixels[k-size]-pixels[k+size])**2
               for y in range(lo,size-lo) for k in range(y*size+lo, y*size+size-lo))


def pick_tail(core, count, folder, ffmpeg):
    start = max(0, count-5)
    common = [ffmpeg,'-nostdin','-v','error','-i',str(core),'-an']
    raw = subprocess.run(common+['-vf',f'trim=start_frame={start},scale=160:160,format=gray',
                                 '-f','rawvideo','-'], capture_output=True, check=True).stdout
    n = 160*160
    if len(raw) != (count-start)*n:
        raise RuntimeError('Incomplete motion tail in '+str(core))
    scores = [sharpness(raw[i:i+n]) for i in range(0,len(raw),n)]
    best = max(range(len(scores)), key=lambda i: (scores[i],i))
    path = folder/'motion-tail.png'
    run(common+['-vf', f'trim=start_frame={start+best}', '-frames:v','1',str(path)],folder/'tail.log')
    return path, dict(frame=start+best, scores=scores, source=str(core))


def probe(path: Path, ffprobe: str) -> dict:
    completed = subprocess.run([ffprobe, '-v', 'error', '-show_streams', '-show_format',
                                '-of', 'json', str(path)], capture_output=True, text=True, check=True)
    return json.loads(completed.stdout)


def fingerprint(path: Path) -> dict:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 << 20), b''):
            digest.update(block)
    return {'path': str(path), 'size': path.stat().st_size, 'sha256': digest.hexdigest()}


def model_stamps(preset: Path, override: str | None, video_vae: str | None = None) -> list[dict]:
    """Record resolved weight metadata without hashing tens of GB per restart."""
    primary = Path(os.environ.get('TELA_MODELS', Path.home() / '.tela/models'))
    fallback = os.environ.get('COMFYUI_MODELS', str(Path.home() / 'ComfyUI/models'))
    roots = [primary]
    if fallback.lower() not in ('off', 'none'):
        path = Path(fallback)
        if (path / 'ComfyUI/models').is_dir():
            path = path / 'ComfyUI/models'
        elif (path / 'models').is_dir():
            path = path / 'models'
        roots.append(path)
    for line in preset.read_text(encoding='utf-8-sig').splitlines():
        key, separator, value = line.partition('=')
        if separator and key.strip() == 'models':
            roots = [Path(value.strip()).expanduser().resolve()]
    fields = {'checkpoint': ('diffusion_models', 'checkpoints'), 'text-encoder': ('text_encoders',),
              'video-vae': ('vae',), 'video-vae-decode': ('vae',), 'audio-vae': ('vae',), 'lora': ('loras',)}
    entries = []
    for line in preset.read_text(encoding='utf-8-sig').splitlines():
        key, separator, value = line.partition('=')
        if separator and key.strip() in fields:
            entries.append((key.strip(), value.strip()))
    if override:
        entries = [(key, value) for key, value in entries if key != 'checkpoint'] + [('checkpoint', override)]
    if video_vae:
        entries = [(k,v) for k,v in entries if k not in ('video-vae','video-vae-decode')]
        entries.extend((k,video_vae) for k in ('video-vae','video-vae-decode'))
    stamps = []
    for key, value in entries:
        if '.safetensors' not in value:
            continue
        value = value.split('.safetensors', 1)[0] + '.safetensors'
        explicit = Path(value).is_absolute() or '/' in value or '\\' in value
        found = Path(value).resolve() if explicit and Path(value).is_file() else None
        if explicit and found is None:
            raise RuntimeError(f'Explicit preset weight does not exist: {value}')
        if found is None:
            for root in roots:
                candidates = [root / value, *(root / folder / value for folder in fields[key])]
                matches = {p.resolve() for p in candidates if p.is_file()}
                if not matches:
                    for folder in fields[key]:
                        matches.update(p.resolve() for p in (root / folder).glob('**/' + Path(value).name) if p.is_file())
                if len(matches) > 1:
                    raise RuntimeError(f'Ambiguous preset weight {value}; use an explicit path.')
                found = next(iter(matches), None)
                if found:
                    break
        if found is None:
            raise RuntimeError(f'Cannot resolve preset {key}: {value}. Set TELA_MODELS/COMFYUI_MODELS or use an explicit weight path.')
        stat = found.stat()
        stamps.append({'component': key, 'path': str(found), 'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns})
    return stamps


def atomic_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix('.json.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def publish(pending: Path, output: Path) -> None:
    """Publish atomically without replacing a destination created mid-render."""
    if os.name == 'nt':
        os.rename(pending, output)  # Windows rename rejects an existing target.
    else:
        os.link(pending, output)  # Same-filesystem, atomic, no-clobber creation.
        pending.unlink()


def prepared_stamps(video: Path | None, audio: Path | None, total: int,
                    width: int, height: int, ffprobe: str) -> dict:
    result = {}
    if video:
        stream = next(s for s in probe(video, ffprobe)['streams'] if s['codec_type'] == 'video')
        if (int(stream.get('nb_frames', -1)), stream['width'], stream['height'], Fraction(stream['r_frame_rate'])) != (total, width, height, FPS):
            raise RuntimeError('Prepared source video has unexpected dimensions or frame count.')
        result['video'] = fingerprint(video)
    if audio:
        with wave.open(str(audio)) as stream:
            if (stream.getnframes(), stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (total * SAMPLES_PER_FRAME, SAMPLE_RATE, 2, 2):
                raise RuntimeError('Prepared audio has an unexpected sample count or format.')
        result['audio'] = fingerprint(audio)
    return result


def run(command: list[str], log: Path, cwd: Path | None = None) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w', encoding='utf-8') as stream:
        stream.write(json.dumps(command, ensure_ascii=False) + '\n')
        stream.flush()
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, cwd=cwd)
        try:
            code = process.wait()
        except BaseException:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            raise
    if code:
        raise RuntimeError(f'Command failed ({code}); see {log}')


def validate_video(path: Path, frames: int, width: int, height: int,
                   ffprobe: str, ffmpeg: str, log: Path) -> dict:
    data = probe(path, ffprobe)
    video = next(s for s in data['streams'] if s['codec_type'] == 'video')
    actual = int(video.get('nb_frames', -1))
    if (actual, video['width'], video['height'], Fraction(video['r_frame_rate'])) != (frames, width, height, FPS):
        raise RuntimeError(f'Unexpected media geometry/count/rate: {path}: {video}')
    run([ffmpeg, '-nostdin', '-v', 'error', '-i', str(path), '-f', 'null', '-'], log)
    return data


def prepare(source: Path, work: Path, mode: str, total: int, width: int, height: int,
            source_info: dict, ffmpeg: str, final_size: tuple[int, int] | None = None) -> tuple[Path | None, Path | None]:
    streams = source_info['streams']
    video = next((s for s in streams if s['codec_type'] == 'video'), None)
    audio = next((s for s in streams if s['codec_type'] == 'audio'), None)
    origin = str((video if mode != 'lip' else audio).get('start_time', '0'))
    normalized_video = work / 'source_24fps.mp4' if mode != 'lip' else None
    normalized_audio = work / 'source_audio.wav' if audio else None
    command = [ffmpeg, '-nostdin', '-v', 'error', '-y', '-copyts', '-i', str(source)]
    filters = []
    if mode != 'lip':
        fw, fh = final_size or (width, height)
        # FFmpeg autorotates once; resample non-square pixels before fitting.
        # Even pad/crop offsets keep 4:2:0 chroma aligned for e.g. 810x1440.
        x, y = (width - fw) // 4 * 2, (height - fh) // 4 * 2
        filters.append(f'[0:v:0]setpts=PTS-({origin})/TB,fps={FPS},'
                       f'scale=iw*sar:ih,setsar=1,'
                       f'scale={fw}:{fh}:force_original_aspect_ratio=increase,'
                       f'crop={fw}:{fh},setsar=1,pad={width}:{height}:{x}:{y},'
                       f'tpad=stop_mode=clone:stop_duration=1,'
                       f'trim=end_frame={total}[v]')
    if audio:
        # Keep audio offsets relative to the video origin. first_pts fills/drops
        # samples on the shared timeline instead of zeroing each stream alone.
        filters.append(f'[0:a:0]asetpts=PTS-({origin})/TB,'
                       f'aresample={SAMPLE_RATE}:async=1:first_pts=0,apad,'
                       f'atrim=end_sample={total * SAMPLES_PER_FRAME},asetpts=N/SR/TB[a]')
    command += ['-filter_complex', ';'.join(filters)]
    if normalized_video:
        command += ['-map', '[v]', '-an', '-c:v', 'libx264', '-crf', '12', '-preset', 'veryfast',
                    '-pix_fmt', 'yuv420p', str(normalized_video)]
    if normalized_audio:
        command += ['-map', '[a]', '-vn', '-ar', str(SAMPLE_RATE), '-ac', '2',
                    '-c:a', 'pcm_s16le', str(normalized_audio)]
    run(command, work / 'prepare.log')
    return normalized_video, normalized_audio


def extract(segment: Segment, folder: Path, video: Path | None, audio: Path | None,
            ffmpeg: str) -> tuple[Path | None, Path | None]:
    guide = folder / 'guide.mp4' if video else None
    voice = folder / 'audio.wav' if audio else None
    if video:
        run([ffmpeg, '-nostdin', '-v', 'error', '-y', '-i', str(video), '-an', '-vf',
             f'trim=start_frame={segment.render_start}:end_frame={segment.render_start + segment.read_frames},'
             f'setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop={segment.render_frames - segment.read_frames}',
             '-c:v', 'libx264', '-crf', '12', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', str(guide)],
            folder / 'extract_video.log')
    if audio:
        start = segment.render_start * SAMPLES_PER_FRAME
        count = segment.render_frames * SAMPLES_PER_FRAME
        run([ffmpeg, '-nostdin', '-v', 'error', '-y', '-i', str(audio), '-vn', '-af',
             f'atrim=start_sample={start}:end_sample={start + count},asetpts=PTS-STARTPTS,'
             f'apad=whole_len={count},atrim=end_sample={count}',
             '-ar', str(SAMPLE_RATE), '-ac', '2', '-c:a', 'pcm_s16le', str(voice)], folder / 'extract_audio.log')
    return guide, voice


def assemble(cores: list[Path], audio: Path | None, work: Path, output: Path,
             total: int, width: int, height: int, ffmpeg: str, ffprobe: str,
             final_size: tuple[int, int] | None = None) -> None:
    # Numeric filenames avoid concat escaping rules for user paths containing
    # apostrophes, Unicode or Windows drive letters.
    listing = work / 'concat.txt'
    listing.write_text(''.join(f"file 'core_{i:05d}.mp4'\n" for i in range(len(cores))), encoding='ascii')
    pending = output.with_name(output.stem + f'.{uuid.uuid4().hex}.pending.mp4')
    # Resolve the concat list from its working directory. FFmpeg's URL resolver
    # otherwise treats '#' in an absolute Windows path as a fragment.
    command = [ffmpeg, '-nostdin', '-v', 'error', '-n', '-f', 'concat', '-safe', '1', '-i', listing.name]
    if audio:
        command += ['-i', str(audio)]
    command += ['-map', '0:v:0']
    fw, fh = final_size or (width, height)
    if (fw, fh) != (width, height):
        x, y = (width - fw) // 4 * 2, (height - fh) // 4 * 2
        command += ['-vf', f'crop={fw}:{fh}:{x}:{y}:exact=1,setsar=1',
                    '-c:v', 'libx264', '-crf', '16', '-preset', 'fast', '-pix_fmt', 'yuv420p']
    else:
        command += ['-c:v', 'copy']
    if audio:
        command += ['-map', '1:a:0', '-c:a', 'aac', '-b:a', '192k']
    command += ['-movflags', '+faststart', str(pending)]
    run(command, work / 'assemble.log', cwd=work)
    validate_video(pending, total, fw, fh, ffprobe, ffmpeg, work / 'final_decode.log')
    publish(pending, output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('swap', 'lip', 'motion'))
    sibling = Path(__file__).with_name('tela')
    parser.add_argument('--tela', default=str(sibling) if sibling.is_file() else 'tela', help='Native executable, not a PowerShell wrapper.')
    parser.add_argument('--preset', type=Path, required=True, help='An explicit preset file for reproducible resume.')
    parser.add_argument('--ref', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True, help='Video guide (swap) or speech recording (lip).')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--size', default='576x1024')
    parser.add_argument('--final-size', help='Optional even center crop inside the native canvas; guides are fit then padded to this canvas.')
    parser.add_argument('--ref-size', default='1mp', help='Image reference encoding budget, independent of output size.')
    parser.add_argument('--chunk-seconds', type=Fraction, default=Fraction(10), help='Kept core duration; context and native padding add render time.')
    parser.add_argument('--context-seconds', type=Fraction, default=Fraction(1, 2))
    parser.add_argument('--seed', type=int, default=42, help='Same seed for every segment, recorded in the manifest.')
    parser.add_argument('--prompt', type=Path, help='Reference-preserving instructions; avoid repeating a whole dialogue script per chunk.')
    parser.add_argument('--checkpoint', help='Optional explicit checkpoint override, e.g. a derived INT4 model.')
    parser.add_argument('--video-vae', help='Override both video codecs with the Tela INT8 VAE.')
    parser.add_argument('--lora',action='append',default=[])
    parser.add_argument('--spectral',choices=['on','speed'])
    parser.add_argument('--vram-budget', help='Optional native budget, e.g. 8gb or 24gb.')
    parser.add_argument('--guide-size', default='0.28mp')
    parser.add_argument('--motion-tail', action='store_true', help='Use a sharp previous core frame as a second motion reference.')
    parser.add_argument('--work-dir', type=Path)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--dry-run', action='store_true', help='Print the exact frame plan without rendering or writing a job.')
    parser.add_argument('--stop-after', type=int, help='Stop after this many new segments; continue later with --resume.')
    args = parser.parse_args()
    if args.output.suffix.lower() != '.mp4':
        parser.error('--output must be an MP4 filename.')
    try:
        width, height = map(int, args.size.lower().split('x'))
    except ValueError:
        parser.error('--size must be WIDTHxHEIGHT.')
    if width <= 0 or height <= 0 or width % 32 or height % 32:
        parser.error('Width and height must be positive multiples of 32.')
    final_size = None
    if args.final_size:
        try:
            fw, fh = map(int, args.final_size.lower().split('x'))
        except ValueError:
            parser.error('--final-size must be WIDTHxHEIGHT.')
        if min(fw, fh) < 2 or fw % 2 or fh % 2 or fw > width or fh > height:
            parser.error('--final-size must be even and fit inside --size.')
        final_size = (fw, fh)
    if args.mode == 'motion' and not args.prompt:
        parser.error('Motion mode requires an explicit --prompt.')
    if args.motion_tail and args.mode != 'motion':
        parser.error('--motion-tail requires motion mode')
    if args.chunk_seconds <= 0 or args.context_seconds < 0 or (args.stop_after is not None and args.stop_after < 1):
        parser.error('Invalid chunk/context/stop-after value.')
    if args.seed < 0:
        parser.error('Use a fixed nonnegative seed for deterministic resume.')
    ffmpeg, ffprobe, tela = (shutil.which(name) for name in ('ffmpeg', 'ffprobe', args.tela))
    if not all((ffmpeg, ffprobe, tela)):
        parser.error('ffmpeg, ffprobe and the native tela executable must exist.')
    source, reference, preset = (p.resolve(strict=True) for p in (args.input, args.ref, args.preset))
    output = args.output.resolve()
    if output in (source, reference, preset):
        parser.error('Output must not replace an input.')
    info = probe(source, ffprobe)
    stream_type = 'video' if args.mode != 'lip' else 'audio'
    selected = next((s for s in info['streams'] if s['codec_type'] == stream_type), None)
    if selected is None:
        parser.error(f'Input has no {stream_type} stream.')
    duration = Fraction(str(selected.get('duration', info['format'].get('duration', '0'))))
    total = math.ceil(duration * FPS)
    schedule = plan(total, max(1, round(args.chunk_seconds * FPS)), round(args.context_seconds * FPS),
                    motion_tail=args.motion_tail)
    for segment in schedule:
        print(json.dumps(dict(asdict(segment), render_seconds=segment.render_frames / FPS)), flush=True)
    if args.dry_run:
        return
    work = (args.work_dir or output.with_suffix('.work')).resolve()
    if work in (source, reference, preset) or output == work or output.is_relative_to(work) or work == Path(work.anchor):
        parser.error('Choose a dedicated job work directory.')
    if shutil.disk_usage(work.parent if work.parent.exists() else Path.cwd()).free < 512 << 20:
        parser.error('At least 512 MiB of free workspace is required; long videos need more.')
    version = subprocess.run([tela, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    prompt = args.prompt.read_text(encoding='utf-8-sig') if args.prompt else PROMPTS[args.mode]
    identity = {'schema': 2, 'mode': args.mode, 'source': fingerprint(source), 'reference': fingerprint(reference),
                'preset': fingerprint(preset), 'preset_contents': preset.read_text(encoding='utf-8-sig'),
                'tela': str(Path(tela).resolve()), 'version': version, 'size': [width, height],
                'schedule': [asdict(s) for s in schedule], 'seed': args.seed, 'prompt': prompt,
                'checkpoint': args.checkpoint, 'vram_budget': args.vram_budget, 'guide_size': args.guide_size}
    if args.lora:identity['lora']=args.lora
    if args.spectral:identity['spectral']=args.spectral
    if args.motion_tail:identity['motion_tail']=True
    # Preserve identities of existing schema 2 jobs when optional features are unused.
    if final_size:
        identity['final_size'] = list(final_size)
    if args.ref_size != '1mp':
        identity['ref_size'] = args.ref_size
    # Model contents are not hashed; never imply that a matching preset detects
    # an in-place checkpoint replacement. Record this limitation in the job.
    identity['models'] = model_stamps(preset, args.checkpoint, args.video_vae)
    identity['model_identity_policy'] = 'Weight path/size/mtime recorded; keep checkpoint contents unchanged when resuming.'
    identity['ffmpeg_version'] = subprocess.run([ffmpeg, '-version'], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    state_path = work / 'state.json'
    if work.exists() and not state_path.exists() and any(work.iterdir()):
        parser.error('Work directory is not an existing job or empty directory; preserving its contents.')
    work.mkdir(parents=True, exist_ok=True)
    lock = work / '.lock'
    try:
        descriptor = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        parser.error(f'Job is locked: {lock}. After an abnormal shutdown, confirm no runner remains before removing this file.')
    os.write(descriptor, json.dumps({'pid': os.getpid(), 'host': socket.gethostname()}).encode())
    os.close(descriptor)
    output_lock = None
    try:
        if state_path.exists():
            if not args.resume:
                parser.error('Job already exists; use --resume or a new output/work directory.')
            state = json.loads(state_path.read_text(encoding='utf-8'))
            if state['identity'] != identity:
                parser.error('Inputs, preset, prompt or settings changed; use a new job directory.')
        else:
            if output.exists():
                parser.error('Output exists; preserving it. Choose another filename.')
            state = {'identity': identity, 'segments': {}, 'status': 'preparing'}
            atomic_json(state_path, state)
        if state.get('status') == 'complete':
            if fingerprint(output) != state['output']:
                raise RuntimeError('Completed output changed; preserving it instead of silently reusing it.')
            validate_video(output, total, *(final_size or (width, height)), ffprobe, ffmpeg, work / 'resume_final_decode.log')
            print(f'Already complete: {output}')
            return
        if output.exists():
            parser.error('An uncommitted final output exists; preserve it and choose a new output path.')
        output.parent.mkdir(parents=True, exist_ok=True)
        candidate_lock = output.with_name(output.name + '.tela.lock')
        try:
            descriptor = os.open(candidate_lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            parser.error(f'Another job targets this output: {candidate_lock}')
        os.write(descriptor, json.dumps({'pid': os.getpid(), 'host': socket.gethostname()}).encode())
        os.close(descriptor)
        output_lock = candidate_lock
        if not state.get('prepared'):
            video, audio = prepare(source, work, args.mode, total, width, height, info, ffmpeg, final_size)
            state['prepared'] = {'video': str(video) if video else None, 'audio': str(audio) if audio else None}
            state['prepared_fingerprints'] = prepared_stamps(video, audio, total, width, height, ffprobe)
            atomic_json(state_path, state)
        video = Path(state['prepared']['video']) if state['prepared']['video'] else None
        audio = Path(state['prepared']['audio']) if state['prepared']['audio'] else None
        if prepared_stamps(video, audio, total, width, height, ffprobe) != state.get('prepared_fingerprints'):
            raise RuntimeError('Prepared media changed; preserving the job rather than mixing different inputs.')
        if args.mode == 'lip' and audio is None:
            raise RuntimeError('Lip sync requires audio.')
        prompt_path = work / 'prompt.txt'
        prompt_path.write_text(prompt, encoding='utf-8')
        new_segments = 0
        cores = []
        for segment in schedule:
            key = str(segment.index)
            core = work / f'core_{segment.index:05d}.mp4'
            if key in state['segments']:
                if fingerprint(core) != state['segments'][key]['fingerprint']:
                    raise RuntimeError(f'Completed segment changed: {core}')
                validate_video(core, segment.core_count, width, height, ffprobe, ffmpeg,
                               work / f'resume_{segment.index:05d}.log')
                cores.append(core)
                print(f'Reused segment {segment.index + 1}/{len(schedule)}', flush=True)
                continue
            attempts = work / f'segment_{segment.index:05d}'
            attempts.mkdir(exist_ok=True)
            attempt = attempts / f'attempt_{time.time_ns()}'
            attempt.mkdir()
            guide, voice = extract(segment, attempt, video, audio, ffmpeg)
            render = attempt / 'render.mp4'
            tail = None
            if args.motion_tail and segment.index:
                tail, selection = pick_tail(cores[-1],schedule[segment.index-1].core_count,attempt,ffmpeg)
            if args.mode == 'motion':
                prompt_path = attempt/'prompt.txt'
                prompt_path.write_text(motion_text(prompt,schedule,segment,tail), encoding='utf-8')
            command = [tela, 'render', '--preset', str(preset), '--ref', str(reference) + ':' + args.ref_size,
                       '--size', args.size, '--frames', str(segment.render_frames), '--seed', str(args.seed),
                       '--window-frames', '0', '--prompt', '@' + str(prompt_path), '-o', str(render)]
            if tail:
                command += ['--ref', str(tail) + ':match']
                if segment.keep_start >= 5:
                    # Supply exactly the pixels at the current guide's timestamps.
                    # Keep the original recording separate even if the source has audio.
                    lead = segment.keep_start
                    anchor = attempt/'motion-anchor.mp4'
                    offset = schedule[segment.index-1].core_count - lead
                    run([ffmpeg,'-nostdin','-v','error','-i',str(cores[-1]),'-an','-vf',
                         f'trim=start_frame={offset},setpts=PTS-STARTPTS',
                         '-c:v','libx264','-crf','12',str(anchor)],attempt/'anchor.log')
                    command += ['--extend', str(anchor)+f':{lead}:no-audio']
                    selection['anchor_frames'] = lead
            if guide:
                command += ['--ref', str(guide) + ':' + args.guide_size]
            if voice and args.mode == 'lip':
                command += ['--ref', str(voice)]
            command += ['--audio', str(voice) if voice else 'none']
            if args.checkpoint:
                command += ['--checkpoint', args.checkpoint]
            if args.video_vae:
                command += ['--video-vae', args.video_vae, '--video-vae-decode', args.video_vae,
                            '--quant', 'vae-video-enc=int8', '--quant', 'vae-video-dec=int8']
            for lora in args.lora:command+=['--lora',lora]
            if args.spectral:command+=['--spectral',args.spectral]
            if args.vram_budget:
                command += ['--vram-budget', args.vram_budget]
            print(f'Rendering segment {segment.index + 1}/{len(schedule)}: {segment.render_frames/FPS:.2f}s including context/padding', flush=True)
            start = time.monotonic()
            log = attempt / 'render.log'
            run(command, log)
            if 'context_window mode=' in log.read_text(encoding='utf-8', errors='replace'):
                raise RuntimeError(f'Native auto-windowing occurred; reduce chunk/context size or raise the budget. See {log}')
            validate_video(render, segment.render_frames, width, height, ffprobe, ffmpeg, attempt / 'render_decode.log')
            trimmed = attempt / 'core.mp4'
            run([ffmpeg, '-nostdin', '-v', 'error', '-y', '-i', str(render), '-an', '-vf',
                 f'trim=start_frame={segment.keep_start}:end_frame={segment.keep_start + segment.core_count},setpts=PTS-STARTPTS',
                 '-c:v', 'libx264', '-crf', '16', '-preset', 'fast', '-pix_fmt', 'yuv420p', str(trimmed)], attempt / 'trim.log')
            validate_video(trimmed, segment.core_count, width, height, ffprobe, ffmpeg, attempt / 'core_decode.log')
            os.replace(trimmed, core)
            state['segments'][key] = {'range': asdict(segment), 'command': command,
                                      'wall_seconds': time.monotonic() - start, 'log': str(log),
                                      'core': str(core), 'fingerprint': fingerprint(core)}
            if tail:
                state['segments'][key]['motion_tail'] = selection
            state['status'] = 'partial'
            atomic_json(state_path, state)
            cores.append(core)
            new_segments += 1
            if args.stop_after and new_segments >= args.stop_after and len(cores) < len(schedule):
                print('Requested stop reached. Continue with identical settings and --resume.', flush=True)
                return
        assemble(cores, audio, work, output, total, width, height, ffmpeg, ffprobe, final_size)
        state['status'] = 'complete'
        state['output'] = fingerprint(output)
        atomic_json(state_path, state)
        print(f'Completed {total} frames ({total/FPS:.3f}s): {output}', flush=True)
    finally:
        if output_lock:
            output_lock.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)


if __name__ == '__main__':
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        main()
    except KeyboardInterrupt:
        print('Stopped; completed segments are saved. Continue with --resume.')
        raise SystemExit(130)
