"""The channel registry: which files on disk and ports each layer owns, declared once.

Search: channel registry, who owns this port, who owns this state path, declared channels list,
rule 9 owners of files and ports, extension channel declaration, cross layer channel lookup.
Documentation: config_channel

Rule 9 (`docs/rule/ecosystem.md` §1.1): files on disk, env variables, HTTP
ports and command calls are dependencies too; each channel has ONE owner that declares its name,
and a consumer asks — never hard-codes. The env half of that registry is `config_env` (the base's
own entries plus what an extension declares through the `clacoto_env` entry-point group or a
committed `.clacoto/env.json`, docs/rule/extension_declarations.md` §1). This module is the same mechanism for the
two channels that had no declaration of their own: **paths** (a cache/state/config folder one
layer writes and another reads) and **ports** (an HTTP server one layer runs and another calls).
It stays a registry of declarations — the guard that reads them is
the core's `code_.code_channel`, and no extension name lives here either.

A channel enters the registry three ways, all of one shape:

* an explicit row of `CONFIG_CHANNELS` — the base's own well-known state paths;
* **derived from an env record**: a variable whose name ends in `PORT` and whose default is
  digits declares a port; a variable whose default is a `~/…` or `/…` path declares a path. The
  env row's owner owns the channel, so an extension that already declares
  `CLACOTO_<DOMAIN>_PORT` with a default has declared its port without a second file;
* an explicit `channels` key of a declaration file or of a `clacoto_env` registration: an object
  `{"vars": [...], "channels": [{"kind": "path", "name": "~/.local/state/<x>/token", …}]}` — a
  plain list stays a variable list, so every existing declaration reads exactly as before.

Every record carries a `zone` — who answers for it in layer words: `core` (the nested package
and the core-in-place floors), `tool` (a universal package), or `plugin` (a distribution, named
in `repo`). Explicit rows state their zone; a record derived from an env row leaves it empty,
and the guard fills it from the owner's package — the core list is `code_deps.CODE_DEPS_CORE`,
which a universal tool must not import (`docs/guide/clacoto.md` rule 2). The zone is what makes the
verdict: a literal in a file of one zone that names a channel owned by another is a cross-layer
reach; the owning zone writing its own value is the ledger, not a leak.

The layout decision (owner, card rule-9-guard): **a ledger file is exempt from the literal
rule by carrying the value.** `config_env.py` holding core-owned env names and their path
defaults as registry data is not a universal→core reach to stop — the registry IS the one owner
statement those names have; what the rule forbids is everyone else repeating the literal. The
ledger files (`CONFIG_CHANNEL_LEDGER_NAMES`) are the registry and the repo declaration files,
nothing else; every other line that names another zone's channel is a finding.

    PYTHONPATH=src:. python -m clacoto_tools.config_.config_channel              # the whole ledger
    PYTHONPATH=src:. python -m clacoto_tools.config_.config_channel --repo PATH  # what a repo declares
"""
import importlib.metadata
import json
import os
import re
import sys

from pathlib import Path
from typing import NamedTuple

# The file is also run by path (`python3 clacoto/config_/config_channel.py`). Then the file's
# own directory is first on the path, and `import config_` finds the module next to it instead
# of the package. Remove our own directory, put the package floor — `src/` — first. No
# `clacoto_tools.path` bootstrap here: the registry is a universal tool and the root bootstrap is
# core (`code_deps.CODE_DEPS_CORE`) — rule 2; the imports below are `clacoto_tools.config_.*` only,
# which the single floor already resolves.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from clacoto_tools.config_.config_env import (CONFIG_ENV_DECL_FILES, CONFIG_ENV_EXTENSION_GROUP,
                                        ConfigEnvVar, _config_env_normalize)
from clacoto_tools.config_.config_root import config_root_layer_checkout

# The channel kinds an owner may declare. `env` is not a row kind here: its one registry is
# `config_env` itself; the guard reads env names from there.
CONFIG_CHANNEL_PATH = 'path'
CONFIG_CHANNEL_PORT = 'port'
CONFIG_CHANNEL_KINDS = (CONFIG_CHANNEL_PATH, CONFIG_CHANNEL_PORT)

