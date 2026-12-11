"""Stable logical artifact names with a flat, backwards-compatible archive."""
from pathlib import Path
import os
import logging
import threading

from .agent import digest, safe_id, linked

NAMES = ('output.mp4', 'output.png', 'output.wav', 'output.safetensors', 'comparison.mp4')
_lock = threading.RLock()


def result_path(data, job, name):
    key = safe_id(job)
    if name not in NAMES:
        raise ValueError('Unknown result')
    root = Path(data) / 'results'
    target = root / (key + ('_compare.mp4' if name == 'comparison.mp4' else Path(name).suffix))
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
