"""Writable application paths are independent of the installed Python package."""
import os
from pathlib import Path


def app_home():
    if os.environ.get('TELA_HUB_HOME'):
        return Path(os.environ['TELA_HUB_HOME']).expanduser().resolve()
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / 'pyproject.toml').is_file():
        return checkout
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'TelaHub'
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'tela-hub'


def engine_home():
    return Path(os.environ.get('TELA_ENGINE_HOME', app_home().parent / 'tela')).expanduser().resolve()