# The zones a record can belong to; `plugin` records carry the distribution in `repo`.
CONFIG_ZONE_CORE = 'core'
CONFIG_ZONE_TOOL = 'tool'
CONFIG_ZONE_PLUGIN = 'plugin'
CONFIG_ZONES = (CONFIG_ZONE_CORE, CONFIG_ZONE_TOOL, CONFIG_ZONE_PLUGIN)

# The key of a declaration file or entry-point registration holding explicit channel rows.
CONFIG_CHANNEL_DECL_KEY = 'channels'

# Value shapes a declaration must have to be a channel at all: a port is plain digits; a path
# is home-relative (`~`, `$HOME`) or absolute. Prose, bare words and `*` families are not
# channels and drop — a guard that matches a fuzzy value blames the wrong line.
CONFIG_CHANNEL_PORT_SHAPE = re.compile(r'\d{2,5}')
CONFIG_CHANNEL_HOME_PATH = re.compile(r'(?:~|\$\{?HOME\}?)/[A-Za-z0-9._\-/]+')
CONFIG_CHANNEL_ABS_PATH = re.compile(r'(?:/|[A-Za-z]:[/\\])[A-Za-z0-9._\-/\\]{2,}')

# An env record whose name ends in PORT declares its numeric default as a port channel.
CONFIG_CHANNEL_PORT_NAME = re.compile(r'[A-Z0-9_]*PORT\Z')

# A derived path shorter than this owns too little (`/tmp`, `~/x` is a hint, not a channel).
CONFIG_CHANNEL_MIN_PATH = 6

# The ledger basenames: the registry files and the repo declaration files. A literal inside a
# ledger is the owner writing its statement, not a consumer hard-coding — the layout decision
# the whole guard rests on (see the module docstring); `code_channel` judges an `env.json` as
# the ledger only inside its `.clacoto/` folder, the route the discovery walks.
CONFIG_CHANNEL_LEDGER_NAMES = ('config_env.py', 'config_channel.py', 'env.json',
                               'clacoto.env.json')

# The machine registry of installed plugins — read-only here: it lists every plugin's
# `installPath`, and an install carries its committed declaration file. This is how a scan of
# one extension sees that a neighbour owns a port or a state folder, with no extension name in
# the base: the registry lists whatever this machine has installed.
CONFIG_CHANNEL_PLUGINS_FILE = ('plugins', 'installed_plugins.json')
CONFIG_CHANNEL_CLAUDE_HOME_ENV = 'CLAUDE_CONFIG_DIR'


class ConfigChannel(NamedTuple):
    """One declared channel: a path or a port, with the owner and the zone that answer for it.

    kind: `path` or `port` (`CONFIG_CHANNEL_KINDS`).
    name: the value itself — the path as owners write it (`~/.cache/clacoto/journal`) or the
        port digits (`8123`). It is the string a consumer must not hard-code.
    purpose: one line saying what the channel is for.
    owner: the file or package that reads/serves it — the place to ask.
    zone: `core` / `tool` (a base declaration) or `plugin` (a distribution's own); empty on a
        base record derived from an env row — the core list lives in `code_deps`, which the
        registry (a universal package) must not name, so the guard classifies it by owner head.
    repo: the declaring repository — `<base>` for the ledger rows, the plugin name otherwise.
    source: where the declaration was read (a file path, an entry point, `<base>`), so the
        guard can tell the scanned tree's own rows from a neighbour's copy of them.
    """

    kind: str
    name: str
    purpose: str = ''
    owner: str = ''
    zone: str = CONFIG_ZONE_CORE
    repo: str = '<base>'
    source: str = '<base>'


