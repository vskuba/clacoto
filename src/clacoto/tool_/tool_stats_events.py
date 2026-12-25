"""The Events section of the stats report: what happened to the machine and the project.

Search: events page section, maintenance journal, machine events, OOM kills, service failures,
disk full events, home write events, release events, events by area and level.
Documentation: tool_stats_sections

One place answering "what happened to the machine and the project in this interval". The
journal kinds that name an event (`tests.home_write`, `deploy.release`, `setting.set`,
`machine.disk`, `machine.oom`, `machine.service`) are read like every other section; the
machine itself is read from the system journal with `journalctl` (`-k` for the kernel,
`--user` for the user services) and written once into the unified journal with its own time
and a deterministic `key`. The cursor — the end of the read interval, not its last event —
lives in `~/.cache/clacoto/stats-machine.json`; a build killed between the write and the
cursor loses nothing and duplicates nothing, and the section reads the journal alone. The
first read looks back 10 days. No `journalctl`, no user bus — silently nothing.

Areas are Tests, Memory, Disk, Services, Releases and Settings; levels are bad (killed process,
failed service, rollback, home write), warn (disk trouble) and info
(release done, setting changed, service restarted, a deliberate probe). A title is one short
plain English sentence, never the value of a secret setting; a machine event names no process command line
(it may hold secrets).
"""
import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

from clacoto.tool_.tool_stats_base import (TOOL_STATS_HOST_BUCKET,
                                           TOOL_STATS_LAYER_BUCKET,
                                           TOOL_STATS_OTHER_BUCKET,
                                           tool_stats_base_day_key,
                                           tool_stats_base_hour_key,
                                           _tool_stats_project_for_cwd)

# The areas of the Events page, in display order; a level is bad, warn or info.
EVENTS_AREAS = ('Tests', 'Memory', 'Disk', 'Services', 'Releases', 'Settings')
EVENTS_LEVELS = ('bad', 'warn', 'info')
# The unit prefixes of the layer's own scopes and services: a test run, a probe or a service
# the layer installed belongs to the layer's bucket, the rest is the host's.
EVENTS_LAYER_UNIT_PREFIXES = ('clacoto-', 'claude-')
# How many `items.events` rows the page keeps, newest first.
EVENTS_ITEMS_CAP = 2000
# The first machine read looks back this far; later reads start at the stored cursor.
EVENTS_MACHINE_FIRST_LOOKBACK_S = 10 * 24 * 3600
# One `journalctl` call never takes longer than this.
EVENTS_MACHINE_TIMEOUT_S = 10
# The kernel lines the machine read asks journalctl for: the OOM kill report and the disk
# trouble lines. `--grep` filters inside journalctl; reading the newest N lines of everything
# would silently miss an old kill behind a chatty boot.
EVENTS_MACHINE_KERNEL_GREP = r'^oom-kill:|No space left on device|-fs \([^)]+\): error'
# A filesystem error line: `EXT4-fs (sda1): error: ...`.
_EVENTS_FS_ERROR = re.compile(r'([A-Z]{2,}\d*-fs) \(([^)]+)\)')
# The systemd message ids from the machine's catalog (`/usr/lib/systemd/catalog/systemd.catalog`,
# `sd-messages.h`): "Unit failed" and "Automatic restarting of a unit has been scheduled". A
# service line is matched by the id, never by the English text of MESSAGE.
EVENTS_MESSAGE_UNIT_FAILED = 'd9b373ed55a64feb8242e02dbe79a49c'
EVENTS_MESSAGE_UNIT_RESTART_SCHEDULED = '5eb03494b6584870a536b337290809b3'
EVENTS_SERVICE_STATE = {EVENTS_MESSAGE_UNIT_FAILED: 'failed',
                        EVENTS_MESSAGE_UNIT_RESTART_SCHEDULED: 'restart_scheduled'}


