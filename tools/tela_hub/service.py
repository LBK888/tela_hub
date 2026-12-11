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

    def call(self, op, args=None):
        a = args or {}
        h = self.hub
        operations = {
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
            'assets.list': lambda: h.assets(a.get('category')),
            'assets.get': lambda: h.asset(a['id']),
            'assets.import': lambda: h.asset_import(a['path'], a['category']),
            'assets.scan': lambda: h.import_folder(a.get('root') or h.machine('local')['root']),
            'assets.edit': lambda: h.asset_edit(a['id'], a['revision'], a['description'], a.get('scene', '')),
            'assets.rename': lambda: h.asset_rename(a['id'], a['revision'], a['name']),
            'assets.delete': lambda: h.asset_delete(a['id'],a['revision']),
            'assets.plan_missing_prompts': lambda: h.plan_missing_prompts(a),
            'batches.list': h.batches,
            'batches.plan': lambda: h.plan(a),
            'batches.get': lambda: h.batch(a['id']),
            'batches.enqueue': lambda: h.enqueue(a['id']),
            'batches.reorder': lambda: h.reorder(a['ids']),
            'batches.cancel': lambda: h.cancel(a['id']),
            'batches.delete': lambda: h.cancel(a['id'], delete=True),
            'batches.clear_completed': h.clear_completed,
            'jobs.get': lambda: h.job(a['id']),
            'jobs.edit': lambda: h.job_edit(a['id'], a['revision'], a.get('prompt'), a.get('seed'), a.get('shots')),
            'jobs.retry': lambda: h.retry(a['id']),
            'jobs.import_refmod': lambda: h.import_refmod(a['id'], a.get('name')),
            'jobs.import_result': lambda: h.import_result(a['id'],a['name'],a.get('category'),a.get('artifact')),
            'jobs.logs': lambda: h.logs(a['id'], a.get('offset', 0)),
            'jobs.results': lambda: {'job': h.job(a['id']), 'files': [
                str(path) for name in NAMES
                if (path := result_path(h.data, a['id'], name)).is_file()]},
            'autostart': lambda: autostart(a.get('action', 'status'), h.data, self.port),
        }
        if op not in operations:
            raise ValueError('Unknown operation: ' + op)
        return operations[op]()
