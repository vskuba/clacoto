"""
The machine-piece refresh stamp: once per plugin version, idempotent and failure-soft.

Search: machine refresh stamp, once per plugin version refresh, session start refresh machine
pieces, plugin version sha stamp, idempotent machine refresh, background refresh claim.
Documentation: clacoto_machine

A Claude Code plugin update replaces the read-only cache (`${CLAUDE_PLUGIN_ROOT}`) but does NOT
touch the machine pieces the plugin installed outside it — the status line script, the systemd
user unit, the plugin venv, the DSH bridge hooks file. The lead used to refresh those by hand after
every landing. This module is the generic mechanic that lets a plugin's SessionStart hook notice
its installed pieces are older than the plugin and refresh them itself:

* `clacoto_machine_stamp(plugin_root)` answers a `<version>@<sha>` stamp of the install — the
  manifest version plus the install's commit, so even a same-version reinstall (a new commit under
  the same version) reads as new. The commit comes from the install registry's `gitCommitSha`
  (matched by `installPath`): the plugin cache is a version-named export, NOT a git checkout, and
  two lands without a version bump share one directory name — only `gitCommitSha` tells them apart.
  A dev checkout with no registry entry falls back to its own `git rev-parse HEAD`;
* `clacoto_machine_refresh(...)` compares that stamp with the one stored beside the plugin's data
  directory, and only when it differs claims the refresh (a lock file, so simultaneous sessions
  refresh once), runs the plugin's own `refresh` callable — or spawns a detached `command` for the
  slow half — and records the outcome. The stamp is claimed BEFORE the work, so a refresh happens
  **at most once per new version** even if the work crashes; a failure is recorded and reported,
  never raised, and is not retried until the version moves again.

The base owns the stamp/claim/once mechanic and names no extension; WHAT to refresh is the
extension's side (its own installer), passed in as `refresh` or `command`. The direction holds:
the extension imports this public helper, the base never imports an extension.

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_machine /path/to/plugin   # the stamp
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# The stamp schema version: the stored record's shape, independent of the base API level.
CLACOTO_MACHINE_STAMP_VERSION = 1

# The manifest whose `version` is the install's declared version.
CLACOTO_MACHINE_MANIFEST = '.claude-plugin/plugin.json'

# The age of a claim lock after which it is considered abandoned (the session died midway).
CLACOTO_MACHINE_LOCK_STALE = 3600

# A failed background refresh may be retried after this many seconds; the lock and pending stamp
# keep simultaneous sessions from spawning a second one while the first is still running.
CLACOTO_MACHINE_BACKGROUND_RETRY_S = 60.0


def clacoto_machine_stamp(plugin_root) -> str:
    """The `<version>@<sha>` stamp of a plugin install; '' when neither can be read.

    Search: plugin version sha stamp, machine refresh stamp of an install, plugin cache version,
    registry gitCommitSha stamp.

    The version comes from `.claude-plugin/plugin.json`. The sha comes from the install registry's
    `gitCommitSha`, matched by `installPath` — the plugin cache is a version-named export, not a git
    checkout, so `git rev-parse` there answers nothing; and two lands without a version bump share
    one directory name, so the registry `version` (a semver, or a sha on an unversioned plugin) is
    NOT the commit — `gitCommitSha` is. A dev checkout with no registry entry falls back to its own
    `git rev-parse HEAD`. Failure-soft: a missing manifest, registry or git degrade to the part that
    is readable; nothing readable — '' (the caller then skips, silently).

    Args:
        plugin_root: the plugin install directory (`${CLAUDE_PLUGIN_ROOT}` or a checkout).

    Returns:
        str: `'<version>@<sha12>'`, or `'<version>'` without a sha, or '' when unknown.
    """
    root = Path(plugin_root).resolve()
    version = ''
    try:
        data = json.loads((root / CLACOTO_MACHINE_MANIFEST).read_text(encoding='utf-8'))
        if isinstance(data, dict):
            version = str(data.get('version') or '')
    except (OSError, ValueError):
        pass
    sha = _machine_registry_sha(root) or _machine_git_sha(root)
    if version and sha:
        return f'{version}@{sha[:12]}'
    return version or sha


def clacoto_machine_refresh(plugin_root, stamp_path, refresh=None, command=None, name='') -> dict:
    """Refresh the plugin's machine pieces at most once per new version; never raises.

    Search: refresh machine pieces once per version, session start machine refresh, idempotent
    plugin refresh claim, background machine refresh.

    Compares `clacoto_machine_stamp(plugin_root)` with the record stored at `stamp_path`. Equal and
    successful — nothing to do (`current`). Different — claim under a lock, write the new stamp
    FIRST (so the refresh is attempted at most once per version even on a crash), then either call
    `refresh()` synchronously or spawn the wrapped `command` detached (stdout/stderr to a log beside
    the stamp) for the slow half. The wrapper records the real exit status back into the stamp; a
    failed background attempt is retried after a cooldown, while the claim lock stays held for the
    whole background run so two plugin versions cannot race each other. A failure is recorded and
    returned as one `line`, never raised.

    Args:
        plugin_root: the plugin install directory the stamp is computed from.
        stamp_path: the stamp file in the plugin's stable data directory (created as needed).
        refresh: a zero-argument callable doing the fast refresh; None — no synchronous half.
        command: an argv list spawned detached for the slow half; None — no background half.
        name: the plugin's name for the spoken line; empty — a generic subject.

    Returns:
        dict: `{action, stamp, ok, error, line}`. `action` is `current` (stamp matched),
        `started` (background command spawned), `refreshed` (callable ran), `failed` (callable
        raised), `running` (another session holds the claim), `superseded` (a session still open on
        an older version — a newer one already refreshed the machine) or `skipped` (stamp unreadable
        or nothing to do). `line` is '' unless there is something to say at session start.
    """
    subject = name or 'the plugin'
    report = {'action': 'skipped', 'stamp': '', 'ok': False, 'error': None, 'line': ''}
    try:
        current = clacoto_machine_stamp(plugin_root)
        if not current:
            return report                                   # unknown version — stay silent
        report['stamp'] = current
        path = Path(stamp_path)
        lock = path.with_name(path.name + '.lock')
        stored = _machine_stamp_read(path)
        if stored.get('stamp') == current:
            if stored.get('ok') is True:
                report['action'] = 'current'
                report['ok'] = True
                return report
            if stored.get('background') is True:
                if _machine_lock_live(lock):
                    return {'action': 'running', 'stamp': current, 'ok': False, 'error': None,
                            'line': ''}
                age = time.time() - float(stored.get('ts') or 0)
                if age < CLACOTO_MACHINE_BACKGROUND_RETRY_S:
                    report['action'] = 'current'
                    return report
                # A finished background attempt failed and the cooldown elapsed: retry below.
            else:
                report['action'] = 'current'
                report['ok'] = True
                return report
        elif _machine_stamp_superseded(Path(plugin_root), current, str(stored.get('stamp') or '')):
            report['action'] = 'superseded'
            return report
        path.parent.mkdir(parents=True, exist_ok=True)
        if not _machine_lock_acquire(lock):
            report['action'] = 'running'
            return report
        keep_lock = False
        try:
            # Claim first: at most one attempt per version, even if the work below crashes.
            _machine_stamp_write(path, {'stamp': current, 'ok': False, 'background': bool(command),
                                        'ts': time.time()})
            if command:
                log = path.with_name(path.name + '.log')
                with open(log, 'ab') as log_file:
                    child = subprocess.Popen(_machine_child_command(path, lock, current, command),
                                             stdout=log_file, stderr=log_file,
                                             stdin=subprocess.DEVNULL, start_new_session=True)
                keep_lock = True
                _machine_stamp_write(path, {'stamp': current, 'ok': False, 'background': True,
                                            'pending': True, 'pid': getattr(child, 'pid', 0),
                                            'ts': time.time()})
                report['action'] = 'started'
                report['ok'] = True
                report['line'] = (f'{subject}: machine pieces are refreshing in the background '
                                  f'(log {log})')
            elif refresh is not None:
                try:
                    refresh()
                except Exception as exc:                    # noqa: BLE001 — failure-soft by contract
                    _machine_stamp_write(path, {'stamp': current, 'ok': False,
                                                'error': str(exc), 'ts': time.time()})
                    report['action'] = 'failed'
                    report['error'] = str(exc)
                    report['line'] = f'{subject}: machine refresh failed: {exc}'
                else:
                    _machine_stamp_write(path, {'stamp': current, 'ok': True, 'ts': time.time()})
                    report['action'] = 'refreshed'
                    report['ok'] = True
            else:
                _machine_stamp_write(path, {'stamp': current, 'ok': True, 'ts': time.time()})
                report['action'] = 'refreshed'
                report['ok'] = True
        finally:
            if not keep_lock:
                _machine_lock_release(lock)
    except Exception as exc:                                # noqa: BLE001 — a refresh never breaks a session
        report['error'] = str(exc)
    return report


def _machine_stamp_superseded(root: Path, current: str, stored: str) -> bool:
    """Whether `stored` is a newer version and `root` is no longer the installed copy.

    A session opened before a plugin update keeps running from the old cache directory. Without this
    check its next start event put the old code back over the new one. A deliberate rollback still
    refreshes: then the install registry points at the older directory.
    """
    ours, theirs = _machine_version_key(current), _machine_version_key(stored)
    return bool(ours and theirs and ours < theirs and not _machine_registry_sha(root.resolve()))


def _machine_version_key(stamp: str) -> tuple:
    """The numeric version of a `<version>@<sha>` stamp; () when it is not plain dotted numbers."""
    parts = stamp.split('@', 1)[0].split('.')
    return tuple(int(part) for part in parts) if all(part.isdecimal() for part in parts) else ()


def _machine_child_command(stamp_path: Path, lock: Path, current: str, command: list) -> list:
    """The detached argv: this module's child mode running the plugin's command and stamping its exit."""
    return [sys.executable, '-m', 'clacoto.clacoto.clacoto_machine', '--run-child',
            str(stamp_path), str(lock), str(current), '--', *[str(part) for part in command]]


def _machine_lock_live(lock: Path) -> bool:
    """Whether a claim lock exists and is younger than the stale age."""
    try:
        return time.time() - lock.stat().st_mtime <= CLACOTO_MACHINE_LOCK_STALE
    except OSError:
        return False


def _machine_refresh_child(argv: list) -> int:
    """Run a detached refresh command, record its real outcome into the stamp, release the lock."""
    try:
        separator = argv.index('--')
        stamp_path, lock_path, current = argv[:separator]
        command = argv[separator + 1:]
    except (ValueError, IndexError):
        return 2
    error = ''
    try:
        code = subprocess.call(command)
    except OSError as exc:
        code = 127
        error = f'{type(exc).__name__}: {exc}'
    if code and not error:
        error = f'exit status {code}'
    path = Path(stamp_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {'stamp': current, 'ok': code == 0, 'background': True, 'ts': time.time()}
        if error:
            record['error'] = error
        _machine_stamp_write(path, record)
    except OSError:
        pass
    finally:
        _machine_lock_release(Path(lock_path))
    return code


def _machine_registry_sha(root: Path) -> str:
    """The `gitCommitSha` the install registry records for this install path; '' when absent.

    Search: registry gitCommitSha by installPath, installed_plugins commit of a plugin cache.

    The registry is `<CLAUDE_CONFIG_DIR or ~/.claude>/plugins/installed_plugins.json` (the home root
    second). The entry whose `installPath` resolves to `root` carries the commit in `gitCommitSha` —
    never the `version` field, which is a semver (or a sha on an unversioned plugin) and does not move
    when two lands share one version-named directory. Failure-soft: a missing or broken registry is ''.
    """
    home = Path(os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    for registry in (home / 'plugins' / 'installed_plugins.json', home / 'installed_plugins.json'):
        try:
            data = json.loads(registry.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        plugins = data.get('plugins') if isinstance(data, dict) else None
        if not isinstance(plugins, dict):
            continue
        for entries in plugins.values():
            for entry in entries if isinstance(entries, list) else [entries]:
                if not isinstance(entry, dict):
                    continue
                install = str(entry.get('installPath') or '').strip()
                if install and Path(install).resolve() == root:
                    sha = str(entry.get('gitCommitSha') or '').strip()
                    if sha:
                        return sha
    return ''


def _machine_git_sha(root: Path) -> str:
    """The git HEAD of a checkout; '' when the directory is not a git repo or git cannot answer."""
    try:
        got = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'],
                             capture_output=True, text=True, timeout=3, check=False)
        if got.returncode == 0:
            return got.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ''


def _machine_stamp_read(path: Path) -> dict:
    """The stored stamp record; {} when absent or unreadable — a report, not a crash."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _machine_stamp_write(path: Path, record: dict) -> None:
    """Write the stamp record atomically (a temp file beside it, then rename)."""
    record = {**record, 'schema': CLACOTO_MACHINE_STAMP_VERSION}
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, path)


def _machine_lock_acquire(lock: Path) -> bool:
    """Take the claim lock (O_EXCL), clearing an abandoned one older than the stale age."""
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime > CLACOTO_MACHINE_LOCK_STALE:
            lock.unlink(missing_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except OSError:
        return False


def _machine_lock_release(lock: Path) -> None:
    """Drop the claim lock; a missing one is fine (another session may have cleared it)."""
    try:
        lock.unlink(missing_ok=True)
    except OSError:
        pass


def _main(argv) -> int:
    """CLI: print a plugin stamp, or run the detached refresh child mode."""
    if argv and argv[0] == '--run-child':
        return _machine_refresh_child(argv[1:])
    root = argv[0] if argv else '.'
    print(clacoto_machine_stamp(root) or '(unknown)')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