def tool_stats_events_machine_sync(journal_path: str = '', cache_path: str = '', run=None,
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
    cache = Path(cache_path) if cache_path else _events_machine_cache_path()
    floor = float(since) if since else (_events_machine_cursor(cache)
                                        or now - EVENTS_MACHINE_FIRST_LOOKBACK_S)
    if floor >= now:
        return []
    if units is None:
        units = _events_installed_units()
    found = []
    for scope, argv in _events_machine_calls(floor, now, units):
        for entry in _events_journalctl_entries(argv, run):
            event = _events_machine_entry(scope, entry, units)
            if event:
                found.append(event)
    found.sort(key=lambda one: one['t'])
    known = _events_machine_keys(journal_path)
    written = []
    failed = False
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    for event in found:
        key = str(event['payload'].get('key') or '')
        if key in known:
            continue
        ok = clacoto_journal_append(event['kind'], event['payload'],
                                    project=event['project'], ts=event['t'],
                                    path=journal_path, live=True)
        if not ok:
            failed = True
            break
        known.add(key)
        written.append({'t': event['t'], 'kind': event['kind'], 'project': event['project'],
                        'cwd': '', 'payload': event['payload']})
    if not failed:
        _events_machine_cursor_save(cache, now)
    return written


def tool_stats_events_collect(journal: list, data: dict, items: dict, bucket_key=None) -> None:
    """Fill the Events section's per-day×project buckets and `items.events` from the journal
    rows alone (machine events were written there by the sync); `data`/`items` are the
    section's own dicts (filled in place).

    Search: collect events section buckets, events by area and level, items events newest first.

    `bucket_key` — an optional epoch→key callable overriding the day bucket (the rolling-24 h
    pass passes `tool_stats_base_hour_key`); default: the local day key. `items.events` holds
    at most `EVENTS_ITEMS_CAP` rows, newest first, each `{t, at, area, level, project, title,
    detail}`. The hour pass re-runs this on the recent rows, so a row's key is its content:
    the same event stands as one item in both passes.
    """
    _key = bucket_key or tool_stats_base_day_key
    records = []
    for event in journal:
        record = _events_journal_record(event)
        if record:
            records.append(record)
    records.sort(key=lambda rec: rec['t'], reverse=True)
    for rec in records:
        _events_bucket(rec, data, _key)
        _events_item(rec, items)
    _events_cap_items(items)


def _events_machine_calls(floor: float, now: float, units: set) -> list:
    """The `journalctl` calls of one sync: the kernel grep and, with installed units, the user
    lines filtered by the two systemd message ids and those units."""
    calls = [('kernel', ['journalctl', '-k', '-o', 'json', '--no-pager',
                         f'--since=@{int(floor)}', f'--until=@{int(now)}',
                         f'--grep={EVENTS_MACHINE_KERNEL_GREP}'])]
    if units:
        user = ['journalctl', '--user', '-o', 'json', '--no-pager',
                f'--since=@{int(floor)}', f'--until=@{int(now)}',
                f'MESSAGE_ID={EVENTS_MESSAGE_UNIT_FAILED}',
                f'MESSAGE_ID={EVENTS_MESSAGE_UNIT_RESTART_SCHEDULED}']
        user += [f'USER_UNIT={unit}' for unit in sorted(units)]
        calls.append(('user', user))
    return calls


def _events_machine_keys(journal_path: str) -> set:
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


def _events_machine_key(kind: str, entry: dict) -> str:
    """The deterministic key of one machine journal line: kind, time, message id and message.
    The same line read again gives the same key, so the journal gets it once."""
    raw = '\0'.join((kind, str(entry.get('__REALTIME_TIMESTAMP') or ''),
                     str(entry.get('MESSAGE_ID') or ''), str(entry.get('MESSAGE') or '')))
    return hashlib.sha1(raw.encode('utf-8', 'replace')).hexdigest()


def _events_machine_cache_path() -> Path:
    """The cursor cache file under the cache home, like the other stats caches."""
    home = os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache')
    return Path(home) / 'clacoto' / 'stats-machine.json'


def _events_machine_cursor(cache: Path) -> float:
    """The newest timestamp already read (epoch seconds), 0 when there is no cache yet."""
    try:
        return float(json.loads(cache.read_text(encoding='utf-8')).get('since') or 0)
    except (OSError, ValueError, AttributeError):
        return 0.0


def _events_machine_cursor_save(cache: Path, since: float) -> None:
    """Store the cursor: the end of the read interval, so the next call reads only what is new."""
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({'since': float(since)}), encoding='utf-8')
    except OSError:
        pass


