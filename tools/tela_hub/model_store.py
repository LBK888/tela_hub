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
import urllib.error
import urllib.request
import uuid

import quiet_process as subprocess
try:
    from .model_catalog import MODELS
except ImportError:
    from model_catalog import MODELS


def model_root(machine):
    configured = machine.get('env', {}).get('TELA_MODELS', '').split(os.pathsep)[0]
    home = Path(machine.get('engine_home') or (Path(machine.get('root') or Path.home()/'tela-works').parent / 'tela-engine'))
    return Path(configured or home / '.local/models').expanduser().resolve()


def model_roots(machine):
    roots = [model_root(machine)]
    if machine.get('comfy_root'):
        fallback = (Path(machine['comfy_root']).expanduser() / 'models').resolve()
        if fallback not in roots:
            roots.append(fallback)
    return roots


def model_env(machine):
    roots = model_roots(machine)
    return dict(TELA_MODELS=str(roots[0]), COMFYUI_MODELS=str(roots[1]) if len(roots)>1 else 'off')


def locate(machine, name, categories):
    for root in model_roots(machine):
        folders = [root / folder for folder in categories]
        for folder in [*folders, root]:
            path = folder / name
            if path.is_file():
                return path.resolve()
        if Path(name).name != name or any(c in name for c in '*?['):
            continue
        for folder in folders:
            if folder.is_dir():
                for path in sorted(folder.rglob(name)):
                    if path.is_file():
                        return path.resolve()
    return None


def profile_models(machine, *, video_only=False):
    """List matching files on this worker. Never resolve an SSH path on the host."""
    groups={k:set() for k in ('video','image','fl2va','pi','anyflow','viggle_swap','viggle_edit',
                               'dwd_adapter','anyflow_lora','ideogram','ideogram_text','ideogram_vae',
                               'image_lora','fl2va_lora','ideogram_lora')}
    for root in model_roots(machine):
        for folder in ('diffusion_models','checkpoints','loras','text_encoders','vae'):
            if video_only and folder not in ('diffusion_models','checkpoints'):continue
            for path in (root/folder).rglob('*.safetensors'):
                if path.is_symlink() or not path.is_file():continue
                name=path.name.lower().replace('-','_')
                def add(group):
                    groups[group].add(path.name if group=='video' else str(path.resolve()))
                if folder=='loras':
                    if 'dwd' in name and ('pi' in name or 'h3' in name):add('dwd_adapter')
                    if 'anyflow' in name and 'ref2va' in name:add('anyflow_lora')
                elif folder=='text_encoders':
                    if 'qwen3vl_8b' in name and 'magic' not in name:add('ideogram_text')
                elif folder=='vae':
                    if 'flux2' in name and 'vae' in name:add('ideogram_vae')
                elif 'viggle' in name:
                    for role in ('swap','edit'):
                        if role in name:add('viggle_'+role)
                elif 'ideogram' in name and ('4.6' in name or '4_6' in name):add('ideogram')
                elif any(t in name for t in ('h3','sulphur','ref2va','fl2va')):
                    if any(t in name for t in ('controlnet','adapter','vae','lora','upscale','qwen')):continue
                    if 'image' in name:
                        add('image')
                        continue
                    add('video')
                    if 'ref2va' not in name or 'sulphur' in name:
                        add('fl2va')
                        if not any(t in name for t in ('nvfp4','int4','w4a8')):add('pi')
                    if 'fl2va' not in name:add('anyflow')
    if video_only:return sorted(groups['video'],key=str.casefold)
    for adapter in lora_models(machine):
        label=(adapter['family']+' '+adapter['name']).lower()
        if 'ideogram' in label:groups['ideogram_lora'].add(adapter['path'])
        elif 'h3' in label or 'minimax' in label:
            if 'image' in label:groups['image_lora'].add(adapter['path'])
            elif 'fl2v' in label and not any(t in label for t in ('lightx2v','turbo_fusion','turbo_8step')):
                groups['fl2va_lora'].add(adapter['path'])
    return {k:sorted(v,key=str.casefold) for k,v in groups.items()}


def h3_models(machine):
    return profile_models(machine,video_only=True)


def _adapter_format(header):
    """Identify adapter tensors by key, never by file name or metadata alone."""
    for key in header:
        name=key.lower()
        if 'lora_a.' in name or 'lora_down.' in name or name.endswith(('.lora_a','.lora.down.weight','_lora.down.weight')):
            return 'LoRA'
        # Direct LyCORIS LoKr factors must belong to the same target layer.
        if key.endswith('.lokr_w1') and key.removesuffix('.lokr_w1')+'.lokr_w2' in header:
            return 'LoKr'
    return None


