"""One reconciler per configured host; SQLite claims precede all external work."""
from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
import threading
import time

from .core import Hub, END
from .transport import Transport, check_machine
from .artifacts import NAMES, result_path, verified


class Dispatcher:
    def __init__(self, hub):
        self.hub = hub
        self.stop = threading.Event()
        self.threads = {}

    def start(self):
        threading.Thread(target=self.loop, name='hub-dispatch', daemon=True).start()

    def loop(self):
        from .story_flow import step
        while not self.stop.is_set():
            try:
                if not self.hub.closing.is_set():step(self.hub)
            except Exception:
                logging.exception('Story reconciliation failed')
            try:
                from .pose_alignment import step as align_poses
                if not self.hub.closing.is_set():align_poses(self.hub)
            except Exception:
                logging.exception('Pose alignment reconciliation failed')
            for machine in self.hub.machines():
                key = machine['id']
                if key not in self.threads or not self.threads[key].is_alive():
                    thread = threading.Thread(target=self.host, args=(key,), daemon=True, name='hub-' + key)
                    self.threads[key] = thread
                    thread.start()
            if self.hub.closing.is_set():self.stop.wait(.5)
            else:self.hub.closing.wait(3)

    def host(self, key):
        while not self.stop.is_set():
            job = None
            try:
                if not self.hub.closing.is_set():self.clear_pending(key)
                job = self.hub.claim(key)
                if job:
                    self.tick(job)
            except Exception as exc:
                logging.exception('Host %s reconciliation failed', key)
                if job:
                    # Keep the slot reserved. A timeout does not prove the job failed.
                    self.hub.update_job(job['id'], job['status'], error=str(exc))
                self.stop.wait(7)
            if self.hub.closing.is_set():self.stop.wait(.5)
            else:self.hub.closing.wait(3)

    def tick(self, job):
        config = job['config']
        transport = Transport(config['machine'], self.hub.data)
        log = self.hub.data / 'logs' / (job['id'] + '.log')
        offset = log.stat().st_size if log.exists() else 0
        if job['status'] == 'cancelling' and job.get('remote') is None:
            # The user can cancel during the first upload/deploy, before any
            # agent exists. Install the frozen RPC entry before reconciling it.
            transport.deploy()
        if job['status'] == 'starting':
            # Idempotent deploy/upload/launch can be repeated after any lost reply.
            transport.deploy()
            names = [a['blob'] for a in config['images']]
            names += [a['blob'] for a in config.get('asset_map',{}).values()]
            if config.get('source'):
                names += [config['source']['blob']]
            transport.upload(list(dict.fromkeys(names)))
            if self.hub.closing.is_set():return
            transport.rpc({'action': 'launch', 'id': job['id'], 'config': self.agent_config(config)})
        snapshot = transport.rpc({'action': 'snapshot', 'id': job['id'], 'offset': offset, 'log_limit': 1 << 20})
        if job['status'] == 'cancelling':
            if snapshot['status'] == 'missing':
                self.hub.update_job(job['id'], 'cancelled', snapshot)
                return
            if snapshot['status'] not in END:
                transport.rpc({'action': 'cancel', 'id': job['id']})
        if snapshot['status']=='missing' and job.get('remote',{}):
            previous=job['remote'] or {}
            if previous.get('status') in END:
                # Deleting remote artifacts must never silently rerender a known
                # completed task. Validate recovered copies or report the loss.
                valid=all(verified(result_path(self.hub.data,job['id'],name),meta)
                          for name,meta in previous.get('files',{}).items())
                if valid:
                    snapshot=dict(previous,log='',offset=offset,log_bytes=offset,remote_removed=True)
                else:
                    self.hub.update_job(job['id'],'failed',previous,'Remote artifacts were removed before collection; restore them or explicitly retry to regenerate.')
                    return
            elif previous.get('status') not in (None,'missing'):
                self.hub.update_job(job['id'],'failed',previous,'Remote job state was removed. Restore it or explicitly retry; automatic regeneration is disabled.')
                return
        if snapshot['status'] in ('missing', 'interrupted') and job['status'] != 'cancelling':
            # A restarted OS has no agent/child. Same job identity resumes its segments.
            if self.hub.closing.is_set():return
            transport.rpc({'action': 'launch', 'id': job['id'], 'config': self.agent_config(config)})
            return
        raw = base64.b64decode(snapshot.pop('log', ''))
        if raw:
            with log.open('ab') as stream:
                stream.write(raw)
        status = snapshot['status']
        if status in END and snapshot.get('offset', offset + len(raw)) < snapshot.get('log_bytes', 0):
            # A terminal agent can still have more log than fits in one reply.
            # Drain it before releasing this job, including failure/cancel logs.
            self.hub.update_job(job['id'], 'collecting', snapshot, snapshot.get('error'))
            return
        if status in END and snapshot.get('files'):
            self.hub.update_job(job['id'], 'collecting', snapshot)
            for name, metadata in snapshot.get('files', {}).items():
                transport.download(job['id'], name, metadata)
        if status == 'succeeded':
            if config['kind']=='refmod_build':
                asset=self.hub.import_refmod(job['id'],snapshot=snapshot)
                snapshot['refmod_asset_id']=asset['id']
            if snapshot.get('activation'):
                cleanup=None
                with self.hub.db(True) as db:
                    receipt='activation:'+job['id']
                    if not db.execute('SELECT 1 FROM settings WHERE key=?',(receipt,)).fetchone():
                        activation=snapshot['activation']
                        if activation.get('tela') or activation.get('model_profiles'):
                            row=db.execute('SELECT config FROM machines WHERE id=?',(config['machine']['id'],)).fetchone()
                            machine=json.loads(row['config'])
                            if config['kind']=='update_tela' and activation.get('tela') and activation.get('engine_home'):
                                cleanup=dict(action='prune_releases',active=activation,previous=machine.get('tela'),
                                    protected=[r[0] for r in db.execute('''SELECT json_extract(config,'$.machine.tela')
                                        FROM jobs WHERE status NOT IN ('failed','succeeded','cancelled')
                                        UNION SELECT json_extract(config,'$.tela') FROM machines''')])
                            machine.update({k:v for k,v in activation.items() if k in ('tela','engine_home','engine_version','release','model_profiles','env')})
                            if activation.get('tela'):
                                db.execute('UPDATE machines SET config=?,health=NULL,checked=NULL WHERE id=?',(json.dumps(machine),machine['id']))
                            else:db.execute('UPDATE machines SET config=? WHERE id=?',(json.dumps(machine),machine['id']))
                        if activation.get('restart_hub'):
                            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('restart_requested','1'))
                        db.execute('INSERT INTO settings VALUES(?,?)',(receipt,json.dumps(activation)))
                if cleanup:
                    try:snapshot['pruned_releases']=transport.rpc(cleanup)
                    except Exception:logging.exception('Engine updated, but could not prune old installations')
            if config['kind'] in ('install_tela','update_tela','install_models'):
                # Probe the newly activated config, not the maintenance job's frozen one.
                health=check_machine(self.hub,config['machine']['id'],automatic=True)
                snapshot['machine_check']={k:(health or {}).get(k,False) for k in ('ok','vlm_ready')}
        if status in END and snapshot.get('prompts'):
            # A committed receipt prevents reapplying a successful VLM result
            # after a crash between applying descriptions and job completion.
            with self.hub.db(True) as db:
                receipt = 'prompts:' + job['id']
                if not db.execute('SELECT 1 FROM settings WHERE key=?', (receipt,)).fetchone():
                    conflicts = []
                    for item in snapshot['prompts']:
                        if not self.hub.merge_prompt(db, item, config.get('missing_only', False)):
                            conflicts.append(item)
                    db.execute('INSERT INTO settings VALUES(?,?)', (receipt, json.dumps(conflicts)))
                else:
                    conflicts = json.loads(db.execute('SELECT value FROM settings WHERE key=?', (receipt,)).fetchone()[0])
                snapshot['prompt_conflicts'] = conflicts
        if status == 'missing':
            status = 'starting'
        self.hub.update_job(job['id'], status, snapshot, snapshot.get('error'))

    def clear_pending(self, machine):
        with self.hub.db() as db:
            rows=list(db.execute('SELECT c.batch FROM cleanups c JOIN batches b ON b.id=c.batch WHERE b.machine=? AND c.status="pending" ORDER BY c.updated',(machine,)))
        for row in rows[:1]:
            key=row['batch']
            try:
                batch=self.hub.batch(key)
                if batch['status'] not in END or any(j['status'] not in END for j in batch['jobs']):
                    raise ValueError('Group is still active; cleanup refused')
                for job in batch['jobs']:
                    if job['dispatched']:
                        # Use a new management bundle, never overwrite the worker's frozen code.
                        machine=dict(job['config']['machine']);machine.pop('bundle',None)
                        transport=Transport(machine,self.hub.data);transport.deploy()
                        snapshot=transport.rpc({'action':'snapshot','id':job['id']})
                        if snapshot['status'] not in (*END,'missing'):
                            raise ValueError('Remote worker has not stopped; cleanup will retry')
                        files=dict((job.get('remote') or {}).get('files',{}))
                        for name,meta in snapshot.get('files',{}).items():
                            if name in files and files[name]!=meta:
                                raise ValueError('Remote artifact changed after collection; preserving both copies: '+name)
                        files.update(snapshot.get('files',{}))
                        for name,meta in files.items():
                            path=result_path(self.hub.data,job['id'],name)
                            if not path.exists() and (job.get('remote') or {}).get('recycled',{}).get(name)==meta:
                                continue
                            if not verified(path,meta):
                                if path.exists():raise ValueError('Local artifact changed after collection; preserving both copies: '+name)
                                if snapshot['status']=='missing':raise ValueError('Final artifact is missing; cleanup refused')
                                transport.download(job['id'],name,meta)
                        transport.rpc({'action':'cleanup','id':job['id'],'files':files})
                    # Resolve legacy results before discarding any workspace.
                    for name in NAMES:result_path(self.hub.data,job['id'],name)
                    (self.hub.data/'logs'/(job['id']+'.log')).unlink(missing_ok=True)
                with self.hub.db(True) as db:
                    db.execute('UPDATE batches SET deleted=1 WHERE id=?',(key,))
                    for job in batch['jobs']:
                        remote=dict(job.get('remote') or {});remote.pop('progress',None)
                        db.execute('UPDATE jobs SET remote=? WHERE id=?',(json.dumps(remote),job['id']))
                    db.execute('UPDATE cleanups SET status="done",error=NULL,updated=? WHERE batch=?',(time.time(),key))
            except Exception as exc:
                with self.hub.db(True) as db:
                    db.execute('UPDATE cleanups SET error=?,updated=? WHERE batch=?',(str(exc),time.time(),key))

    @staticmethod
    def agent_config(config):
        # VLM filenames are immutable safe IDs; user names never become paths.
        config = dict(config)
        config['images'] = [dict(item, name=item['id'] + Path(item['blob']).suffix) for item in config['images']]
        return config
