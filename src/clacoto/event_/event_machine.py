"""Read machine facts from the system journal into the unified event journal once.

Search: sync machine events to the journal, read kernel OOM and user service failures,
machine journal cursor cache, machine event clock.
Documentation: event

The Events page does not read `journalctl` itself. This module reads the kernel and user
journal in bounded calls, parses OOM kills, disk trouble and service failures, and appends
each new fact once with a deterministic `key`. The cursor is the end of the read interval, so
a build killed between the journal write and the cursor save loses nothing and duplicates
nothing. No `journalctl`, no user bus — silently nothing.
"""
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from clacoto.tool_.tool_stats_base import (TOOL_STATS_HOST_BUCKET,
                                           TOOL_STATS_LAYER_BUCKET,
                                           TOOL_STATS_OTHER_BUCKET)

# The unit prefixes of the layer's own scopes and services: a test run, a probe or a service
# the layer installed belongs to the layer's bucket, the rest is the host's.
EVENT_MACHINE_LAYER_UNIT_PREFIXES = ('clacoto-', 'claude-')
# The first machine read looks back this far; later reads start at the stored cursor.
EVENT_MACHINE_FIRST_LOOKBACK_S = 10 * 24 * 3600
# One `journalctl` call never takes longer than this.
EVENT_MACHINE_TIMEOUT_S = 10
# The kernel lines the machine read asks journalctl for: the OOM kill report and the disk
# trouble lines. `--grep` filters inside journalctl; reading the newest N lines of everything
# would silently miss an old kill behind a chatty boot.
EVENT_MACHINE_KERNEL_GREP = r'^oom-kill:|No space left on device|-fs \([^)]+\): error'
# A filesystem error line: `EXT4-fs (sda1): error: ...`.
_EVENT_MACHINE_FS_ERROR = re.compile(r'([A-Z]{2,}\d*-fs) \(([^)]+)\)')
# The systemd message ids from the machine's catalog (`/usr/lib/systemd/catalog/systemd.catalog`,
# `sd-messages.h`): "Unit failed" and "Automatic restarting of a unit has been scheduled". A
# service line is matched by the id, never by the English text of MESSAGE.
EVENT_MACHINE_MESSAGE_UNIT_FAILED = 'd9b373ed55a64feb8242e02dbe79a49c'
EVENT_MACHINE_MESSAGE_UNIT_RESTART_SCHEDULED = '5eb03494b6584870a536b337290809b3'
EVENT_MACHINE_SERVICE_STATE = {EVENT_MACHINE_MESSAGE_UNIT_FAILED: 'failed',
                               EVENT_MACHINE_MESSAGE_UNIT_RESTART_SCHEDULED: 'restart_scheduled'}


def event_machine_sync(journal_path: str = '', cache_path: str = '', run=None,
                       now: float = 0.0, since: float = 0.0, units=None) -> list:
    """Read the machine events newer than the stored cursor and write the new ones into the
    unified journal once: OOM kills, disk trouble, service failures and restarts.

    Search: sync machine events to the journal, read kernel OOM and user service failures,
    machine journal cursor cache.

    The cursor is the end of the read interval (`now`), stored only after every new event was
    written; the deterministic `key` in each payload means a build killed between the journal
    write and the cursor, or a second build on the same interval, writes no duplicate. `run` is
    an injectable `argv -> (returncode, stdout)` (default: `subprocess.run`, bounded); `units`
    is the set of installed service unit names (`<name>.service`) — default: the user unit
    directory plus the service records. `since` overrides the stored cursor (tests and the
    proof). A missing `journalctl` or a silent user bus yields nothing.

    Returns the newly written rows, oldest first, in the journal envelope shape the section
    collect reads (`t`, `kind`, `project`, `cwd`, `payload`).
    """
    now = float(now or time.time())
    cache = Path(cache_path) if cache_path else _event_machine_cache_path()
    floor = float(since) if since else (_event_machine_cursor(cache)
                                        or now - EVENT_MACHINE_FIRST_LOOKBACK_S)
    if floor >= now:
        return []
    if units is None:
        units = event_machine_installed_units()
    found = []
    for scope, argv in _event_machine_calls(floor, now, units):
        for entry in _event_machine_journalctl_entries(argv, run):
            event = _event_machine_entry(scope, entry, units)
            if event:
                found.append(event)
    found.sort(key=lambda one: one['t'])
    known = _event_machine_keys(journal_path)
    from clacoto.event_.event_page import event_page_note
    from clacoto.event_.event_note import event_note
    from clacoto.event_.event_store import event_store_known_ids
    known_ids = event_store_known_ids(journal_path)
    written = []
    failed = False
    for event in found:
        key = str(event['payload'].get('key') or '')
        note_id = ('machine-' + key) if key else ''
        if (key and key in known) or (note_id and note_id in known_ids):
            continue
        record = event_page_note(event['kind'], event['payload'],
                                 project=event['project'], t=event['t'])
        if record is None:
            continue
        result = event_note(record['area'], record['level'], record['title'],
                            detail=record['detail'], project=record['project'],
                            t=event['t'], id=note_id or None)
        if not result.get('ok'):
            failed = True
            break
        if key:
            known.add(key)
        if note_id:
            known_ids.add(note_id)
        written.append({'t': event['t'], 'kind': event['kind'], 'project': event['project'],
                        'cwd': '', 'payload': event['payload']})
    if not failed:
        _event_machine_cursor_save(cache, now)
    return written


