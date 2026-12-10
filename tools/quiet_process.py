"""Subprocess API for noninteractive Tela workers, with no Windows console UI.

Keep this policy at the process boundary so thumbnails, SSH polling and nested
render/VLM tools all behave the same. POSIX options are passed through unchanged.
"""
import os
import subprocess as _subprocess


def options(kwargs):
    result = dict(kwargs)
    if os.name == 'nt':
        result['creationflags'] = result.get('creationflags', 0) | _subprocess.CREATE_NO_WINDOW
        info = result.get('startupinfo') or _subprocess.STARTUPINFO()
        info.dwFlags |= _subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = _subprocess.SW_HIDE
        result['startupinfo'] = info
    return result


class Popen(_subprocess.Popen):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **options(kwargs))


def run(*args, **kwargs):
    return _subprocess.run(*args, **options(kwargs))


def check_output(*args, **kwargs):
    return _subprocess.check_output(*args, **options(kwargs))


def check_call(*args, **kwargs):
    return _subprocess.check_call(*args, **options(kwargs))


def __getattr__(name):
    return getattr(_subprocess, name)
