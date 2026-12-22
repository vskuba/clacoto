"""
The plugin data-directory venv: version-aware sync from the pinned export, import probe, one hint.

Search: plugin venv sync on plugin update, refresh plugin venv pinned requirements, plugin venv import check,
plugin venv behind one line hint.

The plugin cache is replaced by an update, but the data directory
(`~/.claude/plugins/data/{id}`) survives it. A new plugin version can add a runtime dependency
(clacoto-tools in 0.1.108) or move a package; the old venv then fails every import while the cache
already carries new code. The freshness record is therefore a stamp of BOTH the plugin manifest
version and the sha256 of `requirements-pinned.txt` (the committed `uv export` of the lock): a new
version always re-syncs, even when the pinned file happens to be byte-identical, and a regenerated
lock re-syncs too.

Each stamp gets its own real directory under `venvs/<stamp>`; `venvs/current` is the stable,
atomically switched link. The old shared `data/venv` stays valid for every consumer that addresses
it directly: its `bin/python` is a small dispatcher that runs the active versioned interpreter for
normal use and the legacy venv for the old code's `CLACOTO_PLUGIN_VENV_SYNCING` install/probe
commands. Old sessions therefore keep installing into their own legacy venv and cannot mutate a
versioned one.

An automatic interpreter start, hook or CLI never waits long: it waits at most a couple of seconds
for a concurrent build, then continues on the present venv while the build finishes in the
background. The explicit sync command may wait for the whole install. Success is recorded only
after the import probe passes: `import clacoto_tools` and the compatibility alias `import
clacoto.text_`. A failure never switches the current link: the old venv stays current and stamped as
old, and the one-line fix hint names the exact command and the log. An older plugin root never
replaces a newer installed stamp: it keeps the newer venv and says once to reload plugins in that
session. At equal versions a different digest is the same version's content refresh and replaces
the previous copy.

The module is stdlib-only: the plugin launcher runs on bare python3, and
`claude_plugin_session` / `claude_plugin_hook` import it before any layer dependency is available.
"""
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
import tempfile
import threading
import time
from pathlib import Path

# The plugin root (the cache directory), from this file: scripts/claude_plugin/<this file>.
CLAUDE_PLUGIN_VENV_ROOT = Path(__file__).resolve().parents[2]

# The pinned requirements the plugin venv is built from: the committed `uv export` of the lock
# (docs/guide/ecosystem.md, pinned dependencies).
CLAUDE_PLUGIN_VENV_PINNED = 'requirements-pinned.txt'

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

# The age of a legacy lock after which a build is considered abandoned (the session died midway).
CLAUDE_PLUGIN_VENV_LOCK_STALE = 4 * 3600

# A legacy pid file with no readable pid is treated as live for this grace period: the old code
# creates the file first and writes its pid a moment later.
CLAUDE_PLUGIN_VENV_LEGACY_LOCK_GRACE = 5.0

# How long automatic callers wait before continuing on the present venv, and how long the explicit
# sync command may wait for another session.
CLAUDE_PLUGIN_VENV_WAIT_SECONDS = 2.0
CLAUDE_PLUGIN_VENV_SYNC_WAIT_SECONDS = 120.0
# Automatic callers leave this much of the two-second budget for interpreter startup.
CLAUDE_PLUGIN_VENV_WAIT_MARGIN = 0.1

# A failed sync is not retried on every hook call; the next attempt waits this long.
CLAUDE_PLUGIN_VENV_RETRY_SECONDS = 60.0

# A finished generation is kept for a day after its last write, and is never removed while a
# live process can still import from it. Abandoned half-built generations are removed only under
# the build lock. If more than four generations remain, the log gets one warning line.
CLAUDE_PLUGIN_VENV_KEEP_SECONDS = 24 * 3600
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

# Keep the real runner so automatic ensure can tell a test-provided runner from production.
_ORIGINAL_SUBPROCESS_RUN = subprocess.run

# Open file descriptors of flock locks held by this process, keyed by absolute path.
_VENV_LOCK_FDS = {}
_VENV_LOCK_GUARD = threading.Lock()