def event_machine_unit_is_layer(unit: str) -> bool:
    """Whether a user unit is the layer's own (`clacoto-*`, `claude-*` services).

    Search: layer unit prefix, is a service unit the layer's own.
    """
    return str(unit or '').startswith(EVENT_MACHINE_LAYER_UNIT_PREFIXES)


def event_machine_installed_units() -> set:
    """The installed user service unit names (`<name>.service`).

    The service-record discovery (`clacoto.services` entry points) only sees distributions
    installed in this Python environment; the layer's plugins live in their own installs, so
    the core venv saw no records while a dashboard service was installed. The unit files in
    the user unit directory (`$XDG_CONFIG_HOME/systemd/user`, default
    `~/.config/systemd/user`) are what systemd has installed, so they are the base of the
    set; the declared records add any unit that is not installed as a file.

    Search: installed user service units, list the machine's service unit files.
    """
    names = set()
    try:
        config = Path(os.environ.get('XDG_CONFIG_HOME') or (Path.home() / '.config'))
        for path in (config / 'systemd' / 'user').glob('*.service'):
            names.add(path.name)
    except OSError:
        pass
    try:
        from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_discover
        names.update(f'{record.name}.service'
                     for record in (systemd_service_record_discover().get('records') or []))
    except Exception:                              # noqa: BLE001 — no tools package: only the files
        pass
    return names


def event_machine_oom_cause(unit: str) -> dict:
    """Who caused an OOM kill, in words: the layer's test run, the layer's deliberate probe
    (info, no alarm), or the unit that ran — its name. Returns `{who, level, project}`.

    Search: machine oom cause, why a unit was oom killed, read oom kill from journal.
    """
    unit = str(unit or '')
    if unit.startswith('clacoto-tests-'):
        return {'who': 'a test run', 'level': 'bad', 'project': TOOL_STATS_LAYER_BUCKET}
    if unit.startswith('clacoto-probe-'):
        return {'who': 'a deliberate probe', 'level': 'info', 'project': TOOL_STATS_LAYER_BUCKET}
    if re.fullmatch(r'run-\S+\.scope', unit):   # `systemd-run` names each run anew; the detail keeps the name
        return {'who': 'a command with a limit', 'level': 'bad', 'project': TOOL_STATS_OTHER_BUCKET}
    if unit:
        return {'who': unit, 'level': 'bad', 'project':
                TOOL_STATS_LAYER_BUCKET if event_machine_unit_is_layer(unit) else TOOL_STATS_OTHER_BUCKET}
    return {'who': 'the machine', 'level': 'bad', 'project': TOOL_STATS_HOST_BUCKET}


def _event_machine_calls(floor: float, now: float, units: set) -> list:
    """The `journalctl` calls of one sync: the kernel grep and, with installed units, the user
    lines filtered by the two systemd message ids and those units."""
    calls = [('kernel', ['journalctl', '-k', '-o', 'json', '--no-pager',
                         f'--since=@{int(floor)}', f'--until=@{int(now)}',
                         f'--grep={EVENT_MACHINE_KERNEL_GREP}'])]
    if units:
        user = ['journalctl', '--user', '-o', 'json', '--no-pager',
                f'--since=@{int(floor)}', f'--until=@{int(now)}',
                f'MESSAGE_ID={EVENT_MACHINE_MESSAGE_UNIT_FAILED}',
                f'MESSAGE_ID={EVENT_MACHINE_MESSAGE_UNIT_RESTART_SCHEDULED}']
        user += [f'USER_UNIT={unit}' for unit in sorted(units)]
        calls.append(('user', user))
    return calls


def _event_machine_keys(journal_path: str) -> set:
    """The keys of the machine rows already in the journal (all time): a re-read writes none."""
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_load
        rows = clacoto_journal_load(journal_path, prefix='machine.')
    except Exception:                              # noqa: BLE001 — no journal: no known keys
        return set()
    keys = set()
    for row in rows:
        payload = row.get('payload') or {}
        key = str(payload.get('key') or '')
        if key:
            keys.add(key)
    return keys


def _event_machine_key(kind: str, entry: dict) -> str:
    """The deterministic key of one machine journal line: kind, time, message id and message.
    The same line read again gives the same key, so the journal gets it once."""
    raw = '\0'.join((kind, str(entry.get('__REALTIME_TIMESTAMP') or ''),
                     str(entry.get('MESSAGE_ID') or ''), str(entry.get('MESSAGE') or '')))
    return hashlib.sha1(raw.encode('utf-8', 'replace')).hexdigest()


