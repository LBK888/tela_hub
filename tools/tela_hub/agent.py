"""Detached, idempotent job agent. This file also runs standalone over SSH.

Only the child executables load models. RPC reads never import torch or llama_cpp.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import quiet_process as subprocess
import sys
import time
import uuid

TERMINAL = {'succeeded', 'failed', 'cancelled'}


def gpu_capacity():
    """Stable capacity of the render device, independent of other jobs at check time."""
    try:
        row=subprocess.check_output(['nvidia-smi','--id=0','--query-gpu=name,memory.total',
                                     '--format=csv,noheader,nounits'],timeout=5,text=True).strip()
        name,mb=row.rsplit(',',1)
        if mb.strip().isdigit() and int(mb)>0:
            return dict(gpu_total_mib=int(mb))
        # GB10 uses unified memory and NVML reports N/A for framebuffer capacity.
        if 'GB10' in name:
            total=re.search(r'(?m)^MemTotal:\s+(\d+) kB',Path('/proc/meminfo').read_text())
            if total:return dict(unified_total_mib=int(total[1])//1024)
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return {}


def retry_share(operation, *args):
    # A status poll or antivirus can briefly open the destination without FILE_SHARE_DELETE.
    for delay in (.02, .04, .08, .16, .32, .5, .75, 1, None):
        try:
            return operation(*args)
        except OSError as exc:
            if delay is None or getattr(exc, 'winerror', None) not in (5, 32, 33):
                raise
            time.sleep(delay)


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        retry_share(os.replace, temp, path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def read(path, default=None):
    try:
        return json.loads(retry_share(Path(path).read_text,'utf-8'))
    except FileNotFoundError:
        return default


def digest(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def prompt_results(folder, config, partial=False):
    mode = 'swap' if config['kind'] == 'character_prompt' else 'motion'
    stage = folder / 'vlm'
    image_dir = stage / ('ref_char' if mode == 'swap' else 'ref_pics')
    receipt = read(stage / '.vlm-prompts/completed.json', {})
    completed = set(receipt.get('images', [])) if receipt or partial else {i['name'] for i in config['images']}
    results = []
    for item in config['images']:
        if item['name'] not in completed:
            continue
        image = image_dir / item['name']
        desc = image.with_name(image.name + '.description.txt')
        scene = image.with_name(image.name + '.scene.txt')
        description = desc.read_text(encoding='utf-8-sig')
        environment = scene.read_text(encoding='utf-8-sig') if scene.exists() else ''
        if not description.strip() or (mode == 'motion' and not environment.strip()):
            raise ValueError('Incomplete committed prompt for ' + item['name'])
        results.append(dict(id=item['id'], revision=item['revision'], description=description,
                            scene=environment, missing_fields=item.get('missing_fields', [])))
    return results


def alive(pid):
    if not pid:
        return False
    if os.name == 'nt':
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return ctypes.get_last_error() == 5  # Access denied is not evidence of death.
        code = ctypes.c_ulong()
        okay = kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        kernel.CloseHandle(ctypes.c_void_p(handle))
        return bool(okay and code.value == 259)
    try:
        os.kill(int(pid), 0)
        # A dead child can remain a zombie until its parent reaps it.
        stat = Path(f'/proc/{pid}/stat')
        return not (stat.exists() and stat.read_text().split(') ', 1)[1].startswith('Z'))
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def process_stamp(pid):
    if not alive(pid):
        return None
    if os.name != 'nt':
        try:
            return Path('/proc/sys/kernel/random/boot_id').read_text().strip() + ':' + Path(f'/proc/{pid}/stat').read_text().split(') ', 1)[1].split()[19]
        except OSError:
            return None
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    times = [ctypes.c_ulonglong() for _ in range(4)]
    okay = kernel.GetProcessTimes(ctypes.c_void_p(handle), *(ctypes.byref(x) for x in times))
    kernel.CloseHandle(ctypes.c_void_p(handle))
    return str(times[0].value) if okay else None


def owns_process(state, key='pid'):
    pid = state.get(key)
    expected = state.get(key + '_stamp')
    return alive(pid) and (expected is None or expected == process_stamp(pid))


def safe_id(value):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', value):
        raise ValueError('Invalid identifier')
    return value


def blob_name(value):
    if not re.fullmatch(r'[a-f0-9]{64}\.[a-zA-Z0-9]{1,16}', value):
        raise ValueError('Invalid content address')
    return value


def root_path(root):
    return Path(root).expanduser().resolve() / '.hub'


def clean_dead_lock(path, known=None):
    """Reclaim only an unchanged, same-host lock whose owner has exited."""
    path = Path(path)
    try:
        raw = path.read_bytes()
        owner = json.loads(raw)
        if known and owner.get('pid') == known.get('child_pid') and known.get('child_pid_stamp'):
            owner['pid_stamp'] = known['child_pid_stamp']
        if owner.get('host') != socket.gethostname() or owns_process(owner):
            return False
        if path.read_bytes() != raw:
            return False
        path.unlink()
        return True
    except (FileNotFoundError, ValueError, KeyError):
        return False


def detached(command, log):
    options = {'start_new_session': True} if os.name != 'nt' else {
        'creationflags': subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    }
    with open(log, 'ab', buffering=0) as stream:
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stream,
                                stderr=stream, close_fds=True, **options)


class ProcessTree:
    """Windows Job Object terminates only this agent's descendants on agent death."""
    def __init__(self):
        self.handle = None
        self.groups = []
        if os.name == 'nt':
            from ctypes import wintypes as w
            class BASIC(ctypes.Structure):
                _fields_ = [('UserTime', ctypes.c_longlong), ('JobTime', ctypes.c_longlong),
                            ('Flags', w.DWORD), ('Min', ctypes.c_size_t), ('Max', ctypes.c_size_t),
                            ('Active', w.DWORD), ('Affinity', ctypes.c_size_t),
                            ('Priority', w.DWORD), ('Scheduling', w.DWORD)]
            class IO(ctypes.Structure):
                _fields_ = [(n, ctypes.c_ulonglong) for n in ('r', 'w', 'o', 'rb', 'wb', 'ob')]
            class EXTENDED(ctypes.Structure):
                _fields_ = [('Basic', BASIC), ('Io', IO), ('ProcessMemory', ctypes.c_size_t),
                            ('JobMemory', ctypes.c_size_t), ('PeakProcess', ctypes.c_size_t),
                            ('PeakJob', ctypes.c_size_t)]
            self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            self.kernel.CreateJobObjectW.restype = ctypes.c_void_p
            self.handle = self.kernel.CreateJobObjectW(None, None)
            info = EXTENDED()
            info.Basic.Flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not self.kernel.SetInformationJobObject(ctypes.c_void_p(self.handle), 9,
                                                       ctypes.byref(info), ctypes.sizeof(info)):
                raise OSError(ctypes.get_last_error(), 'SetInformationJobObject failed')

    def attach(self, process):
        if os.name != 'nt':
            process._hub_stamp = process_stamp(process.pid)
            self.groups.append(process)
        if self.handle and not self.kernel.AssignProcessToJobObject(
                ctypes.c_void_p(self.handle), ctypes.c_void_p(int(process._handle))):
            process.kill()
            raise OSError(ctypes.get_last_error(), 'AssignProcessToJobObject failed')

    def stop(self, process):
        if os.name == 'nt':
            self.kernel.TerminateJobObject(ctypes.c_void_p(self.handle), 1)
        else:
            if alive(process.pid) and getattr(process, '_hub_stamp', None) != process_stamp(process.pid):
                return  # The group ID was reused after our child was reaped.
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                pass
            except ProcessLookupError:
                pass
            # A group leader can exit before a grandchild. Always terminate the
            # remaining members of this owned group, then reap the leader.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=8)

    def close(self):
        if os.name != 'nt':
            for process in self.groups:
                self.stop(process)
            self.groups.clear()
        if self.handle:
            self.kernel.CloseHandle(ctypes.c_void_p(self.handle))
            self.handle = None


