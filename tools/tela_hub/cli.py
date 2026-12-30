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
    if op == 'hub.shutdown' and not health(port):
        return {'stopping':False, 'offline':True}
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
    for key in ('kind','machine','name','seconds','megapixels','aspect_ratio','seed','image_count','chunk_seconds','overlap_seconds','performer','pose_priority','motion_tail','target_segments'):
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
    options={key:getattr(args,key) for key in ('lora','spectral','upscaler','snapback','control_strength',
             'control_start','control_end','anchor_side','prefix_noise_aug','latent_chain','keep_latent',
             'initial_latent_id','latent_upscaler','spark_warmup','decode_format','decode_overlap','decode_overlaps','anchor_frames','anchor_audio','soft_anchor','preview_only','tracking_id',
             'face_target','face_vae','max_face_px','crop_mp','crop_scale','split_scenes','vosr2','blend_px') if getattr(args,key,None) is not None}
    if options:
        if not isinstance(request.get('options',{}),dict):raise ValueError('Native options must be an object')
        request.setdefault('options',{}).update(options)
    for flag,field in [('image_id','images'),('secondary_id','secondary_images'),('source_id','sources'),('voice_id','voices')]:
        ids=getattr(args,flag,None)
        if ids:
            if not isinstance(request.get(field,[]),list):raise ValueError(field+' must be an array')
            request.setdefault(field,[]).extend(ids)
    if args.task_only:request['task_only']=True
    if args.no_pack_voice:request['pack_voice']=False
    if args.mask_prompt is not None:
        request.setdefault('options',{})['mask_prompt']=args.mask_prompt
        if request.get('kind')!='facefix_pro':request['options']['auto_mask']='sam3'
    if args.audio_mode:
        if not isinstance(request.get('options',{}),dict):raise ValueError('Native options must be an object')
        request.setdefault('options',{})['audio']=args.audio_mode
    for flag,field in (('image','images'),('secondary_image','secondary_images'),('control_image','control_image'),('video','videos'),('latent','latents'),('audio','audio'),('first_frame','first_frames'),('last_frame','last_frames'),('canvas','canvas'),('mask','mask')):
        values=getattr(args,flag,None)
        if values:
            if not isinstance(request.get('files',{}),dict):raise ValueError('files must be an object')
            request.setdefault('files',{}).setdefault(field,[])
            request['files'][field].extend(str(Path(value).expanduser().resolve()) for value in values)
    if not request.get('kind') or not request.get('machine'):raise ValueError('Specify --kind and --machine, or include kind/machine in --file')
    return request


def plan_followup(args,payload):
    """Validate the entire CLI pipeline before importing files or creating a draft."""
    from .story_skills import choices
    kind=payload['kind']
    for key in ('align_pose','enhance'):
        flag=payload.pop(key,False)
        if type(flag)!=bool:raise ValueError(key+' must be a boolean')
        if flag:setattr(args,key,True)
    for key in ('pose_method','pose_hint','enhance_machine','route','brief'):
        if key in payload:
            value=payload.pop(key)
            if not isinstance(value,str):raise ValueError(key+' must be text')
            if getattr(args,key) is None:setattr(args,key,value)
    if args.pose_method and args.pose_method not in ('ideogram','outline','controlnet','h3'):
        raise ValueError('Unknown pose method')
    if 'pose_priority' in payload and type(payload['pose_priority'])!=bool:
        raise ValueError('pose_priority must be a boolean')
    if kind!='motion' and (args.align_pose or 'pose_priority' in payload):
        raise ValueError('--align-pose and --[no-]pose-priority require --kind motion')
    if not args.align_pose and (args.pose_method or args.pose_hint):
        raise ValueError('Use --align-pose with --pose-method or --pose-hint')
    if args.performer and kind not in ('motion','swap'):
        raise ValueError('--performer requires motion or swap')
    if not args.enhance and (args.enhance_machine or args.route or args.brief or args.brief_file):
        raise ValueError('Use --enhance with --enhance-machine, --route or --brief/--brief-file')
    options={}
    if args.enhance:
        routes=choices(kind)
        if not routes:raise ValueError(f'{kind} has no editable generation prompt to enhance')
        if args.route and args.route not in {r['id'] for r in routes}:
            raise ValueError('Unsupported story route for '+kind)
        brief=args.brief_file.read_text(encoding='utf-8-sig') if args.brief_file else args.brief
        if brief and len(brief)>12000:raise ValueError('Story brief must be at most 12000 characters')
        if brief:options['brief']=brief
        if args.route:options['route']=args.route
        if args.enhance_machine:options['machine']=args.enhance_machine
    if args.align_pose:
        if args.pose_hint:
            if len(args.pose_hint)>1000:raise ValueError('Pose instruction must be at most 1000 characters')
            options['hint']=args.pose_hint
        return 'align_pose',dict(options,method=args.pose_method or 'ideogram',enhance=args.enhance,auto_enqueue=args.enqueue)
    if args.enhance:
        return 'enhance',dict(options,auto_apply=True,auto_enqueue=args.enqueue)
    return ('enqueue' if args.enqueue else None),{}


