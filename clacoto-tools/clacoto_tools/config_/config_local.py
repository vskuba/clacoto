"""The project's machine settings: one gitignored file `<project root>/.clacoto/.env`, the real environment on top.

Search: machine settings file; read .clacoto/.env without python-dotenv; project env
Documentation: config_env
values; lay the machine file with defaults; local model address and key.

`<project root>/.clacoto/.env` (KEY=VALUE, mode 0600) holds what is specific to this
machine and this project — the Chrome profile, the session wrapper, the local model's
addresses and key. It lies next to the layer's own folder `.clacoto/core/`, is excluded
from git (setup appends the line to the project's `.gitignore`) and may carry secrets:
a public repository never names any real machine in it. The layer checkout itself is a
project too, so a standalone clone keeps its settings at `<clone>/.clacoto/.env`.

`CONFIG_LOCAL_KEYS` below is the machine-file slice of the one env registry
(`config_.config_env`, the entries marked `local`) — name, generic default, comment, secret
flag. The template setup writes, the fallbacks the readers answer with and the doctor's rows
all come from it, so the three cannot drift. The generic defaults are loopback values and
empties — what the code itself already falls back to; a real address appears only where a
person put one.

This module is the one loader of that file for the whole layer: `config_local_get`
serves every reader (the project name of the journal, `ai_.ai_local`, the browser tab,
the session wrapper), and `config_.config_` merges the same dict into the environment
for generic `config_get` readers. The reader is stdlib-only: python-dotenv is not a
core dependency, and a consumer venv without it must still import this module.
Precedence everywhere: the real environment variable first, this file second (a value
equal to the generic default reads as unset — it states the default, it is not a choice),
the deprecated fallbacks last — the project's own
`.env`/`.env.local` (`CLACOTO_NAME` only, the app's file) and the legacy
`~/.claude/gx10.env` with `GX10_*` names, which `ai_.ai_local` reads by its own rule.

The file is created by `cct setup` (same under `init`) from the registry, with every key
present and its generic default filled in, mode 0600. A re-run never overwrites a
value: it appends only the missing keys, each with its comment, and reports which were
added. Without the file every reader falls back to the same generic defaults directly —
so an old deployment works untouched.

Search: the project machine settings, read a local config key, the gitignored .env file, Chrome profile and session wrapper.
"""
import os
import re
import stat
import sys
from pathlib import Path
from typing import Callable, NamedTuple, Union

# The layout/root resolver is a package neighbour (the tool side of the layout contract):
# the relative import works on the legacy bare-name floors too, where only this package
# is on the path and the `clacoto` wrapper is not importable.
from .config_root import (config_root_in_install, config_root_layer_checkout,
                          config_root_layer_up, config_root_project_root)
# The one env registry is the source of the machine-file keys: the entries marked `local`.
from .config_env import config_env_local

# Explicit path override; without it the file lies at `<project root>/.clacoto/.env`.
CONFIG_LOCAL_ENV = 'CLACOTO_LOCAL_ENV'
# Where the file sits inside the project: beside the layer folder `.clacoto/core/`.
CONFIG_LOCAL_DIR = '.clacoto'
CONFIG_LOCAL_FILE = '.env'
# The mode the file must keep: owner read/write, no access for anyone else.
CONFIG_LOCAL_MODE = 0o600


class ConfigLocalKey(NamedTuple):
    """One machine setting as the whole layer sees it: what to read, its generic default, how to say it."""

    name: str
    default: Union[str, Callable[[str], str]]   # what the code falls back to; callable — per project root
    comment: str                               # one line, goes into the file above the key
    secret: bool = False                       # never committed; setup leaves the value empty


def config_local_folder_name(root: str) -> str:
    """The project folder name — what `CLACOTO_NAME` falls back to; empty root — the root we stand in.

    Search: project folder name as the fallback name, what clacoto name falls back to, name of the project directory for settings
    """
    return Path(root or config_local_root()).name


# The machine-file keys come from the one env registry (`config_.config_env`): the entries
# marked `local=True`. Their purpose is the comment the template writes and their default is
# the generic fallback, so the file content is exactly what the registry declares — no drift.
CONFIG_LOCAL_KEYS = tuple(ConfigLocalKey(var.name, var.default, var.purpose, var.secret)
                          for var in config_env_local())

CONFIG_LOCAL_BY_NAME = {key.name: key for key in CONFIG_LOCAL_KEYS}


def config_local_default(name: str, root: str = '') -> str:
    """The generic default of a key — the value the code falls back to; '' for an unknown key.

    Search: generic default of a config key, the value the code falls back to, default for an unknown key
    """
    key = CONFIG_LOCAL_BY_NAME.get(name.upper())
    if key is None:
        return ''
    return key.default(root) if callable(key.default) else key.default