def _events_installed_units() -> set:
    """The installed user service unit names (`<name>.service`).

    The service-record discovery (`clacoto.services` entry points) only sees distributions
    installed in this Python environment; the layer's plugins live in their own installs, so
    the core venv saw no records while a dashboard service was installed. The unit files in
    the user unit directory (`$XDG_CONFIG_HOME/systemd/user`, default
    `~/.config/systemd/user`) are what systemd has installed, so they are the base of the
    set; the declared records add any unit that is not installed as a file.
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


def _events_journalctl_entries(argv: list, run) -> list:
    """The JSON entries one `journalctl` call answers; `[]` when the call fails or is absent."""
    if run is None:
        def run(argv, timeout=EVENTS_MACHINE_TIMEOUT_S):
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


def _events_machine_entry(scope: str, entry: dict, units: set) -> dict | None:
    """One journal entry as a machine event; None when the line names nothing the page keeps.

    Search: parse journalctl entry, OOM kill event from kernel line, service failure event.

    Kernel: an `oom-kill:` report or a disk trouble line. User: a unit-installed service line
    whose systemd MESSAGE_ID is "Unit failed" or "restart scheduled" and whose USER_UNIT is
    one of the installed units — never matched by the English MESSAGE text.
    """
    t = _events_entry_time(entry)
    if not t:
        return None
    message = str(entry.get('MESSAGE') or '')
    if scope == 'kernel':
        killed = _events_oom_kill(message)
        if killed:
            cause = _events_oom_cause(killed['unit'])
            killed['key'] = _events_machine_key('machine.oom', entry)
            return {'t': t, 'kind': 'machine.oom', 'project': cause['project'],
                    'payload': killed}
        disk = _events_disk_line(message)
        if disk:
            disk['key'] = _events_machine_key('machine.disk', entry)
            return {'t': t, 'kind': 'machine.disk', 'project': TOOL_STATS_HOST_BUCKET,
                    'payload': disk}
        return None
    unit = str(entry.get('USER_UNIT') or '')
    state = EVENTS_SERVICE_STATE.get(str(entry.get('MESSAGE_ID') or ''))
    if not state or unit not in units:
        return None
    project = (TOOL_STATS_LAYER_BUCKET if _events_unit_is_layer(unit)
               else TOOL_STATS_OTHER_BUCKET)
    return {'t': t, 'kind': 'machine.service', 'project': project,
            'payload': {'unit': unit, 'state': state,
                        'key': _events_machine_key('machine.service', entry)}}


def _events_entry_time(entry: dict) -> float:
    """The entry's epoch seconds from `__REALTIME_TIMESTAMP` (microseconds); 0 when absent."""
    try:
        return int(str(entry.get('__REALTIME_TIMESTAMP') or '')) / 1e6
    except ValueError:
        return 0.0


def _events_oom_kill(message: str) -> dict | None:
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


def _events_unit_is_layer(unit: str) -> bool:
    """Whether a user unit is the layer's own (`clacoto-*`, `claude-*` services)."""
    return str(unit or '').startswith(EVENTS_LAYER_UNIT_PREFIXES)


