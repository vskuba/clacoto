"""
The plugin data-directory venv: version-aware sync from the pinned export, import probe, one hint.

Search: plugin venv sync on plugin update, refresh plugin venv pinned requirements, plugin venv import check,
plugin venv behind one line hint.

The plugin cache is replaced by an update, but the venv in the data directory
(`~/.claude/plugins/data/{id}/venv`) survives it. A new plugin version can add a runtime dependency
(clacoto-tools in 0.1.108) or move a package; the old venv then fails every import while the cache
already carries new code. The freshness record is therefore a stamp of BOTH the plugin manifest
version and the sha256 of `requirements-pinned.txt` (the committed `uv export` of the lock): a new
version always re-syncs, even when the pinned file happens to be byte-identical, and a regenerated
lock re-syncs too.

The sync is synchronous for an existing venv (it runs BEFORE a hook or consumer uses it) and keeps
the first build in the background (a brand-new machine has nothing to break yet; SessionStart must
stay fast). Success is recorded only after the import probe passes: `import clacoto_tools` and the
compatibility alias `import clacoto.text_`. A failure never writes the stamp: the old venv stays
stamped as old, and the one-line fix hint names the exact command and the log.

The module is stdlib-only: the plugin launcher runs on bare python3, and
`claude_plugin_session` / `claude_plugin_hook` import it before any layer dependency is available.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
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

# The freshness record in the data directory: `<plugin version>@<sha256 of the pinned export>`.
# The file name is kept from the requirements-hash era; an old plain hash is not equal to it and
# therefore re-syncs once, which is exactly what a version change needs.
CLAUDE_PLUGIN_VENV_STAMP_FILE = 'venv-requirements.sha256'

# The background log, build lock and the one-time degraded-message marker beside the venv.
CLAUDE_PLUGIN_VENV_LOG_FILE = 'venv-install.log'
CLAUDE_PLUGIN_VENV_LOCK_FILE = 'venv-install.lock'
CLAUDE_PLUGIN_VENV_DEGRADED_FILE = 'venv-degraded.stamp'

# The age of the lock after which a build is considered abandoned (the session died midway).
CLAUDE_PLUGIN_VENV_LOCK_STALE = 4 * 3600

# How long a synchronous sync waits for another session's lock before it degrades.
CLAUDE_PLUGIN_VENV_WAIT_SECONDS = 120

# A failed sync is not retried on every hook call; the next attempt waits this long.
CLAUDE_PLUGIN_VENV_RETRY_SECONDS = 60.0

# The import check every successful sync must pass: the distribution and the compatibility alias.
CLAUDE_PLUGIN_VENV_PROBE = 'import clacoto_tools; import clacoto.text_.text_short'
CLAUDE_PLUGIN_VENV_PROBE_TIMEOUT = 15
CLAUDE_PLUGIN_VENV_INSTALL_TIMEOUT = 900

# The guard env: a child process spawned by the sync must not sync recursively.
CLAUDE_PLUGIN_VENV_SYNCING_ENV = 'CLACOTO_PLUGIN_VENV_SYNCING'

# The manifest whose version makes the stamp move on every plugin update.
CLAUDE_PLUGIN_VENV_MANIFEST = Path('.claude-plugin') / 'plugin.json'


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
    stamp move with exactly the code the venv would install.
    """
    member = claude_plugin_venv_root(root) / CLAUDE_PLUGIN_VENV_TOOLS_DIR
    manifest = member / 'pyproject.toml'
    if not manifest.is_file():
        return ''
    digest = hashlib.sha256()
    digest.update(b'pyproject.toml\0')
    digest.update(manifest.read_bytes())
    for path in sorted((member / 'clacoto_tools').rglob('*.py')):
        digest.update(str(path.relative_to(member)).encode('utf-8'))
        digest.update(b'\0')
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b'<unreadable>')
        digest.update(b'\0')
    return digest.hexdigest()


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