# The base's own well-known state paths, stated once (rule 9). These are the folders and files
# the core writes; a universal tool, an extension or a project naming one literally reads
# another owner's channel. Ports of the base live in their env rows' defaults, not here, so
# every number stands in exactly one place. Repo-relative folders (`.clacoto/…`) are every
# project's own layout, not one owner's territory — they are not channels and stay out.
CONFIG_CHANNELS = (
    ConfigChannel(CONFIG_CHANNEL_PATH, '~/.cache/tool_usage/usage.jsonl',
                  'the usage journal the tools append to', 'tool_/tool_usage.py',
                  zone=CONFIG_ZONE_CORE),
    ConfigChannel(CONFIG_CHANNEL_PATH, '~/.cache/clacoto/journal',
                  'the unified event journal directory', 'clacoto/clacoto_journal.py',
                  zone=CONFIG_ZONE_CORE),
    ConfigChannel(CONFIG_CHANNEL_PATH, '~/.cache/clacoto/report',
                  'the machine-wide cached stats report', 'clacoto/clacoto_stats_cache.py',
                  zone=CONFIG_ZONE_CORE),
    ConfigChannel(CONFIG_CHANNEL_PATH, '~/.cache/clacoto',
                  'the layer cache folder under the user cache home', 'config_/config_root.py',
                  zone=CONFIG_ZONE_TOOL),
    ConfigChannel(CONFIG_CHANNEL_PATH, '~/.config/clacoto/settings.json',
                  'the one settings store: every declared knob that differs from its default',
                  'config_/config_setting.py', zone=CONFIG_ZONE_TOOL),
    ConfigChannel(CONFIG_CHANNEL_PATH, '~/.config/clacoto/private-words.txt',
                  'the private-trace denylist the owner keeps out of git', 'code_/code_private.py',
                  zone=CONFIG_ZONE_CORE),
    ConfigChannel(CONFIG_CHANNEL_PATH, '~/.config/clacoto',
                  'the layer config folder under the user config home', 'config_/config_root.py',
                  zone=CONFIG_ZONE_TOOL),
    ConfigChannel(CONFIG_CHANNEL_PATH, '~/.local/state/clacoto',
                  'the layer state folder under the user state home', 'config_/config_root.py',
                  zone=CONFIG_ZONE_TOOL),
)

# The first folder under a home state root belongs to the layer that installed it: `~/.cache
# /<name>/…`, `~/.local/state/<name>/…`. The names come from the machine's plugin registry at
# run time — the base stores no list of them; this is the shape that answers
# "whose folder is this?" when the owner declared nothing.
CONFIG_CHANNEL_STATE_ROOTS = ('~/.cache', '~/.config', '~/.local/state', '~/.local/share')


def config_channel_records(root='') -> tuple:
    """Every channel visible from a tree: the base ledger, this repo's rows, the neighbours'.

    Search: all declared channels, channel registry rows, ports and paths with owners, foreign
    channels of installed plugins.

    Args:
        root: the repository being checked. Its own declaration file joins under its name; the
            machine's other installed plugins join through the plugin registry; installed
            distributions join through their `clacoto_env` entry points; the base ledger always
            joins. Empty — no tree identity: the ledger, the entry points and every installed
            plugin on the machine all join as foreign.

    Returns:
        tuple[ConfigChannel]: declaration order, deduplicated by `(kind, name)` — the first
        owner of a value owns it, so one channel never has two owners inside one run.
        Failure-soft: a broken registry file, entry point or declaration declares nothing and
        never raises.
    """
    name = config_channel_self_name(root) if root else ''
    out, seen = [], set()

    def add(rows):
        for one in rows:
            if one is None or not one.name or (one.kind, one.name) in seen:
                continue
            seen.add((one.kind, one.name))
            out.append(one)

    add(config_channel_base())
    add(config_channel_repo(root, name))
    add(_config_channel_entry_points())
    add(_config_channel_siblings(root, name))
    return tuple(out)


def config_channel_base() -> tuple:
    """The base ledger: its explicit paths plus the channels derived from its env rows.

    Search: base declared ports, base state paths, channels derived from config_env.
    """
    out = []
    for one in CONFIG_CHANNELS:
        out.append(one._replace(source='<base>', repo='<base>'))
    for var in _config_channel_env_rows():
        out.append(_config_channel_derive(var, '', '<base>'))
    return tuple(one for one in out if one is not None)


