"""
The plugin data-directory venv: version-aware sync from the pinned export, import probe, one hint.

Search: plugin venv sync on plugin update, refresh plugin venv pinned requirements, plugin venv import check,
plugin venv behind one line hint.
Documentation: claude_plugin_venv

The plugin cache is replaced by an update, but the data directory
(`~/.claude/plugins/data/{id}`) survives it. A new plugin version can add a runtime dependency
(clacoto-tools in 0.1.108) or move a package; the old venv then fails every import while the cache
already carries new code. The freshness record is therefore a stamp of BOTH the plugin manifest
version and the sha256 of `requirements-pinned.txt` (the committed `uv export` of the lock): a new
version always re-syncs, even when the pinned file happens to be byte-identical, and a regenerated
lock re-syncs too.

Each stamp gets its own real directory under `venvs/<stamp>`; `venvs/current` is the stable,
atomically switched link. The old shared `data/venv` stays valid for every consumer that addresses
it directly: every `bin/python*` name there becomes a small dispatcher that runs the active
versioned interpreter for normal use and the real base interpreter (`bin/python-legacy` — a real
file or a symlink out of the dispatcher set) for the old code's `CLACOTO_PLUGIN_VENV_SYNCING`
install/probe commands. No dispatcher name ever links to another dispatcher, so no env flag can
put an interpreter start into an exec loop.

A hook or an interpreter start never builds and never waits: a working venv whose stamp is newer,
older or merely different is used at once, with at most one quiet line that names the update
command. Only a first install (no working venv yet) starts a background build, from SessionStart;
the explicit sync command is the only caller that installs or waits for another build. Success is
recorded only after the import probe passes: `import clacoto_tools` and the compatibility alias
`import clacoto.text_`. A failure never switches the current link: the old venv stays active, and
the one-line fix hint names the exact command and the log — a distribution carried over from the
previous venv that cannot be imported blocks the switch, so the old working venv stays in charge.
An older plugin root never replaces a newer installed stamp: it keeps the newer venv and says once
to reload plugins in that session. A checkout that is neither the installed copy named by the
plugin registry nor given an explicit `CLAUDE_PLUGIN_DATA` never writes into the data directory at
all: it reads the working venv and leaves the directory byte-for-byte intact.

The module is stdlib-only: the plugin launcher runs on bare python3, and
`claude_plugin_session` / `claude_plugin_hook` import it before any layer dependency is available.
"""
import base64
import csv
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from claude_plugin.claude_plugin_release_lock import claude_plugin_release_lock_held

# The plugin root (the cache directory), from this file: scripts/claude_plugin/<this file>.
CLAUDE_PLUGIN_VENV_ROOT = Path(__file__).resolve().parents[2]

# The pinned requirements the plugin venv is built from: the committed `uv export` of the lock
# (docs/rule/ecosystem.md, pinned dependencies).
CLAUDE_PLUGIN_VENV_PINNED = 'requirements-pinned.txt'
CLAUDE_PLUGIN_VENV_UPDATE_COMMAND = 'cct deploy_.deploy_ship <repo> --update'
CLAUDE_PLUGIN_VENV_OLD_COMMAND = 'cct deploy_.deploy_env --apply'

# The unpinned floors remain only as a fallback for an older plugin cache without the export.
CLAUDE_PLUGIN_VENV_FLOORS = ('requirements-tools.txt', 'requirements-doc.txt')

# The workspace member directory of the monorepo: the pinned export carries no member line
# (`--no-emit-workspace`), so the tools are installed non-editably from this floor of the
# plugin cache itself. The stamp hashes the member's sources so a tools-only land re-syncs
# the venv even when the pinned file and the plugin version stayed the same.
CLAUDE_PLUGIN_VENV_TOOLS_DIR = 'clacoto-tools'

# The freshness record in the data directory: the legacy mirror `<version>@<hash>` and the
# stamp inside the active versioned venv. The legacy name is kept from the requirements-hash era.
CLAUDE_PLUGIN_VENV_STAMP_FILE = 'venv-requirements.sha256'
CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE = '.clacoto-plugin-stamp'

# The release list a release generation was built from: a copy lives inside the generation.
CLAUDE_PLUGIN_VENV_RELEASE_FILE = '.clacoto-release.json'
CLAUDE_PLUGIN_VENV_RELEASES_DIR = 'releases'

# The versioned venvs and the stable link that selects the active one.
CLAUDE_PLUGIN_VENV_VENVS_DIR = 'venvs'
CLAUDE_PLUGIN_VENV_CURRENT_LINK = 'current'

# The interpreter wrapper in the legacy path and the files it keeps beside it.
CLAUDE_PLUGIN_VENV_WRAPPER_MARK = 'clacoto-plugin-venv-wrapper'
CLAUDE_PLUGIN_VENV_LEGACY_PYTHON = 'python-legacy'
CLAUDE_PLUGIN_VENV_LEGACY_VENV = 'venv-legacy'

# The background log, the new build lock and the one-time message markers beside the venv.
CLAUDE_PLUGIN_VENV_LOG_FILE = 'venv-install.log'
CLAUDE_PLUGIN_VENV_LOCK_FILE = 'venv-install.lock'          # the old code's O_EXCL pid file
CLAUDE_PLUGIN_VENV_FLOCK_FILE = 'venv-install.flock'        # the new build lock (flock)
CLAUDE_PLUGIN_VENV_SPAWN_LOCK_FILE = 'venv-install.spawn'    # one detached builder at a time
CLAUDE_PLUGIN_VENV_DEGRADED_FILE = 'venv-degraded.stamp'
CLAUDE_PLUGIN_VENV_RELOAD_FILE = 'venv-reload.stamp'
CLAUDE_PLUGIN_VENV_BEHIND_FILE = 'venv-behind.stamp'

# The age of a legacy lock after which a build is considered abandoned (the session died midway).
CLAUDE_PLUGIN_VENV_LOCK_STALE = 4 * 3600

# A legacy pid file with no readable pid is treated as live for this grace period: the old code
# creates the file first and writes its pid a moment later.
CLAUDE_PLUGIN_VENV_LEGACY_LOCK_GRACE = 5.0

# The explicit sync command may wait for the whole install; automatic starts never wait at all.
# A live legacy (pid-file) lock is given this short bounded wait before the sync backs off.
CLAUDE_PLUGIN_VENV_SYNC_WAIT_SECONDS = 120.0
CLAUDE_PLUGIN_VENV_LEGACY_LOCK_WAIT = 5.0

# A finished generation leaves only by a person's command. Abandoned half-built generations are
# removed under the build lock. If more than four generations remain, the log gets one warning line.
CLAUDE_PLUGIN_VENV_MAX_GENERATIONS = 4
CLAUDE_PLUGIN_VENV_PROC = '/proc'

# The import check every successful sync must pass: the distribution and the compatibility alias.
CLAUDE_PLUGIN_VENV_PROBE = 'import clacoto_tools; import clacoto.text_.text_short'
CLAUDE_PLUGIN_VENV_PROBE_TIMEOUT = 15
CLAUDE_PLUGIN_VENV_INSTALL_TIMEOUT = 900

# The guard env: a child process spawned by the sync must not sync recursively.
CLAUDE_PLUGIN_VENV_SYNCING_ENV = 'CLACOTO_PLUGIN_VENV_SYNCING'

# The manifest whose version makes the stamp move on every plugin update.
CLAUDE_PLUGIN_VENV_MANIFEST = Path('.claude-plugin') / 'plugin.json'

# The registry that names the installed plugin copies: the only roots besides an explicit
# `CLAUDE_PLUGIN_DATA` that may write into a plugin data directory.
CLAUDE_PLUGIN_VENV_REGISTRY = Path('.claude') / 'plugins' / 'installed_plugins.json'

# Open file descriptors of flock locks held by this process, keyed by absolute path.
_VENV_LOCK_FDS = {}
_VENV_LOCK_GUARD = threading.Lock()

# The tools-source digest is expensive (thousands of files, tens of megabytes). Every hook start
# needs the same stamp, so cache it per process and validate it with file metadata.
_VENV_TOOLS_CACHE = {}
_VENV_TOOLS_CACHE_GUARD = threading.Lock()
_VENV_TOOLS_CACHE_LIMIT = 32


def claude_plugin_venv_root(root=None) -> Path:
    """The plugin root: the argument, else this checkout/cache directory.

    Search: plugin root directory, plugin venv root.
    """
    return Path(root) if root is not None else CLAUDE_PLUGIN_VENV_ROOT


def claude_plugin_venv_data_dir(data=None) -> Path:
    """The plugin data directory: the argument, else `${CLAUDE_PLUGIN_DATA}` or the canonical path.

    Search: plugin data directory, plugin venv data dir.
    """
    if data is not None:
        return Path(data)
    from claude_plugin.claude_plugin_launcher import claude_plugin_launcher_data_dir
    return claude_plugin_launcher_data_dir()


