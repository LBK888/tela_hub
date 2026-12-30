"""Shared Muse-Glimmer-1.5 backend. One private llama.cpp process per cold worker."""
import json
import os
from pathlib import Path
import re
import secrets
import socket
import time
import urllib.error
import urllib.request

import quiet_process as subprocess

MODEL = 'Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive'
SAMPLING = dict(temperature=0.3, top_k=20, top_p=0.8, min_p=0.0, repeat_penalty=1.0)


def profile(machine, *, windows=None):
    """Resolve only on the worker. Never guess among the draft model and other quantizations."""
    root = Path(machine['root']) / '.hub/muse'
    directory = Path((root / 'model-dir.txt').read_text(encoding='utf-8-sig').strip())
    if not directory.is_absolute():
        raise ValueError('Expected absolute Muse model directory')
    if windows is None:
        windows = os.name == 'nt'
    files = dict(server=root / ('llama-server.exe' if windows else 'llama-server'),
                 template=root / 'muse.jinja',
                 model=directory / (MODEL + ('-Q5_K_P.gguf' if windows else '-Q6_K_P.gguf')),
                 projector=directory / ('Muse-Glimmer-1.5-30B-heretic-v2.mmproj-Q8_0.gguf'
                                        if windows else 'mmproj-' + MODEL + '-f16.gguf'))
    stamps = {}
    for key, path in files.items():
        stat = path.stat()
        if not path.is_file() or not stat.st_size or (key == 'server' and not os.access(path, os.X_OK)):
            raise ValueError(f'Invalid Muse {key}: {path}')
        if key in ('model', 'projector'):
            with path.open('rb') as f:
                if f.read(4) != b'GGUF':
                    raise ValueError(f'Invalid Muse GGUF: {path}')
        stamps[key] = dict(path=str(path), size=stat.st_size, mtime=stat.st_mtime_ns)
    return stamps


def checked_profile(config):
    files = profile(config['machine'])
    if config.get('muse_files') and config['muse_files'] != files:
        raise ValueError('Muse installation changed. Check the machine and create a new task.')
    return files


def answer(choice):
    if choice['finish_reason'] != 'stop':
        raise ValueError('Muse response interrupted: ' + str(choice['finish_reason']))
    text = re.split(r'</think>', choice['message'].get('content') or '', flags=re.I)[-1].strip()
    if not text or '<think>' in text.lower():
        raise ValueError('Muse returned no complete visible answer')
    return text


class Muse:
    def __init__(self, config):
        self.config = config
        self.process = None
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def command(self, port, context=None):
        paths = {k:v['path'] for k,v in self.config['models'].items()}
        args = [paths['server'], '-m', paths['model'], '--mmproj', paths['projector'],
                '--host', '127.0.0.1', '--port', str(port), '--api-key', self.token,
                '-c', str(context or self.config['n_ctx']), '-np', '1', '--reasoning-budget', '384', '--no-webui',
                '--chat-template-kwargs', '{"reasoning_effort":"low"}', '--chat-template-file', paths['template']]
        if self.config['device'] == 'cpu':
            args += ['-ngl', '0', '--device', 'none', '--no-mmproj-offload', '-t', '4']
        return args

    def start(self):
        try:
            self._start_once(self.config['n_ctx'])
        except RuntimeError:
            if not (self.config.get('unified') and self.process and self.process.returncode == -6):
                raise
            print('Muse startup aborted on GB10. Retrying once with reduced context.', flush=True)
            time.sleep(15)
            self._start_once(self.config['n_ctx'] // 2)

    def _start_once(self, context):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port = sock.getsockname()[1]
        self.url = f'http://127.0.0.1:{port}'
        self.token = secrets.token_hex(24)
        env = os.environ.copy()
        if self.config['device'] == 'cpu':
            env['CUDA_VISIBLE_DEVICES'] = ''
        self.process = subprocess.Popen(self.command(port, context), stdin=subprocess.DEVNULL, env=env)
        for _ in range(240):
            if self.process.poll() is not None:
                raise RuntimeError(f'Muse startup failed ({self.process.returncode}). Check the worker log.')
            try:
                with self.http.open(self.url + '/health', timeout=2) as response:
                    if response.status == 200:
                        return
            except OSError:
                pass
            time.sleep(1)
        self.close()
        raise RuntimeError('Timed out loading Muse')

    def ask(self, system, parts):
        if self.process is None:
            self.start()
        if self.process.poll() is not None:
            raise RuntimeError('Muse stopped unexpectedly')
        payload = dict(messages=[dict(role='system', content=system), dict(role='user', content=parts)],
                       seed=self.config['seed'], max_tokens=self.config['max_tokens'], **self.config['sampling'])
        for attempt in range(2):
            request = urllib.request.Request(self.url+'/v1/chat/completions', data=json.dumps(payload).encode(),
                    headers={'Authorization':'Bearer '+self.token, 'Content-Type':'application/json'})
            started = time.monotonic()
            try:
                with self.http.open(request, timeout=3600 if self.config['device']=='cpu' else 1200) as response:
                    result = json.load(response)
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f'Muse HTTP {exc.code}: {exc.read(400).decode(errors="replace")}') from exc
            print(f"Muse {time.monotonic()-started:.1f}s usage={result.get('usage')}", flush=True)
            choice = result['choices'][0]
            if attempt or choice['finish_reason'] != 'length':
                return answer(choice)
            payload['seed'] += 1
            payload['messages'][1]['content'] = parts + [dict(type='text', text=
                'Length limit. Return one compact, complete answer. Preserve all required fields.')]

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