def config_local_template(root: str = '') -> str:
    """The file text: the header plus every registry key with its default and a one-line comment.

    Search: template of the local settings file, every config key with default and comment, dotenv file to fill in
    """
    head = ('# Clacoto machine settings for this project — kept out of git, mode 0600.\n'
            '# Precedence: the real environment > this file > the app\'s .env/.env.local\n'
            '# (CLACOTO_NAME only) > the legacy ~/.claude/gx10.env and GX10_* variables.\n'
            '# The values below are the defaults the code itself falls back to;\n'
            '# change only what differs on this machine, and never commit this file.\n')
    lines = [head]
    for key in CONFIG_LOCAL_KEYS:
        note = f'# {key.comment}.'
        if key.secret:
            note += ' A secret — keep it out of git, the file is gitignored for that.'
        lines.append(f'{note}\n{key.name}={config_local_default(key.name, root)}\n')
    return '\n'.join(lines)


# A stable text for readers that only want the shape of the file comes from
# `config_local_template(root)`; it is not built at import, so no project root is resolved
# while the module loads — setup passes the root explicitly and gets the true folder name.


def config_local_root() -> Path:
    """The project whose machine file we read — by an explicit claim or by the layer's place.

    Order: `CLACOTO_PROJECT_ROOT` (the caller's project — the entry point, the plugin, a
    test's tmp root) > the submodule by place (`<root>/.clacoto/core` → `<root>`) > a pip
    install's consumer by cwd (the layer's place says nothing there) > a venv standing in
    a consumer project (an editable install: the interpreter's prefix points at the
    consumer's `<proj>/.venv`, so the consumer owns the machine file even though the layer
    runs from its own checkout) > the layer's own checkout, a worktree included. A working
    directory standing in someone else's project while the layer runs from a checkout
    never redirects the machine file: the app's `.env` layers resolve the same way
    (`config_.config_base_dir` — "from ourselves, not by walking up from the working
    directory"), and a process must not inherit a real project's machine settings from the
    directory it happened to be launched in.

    Search: which project's machine file, find the project root for local settings, CLACOTO_PROJECT_ROOT.
    """
    override = os.environ.get('CLACOTO_PROJECT_ROOT', '').strip()
    if override and Path(override).is_absolute():
        return Path(override)
    here = Path(__file__).resolve()
    modules = here.parents[config_root_layer_up(here)]
    if modules.name == 'core' and modules.parent.name == CONFIG_LOCAL_DIR:
        return modules.parent.parent                     # the submodule: the project is above it
    if config_root_in_install(modules):
        return config_root_project_root()                # pip: the consumer by cwd, the override above
    venv_parent = Path(sys.prefix).parent
    # A layer checkout with its own `.clacoto/` (a machine-local check profile) is not a consumer:
    # its worktrees borrow its venv, and each worktree is its own project.
    own_checkout = ((venv_parent / 'src' / 'clacoto').is_dir()
                    or (venv_parent / 'clacoto_tools' / 'path.py').is_file())
    if (venv_parent / CONFIG_LOCAL_DIR).is_dir() and not own_checkout:
        return venv_parent                               # an editable install: the venv stands in the consumer
    checkout = config_root_layer_checkout(here)
    if checkout is not None:
        return checkout                                  # a checkout (or worktree) is its own project
    return modules.parent                                # the former flat layout


def config_local_path() -> str:
    """Where the machine file lies: the override variable, else `<project root>/.clacoto/.env`.

    Search: machine file path, where is .clacoto/.env, env file location, override env path.
    """
    return os.environ.get(CONFIG_LOCAL_ENV) or str(config_local_root() / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE)


def config_local_values(spot: str = '') -> dict:
    """KEY=VALUE of the machine file, keys uppercased; an absent file is an empty dict.

    Search: read the machine file; env file values as a dict; parse .clacoto/.env.

    The real environment is NOT merged here — `config_local_get` layers it on top, the
    `config_.config_` merge puts the file under the startup environment, and
    `ai_.ai_local` merges it with the legacy files in its own order.

    Args:
        spot: another file to read (the doctor over an explicit root); empty — `config_local_path()`.
    """
    path = Path(spot or config_local_path())
    if not path.is_file():
        return {}
    return {key.upper(): value for key, value in _env_file_values(path).items()
            if value is not None}


def config_local_get(key: str, default: str = '') -> str:
    """One setting: the real environment, then the machine file, then `default`, then the registry.

    Search: read one setting, env value lookup, machine file setting, get config value.
    """
    key = key.upper()
    generic = config_local_default(key)
    named = config_local_values().get(key)
    if named == generic:
        named = ''                  # setup writes every default into the file: such a line is nobody's choice
    return os.environ.get(key) or named or default or generic


