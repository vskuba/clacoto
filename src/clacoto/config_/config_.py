"""Reading the environment: the base `.env` layer and the machine overlay `.env.local` on top of it.

Search: read the environment, load .env and .env.local, the machine overlay, where is the project root.
"""
import os
from pathlib import Path
from typing import Any

from dotenv import dotenv_values, find_dotenv, set_key

# Two layers: `.env` — the base (on the deploy it is rebuilt from a secret, so
# edits in it are short-lived), `.env.local` — the optional overlay of the developer's machine.
# The overlay goes with `override=True`: it must beat both the value
# from `.env` and the variable that the container was handed by compose's `env_file` —
# otherwise the local ports and accounts in it are pointless. No file (prod) — only one
# layer remains, the behaviour is the same as before.
#
# The project root is taken **from ourselves**, not by walking up from the working directory.
# The layer sits in a project as `<root>/.clacoto/core` (formerly — `<root>/clacoto`),
# so the project root is above it, wherever the process was started from (`config_base_dir`).
# The one exception is a pip install: the layer lies in `site-packages/clacoto`, so its
# place says nothing about the project — there `config_base_dir` delegates to `project_root()`,
# which finds the consumer by `CLACOTO_PROJECT_ROOT` or a marker-bounded walk from the cwd.
#
# It was not always so, and the old way (`find_dotenv(usecwd=True)`) was expensive.
# The walk goes up to the first `.env` met and knows nothing of the repository boundary. In a project
# where there is no `.env` at all (it happens: all configuration is in `.env.local`),
# it went above the root and found a **foreign** `.env` in the home directory: its own
# `.env.local` was not read at all, and a stranger's secret was mixed into the process environment.
# Quietly and without a single error in the journal.
#
# There are two levels of layers. The main one — the project root where clacoto is hooked in
# as a submodule: the keys live there. The backup one — the root of Clacoto itself: only what
# the project did not set is taken from it. A separate clacoto clone (its `.git` —
# a directory, not a submodule file-link) is its own project: above it lies the common clones folder
# (`~/projects`), not the owner, and its `.env` must not be read. A copy without
# `.git` (a container image) — still the root above clacoto (2026-12-07).
# The layer root by this file's place — `project_layer_up` knows both layouts: three
# floors under the repo root in the src/tools layouts, the package directory itself in a
# wheel (`site-packages/clacoto/config_/config.py`), the root in the former flat layout.
# The helper is imported guarded: on the legacy bare-name floors (`.clacoto/core/tools/system/`)
# only this package is on the path, the `clacoto` package is not importable — there the same
# tail rule applies by place. Either way the wheel resolves to the package, never `lib/pythonX`.
_HERE = Path(__file__).resolve()
try:
    from clacoto.project.project import project_layer_up
    _LAYER_UP = project_layer_up(_HERE)
except ImportError:
    _LAYER_UP = 3 if len(_HERE.parts) >= 4 and _HERE.parts[-4] in ('tools', 'src') else 1
ENV_MODULES_DIR = _HERE.parents[_LAYER_UP]


def config_base_dir(modules: Path) -> Path:
    """The project root by the layer root; `.clacoto` — the tools folder, not the root.

    A standalone clone (`.git` a directory) is its own project when run from inside it;
    run from another project (editable install, `PYTHONPATH`) — that project. The submodule
    (`.clacoto/core`, `.git` a file) and the legacy `clacoto/` resolve by place. A pip
    install — the layer inside `site-packages` — resolves through `project_root()`
    (the consumer project by `CLACOTO_PROJECT_ROOT` / cwd), never the distribution folder.

    Search: find the project root, resolve the base dir from the layer, where is the project root.
    """
    if (modules / '.git').is_dir():
        try:
            from clacoto.project.project import project_root_of_checkout
        except ImportError:                             # layer floors not laid — the clone itself
            return modules
        return project_root_of_checkout(modules)        # the clone, or the project borrowing it
    if modules.name == 'core' and modules.parent.name == '.clacoto':
        return modules.parent.parent
    try:
        from clacoto.project.project import project_path_in_install, project_root
    except ImportError:                                 # layer floors not laid — the positional rule
        return modules.parent
    if project_path_in_install(modules):
        return project_root()
    return modules.parent


