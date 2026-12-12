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


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def read_json(value):
    raw = sys.stdin.read() if value == '@-' else Path(value[1:]).read_text(encoding='utf-8-sig') if value.startswith('@') else value
    return json.loads(raw.lstrip("\ufeff"))


def vram_flags(parser, required=False):
    group=parser.add_mutually_exclusive_group(required=required)
    group.add_argument('--vram-gb',type=float,default=argparse.SUPPRESS,help='Positive Tela generation budget in GiB')
    group.add_argument('--unlimited-vram',dest='vram_gb',action='store_const',const=None,default=argparse.SUPPRESS,help='Remove an explicit cap; use Tela automatic memory management')


def plan_request(args):
    from .external_inputs import normalize_cli_files
    request=read_json('@'+str(args.file)) if args.file else {}
    if not isinstance(request,dict):raise ValueError('Plan JSON must be an object')
    request=normalize_cli_files(request,args.file.resolve().parent if args.file else Path.cwd())
    for key in ('kind','machine','name','seconds','megapixels','aspect_ratio','seed','chunk_seconds','overlap_seconds'):
        value=getattr(args,key,None)
        if value is not None:request[key]=value
    for key in ('cpu','vram_gb','visual_draft'):
        if hasattr(args,key):request[key]=getattr(args,key)
    if args.prompt is not None:request['prompt']=args.prompt
    if args.prompt_file:request['prompt']=args.prompt_file.read_text(encoding='utf-8-sig')
    if args.options_file:
        options=read_json('@'+str(args.options_file))
        if not isinstance(options,dict) or not isinstance(request.get('options',{}),dict):raise ValueError('Native options must be an object')
        request['options']=dict(request.get('options',{}),**options)
    if args.task_only:request['task_only']=True
    if args.mask_prompt is not None:
        request.setdefault('options',{}).update(auto_mask='sam3',mask_prompt=args.mask_prompt)
    if args.audio_mode:
        if not isinstance(request.get('options',{}),dict):raise ValueError('Native options must be an object')
        request.setdefault('options',{})['audio']=args.audio_mode
    for flag,field in (('image','images'),('video','videos'),('audio','audio'),('first_frame','first_frames'),('last_frame','last_frames'),('canvas','canvas'),('mask','mask')):
        values=getattr(args,flag,None)
        if values:
            if not isinstance(request.get('files',{}),dict):raise ValueError('files must be an object')
            request.setdefault('files',{}).setdefault(field,[])
            request['files'][field].extend(str(Path(value).expanduser().resolve()) for value in values)
    if not request.get('kind') or not request.get('machine'):raise ValueError('Specify --kind and --machine, or include kind/machine in --file')
    return request


