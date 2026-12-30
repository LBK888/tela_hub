"""The complete UI/CLI operation contract."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from .core import Hub, REPO
from . import studio, stories, story_flow, bridge, comfy_job
from .transport import check_machine, Transport
from .artifacts import NAMES, result_path, recover_comparison


SAMPLES = REPO / 'samples' / 'my_asset'
KYOTO = {'images':'lady.png', 'videos':'kyoto_fpv.mp4', 'audio':'lady_voice.wav'}


def has_example():
    return all((SAMPLES / name).is_file() for name in (*KYOTO.values(), 'prompt.txt'))


def kyoto_draft(h, machine):
    if not has_example():
        raise ValueError('Missing samples/my_asset. Use a full Tela Hub checkout.')
    m=h.machine(machine)
    options={'audio':'generate'}
    # Only use the checkout's example preset on the stock local installation.
    # A remote worker cannot read a Hub-local path, and merged weights need their own sampler.
    if m['transport']=='local' and not m.get('model_policy'):
        preset=Path(m['preset'])
        if (preset==REPO/'local_config/default.txt' and preset.is_file() and
                'checkpoint=minimax_h3_ref2va_pruned_int8_convrot.safetensors' in preset.read_text(encoding='utf-8-sig').splitlines()):
            options['preset']=str(SAMPLES.parent/'kyoto-pika.txt')
    return h.plan(dict(kind='multi_reference', machine=machine, name='Kyoto · FPV',
                       seconds=20, aspect_ratio='16:9', megapixels=0.3, seed=1727147083,
                       options=options,
                       files={role:str(SAMPLES / name) for role,name in KYOTO.items()},
                       prompt=(SAMPLES / 'prompt.txt').read_text(encoding='utf-8-sig')))


def startup_file():
    if os.name != 'nt':
        raise ValueError('Hub login startup is supported on Windows')
    return Path(os.environ['APPDATA']) / 'Microsoft/Windows/Start Menu/Programs/Startup/Tela Hub.vbs'


def autostart(action, data, port):
    path = startup_file()
    if action == 'enable':
        pythonw = Path(sys.executable).with_name('pythonw.exe')
        if not pythonw.exists():
            raise ValueError('pythonw.exe is required for hidden login startup')
        import subprocess
        command = subprocess.list2cmdline([str(pythonw), '-m', 'tela_hub', '--data', str(data), '--port', str(port), 'serve'])
        path.write_text('Set shell = CreateObject("WScript.Shell")\r\nshell.Run "' + command.replace('"', '""') + '", 0, False\r\n', encoding='utf-16')
    elif action == 'disable':
        path.unlink(missing_ok=True)
    elif action != 'status':
        raise ValueError('Use enable, disable or status')
    return {'enabled': path.exists(), 'path': str(path), 'starts': 'Windows user login'}


class Service:
    def __init__(self, hub, port=8765):
        self.hub = hub
        self.port = port

    def request_idle_restart(self):
        """Ask the existing supervisor to reload an updated source checkout."""
        with self.hub.db(True) as db:
            # Paused groups remain running between jobs. Never interrupt a live worker.
            if (db.execute("SELECT 1 FROM settings WHERE key LIKE 'once:%'").fetchone()
                or db.execute("""SELECT 1 FROM batches b LEFT JOIN machines m ON m.id=b.machine
                    WHERE b.status='cancelling' OR (b.status IN ('running','queued') AND COALESCE(m.paused,0)=0)""").fetchone()
                or db.execute("SELECT 1 FROM jobs WHERE status NOT IN ('draft','queued','succeeded','failed','cancelled')").fetchone()
                or db.execute("SELECT 1 FROM story_runs WHERE phase IN ('planning','binding','blueprint','joining')").fetchone()
                or db.execute("SELECT 1 FROM cleanups WHERE status='pending'").fetchone()):
                raise ValueError('Wait for current work before restarting Hub')
            db.execute("INSERT OR REPLACE INTO settings VALUES('restart_requested','1')")
        return {'requested':True}

    def lora_models(self,key):
        m=self.hub.machine(key)
        if m['transport']=='local':
            from .model_store import lora_models
            return lora_models(m)
        transport=Transport(m,self.hub.data)
        transport.deploy()
        return transport.rpc(dict(action='lora_models',machine=m))

    def h3_models(self,key,profiles=False):
        m=self.hub.machine(key)
        action='profile_models' if profiles else 'h3_models'
        if m['transport']=='local':
            from .model_store import h3_models,profile_models
            return profile_models(m) if profiles else h3_models(m)
        transport=Transport(m,self.hub.data)
        transport.deploy()
        return transport.rpc(dict(action=action,machine=m))

    def checked_settings(self, saved):
        check_machine(self.hub,saved['id'],automatic=True)
        return saved

    def operations(self, a):
        from . import packs
        h = self.hub
        return {
            'capabilities': self.capabilities,
            'hub.shutdown': lambda: h.shutdown(a.get('confirm')),
            'hub.restart_idle': self.request_idle_restart,
            'batches.bulk': lambda: studio.bulk(h,a),
            'jobs.regenerate': lambda: studio.regenerate(h,a),
            'batches.align_pose': lambda: __import__('tela_hub.pose_alignment',fromlist=['schedule_batch']).schedule_batch(h,a),
            'jobs.pose_image': lambda: __import__('tela_hub.pose_alignment',fromlist=['choose_image']).choose_image(h,a),
            'jobs.align_pose': lambda: __import__('tela_hub.pose_alignment',fromlist=['schedule']).schedule(h,a),
            'media.notes': lambda: studio.notes(h,a),
            'assets.usage': lambda: studio.usage(h,a['id']),
            'assets.hide_many': lambda: studio.hide_assets(h,a['revisions']),
            'issues.dismiss': lambda: studio.dismiss(h,a),
            'gallery.recycle': lambda: studio.recycle_gallery(h,a['ids']),
            'stories.delete': lambda: stories.delete(h,a['revisions']),
            'gallery.list': lambda: studio.gallery(h,a),
            'stories.list': lambda: stories.search(h,a),
            'stories.get': lambda: stories.fetch(h,[a['id']])[0],
            'stories.save': lambda: stories.save(h,a),
            'stories.import': lambda: stories.ingest(h,a),
            'stories.export': lambda: stories.export(h,a),
            'stories.start': lambda: story_flow.start(h,a),
            'stories.runs': lambda: story_flow.runs(h),
            'stories.join': lambda: story_flow.join(h,a['id']),
            'vap.connect': lambda: bridge.connect(a.get('start') is True),
            'comfy.templates': comfy_job.available,
            'comfy.check': lambda: comfy_job.check(h,a),
            'designer.preview': lambda: __import__('tela_hub.designer',fromlist=['preview']).preview(a.get('designer',{}),a.get('references',0)),
            'machines.set_default_vram': lambda: self.checked_settings(h.machine_vram(a['id'],a['vram_gb'])),
            'catalog': lambda: __import__('tela_hub.catalog',fromlist=['catalog']).catalog(),
            'state': lambda: {'machines': h.machines(), 'batches': h.batches(),
                             'assets': h.asset_counts(), 'kyoto_example':has_example(), **studio.overview(h)},
            'machines.loras': lambda: self.lora_models(a['id']),
            'machines.h3_models': lambda: self.h3_models(a['id']),
            'machines.profile_models': lambda: self.h3_models(a['id'],True),
            'machines.list': h.machines,
            'machines.set_comfy_root': lambda: self.checked_settings(h.set_comfy_root(a['id'],a['comfy_root'],a.get('expected'))),
            'machines.save': lambda: self.checked_settings(h.machine_save(a['config'])),
            'machines.check': lambda: check_machine(h, a['id']),
            'batches.run_once': lambda: h.run_once(a['id']),
            'machines.pause': lambda: h.pause(a['id'], a['paused']),
            'maintenance.prepare': lambda: h.maintenance_prepare(a['kind'],a['machine'],a.get('options',{})),
            'maintenance.enqueue': lambda: h.maintenance_enqueue(a['id']),
            'models.check': lambda: h.maintenance_prepare('install_models',a['machine'],{'models':a.get('models')}),
            'assets.list': lambda: filter_list(studio.library(h,a.get('category')), a),
            'assets.get': lambda: h.asset(a['id']),
            'assets.read': lambda: h.asset_read(a['id']),
            'assets.pack': lambda: packs.create(h,a['paths'],a['category'],a['name'],a.get('description'),a.get('scene','')),
            'assets.copy': lambda: packs.copy_pack(h,a['id'],a['revision'],a['name']),
            'assets.import': lambda: h.asset_import(a['path'], a['category'], a.get('name'),
                                                   description=a.get('description'),scene=a.get('scene')),
            'assets.scan': lambda: h.import_folder(a.get('root') or h.machine('local')['root']),
            'assets.edit': lambda: h.asset_edit(a['id'], a['revision'], a['description'], a.get('scene', '')),
            'assets.rename': lambda: h.asset_rename(a['id'], a['revision'], a['name']),
            'assets.delete': lambda: h.asset_delete(a['id'],a['revision']),
            'assets.plan_missing_prompts': lambda: h.plan_missing_prompts(a),
            'batches.list': lambda: filter_list(h.batches(), a),
            'batches.kyoto': lambda: kyoto_draft(h,a['machine']),
            'batches.plan': lambda: h.plan(a),
            'batches.enhance': lambda: h.enhance(a['id'],route=a.get('route','auto'),ids=a.get('ids'),machine=a.get('machine'),brief=a.get('brief',''),auto_apply=a.get('auto_apply',True),auto_enqueue=a.get('auto_enqueue',False)),
            'batches.apply_enhancements': lambda: h.apply_enhancements(a['id'],a.get('ids'),a.get('workers')),
            'batches.resources': lambda: h.batch_resources(a['id'],a['vram_gb']),
            'batches.get': lambda: h.batch(a['id']),
            'batches.enqueue': lambda: h.enqueue(a['id']),
            'batches.reorder': lambda: h.reorder(a['ids']),
            'batches.cancel': lambda: h.cancel(a['id']),
            'batches.delete': lambda: h.cancel(a['id'], delete=True),
            'batches.clear_completed': h.clear_completed,
            'jobs.get': lambda: h.job(a['id']),
            'jobs.edit': lambda: h.job_edit(a['id'], a['revision'], a.get('prompt'), a.get('seed'), a.get('shots'), **({'vram_gb':a['vram_gb']} if 'vram_gb' in a else {})),
            'jobs.skip': lambda: h.job_stop(a['id'],a['revision']),
            'jobs.cancel': lambda: h.job_stop(a['id'],a['revision'],active=True),
            'jobs.retry': lambda: h.retry(a['id']),
            'jobs.compare': lambda: recover_comparison(h,a['id']),
            'jobs.import_refmod': lambda: h.import_refmod(a['id'], a.get('name')),
            'jobs.import_result': lambda: h.import_result(a['id'],a['name'],a.get('category'),a.get('artifact'),task_only=a.get('task_only',False)),
            'jobs.logs': lambda: h.logs(a['id'], a.get('offset', 0)),
            'jobs.results': lambda: {'job': h.job(a['id']), 'files': [
                str(path) for name in NAMES
                if (path := result_path(h.data, a['id'], name)).is_file()]},
            'autostart': lambda: autostart(a.get('action', 'status'), h.data, self.port),
        }

    def capabilities(self):
        from .contract import OPERATIONS
        from .catalog import catalog
        from .external_inputs import FILE_FIELDS
        from .core import CATEGORIES
        return {'schema_version':1, 'asset_categories':{key:sorted(ext) for key,ext in CATEGORIES.items()}, 'operations':{name:OPERATIONS[name] for name in self.operations({})},
                'catalog':catalog(), 'external_files':{'operation':'batches.plan','fields':FILE_FIELDS,'path_base':'absolute paths on the Hub host; CLI JSON paths resolve relative to the request file','imports':'managed, deduplicated copies; existing asset ID arrays can be mixed with files'}, 'transport':{'cli':'tela-hub call OP --file request.json',
                'plan_cli':{'enhance':'batches plan --enhance [--enhance-machine ID] [--route ROUTE] [--brief TEXT] for tasks with story_routes',
                            'target_segments':'native_long_video: --target-segments N (optional). Inspect jobs[].window_plan for actual count and timing.',
                            'align_pose':'motion only: --align-pose [--pose-method METHOD] [--pose-hint TEXT] before enhancement. --[no-]pose-priority controls text only',
                            'enqueue':'--enqueue schedules rendering after requested preparation succeeds. Poll batches.get on the returned id.'},
                'stdin':'tela-hub call OP @-', 'http':'POST /api/call',
                'authentication':'X-Hub-Token from loopback /api/bootstrap'},
                'errors':{'cli_exit':1,'format':{'error':'message'},'optimistic_lock':'Use the latest revision when editing assets/jobs'}}

    def call(self, op, args=None):
        if args is not None and not isinstance(args,dict): raise ValueError('Request arguments must be a JSON object')
        operations = self.operations(args or {})
        if op not in operations:
            raise ValueError('Unknown operation: ' + op)
        if self.hub.closing.is_set():
            from .contract import OPERATIONS
            if OPERATIONS[op]['mutates'] and op!='hub.shutdown':
                raise ValueError('Hub is shutting down')
        return operations[op]()


def filter_list(items, args):
    """Optional agent-side paging; unfiltered clients keep the original list shape."""
    for key in ('offset','limit'):
        value=args.get(key)
        if value is not None and (isinstance(value,bool) or not isinstance(value,int) or value<0):
            raise ValueError(key+' must be a nonnegative integer')
    for key in ('status','machine'):
        if args.get(key) is not None: items=[x for x in items if x.get(key)==args[key]]
    if args.get('search'):
        term=str(args['search']).casefold()
        def matches(item):
            notes=item.get('notes') or {}
            values=[item.get('name'),item['id'],item.get('description'),item.get('scene'),notes.get('tags'),notes.get('collection')]
            return any(term in str(value).casefold() for value in values if value)
        items=[x for x in items if matches(x)]
    if args.get('newest'):
        if items and 'completed_at' in items[0]:
            items=sorted(items,key=lambda b:(b['completed_at'] or b['created'],b['created']),reverse=True)
        else:
            items=list(reversed(items))
    offset=args.get('offset') or 0
    return items[offset:None if args.get('limit') is None else offset+args['limit']]