def config_local_ensure(root: str = '') -> tuple[bool, tuple]:
    """Lay the project's machine file: create it with the registry defaults, or append only missing keys.

    Search: create the machine file; append missing env keys; setup .clacoto/.env.

    Never rewrites a value a person may have edited. A key the file lacks is appended
    with its default and its comment; the mode is closed to 0600 either way.

    Args:
        root: the project root; empty — `config_local_root()` (the override variable is ignored
            here: setup lays the file in the project, not where a diagnostic pointed it).

    Returns:
        tuple: (created — whether the file appeared now, added — the names appended into an
        existing file); `not created and not added` — the file already carried every key.
    """
    spot = Path(root or config_local_root()) / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
    if spot.exists():
        present = {key.upper() for key in _env_file_values(spot)}
        added = tuple(key.name for key in CONFIG_LOCAL_KEYS if key.name not in present)
        if added:
            blocks = ''.join(f'# {CONFIG_LOCAL_BY_NAME[name].comment}.\n'
                             f'{name}={config_local_default(name, str(root))}\n'
                             for name in added)
            with open(spot, 'a', encoding='utf-8') as handle:
                handle.write('\n' + blocks)
        os.chmod(spot, CONFIG_LOCAL_MODE)
        return False, added
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(config_local_template(str(root)), encoding='utf-8')
    os.chmod(spot, CONFIG_LOCAL_MODE)
    return True, tuple(key.name for key in CONFIG_LOCAL_KEYS)


def config_local_mode_ok(spot: str) -> bool:
    """Whether the file is closed to group and others; an absent file has no mode problem.

    Search: is the secrets file closed to others, file permissions of the local config, group readable env file check
    """
    try:
        return not stat.S_IMODE(os.stat(spot).st_mode) & 0o077
    except OSError:
        return True


# ------------------------------------------------------------------- private functions

# The env-file reader, stdlib only. The patterns mirror python-dotenv's binding rules:
# an optional `export ` prefix, a plain or single-quoted key, quoted values with
# backslash escapes (a quoted value may span lines), unquoted values with an inline
# `#` comment only after whitespace. The template writes plain KEY=VALUE lines; the
# rest covers what a person may edit by hand.
_ENV_EXPORT = re.compile(r'export[^\S\r\n]+')
_ENV_KEY = re.compile(r'[^=\#\s]+')
_ENV_QUOTED_KEY = re.compile(r"'([^']+)'")
_ENV_SINGLE_VALUE = re.compile(r"'((?:\\.|[^'\\])*)'", re.DOTALL)
_ENV_DOUBLE_VALUE = re.compile(r'"((?:\\.|[^"\\])*)"', re.DOTALL)
_ENV_INLINE_COMMENT = re.compile(r'\s+#.*')
_ENV_SINGLE_ESCAPES = re.compile(r"\\[\\']")
_ENV_DOUBLE_ESCAPES = re.compile(r'\\[\\\'"abfnrtv]')
_ENV_ESCAPES = {'\\\\': '\\', "\\'": "'", '\\"': '"', '\\a': '\a', '\\b': '\b',
                '\\f': '\f', '\\n': '\n', '\\r': '\r', '\\t': '\t', '\\v': '\v'}


def _env_value(body: str) -> Union[str, None]:
    """The value part after `KEY=`; None — a malformed line dotenv would discard."""
    if body[:1] in ('"', "'"):
        double = body[0] == '"'
        match = (_ENV_DOUBLE_VALUE if double else _ENV_SINGLE_VALUE).match(body)
        if match is None:
            return None                          # an unclosed quote — not a binding
        tail = body[match.end():].lstrip(' \t')
        if tail and not tail.startswith('#'):
            return None                          # garbage after the closing quote
        escapes = _ENV_DOUBLE_ESCAPES if double else _ENV_SINGLE_ESCAPES
        return escapes.sub(lambda hit: _ENV_ESCAPES[hit.group(0)], match.group(1))
    return _ENV_INLINE_COMMENT.sub('', body).rstrip()


def _env_file_values(path: Path) -> dict:
    """KEY=VALUE of an env file as a dict, keys as written; a bare `KEY` line reads as None.

    The format `config_local_template` writes and a person edits by hand: KEY=VALUE,
    an optional `export ` prefix, single or double quotes, `#` comments, blank lines.
    Results match `dotenv.dotenv_values` for such files, without the dependency.
    """
    values: dict = {}
    text = path.read_text(encoding='utf-8').removeprefix('\ufeff')
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line or line.startswith('#'):
            continue
        export = _ENV_EXPORT.match(line)
        if export:
            line = line[export.end():]
        quoted = _ENV_QUOTED_KEY.match(line)
        if quoted:
            key, rest = quoted.group(1), line[quoted.end():]
        else:
            plain = _ENV_KEY.match(line)
            if plain is None:
                continue
            key, rest = plain.group(0), line[plain.end():]
        rest = rest.lstrip(' \t')
        if not rest or rest.startswith('#'):
            values[key] = None                   # a bare key, possibly with a comment
            continue
        if not rest.startswith('='):
            continue                             # garbage after the key — not a binding
        rest = rest[1:]
        body = rest.lstrip(' \t')
        if len(body) != len(rest) and body.startswith('#'):
            values[key] = ''                     # `KEY= # comment` — the value is empty
            continue
        if body[:1] in ('"', "'"):
            pattern = _ENV_DOUBLE_VALUE if body[0] == '"' else _ENV_SINGLE_VALUE
            if pattern.match(body) is None and pattern.match('\n'.join([body] + lines[index:])):
                while pattern.match(body) is None:   # a closing quote lies ahead — span lines
                    body += '\n' + lines[index]
                    index += 1
        value = _env_value(body)
        if value is not None:
            values[key] = value
    return values