def parser():
    p = JsonArgumentParser(description='Tela Hub: UI + durable local/GB10 queue. JSON output (except help/log streaming); errors exit 1.')
    p.add_argument('--data', type=Path, default=REPO / 'hub_data')
    p.add_argument('--port', type=int, default=8765)
    commands = p.add_subparsers(dest='command')
    restart=commands.add_parser('_restart',help=argparse.SUPPRESS)
    restart.add_argument('--old-pid',type=int,required=True);restart.add_argument('--stamp',required=True)
    for name in ('serve', 'start', 'open', 'status', 'catalog', 'capabilities'):
        commands.add_parser(name)
    generic = commands.add_parser('call', help='Full API: call OP [JSON], e.g. call machines.list')
    generic.add_argument('op')
    generic.add_argument('args', nargs='?', default='{}', help='JSON object, @path/to/request.json, or @- for stdin')
    generic.add_argument('--file', type=Path, help='Read request JSON from a file (alternative to positional JSON)')
    maintenance = commands.add_parser('maintenance').add_subparsers(dest='action', required=True)
    prepare = maintenance.add_parser('prepare')
    prepare.add_argument('kind', choices=('install_tela','update_tela','update_hub','install_models'))
    prepare.add_argument('--machine', required=True); prepare.add_argument('--file', type=Path)
    maintenance.add_parser('enqueue').add_argument('id')
    models = commands.add_parser('models').add_subparsers(dest='action', required=True).add_parser('check')
    models.add_argument('--machine', required=True); models.add_argument('--model', action='append', dest='models')
    auto = commands.add_parser('autostart')
    auto.add_argument('action', choices=('enable', 'disable', 'status'))
    for family in ('machines', 'assets', 'batches', 'jobs'):
        sub = commands.add_parser(family).add_subparsers(dest='action', required=True)
        if family != 'jobs':
            listing = sub.add_parser('list')
            if family in ('assets','batches'):
                for key in ('offset','limit'): listing.add_argument('--'+key, type=int)
                listing.add_argument('--search')
                if family == 'assets': listing.add_argument('--category')
                else:
                    listing.add_argument('--status'); listing.add_argument('--machine'); listing.add_argument('--newest', action='store_true')
        if family == 'machines':
            save = sub.add_parser('save'); save.add_argument('--file', type=Path, required=True)
            check = sub.add_parser('check'); check.add_argument('id')
            pause = sub.add_parser('pause'); pause.add_argument('id'); pause.add_argument('--resume', action='store_true')
        if family == 'assets':
            remove=sub.add_parser('delete');remove.add_argument('id');remove.add_argument('--revision',type=int,required=True)
            rename=sub.add_parser('rename');rename.add_argument('id');rename.add_argument('--revision',type=int,required=True);rename.add_argument('--name',required=True)
            fill = sub.add_parser('fill-prompts', help='Create drafts for all missing character/scene prompts')
            fill.add_argument('--machine', required=True); fill.add_argument('--cpu', action='store_true')
            imp = sub.add_parser('import'); imp.add_argument('path'); imp.add_argument('--category', required=True); imp.add_argument('--name')
            scan = sub.add_parser('scan'); scan.add_argument('--root')
            get = sub.add_parser('get'); get.add_argument('id')
            edit = sub.add_parser('edit'); edit.add_argument('id'); edit.add_argument('--revision', type=int, required=True)
            edit.add_argument('--description-file', type=Path, required=True); edit.add_argument('--scene-file', type=Path)
        if family == 'batches':
            sub.add_parser('clear-completed', help='Clear terminal history, logs and work files; keep flat final outputs')
            for action in ('enhance','apply-enhancements'):
                subcmd=sub.add_parser(action,help='Enhance and update unchanged drafts by default' if action=='enhance' else 'Apply reviewed proposals to unchanged drafts')
                subcmd.add_argument('id')
                subcmd.add_argument('--job',action='append',dest='ids',help='Draft item ID; repeat to select several')
                if action=='enhance':
                    subcmd.add_argument('--route',default='auto',help='See catalog story_routes for this task')
                    subcmd.add_argument('--machine',help='VLM machine; defaults to the draft machine')
                    subcmd.add_argument('--review-only',action='store_true',help='Save suggestions without changing draft prompts')
                    notes=subcmd.add_mutually_exclusive_group()
                    notes.add_argument('--brief')
                    notes.add_argument('--brief-file',type=Path)
            resources=sub.add_parser('resources');resources.add_argument('id');vram_flags(resources,required=True)
            plan = sub.add_parser('plan',help='Plan from JSON and/or external file paths; imports are automatic')
            plan.add_argument('--file',type=Path)
            plan.add_argument('--task-only',action='store_true',help='Keep new inputs out of the library for FaceFix, Inpainting and Upscale')
            plan.add_argument('--mask-prompt',help='SAM3.1 keyword for Inpainting or FaceFix')
            for key in ('kind','machine','name'):plan.add_argument('--'+key)
            for key in ('image','video','audio','first-frame','last-frame','canvas','mask'):
                plan.add_argument('--'+key,action='append',help='One external file path' if key=='mask' else 'External file path; repeat for multiple references')
            for key in ('seconds','megapixels','chunk-seconds','overlap-seconds'):plan.add_argument('--'+key,type=float)
            plan.add_argument('--aspect-ratio');plan.add_argument('--seed',type=int)
            prompt=plan.add_mutually_exclusive_group();prompt.add_argument('--prompt');prompt.add_argument('--prompt-file',type=Path)
            plan.add_argument('--options-file',type=Path,help='JSON native options merged over --file options')
            plan.add_argument('--audio-mode',choices=('selected','generate','none','forced'))
            plan.add_argument('--visual-draft',action='store_true',default=argparse.SUPPRESS,help='Allow motion, swap and lip drafts with uncaptioned images')
            plan.add_argument('--cpu',action='store_true',default=argparse.SUPPRESS)
            plan.add_argument('--enqueue',action='store_true',help='Submit the created draft after planning')
            vram_flags(plan)
            for name in ('get', 'enqueue', 'cancel', 'delete'):
                sub.add_parser(name).add_argument('id')
            sub.add_parser('reorder').add_argument('ids', nargs='+')
        if family == 'jobs':
            for name in ('skip','cancel'):
                stop=sub.add_parser(name);stop.add_argument('id');stop.add_argument('--revision',type=int,required=True)
            result=sub.add_parser('import-result');result.add_argument('id');result.add_argument('--name',required=True);result.add_argument('--category');result.add_argument('--artifact')
            register=sub.add_parser('import-refmod');register.add_argument('id');register.add_argument('--name')
            for name in ('get', 'retry', 'results'):
                sub.add_parser(name).add_argument('id')
            logs = sub.add_parser('logs'); logs.add_argument('id'); logs.add_argument('--offset', type=int, default=0); logs.add_argument('--follow', action='store_true')
            edit = sub.add_parser('edit'); edit.add_argument('id'); edit.add_argument('--revision', type=int, required=True)
            edit.add_argument('--prompt-file', type=Path); edit.add_argument('--seed', type=int); edit.add_argument('--shots-file', type=Path); vram_flags(edit)
    return p