def _event_machine_cache_path() -> Path:
    """The cursor cache file under the cache home, like the other stats caches."""
    home = os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache')
    return Path(home) / 'clacoto' / 'stats-machine.json'


def _event_machine_cursor(cache: Path) -> float:
    """The newest timestamp already read (epoch seconds), 0 when there is no cache yet."""
    try:
        return float(json.loads(cache.read_text(encoding='utf-8')).get('since') or 0)
    except (OSError, ValueError, AttributeError):
        return 0.0


def _event_machine_cursor_save(cache: Path, since: float) -> None:
    """Store the cursor: the end of the read interval, so the next call reads only what is new."""
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({'since': float(since)}), encoding='utf-8')
    except OSError:
        pass


def _event_machine_journalctl_entries(argv: list, run) -> list:
    """The JSON entries one `journalctl` call answers; `[]` when the call fails or is absent."""
    if run is None:
        def run(argv, timeout=EVENT_MACHINE_TIMEOUT_S):
            done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
            return done.returncode, done.stdout
    try:
        code, out = run(argv)
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired, ValueError):
        return []
    if code != 0:
        return []
    entries = []
    for line in str(out or '').splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _event_machine_entry(scope: str, entry: dict, units: set) -> dict | None:
    """One journal entry as a machine event; None when the line names nothing the page keeps.

    Search: parse journalctl entry, OOM kill event from kernel line, service failure event.

    Kernel: an `oom-kill:` report or a disk trouble line. User: a unit-installed service line
    whose systemd MESSAGE_ID is "Unit failed" or "restart scheduled" and whose USER_UNIT is
    one of the installed units — never matched by the English MESSAGE text.
    """
    t = _event_machine_entry_time(entry)
    if not t:
        return None
    message = str(entry.get('MESSAGE') or '')
    if scope == 'kernel':
        killed = _event_machine_oom_kill(message)
        if killed:
            cause = event_machine_oom_cause(killed['unit'])
            killed['key'] = _event_machine_key('machine.oom', entry)
            return {'t': t, 'kind': 'machine.oom', 'project': cause['project'],
                    'payload': killed}
        disk = _event_machine_disk_line(message)
        if disk:
            disk['key'] = _event_machine_key('machine.disk', entry)
            return {'t': t, 'kind': 'machine.disk', 'project': TOOL_STATS_HOST_BUCKET,
                    'payload': disk}
        return None
    unit = str(entry.get('USER_UNIT') or '')
    state = EVENT_MACHINE_SERVICE_STATE.get(str(entry.get('MESSAGE_ID') or ''))
    if not state or unit not in units:
        return None
    project = (TOOL_STATS_LAYER_BUCKET if event_machine_unit_is_layer(unit)
               else TOOL_STATS_OTHER_BUCKET)
    return {'t': t, 'kind': 'machine.service', 'project': project,
            'payload': {'unit': unit, 'state': state,
                        'key': _event_machine_key('machine.service', entry)}}


def _event_machine_entry_time(entry: dict) -> float:
    """The entry's epoch seconds from `__REALTIME_TIMESTAMP` (microseconds); 0 when absent."""
    try:
        return int(str(entry.get('__REALTIME_TIMESTAMP') or '')) / 1e6
    except ValueError:
        return 0.0


def _event_machine_oom_kill(message: str) -> dict | None:
    """The OOM fact of one kernel `oom-kill:` line: process name (`task`), `pid`, whether a
    group limit (`CONSTRAINT_MEMCG`) or the whole machine (any other constraint) killed it, and
    the last part of `oom_memcg` (the unit it ran in). None when the line is not an oom-kill
    report — the other OOM lines (`oom-killer:` caller, `Memory cgroup out of memory`) repeat
    the kill, they are not a second event."""
    text = str(message or '')
    if not text.startswith('oom-kill:'):
        return None
    fields = {}
    for part in text[len('oom-kill:'):].split(','):
        key, sep, value = part.partition('=')
        if sep:
            fields[key.strip()] = value.strip()
    name = fields.get('task') or ''
    try:
        pid = int(fields.get('pid') or '')
    except ValueError:
        return None
    if not name or pid <= 0:
        return None
    unit = (fields.get('oom_memcg') or '').rstrip('/').rsplit('/', 1)[-1]
    if unit == '(null)':
        unit = ''
    return {'name': name, 'pid': pid,
            'limit': 'group' if fields.get('constraint') == 'CONSTRAINT_MEMCG' else 'machine',
            'unit': unit}


def _event_machine_disk_line(message: str) -> dict | None:
    """The disk fact of a kernel line: no space left, or a filesystem error; None otherwise."""
    if 'No space left on device' in message:
        device = ''
        match = _EVENT_MACHINE_FS_ERROR.search(message)
        if match:
            device = match.group(2)
        return {'device': device, 'what': 'no space left'}
    match = _EVENT_MACHINE_FS_ERROR.search(message)
    if match and 'error' in message.lower():
        return {'device': match.group(2), 'what': 'filesystem error'}
    return None
