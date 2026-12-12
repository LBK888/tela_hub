"""The complete UI/CLI operation contract."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from .core import Hub, REPO
from .transport import check_machine
from .artifacts import NAMES, result_path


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

    def operations(self, a):
        h = self.hub
        return {
            'capabilities': self.capabilities,
            'catalog': lambda: __import__('tela_hub.catalog',fromlist=['catalog']).catalog(),
            'state': lambda: {'machines': h.machines(), 'batches': h.batches(),
                             'assets': h.asset_counts()},
            'machines.list': h.machines,
            'machines.save': lambda: h.machine_save(a['config']),
            'machines.check': lambda: check_machine(h, a['id']),
            'machines.pause': lambda: h.pause(a['id'], a['paused']),
            'maintenance.prepare': lambda: h.maintenance_prepare(a['kind'],a['machine'],a.get('options',{})),
            'maintenance.enqueue': lambda: h.maintenance_enqueue(a['id']),
            'models.check': lambda: h.maintenance_prepare('install_models',a['machine'],{'models':a.get('models')}),
            'assets.list': lambda: filter_list(h.assets(a.get('category')), a),
            'assets.get': lambda: h.asset(a['id']),
            'assets.import': lambda: h.asset_import(a['path'], a['category'], a.get('name')),
            'assets.scan': lambda: h.import_folder(a.get('root') or h.machine('local')['root']),
            'assets.edit': lambda: h.asset_edit(a['id'], a['revision'], a['description'], a.get('scene', '')),
            'assets.rename': lambda: h.asset_rename(a['id'], a['revision'], a['name']),
            'assets.delete': lambda: h.asset_delete(a['id'],a['revision']),
            'assets.plan_missing_prompts': lambda: h.plan_missing_prompts(a),
            'batches.list': lambda: filter_list(h.batches(), a),
            'batches.plan': lambda: h.plan(a),
            'batches.enhance': lambda: h.enhance(a['id'],route=a.get('route','auto'),ids=a.get('ids'),machine=a.get('machine'),brief=a.get('brief',''),auto_apply=a.get('auto_apply',True)),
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
            'jobs.import_refmod': lambda: h.import_refmod(a['id'], a.get('name')),
            'jobs.import_result': lambda: h.import_result(a['id'],a['name'],a.get('category'),a.get('artifact')),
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
        return {'schema_version':1, 'operations':{name:OPERATIONS[name] for name in self.operations({})},
                'catalog':catalog(), 'external_files':{'operation':'batches.plan','fields':FILE_FIELDS,'path_base':'absolute paths on the Hub host; CLI JSON paths resolve relative to the request file','imports':'managed, deduplicated copies; existing asset ID arrays can be mixed with files'}, 'transport':{'cli':'tela-hub call OP --file request.json',
                'stdin':'tela-hub call OP @-', 'http':'POST /api/call',
                'authentication':'X-Hub-Token from loopback /api/bootstrap'},
                'errors':{'cli_exit':1,'format':{'error':'message'},'optimistic_lock':'Use the latest revision when editing assets/jobs'}}

    def call(self, op, args=None):
        if args is not None and not isinstance(args,dict): raise ValueError('Request arguments must be a JSON object')
        operations = self.operations(args or {})
        if op not in operations:
            raise ValueError('Unknown operation: ' + op)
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
        items=[x for x in items if term in x.get('name','').casefold() or term in x['id'].casefold()]
    if args.get('newest'):
        if items and 'completed_at' in items[0]:
            items=sorted(items,key=lambda b:(b['completed_at'] or b['created'],b['created']),reverse=True)
        else:
            items=list(reversed(items))
    offset=args.get('offset') or 0
    return items[offset:None if args.get('limit') is None else offset+args['limit']]
