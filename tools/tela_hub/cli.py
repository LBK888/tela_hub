"""CLI uses precisely the same operation contract as the browser."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import quiet_process as subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import webbrowser

from .core import Hub, REPO


def health(port):
    try:
        with urlopen(f'http://127.0.0.1:{port}/api/health', timeout=2) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def start(data, port):
    current = health(port)
    if current:
        if Path(current['data']).resolve() != Path(data).resolve():
            raise ValueError('This port is serving a different data directory; choose another --port')
        return current
    path = Path(data)
    path.mkdir(parents=True, exist_ok=True)
    executable = sys.executable
    options = {'start_new_session': True}
    if os.name == 'nt':
        pythonw = Path(executable).with_name('pythonw.exe')
        executable = str(pythonw if pythonw.exists() else executable)
        options = {'creationflags': subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    env=dict(os.environ);env['PYTHONPATH']=str(Path(__file__).resolve().parents[1])+os.pathsep+env.get('PYTHONPATH','')
    with (path / 'bootstrap.log').open('ab') as log:
        process = subprocess.Popen([executable, '-m', 'tela_hub', '--data', str(path.resolve()),
                                    '--port', str(port), 'serve'], stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=log, close_fds=True, env=env, **options)
    for _ in range(80):
        current = health(port)
        if current:
            return current
        if process.poll() is not None:
            break
        time.sleep(.1)
    raise RuntimeError(f'Hub failed to start; see {path / "bootstrap.log"}')


def call(data, port, op, args=None):
    start(data, port)
    token = Hub(data).token()
    request = Request(f'http://127.0.0.1:{port}/api/call',
                      data=json.dumps({'op': op, 'args': args or {}}, ensure_ascii=False).encode(),
                      headers={'Content-Type': 'application/json', 'X-Hub-Token': token})
    try:
        with urlopen(request, timeout=300) as response:
            return json.load(response)['result']
    except HTTPError as exc:
        raise RuntimeError(json.load(exc).get('error', str(exc))) from None


def parser():
    p = argparse.ArgumentParser(description='Tela Hub: UI + durable local/GB10 queue. All output is JSON; errors exit 1.')
    p.add_argument('--data', type=Path, default=REPO / 'hub_data')
    p.add_argument('--port', type=int, default=8765)
    commands = p.add_subparsers(dest='command')
    restart=commands.add_parser('_restart',help=argparse.SUPPRESS)
    restart.add_argument('--old-pid',type=int,required=True);restart.add_argument('--stamp',required=True)
    for name in ('serve', 'start', 'open', 'status'):
        commands.add_parser(name)
    generic = commands.add_parser('call', help='Full API: call OP [JSON], e.g. call machines.list')
    generic.add_argument('op')
    generic.add_argument('args', nargs='?', default='{}', help='JSON object, or @path/to/request.json')
    auto = commands.add_parser('autostart')
    auto.add_argument('action', choices=('enable', 'disable', 'status'))
    for family in ('machines', 'assets', 'batches', 'jobs'):
        sub = commands.add_parser(family).add_subparsers(dest='action', required=True)
        sub.add_parser('list') if family != 'jobs' else None
        if family == 'machines':
            save = sub.add_parser('save'); save.add_argument('--file', type=Path, required=True)
            check = sub.add_parser('check'); check.add_argument('id')
            pause = sub.add_parser('pause'); pause.add_argument('id'); pause.add_argument('--resume', action='store_true')
        if family == 'assets':
            remove=sub.add_parser('delete');remove.add_argument('id');remove.add_argument('--revision',type=int,required=True)
            rename=sub.add_parser('rename');rename.add_argument('id');rename.add_argument('--revision',type=int,required=True);rename.add_argument('--name',required=True)
            fill = sub.add_parser('fill-prompts', help='Create drafts for all missing character/scene prompts')
            fill.add_argument('--machine', required=True); fill.add_argument('--cpu', action='store_true')
            imp = sub.add_parser('import'); imp.add_argument('path'); imp.add_argument('--category', required=True)
            scan = sub.add_parser('scan'); scan.add_argument('--root')
            get = sub.add_parser('get'); get.add_argument('id')
            edit = sub.add_parser('edit'); edit.add_argument('id'); edit.add_argument('--revision', type=int, required=True)
            edit.add_argument('--description-file', type=Path, required=True); edit.add_argument('--scene-file', type=Path)
        if family == 'batches':
            sub.add_parser('clear-completed', help='Clear terminal history, logs and work files; keep flat final outputs')
            plan = sub.add_parser('plan'); plan.add_argument('--file', type=Path, required=True)
            for name in ('get', 'enqueue', 'cancel', 'delete'):
                sub.add_parser(name).add_argument('id')
            sub.add_parser('reorder').add_argument('ids', nargs='+')
        if family == 'jobs':
            result=sub.add_parser('import-result');result.add_argument('id');result.add_argument('--name',required=True);result.add_argument('--category');result.add_argument('--artifact')
            register=sub.add_parser('import-refmod');register.add_argument('id');register.add_argument('--name')
            for name in ('get', 'retry', 'results'):
                sub.add_parser(name).add_argument('id')
            logs = sub.add_parser('logs'); logs.add_argument('id'); logs.add_argument('--offset', type=int, default=0); logs.add_argument('--follow', action='store_true')
            edit = sub.add_parser('edit'); edit.add_argument('id'); edit.add_argument('--revision', type=int, required=True)
            edit.add_argument('--prompt-file', type=Path); edit.add_argument('--seed', type=int)
    return p


def main():
    args = parser().parse_args()
    data = args.data.resolve()
    try:
        if args.command=='_restart':
            from .agent import owns_process
            for _ in range(300):
                if not owns_process({'pid':args.old_pid,'pid_stamp':args.stamp}):
                    start(data,args.port);return 0
                time.sleep(.2)
            raise RuntimeError('Previous Hub did not exit; preserving it')
        if args.command == 'serve':
            from .web import serve
            serve(data, args.port)
            return 0
        if args.command == 'status':
            result = health(args.port) or {'ok': False}
        elif args.command in (None, 'open', 'start'):
            result = start(data, args.port)
            if args.command != 'start':
                webbrowser.open(f'http://127.0.0.1:{args.port}')
        else:
            op = args.command + '.' + getattr(args, 'action', '')
            payload = {}
            if args.command == 'call':
                op = args.op
                payload = json.loads(Path(args.args[1:]).read_text(encoding='utf-8-sig') if args.args.startswith('@') else args.args)
            elif args.command == 'autostart':
                op, payload = 'autostart', {'action': args.action}
            else:
                if hasattr(args, 'id'):
                    payload['id'] = args.id
                if args.action in ('save', 'plan'):
                    payload = json.loads(args.file.read_text(encoding='utf-8-sig'))
                    if args.action == 'save':
                        payload = {'config': payload}
                elif args.action == 'pause':
                    payload['paused'] = not args.resume
                elif args.action == 'scan':
                    payload['root'] = args.root
                elif args.action == 'fill-prompts':
                    op = 'assets.plan_missing_prompts'
                    payload.update(machine=args.machine, cpu=args.cpu)
                elif args.action == 'import-refmod':
                    op='jobs.import_refmod'
                    if args.name is not None:payload['name']=args.name
                elif args.action == 'import-result':
                    op='jobs.import_result';payload.update(name=args.name,category=args.category,artifact=args.artifact)
                elif args.action == 'rename':
                    payload.update(name=args.name,revision=args.revision)
                elif args.action == 'delete' and args.command=='assets':payload['revision']=args.revision
                elif args.action == 'clear-completed':
                    op = 'batches.clear_completed'
                elif args.action == 'import':
                    payload.update(path=str(Path(args.path).resolve()), category=args.category)
                elif args.action == 'reorder':
                    payload['ids'] = args.ids
                elif args.action == 'edit':
                    payload['revision'] = args.revision
                    if args.command == 'assets':
                        payload['description'] = args.description_file.read_text(encoding='utf-8-sig')
                        payload['scene'] = args.scene_file.read_text(encoding='utf-8-sig') if args.scene_file else call(data, args.port, 'assets.get', {'id': args.id})['scene']
                    else:
                        if args.prompt_file:
                            payload['prompt'] = args.prompt_file.read_text(encoding='utf-8-sig')
                        if args.seed is not None:
                            payload['seed'] = args.seed
                elif args.action == 'logs':
                    payload['offset'] = args.offset
            if args.command == 'jobs' and args.action == 'logs' and args.follow:
                while True:
                    item = call(data, args.port, op, payload)
                    print(item['text'], end='', flush=True)
                    payload['offset'] = item['offset']
                    state = call(data, args.port, 'jobs.get', {'id': args.id})
                    if state['status'] in ('succeeded', 'failed', 'cancelled') and not item['text']:
                        return 1 if state['status'] == 'failed' else 0
                    time.sleep(2)
            result = call(data, args.port, op, payload)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