def claude_plugin_venv_install_argv(data=None, root=None, python=None, which=None) -> list:
    """The argv that installs the venv's dependencies from the pinned export (or the floors).

    Search: install plugin venv from pinned requirements, uv pip install pinned export.

    `uv pip install --python …` is preferred when uv is on PATH (fast, and it works without pip
    in the venv); otherwise the venv's own pip reads the same pinned file. An older plugin cache
    with no export falls back to the unpinned floors so the venv still builds.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    venv_python = str(data / 'venv' / 'bin' / 'python')
    pinned = root / CLAUDE_PLUGIN_VENV_PINNED
    if pinned.is_file():
        if (which or shutil.which)('uv'):
            return ['uv', 'pip', 'install', '--python', venv_python, '-q', '-r', str(pinned)]
        return [venv_python, '-m', 'pip', 'install', '-q', '-r', str(pinned)]
    floors = root / CLAUDE_PLUGIN_VENV_FLOORS[0]
    return [venv_python, '-m', 'pip', 'install', '-q', '-r', str(floors)]


def claude_plugin_venv_tools_argv(data=None, root=None, python=None, which=None) -> list:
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
    venv_python = str(data / 'venv' / 'bin' / 'python')
    if (which or shutil.which)('uv'):
        return ['uv', 'pip', 'install', '--python', venv_python, '-q', '--no-deps', str(member)]
    return [venv_python, '-m', 'pip', 'install', '-q', '--no-deps', str(member)]


def claude_plugin_venv_install_argvs(data=None, root=None, python=None, which=None) -> list:
    """Every install argv of one sync, in order: the pinned export, then the tools member floor.

    Search: plugin venv install commands, pinned export plus tools member.

    The second command is empty for a cache without a workspace member, so pre-monorepo
    caches keep their single-command behaviour.
    """
    argvs = [claude_plugin_venv_install_argv(data, root, python, which)]
    extra = claude_plugin_venv_tools_argv(data, root, python, which)
    if extra:
        argvs.append(extra)
    return argvs


def claude_plugin_venv_install_command(data=None, root=None, python=None, which=None) -> str:
    """The install commands as one shell-quoted string (for the background build script)."""
    import shlex
    argvs = claude_plugin_venv_install_argvs(data, root, python, which)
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


def claude_plugin_venv_stamp_read(data=None) -> str:
    """The stored freshness stamp (empty — not stored or not readable)."""
    data = claude_plugin_venv_data_dir(data)
    try:
        return (data / CLAUDE_PLUGIN_VENV_STAMP_FILE).read_text(encoding='utf-8').strip()
    except OSError:
        return ''


def claude_plugin_venv_stamp_write(data=None, stamp='') -> None:
    """Store the freshness stamp (atomically, so a concurrent reader sees old or new, never half)."""
    data = claude_plugin_venv_data_dir(data)
    target = data / CLAUDE_PLUGIN_VENV_STAMP_FILE
    tmp = target.with_name(target.name + f'.{os.getpid()}.tmp')
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(str(stamp), encoding='utf-8')
    os.replace(tmp, target)


def claude_plugin_venv_degraded_read(data=None) -> dict:
    """The last spoken degraded message state: `{stamp, ts, error}` or an empty dict."""
    data = claude_plugin_venv_data_dir(data)
    try:
        one = json.loads((data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return one if isinstance(one, dict) else {}


def claude_plugin_venv_degraded_write(data=None, stamp='', ts=None, error='') -> None:
    """Remember that the degraded hint for this stamp was already spoken."""
    data = claude_plugin_venv_data_dir(data)
    target = data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({'stamp': str(stamp), 'ts': float(ts if ts is not None else time.time()),
                                  'error': str(error or '')}), encoding='utf-8')


def claude_plugin_venv_degraded_clear(data=None) -> None:
    """Forget the degraded hint after a successful sync (the next failure speaks again)."""
    data = claude_plugin_venv_data_dir(data)
    (data / CLAUDE_PLUGIN_VENV_DEGRADED_FILE).unlink(missing_ok=True)


def claude_plugin_venv_failure_line(data=None, root=None, detail='') -> str:
    """One clear line with the exact fix hint — never a traceback."""
    data = claude_plugin_venv_data_dir(data)
    root = claude_plugin_venv_root(root)
    venv_python = data / 'venv' / 'bin' / 'python'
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


def claude_plugin_venv_sync(root=None, data=None, create_missing=True, probe_current=False,
                            wait_seconds=CLAUDE_PLUGIN_VENV_WAIT_SECONDS, run=None, python=None,
                            timeout=CLAUDE_PLUGIN_VENV_INSTALL_TIMEOUT, now=None) -> dict:
    """Bring the data-directory venv to the plugin's pinned runtime deps; failure-soft report.

    Search: sync plugin venv, refresh plugin venv after update, install pinned deps into plugin venv,
    verify plugin venv imports clacoto_tools and clacoto.text_.

    The sync runs synchronously when the venv already exists: hooks and consumers must never use a
    venv built for an older plugin version. A missing venv is created only when `create_missing`
    (SessionStart's first build); hooks pass False. Success writes the freshness stamp only after
    the import probe passes; a failure leaves the old stamp and returns one line with the fix hint.

    Args:
        root: the plugin root (`${CLAUDE_PLUGIN_ROOT}` or a checkout).
        data: the plugin data directory (the venv lives at `data/venv`).
        create_missing: build the venv when it is absent.
        probe_current: also run the import probe when the stamp already matches.
        wait_seconds: how long to wait for another session's build lock.
        run: a subprocess.run replacement (tests record the commands).
        python: the interpreter that creates a missing venv (default: this process).
        timeout: the install timeout, seconds.
        now: timestamp override for the one-time marker (tests).

    Returns:
        dict: `{action, ok, stamp, line, error, log}`. `action` is `current`, `synced`,
        `created`, `failed`, `running` or `absent`; `line` is '' when silent, else one line.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    report = {'action': 'skipped', 'ok': False, 'stamp': '', 'line': '',
              'error': None, 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
    try:
        stamp = claude_plugin_venv_stamp(root)
        if not stamp:
            report['action'] = 'failed'
            report['error'] = 'no requirements file to sync from'
            report['line'] = claude_plugin_venv_failure_line(data, root, report['error'])
            return report
        report['stamp'] = stamp
        venv_python = data / 'venv' / 'bin' / 'python'
        if not venv_python.is_file():
            if not create_missing:
                report['action'] = 'absent'
                return report
        else:
            stored = claude_plugin_venv_stamp_read(data)
            if stored == stamp:
                if not probe_current:
                    report['action'] = 'current'
                    report['ok'] = True
                    claude_plugin_venv_degraded_clear(data)
                    return report
                ok, detail = claude_plugin_venv_probe(venv_python, root, run=run)
                if ok:
                    report['action'] = 'current'
                    report['ok'] = True
                    claude_plugin_venv_degraded_clear(data)
                    return report
                report['error'] = detail                 # the stamp lied: re-sync below
        data.mkdir(parents=True, exist_ok=True)
        had_stamp = (venv_python.is_file()
                     and claude_plugin_venv_stamp_read(data) == stamp)
        lock = data / CLAUDE_PLUGIN_VENV_LOCK_FILE
        if not _venv_lock_acquire(lock, wait_seconds):
            if venv_python.is_file() and claude_plugin_venv_stamp_read(data) == stamp:
                report['action'] = 'current'
                report['ok'] = True
                claude_plugin_venv_degraded_clear(data)
                return report
            report['action'] = 'running'
            report['error'] = 'another session is syncing the plugin venv'
            report['line'] = claude_plugin_venv_failure_line(data, root, report['error'])
            return report
        try:
            # Another session may have finished the sync while we waited for the lock; use its result
            # instead of installing a second time. A stamp we already had did not become fresh by
            # waiting (a failed probe still means re-sync), so only check when we came in stale.
            if (not had_stamp and venv_python.is_file()
                    and claude_plugin_venv_stamp_read(data) == stamp):
                ok = False
                detail = ''
                if probe_current:
                    ok, detail = claude_plugin_venv_probe(venv_python, root, run=run)
                if not probe_current or ok:
                    report['action'] = 'current'
                    report['ok'] = True
                    claude_plugin_venv_degraded_clear(data)
                    return report
                report['error'] = detail
            created = not venv_python.is_file()
            log = data / CLAUDE_PLUGIN_VENV_LOG_FILE
            if created:
                _venv_run([str(python or sys.executable), '-m', 'venv', str(data / 'venv')],
                          log, run, timeout)
            for argv in claude_plugin_venv_install_argvs(data, root, python):
                _venv_run(argv, log, run, timeout)
            ok, detail = claude_plugin_venv_probe(venv_python, root, run=run)
            if not ok:
                report['action'] = 'failed'
                report['error'] = detail
                report['line'] = claude_plugin_venv_failure_line(data, root, detail)
                return report
            claude_plugin_venv_stamp_write(data, stamp)
            claude_plugin_venv_degraded_clear(data)
            report['action'] = 'created' if created else 'synced'
            report['ok'] = True
            report['line'] = (f'clacoto layer: the plugin venv was synced for '
                              f'{claude_plugin_venv_version(root) or "this plugin"} '
                              f'(clacoto_tools and clacoto.text_ imports pass).')
            return report
        finally:
            _venv_lock_release(lock)
    except Exception as exc:                            # noqa: BLE001 — the sync never breaks a session
        report['action'] = 'failed'
        report['error'] = str(exc)
        report['line'] = claude_plugin_venv_failure_line(data, root, str(exc))
        return report


def claude_plugin_venv_ensure(root=None, data=None, create_missing=False, probe_current=False,
                              wait_seconds=CLAUDE_PLUGIN_VENV_WAIT_SECONDS, run=None,
                              python=None, now=None) -> dict:
    """Ensure an existing plugin venv is synced; one-time degraded hint; never raises.

    Search: ensure plugin venv before hook, plugin venv freshness guard, degraded venv one line message.

    Hooks and consumers call this before using the venv. An absent venv is left to SessionStart
    (`absent`). A missing/degraded stamp triggers the synchronous sync; if it fails, the same
    version is not attempted again before `CLAUDE_PLUGIN_VENV_RETRY_SECONDS` and its hint is spoken
    once per stamp (the marker in the data directory). A successful sync clears the marker.
    """
    root = claude_plugin_venv_root(root)
    data = claude_plugin_venv_data_dir(data)
    stamp = claude_plugin_venv_stamp(root)
    venv_python = data / 'venv' / 'bin' / 'python'
    venv_present = (data / 'venv').is_dir()
    if not venv_python.is_file() and not venv_present:
        return {'action': 'absent', 'ok': False, 'stamp': stamp, 'line': '',
                'error': None, 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
    if not stamp:
        report = {'action': 'failed', 'ok': False, 'stamp': '',
                  'line': claude_plugin_venv_failure_line(data, root, 'no requirements file'),
                  'error': 'no requirements file', 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
        return report
    stored = claude_plugin_venv_stamp_read(data)
    degraded = claude_plugin_venv_degraded_read(data)
    now = float(now if now is not None else time.time())
    if stored != stamp and degraded.get('stamp') == stamp:
        age = now - float(degraded.get('ts') or 0)
        if 0 <= age < CLAUDE_PLUGIN_VENV_RETRY_SECONDS:
            return {'action': 'failed', 'ok': False, 'stamp': stamp, 'line': '',
                    'error': degraded.get('error'), 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
    if venv_python.is_file() and stored == stamp and not probe_current:
        claude_plugin_venv_degraded_clear(data)
        return {'action': 'current', 'ok': True, 'stamp': stamp, 'line': '',
                'error': None, 'log': str(data / CLAUDE_PLUGIN_VENV_LOG_FILE)}
    report = claude_plugin_venv_sync(root, data,
                                     create_missing=create_missing or venv_present,
                                     probe_current=probe_current, wait_seconds=wait_seconds,
                                     run=run, python=python, now=now)
    if not report.get('ok'):
        first = degraded.get('stamp') != stamp
        claude_plugin_venv_degraded_write(data, stamp, ts=now, error=report.get('error') or '')
        if not first:
            report['line'] = ''
    return report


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
    """Whether the interpreter path is this plugin's data-directory venv python."""
    if not py:
        return False
    data = claude_plugin_venv_data_dir(data)
    try:
        return Path(os.path.abspath(str(py))).parent == Path(
            os.path.abspath(str(data / 'venv' / 'bin')))
    except OSError:
        return False


# ------------------------------------------------------------------ internals

def _venv_lock_acquire(lock: Path, wait_seconds: float) -> bool:
    """Take the build lock file, waiting for a live builder up to `wait_seconds`."""
    deadline = time.monotonic() + max(0.0, float(wait_seconds or 0))
    while True:
        try:
            if lock.exists() and time.time() - lock.stat().st_mtime > CLAUDE_PLUGIN_VENV_LOCK_STALE:
                lock.unlink(missing_ok=True)
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        except OSError:
            return False


def _venv_lock_release(lock: Path) -> None:
    """Release the build lock file (missing is fine)."""
    try:
        lock.unlink(missing_ok=True)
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