def pose_flags(cmd):
    cmd.add_argument('id')
    cmd.add_argument('--method',choices=('ideogram','outline','controlnet','h3'),default='ideogram')
    cmd.add_argument('--hint',help='Optional pose instruction')
    cmd.add_argument('--enhance',action='store_true',help='Enhance and apply prompts after alignment')
    cmd.add_argument('--auto-enqueue',action='store_true',help='Queue selected renders after successful application')
    cmd.add_argument('--machine',help='VLM machine for enhancement')
    cmd.add_argument('--route',help='Motion story route for enhancement')
    cmd.add_argument('--brief',help='Enhancement instructions')


def pose_request(args,data,port):
    payload={k:getattr(args,k) for k in ('id','method','hint','enhance','auto_enqueue','machine','route','brief')
             if getattr(args,k) is not None}
    if not args.enhance and (args.machine or args.route or args.brief):
        raise ValueError('Use --enhance with --machine, --route or --brief')
    if args.command=='jobs':
        return dict(payload,revision=args.revision)
    if args.job:
        revisions={}
        for spec in args.job:
            key,sep,revision=spec.rpartition(':')
            if not key or not sep or not revision.isdecimal() or key in revisions:
                raise ValueError('Use unique --job ID:REVISION values')
            revisions[key]=int(revision)
    else:
        batch=call(data,port,'batches.get',{'id':args.id})
        revisions={j['id']:j['revision'] for j in batch['jobs']
                   if j['status']=='draft' and not j.get('dispatched') and not j.get('skipped')
                   and (args.all or (j.get('pose_alignment') or {}).get('status')=='failed')}
        if not revisions:raise ValueError('No matching editable drafts')
    return dict(payload,revisions=revisions)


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
            for name in ('loras','h3-models','profile-models'):sub.add_parser(name).add_argument('id')
            budget=sub.add_parser('set-default-vram',help='Set the VRAM budget for future drafts')
            budget.add_argument('id')
            vram_flags(budget,required=True)
            root=sub.add_parser('set-comfy-root',help='Set the worker ComfyUI directory or clear the fallback')
            root.add_argument('id')
            paths=root.add_mutually_exclusive_group(required=True)
            paths.add_argument('--path',help='Absolute path on the worker')
            paths.add_argument('--clear',action='store_true')
            save = sub.add_parser('save'); save.add_argument('--file', type=Path, required=True)
            check = sub.add_parser('check'); check.add_argument('id')
            pause = sub.add_parser('pause'); pause.add_argument('id'); pause.add_argument('--resume', action='store_true')
        if family == 'assets':
            pack=sub.add_parser('pack',help='Import files together as one reference pack')
            pack.add_argument('paths',nargs='+',type=Path)
            pack.add_argument('--category',required=True,choices=['ref_char','ref_objects'])
            pack.add_argument('--name',required=True)
            duplicate=sub.add_parser('copy',help='Copy an entire reference pack')
            duplicate.add_argument('id');duplicate.add_argument('--revision',type=int,required=True)
            duplicate.add_argument('--name',required=True)
            remove=sub.add_parser('delete');remove.add_argument('id');remove.add_argument('--revision',type=int,required=True)
            rename=sub.add_parser('rename');rename.add_argument('id');rename.add_argument('--revision',type=int,required=True);rename.add_argument('--name',required=True)
            fill = sub.add_parser('fill-prompts', help='Create drafts for all missing character/scene prompts')
            fill.add_argument('--machine', required=True); fill.add_argument('--cpu', action='store_true')
            imp = sub.add_parser('import',aliases=['add'],help='Add one managed library file and optional initial prompts')
            imp.add_argument('path'); imp.add_argument('--category',required=True);imp.add_argument('--name')
            for field in ('description','scene'):
                group=imp.add_mutually_exclusive_group()
                group.add_argument('--'+field)
                group.add_argument('--'+field+'-file',type=Path)
            reader=sub.add_parser('read',help='Read metadata and optionally export to a new file (.zip for packs)')
            reader.add_argument('id');reader.add_argument('--output',type=Path)
            sub.add_parser('usage').add_argument('id')
            scan = sub.add_parser('scan'); scan.add_argument('--root')
            get = sub.add_parser('get'); get.add_argument('id')
            edit = sub.add_parser('edit'); edit.add_argument('id'); edit.add_argument('--revision', type=int, required=True)
            edit.add_argument('--description-file', type=Path, required=True); edit.add_argument('--scene-file', type=Path)
        if family == 'batches':
            align=sub.add_parser('align-pose',help='Schedule Motion pose alignment for an explicit selection')
            pose_flags(align)
            scope=align.add_mutually_exclusive_group(required=True)
            scope.add_argument('--all',action='store_true')
            scope.add_argument('--failed',action='store_true',help='Only failed alignments')
            scope.add_argument('--job',action='append',metavar='ID:REVISION',help='Repeat for selected draft jobs')
            sub.add_parser('clear-completed', help='Clear terminal history, logs and work files; keep flat final outputs')
            for action in ('enhance','apply-enhancements'):
                subcmd=sub.add_parser(action,help='Enhance and update unchanged drafts by default' if action=='enhance' else 'Apply reviewed proposals to unchanged drafts')
                subcmd.add_argument('id')
                subcmd.add_argument('--job',action='append',dest='ids',help='Draft item ID; repeat to select several')
                if action=='enhance':
                    subcmd.add_argument('--route',default='auto',help='See catalog story_routes for this task')
                    subcmd.add_argument('--machine',help='VLM machine; defaults to the draft machine')
                    subcmd.add_argument('--auto-enqueue',action='store_true',help='Queue the full draft after all enhanced prompts are applied')
                    subcmd.add_argument('--review-only',action='store_true',help='Save suggestions without changing draft prompts')
                    notes=subcmd.add_mutually_exclusive_group()
                    notes.add_argument('--brief')
                    notes.add_argument('--brief-file',type=Path)
            resources=sub.add_parser('resources');resources.add_argument('id');vram_flags(resources,required=True)
            plan = sub.add_parser('plan',help='Plan from JSON and/or external file paths; imports are automatic')
            plan.add_argument('--file',type=Path)
            plan.add_argument('--task-only',action='store_true',help='Keep new inputs out of the library for this task')
            plan.add_argument('--no-pack-voice',action='store_true',help='Skip automatic pack audio references')
            plan.add_argument('--mask-prompt',help='SAM3.1 keyword for Inpainting or FaceFix')
            for key in ('kind','machine','name'):plan.add_argument('--'+key)
            for key in ('image','video','audio','first-frame','last-frame','canvas','mask'):
                plan.add_argument('--'+key,action='append',help='One external file path' if key=='mask' else 'External file path; repeat for multiple references')
            for key in ('seconds','megapixels','chunk-seconds','overlap-seconds'):plan.add_argument('--'+key,type=float)
            plan.add_argument('--target-segments',type=int,help='Approximate segment count for native_long_video. Omit for automatic planning.')
            for key in ('image-id','secondary-id','source-id','voice-id'):
                plan.add_argument('--'+key,action='append',help='Existing library ID. Repeat for ordered inputs')
            plan.add_argument('--secondary-image',action='append',help='Ordered additional reference path for image_edit, character_designer or ideogram_edit')
            plan.add_argument('--control-image',action='append',help='ControlNet guide image path instead of --video')
            plan.add_argument('--image-count',type=int,help='1..100 outputs for image_edit, character_designer, ideogram or ideogram_edit')
            plan.add_argument('--lora',action='append',metavar='FILE:STRENGTH:MODE',help='Worker path, strength and fold/branch mode. Repeat to stack')
            plan.add_argument('--spectral',choices=('off','on','speed'))
            plan.add_argument('--snapback',choices=('off','on'))
            plan.add_argument('--face-target',choices=('reference','center','largest'))
            plan.add_argument('--face-vae',choices=('fp16','machine'))
            plan.add_argument('--tracking-id',help='Reuse matching FaceFix Pro tracking on this worker')
            plan.add_argument('--max-face-px',type=int)
            plan.add_argument('--crop-mp',type=float)
            plan.add_argument('--crop-scale',type=float)
            plan.add_argument('--blend-px',type=int)
            for key in ('preview-only','split-scenes','vosr2'):plan.add_argument('--'+key,action=argparse.BooleanOptionalAction)
            plan.add_argument('--upscaler',help='For example seedvr2-7b:x2')
            for key in ('control-strength','control-start','control-end'):plan.add_argument('--'+key,type=float)
            plan.add_argument('--anchor-frames',type=int)
            plan.add_argument('--anchor-side',choices=('head','tail'))
            plan.add_argument('--prefix-noise-aug',type=float)
            plan.add_argument('--initial-latent-id',help='Continue from the last 39 frames of this saved H3 latent')
            plan.add_argument('--latent-chain',action=argparse.BooleanOptionalAction)
            plan.add_argument('--keep-latent',action=argparse.BooleanOptionalAction)
            plan.add_argument('--latent',action='append',help='Completed H3 .safetensors file, in playback order')
            plan.add_argument('--latent-upscaler',help='Model or path with optional modifiers. --megapixels caps the final output, :x2 halves the initial width and height.')
            plan.add_argument('--spark-warmup',type=float,help='Stage 2 warmup fraction (0..1)')
            plan.add_argument('--decode-format',choices=('mp4','png','safetensors'))
            def overlap(value):return 'auto' if value=='auto' else int(value)
            plan.add_argument('--decode-overlap',type=overlap)
            plan.add_argument('--join-overlap',dest='decode_overlaps',type=overlap,action='append')
            for key in ('anchor-audio','soft-anchor'):plan.add_argument('--'+key,action=argparse.BooleanOptionalAction)
            plan.add_argument('--aspect-ratio');plan.add_argument('--seed',type=int)
            prompt=plan.add_mutually_exclusive_group();prompt.add_argument('--prompt');prompt.add_argument('--prompt-file',type=Path)
            plan.add_argument('--options-file',type=Path,help='JSON native options merged over --file options')
            plan.add_argument('--audio-mode',choices=('selected','generate','none','forced'))
            plan.add_argument('--visual-draft',action='store_true',default=argparse.SUPPRESS,help='Allow motion, swap and lip drafts with uncaptioned images')
            plan.add_argument('--cpu',action='store_true',default=argparse.SUPPRESS)
            plan.add_argument('--performer',help='Select the motion or swap performer in the built-in prompt')
            plan.add_argument('--pose-priority',action=argparse.BooleanOptionalAction,help='Motion text instruction only (default on)')
            plan.add_argument('--motion-tail',action=argparse.BooleanOptionalAction,help='Continue Motion Control segments from the previous generated tail (default on)')
            plan.add_argument('--align-pose',action='store_true',help='Motion only: queue starting image alignment before enhancement or rendering')
            plan.add_argument('--pose-method',choices=('ideogram','outline','controlnet','h3'),help='Alignment method (default ideogram)')
            plan.add_argument('--pose-hint',help='Optional starting pose instruction')
            plan.add_argument('--enhance',action='store_true',help='Queue VLM enhancement and apply to unchanged drafts for tasks with catalog story_routes')
            plan.add_argument('--enhance-machine',help='VLM machine, defaults to --machine')
            plan.add_argument('--route',help='Enhancement route from catalog story_routes (default auto)')
            notes=plan.add_mutually_exclusive_group()
            notes.add_argument('--brief')
            notes.add_argument('--brief-file',type=Path)
            plan.add_argument('--enqueue',action='store_true',help='Queue renders only after requested preparation succeeds')
            vram_flags(plan)
            for name in ('get', 'enqueue', 'cancel', 'delete'):
                sub.add_parser(name).add_argument('id')
            sub.add_parser('reorder').add_argument('ids', nargs='+')
        if family == 'jobs':
            align=sub.add_parser('align-pose');pose_flags(align)
            align.add_argument('--revision',required=True,type=int)
            switch=sub.add_parser('pose-image');switch.add_argument('id')
            switch.add_argument('--revision',required=True,type=int)
            switch.add_argument('--choice',required=True,choices=('original','aligned'))
            clone=sub.add_parser('regenerate',help='Create an editable draft by default')
            clone.add_argument('id');clone.add_argument('--same-seed',action='store_true');clone.add_argument('--enqueue',action='store_true')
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
                elif args.action=='align-pose':
                    op=op.replace('-','_')
                    payload=pose_request(args,data,args.port)
                elif args.action=='pose-image':
                    op='jobs.pose_image';payload.update(revision=args.revision,choice=args.choice)
                elif args.action=='regenerate':
                    payload.update(same_seed=args.same_seed,enqueue=args.enqueue)
                elif args.action=='h3-models':op='machines.h3_models'
                elif args.action=='profile-models':op='machines.profile_models'
                elif args.action=='set-default-vram':
                    op='machines.set_default_vram'
                    payload['vram_gb']=args.vram_gb
                elif args.action=='set-comfy-root':
                    op='machines.set_comfy_root'
                    if not args.clear and not args.path.strip():raise ValueError('Use --clear to remove the path')
                    payload['comfy_root']='' if args.clear else args.path
                elif args.action in ('enhance','apply-enhancements'):
                    op=op.replace('-','_')
                    if args.ids:payload['ids']=args.ids
                    if args.action=='enhance':
                        payload['route']=args.route
                        payload['auto_apply']=not args.review_only
                        if args.auto_enqueue:payload['auto_enqueue']=True
                        if args.machine:payload['machine']=args.machine
                        if args.brief or args.brief_file:
                            payload['brief']=args.brief_file.read_text(encoding='utf-8-sig') if args.brief_file else args.brief
                elif args.action=='plan':
                    payload=plan_request(args)
                    phase,options=plan_followup(args,payload)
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
                elif args.action=='pack':
                    payload.update(name=args.name,category=args.category,paths=[str(p.expanduser().resolve()) for p in args.paths])
                elif args.action in ('rename','copy'):
                    payload.update(name=args.name,revision=args.revision)
                elif args.action == 'delete' and args.command=='assets':payload['revision']=args.revision
                elif args.action == 'clear-completed':
                    op = 'batches.clear_completed'
                elif args.action in ('add','import'):
                    op='assets.import'
                    payload.update(path=str(Path(args.path).expanduser().resolve()), category=args.category)
                    for field in ('description','scene'):
                        source=getattr(args,field+'_file')
                        value=source.read_text(encoding='utf-8-sig') if source else getattr(args,field)
                        if value is not None:payload[field]=value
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
            if args.command=='assets' and args.action=='read' and args.output and 'pack' in result['info']:
                from .packs import archive
                target=args.output.expanduser().absolute()
                if target.suffix.lower()!='.zip':raise ValueError('Use a new .zip file for the entire pack')
                with target.open('xb') as dest:
                    try:
                        archive(data,result,dest)
                    except BaseException:
                        dest.close()
                        target.unlink(missing_ok=True)
                        raise
                result['output']=str(target)
            elif args.command=='assets' and args.action=='read' and args.output:
                from .agent import blob_name
                import hashlib
                source=data/'blobs'/blob_name(result['blob'])
                target=args.output.expanduser().absolute()
                with source.open('rb') as src, target.open('xb') as dest:
                    try:
                        digest=hashlib.sha256()
                        while chunk:=src.read(1<<20):
                            digest.update(chunk)
                            dest.write(chunk)
                        dest.flush()
                        if digest.hexdigest()!=result['sha256']:raise ValueError('Managed file checksum mismatch')
                    except BaseException:
                        dest.close()
                        target.unlink(missing_ok=True)
                        raise
                result['output']=str(target)
            if args.command=='batches' and args.action=='plan' and phase:
                try:
                    if phase=='align_pose':
                        options['revisions']={j['id']:j['revision'] for j in result['jobs']}
                    worker=call(data,args.port,'batches.'+phase,dict(options,id=result['id']))
                    if phase=='enqueue':
                        result=worker
                    else:
                        result['preparation']=dict(phase=phase,batch_id=worker['id'],auto_enqueue=args.enqueue)
                except Exception as exc:
                    print(json.dumps({'error':str(exc),'batch_id':result['id'],'phase':phase,'hint':'Inspect this batch before retrying; do not create a duplicate plan.'},ensure_ascii=False),file=sys.stderr)
                    return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