def config_channel_repo(root='', repo_name='') -> tuple:
    """The channels declared by the repo at (or above) root: its variables and its `channels`.

    Search: repo channel declaration, .clacoto/env.json channels, plugin own ports and paths.

    Args:
        root: a file or directory inside the repository; empty — nothing.
        repo_name: the name to stamp the rows with; empty — the folder name of the tree.

    Returns:
        tuple[ConfigChannel]: records with zone `plugin`. The lookup and the cache follow the
        env declaration route (`CONFIG_ENV_DECL_FILES`, walking up to the repository boundary);
        failure-soft — a missing or broken file declares nothing.
    """
    if not root:
        return ()
    start = Path(root)
    start = start if start.is_dir() else start.parent
    key = str(start)
    if key not in _REPO_CHANNELS:
        _REPO_CHANNELS[key] = _config_channel_repo_discover(start)
    name = repo_name or config_channel_self_name(root)
    return tuple(one._replace(repo=name) for one in _REPO_CHANNELS[key])


def config_channel_foreign_names(root='') -> tuple:
    """The plugin names this machine knows besides the tree at root — owners of state folders.

    Search: installed plugin names, foreign state folder owner, who installed this cache folder.

    The names come from the plugin registry (keys of `installed_plugins.json`) and from
    installed `clacoto_env` entry points. The tree at `root` and the base are excluded: what is
    installed is not a foreign owner of its own folder. Order is registry order; a machine
    without the registry returns the entry-point names only, or nothing.
    """
    self_name = config_channel_self_name(root) if root else ''
    base_name = config_channel_self_name('')
    here = str(Path(root).resolve()) if root else ''
    out, seen = [], set()
    home = Path(os.environ.get(CONFIG_CHANNEL_CLAUDE_HOME_ENV) or '~/.claude').expanduser()
    for spot in _config_channel_registry_file(home):
        for key, entry in _config_channel_registry_rows(spot):
            name = str(key).split('@', 1)[0].strip()
            if not name or name in seen or name == self_name or name == base_name:
                continue
            if here and _config_channel_is_tree(entry, here):
                continue                    # this tree is that plugin's own install copy
            seen.add(name)
            out.append(name)
    try:
        points = importlib.metadata.entry_points(group=CONFIG_ENV_EXTENSION_GROUP)
    except Exception:  # noqa: BLE001 — no metadata backend: the registry alone answers
        points = ()
    for point in points:
        name = _config_channel_point_name(point)
        if name and name not in seen and name != self_name:
            seen.add(name)
            out.append(name)
    return tuple(out)


def config_channel_self_name(root='') -> str:
    """The name a repository declares itself by: its plugin manifest, else its folder name.

    Search: repository own name for ownership, plugin.json name, worktree folder name fallback.
    """
    if not root:
        base = config_root_layer_checkout(__file__)
        name = _config_channel_manifest_name(base / '.claude-plugin' / 'plugin.json') \
            if base else ''
        return name or 'clacoto'
    top = Path(root).resolve()
    for spot in (top / '.claude-plugin' / 'plugin.json',):
        name = _config_channel_manifest_name(spot)
        if name:
            return name
    return top.name


def config_channel_owner_head(owner: str) -> str:
    """The package word of a record's owner: the input the guard classifies the zone by.

    Search: owner package of a channel record, zone classification input.
    """
    return str(owner or '').replace('\\', '/').split('/', 1)[0].strip()


def config_channel_format(channels=None) -> str:
    """The declared channels in words, grouped by zone; empty ledger — an honest note.

    Grouped by the declaring repository — a zone is the guard's reading of the owner and a
    derived base row carries none; the repo is the fact the ledger itself knows.

    Search: channel registry report text, list declared ports and paths.
    """
    rows = tuple(channels) if channels is not None else config_channel_records()
    if not rows:
        return 'No channels declared.'
    out = [f'{len(rows)} declared channel(s):']
    repos, seen = [], set()
    for one in rows:
        if one.repo not in seen:
            seen.add(one.repo)
            repos.append(one.repo)
    for repo in repos:
        ones = [one for one in rows if one.repo == repo]
        out.append(f"  {'the base ledger' if repo == '<base>' else repo} ({len(ones)}):")
        for one in ones:
            zone = f' [{one.zone}]' if one.zone else ''
            out.append(f'    {one.kind:4} {one.name}{zone}  <- {one.owner}: {one.purpose}')
    return '\n'.join(out)


