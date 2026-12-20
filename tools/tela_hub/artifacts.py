"""Stable logical artifact names with a flat, backwards-compatible archive."""
from pathlib import Path
import os
import logging
import threading

from .agent import digest, safe_id, linked

NAMES = ('output.mp4', 'output.png', 'output.wav', 'output.safetensors', 'comparison.mp4', 'mask.mp4')
_lock = threading.RLock()


def result_path(data, job, name):
    key = safe_id(job)
    if name not in NAMES:
        raise ValueError('Unknown result')
    root = Path(data) / 'results'
    target = root / (key + {'comparison.mp4':'_compare.mp4','mask.mp4':'_mask.mp4'}.get(name,Path(name).suffix))
    legacy = root / key / name
    with _lock:
        if linked(target) or linked(legacy.parent) or linked(legacy):
            raise ValueError('Result archive contains a symbolic link')
        if legacy.is_file():
            if target.exists():
                if digest(target) != digest(legacy):
                    raise ValueError('Result archive conflict; both copies have been preserved: ' + key)
                legacy.unlink()
            else:
                os.replace(legacy, target)
            try:
                legacy.parent.rmdir()
            except OSError:
                pass
    return target


def verified(path, metadata):
    return (path.is_file() and path.stat().st_size == metadata['bytes']
            and digest(path) == metadata['sha256'])


def recover_comparison(hub, key):
    """Repair only a missing derivative. Do not dispatch or modify a frozen worker."""
    import tempfile
    import time
    from . import agent
    from .core import encode, media_info
    with hub.lifecycle_lock:
        job = hub.job(key)
        cfg = job['config']
        remote = job.get('remote') or {}
        files = remote.get('files', {})
        main = result_path(hub.data, key, 'output.mp4')
        target = result_path(hub.data, key, 'comparison.mp4')
        if (job['status'] != 'failed' or not cfg.get('source') or cfg['kind']=='lip'
                or 'output.mp4' not in files or not verified(main, files['output.mp4'])
                or 'comparison.mp4' in files or target.exists()):
            raise ValueError('Requires a failed comparison with verified main output and no existing comparison')
        source = hub.data/'blobs'/cfg['source']['blob']
        if not source.is_file() or not any(s['codec_type']=='video' for s in media_info(source)['streams']):
            raise ValueError('Source video unavailable')
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            pending = Path(temp)/'comparison.mp4'
            agent.comparison(source,main,pending,hub.data/'logs'/(key+'.log'))
            if not any(s['codec_type']=='video' for s in media_info(pending)['streams']):
                raise ValueError('Invalid comparison video')
            files['comparison.mp4'] = dict(bytes=pending.stat().st_size,sha256=digest(pending))
            remote.update(status='succeeded', recovered_error=job['error'], error=None)
            with hub.db(True) as db:
                if db.execute('SELECT 1 FROM cleanups WHERE batch=?',(job['batch'],)).fetchone():
                    raise ValueError('Batch cleanup in progress')
                if not db.execute("""UPDATE jobs SET status='succeeded',remote=?,error=NULL,updated=?
                        WHERE id=? AND status='failed' AND revision=?""",
                        (encode(remote),time.time(),key,job['revision'])).rowcount:
                    raise ValueError('Job changed during repair')
                db.execute("""UPDATE batches SET status='succeeded',completed_at=? WHERE id=? AND status='failed'
                    AND NOT EXISTS(SELECT 1 FROM jobs WHERE batch=? AND status!='succeeded' AND skipped=0)""",
                    (time.time(),job['batch'],job['batch']))
                # Never overwrite another collector's result. Windows rename is exclusive.
                if os.name == 'nt':
                    agent.retry_share(os.rename,pending,target)
                else:
                    os.link(pending,target)
    return hub.job(key)


def migrate_results(data):
    root = Path(data) / 'results'
    for folder in root.iterdir():
        if folder.is_dir():
            try:
                safe_id(folder.name)
            except ValueError:
                continue
            for name in NAMES:
                try:
                    result_path(data, folder.name, name)
                except ValueError as exc:
                    logging.warning('Result migration preserved conflicting files: %s',exc)