def progress(folder):
    if (folder/'latent-progress.json').exists():return read(folder/'latent-progress.json',{})
    if (folder / 'face-progress.json').exists():
        return read(folder / 'face-progress.json', {})
    if (folder / 'enhance-progress.json').exists():
        return read(folder / 'enhance-progress.json', {})
    state = read(folder / 'output.work' / 'state.json', {})
    total = len(state.get('identity', {}).get('schedule', []))
    done = len(state.get('segments', {}))
    # Native progress is in the per-segment log, separate from long_render stdout.
    logs = sorted((folder / 'output.work').glob('segment_*/attempt_*/render.log'))
    tail = ''
    if logs:
        with logs[-1].open('rb') as stream:
            stream.seek(max(0, logs[-1].stat().st_size - 12000))
            tail = stream.read().decode('utf-8', 'replace')
    return {'done': done, 'total': total, 'native_tail': tail[-8000:]}


def mirror_native(folder, log, cursors, drain=False):
    """Persist full native logs as well as the small live tail shown in the UI."""
    with open(log, 'ab', buffering=0) as destination:
        sources = [folder / 'runner.log'] + sorted((folder / 'output.work').glob('segment_*/attempt_*/render.log'))
        for path in sources:
            if not path.exists():
                continue
            key = str(path.relative_to(folder))
            offset = cursors.get(key, 0)
            with path.open('rb') as stream:
                stream.seek(offset)
                while raw := stream.read(1 << 20):
                    if offset == 0:
                        destination.write(('\n--- ' + key + ' ---\n').encode())
                    destination.write(raw)
                    cursors[key] = stream.tell()
                    offset = stream.tell()
                    if not drain:
                        break


def preserve_uncommitted(folder, log):
    """Preserve a published MP4, then let long_render verify and reassemble cores."""
    output = folder / 'output.mp4'
    state = read(folder / 'output.work/state.json', {})
    if not output.exists() or state.get('status') == 'complete':
        return
    schedule = state.get('identity', {}).get('schedule', [])
    segments = state.get('segments', {})
    if not schedule or any(str(i) not in segments for i in range(len(schedule))):
        raise RuntimeError('Uncommitted output with incomplete segment manifest; preserving files for inspection')
    preserved = folder / ('output.uncommitted.' + uuid.uuid4().hex + '.mp4')
    os.replace(output, preserved)
    with open(log, 'a', encoding='utf-8') as stream:
        stream.write(f'\nPreserved uncommitted output: {preserved}\n'
                     'Resuming with the existing renderer to validate inputs/cores and reassemble.\n')


