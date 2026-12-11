"""Inspect and atomically install the pinned models used by Hub recipes."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import struct
import time
import urllib.request
import uuid

import quiet_process as subprocess
try:
    from .model_catalog import MODELS
except ImportError:
    from model_catalog import MODELS


def model_root(machine):
    configured = machine.get('env', {}).get('TELA_MODELS', '').split(os.pathsep)[0]
    home = Path(machine.get('engine_home') or (Path(machine['root']).parent / 'tela-engine'))
    return Path(configured or home / '.local/models').expanduser().resolve()


def blackwell():
    try:
        value = subprocess.check_output(['nvidia-smi', '--id=0', '--query-gpu=compute_cap',
                                         '--format=csv,noheader'], text=True, timeout=10)
        return float(value.strip().splitlines()[0]) >= 12
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def specifications(machine, ids=None):
    quant = 'nvfp4' if blackwell() else 'int4'
    selected = ids or [key for key in MODELS if not key.endswith(('_nvfp4', '_int4','_int8'))]
    if not ids and machine.get('model_policy'):
        selected=[x for x in selected if x not in ('fl2va','ref2va_base','pi_base','image','video_vae_decode','image_vae')]
    elif not ids:selected=[x for x in selected if x!='sulphur']
    result = []
    for key in dict.fromkeys(selected):
        if key not in MODELS:
            raise ValueError('Unknown model: ' + key)
        entry = dict(MODELS[key])
        if key=='video_vae' and machine.get('model_policy'):entry=dict(MODELS['video_vae_decode'])
        if entry.get('variant'):
            entry.update(MODELS[entry['variant'][quant]])
        entry['id'] = key
        result.append(entry)
    return result


def valid_header(path):
    try:
        with path.open('rb') as stream:
            length = struct.unpack('<Q', stream.read(8))[0]
            if not 2 <= length <= 64 << 20:
                return False
            data = json.loads(stream.read(length))
            tensors=[v for k,v in data.items() if k!='__metadata__']
            payload=path.stat().st_size-8-length
            return bool(tensors) and all(0<=v['data_offsets'][0]<=v['data_offsets'][1]<=payload for v in tensors)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, struct.error):
        return False


def source_file(machine, entry):
    root = Path(machine.get('comfy_root', '')) / 'models'
    if root.is_dir():
        return next((p.resolve() for p in root.rglob(entry['name']) if p.is_file()), None)
    return None


def inspect(machine, ids=None):
    root = model_root(machine)
    disk_root = root
    while not disk_root.exists():
        if disk_root.parent==disk_root:raise ValueError('Model storage drive is unavailable: '+str(root))
        disk_root = disk_root.parent
    items = []
    for entry in specifications(machine, ids):
        target = root / entry['category'] / entry['name']
        item = dict(entry, target=str(target))
        if target.is_file():
            item['status'] = 'installed' if valid_header(target) and (
                not entry.get('bytes') or target.stat().st_size == entry['bytes']) else 'conflict'
            item['bytes'] = target.stat().st_size
        else:
            source = source_file(machine, entry)
            if source:
                item.update(status='copy', source=str(source), bytes=source.stat().st_size,
                            source_mtime=source.stat().st_mtime_ns)
            else:
                item['status'] = 'download' if entry.get('repo') else 'missing'
        items.append(item)
    pending={x['target']:x for x in items if x['status'] in ('copy','download')}
    needed = sum(x.get('bytes', 0) for x in pending.values())
    free = shutil.disk_usage(disk_root).free
    return dict(root=str(root), items=items, required_bytes=needed, free_bytes=free,
                ok=not any(x['status'] in ('missing', 'conflict') for x in items)
                   and free >= needed + (512 << 20))


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def atomic_json(path, value):
    pending = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(pending, path)


@contextmanager
def model_lease(path):
    # OS locks are released even when the worker is killed or the machine reboots.
    with path.open('a+b') as stream:
        if path.stat().st_size==0:stream.write(b'0');stream.flush()
        stream.seek(0)
        deadline=time.monotonic()+3
        while True:
            try:
                stream.seek(0)
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError:
                # Windows can release byte locks shortly after process termination.
                if time.monotonic()>=deadline:raise RuntimeError('Another installer owns '+str(path)) from None
                time.sleep(.05)
        try:yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def publish(item):
    target=Path(item['target']);target.parent.mkdir(parents=True,exist_ok=True)
    with model_lease(target.with_name(target.name+'.hub-install.lock')):
        return _publish(item)


def _publish(item):
    target = Path(item['target'])
    target.parent.mkdir(parents=True, exist_ok=True)
    receipt = target.with_name(target.name + '.hub-model.json')
    if target.exists():
        if not valid_header(target) or (item.get('bytes') and target.stat().st_size != item['bytes']):
            raise ValueError('Preserving conflicting model: ' + str(target))
        if receipt.is_file():
            data = json.loads(receipt.read_text())
            stat = target.stat()
            if data.get('bytes') == stat.st_size and data.get('mtime_ns') == stat.st_mtime_ns and (not item.get('sha256') or data.get('sha256')==item['sha256']):
                print('Already verified:', target.name, flush=True)
                return target
        actual = sha256(target)
        if item.get('sha256') and actual != item['sha256']:
            raise ValueError('Preserving model with a different checksum: ' + str(target))
    else:
        pending = target.with_name(target.name + '.partial')
        if pending.is_file() and item.get('bytes') and pending.stat().st_size>=item['bytes']:
            actual=sha256(pending)
            expected=item.get('sha256') or (sha256(Path(item['source'])) if item.get('source') else None)
            if pending.stat().st_size==item['bytes'] and valid_header(pending) and expected==actual:
                os.replace(pending,target)
                stat=target.stat()
                atomic_json(receipt,dict(sha256=actual,bytes=stat.st_size,mtime_ns=stat.st_mtime_ns))
                print('Recovered completed download:',target.name,flush=True)
                return target
            os.replace(pending,pending.with_name(pending.name+'.invalid-'+str(time.time_ns())))
        start = pending.stat().st_size if pending.is_file() else 0
        if item['status'] == 'copy':
            source = Path(item['source'])
            before = source.stat()
            if before.st_size != item['bytes'] or before.st_mtime_ns != item['source_mtime']:
                raise ValueError('Source model changed since inspection: ' + str(source))
            reader = source.open('rb')
            reader.seek(start)
        elif item.get('repo'):
            url = 'https://huggingface.co/' + item['repo'] + '/resolve/' + item['revision'] + '/' + item['file']
            headers = {'User-Agent': 'Tela-Hub/0.2'}
            if start:
                headers['Range'] = 'bytes=' + str(start) + '-'
            reader = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90)
            if start and reader.status != 206:
                start = 0
        else:
            raise ValueError('Model is unavailable: ' + item['name'])
        progress = start
        announced = start
        print('Installing:', target.name, 'bytes=' + str(item.get('bytes', 0)), flush=True)
        with reader, pending.open('ab' if start else 'wb') as output:
            while chunk := reader.read(4 << 20):
                output.write(chunk)
                progress += len(chunk)
                if progress - announced >= 128 << 20:
                    print(target.name, str(progress) + '/' + str(item.get('bytes', '?')), flush=True)
                    announced = progress
        if item.get('bytes') and pending.stat().st_size != item['bytes']:
            raise ValueError('Incomplete model; partial download retained: ' + target.name)
        if not valid_header(pending):
            raise ValueError('Invalid model header: ' + target.name)
        actual = sha256(pending)
        expected = item.get('sha256') or (sha256(Path(item['source'])) if item.get('source') else None)
        if expected and actual != expected:
            raise ValueError('Model checksum mismatch; partial file retained: ' + target.name)
        os.replace(pending, target)
    stat = target.stat()
    atomic_json(receipt, dict(sha256=actual, bytes=stat.st_size, mtime_ns=stat.st_mtime_ns))
    print('Verified:', target.name, flush=True)
    return target


def profiles(machine):
    root = model_root(machine)
    entries = {x['id']: x for x in specifications(machine,list(MODELS))}
    path = lambda key: str(root / entries[key]['category'] / entries[key]['name'])
    result = dict(machine.get('model_profiles', {}))
    for name, keys in {'image': ('image',), 'fl2va': ('fl2va',), 'viggle_swap': ('viggle_swap',),
                       'viggle_edit': ('viggle_edit',), 'pi': ('pi_base', 'pi_dwd'),
                       'anyflow': ('ref2va_base', 'anyflow_ref')}.items():
        if all(Path(path(key)).is_file() for key in keys):
            settings = dict(result.get(name, {}))
            if name=='pi' and settings.get('checkpoint') in (path('fl2va'),str(root/'diffusion_models/minimax-h3-fl2va-int4.safetensors')):
                settings['checkpoint']=path('pi_base')
            settings.setdefault('checkpoint', path(keys[0]))
            if name == 'pi':
                settings.setdefault('dwd_adapter', path('pi_dwd'))
            if name == 'anyflow':
                settings.setdefault('lora', [path('anyflow_ref') + ':1:branch'])
            result[name] = settings
    if machine.get('model_policy'):
        policy=machine['model_policy'];checkpoint=policy.get('checkpoint',MODELS['sulphur']['name'])
        for name in ('image','fl2va','pi','anyflow'):
            settings=dict(result.get(name,{}));settings['checkpoint']=checkpoint
            settings['video_vae']=policy.get('video_vae',MODELS['video_vae_decode']['name']);settings['video_vae_decode']=settings['video_vae']
            if name in ('image','fl2va'):settings.update(steps=8,cfg=1,sampler='euler',shift='12/3',lora=['none'])
            result[name]=settings
    return result


def install(machine, ids=None, plan=None):
    report = inspect(machine, ids)
    if not report['ok']:
        raise ValueError('Model inspection failed: ' + json.dumps(report, ensure_ascii=False))
    if plan:
        frozen = {x['id']: x for x in plan['items']}
        for item in report['items']:
            old = frozen.get(item['id'], {})
            if any(item.get(k) != old.get(k) for k in ('name', 'revision', 'sha256', 'target','bytes')):
                raise ValueError('Model plan changed; inspect again: ' + item['id'])
            if old.get('status')=='installed' and item['status']!='installed':raise ValueError('Installed model disappeared; inspect again: '+item['id'])
            if 'copy' in (old.get('status'),item['status']) and any(item.get(k)!=old.get(k) for k in ('source','source_mtime')):
                raise ValueError('Local model source changed; inspect again: '+item['id'])
    unique={x['target']:x for x in report['items']}
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(publish, unique.values()))
    return {'model_profiles': profiles(machine), 'models_root': report['root'],
            'env':dict(machine.get('env',{}),TELA_MODELS=machine.get('env',{}).get('TELA_MODELS') or report['root']),
            'models_installed': [x['id'] for x in report['items']]}