# The tools-source digest is expensive (thousands of files, tens of megabytes). Every hook start
# needs the same stamp, so cache it per process and validate it with file metadata.
_VENV_TOOLS_CACHE = {}
_VENV_TOOLS_CACHE_GUARD = threading.Lock()
_VENV_TOOLS_CACHE_LIMIT = 32


def claude_plugin_venv_root(root=None) -> Path:
    """The plugin root: the argument, else this checkout/cache directory."""
    return Path(root) if root is not None else CLAUDE_PLUGIN_VENV_ROOT


def claude_plugin_venv_data_dir(data=None) -> Path:
    """The plugin data directory: the argument, else `${CLAUDE_PLUGIN_DATA}` or the canonical path."""
    if data is not None:
        return Path(data)
    from claude_plugin.claude_plugin_launcher import claude_plugin_launcher_data_dir
    return claude_plugin_launcher_data_dir()


def claude_plugin_venv_version(root=None) -> str:
    """The plugin manifest version; '' when the manifest is unreadable."""
    try:
        data = json.loads((claude_plugin_venv_root(root) / CLAUDE_PLUGIN_VENV_MANIFEST).read_text(
            encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    return str(data.get('version') or '') if isinstance(data, dict) else ''


def claude_plugin_venv_requirements_hash(root=None) -> str:
    """The sha256 of the pinned export (the lock's install face); empty — nothing to read.

    An older cache without the export falls back to the hash of the unpinned floors.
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
    """The version half of a stamp; '' for an old plain hash or an empty stamp."""
    text = str(stamp or '').strip()
    return text.split('@', 1)[0] if '@' in text else ''


def claude_plugin_venv_stamp_compare(incoming, installed) -> int:
    """Compare two stamps: +1 incoming is newer, 0 equal, -1 incoming is older.

    Versions are compared by their numeric dotted parts, so `0.1.134` is newer than `0.1.115`.
    An old plain hash counts as older than any versioned stamp. At equal versions a different
    digest is by rule a newer content refresh (the caller's lock/tools changed at the same
    plugin version) and therefore wins.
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


def claude_plugin_venv_install_argv(data=None, root=None, python=None, which=None,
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


def claude_plugin_venv_install_argvs(data=None, root=None, python=None, which=None,
                                     venv=None) -> list:
    """Every install argv of one sync, in order: the pinned export, then the tools member floor.

    Search: plugin venv install commands, pinned export plus tools member.

    The second command is empty for a cache without a workspace member, so pre-monorepo
    caches keep their single-command behaviour.
    """
    argvs = [claude_plugin_venv_install_argv(data, root, python, which, venv)]
    extra = claude_plugin_venv_tools_argv(data, root, python, which, venv)
    if extra:
        argvs.append(extra)
    return argvs


def claude_plugin_venv_install_command(data=None, root=None, python=None, which=None,
                                       venv=None) -> str:
    """The install commands as one shell-quoted string (for a background build script)."""
    argvs = claude_plugin_venv_install_argvs(data, root, python, which, venv)
    return ' && '.join(shlex.join(one) for one in argvs)


def claude_plugin_venv_probe_env(root=None) -> dict:
    """The environment of the import probe: the plugin checkout is the base root and first on PYTHONPATH."""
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
                             run=None):
    """Whether the venv imports `clacoto_tools` and the alias `clacoto.text_`; `(ok, detail)`.

    Search: plugin venv import probe, clacoto_tools alias import check, clacoto.text_ import check.
    """
    python = Path(str(venv_python))
    if not python.is_file():
        return False, 'the venv python is missing'
    runner = run if run is not None else subprocess.run
    try:
        done = runner([str(python), '-c', CLAUDE_PLUGIN_VENV_PROBE],
                      capture_output=True, text=True, env=claude_plugin_venv_probe_env(root),
                      timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if getattr(done, 'returncode', 1) == 0:
        return True, ''
    detail = str(getattr(done, 'stderr', '') or getattr(done, 'stdout', '') or '').strip()
    last = detail.splitlines()[-1] if detail else f'exit status {getattr(done, "returncode", 1)}'
    return False, last


def claude_plugin_venv_python_path(data=None) -> Path:
    """The interpreter consumers should run: active versioned venv, else the legacy path."""
    data = claude_plugin_venv_data_dir(data)
    for one in _venv_python_candidates(data):
        if one.is_file():
            return one
    return data / 'venv' / 'bin' / 'python'


def claude_plugin_venv_stamp_read(data=None) -> str:
    """The stored freshness stamp of the active venv (empty — not stored or not readable).

    The versioned current venv's own metadata wins; the legacy stamp file is only the fallback
    for an installation that still has the pre-versioned layout.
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
    """Store the freshness stamp (atomically, so a concurrent reader sees old or new, never half)."""
    data = claude_plugin_venv_data_dir(data)
    _venv_write_atomic(data / CLAUDE_PLUGIN_VENV_STAMP_FILE, str(stamp))
    current = _venv_current_link(data)
    if current.is_dir():
        try:
            _venv_write_atomic(current / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE, str(stamp))
        except OSError:
            pass


def claude_plugin_venv_degraded_read(data=None) -> dict:
    """The last spoken degraded message state: `{stamp, ts, error}` or an empty dict."""
    data = claude_plugin_venv_data_dir(data)
    return _venv_marker_read(data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE)


def claude_plugin_venv_degraded_write(data=None, stamp='', ts=None, error='') -> None:
    """Remember that the degraded hint for this stamp was already spoken."""
    data = claude_plugin_venv_data_dir(data)
    _venv_marker_write(data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE,
                       {'stamp': str(stamp), 'ts': float(ts if ts is not None else time.time()),
                        'error': str(error or '')})


def claude_plugin_venv_degraded_clear(data=None) -> None:
    """Forget the degraded hint after a successful sync (the next failure speaks again)."""
    data = claude_plugin_venv_data_dir(data)
    (data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE).unlink(missing_ok=True)


def _venv_degraded_transient(data: Path, error) -> bool:
    """Whether a stored degraded marker came from old lock contention rather than a failed build.

    The old code stored "another session is syncing the plugin venv" and then skipped the next
    sixty seconds of starts. That marker must not suppress a build when the old pid lock is dead
    (or when the new flock is free): the first start after the upgrade has to build once.
    """
    text = str(error or '').lower()
    if 'another session is syncing' in text or 'already being built' in text:
        return True
    try:
        state, _ = _venv_legacy_lock_state(data)
    except OSError:
        return False
    return state == 'dead'


def claude_plugin_venv_failure_line(data=None, root=None, detail='') -> str:
    """One clear line with the exact fix hint — never a traceback."""
    data = claude_plugin_venv_data_dir(data)
    root = claude_plugin_venv_root(root)
    venv_python = claude_plugin_venv_python_path(data)
    pinned = root / CLAUDE_PLUGIN_VENV_PINNED
    requirements = pinned if pinned.is_file() else root / CLAUDE_PLUGIN_VENV_FLOORS[0]
    reason = str(detail or '').replace('\n', ' ').strip()
    if len(reason) > 140:
        reason = reason[:137] + '...'
    why = f' ({reason})' if reason else ''
    return (f'clacoto layer: the plugin venv is behind{why} — '
            f'`import clacoto_tools` / `import clacoto.text_` fails; fix: '
            f'{venv_python} -m pip install -r {requirements} '
            f'(log: {data / CLAUDE_PLUGIN_VENV_LOG_FILE})')


def claude_plugin_venv_newer_line(data=None, root=None, stamp='', installed='', now=None,
                                  speak=True) -> str:
    """The one quiet line for an older plugin root: keep the newer venv and reload plugins.

    The marker in the data directory remembers the older root's stamp, so automatic callers speak
    at most once for that stamp. `speak=False` returns the text without recording the marker.
    """
    data = claude_plugin_venv_data_dir(data)
    if speak:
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
    root never replaces a newer venv: it keeps the newer one and reports the reload line.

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
        current_python = _venv_current_python(data)
        installed = claude_plugin_venv_stamp_read(data)
        present_python = claude_plugin_venv_python_path(data)
        present = present_python.is_file() or (data / 'venv').is_dir() or current_python.is_file()
        if not present and not create_missing:
            report['action'] = 'absent'
            return report
        if installed and present_python.is_file() and \
                claude_plugin_venv_stamp_compare(stamp, installed) < 0:
            report['action'] = 'newer'
            report['ok'] = True
            report['line'] = claude_plugin_venv_newer_line(
                data, root, stamp, installed, now=now, speak=False)
            return report
        stamp_lied = False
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
        data.mkdir(parents=True, exist_ok=True)
        lock = _venv_lock_file(data)
        if not _venv_lock_acquire(lock, wait_seconds):
            installed = claude_plugin_venv_stamp_read(data)
            if installed and present_python.is_file() and \
                    claude_plugin_venv_stamp_compare(stamp, installed) < 0:
                report['action'] = 'newer'
                report['ok'] = True
                report['line'] = claude_plugin_venv_newer_line(
                    data, root, stamp, installed, now=now, speak=False)
                return report
            if not stamp_lied and _venv_current_python(data).is_file() and installed == stamp:
                report['action'] = 'current'
                report['ok'] = True
                _venv_repair_legacy(data, python)
                claude_plugin_venv_degraded_clear(data)
                return report
            report['action'] = 'running'
            report['error'] = 'another session is syncing the plugin venv'
            report['line'] = claude_plugin_venv_failure_line(data, root, report['error'])
            return report
        try:
            # Another session may have finished while we waited; re-read under the lock.
            _venv_legacy_lock_clear_if_dead(data)
            installed = claude_plugin_venv_stamp_read(data)
            present_python = claude_plugin_venv_python_path(data)
            if installed and present_python.is_file() and \
                    claude_plugin_venv_stamp_compare(stamp, installed) < 0:
                report['action'] = 'newer'
                report['ok'] = True
                report['line'] = claude_plugin_venv_newer_line(
                    data, root, stamp, installed, now=now, speak=False)
                return report
            if not stamp_lied and _venv_current_python(data).is_file() and installed == stamp:
                report['action'] = 'current'
                report['ok'] = True
                _venv_repair_legacy(data, python, locked=True)
                claude_plugin_venv_degraded_clear(data)
                return report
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
            for argv in claude_plugin_venv_install_argvs(data, root, python, venv=target):
                _venv_run(argv, log, run, timeout)
            _venv_carry_over(data, root, target, carry_sources)
            venv_python = target / 'bin' / 'python'
            ok, detail = claude_plugin_venv_probe(venv_python, root, run=run)
            if not ok:
                report['action'] = 'failed'
                report['error'] = detail
                report['line'] = claude_plugin_venv_failure_line(data, root, detail)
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


def claude_plugin_venv_ensure(root=None, data=None, create_missing=False, probe_current=False,
                              wait_seconds=CLAUDE_PLUGIN_VENV_WAIT_SECONDS, run=None,
                              python=None, now=None) -> dict:
    """Ensure an existing plugin venv is synced; bounded automatic wait; never raises.

    Search: ensure plugin venv before hook, plugin venv freshness guard, degraded venv one line message.

    Hooks, CLIs and interpreter starts call this before using the venv. A stale venv never blocks
    them for more than `wait_seconds`: the build runs in the background and the present venv stays
    in use until `venvs/current` switches atomically. A missing venv is left to SessionStart
    (`absent`). A failure keeps the old venv, speaks its fix hint once per stamp, and is not retried
    before `CLAUDE_PLUGIN_VENV_RETRY_SECONDS`. An older root keeps a newer installed venv and speaks
    the reload line once per stamp. Test-provided runners run the explicit sync in-process.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    deadline = time.monotonic() + max(
        0.0, float(wait_seconds or 0) - CLAUDE_PLUGIN_VENV_WAIT_MARGIN)
    stamp = claude_plugin_venv_stamp(root)
    report_base = {'action': 'skipped', 'ok': False, 'stamp': stamp, 'line': '',
                   'error': None, 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
    if not stamp:
        return {**report_base, 'action': 'failed', 'error': 'no requirements file',
                'line': claude_plugin_venv_failure_line(data, root, 'no requirements file')}
    current_python = _venv_current_python(data)
    present_python = claude_plugin_venv_python_path(data)
    present = (current_python.is_file() or (data / 'venv').is_dir()
               or present_python.is_file())
    if not present:
        return {**report_base, 'action': 'absent'}
    stored = claude_plugin_venv_stamp_read(data)
    now = float(now if now is not None else time.time())
    if stored and present_python.is_file() and \
            claude_plugin_venv_stamp_compare(stamp, stored) < 0:
        return {**report_base, 'action': 'newer', 'ok': True,
                'line': claude_plugin_venv_newer_line(data, root, stamp, stored, now=now,
                                                      speak=True)}
    degraded = claude_plugin_venv_degraded_read(data)
    if stored != stamp and degraded.get('stamp') == stamp:
        age = now - float(degraded.get('ts') or 0)
        if _venv_degraded_transient(data, degraded.get('error')):
            claude_plugin_venv_degraded_clear(data)
        elif 0 <= age < CLAUDE_PLUGIN_VENV_RETRY_SECONDS:
            return {**report_base, 'action': 'failed', 'error': degraded.get('error')}
    custom_runner = (run is not None) or (subprocess.run is not _ORIGINAL_SUBPROCESS_RUN)
    if current_python.is_file() and stored == stamp:
        if not probe_current:
            _venv_repair_legacy(data, python)
            claude_plugin_venv_degraded_clear(data)
            return {**report_base, 'action': 'current', 'ok': True}
        if not custom_runner:
            probe_budget = min(CLAUDE_PLUGIN_VENV_PROBE_TIMEOUT,
                               max(0.1, deadline - time.monotonic()))
            ok, _ = claude_plugin_venv_probe(current_python, root, run=run, timeout=probe_budget)
            if ok:
                _venv_repair_legacy(data, python)
                claude_plugin_venv_degraded_clear(data)
                return {**report_base, 'action': 'current', 'ok': True}
            # The stamp lied: refresh in the background; the old venv stays current meanwhile.
            stored = ''
    if custom_runner:
        report = claude_plugin_venv_sync(root, data,
                                         create_missing=create_missing or present,
                                         probe_current=probe_current, wait_seconds=wait_seconds,
                                         run=run, python=python, now=now)
        report = _venv_ensure_postprocess(report, data, root, stamp, now, present_python)
        return report
    remaining = max(0.0, deadline - time.monotonic())
    return _venv_ensure_automatic(root, data, stamp, stored, present_python,
                                  remaining, python, now, present_python.is_file(),
                                  probe_current=probe_current,
                                  lying=(current_python.is_file() and stored == ''))


def claude_plugin_venv_refresh_start(root=None, data=None, python=None) -> bool:
    """Start one background build for this root's stamp; False when one is already running.

    SessionStart uses this for a brand-new machine. The builder is the explicit sync in a detached
    child; its flock makes concurrent starts collapse to one install and its versioned target is
    switched in atomically only after the probe passes.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    stamp = claude_plugin_venv_stamp(root)
    if not stamp:
        return False
    if _venv_current_python(data).is_file() and \
            claude_plugin_venv_stamp_read(data) == stamp:
        return False
    lock = _venv_lock_file(data)
    if not _venv_lock_available(lock):
        return False
    return _venv_spawn_build(root, data, python)


def claude_plugin_venv_degrade_say(root=None, data=None, detail='', now=None) -> str:
    """One-time degraded line for a venv that cannot be synced or whose imports failed.

    The marker in the data directory remembers the stamp the hint was spoken for; the same stamp
    stays silent on later calls, a new version (or a successful sync) speaks again.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    stamp = claude_plugin_venv_stamp(root)
    marker = claude_plugin_venv_degraded_read(data)
    if marker.get('stamp') == stamp:
        return ''
    claude_plugin_venv_degraded_write(data, stamp, ts=now, error=detail)
    return claude_plugin_venv_failure_line(data, root, detail)


def claude_plugin_venv_python_is_plugin(py, data=None) -> bool:
    """Whether the interpreter path belongs to this plugin's data-directory venvs."""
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


def _venv_is_current_target(data: Path, name: str) -> bool:
    try:
        return Path(os.readlink(_venv_current_link(data))).name == name
    except OSError:
        return False


def _venv_build_target(data: Path, stamp: str) -> Path:
    """The directory to build: `venvs/<stamp>`, or a fresh sibling when that is already current.

    A lying stamp on the active venv needs a rebuild beside it; a sibling generation keeps the
    current venv intact until the new probe passes, and the stable link still selects it.
    """
    base = _venv_dir_name(stamp)
    target = _venv_venvs_dir(data) / base
    if _venv_is_current_target(data, base) and target.exists():
        target = _venv_venvs_dir(data) / f'{base}~{time.time_ns()}'
    return target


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


def _venv_live_generations(data: Path):
    """Names of generations a live process uses, or None when `/proc` cannot be inspected.

    Linux exposes the executable, command line and `VIRTUAL_ENV` of each process. A generation is
    kept when any of those points inside it. If the process table is unavailable, or a process
    whose readable path names this data directory's venvs cannot be read, the answer is unknown and
    cleanup must keep every generation.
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
    tokens = []
    for name in names:
        if not name.isdigit():
            continue
        base = proc / name
        try:
            info = base.stat()
        except OSError:
            continue
        if info.st_uid != os.getuid():
            continue
        try:
            raw_cmdline = (base / 'cmdline').read_bytes()
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            return None
        except OSError:
            return None
        args = [os.fsdecode(part) for part in raw_cmdline.split(b'\0') if part]
        try:
            exe = os.readlink(str(base / 'exe'))
        except (FileNotFoundError, ProcessLookupError):
            exe = ''
        except PermissionError:
            exe = ''
        except OSError:
            exe = ''
        if exe:
            tokens.append(exe)
        tokens.extend(args)
        try:
            raw_env = (base / 'environ').read_bytes()
        except (FileNotFoundError, ProcessLookupError):
            raw_env = b''
        except PermissionError:
            if _venv_process_may_use_venv(args, exe, venvs):
                return None
            raw_env = b''
        except OSError:
            return None
        if raw_env:
            for part in raw_env.split(b'\0'):
                if not part:
                    continue
                text = os.fsdecode(part)
                if text.startswith('VIRTUAL_ENV='):
                    tokens.append(text.split('=', 1)[1])
    live = set()
    for entry in generations:
        for token in tokens:
            if _venv_path_inside(token, entry):
                live.add(entry.name)
                break
    return live


def _venv_cleanup_children(data: Path, keep=()) -> None:
    """Remove only unused, old generations; caller holds the new build lock.

    The current and previous generations and any generation referenced by a live process are
    kept. A finished generation (`<stamp>` metadata present) is removed only when it is older
    than a day; a half-built directory without the metadata may go immediately under the lock.
    If more than four generations remain, one line is appended to the install log.
    """
    venvs = _venv_venvs_dir(data)
    if not venvs.is_dir():
        return
    try:
        current = Path(os.readlink(_venv_current_link(data))).name
    except OSError:
        current = ''
    keep_names = {name for name in keep if name}
    if current:
        keep_names.add(current)
    live = _venv_live_generations(data)
    now = time.time()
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
        if not is_dir or live is None or name in live:
            continue
        try:
            finished = (entry / CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).is_file()
        except OSError:
            continue
        if finished:
            try:
                age = now - entry.stat().st_mtime
            except OSError:
                continue
            if age < CLAUDE_PLUGIN_VENV_KEEP_SECONDS:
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


def _venv_carry_over(data: Path, root: Path, target: Path, sources) -> None:
    """Carry over distributions the new build lacks and the pinned export does not own.

    Runs after the install steps and before the switch. Every carried distribution and every
    failed carry-over is logged; a failure never blocks the switch. Duplicate dist-info
    directories of one package resolve to the newest one (mtime, then version).
    """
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
            except Exception as exc:                     # noqa: BLE001 — carry-over is best effort
                _venv_log_append(
                    data, f'clacoto layer: carry-over failed for distribution {name}: {exc}')
            else:
                _venv_log_append(
                    data, f'clacoto layer: carried over distribution {name} from {source_venv}')
    except Exception as exc:                             # noqa: BLE001 — never block the switch
        _venv_log_append(data, f'clacoto layer: carry-over failed: {exc}')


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
    if pid is None or pid <= 0:
        try:
            age = time.time() - lock.stat().st_mtime
        except OSError:
            return 'absent', None
        if age < CLAUDE_PLUGIN_VENV_LEGACY_LOCK_GRACE:
            return 'live', None
        return ('dead', None) if age > CLAUDE_PLUGIN_VENV_LOCK_STALE else ('live', None)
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


def _venv_legacy_python_needs_wrapper(data: Path) -> bool:
    """Whether `<data>/venv/bin/python` is not our dispatcher yet."""
    legacy_python = data / 'venv' / 'bin' / 'python'
    try:
        if legacy_python.is_symlink():
            return True
        info = legacy_python.stat()
    except OSError:
        return True
    # The dispatcher is a shell script comfortably larger than a tiny fake or a moved file.
    return not legacy_python.is_file() or info.st_size < 100


def _venv_repair_legacy(data: Path, python=None, locked=False) -> bool:
    """Keep the legacy path valid: clear a dead old lock and install a missing/legacy wrapper.

    Fast paths call this; it only takes the new build lock when there is something to repair, so
    a current start with an intact dispatcher pays two cheap stat calls and no lock. `locked=True`
    is for a caller that already holds that build lock.
    """
    legacy_python = data / 'venv' / 'bin' / 'python'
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
    """Install the dispatcher at `<data>/venv/bin/python`; skip while the old lock is live."""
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
    text = _venv_wrapper_text(data, base_python)
    for name in ('python', 'python3'):
        target = bin_dir / name
        if target.exists() and not _venv_is_wrapper(target):
            previous = bin_dir / f'{name}-legacy'
            try:
                if target.is_dir() and not target.is_symlink():
                    continue
                os.replace(target, previous)
            except OSError:
                continue
        try:
            _venv_write_atomic(target, text)
            target.chmod(0o755)
        except OSError:
            continue
    return (bin_dir / 'python').is_file()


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


def _venv_lock_available(lock: Path) -> bool:
    """Whether the flock is currently free, without keeping it."""
    lock = Path(lock)
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lock), os.O_CREAT | os.O_RDWR, 0o644)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        return True
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _venv_run(argv, log: Path, run=None, timeout=CLAUDE_PLUGIN_VENV_INSTALL_TIMEOUT) -> None:
    """Run one install step with its output appended to the log; raise on a non-zero exit."""
    runner = run if run is not None else subprocess.run
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, CLAUDE_PLUGIN_VENV_SYNCING_ENV: '1', 'HOME': str(Path.home())}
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


def _venv_log_tail(log: Path) -> str:
    try:
        lines = log.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return ''
    return lines[-1].strip() if lines else ''


def _venv_spawn_build(root: Path, data: Path, python=None, probe_current=False):
    """Spawn the detached explicit sync for `root`/`data`; return the Popen or None."""
    scripts = str(Path(__file__).resolve().parents[1])
    code = (
        'import sys\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from claude_plugin.claude_plugin_venv import claude_plugin_venv_sync\n'
        'r = claude_plugin_venv_sync(sys.argv[2], sys.argv[3], create_missing=True,\n'
        '                           probe_current=(sys.argv[5] == "1"),\n'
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
                 str(python) if python else '', '1' if probe_current else '0'],
                stdout=log_file, stderr=log_file, stdin=subprocess.DEVNULL,
                start_new_session=True, env=env, pass_fds=(guard_fd,))
    except OSError:
        os.close(guard_fd)
        return None
    # The child inherits the open file description and with it the lock; it stays held until the
    # detached builder exits, so concurrent callers collapse to one spawn instead of a stampede.
    os.close(guard_fd)
    return proc


def _venv_ensure_postprocess(report: dict, data: Path, root: Path, stamp: str,
                             now: float, present_python: Path) -> dict:
    """Apply the automatic ensure contract to an explicit sync report."""
    action = report.get('action')
    if action in ('current', 'newer', 'absent'):
        return report
    if action == 'running' and present_python.is_file():
        report['ok'] = True
        report['line'] = ''
        report['error'] = report.get('error')
        return report
    if not report.get('ok'):
        if _venv_degraded_transient(data, report.get('error')):
            return report
        degraded = claude_plugin_venv_degraded_read(data)
        first = degraded.get('stamp') != stamp
        claude_plugin_venv_degraded_write(data, stamp, ts=now,
                                          error=report.get('error') or '')
        if not first:
            report['line'] = ''
    return report


def _venv_ensure_automatic(root: Path, data: Path, stamp: str, stored: str,
                           present_python: Path, wait_seconds: float, python, now: float,
                           has_present: bool, probe_current=False, lying=False) -> dict:
    """Bounded automatic path: background build, continue on the present venv."""
    base = {'action': 'running', 'ok': bool(has_present), 'stamp': stamp, 'line': '',
            'error': None, 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
    deadline = time.monotonic() + max(0.0, float(wait_seconds or 0))
    lock = _venv_lock_file(data)
    try:
        initial_target = os.readlink(_venv_current_link(data))
    except OSError:
        initial_target = ''
    spawned = None
    current_python = _venv_current_python(data)
    installed = claude_plugin_venv_stamp_read(data)
    if current_python.is_file() and installed == stamp and not lying:
        _venv_repair_legacy(data, python)
        claude_plugin_venv_degraded_clear(data)
        return {**base, 'action': 'current', 'ok': True}
    if _venv_lock_available(lock):
        spawned = _venv_spawn_build(root, data, python, probe_current=probe_current)
    while True:
        current_python = _venv_current_python(data)
        installed = claude_plugin_venv_stamp_read(data)
        try:
            now_target = os.readlink(_venv_current_link(data))
        except OSError:
            now_target = ''
        changed = now_target != initial_target
        if current_python.is_file() and installed == stamp and (not lying or changed):
            action = 'synced' if spawned is not None and stored != stamp else 'current'
            _venv_repair_legacy(data, python)
            claude_plugin_venv_degraded_clear(data)
            _venv_reload_clear(data)
            return {**base, 'action': action, 'ok': True,
                    'line': (f'clacoto layer: the plugin venv was synced for '
                             f'{claude_plugin_venv_version(root) or "this plugin"} '
                             f'(clacoto_tools and clacoto.text_ imports pass).')
                    if action == 'synced' else ''}
        if installed and present_python.is_file() and \
                claude_plugin_venv_stamp_compare(stamp, installed) < 0:
            return {**base, 'action': 'newer', 'ok': True,
                    'line': claude_plugin_venv_newer_line(data, root, stamp, installed,
                                                          now=now, speak=True)}
        if spawned is not None:
            code = spawned.poll()
            if code is not None:
                if _venv_lock_available(lock):
                    detail = _venv_log_tail(data / CLAUDE_PLUGIN_VENV_LOG_FILE)
                    report = {**base, 'action': 'failed', 'ok': False,
                              'error': detail or 'the plugin venv build failed',
                              'line': claude_plugin_venv_failure_line(
                                  data, root, detail or 'the plugin venv build failed')}
                    report = _venv_ensure_postprocess(report, data, root, stamp, now,
                                                      present_python)
                    return report
                spawned = None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.05, remaining))
    # The builder keeps running detached; the caller continues on the present venv.
    return base