# The per-root cache of repo declarations and the per-run cache of the sibling discovery.
_REPO_CHANNELS: dict = {}
_SIBLINGS: dict = {}


def config_channel_reset() -> None:
    """Drop every discovery cache (tests over synthetic repos, long-running harnesses).

    Search: clear channel caches, reset channel registry discovery.
    """
    _REPO_CHANNELS.clear()
    _SIBLINGS.clear()


def _config_channel_repo_discover(start: Path) -> tuple:
    """The declaration file from the folder up to its project root: derived variables plus explicit rows.

    The project root is the nearest `.clacoto/` or plugin manifest up to the git root, else
    the git root; a stray declaration above this repository never declares the tree.
    """
    from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
    try:
        stop = config_root_project(start)['project_root']
    except Exception:                    # noqa: BLE001 — a failed root probe keeps the git boundary
        stop = None
    folder = start
    while True:
        for rel in CONFIG_ENV_DECL_FILES:
            spot = folder / rel
            if spot.is_file():
                return _config_channel_declare(spot)
        if ((stop is not None and folder == stop) or (folder / '.git').exists()
                or folder.parent == folder):
            return ()
        folder = folder.parent


def _config_channel_declare(spot: Path, repo_name: str = '') -> tuple:
    """One declaration file to records: derived from its variables, plus its `channels` rows.

    A file may be a plain list (variables only — every existing declaration keeps reading as
    before) or an object carrying `vars` and/or the `channels` key. A broken file declares
    nothing; the repository name comes from the caller (the registry key for an installed
    plugin), falling back to the folder the file sits in.
    """
    parsed = _config_channel_json(spot)
    if parsed is None:
        return ()
    vars_rows, channels = parsed
    repo = repo_name or _config_channel_repo_of(spot)
    out = []
    for record in vars_rows:
        out.append(_config_channel_derive(_config_env_normalize(record),
                                          CONFIG_ZONE_PLUGIN, repo, str(spot)))
    for row in channels:
        out.append(_config_channel_normalize(row, repo, str(spot)))
    return tuple(one for one in out if one is not None)


def _config_channel_repo_of(spot: Path) -> str:
    """The repository folder a declaration file belongs to (two levels up from `.clacoto/`)."""
    folder = spot.parent
    if folder.name == Path(CONFIG_ENV_DECL_FILES[0]).parent.name:
        folder = folder.parent
    return folder.name