def lora_models(machine):
    """Read only local safetensors headers, without deserializing weights."""
    roots=[p/'loras' for p in model_roots(machine)]
    result={}
    for index,root in enumerate(roots):
        if not root.is_dir():continue
        for path in root.rglob('*.safetensors'):
            if 'magic_prompt' in path.name.lower():continue  # text encoder only
            try:
                if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):continue
                with path.open('rb') as stream:
                    length=struct.unpack('<Q',stream.read(8))[0]
                    if not 2<=length<=16<<20:continue
                    data=json.loads(stream.read(length))
                if not isinstance(data,dict):continue
                adapter=_adapter_format(data)
                if not adapter:continue
                meta=data.get('__metadata__') or {}
                family=str(meta.get('ss_base_model_version') or meta.get('modelspec.architecture') or '')[:90]
                key=path.relative_to(root).as_posix()
                result.setdefault(os.path.normcase(key),dict(name=key,path=str(path.resolve()),family=family,
                                  format=adapter,source='ComfyUI' if index else 'Tela'))
            except (OSError,ValueError,AttributeError,struct.error):continue
    return sorted(result.values(),key=lambda x:x['name'].casefold())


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
        selected=[x for x in selected if x not in ('fl2va','ref2va_base','pi_base','video_vae_decode','starter_ref2va','starter_text','starter_pika')]
    elif not ids:selected=[x for x in selected if x!='sulphur']
    result = []
    dependencies=[dep for key in selected for dep in MODELS.get(key,{}).get('requires',[])]
    for key in dict.fromkeys([*selected,*dependencies]):
        if key not in MODELS:
            raise ValueError('Unknown model: ' + key)
        entry = dict(MODELS[key])
        if key=='sulphur' and machine.get('model_policy'):
            selected_name=machine['model_policy'].get('checkpoint',entry['name'])
            entry=dict(next((m for m in MODELS.values() if m.get('name')==selected_name),
                            dict(name=selected_name,category='diffusion_models')))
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


def installed_path(machine, entry):
    categories = [entry['category']]
    if categories[0] in ('checkpoints','diffusion_models'):
        categories.append('checkpoints' if categories[0]=='diffusion_models' else 'diffusion_models')
    for name in [entry['name'],*entry.get('aliases',[])]:
        found=locate(machine,name,categories)
        if found:return found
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
        found = installed_path(machine, entry)
        if found:
            stat = found.stat()
            item.update(status='installed' if valid_header(found) and (
                not entry.get('bytes') or stat.st_size == entry['bytes']) else 'conflict',
                location='Tela' if found.is_relative_to(root) else 'ComfyUI',
                source=str(found), source_mtime=stat.st_mtime_ns, bytes=stat.st_size)
        else:
            item['status'] = 'download' if entry.get('repo') else 'missing'
        items.append(item)
    pending={x['target']:x for x in items if x['status'] in ('copy','download')}
    needed = sum(x.get('bytes', 0) for x in pending.values())
    free = shutil.disk_usage(disk_root).free
    shared=model_roots(machine)[1:]
    return dict(root=str(root), comfy_root=machine.get('comfy_root',''), comfy_available=bool(shared and shared[0].is_dir()), items=items, required_bytes=needed, free_bytes=free,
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
            req=urllib.request.Request(url,headers=headers)
            if item.get('gated') and item['repo']=='ideogram-ai/Ideogram-4.6-dev-Comfy':
                token_file=Path(os.environ.get('HF_TOKEN_PATH') or Path(os.environ.get('HF_HOME') or Path.home()/'.cache/huggingface')/'token')
                token=os.environ.get('HF_TOKEN') or (token_file.read_text().strip() if token_file.is_file() else '')
                if token:req.add_unredirected_header('Authorization','Bearer '+token)
            try:reader=urllib.request.urlopen(req,timeout=90)
            except urllib.error.HTTPError as exc:
                if item.get('gated') and exc.code in (401,403):
                    raise ValueError('Accept access at https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy and run hf auth login on the worker') from None
                raise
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
    def path(key):
        entry = entries[key]
        return str(installed_path(machine, entry) or root / entry['category'] / entry['name'])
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
        if result.get('image',{}).get('checkpoint')==checkpoint:
            result.pop('image')
        if Path(path('image')).is_file():
            result.setdefault('image',dict(checkpoint=path('image'),image_vae='auto',lora=['none']))
        for name in ('fl2va','pi','anyflow'):
            settings=dict(result.get(name,{}))
            if name not in policy.get('profile_overrides',[]):settings['checkpoint']=checkpoint
            settings['video_vae']=MODELS['video_vae_decode']['name'];settings['video_vae_decode']=settings['video_vae']
            if name=='fl2va':
                for k,v in dict(steps=8,cfg=1,sampler='euler',shift='12/3',lora=['none']).items():
                    settings.setdefault(k,v)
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
            if old.get('status')=='installed' and old.get('source') and any(old.get(k)!=item.get(k) for k in ('source','source_mtime')):
                raise ValueError('Installed model changed; inspect again: '+item['id'])
    unique={}
    for item in report['items']:
        if item.get('source') and item['status']=='installed' and Path(item['source'])!=Path(item['target']):
            if item.get('sha256') and sha256(Path(item['source']))!=item['sha256']:
                raise ValueError('Shared model checksum mismatch: '+item['name'])
            continue
        unique[item['target']]=item
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(publish, unique.values()))
    return {'model_profiles': profiles(machine), 'models_root': report['root'],
            'env':dict(machine.get('env',{}),TELA_MODELS=machine.get('env',{}).get('TELA_MODELS') or report['root']),
            'models_installed': [x['id'] for x in report['items']]}
