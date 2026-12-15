"""The machine's own settings: one untracked file outside the repo, the real environment on top.

`~/.config/clacoto/local.env` (KEY=VALUE) holds what is specific to this machine — the
Chrome profile, the session wrapper, the local model's address and key. The repository
names none of it: code asks here, and a real environment variable always wins over the
file, so a deployment can override any single setting without editing the file.

The file is deliberately NOT in the repo (a public repo must not carry the machine's
names) and NOT created by the code: the owner writes it once. Without it every reader
falls back to its own generic detection — the environment, then a shape or a folder the
machine already keeps — so an old deployment works untouched. Legacy env names and
legacy config files are read by `ai_.ai_local` through the same generic rule.
"""
import os
from pathlib import Path

from dotenv import dotenv_values

# Explicit path override; without it the file lives under the user's config directory.
CONFIG_LOCAL_ENV = 'CLACOTO_LOCAL_ENV'
CONFIG_LOCAL_DEFAULT = '~/.config/clacoto/local.env'


def config_local_path() -> str:
    """Where the machine file lies: the override variable, else `~/.config/clacoto/local.env`."""
    return os.environ.get(CONFIG_LOCAL_ENV) or os.path.expanduser(CONFIG_LOCAL_DEFAULT)


def config_local_values() -> dict:
    """KEY=VALUE of the machine file, keys uppercased; an absent file is an empty dict.

    The real environment is NOT merged here — `config_local_get` layers it on top, and
    `ai_.ai_local` merges it with the legacy files in its own order.
    """
    spot = Path(config_local_path())
    if not spot.is_file():
        return {}
    return {key.upper(): value for key, value in dotenv_values(str(spot)).items()
            if value is not None}


def config_local_get(key: str, default: str = '') -> str:
    """One setting: the real environment first, then the machine file, then the default."""
    key = key.upper()
    return os.environ.get(key) or config_local_values().get(key) or default