def _events_oom_cause(unit: str) -> dict:
    """Who caused an OOM kill, in words: the layer's test run, the layer's deliberate probe
    (info, no alarm), or the unit that ran — its name. Returns `{who, level, project}`."""
    unit = str(unit or '')
    if unit.startswith('clacoto-tests-'):
        return {'who': 'a test run', 'level': 'bad', 'project': TOOL_STATS_LAYER_BUCKET}
    if unit.startswith('clacoto-probe-'):
        return {'who': 'a deliberate probe', 'level': 'info', 'project': TOOL_STATS_LAYER_BUCKET}
    if re.fullmatch(r'run-\S+\.scope', unit):   # `systemd-run` names each run anew; the detail keeps the name
        return {'who': 'a command with a limit', 'level': 'bad', 'project': TOOL_STATS_OTHER_BUCKET}
    if unit:
        return {'who': unit, 'level': 'bad', 'project':
                TOOL_STATS_LAYER_BUCKET if _events_unit_is_layer(unit) else TOOL_STATS_OTHER_BUCKET}
    return {'who': 'the machine', 'level': 'bad', 'project': TOOL_STATS_HOST_BUCKET}


def _events_disk_line(message: str) -> dict | None:
    """The disk fact of a kernel line: no space left, or a filesystem error; None otherwise."""
    if 'No space left on device' in message:
        device = ''
        match = _EVENTS_FS_ERROR.search(message)
        if match:
            device = match.group(2)
        return {'device': device, 'what': 'no space left'}
    match = _EVENTS_FS_ERROR.search(message)
    if match and 'error' in message.lower():
        return {'device': match.group(2), 'what': 'filesystem error'}
    return None


def _events_journal_record(event: dict) -> dict | None:
    """One journal row as an events record; None when its kind says nothing the page keeps."""
    kind = str(event.get('kind') or '')
    payload = event.get('payload') or {}
    t = float(event.get('t') or 0)
    if not t:
        return None
    if kind == 'tests.home_write':
        return _events_record(t, 'Tests', 'bad', _events_repo(payload, event),
                              f"tests wrote into the real home: {payload.get('count') or 0} "
                              f"writes", _events_home_write_detail(payload))
    if kind == 'deploy.release':
        return _events_release_record(event, payload, t)
    if kind == 'setting.set':
        key = str(payload.get('key') or '')
        if not key:                          # an old row cut to its size alone: nothing to tell
            return None
        return _events_record(t, 'Settings', 'info', _events_project('', event),
                              f'setting {key} changed', '')
    if kind in ('machine.oom', 'machine.service', 'machine.disk'):
        return _events_machine_record(event)
    return None


def _events_release_record(event: dict, payload: dict, t: float) -> dict | None:
    """One `deploy.release` row: release done (info), switch (info), rollback (bad)."""
    action = str(payload.get('action') or '')
    if action == 'release':
        title = f"release {payload.get('package') or ''} {payload.get('version_to') or ''} done"
        detail = (f"{payload.get('version_from') or ''} -> "
                  f"{payload.get('version_to') or ''}: {payload.get('result') or ''}")
        return _events_record(t, 'Releases', 'info', _events_repo(payload, event), title, detail)
    if action == 'switch':
        title = f"switch to {payload.get('package') or ''} {payload.get('version_to') or ''}"
        detail = (f"{payload.get('version_from') or ''} -> "
                  f"{payload.get('version_to') or ''}: {payload.get('result') or ''}")
        return _events_record(t, 'Releases', 'info', _events_repo(payload, event), title, detail)
    if action == 'rollback':
        title = f"rollback to {payload.get('package') or ''} {payload.get('version_to') or ''}"
        detail = (f"{payload.get('version_from') or ''} -> "
                  f"{payload.get('version_to') or ''}: {payload.get('result') or ''}")
        return _events_record(t, 'Releases', 'bad', _events_repo(payload, event), title, detail)
    return None