def main():
    try:
        args = parser().parse_args()
        data = args.data.resolve()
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
                if args.file and args.args != '{}': raise ValueError('Use positional JSON or --file, not both')
                payload = read_json('@'+str(args.file) if args.file else args.args)
                if not isinstance(payload, dict): raise ValueError('Request arguments must be a JSON object')
                if op=='batches.plan':
                    from .external_inputs import normalize_cli_files
                    base=args.file.resolve().parent if args.file else Path(args.args[1:]).resolve().parent if args.args.startswith('@') and args.args!='@-' else Path.cwd()
                    payload=normalize_cli_files(payload,base)
            elif args.command in ('catalog','capabilities'):
                op = args.command
            elif args.command == 'maintenance':
                payload = {'id':args.id} if args.action == 'enqueue' else {'kind':args.kind,'machine':args.machine,'options':read_json('@'+str(args.file)) if args.file else {}}
            elif args.command == 'models':
                payload = {'machine':args.machine}
                if args.models is not None: payload['models'] = args.models
            elif args.command == 'autostart':
                op, payload = 'autostart', {'action': args.action}
            else:
                if hasattr(args, 'id'):
                    payload['id'] = args.id
                if args.action == 'list':
                    for key in ('offset','limit','search','category','status','machine','newest'):
                        if getattr(args,key,None) is not None: payload[key] = getattr(args,key)
                elif args.action in ('enhance','apply-enhancements'):
                    op=op.replace('-','_')
                    if args.ids:payload['ids']=args.ids
                    if args.action=='enhance':
                        payload['route']=args.route
                        payload['auto_apply']=not args.review_only
                        if args.machine:payload['machine']=args.machine
                        if args.brief or args.brief_file:
                            payload['brief']=args.brief_file.read_text(encoding='utf-8-sig') if args.brief_file else args.brief
                elif args.action=='plan':payload=plan_request(args)
                elif args.action=='save':payload={'config':read_json('@'+str(args.file))}
                elif args.action in ('resources','skip','cancel') and (args.command=='jobs' or args.action=='resources'):
                    if args.action=='resources':payload['vram_gb']=args.vram_gb
                    else:payload['revision']=args.revision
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
                    if args.name is not None: payload['name'] = args.name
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
                        if args.shots_file:
                            payload['shots'] = read_json('@'+str(args.shots_file))
                        if hasattr(args,'vram_gb'):payload['vram_gb']=args.vram_gb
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
            if args.command=='batches' and args.action=='plan' and args.enqueue:
                try:result=call(data,args.port,'batches.enqueue',{'id':result['id']})
                except Exception as exc:
                    print(json.dumps({'error':str(exc),'batch_id':result['id'],'phase':'enqueue','hint':'Inspect this batch before retrying; do not create a duplicate plan.'},ensure_ascii=False),file=sys.stderr)
                    return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
