"""Small local/SSH transport. No shell receives prompts or asset filenames."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import quiet_process as subprocess
import sys
import uuid

from . import agent
from .artifacts import result_path

BUNDLE = ('agent.py', 'long_render.py', 'batch_render.py', 'vlm_prompts.py', 'quiet_process.py', 'catalog.py', 'native_job.py', 'maintenance.py', 'model_store.py', 'model_catalog.py', 'sam3_mask.py', 'face_pro.py', 'sheet_guide.py', 'story_skills.py', 'enhance_worker.py', 'magic_prompt.py', 'comfy_job.py', 'pose_map.py', 'motion_muse.py', 'latent.py', 'continuity.py')


def _worker_snapshot():
    """Capture the manifest and its sources together for this Hub process."""
    tools = Path(__file__).resolve().parents[1]
    files = {name: (Path(__file__).with_name(name) if Path(__file__).with_name(name).is_file() else tools / name).read_bytes() for name in BUNDLE}
    # Preserve the legacy CLI helpers byte-for-byte: batch resume identity hashes
    # long_render.py. Apply the background-only console policy to frozen copies.
    for name in ('long_render.py', 'batch_render.py', 'vlm_prompts.py'):
        source = files[name].decode('utf-8').replace('\r\n', '\n')
        if name == 'vlm_prompts.py':
            source = source.replace('import subprocess\n', '')
            anchor = 'sys.path.insert(0, str(Path(__file__).resolve().parent))\n'
            source = source.replace(anchor, anchor + 'import quiet_process as subprocess\n', 1)
        else:
            source = source.replace('import subprocess\n', 'import quiet_process as subprocess\n', 1)
        files[name] = source.encode('utf-8')
    key = hashlib.sha256(b''.join(name.encode() + b'\0' + files[name] for name in BUNDLE)).hexdigest()
    return key, files


# A checkout can change while a batch is running. Reading new scripts under
# the old BUNDLE list can silently omit a new import from every queued worker.
_WORKER_SNAPSHOT = _worker_snapshot()


def freeze_bundle(data):
    key, files = _WORKER_SNAPSHOT
    folder = Path(data) / 'bundles' / key
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        target = folder / name
        if not target.exists():
            temp = target.with_name(name + '.' + uuid.uuid4().hex + '.tmp')
            temp.write_bytes(content)
            try:
                # Concurrent planners may publish the same content first.
                if not target.exists():
                    os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
    return key


class Transport:
    def __init__(self, machine, data):
        self.machine = machine
        self.data = Path(data)
        self.local = machine['transport'] == 'local'
        self.bundle = machine.get('bundle') or freeze_bundle(data)

    def ssh(self, command):
        return ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
                '-o', 'ServerAliveInterval=10', '-o', 'ServerAliveCountMax=2',
                '-p', str(self.machine.get('port', 22)), self.machine['address'], command]

    def command(self, *args):
        root = self.machine['root']
        if self.local:
            return [self.machine['python'], str(Path(root) / '.hub/bin' / self.bundle / 'agent.py'), '--root', root, *args]
        words = [self.machine['python'], root.rstrip('/') + '/.hub/bin/' + self.bundle + '/agent.py', '--root', root, *args]
        return self.ssh(shlex.join(words))

    def deploy(self):
        source = self.data / 'bundles' / self.bundle
        # Existing immutable bundles predate the console policy helper. Deploy
        # their original members; adding a helper must not break old resumes.
        names = list(BUNDLE[:4])
        names += [name for name in BUNDLE[4:] if (source / name).is_file()]
        payload = {name: base64.b64encode((source / name).read_bytes()).decode()
                   for name in names}
        if self.local:
            root = Path(self.machine['root']) / '.hub/bin' / self.bundle
            root.mkdir(parents=True, exist_ok=True)
            # Do not replace code underneath an active agent. New jobs use a bundle
            # only after the queue's machine configuration is quiescent.
            for name, raw in payload.items():
                target = root / name
                content = base64.b64decode(raw)
                if not target.exists() or target.read_bytes() != content:
                    temporary = target.with_name(target.name + '.' + uuid.uuid4().hex + '.tmp')
                    temporary.write_bytes(content)
                    os.replace(temporary, target)
        else:
            script = '''import sys,json,base64,pathlib,os,uuid
d=json.load(sys.stdin)
p=pathlib.Path(d['root']).expanduser()/'.hub'/'bin'/d['bundle']
p.mkdir(parents=True,exist_ok=True)
for name,raw in d['files'].items():
    target=p/name
    content=base64.b64decode(raw)
    if target.exists() and target.read_bytes()==content:
        continue
    temporary=target.with_name(target.name+'.'+uuid.uuid4().hex+'.tmp')
    temporary.write_bytes(content)
    os.replace(temporary,target)
'''
            command = self.ssh(shlex.join([self.machine['python'], '-c', script]))
            subprocess.run(command, input=json.dumps({'root': self.machine['root'], 'bundle': self.bundle, 'files': payload}).encode(),
                           capture_output=True, check=True, timeout=60)

    def rpc(self, request):
        result = subprocess.run(self.command(), input=json.dumps(request, ensure_ascii=False).encode(),
                                capture_output=True, timeout=150 if request['action'] == 'doctor' else 35)
        try:
            response = json.loads(result.stdout)
        except ValueError:
            raise RuntimeError((result.stderr or result.stdout).decode('utf-8', 'replace')[-2000:] or 'Agent did not answer') from None
        if result.returncode or 'error' in response:
            raise RuntimeError(response.get('error') or result.stderr.decode('utf-8', 'replace'))
        return response['result']

    def upload(self, names):
        have = self.rpc({'action': 'have', 'blobs': names})
        for name in names:
            if have[name]:
                continue
            path = self.data / 'blobs' / name
            with path.open('rb') as stream:
                result = subprocess.run(self.command('--put', name), stdin=stream, capture_output=True, timeout=3600)
            if result.returncode:
                raise RuntimeError(result.stderr.decode('utf-8', 'replace')[-2000:] or result.stdout.decode('utf-8', 'replace'))

    def download(self, job, name, metadata):
        target = result_path(self.data, job, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.stat().st_size == metadata['bytes'] and agent.digest(target) == metadata['sha256']:
            return str(target)
        temp = target.with_name(target.name + '.download')
        try:
            with temp.open('wb') as stream:
                result = subprocess.run(self.command('--get', job, name), stdout=stream, stderr=subprocess.PIPE, timeout=3600)
            if result.returncode:
                raise RuntimeError(result.stderr.decode('utf-8', 'replace')[-2000:])
            if temp.stat().st_size != metadata['bytes'] or agent.digest(temp) != metadata['sha256']:
                raise RuntimeError('Downloaded result checksum mismatch')
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
        return str(target)


def check_machine(hub, key, *, automatic=False):
    machine = hub.machine(key)
    def failed(exc):
        return dict(ok=False,vlm_ready=False,checks={'connection':dict(ok=False,detail=str(exc))})
    try:
        transport = Transport(machine, hub.data)
        transport.deploy()
        health = transport.rpc({'action': 'doctor', 'machine': machine})
    except Exception as exc:
        if not automatic:raise
        # A saved configuration or installed release remains valid even if SSH is down.
        health=failed(exc)
    import time
    with hub.db(True) as db:
        row=db.execute('SELECT config,checked FROM machines WHERE id=?',(key,)).fetchone()
        snapshot={k:v for k,v in machine.items() if k not in ('paused','health','checked')}
        if not row or json.loads(row['config'])!=snapshot or row['checked']!=machine['checked']:
            if automatic:return None
            raise ValueError('Machine settings or checks changed. Refresh the machine status.')
        # Prevent two aliases of one physical host from running simultaneously.
        for row in db.execute('SELECT id,health FROM machines WHERE id<>?', (key,)):
            other = json.loads(row['health']) if row['health'] else {}
            if health.get('host') and health['host'] == other.get('host'):
                conflict=ValueError(f'This host is already registered as {row["id"]}; edit the existing machine')
                if not automatic:raise conflict
                health=failed(conflict)
                break
        db.execute('UPDATE machines SET health=?,checked=? WHERE id=?', (json.dumps(health), time.time(), key))
    return health