def _events_machine_record(event: dict) -> dict | None:
    """One machine event (from `journalctl`) as an events record; None for an unknown kind."""
    kind = str(event.get('kind') or '')
    payload = event.get('payload') or {}
    t = float(event.get('t') or 0)
    if not t:
        return None
    project = _events_repo(payload, event)
    if kind == 'machine.oom':
        cause = _events_oom_cause(payload.get('unit'))
        name = str(payload.get('name') or '')
        if str(payload.get('limit') or '') == 'group':
            title = f"{name} was killed: {cause['who']} reached the memory limit"
        else:
            title = f"{name} was killed: the machine ran out of memory"
            if cause['who'] != 'the machine':
                title += f" during {cause['who']}"
        detail = f"pid {payload.get('pid')}" if payload.get('pid') else ''
        if payload.get('unit'):
            detail = f"{detail}, unit {payload.get('unit')}" if detail else \
                f"unit {payload.get('unit')}"
        return _events_record(t, 'Memory', cause['level'],
                              str(payload.get('repo') or '') or str(event.get('project') or '')
                              or cause['project'], title, detail)
    if kind == 'machine.service':
        unit = str(payload.get('unit') or '')
        if str(payload.get('state') or '') == 'failed':
            return _events_record(t, 'Services', 'bad', project, f'{unit} failed', '')
        return _events_record(t, 'Services', 'info', project,
                              f'{unit}: restart scheduled', '')
    if kind == 'machine.disk':
        if payload.get('what'):
            title = ('the disk ran out of space'
                     if payload.get('what') == 'no space left'
                     else 'the disk reported a filesystem error')
            return _events_record(t, 'Disk', 'warn', project, title,
                                  str(payload.get('device') or ''))
        return _events_record(t, 'Disk', 'warn', project,
                              'the disk ran below its warning line',
                              f"free {payload.get('free_gb') or 0} GB, "
                              f"need {payload.get('need_gb') or 0} GB")
    return None


def _events_record(t: float, area: str, level: str, project: str, title: str,
                   detail: str) -> dict:
    """One events record: the bucket dimensions plus the item's title and detail."""
    return {'t': t, 'area': area, 'level': level, 'project': project or TOOL_STATS_HOST_BUCKET,
            'title': title, 'detail': detail}


def _events_home_write_detail(payload: dict) -> str:
    """The first paths a home-write row names, `~`-relative; '' when the row names none."""
    paths = [str(one) for one in (payload.get('paths') or []) if str(one)]
    return 'paths: ' + ', '.join(paths) if paths else ''


def _events_repo(payload: dict, event: dict) -> str:
    """The project of a journal row: its payload repo, else the envelope project, else the
    cwd bucket, else the host bucket."""
    repo = str(payload.get('repo') or '')
    if repo:
        return repo
    project = str(event.get('project') or '')
    if project:
        return project
    return _events_project('', event)


def _events_project(cwd: str, event: dict) -> str:
    """The project bucket of a journal row without a payload repo: its cwd bucket, else the
    host bucket (a setting changed on the machine, not in a project)."""
    project = _tool_stats_project_for_cwd(str(event.get('cwd') or cwd or ''))
    return project or TOOL_STATS_HOST_BUCKET


def _events_bucket(rec: dict, data: dict, _key) -> None:
    """One record into its day×project bucket: totals by area and by level."""
    bucket = data.setdefault(_key(rec['t']), {}).setdefault(rec['project'], {})
    bucket['events'] = bucket.get('events', 0) + 1
    bucket[f"events_{rec['level']}"] = bucket.get(f"events_{rec['level']}", 0) + 1
    bucket[f"area_{rec['area']}"] = bucket.get(f"area_{rec['area']}", 0) + 1


def _events_item(rec: dict, items: dict) -> None:
    """One record into `items.events`, keyed by its content so the hour pass re-uses the key."""
    key = f"{rec['t']:.6f}|{rec['area']}|{rec['level']}|{rec['title']}|{rec['detail']}"
    items.setdefault('events', {})[key] = {
        't': rec['t'],
        'at': datetime.fromtimestamp(rec['t']).strftime('%Y-%m-%dT%H:%M'),
        'area': rec['area'], 'level': rec['level'], 'project': rec['project'],
        'title': rec['title'], 'detail': rec['detail']}


def _events_cap_items(items: dict) -> None:
    """`items.events` keeps at most `EVENTS_ITEMS_CAP` rows, newest first."""
    rows = items.get('events')
    if rows and len(rows) > EVENTS_ITEMS_CAP:
        kept = dict(sorted(rows.items(), key=lambda pair: pair[1]['t'], reverse=True)
                    [:EVENTS_ITEMS_CAP])
        items['events'] = kept