def comparison(source, output, destination, log, cancel=None, tree=None):
    destination=Path(destination)
    pending=destination.with_name(destination.stem+'.pending'+destination.suffix)
    info = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams',
                                               '-of', 'json', str(output)]))
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    w, h = max(2, (video['width'] // 4) * 2), max(2, (video['height'] // 4) * 2)
    duration=video.get('duration')
    panel = f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,setpts=PTS-STARTPTS'
    command = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-threads', '1', '-i', str(source),
               '-threads', '1', '-i', str(output), '-filter_complex_threads', '1',
               # Retain the last control frame or opening image for the full output duration.
               '-filter_complex', f'[0:v]tpad=stop_mode=clone:stop=-1,{panel}[a];[1:v]{panel}[b];[a][b]hstack=inputs=2:shortest=1[v]',
               '-map', '[v]', '-map', '1:a?', '-c:v', 'libx264', '-threads', '1',
               '-preset', 'veryfast', '-crf', '26', '-c:a', 'aac', '-b:a', '128k',
               # AAC can end a few milliseconds before the final video frame.
               *(['-t',str(duration)] if duration and duration!='N/A' else ['-shortest']),
               '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(pending)]
    with open(log, 'ab') as stream:
        if tree is None:
            subprocess.run(command, stdout=stream, stderr=stream, check=True)
        else:
            child = subprocess.Popen(command, stdout=stream, stderr=stream, stdin=subprocess.DEVNULL,
                                     start_new_session=os.name != 'nt')
            tree.attach(child)
            while child.poll() is None:
                if cancel and cancel.exists():
                    tree.stop(child)
                    child.wait()
                    raise InterruptedError('Cancelled while building comparison')
                time.sleep(.3)
            if child.returncode:
                raise RuntimeError(f'Comparison failed with code {child.returncode}')
    retry_share(os.replace,pending,destination)


def wait_gpu_idle(folder, state):
    """Respect generators launched outside Hub, which may not use its lease."""
    while True:
        if (folder / 'cancel').exists():
            raise InterruptedError('Cancelled while waiting for GPU')
        try:
            text = subprocess.check_output(['nvidia-smi', '--id=0', '--query-gpu=utilization.gpu',
                                            '--format=csv,noheader,nounits'], timeout=10, text=True).strip()
            busy = int(text.splitlines()[0]) > 20
        except (OSError, ValueError, subprocess.SubprocessError):
            busy = False  # Native/VLM hardware checks report unsupported devices.
        if not busy:
            return
        state.update(status='waiting', phase='Waiting for an existing GPU workload', updated=time.time())
        atomic(folder / 'status.json', state)
        time.sleep(3)


def segment_command(config, base, folder, scripts):
    machine=config['machine'];prompt=folder/'prompt.txt'
    command = [machine['python'], str(scripts / 'long_render.py'), config['kind'],
               '--tela', machine['tela'], '--preset', machine['preset'],
               '--ref', str(base / 'blobs' / config['images'][0]['blob']),
               '--input', str(base / 'blobs' / config['source']['blob']),
               '--output', str(folder / 'output.mp4'), '--size', config['size'],
               '--ref-size', config['ref_size'], '--guide-size', config['guide_size'],
               '--chunk-seconds', str(config['chunk_seconds']),
               '--context-seconds', str(config['context_seconds']), '--seed', str(config['seed']),
               '--prompt', str(prompt)]
    if config.get('motion_tail'):
        command+=['--motion-tail']
    checkpoint=(machine.get('model_policy') or {}).get('checkpoint')
    if checkpoint:
        command+=['--checkpoint',checkpoint]
    if machine.get('model_policy') or machine.get('fixed_video_vae'):
        command+=['--video-vae','minimax_h3_video_vae_int8_convrot.safetensors']
    if config.get('final_size') and config['final_size'] != config['size']:
        command += ['--final-size', config['final_size']]
    if (folder / 'output.work/state.json').exists():
        command += ['--resume']
    for lora in config.get('lora',[]):command+=['--lora',lora]
    if config.get('spectral'):command+=['--spectral',config['spectral']]
    if 'vram_budget' in config:command += ['--vram-budget',config['vram_budget']]
    return command


def gb10_load_abort(config, folder, code):
    if config['kind']!='enhance_prompt' or code!=-6 or (folder/'suggestions.json').exists():
        return False
    report=read(folder/'enhance-progress.json',{})
    return report.get('stage')=='gb10_loading' and report.get('done')==0


def worker(base, job):
    folder = base / 'jobs' / safe_id(job)
    # The parent commits our process identity before the worker owns status.json.
    while (folder / 'launch.lock').exists():
        clean_dead_lock(folder / 'launch.lock')
        time.sleep(.05)
    config = read(folder / 'config.json')
    state = read(folder / 'status.json', {})
    state.update(status='waiting', pid=os.getpid(), pid_stamp=process_stamp(os.getpid()), updated=time.time(), error=None)
    atomic(folder / 'status.json', state)
    log = folder / 'run.log'
    gpu_lock = Path.home() / '.cache' / 'tela' / 'batch-gpu0.lock'
    descriptor = None
    tree = ProcessTree()
    run_start=None;elapsed_before=float(state.get('elapsed_seconds',0))
    try:
        machine = config['machine']
        # Own GPU lease for render. VLM writer owns that same lease itself.
        if config['kind'] in ('motion', 'swap', 'lip', 'enhance_prompt') or config.get('adapter') in ('native','maintenance'):
            gpu_lock.parent.mkdir(parents=True, exist_ok=True)
            while descriptor is None:
                if (folder / 'cancel').exists():
                    raise InterruptedError('Cancelled while waiting for GPU')
                try:
                    descriptor = os.open(gpu_lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    os.write(descriptor, json.dumps({'host': socket.gethostname(), 'pid': os.getpid(),
                                                    'pid_stamp': process_stamp(os.getpid())}).encode())
                    os.close(descriptor)
                except FileExistsError:
                    clean_dead_lock(gpu_lock)
                    time.sleep(2)
            if machine.get('wait_for_gpu', True):
                wait_gpu_idle(folder, state)
        env = os.environ.copy()
        env.update(machine.get('env', {}))
        if __package__:from .model_store import model_env
        else:from model_store import model_env
        env.update(model_env(machine))
        env['PYTHONUTF8'] = '1'
        env['PYTHONUNBUFFERED'] = '1'
        scripts = Path(__file__).resolve().parent
        if config.get('adapter') == 'maintenance':
            command=[machine['python'],str(scripts/'maintenance.py'),str(folder/'config.json'),str(folder)]
        elif config.get('adapter') == 'native':
            import native_job
            (folder/'prompt.txt').write_text(config.get('prompt',''),encoding='utf-8')
            output=folder/('output.'+config['output_ext'])
            committed=read(folder/'native-state.json',{})
            retained=folder/'output.safetensors'
            if config.get('options',{}).get('keep_latent') and committed.get('sha256') and (
                    not retained.is_file() or digest(retained)!=committed.get('latent_sha256')):
                raise ValueError('Committed latent is missing or changed. Recover the original before retrying.')
            if committed.get('sha256') and output.exists() and digest(output)==committed['sha256']:
                command=[machine['python'],'-c','print("Reusing committed native artifact")']
                native_pending=None
            else:
                command=[machine['python'],str(scripts/'native_job.py'),str(folder/'config.json'),str(base),str(folder)]
                native_pending=None
        elif config['kind']=='enhance_prompt':
            command=[machine['vlm_python'], str(scripts/'enhance_worker.py'), str(folder), str(base/'blobs')]
        elif config['kind'].endswith('_prompt'):
            mode = 'swap' if config['kind'] == 'character_prompt' else 'motion'
            stage = folder / 'vlm'
            image_dir = stage / ('ref_char' if mode == 'swap' else 'ref_pics')
            image_dir.mkdir(parents=True, exist_ok=True)
            for item in config['images']:
                path = image_dir / item['name']
                if not path.exists():
                    shutil.copy2(base / 'blobs' / item['blob'], path)
                if config.get('missing_only'):
                    for field, suffix in (('description', '.description.txt'), ('scene', '.scene.txt')):
                        sidecar = path.with_name(path.name + suffix)
                        if item.get(field, '').strip() and not sidecar.exists():
                            sidecar.write_text(item[field], encoding='utf-8')
            for lock in stage.rglob('*.lock'):
                clean_dead_lock(lock, state)
            # Do not acquire the lease here: the VLM writer owns it itself.
            while not config.get('cpu') and gpu_lock.exists():
                if (folder / 'cancel').exists():
                    raise InterruptedError('Cancelled while waiting for GPU')
                clean_dead_lock(gpu_lock)
                time.sleep(2)
            if not config.get('cpu') and machine.get('wait_for_gpu', True):
                wait_gpu_idle(folder, state)
            command = [machine['vlm_python'], str(scripts / 'vlm_prompts.py'), mode,
                       '--root', str(stage), '--job-config', str(folder/'config.json')]
            if config.get('cpu'):
                command += ['--cpu']
        else:
            work = folder / 'output.work'
            for lock in (work / '.lock', folder / 'output.mp4.tela.lock'):
                if lock.exists() and not clean_dead_lock(lock, state):
                    raise RuntimeError(f'Previous runner still owns {lock}')
            preserve_uncommitted(folder, log)
            prompt = folder / 'prompt.txt'
            prompt.write_text(config['prompt'], encoding='utf-8')
            command = segment_command(config,base,folder,scripts)
        with open(log, 'ab', buffering=0) as stream:
            stream.write(('\n' + json.dumps(command, ensure_ascii=False) + '\n').encode('utf-8'))
        # Keep child stdout separate. Multiple Windows append handles must not
        # race while mirroring the native log into the durable aggregate.
        with open(folder / 'runner.log', 'ab', buffering=0) as stream:
            run_start=time.monotonic();state['execution_started']=time.time()
            for attempt in range(2):
                if attempt:
                    stream.write(b'GB10 aborted during CUDA/model load (SIGABRT). Retrying once with a smaller context.\n')
                    for _ in range(15):
                        if (folder/'cancel').exists():
                            raise InterruptedError('Cancelled before GB10 retry')
                        time.sleep(1)
                    env['TELA_HUB_GB10_RETRY']='1'
                    wait_gpu_idle(folder,state)
                child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stream, stderr=stream,
                                         env=env, start_new_session=os.name != 'nt')
                tree.attach(child)
                state.update(status='running', child_pid=child.pid, child_pid_stamp=process_stamp(child.pid))
                while child.poll() is None:
                    if (folder / 'cancel').exists() and not config.get('comfy'):
                        tree.stop(child)
                        child.wait()
                        raise InterruptedError('Cancelled by user')
                    mirror_native(folder, log, state.setdefault('native_cursors', {}))
                    state.update(updated=time.time(), progress=progress(folder))
                    state['elapsed_seconds']=elapsed_before+time.monotonic()-run_start
                    atomic(folder / 'status.json', state)
                    time.sleep(2)
                if not gb10_load_abort(config,folder,child.returncode):
                    break
                if attempt:
                    raise RuntimeError('GB10 CUDA/model loading aborted twice. Check unified memory and runner.log')
            if config.get('comfy') and (folder/'cancel').exists():
                raise InterruptedError('Cancelled without interrupting other ComfyUI users')
            if child.returncode:
                if config['kind'] in ('motion_prompt', 'character_prompt'):
                    results = prompt_results(folder, config, partial=True)
                    atomic(folder / 'prompts.json', results)
                    report = read(folder / 'vlm/.vlm-prompts/progress.json', {})
                    if report.get('errors'):
                        raise RuntimeError(f"{len(report['errors'])}/{report['total']} images failed; "
                            f"{len(results)} ready. Last error: {report['errors'][-1]['error']}; see runner.log")
                raise RuntimeError(f'Process exited with code {child.returncode}; see run.log')
        mirror_native(folder, log, state.setdefault('native_cursors', {}))
        if config.get('adapter') == 'native':
            if native_pending is not None:
                output=native_job.finish(config,folder,native_pending)
                atomic(folder/'native-state.json',{'sha256':digest(output),'bytes':output.stat().st_size})
            committed=read(folder/'native-state.json',{})
            output=folder/('output.'+config['output_ext'])
            if not committed.get('sha256') or not output.is_file() or digest(output)!=committed['sha256']:
                raise RuntimeError('Native renderer did not commit a verified output')
        elif config.get('adapter') != 'maintenance' and not config['kind'].endswith('_prompt'):
            rendered = read(folder / 'output.work/state.json', {})
            if rendered.get('status') != 'complete' or not (folder / 'output.mp4').is_file():
                raise RuntimeError('Renderer exited without a committed complete output; resume required')
        # Publish only the validated, committed main output. A cancelled comparison
        # must not discard the complete video, and pending files are never artifacts.
        state['files'] = {name: {'bytes':(folder/name).stat().st_size,'sha256':digest(folder/name)}
                          for name in ('output.mp4','output.png','output.wav','output.safetensors')
                          if (folder/name).is_file()}
        atomic(folder/'status.json',state)
        if config['kind']=='enhance_prompt':
            if len(read(folder/'suggestions.json',[])) != len(config['items']):
                raise RuntimeError('Incomplete VLM proposals')
        elif config['kind'].endswith('_prompt'):
            results = prompt_results(folder, config)
            if len(results) != len(config['images']):
                raise RuntimeError('Incomplete VLM prompt receipt')
            atomic(folder / 'prompts.json', results)
        elif config['kind'] in ('motion', 'swap') or (config.get('adapter')=='native' and config.get('source') and not config['source']['blob'].lower().endswith('.safetensors') and config['output_ext']=='mp4'):
            state.update(status='comparing', updated=time.time())
            atomic(folder / 'status.json', state)
            comparison(base / 'blobs' / config['source']['blob'], folder / 'output.mp4',
                       folder / 'comparison.mp4', log, folder / 'cancel', tree)
        if (folder / 'cancel').exists():
            raise InterruptedError('Cancelled by user')
        files = {name: {'bytes': (folder / name).stat().st_size, 'sha256': digest(folder / name)}
                 for name in ('output.mp4','output.png','output.safetensors','output.wav','comparison.mp4','mask.mp4') if (folder / name).is_file()}
        state.update(status='succeeded', files=files, updated=time.time(), progress=progress(folder))
    except InterruptedError as exc:
        state.update(status='cancelled', error=str(exc), updated=time.time())
    except BaseException as exc:
        import traceback
        with open(log, 'a', encoding='utf-8') as stream:
            traceback.print_exc(file=stream)
        state.update(status='failed', error=str(exc), updated=time.time())
    finally:
        if run_start is not None:state['elapsed_seconds']=round(elapsed_before+time.monotonic()-run_start,3)
        tree.close()
        mirror_native(folder, log, state.setdefault('native_cursors', {}), drain=True)
        if descriptor is not None:
            owner = read(gpu_lock, {})
            if owner.get('pid') == os.getpid():
                gpu_lock.unlink(missing_ok=True)
        atomic(folder / 'status.json', state)


def committed_files(folder, status):
    files=dict(status.get('files',{}))
    config=read(folder/'config.json',{})
    if config.get('adapter')=='native':
        receipt=read(folder/'native-state.json',{})
        name='output.'+config.get('output_ext','mp4')
        if name not in ('output.mp4','output.png','output.wav','output.safetensors'):
            raise ValueError('Invalid committed output name')
        path=folder/name
        if name not in files and receipt.get('sha256') and path.is_file() and digest(path)==receipt['sha256']:
            files[name]={'bytes':path.stat().st_size,'sha256':receipt['sha256']}
        latent=folder/'output.safetensors'
        if 'latent_sha256' in receipt and 'output.safetensors' not in files and latent.is_file() and digest(latent)==receipt['latent_sha256']:
            files['output.safetensors']={'bytes':latent.stat().st_size,'sha256':receipt['latent_sha256']}
    elif config.get('kind') in ('motion','swap','lip'):
        rendered=read(folder/'output.work/state.json',{})
        path=folder/'output.mp4'
        receipt=rendered.get('output',{})
        if ('output.mp4' not in files and rendered.get('status')=='complete' and receipt.get('sha256')
                and path.is_file() and path.stat().st_size==receipt.get('size') and digest(path)==receipt['sha256']):
            files['output.mp4']={'bytes':path.stat().st_size,'sha256':receipt['sha256']}
    return files


def linked(path):
    # Python 3.11 has no Path.is_junction(). The reparse bit also covers Windows
    # directory junctions so cleanup never follows an edited workspace boundary.
    try:
        return path.is_symlink() or bool(getattr(path.lstat(),'st_file_attributes',0) & 0x400)
    except FileNotFoundError:
        return False


def legacy_elapsed(status):
    if not status or status.get('status') not in TERMINAL:return None
    if status.get('elapsed_seconds') is not None:return status['elapsed_seconds']
    stamp=str(status.get('child_pid_stamp',''));started=None
    if os.name=='nt' and stamp.isdigit():started=int(stamp)/10_000_000-11644473600
    elif os.name!='nt' and ':' in stamp:
        boot,ticks=stamp.rsplit(':',1)
        if boot==Path('/proc/sys/kernel/random/boot_id').read_text().strip() and ticks.isdigit():
            boot_time=next(int(line.split()[1]) for line in Path('/proc/stat').read_text().splitlines() if line.startswith('btime '))
            started=boot_time+int(ticks)/os.sysconf('SC_CLK_TCK')
    return max(0,status['updated']-started) if started is not None else None


def rpc(base, request):
    action = request['action']
    if action=='profile_models':
        if __package__:from .model_store import profile_models
        else:from model_store import profile_models
        return profile_models(request['machine'])
    if action=='lora_models':
        if __package__:from .model_store import lora_models
        else:from model_store import lora_models
        return lora_models(request['machine'])
    if action=='h3_models':
        if __package__:
            from .model_store import h3_models
        else:
            from model_store import h3_models
        return h3_models(request['machine'])
    if action=='comfy_check':
        if __package__:
            from . import comfy_job
        else:
            import comfy_job
        nodes=comfy_job.request(request['port'],'/object_info')
        comfy_job.resolve_nodes(request['graph'],nodes)
        return dict(ok=True,nodes=len(request['graph']))
    if action == 'timings':
        return {key:legacy_elapsed(read(base/'jobs'/safe_id(key)/'status.json')) for key in request['ids']}
    if action=='prune_releases':
        if __package__:from .maintenance import prune_releases
        else:from maintenance import prune_releases
        return prune_releases(request['active'],request['previous'],request['protected'])
    if action == 'maintenance_prepare':
        import maintenance
        return maintenance.prepare(request['kind'],request['machine'],request.get('options',{}),request.get('hub_home'))
    if action == 'doctor':
        machine = request['machine']
        checks = {}
        commands = {'tela': [machine['tela'], '--version'], 'ffmpeg': ['ffmpeg', '-version'],
                    'ffprobe': ['ffprobe', '-version'], 'python': [machine['python'], '--version']}
        enabled=machine.get('vlm_enabled',True)
        muse_files = {}
        if enabled:
            if __package__:from .motion_muse import profile
            else:from motion_muse import profile
            try:
                muse_files = profile(machine)
                for key, entry in muse_files.items():
                    checks['vlm_' + ('mmproj' if key=='projector' else key)] = dict(ok=True,detail=entry['path'])
            except (ValueError,OSError) as exc:
                checks['vlm_model']=dict(ok=False,detail=str(exc))
            commands['vlm_python']=[machine.get('vlm_python') or machine['python'],'-c',
                'import psutil; from PIL import Image,ImageOps; print("Muse-Glimmer-1.5")']
        for name, command in commands.items():
            try:
                result = subprocess.run(command, capture_output=True, timeout=25, text=True,
                                        encoding='utf-8', errors='replace', env=dict(os.environ, **machine.get('env', {})))
                checks[name] = {'ok': result.returncode == 0, 'detail': ((result.stdout or result.stderr)[:1500] if name!='vlm_python' else
                                     (result.stdout.splitlines()[-1] if result.returncode==0 and result.stdout else result.stderr[-1500:]))}
            except (OSError, subprocess.TimeoutExpired) as exc:
                checks[name] = {'ok': False, 'detail': str(exc)}
        checks['preset'] = {'ok': Path(machine['preset']).is_file(), 'detail': machine['preset']}
        if machine.get('comfy_root'):checks['comfy_root'] = {'ok': Path(machine['comfy_root']).is_dir(), 'detail': machine['comfy_root']}
        try:
            gpu = subprocess.check_output(['nvidia-smi', '--query-gpu=name,memory.free,utilization.gpu',
                                          '--format=csv,noheader'], timeout=10, text=True).strip()
        except (OSError, subprocess.SubprocessError):
            gpu = 'unavailable'
        ready = bool(muse_files and machine.get('vlm_python')) and all(checks[k]['ok'] for k in ('vlm_python','ffmpeg','ffprobe'))
        return {'ok': all(checks[k]['ok'] for k in ('tela','python','ffmpeg','ffprobe','preset')),
                'muse_ready':ready, 'vlm_ready':ready, 'magic_ready':ready, 'muse_files':muse_files,
                'checks': checks,
                'host': socket.gethostname(), 'gpu': gpu, 'agent': 1, **gpu_capacity()}
    if action == 'have':
        result = {}
        for name in request['blobs']:
            path = base / 'blobs' / blob_name(name)
            result[name] = path.is_file() and digest(path) == name.split('.')[0]
        return result
    folder = base / 'jobs' / safe_id(request['id'])
    status_path = folder / 'status.json'
    status = read(status_path)
    native_owner=read(folder/'native-child.json',{})
    if action == 'launch':
        if (base/'cleaned'/safe_id(request['id'])).exists():
            raise ValueError('Job workspace was cleared; create a new job instead')
        folder.mkdir(parents=True, exist_ok=True)
        config = request['config']
        key = hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        launch_lock = folder / 'launch.lock'
        try:
            fd = os.open(launch_lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(fd, json.dumps({'pid': os.getpid(), 'pid_stamp': process_stamp(os.getpid()),
                                     'host': socket.gethostname()}).encode())
            os.close(fd)
        except FileExistsError:
            clean_dead_lock(launch_lock)
            return {'status': 'starting', 'key': key}
        try:
            # Re-read under the lock: two RPCs may have observed the same stale
            # snapshot before either acquired it.
            existing = read(folder / 'config.json')
            status = read(status_path)
            if existing is not None and existing != config:
                raise ValueError('Job configuration is immutable after dispatch')
            if status and status.get('key') != key:
                raise ValueError('Job key mismatch')
            if status and not owns_process(status) and (owns_process(status, 'child_pid') or owns_process(read(folder/'native-child.json',{}))):
                status.update(status='orphaned', error='Agent exited while child is alive; retaining machine slot')
                atomic(status_path, status)
                return status
            if status and (status['status'] in TERMINAL or owns_process(status) or
                           (status['status'] == 'starting' and time.time() - status.get('updated', 0) < 15)):
                return status
            atomic(folder / 'config.json', config)
            (folder / 'cancel').unlink(missing_ok=True)
            status = {'status': 'starting', 'key': key, 'updated': time.time()}
            atomic(status_path, status)
            child = detached([sys.executable, str(Path(__file__).resolve()), '--base', str(base),
                              '--worker', request['id']], folder / 'agent.log')
            initial = read(status_path, {})
            if initial.get('status') == 'starting':
                initial.update(pid=child.pid, pid_stamp=process_stamp(child.pid))
                atomic(status_path, initial)
            return dict(status, pid=child.pid)
        finally:
            launch_lock.unlink(missing_ok=True)
    if action == 'snapshot':
        if not status:
            return {'status': 'missing'}
        timing=legacy_elapsed(status)
        if timing is not None and 'elapsed_seconds' not in status:status=dict(status,elapsed_seconds=timing)
        if not owns_process(status) and not owns_process(status,'child_pid') and owns_process(native_owner):
            status=dict(status,status='orphaned',error='Native process is alive; retaining machine slot')
        elif status['status'] not in TERMINAL and not owns_process(status):
            # Do not restart under an orphan native process after an agent-only crash.
            if owns_process(status, 'child_pid'):
                status = dict(status, status='orphaned', error='Agent exited while child is alive; retaining machine slot')
            elif time.time() - status.get('updated', 0) > 15:
                status = dict(status, status='interrupted')
        log = folder / 'run.log'
        offset = max(0, int(request.get('offset', 0)))
        payload = b''
        if log.exists():
            with log.open('rb') as stream:
                stream.seek(offset)
                payload = stream.read(min(1 << 20, max(1, int(request.get('log_limit', 65536)))))
        status = dict(status, log=base64.b64encode(payload).decode(), offset=offset + len(payload),
                      log_bytes=log.stat().st_size if log.exists() else 0)
        if status['status'] in TERMINAL and (folder/'suggestions.json').exists():
            status['suggestions']=read(folder/'suggestions.json')
        if (folder / 'prompts.json').exists():
            status['prompts'] = read(folder / 'prompts.json')
        if status['status']=='succeeded' and (folder / 'activation.json').exists():
            try:status['activation'] = read(folder / 'activation.json')
            except (OSError,ValueError):status.update(status='failed',error='Invalid activation receipt; inspect the maintenance log')
        status['files'] = committed_files(folder,status) if status['status'] in TERMINAL else {}
        return status
    if action == 'cleanup':
        # Cleanup is a management operation, not launch/retry. Check live ownership
        # even for a terminal status (the worker may still be exiting).
        jobs=(base/'jobs').resolve()
        if linked(base/'jobs') or linked(folder) or folder.resolve().parent!=jobs:
            raise ValueError('Unsafe job directory')
        if status and status['status'] not in TERMINAL:
            raise ValueError('Cannot clean an active job')
        if owns_process(status or {}) or owns_process(status or {},'child_pid') or owns_process(native_owner):
            raise ValueError('Job processes are still alive')
        if (folder/'launch.lock').exists() and not clean_dead_lock(folder/'launch.lock'):
            raise ValueError('Job launch is still active')
        expected=request.get('files',{})
        for name,meta in committed_files(folder,status or {}).items():
            if expected.get(name)!=meta:raise ValueError('Archive manifest does not match remote artifacts')
        for name in ('output.mp4','output.png','output.wav','output.safetensors','comparison.mp4','mask.mp4'):
            path=folder/name
            if path.is_file() and (name not in expected or digest(path)!=expected[name]['sha256']):
                raise ValueError('Unarchived output file; cleanup refused: '+name)
        atomic(base/'cleaned'/safe_id(request['id']),{'files':expected,'cleared':time.time()})
        if folder.exists():
            # Reject links/junctions rather than follow a user-modified workspace.
            for path in folder.rglob('*'):
                if linked(path) or not path.resolve().is_relative_to(folder.resolve()):
                    raise ValueError('Job workspace contains a link; cleanup refused')
            shutil.rmtree(folder)
        return {'cleaned':True}
    if action == 'cancel':
        if not status:
            return {'status': 'cancelled'}
        (folder / 'cancel').touch()
        if not owns_process(status) and not owns_process(status,'child_pid') and owns_process(native_owner) and os.name!='nt':
            if os.getpgid(native_owner['pid'])!=status.get('child_pid'):raise ValueError('Native process group changed; manual recovery is required')
            os.killpg(status['child_pid'],signal.SIGTERM)
            for _ in range(40):
                if not owns_process(native_owner):break
                time.sleep(.1)
            if owns_process(native_owner):os.killpg(status['child_pid'],signal.SIGKILL)
        if not owns_process(status) and owns_process(status, 'child_pid') and os.name != 'nt':
            # A verified child from our own attempt can survive an agent-only
            # Linux crash. It was launched as the process-group leader.
            os.killpg(status['child_pid'], signal.SIGTERM)
            for _ in range(40):
                if not owns_process(status, 'child_pid'):
                    break
                time.sleep(.1)
            if owns_process(status, 'child_pid'):
                os.killpg(status['child_pid'], signal.SIGKILL)
        if not owns_process(status) and not owns_process(status, 'child_pid') and not owns_process(native_owner):
            status.update(status='cancelled', updated=time.time())
            atomic(status_path, status)
        return {'status': 'cancelling'}
    if action == 'retry':
        if owns_process(native_owner):raise ValueError('Native process is still alive; cancel or recover it before retrying')
        if status and status['status'] in ('failed', 'cancelled'):
            status.update(status='interrupted', pid=None, child_pid=None)
            atomic(status_path, status)
        return status
    raise ValueError(f'Unknown action: {action}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root')
    parser.add_argument('--base')
    parser.add_argument('--worker')
    parser.add_argument('--put')
    parser.add_argument('--get', nargs=2)
    args = parser.parse_args()
    base = Path(args.base) if args.base else root_path(args.root)
    base.mkdir(parents=True, exist_ok=True)
    if args.worker:
        worker(base, args.worker)
        return
    if args.put:
        target = base / 'blobs' / blob_name(args.put)
        target.parent.mkdir(exist_ok=True)
        temporary = target.with_name(target.name + '.' + uuid.uuid4().hex + '.upload')
        try:
            with temporary.open('wb') as stream:
                shutil.copyfileobj(sys.stdin.buffer, stream, 1 << 20)
            if digest(temporary) != args.put.split('.')[0]:
                raise ValueError('Upload checksum mismatch')
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        print('{}')
        return
    if args.get:
        job, name = args.get
        if name not in ('output.mp4','output.png','output.safetensors','output.wav','comparison.mp4','mask.mp4'):
            raise ValueError('Invalid result filename')
        with (base / 'jobs' / safe_id(job) / name).open('rb') as stream:
            shutil.copyfileobj(stream, sys.stdout.buffer, 1 << 20)
        return
    try:
        result = rpc(base, json.load(sys.stdin))
        print(json.dumps({'result': result}, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()