ENV_BASE_DIR = config_base_dir(ENV_MODULES_DIR)
ENV_PATH = str(ENV_BASE_DIR / '.env')
ENV_LOCAL_PATH = str(ENV_BASE_DIR / '.env.local')





def config_get(key: str, default: str = '') -> Any:
    """
    Returns the configs by key from .env (the value from .env.local, if it is there)
    """
    return os.getenv(key.upper(), default)


def config_env(root: str) -> dict:
    """
    The environment of **another** checkout: `.env` plus `.env.local`, without touching `os.environ`.

    Needed for tools aimed at a neighbouring project: the addresses and accounts there
    are their own, and the process stands in its own environment.

    ⚠ No `load_dotenv()`: it would mix foreign secrets into `os.environ`,
    and from that moment `config_get` would answer with the neighbour's values instead of its own —
    the same trap described in the header about the stranger `.env`.
    """
    values = {}
    for name in ('.env', '.env.local'):
        for key, value in dotenv_values(str(Path(root) / name)).items():
            if value is not None:
                values[key.upper()] = value
    return values


def config_setting(key: str, default: str = '', root: str = '') -> str:
    """
    One environment variable, if wanted — from another checkout.

    Without `root` — the previous `config_get` behaviour: the process environment, where
    the variable could have come even from compose. With `root` — only the `.env` and
    `.env.local` files of that checkout: this process's environment is foreign to it, and its own
    variable with the same name would otherwise overwrite the neighbour's.
    """
    if not root:
        return str(config_get(key, default))
    return str(config_env(root).get(key.upper(), default))


def config_update_and_save(key: str, value: Any):
    """
    Saves the config by key and value into .env

    We write into the base layer. If this same key is overridden in `.env.local`, after
    a process restart the overlay's value will come back, not the saved one — the edit
    must be made in the overlay itself.

    The file may not exist (the project keeps everything in the overlay): `set_key` creates it itself,
    so there is no separate check here. `find_dotenv` remains the backup address
    for the case when the module is hooked in not from the project root.
    """
    set_key(ENV_PATH or find_dotenv(), key.upper(), value)
    os.environ[key.upper()] = value


# ------------------------------------------------------------------- private functions

def _config_layers() -> tuple:
    """The `.env` and `.env.local` layers of the project; the keys the project did not set in either — from the Clacoto root."""
    def read(root: Path) -> tuple:
        return tuple({k: v for k, v in dotenv_values(str(root / name)).items() if v is not None}
                     if (root / name).is_file() else {} for name in ('.env', '.env.local'))
    base, local = read(ENV_BASE_DIR)
    if ENV_BASE_DIR != ENV_MODULES_DIR:
        own = set(base) | set(local)
        fb_base, fb_local = read(ENV_MODULES_DIR)
        base = {**{k: v for k, v in fb_base.items() if k not in own}, **base}
        local = {**{k: v for k, v in fb_local.items() if k not in own}, **local}
    return base, local


# `.env` does not override the process environment (compose `env_file`), `.env.local` — overrides.
# The project's machine file `.clacoto/.env` (its own loader `config_local`) goes on top of the
# app layers but under the variables the process was started with: the keys it names are
# the project's machine settings, so the app's `.env`/`.env.local` stay their fallback.
_startup = dict(os.environ)
try:
    from .config_local import config_local_values       # relative: the same in a flat legacy copy
    _machine = config_local_values()
except Exception:  # noqa: BLE001 — without dotenv or a resolvable root the app layers stand alone
    _machine = {}
_base, _local = _config_layers()
for _key, _value in _base.items():
    os.environ.setdefault(_key, _value)
os.environ.update(_local)
for _key, _value in _machine.items():
    if _key not in _startup:
        os.environ[_key] = _value