def claude_plugin_venv_version(root=None) -> str:
    """The plugin manifest version; '' when the manifest is unreadable.

    Search: plugin manifest version, plugin venv version.
    """
    try:
        data = json.loads((claude_plugin_venv_root(root) / CLAUDE_PLUGIN_VENV_MANIFEST).read_text(
            encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    return str(data.get('version') or '') if isinstance(data, dict) else ''


def claude_plugin_venv_requirements_hash(root=None) -> str:
    """The sha256 of the pinned export (the lock's install face); empty — nothing to read.

    An older cache without the export falls back to the hash of the unpinned floors.

    Search: pinned export hash, plugin venv requirements hash.
    """
    root = claude_plugin_venv_root(root)
    pinned = root / CLAUDE_PLUGIN_VENV_PINNED
    try:
        return hashlib.sha256(pinned.read_bytes()).hexdigest()
    except OSError:
        pass
    parts = []
    for name in CLAUDE_PLUGIN_VENV_FLOORS:
        try:
            parts.append((root / name).read_bytes())
        except OSError:
            continue
    return hashlib.sha256(b'\n'.join(parts)).hexdigest() if parts else ''


def claude_plugin_venv_tools_digest(root=None) -> str:
    """The sha256 of the workspace member's install face (manifest + package sources); '' if absent.

    Search: plugin venv tools digest, tools source stamp, monorepo member freshness.

    The pinned export deliberately carries no member line, so a tools-only land would leave
    the pinned hash and the plugin version untouched — and the venv would keep an old tools
    wheel forever. Hashing the member's `pyproject.toml` and its `.py` sources makes the
    stamp move with exactly the code the venv would install. The digest is cached per process
    and revalidated against file metadata, so twenty concurrent hook starts do not re-read the
    whole member twenty times.
    """
    member = claude_plugin_venv_root(root) / CLAUDE_PLUGIN_VENV_TOOLS_DIR
    manifest = member / 'pyproject.toml'
    if not manifest.is_file():
        return ''
    files = sorted((member / 'clacoto_tools').rglob('*.py'))
    signature = _venv_tools_signature(member, manifest, files)
    key = str(member)
    if signature is not None:
        with _VENV_TOOLS_CACHE_GUARD:
            cached = _VENV_TOOLS_CACHE.get(key)
        if cached is not None and cached[0] == signature:
            return cached[1]
    with _VENV_TOOLS_CACHE_GUARD:
        cached = _VENV_TOOLS_CACHE.get(key)
        if cached is not None and cached[0] == signature:
            return cached[1]
        digest = hashlib.sha256()
        digest.update(b'pyproject.toml\0')
        try:
            digest.update(manifest.read_bytes())
        except OSError:
            return ''
        for path in files:
            digest.update(str(path.relative_to(member)).encode('utf-8'))
            digest.update(b'\0')
            try:
                digest.update(path.read_bytes())
            except OSError:
                digest.update(b'<unreadable>')
            digest.update(b'\0')
        result = digest.hexdigest()
        if signature is not None:
            if len(_VENV_TOOLS_CACHE) >= _VENV_TOOLS_CACHE_LIMIT:
                _VENV_TOOLS_CACHE.clear()
            _VENV_TOOLS_CACHE[key] = (signature, result)
        return result


def claude_plugin_venv_stamp(root=None) -> str:
    """The freshness stamp: `<manifest version>@<sha256 of the pinned export and tools member>`; '' when no requirements.

    Search: plugin venv freshness stamp, stamp moves on tools land.

    The version half makes every plugin update re-sync the venv even when the pinned requirements
    file did not change; the hash half makes a regenerated lock re-sync it too, and — since the
    monorepo — the tools member's sources ride in the same hash so a tools-only land re-syncs too.
    A value left by an older plugin (a plain hash) never equals this stamp, so it re-syncs once.
    """
    digest = claude_plugin_venv_requirements_hash(root)
    if not digest:
        return ''
    tools = claude_plugin_venv_tools_digest(root)
    if tools:
        digest = hashlib.sha256(f'{digest}+tools:{tools}'.encode('utf-8')).hexdigest()
    return f'{claude_plugin_venv_version(root)}@{digest}'


def claude_plugin_venv_stamp_version(stamp) -> str:
    """The version half of a stamp; '' for an old plain hash or an empty stamp.

    Search: plugin venv stamp version, parse stamp version.
    """
    text = str(stamp or '').strip()
    return text.split('@', 1)[0] if '@' in text else ''


def claude_plugin_venv_stamp_compare(incoming, installed) -> int:
    """Compare two stamps: +1 incoming is newer, 0 equal, -1 incoming is older.

    Versions are compared by their numeric dotted parts, so `0.1.134` is newer than `0.1.115`.
    An old plain hash counts as older than any versioned stamp. At equal versions a different
    digest is by rule a newer content refresh (the caller's lock/tools changed at the same
    plugin version) and therefore wins.

    Search: compare plugin venv stamps, stamp ordering.
    """
    if not installed:
        return 1
    if not incoming:
        return -1
    if str(incoming) == str(installed):
        return 0
    old_key, old_version, _ = _venv_stamp_parts(installed)
    new_key, new_version, _ = _venv_stamp_parts(incoming)
    if new_key != old_key:
        return 1 if new_key > old_key else -1
    return 1


def claude_plugin_venv_argv_install(data=None, root=None, python=None, which=None,
                                    venv=None) -> list:
    """The argv that installs the venv's dependencies from the pinned export (or the floors).

    Search: install plugin venv from pinned requirements, uv pip install pinned export.

    `uv pip install --python …` is preferred when uv is on PATH (fast, and it works without pip
    in the venv); otherwise the venv's own pip reads the same pinned file. An older plugin cache
    with no export falls back to the unpinned floors so the venv still builds.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    venv_python = str(_venv_install_python(data, venv))
    pinned = root / CLAUDE_PLUGIN_VENV_PINNED
    if pinned.is_file():
        if (which or shutil.which)('uv'):
            return ['uv', 'pip', 'install', '--python', venv_python, '-q', '-r', str(pinned)]
        return [venv_python, '-m', 'pip', 'install', '-q', '-r', str(pinned)]
    floors = root / CLAUDE_PLUGIN_VENV_FLOORS[0]
    return [venv_python, '-m', 'pip', 'install', '-q', '-r', str(floors)]


def claude_plugin_venv_tools_argv(data=None, root=None, python=None, which=None,
                                  venv=None) -> list:
    """The argv that installs the tools member non-editably from the plugin cache; [] when absent.

    Search: install clacoto-tools from plugin cache, non-editable workspace member install.

    The monorepo's pinned export carries no member line, so the tools come from the cache
    directory itself: a NON-editable local install (the editable form of the old days died
    with the replaced cache, and `uv export` would have emitted exactly that line). The
    install is `--no-deps`: every third-party pin already arrived with the export, and a
    dependency re-solve must not move a pin. An old cache without the member (a split-repo
    plugin) installs nothing extra — its export carried the tools as a git line.
    """
    root = claude_plugin_venv_root(root)
    member = root / CLAUDE_PLUGIN_VENV_TOOLS_DIR
    if not (member / 'pyproject.toml').is_file():
        return []
    data = claude_plugin_venv_data_dir(data)
    venv_python = str(_venv_install_python(data, venv))
    if (which or shutil.which)('uv'):
        return ['uv', 'pip', 'install', '--python', venv_python, '-q', '--no-deps', str(member)]
    return [venv_python, '-m', 'pip', 'install', '-q', '--no-deps', str(member)]


def claude_plugin_venv_argvs_install(data=None, root=None, python=None, which=None,
                                     venv=None) -> list:
    """Every install argv of one sync, in order: the pinned export, then the tools member floor.

    Search: plugin venv install commands, pinned export plus tools member.

    The second command is empty for a cache without a workspace member, so pre-monorepo
    caches keep their single-command behaviour.
    """
    argvs = [claude_plugin_venv_argv_install(data, root, python, which, venv)]
    extra = claude_plugin_venv_tools_argv(data, root, python, which, venv)
    if extra:
        argvs.append(extra)
    return argvs


def claude_plugin_venv_command_install(data=None, root=None, python=None, which=None,
                                       venv=None) -> str:
    """The install commands as one shell-quoted string (for a background build script).

    Search: shell install command, plugin venv install command.
    """
    argvs = claude_plugin_venv_argvs_install(data, root, python, which, venv)
    return ' && '.join(shlex.join(one) for one in argvs)


def claude_plugin_venv_env_probe(root=None) -> dict:
    """The environment of the import probe: the plugin checkout is the base root and first on PYTHONPATH.

    Search: probe environment, plugin venv probe env.
    """
    root = claude_plugin_venv_root(root)
    env = {**os.environ}
    env['CLACOTO_PATH_ROOT'] = str(root)
    floors = [root / 'src', root / 'hooks', root / 'scripts', root]
    existing = env.get('PYTHONPATH', '')
    env['PYTHONPATH'] = os.pathsep.join(str(one) for one in floors) + (
        os.pathsep + existing if existing else '')
    env[CLAUDE_PLUGIN_VENV_SYNCING_ENV] = '1'
    return env


def claude_plugin_venv_probe(venv_python, root=None, timeout=CLAUDE_PLUGIN_VENV_PROBE_TIMEOUT,
                             run=None, isolated=False):
    """Whether the venv imports `clacoto_tools` and the alias `clacoto.text_`; `(ok, detail)`.

    Search: plugin venv import probe, clacoto_tools alias import check, clacoto.text_ import check.

    `isolated` probes a release environment, which carries the core as a package: the interpreter
    sees its own packages only, no checkout, no working directory and no `PYTHON*` of the caller.
    Without it the core comes from the plugin checkout `root`.
    """
    python = Path(str(venv_python))
    if not python.is_file():
        return False, 'the venv python is missing'
    runner = run if run is not None else subprocess.run
    try:
        if isolated:
            env = {key: value for key, value in os.environ.items() if key != 'CLACOTO_PATH_ROOT'}
            env[CLAUDE_PLUGIN_VENV_SYNCING_ENV] = '1'
        else:
            env = claude_plugin_venv_env_probe(root)
        done = runner([str(python), *(['-I'] if isolated else []), '-c', CLAUDE_PLUGIN_VENV_PROBE],
                      capture_output=True, text=True, env=env, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if getattr(done, 'returncode', 1) == 0:
        return True, ''
    detail = str(getattr(done, 'stderr', '') or getattr(done, 'stdout', '') or '').strip()
    last = detail.splitlines()[-1] if detail else f'exit status {getattr(done, "returncode", 1)}'
    return False, last


def claude_plugin_venv_python_path(data=None) -> Path:
    """The interpreter consumers should run: active versioned venv, else the legacy path.

    Search: plugin venv python path, stable interpreter path.
    """
    data = claude_plugin_venv_data_dir(data)
    for one in _venv_python_candidates(data):
        if one.is_file():
            return one
    return data / 'venv' / 'bin' / 'python'


def claude_plugin_venv_stamp_read(data=None) -> str:
    """The stored freshness stamp of the active venv (empty — not stored or not readable).

    The versioned current venv's own metadata wins; the legacy stamp file is only the fallback
    for an installation that still has the pre-versioned layout.

    Search: read plugin venv stamp.
    """
    data = claude_plugin_venv_data_dir(data)
    active = _venv_active_stamp(data)
    if active:
        return active
    try:
        return (data / CLAUDE_PLUGIN_VENV_STAMP_FILE).read_text(encoding='utf-8').strip()
    except OSError:
        return ''


def claude_plugin_venv_stamp_write(data=None, stamp='') -> None:
    """Store the freshness stamp (atomically, so a concurrent reader sees old or new, never half).

    Search: write plugin venv stamp.
    """
    data = claude_plugin_venv_data_dir(data)
    _venv_write_atomic(data / CLAUDE_PLUGIN_VENV_STAMP_FILE, str(stamp))
    current = _venv_current_link(data)
    if current.is_dir():
        try:
            _venv_write_atomic(current / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE, str(stamp))
        except OSError:
            pass


def claude_plugin_venv_degraded_read(data=None) -> dict:
    """The last spoken degraded message state: `{stamp, ts, error}` or an empty dict.

    Search: read degraded venv state.
    """
    data = claude_plugin_venv_data_dir(data)
    return _venv_marker_read(data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE)


def claude_plugin_venv_degraded_write(data=None, stamp='', ts=None, error='') -> None:
    """Remember that the degraded hint for this stamp was already spoken.

    Search: write degraded venv state.
    """
    data = claude_plugin_venv_data_dir(data)
    _venv_marker_write(data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE,
                       {'stamp': str(stamp), 'ts': float(ts if ts is not None else time.time()),
                        'error': str(error or '')})


def claude_plugin_venv_degraded_clear(data=None) -> None:
    """Forget the degraded hint after a successful sync (the next failure speaks again).

    Search: clear degraded venv state.
    """
    data = claude_plugin_venv_data_dir(data)
    (data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE).unlink(missing_ok=True)


def claude_plugin_venv_failure_line(data=None, root=None, detail='') -> str:
    """One clear line with the exact fix hint — never a traceback.

    Search: plugin venv failure line.
    """
    data = claude_plugin_venv_data_dir(data)
    root = claude_plugin_venv_root(root)
    reason = str(detail or '').replace('\n', ' ').strip()
    if len(reason) > 140:
        reason = reason[:137] + '...'
    why = f' ({reason})' if reason else ''
    return (f'clacoto layer: the plugin venv is behind{why} — '
            f'`import clacoto_tools` / `import clacoto.text_` fails; fix: run '
            f'`{CLAUDE_PLUGIN_VENV_UPDATE_COMMAND}` '
            f'(log: {data / CLAUDE_PLUGIN_VENV_LOG_FILE})')


def claude_plugin_venv_newer_line(data=None, root=None, stamp='', installed='', now=None,
                                  speak=True) -> str:
    """The one quiet line for an older plugin root: keep the newer venv and reload plugins.

    The marker in the data directory remembers the older root's stamp, so automatic callers speak
    at most once for that stamp. `speak=False` returns the text without recording the marker.

    Search: plugin venv newer line.
    """
    data = claude_plugin_venv_data_dir(data)
    if speak:
        if not _venv_write_allowed(root, data):
            return ''                     # a read-only root cannot remember that it spoke
        marker = _venv_marker_read(data / CLAUDE_PLUGIN_VENV_RELOAD_FILE)
        if marker.get('stamp') == str(stamp):
            return ''
        _venv_marker_write(data / CLAUDE_PLUGIN_VENV_RELOAD_FILE,
                           {'stamp': str(stamp), 'ts': float(now if now is not None else time.time()),
                            'installed': str(installed)})
    old = claude_plugin_venv_stamp_version(stamp) or 'this plugin copy'
    new = claude_plugin_venv_stamp_version(installed) or 'a newer plugin copy'
    return (f'clacoto layer: this plugin copy ({old}) is older than the installed plugin venv '
            f'({new}) — reload plugins in this session.')


def claude_plugin_venv_sync(root=None, data=None, create_missing=True, probe_current=False,
                            wait_seconds=CLAUDE_PLUGIN_VENV_SYNC_WAIT_SECONDS, run=None, python=None,
                            timeout=CLAUDE_PLUGIN_VENV_INSTALL_TIMEOUT, now=None) -> dict:
    """Bring the plugin's versioned venv to the pinned runtime deps; failure-soft report.

    Search: sync plugin venv, refresh plugin venv after update, install pinned deps into plugin venv,
    verify plugin venv imports clacoto_tools and clacoto.text_.

    This is the explicit install/refresh command and may wait as long as its lock timeout says.
    It builds `venvs/<stamp>` aside, probes it, and only then atomically switches `venvs/current`.
    A missing venv is created only when `create_missing` (SessionStart's first build); hooks pass
    False. A failure never switches the current link and leaves the old stamp in place. An older
    root never replaces a newer venv: it keeps the newer one and reports the reload line. When
    the data directory has any release list or a release holds its lock, the release owns the
    environment and this session sync refuses without building or carrying packages.

    Args:
        root: the plugin root (`${CLAUDE_PLUGIN_ROOT}` or a checkout).
        data: the plugin data directory.
        create_missing: build the venv when it is absent.
        probe_current: also run the import probe when the stamp already matches.
        wait_seconds: how long to wait for another session's build lock.
        run: a subprocess.run replacement (tests record the commands).
        python: the interpreter that creates a missing venv (default: this process).
        timeout: the install timeout, seconds.
        now: timestamp override for the one-time marker (tests).

    Returns:
        dict: `{action, ok, stamp, line, error, log}`. `action` is `current`, `synced`,
        `created`, `failed`, `running`, `newer` or `absent`; `line` is '' when silent, else one line.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    report = {'action': 'skipped', 'ok': False, 'stamp': '', 'line': '',
              'error': None, 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
    build_target = None
    try:
        stamp = claude_plugin_venv_stamp(root)
        if not stamp:
            report['action'] = 'failed'
            report['error'] = 'no requirements file to sync from'
            report['line'] = claude_plugin_venv_failure_line(data, root, report['error'])
            return report
        report['stamp'] = stamp
        if not _venv_write_allowed(root, data):
            # A checkout that is not the installed plugin never writes into this data directory.
            report['action'] = 'skipped'
            report['ok'] = True
            report['line'] = _venv_read_only_line(data, root)
            return report
        current_python = _venv_current_python(data)
        installed = claude_plugin_venv_stamp_read(data)
        present_python = claude_plugin_venv_python_path(data)
        present = present_python.is_file() or (data / 'venv').is_dir() or current_python.is_file()
        stamp_lied = False
        release_stamp = _venv_release_active_stamp(data)
        release_current = bool(
            current_python.is_file() and release_stamp
            and _venv_release_version_matches(stamp, release_stamp))
        if release_current:
            if probe_current:
                ok, detail = claude_plugin_venv_probe(current_python, root, run=run)
                if not ok:
                    report['action'] = 'failed'
                    report['error'] = detail
                    report['line'] = claude_plugin_venv_failure_line(data, root, detail)
                    return report
            report['action'] = 'current'
            report['ok'] = True
            _venv_repair_legacy(data, python)
            claude_plugin_venv_degraded_clear(data)
            return report
        if _venv_release_list_exists(data) or _venv_ship_lock_held(data):
            # One owner of `current`: once any release list exists, or a release holds
            # its lock, the hook never switches or carries packages. It only says which
            # command moves the environment.
            report['action'] = 'release'
            report['ok'] = True
            report['line'] = ('clacoto layer: a release owns the current environment — '
                              f'run `{CLAUDE_PLUGIN_VENV_UPDATE_COMMAND}` to move it.')
            return report
        if not present and not create_missing:
            report['action'] = 'absent'
            return report
        if current_python.is_file() and installed == stamp:
            if not probe_current:
                report['action'] = 'current'
                report['ok'] = True
                _venv_repair_legacy(data, python)
                claude_plugin_venv_degraded_clear(data)
                return report
            ok, detail = claude_plugin_venv_probe(current_python, root, run=run)
            if ok:
                report['action'] = 'current'
                report['ok'] = True
                _venv_repair_legacy(data, python)
                claude_plugin_venv_degraded_clear(data)
                return report
            stamp_lied = True
            report['error'] = detail                 # the stamp lied: re-sync below
        elif installed and present_python.is_file() and \
                claude_plugin_venv_stamp_compare(stamp, installed) < 0:
            report['action'] = 'newer'
            report['ok'] = True
            report['line'] = claude_plugin_venv_newer_line(
                data, root, stamp, installed, now=now, speak=False)
            return report
        # An old installer with a LIVE pid file may be mid-mutation of the legacy venv: give it a
        # short bounded moment, then back off and keep the current venv instead of racing it.
        deadline = time.monotonic() + CLAUDE_PLUGIN_VENV_LEGACY_LOCK_WAIT
        while _venv_legacy_lock_state(data)[0] == 'live':
            if time.monotonic() >= deadline:
                report.update(_venv_running_report(
                    data, root, stamp, 'an older plugin installer still holds its lock'))
                return report
            time.sleep(0.1)
        data.mkdir(parents=True, exist_ok=True)
        lock = _venv_lock_file(data)
        if not _venv_lock_acquire(lock, wait_seconds):
            fast = _venv_fast_report(data, root, stamp, claude_plugin_venv_stamp_read(data),
                                     claude_plugin_venv_python_path(data), python, now)
            if fast and not (stamp_lied and fast['action'] == 'current'):
                report.update(fast)
                return report
            report.update(_venv_running_report(
                data, root, stamp, 'another session is syncing the plugin venv'))
            return report
        try:
            # Another session may have finished while we waited; re-read under the lock.
            _venv_legacy_lock_clear_if_dead(data)
            fast = _venv_fast_report(data, root, stamp, claude_plugin_venv_stamp_read(data),
                                     claude_plugin_venv_python_path(data), python, now,
                                     locked=True)
            if fast and not (stamp_lied and fast['action'] == 'current'):
                report.update(fast)
                return report
            present_python = claude_plugin_venv_python_path(data)
            had_venv = present_python.is_file() or (data / 'venv').is_dir()
            venvs = _venv_venvs_dir(data)
            venvs.mkdir(parents=True, exist_ok=True)
            _venv_cleanup_children(data)
            carry_sources = _venv_carry_sources(data)
            target = _venv_build_target(data, stamp)
            build_target = target
            if target.exists():
                shutil.rmtree(target)
            log = data / CLAUDE_PLUGIN_VENV_LOG_FILE
            _venv_run([str(python or sys.executable), '-m', 'venv', str(target)],
                      log, run, timeout)
            for argv in claude_plugin_venv_argvs_install(data, root, python, venv=target):
                _venv_run(argv, log, run, timeout)
            carry_imports, carry_errors = _venv_carry_over(data, root, target, carry_sources)
            if carry_errors:
                # The user's own packages could not be carried: keep the old venv in charge.
                report['action'] = 'failed'
                report['error'] = 'carry-over failed: ' + '; '.join(carry_errors)
                report['line'] = claude_plugin_venv_failure_line(data, root, report['error'])
                return report
            venv_python = target / 'bin' / 'python'
            ok, detail = claude_plugin_venv_probe(venv_python, root, run=run)
            if not ok:
                report['action'] = 'failed'
                report['error'] = detail
                report['line'] = claude_plugin_venv_failure_line(data, root, detail)
                return report
            bad = _venv_carry_verify(venv_python, carry_imports, run=run)
            if bad:
                report['action'] = 'failed'
                report['error'] = 'carried packages do not import: ' + ', '.join(bad)
                report['line'] = claude_plugin_venv_failure_line(data, root, report['error'])
                return report
            try:
                previous_target = Path(os.readlink(_venv_current_link(data))).name
            except OSError:
                previous_target = ''
            _venv_write_atomic(target / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE, stamp)
            _venv_switch_current(data, target.name)
            build_target = None
            claude_plugin_venv_stamp_write(data, stamp)
            _venv_wrapper_install(data, python or sys.executable)
            _venv_cleanup_children(data, keep={previous_target})
            claude_plugin_venv_degraded_clear(data)
            _venv_reload_clear(data)
            report['action'] = 'synced' if had_venv else 'created'
            report['ok'] = True
            report['line'] = (f'clacoto layer: the plugin venv was synced for '
                              f'{claude_plugin_venv_version(root) or "this plugin"} '
                              f'(clacoto_tools and clacoto.text_ imports pass).')
            return report
        finally:
            if build_target is not None and build_target.exists() and \
                    not _venv_is_current_target(data, build_target.name):
                shutil.rmtree(build_target, ignore_errors=True)
            _venv_lock_release(lock)
    except Exception as exc:                            # noqa: BLE001 — the sync never breaks a session
        report['action'] = 'failed'
        report['error'] = str(exc)
        report['line'] = claude_plugin_venv_failure_line(data, root, str(exc))
        return report


def claude_plugin_venv_release_build(data_dir, release, timeout=None, run=None, python=None) -> dict:
    """Build `venvs/<stamp>` from one release list and nothing else; never touch `current`.

    Search: build release environment from release list, install ecosystem packages at full
    commit, install locked third-party versions, pip check release environment.

    The release list is the whole truth: every ecosystem package is installed from its source at
    the full commit, every third-party package at the exact version in `locked`, and no package is
    carried over from an earlier generation. A copy of the list and the active-stamp marker are
    written only after the build, the import probe and `pip check` pass. A failed or timed-out
    build removes only this generation's unfinished directory; `current` and other generations
    stay untouched.

    A finished `venvs/<stamp>` is never built over: when its stored list, every installed
    distribution, every RECORD hash, `pip check` and the probe all agree, it is reused and
    `reused` is true; any difference refuses and names the command that moves it by hand.

    Args:
        data_dir: the plugin data directory holding `venvs/`.
        release: the release list dict (`stamp`, `packages`, `locked`, ...).
        timeout: per-command install timeout, seconds; None — the module default.
        run: a subprocess.run replacement (tests record the commands).
        python: the interpreter that creates the venv (default: this process).

    Returns:
        dict: `{ok, stamp, path, python, log, error, detail}`.
    """
    data = Path(data_dir)
    payload = release if isinstance(release, dict) else {}
    stamp = str(payload.get('stamp') or '')
    packages = payload.get('packages')
    locked = payload.get('locked')
    report = {'ok': False, 'stamp': stamp, 'path': '', 'python': '',
              'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE), 'error': None,
              'detail': '', 'reused': False}
    if not stamp or not isinstance(packages, list) or not packages:
        report['error'] = 'release list has no stamp or no packages'
        return report
    if not isinstance(locked, dict):
        report['error'] = 'release list locked table is not an object'
        return report
    if _venv_is_current_target(data, _venv_dir_name(stamp)) or \
            _venv_release_active_stamp(data) == stamp:
        report['error'] = f'release environment {stamp} is already current; refusing to build over it'
        return report
    seconds = float(timeout) if timeout is not None else CLAUDE_PLUGIN_VENV_INSTALL_TIMEOUT
    lock = _venv_lock_file(data)
    if not _venv_lock_acquire(lock, CLAUDE_PLUGIN_VENV_SYNC_WAIT_SECONDS):
        report['error'] = 'another plugin venv build holds the build lock'
        return report
    target = None
    try:
        venvs = _venv_venvs_dir(data)
        venvs.mkdir(parents=True, exist_ok=True)
        target = venvs / _venv_dir_name(stamp)
        if target.exists() or target.is_symlink():
            if _venv_is_finished(target):
                differences, installed = _venv_release_finished_differences(
                    target, payload, stamp, seconds, run)
                if differences:
                    report['error'] = _venv_release_refusal(stamp, differences)
                    return report
                report.update({
                    'ok': True, 'path': str(target),
                    'python': str(target / 'bin' / 'python'), 'reused': True,
                    'detail': f'took the finished environment {stamp}: '
                              f'{installed} packages checked'})
                return report
            if target.is_symlink() or target.is_file():
                target.unlink()
            else:
                shutil.rmtree(target)
        log = data / CLAUDE_PLUGIN_VENV_LOG_FILE
        _venv_run([str(python or sys.executable), '-m', 'venv', str(target)], log, run, seconds)
        venv_python = target / 'bin' / 'python'
        for one in packages:
            argv = _venv_release_package_argv(venv_python, one)
            _venv_run(argv, log, run, seconds)
        for name in sorted(str(key) for key in locked):
            version = str(locked[name])
            if not name or not version:
                raise RuntimeError(f'release list locked entry {name!r} has no version')
            _venv_run(_venv_pip_argv(venv_python, 'install', ['--no-deps', f'{name}=={version}']),
                      log, run, seconds)
        _venv_run(_venv_pip_check_argv(venv_python), log, run, seconds)
        ok, detail = claude_plugin_venv_probe(venv_python, run=run, isolated=True)
        if not ok:
            raise RuntimeError(f'release environment probe failed: {detail or "import failed"}')
        _venv_write_atomic(target / CLAUDE_PLUGIN_VENV_RELEASE_FILE,
                           json.dumps(payload, sort_keys=True, separators=(',', ':'),
                                      ensure_ascii=True))
        _venv_write_atomic(target / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE, stamp)
        detail = (f'built {stamp} from {len(packages)} package(s), '
                  f'{len(locked)} locked package(s)')
        report.update({'ok': True, 'path': str(target), 'python': str(venv_python),
                       'detail': detail})
        return report
    except Exception as exc:                            # noqa: BLE001 — build failure is a report
        report['error'] = str(exc) or type(exc).__name__
        if target is not None and (target.exists() or target.is_symlink()) \
                and not _venv_is_current_target(data, target.name) \
                and not _venv_is_finished(target):
            if target.is_symlink() or target.is_file():
                target.unlink(missing_ok=True)
            else:
                shutil.rmtree(target, ignore_errors=True)
        return report
    finally:
        _venv_lock_release(lock)


def claude_plugin_venv_release_switch(data_dir, stamp, run=None) -> dict:
    """Atomically point `venvs/current` at a complete, probed release generation.

    Search: switch release environment, atomic current link switch, refuse unfinished release
    generation, refuse failed release probe.

    The generation must exist, carry a release list whose stamp matches, and pass the import
    probe. A missing, unfinished or failed generation leaves `current` exactly as it was. The
    previous generation is kept beside the new one; cleanup never removes it.

    Rollback names a directory, not a release stamp: a session generation built under a sibling
    name is accepted when its own stamp and directory name agree, and the exact directory wins
    over any same-stamp sibling.

    Args:
        data_dir: the plugin data directory holding `venvs/`.
        stamp: the release stamp or the directory name naming `venvs/<stamp>`.
        run: a subprocess.run replacement (tests record the commands).

    Returns:
        dict: `{ok, stamp, previous, path, error}`.
    """
    data = Path(data_dir)
    requested = str(stamp or '')
    report = {'ok': False, 'stamp': requested, 'previous': '', 'path': '', 'error': None}
    if not requested:
        report['error'] = 'release switch needs a stamp'
        return report
    target = _venv_release_target(data, requested)
    report['path'] = str(target)
    if not target.is_dir() or target.is_symlink():
        report['error'] = f'release environment {requested} is missing'
        return report
    try:
        stored = json.loads((target / CLAUDE_PLUGIN_VENV_RELEASE_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        stored = None
    marker = target / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE
    try:
        marked = marker.read_text(encoding='utf-8').strip()
    except OSError:
        marked = ''
    stamp = _venv_release_switch_stamp(target, requested, stored, marked)
    if not stamp:
        stored_stamp = str(stored.get('stamp') or '') if isinstance(stored, dict) else ''
        if stored_stamp and stored_stamp != marked:
            report['error'] = (f'release environment {requested} is unfinished '
                               '(stamp marker missing or different)')
        else:
            report['error'] = (f'release environment {requested} is unfinished '
                               '(no matching release list)')
        return report
    report['stamp'] = stamp
    lock = _venv_lock_file(data)
    if not _venv_lock_acquire(lock, CLAUDE_PLUGIN_VENV_SYNC_WAIT_SECONDS):
        report['error'] = 'another plugin venv build holds the build lock'
        return report
    try:
        ok, detail = claude_plugin_venv_probe(target / 'bin' / 'python', run=run, isolated=True)
        if not ok:
            report['error'] = f'release environment {stamp} failed its probe: {detail or "import failed"}'
            return report
        try:
            previous = Path(os.readlink(_venv_current_link(data))).name
        except OSError:
            previous = ''
        _venv_switch_current(data, target.name)
        _venv_write_atomic(data / CLAUDE_PLUGIN_VENV_STAMP_FILE, stamp)
        report.update({'ok': True, 'previous': previous})
        return report
    except Exception as exc:                            # noqa: BLE001 — switch failure is a report
        report['error'] = str(exc) or type(exc).__name__
        return report
    finally:
        _venv_lock_release(lock)


def claude_plugin_venv_release_cleanup(data_dir, previous='') -> dict:
    """Report old environments after a green release; never remove one.

    Search: release environment report, old release venvs, move old release environments to
    trash, keep two old generations.

    Current, `previous`, the two newest older listed generations and every generation named by
    a live process are kept. What remains is reported with its size and the one-line command
    that moves it to the trash by hand. Only complete release generations (a matching release
    list and active stamp) count as listed; a directory without a release list is left alone.
    An unreadable current link, an unknown process table or a held build lock reports an error
    and moves nothing.
    """
    data = Path(data_dir)
    venvs = _venv_venvs_dir(data)
    report = {'ok': False, 'kept': [], 'old': [], 'removed': [], 'sizes': {},
              'bytes': 0, 'line': '', 'error': None}
    if not venvs.is_dir():
        report['ok'] = True
        return report
    try:
        current = Path(os.readlink(_venv_current_link(data))).name
    except OSError:
        report['error'] = 'current link is unreadable; keeping every generation'
        return report
    live = _venv_live_generations(data)
    if live is None:
        report['error'] = 'live process table is unavailable; keeping every generation'
        return report
    lock = _venv_lock_file(data)
    if not _venv_lock_acquire(lock, 0):
        report['error'] = 'another plugin venv build holds the build lock'
        return report
    try:
        listed = []
        keep = {current}
        previous_raw = str(previous or '')
        try:
            entries = list(venvs.iterdir())
        except OSError as bad:
            report['error'] = f'cannot list generations: {bad}'
            return report
        for entry in entries:
            if entry.name in (CLAUDE_PLUGIN_VENV_CURRENT_LINK, current) or entry.is_symlink():
                continue
            if not entry.is_dir() or entry.name in live:
                continue
            stamp = _venv_release_stamp(entry)
            if not stamp:
                continue
            if previous_raw and (entry.name in (previous_raw, _venv_dir_name(previous_raw))
                                 or stamp == previous_raw):
                keep.add(entry.name)
                continue
            try:
                mtime = entry.stat().st_mtime
            except OSError:
                continue
            listed.append((mtime, entry))
        listed.sort(key=lambda one: one[0], reverse=True)
        newest = [entry.name for _mtime, entry in listed[:2]]
        keep.update(newest)
        keep.update(live)
        old = [entry for _mtime, entry in listed if entry.name not in keep]
        for entry in old:
            try:
                report['sizes'][entry.name] = _venv_directory_size(entry)
            except OSError:
                report['sizes'][entry.name] = 0
            report['old'].append(entry.name)
        report['old'].sort()
        report['sizes'] = {name: report['sizes'][name] for name in report['old']}
        report['bytes'] = sum(report['sizes'].values())
        if report['old']:
            named = ', '.join(
                f'{name} ({report["sizes"].get(name, 0)} bytes)' for name in report['old'])
            report['line'] = (
                f'clacoto layer: {len(report["old"])} old plugin environment(s) kept for the '
                f'trash: {named}; move them by hand: {CLAUDE_PLUGIN_VENV_OLD_COMMAND}')
        report['kept'] = sorted(keep)
        report['ok'] = report['error'] is None
        return report
    finally:
        _venv_lock_release(lock)

def claude_plugin_venv_ensure(root=None, data=None, python=None, now=None) -> dict:
    """Ensure the plugin venv for a start: a working venv is used at once; never builds, never waits.

    Search: ensure plugin venv before hook, plugin venv freshness guard, degraded venv one line message.

    Hooks, CLIs and interpreter starts call this before they use the venv; it does nothing but a
    few stats and, at most, one small file read. A working venv — one whose interpreter file is
    there — is used at once even when its stamp is newer, older or merely different; the last two
    answer with at most one quiet line naming the update command. A missing venv is `absent` and
    is left to SessionStart's background build; a root that may not write the data directory
    says `skipped` and changes nothing there. The call never builds, never waits and never
    spawns; a current venv may get its old interpreter wrapper repaired, under a build lock that is
    tried once and never waited for. Nothing about it raises.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    stamp = claude_plugin_venv_stamp(root)
    report_base = {'action': 'skipped', 'ok': False, 'stamp': stamp, 'line': '',
                   'error': None, 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
    if not stamp:
        return {**report_base, 'action': 'failed', 'error': 'no requirements file',
                'line': claude_plugin_venv_failure_line(data, root, 'no requirements file')}
    current_python = _venv_current_python(data)
    present_python = claude_plugin_venv_python_path(data)
    if not (current_python.is_file() or present_python.is_file()):
        if not _venv_write_allowed(root, data):
            return {**report_base, 'action': 'skipped', 'ok': True,
                    'line': _venv_read_only_line(data, root)}
        return {**report_base, 'action': 'absent'}
    stored = claude_plugin_venv_stamp_read(data)
    now = float(now if now is not None else time.time())
    if stored != stamp:
        release_stamp = _venv_release_active_stamp(data)
        if release_stamp and _venv_release_version_matches(stamp, release_stamp):
            if _venv_write_allowed(root, data):
                _venv_repair_legacy(data, python)
                claude_plugin_venv_degraded_clear(data)
            return {**report_base, 'action': 'current', 'ok': True}
        if claude_plugin_venv_stamp_compare(stamp, stored) < 0:
            return {**report_base, 'action': 'newer', 'ok': True,
                    'line': claude_plugin_venv_newer_line(data, root, stamp, stored, now=now,
                                                          speak=True)}
        return {**report_base, 'action': 'stale', 'ok': True,
                'line': _venv_behind_line(data, root, stamp, stored, now=now)}
    if _venv_write_allowed(root, data):
        _venv_repair_legacy(data, python)
        claude_plugin_venv_degraded_clear(data)
    return {**report_base, 'action': 'current', 'ok': True}


def claude_plugin_venv_refresh_start(root=None, data=None, python=None) -> bool:
    """Start one background build for this root's stamp; False when nothing has to or can be built.

    SessionStart uses this for a brand-new machine — the only place a background build still
    starts. The builder is the explicit sync in a detached child; its flock makes concurrent
    starts collapse to one install and its versioned target is switched in atomically only after
    the probe and the carry-over verification pass. A working venv needs no build; a root that
    may not write the data directory starts none; a machine with any release list starts none.

    Search: refresh plugin venv start.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    stamp = claude_plugin_venv_stamp(root)
    if not stamp or not _venv_write_allowed(root, data):
        return False
    if _venv_release_list_exists(data) or _venv_ship_lock_held(data):
        return False
    if _venv_current_python(data).is_file() or \
            claude_plugin_venv_python_path(data).is_file():
        return False
    return _venv_spawn_build(root, data, python)


def claude_plugin_venv_degrade_say(root=None, data=None, detail='', now=None) -> str:
    """One-time degraded line for a venv that cannot be synced or whose imports failed.

    The marker in the data directory remembers the stamp the hint was spoken for; the same stamp
    stays silent on later calls, a new version (or a successful sync) speaks again. A root that
    may not write the marker says the line every time — a rare path, and silence would hide a
    real breakage.

    Search: degraded venv message.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    stamp = claude_plugin_venv_stamp(root)
    if not _venv_write_allowed(root, data):
        return claude_plugin_venv_failure_line(data, root, detail)
    marker = claude_plugin_venv_degraded_read(data)
    if marker.get('stamp') == stamp:
        return ''
    claude_plugin_venv_degraded_write(data, stamp, ts=now, error=detail)
    return claude_plugin_venv_failure_line(data, root, detail)


def claude_plugin_venv_python_is_plugin(py, data=None) -> bool:
    """Whether the interpreter path belongs to this plugin's data-directory venvs.

    Search: plugin python check.
    """
    if not py:
        return False
    data = claude_plugin_venv_data_dir(data)
    try:
        target = Path(os.path.abspath(str(py)))
    except OSError:
        return False
    for one in _venv_python_candidates(data):
        if target == Path(os.path.abspath(str(one))):
            return True
    # Any versioned generation under `<data>/venvs/<stamp>/bin/` also belongs to the plugin.
    try:
        if target.parent.name == 'bin' and target.parent.parent.parent == \
                Path(os.path.abspath(str(_venv_venvs_dir(data)))):
            return True
    except OSError:
        pass
    return False


def _venv_registry_install_paths():
    """The install paths the plugin registry names for this home; empty when unreadable."""
    try:
        text = (Path(os.path.expanduser('~')) / CLAUDE_PLUGIN_VENV_REGISTRY).read_text(
            encoding='utf-8')
        entry = json.loads(text)
    except (OSError, ValueError):
        return ()
    plugins = entry.get('plugins') if isinstance(entry, dict) else None
    if not isinstance(plugins, dict):
        return ()
    found = []
    for one in plugins.values():
        for scope in one if isinstance(one, list) else ():
            place = scope.get('installPath') if isinstance(scope, dict) else None
            if place:
                found.append(place)
    return found


def _venv_write_allowed(root=None, data=None) -> bool:
    """Whether this process may write into the plugin data directory.

    Search: checkout must not touch live plugin data, plugin data write gate, installed plugin
    registry installPath check.

    A checkout run from the real home resolves the data directory to the LIVE plugin's directory
    by name pattern — and once migrated it there. Writing is allowed only when the caller pinned
    the place with `CLAUDE_PLUGIN_DATA` or this root is the installed copy the plugin registry
    names; any other root reads the venv and changes nothing.
    """
    if str(os.environ.get('CLAUDE_PLUGIN_DATA') or '').strip():
        return True
    try:
        here = Path(root if root is not None else CLAUDE_PLUGIN_VENV_ROOT).resolve()
    except OSError:
        return False
    for place in _venv_registry_install_paths():
        try:
            if Path(place).resolve() == here:
                return True
        except OSError:
            continue
    return False


def _venv_read_only_line(data=None, root=None) -> str:
    """The one line a read-only checkout says instead of touching the shared venv."""
    return (f'clacoto layer: this plugin copy does not update the shared plugin venv '
            f'(a checkout, not the installed plugin) — update it with: '
            f'`{CLAUDE_PLUGIN_VENV_UPDATE_COMMAND}`')


def _venv_fast_report(data: Path, root: Path, stamp: str, installed: str, present_python: Path,
                      python=None, now=None, locked=False) -> dict:
    """The `newer`/`current` answer for a stamp read, or None when neither fast path fits.

    An older root never replaces a newer venv; an equal stamp is already current and repairs
    the legacy dispatcher on the way out. Callers are behind the write gate; `locked=True`
    is for a caller that already holds the build lock.
    """
    if installed and present_python.is_file() and \
            claude_plugin_venv_stamp_compare(stamp, installed) < 0:
        return {'action': 'newer', 'ok': True,
                'line': claude_plugin_venv_newer_line(data, root, stamp, installed, now=now,
                                                      speak=False)}
    release_stamp = _venv_release_active_stamp(data)
    if release_stamp and _venv_current_python(data).is_file() and \
            _venv_release_version_matches(stamp, release_stamp):
        _venv_repair_legacy(data, python, locked=locked)
        claude_plugin_venv_degraded_clear(data)
        return {'action': 'current', 'ok': True, 'line': ''}
    if _venv_current_python(data).is_file() and installed == stamp:
        _venv_repair_legacy(data, python, locked=locked)
        claude_plugin_venv_degraded_clear(data)
        return {'action': 'current', 'ok': True, 'line': ''}
    return None


def _venv_running_report(data: Path, root: Path, stamp: str, error: str) -> dict:
    """The `running` answer after a bounded wait: a working venv must keep serving the session.

    Another builder is still at work — a session whose venv works is not broken by that, so the
    answer is `ok` with one quiet line. Only a machine with no working venv gets the failure line.
    """
    if _venv_current_python(data).is_file() or claude_plugin_venv_python_path(data).is_file():
        return {'action': 'running', 'ok': True, 'stamp': stamp, 'error': None,
                'line': 'clacoto layer: a plugin venv update is already running — '
                        'the current venv stays in use.'}
    return {'action': 'running', 'ok': False, 'stamp': stamp, 'error': error,
            'line': claude_plugin_venv_failure_line(data, root, error)}


def _venv_tools_signature(member: Path, manifest: Path, files) -> tuple:
    """Metadata of the tools member's install face; None when it cannot be stat'ed."""
    try:
        info = manifest.stat()
        parts = [(str(manifest), info.st_mtime_ns, info.st_size, info.st_ctime_ns)]
        for path in files:
            info = path.stat()
            parts.append((str(path), info.st_mtime_ns, info.st_size, info.st_ctime_ns))
        return tuple(parts)
    except OSError:
        return None


def _venv_behind_line(data: Path, root: Path, stamp: str, stored: str, now=None) -> str:
    """The one-time update-command line for a working venv that is behind this root.

    The marker in the data directory remembers the stamp the line was spoken for; a root that
    may not write the marker stays silent — the working venv serves it unchanged.
    """
    if not _venv_write_allowed(root, data):
        return ''
    marker = _venv_marker_read(data / CLAUDE_PLUGIN_VENV_BEHIND_FILE)
    if marker.get('stamp') == str(stamp):
        return ''
    _venv_marker_write(data / CLAUDE_PLUGIN_VENV_BEHIND_FILE,
                       {'stamp': str(stamp),
                        'ts': float(now if now is not None else time.time()),
                        'installed': str(stored)})
    version = claude_plugin_venv_stamp_version(stamp) or 'this plugin copy'
    return (f'clacoto layer: the plugin venv is behind {version} — it stays in use; '
            f'update it with: `{CLAUDE_PLUGIN_VENV_UPDATE_COMMAND}`')


# ------------------------------------------------------------------ internals

def _venv_stamp_parts(stamp):
    """`(version key, version text, digest)`: a plain old hash gets the lowest version key."""
    text = str(stamp or '').strip()
    if '@' not in text:
        return (-1,), '', text
    version, digest = text.split('@', 1)
    numbers = []
    for part in version.replace('-', '.').replace('_', '.').split('.'):
        digits = ''.join(ch for ch in part if ch.isdigit())
        if digits:
            numbers.append(int(digits))
    return tuple(numbers), version, digest


def _venv_dir_name(stamp: str) -> str:
    """The directory name of a stamp: the stamp itself when path-safe, else its sha256."""
    text = str(stamp or '')
    if text and all(ch.isalnum() or ch in '._@+-' for ch in text) and '..' not in text:
        return text
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _venv_venvs_dir(data: Path) -> Path:
    return data / CLAUDE_PLUGIN_VENV_VENVS_DIR


def _venv_current_link(data: Path) -> Path:
    return _venv_venvs_dir(data) / CLAUDE_PLUGIN_VENV_CURRENT_LINK


def _venv_current_python(data: Path, name='python') -> Path:
    return _venv_current_link(data) / 'bin' / name


def _venv_python_candidates(data: Path):
    for base in (_venv_current_link(data), data / 'venv', data / CLAUDE_PLUGIN_VENV_LEGACY_VENV):
        for name in ('python', 'python3'):
            yield base / 'bin' / name


def _venv_install_python(data: Path, venv=None) -> Path:
    if venv is not None:
        return Path(venv) / 'bin' / 'python'
    return claude_plugin_venv_python_path(data)


def _venv_active_stamp(data: Path) -> str:
    """The stamp recorded inside the current versioned venv, or its symlink target stamp."""
    current = _venv_current_link(data)
    try:
        text = (current / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).read_text(
            encoding='utf-8').strip()
    except OSError:
        text = ''
    if text:
        return text
    try:
        payload = json.loads((current / CLAUDE_PLUGIN_VENV_RELEASE_FILE).read_text(
            encoding='utf-8'))
    except (OSError, ValueError):
        payload = None
    if isinstance(payload, dict) and str(payload.get('stamp') or '').strip():
        return str(payload['stamp']).strip()
    try:
        target = os.readlink(current)
    except OSError:
        return ''
    name = Path(target).name
    return name if '@' in name else ''


def _venv_write_atomic(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(
        target.name + f'.{os.getpid()}.{threading.get_ident()}.{time.time_ns()}.tmp')
    tmp.write_text(str(text), encoding='utf-8')
    os.replace(tmp, target)


def _venv_marker_read(path: Path) -> dict:
    try:
        one = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return one if isinstance(one, dict) else {}


def _venv_marker_write(path: Path, payload: dict) -> None:
    _venv_write_atomic(path, json.dumps(payload))


def _venv_reload_clear(data: Path) -> None:
    (data / CLAUDE_PLUGIN_VENV_RELOAD_FILE).unlink(missing_ok=True)


def _venv_lock_file(data: Path) -> Path:
    return data / CLAUDE_PLUGIN_VENV_FLOCK_FILE


def _venv_ship_lock_held(data: Path) -> bool:
    """Whether a release holds its lock on the data directory."""
    return claude_plugin_release_lock_held(data)


def _venv_release_list_exists(data: Path) -> bool:
    """Whether the data directory has any release list, so the release owns its environments."""
    try:
        return any((data / CLAUDE_PLUGIN_VENV_RELEASES_DIR).glob('*.json'))
    except OSError:
        return False


def _venv_is_current_target(data: Path, name: str) -> bool:
    try:
        return Path(os.readlink(_venv_current_link(data))).name == name
    except OSError:
        return False


def _venv_is_finished(entry: Path) -> bool:
    """Whether a generation carries the metadata of a finished environment."""
    try:
        return ((entry / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).is_file()
                or (entry / CLAUDE_PLUGIN_VENV_RELEASE_FILE).is_file())
    except OSError:
        return False


def _venv_build_target(data: Path, stamp: str) -> Path:
    """The directory a session build uses: `venvs/<stamp>`, or a fresh sibling when taken.

    A lying stamp on the active venv needs a rebuild beside it, and an older finished generation
    with the same name is the way back and is never built over. Both get a fresh sibling: the
    current generation stays intact and the old one is not touched until the new probe passes.
    Only an unfinished directory is reused (and cleared by the builder as its own failed build).
    A release build never calls this; it reuses or refuses the exact stamp instead.
    """
    base = _venv_dir_name(stamp)
    venvs = _venv_venvs_dir(data)
    target = venvs / base
    if target.exists() or target.is_symlink():
        if _venv_is_current_target(data, base) or _venv_is_finished(target):
            target = venvs / f'{base}~{time.time_ns()}'
    return target


def _venv_release_stamp(entry: Path) -> str:
    """The stamp a complete listed generation carries, or '' when it is not a listed one.

    A fresh sibling built beside an existing generation keeps the stamp inside its metadata;
    its directory name is `<stamp>~<nanoseconds>`, so the name is accepted either exact or with
    that suffix.
    """
    release_file = entry / CLAUDE_PLUGIN_VENV_RELEASE_FILE
    active_file = entry / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE
    try:
        if not release_file.is_file() or not active_file.is_file():
            return ''
        stored = json.loads(release_file.read_text(encoding='utf-8'))
        active = active_file.read_text(encoding='utf-8').strip()
    except (OSError, ValueError):
        return ''
    stamp = str(stored.get('stamp') or '') if isinstance(stored, dict) else ''
    if not stamp or active != stamp:
        return ''
    base = _venv_dir_name(stamp)
    if entry.name != base and not entry.name.startswith(base + '~'):
        return ''
    return stamp


def _venv_release_target(data: Path, stamp: str) -> Path:
    """The exact generation named by a stamp or directory, else its newest listed sibling."""
    venvs = _venv_venvs_dir(data)
    text = str(stamp or '')
    if text and text not in ('.', '..') and Path(text).name == text:
        exact = venvs / text
        try:
            if exact.exists() or exact.is_symlink():
                return exact
        except OSError:
            pass
    base = _venv_dir_name(text)
    entries = []
    try:
        entries = list(venvs.iterdir())
    except OSError:
        return venvs / base
    candidates = []
    for entry in entries:
        if entry.name != base and not entry.name.startswith(base + '~'):
            continue
        if entry.is_symlink() or not entry.is_dir():
            continue
        if entry.name != base and _venv_release_stamp(entry) != stamp:
            continue
        try:
            mtime = entry.stat().st_mtime_ns
        except OSError:
            mtime = 0
        candidates.append((mtime, entry))
    if not candidates:
        return venvs / base
    candidates.sort(key=lambda one: one[0], reverse=True)
    return candidates[0][1]


_VENV_RELEASE_BOOTSTRAP = ('pip', 'setuptools')
_VENV_RELEASE_DISTRIBUTIONS = (
    "import importlib.metadata as metadata, json\n"
    "rows = []\n"
    "for dist in metadata.distributions():\n"
    "    try:\n"
    "        direct = dist.read_text('direct_url.json') or ''\n"
    "    except Exception:\n"
    "        direct = ''\n"
    "    path = getattr(dist, '_path', '')\n"
    "    rows.append({'name': str(dist.metadata.get('Name') or ''),\n"
    "                 'version': str(dist.version or ''),\n"
    "                 'direct_url': direct, 'path': str(path or '')})\n"
    "print(json.dumps(rows))\n"
)


def _venv_release_switch_stamp(target: Path, requested: str, stored, marked: str) -> str:
    """The stamp a switch target carries, or '' when it is not a complete generation."""
    listed = _venv_release_stamp(target)
    if listed:
        return listed
    if isinstance(stored, dict) and str(stored.get('stamp') or ''):
        return ''
    base = _venv_dir_name(marked)
    if not marked or not (target / 'bin' / 'python').is_file():
        return ''
    if target.name != base and not target.name.startswith(base + '~'):
        return ''
    return marked


def _venv_release_running_env() -> dict:
    """Environment for a check that must see the generation and never caller sources."""
    env = {**os.environ, CLAUDE_PLUGIN_VENV_SYNCING_ENV: '1'}
    env.pop('PYTHONPATH', None)
    env.pop('PYTHONHOME', None)
    return env


def _venv_release_distributions(python: Path, timeout, run=None):
    """Ask the generation's own interpreter for every distribution it sees."""
    runner = run if run is not None else subprocess.run
    try:
        done = runner([str(python), '-I', '-c', _VENV_RELEASE_DISTRIBUTIONS],
                      capture_output=True, text=True, env=_venv_release_running_env(),
                      stdin=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)
    if getattr(done, 'returncode', 1) != 0:
        detail = str(getattr(done, 'stderr', '') or getattr(done, 'stdout', '') or '').strip()
        return None, detail.splitlines()[-1] if detail else \
            f'exit status {getattr(done, "returncode", 1)}'
    try:
        rows = json.loads(str(getattr(done, 'stdout', '') or '') or '[]')
    except ValueError as exc:
        return None, f'could not read the distribution list: {exc}'
    if not isinstance(rows, list):
        return None, 'distribution list is not a JSON list'
    return rows, ''


def _venv_release_pip_check(python: Path, timeout, run=None):
    """Run `pip check` inside the generation; `(ok, detail)`."""
    runner = run if run is not None else subprocess.run
    try:
        done = runner(_venv_pip_check_argv(python), capture_output=True, text=True,
                      env=_venv_release_running_env(), stdin=subprocess.DEVNULL,
                      timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if getattr(done, 'returncode', 1) == 0:
        return True, ''
    detail = str(getattr(done, 'stderr', '') or getattr(done, 'stdout', '') or '').strip()
    return False, detail.splitlines()[-1] if detail else \
        f'exit status {getattr(done, "returncode", 1)}'


def _venv_release_field_rows(packages):
    """Sorted `(name, version, source, commit)` rows, or None for an unreadable list."""
    if not isinstance(packages, list):
        return None
    rows = []
    for one in packages:
        if not isinstance(one, dict):
            return None
        rows.append(tuple(str(one.get(key) or '') for key in
                          ('name', 'version', 'source', 'commit')))
    return sorted(rows)


def _venv_release_installed_differences(target: Path, rows, packages, locked):
    """Differences between what the interpreter lists and the release list plus its files."""
    differences = []
    expected = {}
    for one in packages or []:
        if not isinstance(one, dict):
            continue
        name = _venv_normalize_name(one.get('name'))
        if name:
            expected[name] = {'version': str(one.get('version') or ''),
                              'commit': str(one.get('commit') or '')}
    if isinstance(locked, dict):
        for raw_name, raw_version in locked.items():
            name = _venv_normalize_name(raw_name)
            if not name:
                continue
            version = str(raw_version or '')
            if name in expected:
                if expected[name]['version'] != version:
                    differences.append(
                        f'{name}: release list names {expected[name]["version"]} as a package '
                        f'and {version} as locked')
                continue
            expected[name] = {'version': version, 'commit': None}
    installed = {}
    for one in rows:
        if not isinstance(one, dict):
            differences.append('an installed distribution entry is not an object')
            continue
        raw_name = str(one.get('name') or '')
        name = _venv_normalize_name(raw_name)
        if not name:
            differences.append('an installed distribution has no name')
            continue
        if name in installed:
            differences.append(f'{name}: installed more than once')
            continue
        installed[name] = one
    for name, want in sorted(expected.items()):
        one = installed.get(name)
        if one is None:
            differences.append(f'missing installed package {name} {want["version"]}')
            continue
        version = str(one.get('version') or '')
        if version != want['version']:
            differences.append(
                f'{name}: installed version {version}, release list names {want["version"]}')
        if want['commit'] is None:
            continue
        direct_text = str(one.get('direct_url') or '')
        commit = ''
        if not direct_text.strip():
            differences.append(f'{name}: direct_url.json names no commit')
        else:
            try:
                direct = json.loads(direct_text)
            except ValueError:
                differences.append(f'{name}: direct_url.json is not readable JSON')
            else:
                info = direct.get('vcs_info') if isinstance(direct, dict) else None
                commit = str(info.get('commit_id') or '') if isinstance(info, dict) else ''
                if not commit:
                    differences.append(f'{name}: direct_url.json names no commit')
                elif commit.lower() != want['commit'].lower():
                    differences.append(
                        f'{name}: installed commit {commit}, release list names {want["commit"]}')
    for name, one in sorted(installed.items()):
        if name in expected or name in _VENV_RELEASE_BOOTSTRAP:
            continue
        differences.append(
            f'extra installed package {name} {str(one.get("version") or "")}'.rstrip())
    for name, one in sorted(installed.items()):
        item = dict(one, name=name)
        differences.extend(_venv_release_record_differences(target, item))
    return differences


def _venv_release_record_differences(target: Path, one):
    """Differences between one distribution's files and the hashes of its RECORD."""
    name = str(one.get('name') or '?')
    raw_path = str(one.get('path') or '')
    dist_path = Path(raw_path) if raw_path else None
    if dist_path is None or not dist_path.is_dir():
        return [f'{name}: no distribution metadata folder']
    record = dist_path / 'RECORD'
    try:
        with open(record, 'r', encoding='utf-8', errors='replace', newline='') as handle:
            entries = list(csv.reader(handle))
    except (OSError, csv.Error) as exc:
        return [f'{name}: RECORD cannot be read: {exc}']
    differences = []
    for entry in entries:
        if not entry or not entry[0].strip():
            continue
        record_path = entry[0].strip()
        if len(entry) < 2 or not entry[1].strip():
            continue
        algorithm, separator, expected = entry[1].strip().partition('=')
        if not separator or not algorithm or not expected:
            differences.append(f'{name}: RECORD hash is malformed for {record_path}')
            continue
        try:
            digest = hashlib.new(algorithm)
        except ValueError:
            differences.append(f'{name}: RECORD uses unknown hash {algorithm} for {record_path}')
            continue
        path = _venv_record_path(dist_path.parent, target, record_path)
        if path is None:
            differences.append(f'{name}: RECORD entry escapes the environment: {record_path}')
            continue
        if not path.is_file():
            differences.append(f'{name}: file named in RECORD is missing: {record_path}')
            continue
        try:
            with open(path, 'rb') as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                    digest.update(chunk)
            actual = base64.urlsafe_b64encode(digest.digest()).rstrip(b'=').decode('ascii')
        except (OSError, ValueError) as exc:
            differences.append(f'{name}: cannot hash {record_path}: {exc}')
            continue
        if actual != expected.rstrip('='):
            differences.append(f'{name}: hash differs for {record_path}')
        if len(differences) >= 20:
            differences.append(f'{name}: further RECORD differences omitted')
            break
    return differences


def _venv_release_finished_differences(target: Path, release, stamp: str, timeout,
                                       run=None):
    """Differences keeping a finished generation from being reused and its distribution count."""
    packages = release.get('packages') if isinstance(release, dict) else None
    locked = release.get('locked') if isinstance(release, dict) else None
    differences = []
    try:
        stored = json.loads((target / CLAUDE_PLUGIN_VENV_RELEASE_FILE).read_text(
            encoding='utf-8'))
    except (OSError, ValueError) as exc:
        stored = None
        differences.append(f'no readable release list inside the environment: {exc}')
    if isinstance(stored, dict):
        if str(stored.get('stamp') or '') != stamp:
            differences.append(
                f'the stored release list names stamp {stored.get("stamp")!r}, not {stamp!r}')
        if _venv_release_field_rows(stored.get('packages')) != \
                _venv_release_field_rows(packages):
            differences.append(
                'the stored package rows differ in name, version, source or commit')
        if stored.get('locked') != locked:
            differences.append('the stored locked table differs from the release list')
    elif stored is not None:
        differences.append('the stored release list is not an object')
    try:
        marker = (target / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).read_text(
            encoding='utf-8').strip()
    except OSError as exc:
        marker = ''
        differences.append(f'the active stamp marker cannot be read: {exc}')
    if marker != stamp:
        differences.append(f'the active stamp marker names {marker!r}, not {stamp!r}')
    rows, error = _venv_release_distributions(target / 'bin' / 'python', timeout, run)
    if error:
        differences.append(f'installed distributions cannot be listed: {error}')
        return differences, 0
    differences.extend(_venv_release_installed_differences(target, rows, packages, locked))
    if differences:
        return differences, len(rows)
    ok, detail = _venv_release_pip_check(target / 'bin' / 'python', timeout, run)
    if not ok:
        return [f'pip check failed: {detail}'], len(rows)
    ok, detail = claude_plugin_venv_probe(target / 'bin' / 'python', run=run, isolated=True)
    if not ok:
        return [f'the import probe failed: {detail or "import failed"}'], len(rows)
    return [], len(rows)


def _venv_release_refusal(stamp: str, differences) -> str:
    """The refusal line for a finished generation that did not pass the reuse check."""
    bits = '; '.join(str(one) for one in differences if one)
    return (f'finished environment {stamp} cannot be reused: {bits}; '
            f'move it by hand with `{CLAUDE_PLUGIN_VENV_OLD_COMMAND} {stamp}` '
            'and run the release again')


def _venv_directory_size(path: Path) -> int:
    """Total bytes under one generation; unreadable entries count as none."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def _venv_lock_busy(lock: Path) -> bool:
    """Whether another process holds the build lock, without creating or taking the file."""
    try:
        fd = os.open(str(lock), os.O_RDONLY)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        except OSError:
            return True
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        return False
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _venv_switch_current(data: Path, key: str) -> None:
    """Atomically replace the stable `venvs/current` link with a link to `key`."""
    venvs = _venv_venvs_dir(data)
    tmp = venvs / f'.current-{os.getpid()}-{time.time_ns()}'
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    os.symlink(key, tmp)
    try:
        os.replace(tmp, _venv_current_link(data))
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _venv_log_append(data: Path, line: str) -> None:
    """Append one line to the install log; logging never breaks the caller."""
    try:
        log = data / CLAUDE_PLUGIN_VENV_LOG_FILE
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, 'a', encoding='utf-8') as handle:
            handle.write(str(line).rstrip('\n') + '\n')
    except OSError:
        pass


def _venv_path_inside(candidate, generation) -> bool:
    """Whether a process path/argument points inside a generation (raw path, before symlinks)."""
    text = str(candidate or '')
    if not text:
        return False
    try:
        candidates = [os.path.abspath(text)]
        if '=' in text:
            candidates.append(os.path.abspath(text.split('=', 1)[1]))
    except OSError:
        return False
    try:
        generation_abs = os.path.abspath(str(generation))
    except OSError:
        return False
    try:
        generation_real = os.path.realpath(str(generation))
    except OSError:
        generation_real = generation_abs
    for one in candidates:
        for root in (generation_abs, generation_real):
            if one == root or one.startswith(root + os.sep):
                return True
        try:
            real = os.path.realpath(one)
        except OSError:
            real = one
        for root in (generation_abs, generation_real):
            if real == root or real.startswith(root + os.sep):
                return True
    return False


def _venv_process_may_use_venv(args, exe='', venvs=None) -> bool:
    """Whether an unreadable process points into this data directory's venvs.

    Same-user processes such as system daemons, ssh-agent or another plugin data directory often
    deny `/proc/<pid>/environ`; ignoring them is necessary to clean anything at all. A process
    whose readable command line or executable names this data directory's venvs is different:
    its environment could point at a generation, so the result stays unknown.
    """
    if venvs is None:
        return False
    candidates = [str(one) for one in args]
    if exe:
        candidates.append(str(exe))
    return any(_venv_path_inside(one, venvs) for one in candidates)


def _venv_path_raw_inside(candidate, root) -> bool:
    """Whether a process path/argument lies inside `root`, without resolving symlinks.

    The `venvs/current` link must not resolve here: a process started as
    `venvs/current/bin/python` before a switch names the link, and resolving it would
    answer with the generation `current` points at *now*, not the one it started with.
    """
    text = str(candidate or '')
    if not text:
        return False
    try:
        candidates = [os.path.abspath(text)]
        if '=' in text:
            candidates.append(os.path.abspath(text.split('=', 1)[1]))
    except OSError:
        return False
    try:
        root_abs = os.path.abspath(str(root))
    except OSError:
        return False
    return any(one == root_abs or one.startswith(root_abs + os.sep) for one in candidates)


def _venv_process_start_epoch(pid) -> float | None:
    """The epoch second a process started, or None when `/proc` cannot answer."""
    try:
        stat = Path(f'{CLAUDE_PLUGIN_VENV_PROC}/{int(pid)}/stat').read_text(encoding='utf-8')
        ticks = int(stat.rsplit(')', 1)[1].split()[19])
        uptime = float(Path(f'{CLAUDE_PLUGIN_VENV_PROC}/uptime')
                       .read_text(encoding='utf-8').split()[0])
        return time.time() - (uptime - ticks / os.sysconf('SC_CLK_TCK'))
    except (OSError, ValueError, IndexError):
        return None


def _venv_process_generation(pid, venvs, current_link=None):
    """`(kind, value)`: which generation a process runs, if the process can say it.

    `kind` is `generation` (value is a generation dir name: a command line, executable or
    `VIRTUAL_ENV` names it, or a mapped file lies inside it), `current` (it names only
    `venvs/current` and started after the last switch), `unknown` (it names only the link
    but started before the last switch, so it runs an older generation), or `none` (no
    venv path at all). A process started as `venvs/current/bin/python` keeps its exe at
    the system python, so its command line is the only place the link shows; the start
    time against the link's change time is what separates the two sides of a switch.
    """
    proc = Path(CLAUDE_PLUGIN_VENV_PROC) / str(int(pid))
    try:
        raw_cmdline = (proc / 'cmdline').read_bytes()
    except PermissionError:
        return 'unknown', ''
    except OSError:
        return 'none', ''
    args = [os.fsdecode(part) for part in raw_cmdline.split(b'\0') if part]
    try:
        exe = os.readlink(str(proc / 'exe'))
    except OSError:
        exe = ''
    tokens = list(args)
    if exe:
        tokens.append(exe)
    try:
        raw_env = (proc / 'environ').read_bytes()
    except OSError:
        raw_env = b''
    for part in raw_env.split(b'\0'):
        if part.startswith(b'VIRTUAL_ENV='):
            tokens.append(os.fsdecode(part).split('=', 1)[1])
    try:
        generations = [entry for entry in Path(venvs).iterdir()
                       if entry.is_dir() and not entry.is_symlink()]
    except OSError:
        generations = []
    for entry in generations:
        if any(_venv_path_raw_inside(token, entry) for token in tokens):
            return 'generation', entry.name
    try:
        maps = (proc / 'maps').read_text(encoding='utf-8', errors='replace')
    except OSError:
        maps = ''
    if maps:
        for entry in generations:
            roots = {os.path.abspath(str(entry)), os.path.realpath(str(entry))}
            if any(root in maps for root in roots):
                return 'generation', entry.name
    link = Path(current_link) if current_link else Path(venvs) / CLAUDE_PLUGIN_VENV_CURRENT_LINK
    if any(_venv_path_raw_inside(token, link) for token in tokens):
        started = _venv_process_start_epoch(pid)
        try:
            link_mtime = os.lstat(link).st_mtime
        except OSError:
            link_mtime = None
        if started is not None and link_mtime is not None and started >= link_mtime:
            return 'current', ''
        return 'unknown', ''
    return 'none', ''


def _venv_live_generations(data: Path):
    """Names of generations a live process uses, or None when `/proc` cannot be inspected.

    Linux exposes the executable, command line, environment and mapped files of each
    process. A generation is kept when a process names it or maps into it. A process
    that names only `venvs/current` but started before the last switch runs an older
    generation that cannot be named, so the answer is unknown and cleanup keeps every
    generation; a process started after the switch runs the current one.
    """
    proc = Path(CLAUDE_PLUGIN_VENV_PROC)
    try:
        names = os.listdir(proc)
    except OSError:
        return None
    venvs = _venv_venvs_dir(data)
    try:
        generations = [entry for entry in venvs.iterdir()
                       if entry.is_dir() and not entry.is_symlink()]
    except OSError:
        return None
    if not generations:
        return set()
    live = set()
    for name in names:
        if not name.isdigit():
            continue
        try:
            info = (proc / name).stat()
        except OSError:
            continue
        if info.st_uid != os.getuid():
            continue
        kind, value = _venv_process_generation(int(name), venvs, _venv_current_link(data))
        if kind == 'generation':
            live.add(value)
        elif kind == 'unknown':
            return None
    return live


def _venv_cleanup_children(data: Path, keep=()) -> None:
    """Remove only unfinished build leftovers; caller holds the new build lock.

    A finished generation (active stamp or release list present) is never removed here, whatever
    its age: its way back is a person's command into the trash. A half-built directory without
    the metadata is this builder's own failed attempt and may go immediately under the lock.
    Stale `.current-*` temporary links go as they always did. If more than four generations
    remain, one line is appended to the install log.
    """
    venvs = _venv_venvs_dir(data)
    if not venvs.is_dir():
        return
    keep_names = {name for name in keep if name}
    try:
        entries = list(venvs.iterdir())
    except OSError:
        return
    for entry in entries:
        name = entry.name
        if name == CLAUDE_PLUGIN_VENV_CURRENT_LINK or name in keep_names:
            continue
        if name.startswith('.current-'):
            try:
                entry.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        try:
            is_dir = entry.is_dir() and not entry.is_symlink()
        except OSError:
            continue
        if not is_dir or _venv_is_finished(entry):
            continue
        try:
            shutil.rmtree(entry)
        except OSError:
            pass
    try:
        generations = [entry for entry in venvs.iterdir()
                       if entry.is_dir() and not entry.is_symlink()]
    except OSError:
        generations = []
    if len(generations) > CLAUDE_PLUGIN_VENV_MAX_GENERATIONS:
        _venv_log_append(
            data, f'clacoto layer: keeping {len(generations)} plugin venv generations '
                  f'(more than {CLAUDE_PLUGIN_VENV_MAX_GENERATIONS}) under {venvs}')


def _venv_normalize_name(name: str) -> str:
    """The PEP 503 normalized distribution name."""
    return re.sub(r'[-_.]+', '-', str(name or '')).lower()


def _venv_site_packages(venv: Path):
    """Return `(site-packages, relative path)` for a venv, or `(None, None)`."""
    root = Path(venv)
    candidates = []
    for libname in ('lib', 'lib64', 'Lib'):
        lib = root / libname
        if not lib.is_dir():
            continue
        try:
            for one in sorted(lib.glob('python*/site-packages')):
                if one.is_dir():
                    candidates.append(one)
        except OSError:
            continue
    direct = root / 'Lib' / 'site-packages'
    if not candidates and direct.is_dir():
        candidates.append(direct)
    if not candidates:
        return None, None
    site = candidates[0]
    try:
        relative = site.relative_to(root)
    except ValueError:
        relative = Path('lib') / 'site-packages'
    return site, relative


def _venv_dist_metadata(dist_dir: Path):
    """`(normalized name, version)` from a dist-info directory's METADATA or its name."""
    name = ''
    version = ''
    try:
        text = (dist_dir / 'METADATA').read_text(encoding='utf-8', errors='replace')
    except OSError:
        text = ''
    for line in text.splitlines():
        if not line:
            break
        lowered = line.lower()
        if lowered.startswith('name:') and not name:
            name = line.split(':', 1)[1].strip()
        elif lowered.startswith('version:') and not version:
            version = line.split(':', 1)[1].strip()
    if not name:
        stem = dist_dir.name[:-len('.dist-info')] \
            if dist_dir.name.endswith('.dist-info') else dist_dir.name
        name = stem.rsplit('-', 1)[0] if '-' in stem else stem
    return _venv_normalize_name(name), version


def _venv_version_key(text: str):
    numbers = []
    for part in str(text or '').replace('-', '.').replace('_', '.').split('.'):
        digits = ''.join(ch for ch in part if ch.isdigit())
        if digits:
            numbers.append(int(digits))
    return tuple(numbers)


def _venv_dist_version(dist_dir: Path):
    _, version = _venv_dist_metadata(dist_dir)
    if version:
        return _venv_version_key(version)
    stem = dist_dir.name[:-len('.dist-info')] \
        if dist_dir.name.endswith('.dist-info') else dist_dir.name
    if '-' in stem:
        return _venv_version_key(stem.rsplit('-', 1)[1])
    return ()


def _venv_dist_key(dist_dir: Path):
    """The newest dist-info of one package: mtime first, version as a stable tie-breaker."""
    try:
        mtime = dist_dir.stat().st_mtime_ns
    except OSError:
        mtime = 0
    return mtime, _venv_dist_version(dist_dir), dist_dir.name


def _venv_source_distributions(sources):
    """Map normalized name -> newest `(dist_dir, site, source_venv, relative site)`."""
    found = {}
    for source in sources:
        source = Path(source)
        site, relative = _venv_site_packages(source)
        if site is None:
            continue
        try:
            dists = [entry for entry in site.glob('*.dist-info') if entry.is_dir()]
        except OSError:
            continue
        for dist_dir in dists:
            name, _ = _venv_dist_metadata(dist_dir)
            if not name:
                continue
            candidate = (dist_dir, site, source, relative)
            current = found.get(name)
            if current is None or _venv_dist_key(dist_dir) > _venv_dist_key(current[0]):
                found[name] = candidate
    return found


def _venv_carry_sources(data: Path):
    """The previous active generation and the legacy shared venv, in that order."""
    sources = []
    try:
        target = Path(os.readlink(_venv_current_link(data))).name
    except OSError:
        target = ''
    if target:
        current = _venv_venvs_dir(data) / target
        if current.is_dir():
            sources.append(current)
    legacy = data / 'venv'
    if legacy.is_dir() and legacy not in sources:
        sources.append(legacy)
    return sources


def _venv_pinned_names(root: Path):
    """Normalized distribution names in the pinned export (or the legacy floors)."""
    pinned = Path(root) / CLAUDE_PLUGIN_VENV_PINNED
    paths = [pinned] if pinned.is_file() else [
        Path(root) / name for name in CLAUDE_PLUGIN_VENV_FLOORS]
    names = set()
    for path in paths:
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith('#') or line.startswith('-'):
                continue
            token = re.split(r'[\s\[=<>!~@;]', line, maxsplit=1)[0]
            if token:
                names.add(_venv_normalize_name(token))
    return names


def _venv_record_path(site: Path, venv_root: Path, record_path: str):
    """Resolve one RECORD path to a path inside the venv, or None when it escapes."""
    if not record_path or os.path.isabs(record_path):
        return None
    try:
        candidate = Path(os.path.normpath(str(site / Path(record_path))))
        root = Path(os.path.abspath(str(venv_root)))
        common = Path(os.path.commonpath([str(candidate), str(root)]))
    except (OSError, ValueError):
        return None
    if common != root:
        return None
    return candidate


def _venv_map_record_path(src: Path, source_site: Path, source_venv: Path,
                          target_site: Path, target_venv: Path):
    """Map a source file inside the old venv to the same place in the new venv."""
    try:
        relative = src.relative_to(source_venv)
    except ValueError:
        return None
    source_site_rel = source_site.relative_to(source_venv)
    if relative == source_site_rel or source_site_rel in relative.parents:
        dst = target_site / relative.relative_to(source_site_rel)
    else:
        dst = target_venv / relative
    try:
        root = Path(os.path.abspath(str(target_venv)))
        common = Path(os.path.commonpath([str(Path(os.path.abspath(str(dst)))), str(root)]))
    except (OSError, ValueError):
        return None
    return dst if common == root else None


def _venv_rewrite_shebang(path: Path, source_venv: Path, target_venv: Path) -> None:
    """Point a copied console script at the new venv interpreter."""
    try:
        raw = path.read_bytes()
    except OSError:
        return
    if not raw.startswith(b'#!'):
        return
    newline = raw.find(b'\n')
    first = raw[:newline if newline >= 0 else len(raw)]
    body = first[2:].decode('utf-8', errors='replace').strip()
    if not body:
        return
    parts = body.split()
    if not parts or not _venv_path_inside(parts[0], source_venv):
        return
    line = '#!' + str(target_venv / 'bin' / 'python')
    if len(parts) > 1:
        line += ' ' + ' '.join(parts[1:])
    try:
        path.write_bytes(line.encode('utf-8') + raw[len(first):])
    except OSError:
        pass


def _venv_copy_file(src: Path, dst: Path, source_venv: Path, target_venv: Path) -> bool:
    """Copy one file without clobbering the new build; fix a console-script shebang."""
    try:
        if dst.exists() or dst.is_symlink():
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    except OSError:
        raise
    if dst.is_file() and not dst.is_symlink():
        _venv_rewrite_shebang(dst, source_venv, target_venv)
    return True


def _venv_copy_tree_missing(src: Path, dst: Path, source_venv: Path, target_venv: Path) -> None:
    """Copy a package tree, skipping files already supplied by the new build."""
    if src.is_dir():
        for child in src.rglob('*'):
            if child.is_dir():
                continue
            target = dst / child.relative_to(src)
            if not target.exists():
                _venv_copy_file(child, target, source_venv, target_venv)
    elif src.is_file() and not dst.exists():
        _venv_copy_file(src, dst, source_venv, target_venv)


def _venv_dist_top_levels(dist_dir: Path):
    names = []
    try:
        text = (dist_dir / 'top_level.txt').read_text(encoding='utf-8', errors='replace')
    except OSError:
        text = ''
    for line in text.splitlines():
        line = line.strip()
        if line and line not in names:
            names.append(line)
    if not names:
        name, _ = _venv_dist_metadata(dist_dir)
        if name:
            names.append(name.replace('-', '_'))
    return names


def _venv_dist_entry_scripts(dist_dir: Path):
    """Console-script names from `entry_points.txt` (fallback when RECORD has none)."""
    names = []
    try:
        text = (dist_dir / 'entry_points.txt').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return names
    section = ''
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            section = stripped[1:-1].strip().lower()
            continue
        if section not in ('console_scripts', 'gui_scripts') or '=' not in stripped:
            continue
        name = stripped.split('=', 1)[0].strip()
        if name and name not in names:
            names.append(name)
    return names


def _venv_copy_distribution(dist_dir: Path, source_site: Path, source_venv: Path,
                            target_site: Path, target_venv: Path) -> None:
    """Copy all files of one distribution and its console scripts into the new venv."""
    record = dist_dir / 'RECORD'
    copied_scripts = False
    if record.is_file():
        try:
            with open(record, 'r', encoding='utf-8', errors='replace', newline='') as handle:
                for row in csv.reader(handle):
                    if not row or not row[0].strip():
                        continue
                    src = _venv_record_path(source_site, source_venv, row[0].strip())
                    if src is None or not (src.is_file() or src.is_symlink()):
                        continue
                    dst = _venv_map_record_path(src, source_site, source_venv,
                                                target_site, target_venv)
                    if dst is None:
                        continue
                    if _venv_copy_file(src, dst, source_venv, target_venv):
                        if dst.parent == target_venv / 'bin':
                            copied_scripts = True
        except (OSError, csv.Error):
            pass
    target_dist = target_site / dist_dir.name
    if not target_dist.exists():
        target_dist.mkdir(parents=True, exist_ok=True)
    try:
        for src in dist_dir.rglob('*'):
            if src.is_dir():
                continue
            dst = target_dist / src.relative_to(dist_dir)
            if not dst.exists():
                _venv_copy_file(src, dst, source_venv, target_venv)
    except OSError:
        raise
    if not record.is_file():
        for top in _venv_dist_top_levels(dist_dir):
            src = source_site / top
            if src.exists():
                _venv_copy_tree_missing(src, target_site / top, source_venv, target_venv)
    if not copied_scripts:
        for script in _venv_dist_entry_scripts(dist_dir):
            src = source_venv / 'bin' / script
            dst = target_venv / 'bin' / script
            if src.is_file() and not dst.exists():
                _venv_copy_file(src, dst, source_venv, target_venv)


def _venv_carry_over(data: Path, root: Path, target: Path, sources):
    """Carry over distributions the new build lacks and the pinned export does not own.

    Runs after the install steps and before the switch; returns `(import_names, errors)`.
    Every carried distribution and every failed carry-over is logged. Distributions that fail
    to copy are reported as errors, and the switch must not happen without them: the previous
    venv stays active, because its packages and console scripts are what the user's services
    run. Duplicate dist-info directories of one package resolve to the newest one (mtime,
    then version).
    """
    imports, errors = [], []
    try:
        pinned = _venv_pinned_names(root)
        target_site, _ = _venv_site_packages(target)
        if target_site is None:
            for source in sources:
                source_site, relative = _venv_site_packages(Path(source))
                if source_site is not None:
                    target_site = target / relative
                    target_site.mkdir(parents=True, exist_ok=True)
                    break
            if target_site is None:
                target_site = target / 'lib' / 'site-packages'
                target_site.mkdir(parents=True, exist_ok=True)
        target_names = set()
        for dist_dir in target_site.glob('*.dist-info'):
            if dist_dir.is_dir():
                name, _ = _venv_dist_metadata(dist_dir)
                if name:
                    target_names.add(name)
        for name, (dist_dir, source_site, source_venv, _) in \
                sorted(_venv_source_distributions(sources).items()):
            if name in target_names or name in pinned:
                continue
            try:
                _venv_copy_distribution(dist_dir, source_site, source_venv,
                                        target_site, target)
            except Exception as exc:                     # noqa: BLE001 — reported to the caller
                errors.append(f'{name}: {exc}')
                _venv_log_append(
                    data, f'clacoto layer: carry-over failed for distribution {name}: {exc}')
            else:
                imports.extend(_venv_dist_top_levels(dist_dir))
                _venv_log_append(
                    data, f'clacoto layer: carried over distribution {name} from {source_venv}')
    except Exception as exc:                             # noqa: BLE001 — reported to the caller
        errors.append(str(exc))
        _venv_log_append(data, f'clacoto layer: carry-over failed: {exc}')
    return imports, errors


def _venv_carry_verify(venv_python: Path, imports, run=None,
                       timeout=CLAUDE_PLUGIN_VENV_PROBE_TIMEOUT):
    """The import names from a carry-over that the new venv cannot import; empty means good.

    One subprocess tries them all, so the switch is gated on what the user's own console
    scripts and services actually import from the carried distributions.
    """
    names = sorted({one for one in imports if str(one).isidentifier()})
    if not names:
        return []
    code = ('import importlib, sys\n'
            'bad = []\n'
            f'for one in {names!r}:\n'
            '    try:\n'
            '        importlib.import_module(one)\n'
            '    except Exception:\n'
            '        bad.append(one)\n'
            'print(",".join(bad))\n'
            'sys.exit(1 if bad else 0)\n')
    done = (run if run is not None else subprocess.run)(
        [str(venv_python), '-c', code], capture_output=True, timeout=timeout)
    code_out = getattr(done, 'returncode', 0)
    text = getattr(done, 'stdout', b'') or b''
    if isinstance(text, bytes):
        text = text.decode('utf-8', errors='replace')
    if not code_out:
        return []
    bad = [one for one in text.replace('\n', ',').split(',') if one]
    return bad or ['the carried packages do not import']


def _venv_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _venv_legacy_lock_state(data: Path):
    """`(state, pid)` of the old O_EXCL lock file: absent, live or dead."""
    lock = data / CLAUDE_PLUGIN_VENV_LOCK_FILE
    try:
        text = lock.read_text(encoding='utf-8')
    except FileNotFoundError:
        return 'absent', None
    except OSError:
        return 'live', None
    first = text.strip().splitlines()[0] if text.strip() else ''
    try:
        pid = int(first)
    except (TypeError, ValueError):
        pid = None
    try:
        age = time.time() - lock.stat().st_mtime
    except OSError:
        return 'absent', None
    if age > CLAUDE_PLUGIN_VENV_LOCK_STALE:
        return 'dead', pid
    if pid is None or pid <= 0:
        return ('live' if age < CLAUDE_PLUGIN_VENV_LEGACY_LOCK_GRACE else 'dead'), None
    return ('live' if _venv_pid_alive(pid) else 'dead'), pid


def _venv_legacy_lock_clear_if_dead(data: Path) -> str:
    """Under the new build lock, remove a dead legacy lock; never touch a live one."""
    lock = data / CLAUDE_PLUGIN_VENV_LOCK_FILE
    state, pid = _venv_legacy_lock_state(data)
    if state != 'dead':
        return state
    again, pid_again = _venv_legacy_lock_state(data)
    if again != 'dead' or pid_again != pid:
        return again
    try:
        lock.unlink()
    except FileNotFoundError:
        return 'dead'
    except OSError:
        return 'live'
    return 'dead'


def _venv_wrapper_text(data: Path, base_python: str) -> str:
    base = shlex.quote(str(base_python))
    return (
        '#!/bin/sh\n'
        f'# {CLAUDE_PLUGIN_VENV_WRAPPER_MARK}: active versioned venv for normal use;\n'
        '# the old code\'s install/probe subprocesses keep using the legacy venv.\n'
        'DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
        'DATA=$(CDPATH= cd -- "$DIR/../.." && pwd)\n'
        'if [ "${CLACOTO_PLUGIN_VENV_SYNCING:-}" = "1" ]; then\n'
        '    if [ -x "$DIR/python-legacy" ]; then\n'
        '        exec "$DIR/python-legacy" "$@"\n'
        '    fi\n'
        '    LEGACY="$DATA/venv-legacy"\n'
        '    if [ ! -x "$LEGACY/bin/python" ]; then\n'
        f'        {base} -m venv "$LEGACY" >/dev/null 2>&1 || exit 127\n'
        '    fi\n'
        '    exec "$LEGACY/bin/python" "$@"\n'
        'fi\n'
        'if [ -x "$DATA/venvs/current/bin/python" ]; then\n'
        '    exec "$DATA/venvs/current/bin/python" "$@"\n'
        'fi\n'
        'if [ -x "$DIR/python-legacy" ]; then\n'
        '    exec "$DIR/python-legacy" "$@"\n'
        'fi\n'
        'exit 127\n')


def _venv_is_wrapper(path: Path) -> bool:
    try:
        return CLAUDE_PLUGIN_VENV_WRAPPER_MARK in path.read_text(
            encoding='utf-8', errors='replace')[:4096]
    except OSError:
        return False


def _venv_bin_python_names(bin_dir: Path):
    """The interpreter names a venv bin directory carries: python, python3, python3.X, …"""
    try:
        found = [one for one in os.listdir(bin_dir)
                 if re.fullmatch(r'python(\d(\.\d+)*)?', one)]
    except OSError:
        found = []
    return found or ['python']


def _venv_follow_interpreter(start: Path):
    """The real interpreter behind a bin name: follow links, never land on a dispatcher."""
    seen = set()
    current = Path(start)
    for _ in range(10):
        key = str(current)
        if key in seen:
            return None
        seen.add(key)
        try:
            if current.is_symlink():
                target = Path(os.readlink(current))
                current = target if target.is_absolute() else Path(
                    os.path.normpath(str(current.parent / target)))
                continue
            if current.is_file() and not _venv_is_wrapper(current):
                return current
        except OSError:
            return None
        return None
    return None


def _venv_legacy_python_needs_wrapper(data: Path) -> bool:
    """Whether `<data>/venv/bin` still has an interpreter name that is not our dispatcher.

    Any name — `python`, `python3`, `python3.X` — that is a link or a non-dispatcher file must
    become a dispatcher. A `python-legacy` that is a link resolving to another dispatcher is
    the old rename bug: running it under the sync flag execs forever, so it needs repair too.
    """
    bin_dir = data / 'venv' / 'bin'
    for name in _venv_bin_python_names(bin_dir):
        if name == CLAUDE_PLUGIN_VENV_LEGACY_PYTHON:
            continue
        one = bin_dir / name
        try:
            if one.is_symlink() or not one.is_file() or not _venv_is_wrapper(one):
                return True
        except OSError:
            return True
    legacy = bin_dir / CLAUDE_PLUGIN_VENV_LEGACY_PYTHON
    return legacy.is_symlink() and _venv_follow_interpreter(legacy) is None


def _venv_repair_legacy(data: Path, python=None, locked=False) -> bool:
    """Keep the legacy path valid: clear a dead old lock and install a missing/legacy wrapper.

    Fast paths call this when they may write; it only takes the new build lock when there is
    something to repair, so a current start with an intact dispatcher pays a few cheap stats
    and no lock. `locked=True` is for a caller that already holds that build lock.
    """
    needed = _venv_legacy_python_needs_wrapper(data)
    old_lock = data / CLAUDE_PLUGIN_VENV_LOCK_FILE
    try:
        has_old_lock = old_lock.exists()
    except OSError:
        has_old_lock = False
    if not needed and not has_old_lock:
        return False
    lock = None
    if not locked:
        lock = _venv_lock_file(data)
        if not _venv_lock_acquire(lock, 0):
            return False
    try:
        if _venv_legacy_python_needs_wrapper(data):
            return _venv_wrapper_install(data, python or sys.executable)
        if old_lock.exists():
            _venv_legacy_lock_clear_if_dead(data)
        return False
    finally:
        if lock is not None:
            _venv_lock_release(lock)


def _venv_wrapper_install(data: Path, base_python) -> bool:
    """Install the dispatcher over every interpreter name in `<data>/venv/bin`; never loop.

    Before anything is overwritten, the real base interpreter is resolved from the link chain
    (links only, never a dispatcher) and materialized as `python-legacy`: a real file inside
    bin is renamed in place, anything else — an outgoing link, a plain binary, a nameless
    chain — becomes a symlink to it. Then every existing `python*` name gets the dispatcher
    text. No name is ever renamed to a `-legacy` sibling: renaming the link `python -> python3`
    would leave `python-legacy` pointing at a dispatcher and put `CLACOTO_PLUGIN_VENV_SYNCING`
    runs into an exec loop.
    """
    state = _venv_legacy_lock_clear_if_dead(data)
    if state == 'live':
        return False
    legacy = data / 'venv'
    if legacy.exists() and not legacy.is_dir():
        return False
    bin_dir = legacy / 'bin'
    try:
        bin_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    names = [one for one in _venv_bin_python_names(bin_dir)
             if one != CLAUDE_PLUGIN_VENV_LEGACY_PYTHON]
    real = None
    for name in ('python', 'python3'):
        if name in names:
            real = _venv_follow_interpreter(bin_dir / name)
            if real is not None:
                break
    if real is None:
        real = _venv_follow_interpreter(Path(base_python)) or Path(base_python)
    dispatcher = bin_dir / CLAUDE_PLUGIN_VENV_LEGACY_PYTHON
    need_legacy = True
    try:
        need_legacy = not (dispatcher.is_file() and not dispatcher.is_symlink()
                           and not _venv_is_wrapper(dispatcher)
                           and os.access(dispatcher, os.X_OK))
    except OSError:
        pass
    if need_legacy:
        moved = False
        if real is not None and real.parent == bin_dir and real.is_file() \
                and not real.is_symlink():
            try:
                os.replace(real, dispatcher)
                moved = True
            except OSError:
                moved = False
        if not moved:
            try:
                dispatcher.unlink(missing_ok=True)
                os.symlink(str(real if real is not None else base_python), dispatcher)
            except OSError:
                pass
    text = _venv_wrapper_text(data, base_python)
    for name in names:
        target = bin_dir / name
        try:
            if target.is_dir() and not target.is_symlink():
                continue
            _venv_write_atomic(target, text)
            target.chmod(0o755)
        except OSError:
            continue
    if _venv_is_wrapper(dispatcher):
        return False                       # never leave a dispatcher reachable as `-legacy`
    return (bin_dir / 'python').is_file()


def _venv_release_active_stamp(data: Path) -> str:
    """The stamp of the active release generation, or '' when current is not a release env."""
    try:
        payload = json.loads((_venv_current_link(data) / CLAUDE_PLUGIN_VENV_RELEASE_FILE).read_text(
            encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    if not isinstance(payload, dict):
        return ''
    return str(payload.get('stamp') or '').strip()


def _venv_release_version_matches(incoming, release_stamp) -> bool:
    """Whether an incoming plugin stamp and a release stamp name the same plugin version."""
    left = claude_plugin_venv_stamp_version(incoming)
    right = claude_plugin_venv_stamp_version(release_stamp)
    return bool(left and right and left == right)


def _venv_pip_argv(venv_python: Path, command: str, args) -> list:
    """The pip command argv for a release environment; uv when present, else the venv's pip."""
    if shutil.which('uv'):
        return ['uv', 'pip', str(command), '--python', str(venv_python), *args]
    return [str(venv_python), '-m', 'pip', str(command), *args]


def _venv_pip_check_argv(venv_python: Path) -> list:
    """The `pip check` argv for a release environment (uv or the venv's pip)."""
    if shutil.which('uv'):
        return ['uv', 'pip', 'check', '--python', str(venv_python)]
    return [str(venv_python), '-m', 'pip', 'check']


def _venv_release_source_url(source, commit, subdirectory='') -> str:
    """Turn a package source and full commit into a pip git requirement URL."""
    text = str(source or '').strip()
    commit = str(commit or '').strip()
    if not text or not commit:
        raise RuntimeError('release package needs a source and a full commit')
    if not re.fullmatch(r'[0-9a-fA-F]{40}|[0-9a-fA-F]{64}', commit):
        raise RuntimeError(f'release package commit is not full: {commit!r}')
    if text.startswith('git+'):
        base = text
    elif re.match(r'^[^/@]+@[^/:]+:.+', text):
        user_host, path = text.split(':', 1)
        base = 'git+ssh://' + user_host + '/' + path.lstrip('/')
    elif '://' in text or text.startswith('ssh://'):
        base = 'git+' + text
    else:
        base = 'git+file://' + str(Path(text).expanduser().resolve())
    base += '@' + commit
    if subdirectory:
        base += '#subdirectory=' + str(subdirectory).lstrip('/')
    return base


def _venv_release_package_argv(venv_python: Path, row) -> list:
    """The install argv for one ecosystem package at its full commit."""
    one = row if isinstance(row, dict) else {}
    name = str(one.get('name') or '').strip()
    if not name:
        raise RuntimeError('release package row has no name')
    url = _venv_release_source_url(one.get('source'), one.get('commit'),
                                   str(one.get('subdirectory') or ''))
    return _venv_pip_argv(venv_python, 'install', ['--no-deps', f'{name} @ {url}'])


def _venv_lock_acquire(lock: Path, wait_seconds: float) -> bool:
    """Take the flock build lock, waiting for a live builder up to `wait_seconds`.

    A killed owner releases the kernel flock at once; the lock file itself is left in place so
    unlinking can never race a fresh holder.
    """
    lock = Path(lock)
    key = os.path.abspath(str(lock))
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lock), os.O_CREAT | os.O_RDWR, 0o644)
    except OSError:
        return False
    deadline = time.monotonic() + max(0.0, float(wait_seconds or 0))
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
                return False
            time.sleep(min(0.05, remaining))
        except OSError:
            try:
                os.close(fd)
            except OSError:
                pass
            return False
    try:
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, str(os.getpid()).encode('ascii', errors='replace'))
    except OSError:
        pass
    with _VENV_LOCK_GUARD:
        _VENV_LOCK_FDS[key] = fd
    return True


def _venv_lock_release(lock: Path) -> None:
    """Release the flock build lock (missing is fine); the file stays for the next taker."""
    key = os.path.abspath(str(Path(lock)))
    with _VENV_LOCK_GUARD:
        fd = _VENV_LOCK_FDS.pop(key, None)
    if fd is None:
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def _venv_run(argv, log: Path, run=None, timeout=CLAUDE_PLUGIN_VENV_INSTALL_TIMEOUT) -> None:
    """Run one install step with its output appended to the log; raise on a non-zero exit."""
    runner = run if run is not None else subprocess.run
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, CLAUDE_PLUGIN_VENV_SYNCING_ENV: '1', 'HOME': str(Path.home())}
    # Install and pip check must see only the target venv, never a source tree on PYTHONPATH.
    env.pop('PYTHONPATH', None)
    env.pop('PYTHONHOME', None)
    try:
        with open(log, 'ab') as log_file:
            done = runner([str(one) for one in argv], stdout=log_file, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, env=env, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f'install timed out after {timeout}s: {" ".join(str(one) for one in argv)}'
                           ) from exc
    code = getattr(done, 'returncode', 0)
    if code:
        raise RuntimeError(f'install failed (exit {code}): {" ".join(str(one) for one in argv)}')


def _venv_spawn_build(root: Path, data: Path, python=None):
    """Spawn the detached explicit sync for `root`/`data`; return the Popen or None."""
    scripts = str(Path(__file__).resolve().parents[1])
    code = (
        'import sys\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from claude_plugin.claude_plugin_venv import claude_plugin_venv_sync\n'
        'r = claude_plugin_venv_sync(sys.argv[2], sys.argv[3], create_missing=True,\n'
        '                           wait_seconds=0, python=(sys.argv[4] or None))\n'
        'if not r.get("ok"):\n'
        '    print(r.get("error") or r, file=sys.stderr, flush=True)\n'
        'raise SystemExit(0 if r.get("ok") else 1)\n')
    env = {**os.environ, CLAUDE_PLUGIN_VENV_SYNCING_ENV: '1'}
    log = data / CLAUDE_PLUGIN_VENV_LOG_FILE
    guard = data / CLAUDE_PLUGIN_VENV_SPAWN_LOCK_FILE
    guard_fd = None
    try:
        guard.parent.mkdir(parents=True, exist_ok=True)
        guard_fd = os.open(str(guard), os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(guard_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, BlockingIOError):
        if guard_fd is not None:
            os.close(guard_fd)
        return None
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, 'ab') as log_file:
            proc = subprocess.Popen(
                [sys.executable, '-c', code, scripts, str(root), str(data),
                 str(python) if python else ''],
                stdout=log_file, stderr=log_file, stdin=subprocess.DEVNULL,
                start_new_session=True, env=env, pass_fds=(guard_fd,))
    except OSError:
        os.close(guard_fd)
        return None
    # The child inherits the open file description and with it the lock; it stays held until the
    # detached builder exits, so concurrent callers collapse to one spawn instead of a stampede.
    os.close(guard_fd)
    return proc