def _config_channel_json(spot: Path):
    """The raw `(vars, channels)` of one declaration file; None when missing or malformed."""
    try:
        data = json.loads(spot.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if isinstance(data, list):
        return data, []
    if isinstance(data, dict):
        vars_rows = data.get('vars', [])
        channels = data.get(CONFIG_CHANNEL_DECL_KEY, [])
        if not isinstance(vars_rows, list) or not isinstance(channels, list):
            return None
        return vars_rows, channels
    return None


def _config_channel_derive(var, zone: str, repo: str, source: str = '<base>'):
    """An env record doubles as a channel when its default names a path or a port.

    `CLACOTO_<X>_PORT=8123` declares the port; a default under `~/.cache/…` declares the path.
    The env row's owner owns the channel, so the number and the folder live in exactly one
    place (rule 9) and an extension is seen by a foreign scan without a second file. An empty
    `zone` on a base row means "the guard reads it from the owner" — the core list lives in
    `code_deps`, and a universal tool names no core module (rule 2).
    """
    if var is None:
        return None
    default = var.default
    if callable(default) or not isinstance(default, str) or not default.strip():
        return None
    default = default.strip()
    if CONFIG_CHANNEL_PORT_NAME.fullmatch(var.name.upper() or '') \
            and CONFIG_CHANNEL_PORT_SHAPE.fullmatch(default):
        return ConfigChannel(CONFIG_CHANNEL_PORT, default, var.purpose, var.owner,
                             zone, repo, source)
    if (CONFIG_CHANNEL_HOME_PATH.fullmatch(default) or CONFIG_CHANNEL_ABS_PATH.fullmatch(default)) \
            and len(default.rstrip('/')) >= CONFIG_CHANNEL_MIN_PATH:
        return ConfigChannel(CONFIG_CHANNEL_PATH, default, var.purpose, var.owner,
                             zone, repo, source)
    return None


def _config_channel_normalize(record, repo: str, source: str):
    """One explicit channel row to a record; a wrong kind, shape or value is dropped."""
    if isinstance(record, ConfigChannel):
        return record._replace(repo=repo, source=source)
    if isinstance(record, dict):
        fields = record
    elif isinstance(record, (tuple, list)) and len(record) >= 2:
        fields = dict(zip(ConfigChannel._fields, record))
    else:
        return None
    kind = str(fields.get('kind') or '').strip().lower()
    name = str(fields.get('name') or '').strip()
    if kind not in CONFIG_CHANNEL_KINDS or not _config_channel_value_ok(kind, name):
        return None
    zone = str(fields.get('zone') or CONFIG_ZONE_PLUGIN).strip().lower()
    return ConfigChannel(kind, name, str(fields.get('purpose') or ''),
                         str(fields.get('owner') or ''),
                         zone if zone in CONFIG_ZONES else CONFIG_ZONE_PLUGIN,
                         repo, source)


def _config_channel_value_ok(kind: str, name: str) -> bool:
    """Is the declared value a channel of its kind: digits for a port, a path for a path."""
    if not name or '*' in name:
        return False
    if kind == CONFIG_CHANNEL_PORT:
        return bool(CONFIG_CHANNEL_PORT_SHAPE.fullmatch(name))
    return bool(CONFIG_CHANNEL_HOME_PATH.fullmatch(name)
                or CONFIG_CHANNEL_ABS_PATH.fullmatch(name))


def _config_channel_env_rows() -> tuple:
    """The base registry's records, imported lazily (the module loads in every lint run)."""
    from clacoto_tools.config_.config_env import CONFIG_ENV_VARS
    return tuple(CONFIG_ENV_VARS)


def _config_channel_entry_points() -> tuple:
    """Channels declared by installed distributions: the env group's records and `channels`."""
    from clacoto_tools.config_.config_env import _config_env_extension_records
    try:
        points = importlib.metadata.entry_points(group=CONFIG_ENV_EXTENSION_GROUP)
    except Exception:  # noqa: BLE001 — no metadata backend: the ledger declares alone
        return ()
    out = []
    for point in points:
        repo = _config_channel_point_name(point)
        for record in _config_env_extension_records(point):
            if isinstance(record, ConfigEnvVar):
                out.append(_config_channel_derive(record, CONFIG_ZONE_PLUGIN, repo,
                                                  f'entry-point:{point.name}'))
                continue
            fields = record if isinstance(record, dict) else {}
            for row in fields.get(CONFIG_CHANNEL_DECL_KEY) or []:
                out.append(_config_channel_normalize(row, repo, f'entry-point:{point.name}'))
    return tuple(one for one in out if one is not None)


def _config_channel_point_name(point) -> str:
    """The distribution a `clacoto_env` entry point ships with; its own name when unknown."""
    try:
        dist = getattr(getattr(point, 'dist', None), 'name', '') or ''
    except Exception:  # noqa: BLE001 — metadata shape varies; the point name is enough
        dist = ''
    return dist or point.name


def _config_channel_siblings(root, self_name: str = '') -> tuple:
    """The channels the machine's other installed plugins declare, read from their installs.

    Search: sibling plugin declarations, installed plugins env.json, foreign declared port.

    The plugin registry lists every installed plugin with its `installPath`; each install
    carries its committed declaration file, so a scan of one extension sees that a neighbour
    owns a port (a declared `*_PORT` default) or a state folder. The plugin is named by its registry key (the part
    before `@`), not by the install folder — the folder is a sha. Entries named like the tree
    being scanned are skipped: an owner naming its own channel is the ledger, not a leak.
    Failure-soft: no registry, no file, no read permission — the neighbour declares nothing to
    this machine. Cached per process + root.
    """
    key = str(Path(root).resolve()) if root else ''
    if key in _SIBLINGS:
        return _SIBLINGS[key]
    out = []
    home = Path(os.environ.get(CONFIG_CHANNEL_CLAUDE_HOME_ENV) or '~/.claude').expanduser()
    for spot in _config_channel_registry_file(home):
        for name, path in _config_channel_installs(spot, key):
            if name and name == self_name:
                continue
            for rel in CONFIG_ENV_DECL_FILES:
                decl = path / rel
                if decl.is_file():
                    out.extend(_config_channel_declare(decl, name))
                    break
    _SIBLINGS[key] = tuple(out)
    return _SIBLINGS[key]


def _config_channel_registry_file(home: Path) -> tuple:
    """The installed-plugins registry under the Claude home (`plugins/` first), or empty."""
    out = []
    for spot in (home / CONFIG_CHANNEL_PLUGINS_FILE[0] / CONFIG_CHANNEL_PLUGINS_FILE[1],
                 home / CONFIG_CHANNEL_PLUGINS_FILE[1]):
        if spot.is_file():
            out.append(spot)
            break
    return tuple(out)


def _config_channel_is_tree(entry, here: str) -> bool:
    """Whether a registry entry installs the tree being scanned (either side may nest it)."""
    rows = entry if isinstance(entry, list) else [entry]
    for row in rows:
        path = str((row or {}).get('installPath') or '').strip()
        if not path:
            continue
        resolved = str(Path(path).resolve())
        if resolved == here or resolved.startswith(here + os.sep) \
                or here.startswith(resolved + os.sep):
            return True
    return False


def _config_channel_registry_rows(spot: Path) -> list:
    """The registry's `(key, entry)` pairs; a broken file names nobody."""
    try:
        data = json.loads(spot.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    plugins = data.get('plugins')
    return list(plugins.items()) if isinstance(plugins, dict) else []


def _config_channel_registry_entries(spot: Path) -> tuple:
    """The plugin keys of one registry file; a broken file names nobody."""
    try:
        data = json.loads(spot.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ()
    plugins = data.get('plugins')
    return tuple(plugins) if isinstance(plugins, dict) else ()


def _config_channel_installs(spot: Path, skip: str) -> list:
    """The registry's `(plugin name, install folder)` rows; dead paths and the scanned tree drop.

    The name is the registry key before `@` — what a declaration belongs to; the install folder
    is a sha and never the owner's name.
    """
    out = []
    try:
        data = json.loads(spot.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return out
    for key, entry in (data.get('plugins') or {}).items():
        name = str(key).split('@', 1)[0].strip()
        rows = entry if isinstance(entry, list) else [entry]
        for row in rows:
            path = str((row or {}).get('installPath') or '').strip()
            if not path:
                continue
            folder = Path(path)
            if not folder.is_dir():
                continue
            resolved = str(folder.resolve())
            if skip and (resolved == skip
                         or resolved.startswith(skip + os.sep)
                         or skip.startswith(resolved + os.sep)):
                continue
            out.append((name, folder))
    return out


def _config_channel_manifest_name(spot: Path) -> str:
    """The `name` of a `.claude-plugin/plugin.json`; empty when there is none or it is broken."""
    if not spot.is_file():
        return ''
    try:
        return str(json.loads(spot.read_text(encoding='utf-8')).get('name') or '').strip()
    except (OSError, ValueError):
        return ''


def _main(argv=None) -> int:
    """CLI: print the ledger, or only what one repository declares."""
    import argparse

    ap = argparse.ArgumentParser(prog='config_channel',
                                 description='The channel registry: paths and ports, one owner each.')
    ap.add_argument('--repo', metavar='PATH', default='',
                    help='print the channels declared by the repo at or above PATH')
    ns = ap.parse_args(argv)

    if ns.repo:
        print(config_channel_format(config_channel_repo(ns.repo)))
    else:
        print(config_channel_format(config_channel_records(ns.repo or '.')))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
