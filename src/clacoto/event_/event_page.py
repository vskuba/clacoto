"""Choose the Events page record of one journal row and collect the section's buckets.

Search: choose events page record, journal kind to events record, collect events section,
events page table of kinds.
Documentation: event

The page's choice is one table: kind -> function(payload, event) -> record. Each record has the
same shape (`t`, `area`, `level`, `project`, `title`, `detail`) and the old kinds keep the exact
records they always had. `event.note` is one row in that table; the Statistics section only
calls `event_page_collect`.
"""
import time
from datetime import datetime

from clacoto.event_.event_machine import event_machine_oom_cause
from clacoto.event_.event_note import EVENT_NOTE_SUBJECT_CHARS
from clacoto.tool_.tool_stats_base import (TOOL_STATS_HOST_BUCKET, _tool_stats_project_for_cwd,
                                           tool_stats_base_day_key)

# The areas the old events page drew (the chart's fixed series); a note may name any area and
# still gets its own `area_<area>` bucket.
EVENT_PAGE_AREAS = ('Tests', 'Memory', 'Disk', 'Services', 'Releases', 'Settings')
EVENT_PAGE_LEVELS = ('bad', 'warn', 'info')
EVENT_PAGE_ITEMS_CAP = 2000


def event_page_collect(journal: list, data: dict, items: dict, bucket_key=None,
                       closings=None) -> None:
    """Fill the Events section's per-day×project buckets and `items.events` from the journal
    rows alone (machine events were written there by the machine read); `data`/`items` are the
    section's own dicts (filled in place).

    Search: collect events section buckets, events by area and level, items events newest first,
    fixed alerts, closed alert events, fixed_at.

    `bucket_key` — an optional epoch→key callable overriding the day bucket (the rolling-24 h
    pass passes `tool_stats_base_hour_key`); default: the local day key. `closings` is the
    all-time event.note rows used to close earlier bad/warn rows: a row gets `fixed_at` when
    its subject has a closing event with `closes=true` at or after it, even when that closing
    row is outside the shown days; empty — scan `journal` itself. A bad/warn row without a
    subject gets the derived one of `event_page_derived_subject`, so the same lookup closes
    it. A closing event written as an answer (`answered=true`) makes no row of its own: it
    only closes. `items.events` holds at most `EVENT_PAGE_ITEMS_CAP` rows, newest first, each
    `{t, at, area, level, project, title, detail}` plus `fixed_at`, `fixed_note` and
    `fixed_by` when closed, and `subject` for a bad/warn row. The hour pass re-runs this on
    the recent rows, so a row's key is its content: the same event stands as one item in both
    passes.
    """
    _key = bucket_key or tool_stats_base_day_key
    closings_by_subject = _event_page_closings(journal if closings is None else closings)
    records = []
    note_records = set()
    for event in journal:
        if event.get('kind') != 'event.note':
            continue
        record = event_page_record(event)
        if record:
            note_records.add((record['t'], record['area'], record['level'], record['project'],
                       record['title'], record['detail']))
            records.append(record)
    for event in journal:
        if event.get('kind') == 'event.note':
            continue
        record = event_page_record(event)
        if record is None:
            continue
        if (
                record['t'], record['area'], record['level'], record['project'],
                record['title'], record['detail']) in note_records:
            continue
        records.append(record)
    kept = []
    for rec in records:
        if rec.get('answered'):
            continue                       # an answer closes only; it is not news of its own
        if rec.get('level') in ('bad', 'warn'):
            subject = rec.get('subject') or event_page_derived_subject(
                rec.get('area'), rec.get('project'), rec.get('title'))
            if subject:
                rec['subject'] = subject
                candidates = [(t, detail, by) for t, detail, by
                              in closings_by_subject.get(subject, []) if t >= rec['t']]
                if candidates:
                    fixed_t, fixed_detail, fixed_by = min(candidates, key=lambda one: one[0])
                    rec['fixed_at'] = fixed_t
                    rec['fixed_note'] = fixed_detail
                    rec['fixed_by'] = fixed_by
        kept.append(rec)
    records = kept
    records.sort(key=lambda rec: rec['t'], reverse=True)
    for rec in records:
        _event_page_bucket(rec, data, _key)
        _event_page_item(rec, items)
    _event_page_cap_items(items)


def event_page_note(kind, payload, *, project='', cwd='', t=None):
    """The page record of one core event kind, used before the event goes through the API.

    Search: map core event to note fields, core event as event note, same page look for core events.

    Core writers name their old kind and payload; this applies the same `EVENT_PAGE_RECORDS`
    table the page uses, so a switch, release, setting change, disk warn, machine fact or a
    test home write shows the same area, level, project, title and detail as a note.
    """
    row = {'kind': str(kind or ''), 'payload': payload if isinstance(payload, dict) else {},
           'project': str(project or ''), 'cwd': str(cwd or ''),
           't': time.time() if t is None else float(t)}
    return event_page_record(row)


def event_page_record(event: dict) -> dict | None:
    """One journal row as an Events page record; None when its kind is not shown or has no time.

    Search: choose events page record, one journal row as events record, event.note record.

    The choice is `EVENT_PAGE_RECORDS`: each kind names its function(payload, event) -> record.
    """
    if not isinstance(event, dict):
        return None
    builder = EVENT_PAGE_RECORDS.get(str(event.get('kind') or ''))
    if builder is None:
        return None
    payload = event.get('payload')
    return builder(payload if isinstance(payload, dict) else {}, event)


def event_page_derived_subject(area, project, title) -> str:
    """The subject of a bad/warn row that names none: `row:<area>/<project>/<title>`.

    Search: derived event subject, subject of a row without one, row subject from area
    project title, close a row without a subject.

    The page and the answer command both build it here, so a closing event written for a
    derived subject answers exactly the rows that produced it. The result fits
    `EVENT_NOTE_SUBJECT_CHARS` (the note and API limit), cut from the end — the title —
    so the area and project that identify the row stay intact.
    """
    area = str(area or '')
    title = str(title or '')
    if not area or not title:
        return ''
    project = str(project or TOOL_STATS_HOST_BUCKET)
    return f'row:{area}/{project}/{title}'[:EVENT_NOTE_SUBJECT_CHARS]


# ── the one table: kind -> function(payload, event) -> record ────────────────────────────────

# Lambdas keep the table above the private row builders (public constants stand before private
# functions) and still hand each row builder the payload and the whole event at call time.
EVENT_PAGE_RECORDS = {
    'tests.home_write': lambda payload, event: _event_page_tests_home_write(payload, event),
    'deploy.release': lambda payload, event: _event_page_deploy_release(payload, event),
    'setting.set': lambda payload, event: _event_page_setting_set(payload, event),
    'machine.oom': lambda payload, event: _event_page_machine_oom(payload, event),
    'machine.service': lambda payload, event: _event_page_machine_service(payload, event),
    'machine.disk': lambda payload, event: _event_page_machine_disk(payload, event),
    'event.note': lambda payload, event: _event_page_note(payload, event),
}


def _event_page_closings(rows: list) -> dict:
    """subject -> [(time, detail, by)] of event.note rows with `closes=true`.

    `by` is 'answer' when the closing event was written as an answer (`answered=true`)
    and 'auto' for an ordinary closing event of a job that works again.
    """
    out = {}
    for event in rows:
        if not isinstance(event, dict) or event.get('kind') != 'event.note':
            continue
        payload = event.get('payload')
        if not isinstance(payload, dict) or payload.get('closes') is not True:
            continue
        subject = str(payload.get('subject') or '')
        if not subject:
            continue
        record = event_page_record(event)
        if record is None:
            continue
        out.setdefault(subject, []).append(
            (record['t'], str(record.get('detail') or ''),
             'answer' if record.get('answered') else 'auto'))
    return out


def _event_page_tests_home_write(payload: dict, event: dict) -> dict | None:
    """`tests.home_write`: tests wrote into the real home — always bad, area Tests."""
    t = _event_page_time(event)
    if not t:
        return None
    return _event_page_record(t, 'Tests', 'bad', _event_page_repo(payload, event),
                              f"tests wrote into the real home: {payload.get('count') or 0} "
                              f"writes", _event_page_home_write_detail(payload))


def _event_page_release_name(payload: dict) -> str:
    """The released package name: the project name, not the internal core/tools label."""
    package = str(payload.get('package') or '')
    repo = str(payload.get('repo') or '')
    if package == 'core' and repo:
        return repo
    if package == 'tools' and repo and not repo.endswith('-tools'):
        return f'{repo}-tools'
    return package or repo

def _event_page_deploy_release(payload: dict, event: dict) -> dict | None:
    """`deploy.release`: release done (info), switch (info), rollback (bad), area Releases.

    A switch that kept the same version changed nothing and is not a page event; its
    journal row stays for the statistics readers.
    """
    t = _event_page_time(event)
    if not t:
        return None
    action = str(payload.get('action') or '')
    version_from = str(payload.get('version_from') or '')
    version_to = str(payload.get('version_to') or '')
    if action == 'release':
        title = f"release {_event_page_release_name(payload)} {version_to} done"
        detail = (f"{payload.get('version_from') or ''} -> "
                  f"{payload.get('version_to') or ''}: {payload.get('result') or ''}")
        return _event_page_record(t, 'Releases', 'info', _event_page_repo(payload, event),
                                  title, detail)
    if action == 'switch':
        if version_from == version_to:
            return None
        title = f"switch to {payload.get('package') or ''} {version_to}"
        detail = (f"{payload.get('version_from') or ''} -> "
                  f"{payload.get('version_to') or ''}: {payload.get('result') or ''}")
        return _event_page_record(t, 'Releases', 'info', _event_page_repo(payload, event),
                                  title, detail)
    if action == 'rollback':
        title = f"rollback to {payload.get('package') or ''} {payload.get('version_to') or ''}"
        detail = (f"{payload.get('version_from') or ''} -> "
                  f"{payload.get('version_to') or ''}: {payload.get('result') or ''}")
        return _event_page_record(t, 'Releases', 'bad', _event_page_repo(payload, event),
                                  title, detail)
    return None


def _event_page_setting_set(payload: dict, event: dict) -> dict | None:
    """`setting.set`: one setting changed — info, area Settings; a row cut to its size alone is skipped."""
    t = _event_page_time(event)
    if not t:
        return None
    key = str(payload.get('key') or '')
    if not key:                          # an old row cut to its size alone: nothing to tell
        return None
    return _event_page_record(t, 'Settings', 'info', _event_page_project('', event),
                              f'setting {key} changed', '')


def _event_page_machine_oom(payload: dict, event: dict) -> dict | None:
    """`machine.oom`: one OOM kill, area Memory, level and project from its cause."""
    t = _event_page_time(event)
    if not t:
        return None
    cause = event_machine_oom_cause(payload.get('unit'))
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
    project = (str(payload.get('repo') or '') or str(event.get('project') or '')
               or cause['project'])
    return _event_page_record(t, 'Memory', cause['level'], project, title, detail)


def _event_page_machine_service(payload: dict, event: dict) -> dict | None:
    """`machine.service`: a unit failed (bad) or its restart was scheduled (info), area Services."""
    t = _event_page_time(event)
    if not t:
        return None
    project = _event_page_repo(payload, event)
    unit = str(payload.get('unit') or '')
    if str(payload.get('state') or '') == 'failed':
        return _event_page_record(t, 'Services', 'bad', project, f'{unit} failed', '')
    return _event_page_record(t, 'Services', 'info', project,
                              f'{unit}: restart scheduled', '')


def _event_page_machine_disk(payload: dict, event: dict) -> dict | None:
    """`machine.disk`: the disk ran out of space or below its warning line, area Disk, warn."""
    t = _event_page_time(event)
    if not t:
        return None
    project = _event_page_repo(payload, event)
    if payload.get('what'):
        title = ('the disk ran out of space'
                 if payload.get('what') == 'no space left'
                 else 'the disk reported a filesystem error')
        return _event_page_record(t, 'Disk', 'warn', project, title,
                                  str(payload.get('device') or ''))
    return _event_page_record(t, 'Disk', 'warn', project,
                              'the disk ran below its warning line',
                              f"free {payload.get('free_gb') or 0} GB, "
                              f"need {payload.get('need_gb') or 0} GB")


def _event_page_note(payload: dict, event: dict) -> dict | None:
    """`event.note`: one note from an add-on, service or script, its fields taken as declared."""
    t = _event_page_time(event)
    if not t:
        return None
    area = str(payload.get('area') or '')
    title = str(payload.get('title') or '')
    level = str(payload.get('level') or '')
    if not area or not title or level not in EVENT_PAGE_LEVELS:
        return None
    project = str(payload.get('project') or '')
    if not project:
        project = str(event.get('project') or '') or _event_page_project('', event)
    record = _event_page_record(t, area, level, project, title,
                                str(payload.get('detail') or ''))
    subject = str(payload.get('subject') or '')
    if subject:
        record['subject'] = subject
    if payload.get('closes') is True:
        record['closes'] = True
    if payload.get('answered') is True:
        record['answered'] = True
    return record



def _event_page_time(event: dict) -> float:
    """The row's epoch seconds, 0 when absent (no time means nothing to place on the page)."""
    try:
        return float(event.get('t') or 0)
    except (TypeError, ValueError):
        return 0.0


def _event_page_record(t: float, area: str, level: str, project: str, title: str,
                       detail: str) -> dict:
    """One events record: the bucket dimensions plus the item's title and detail."""
    return {'t': t, 'area': area, 'level': level, 'project': project or TOOL_STATS_HOST_BUCKET,
            'title': title, 'detail': detail}


def _event_page_home_write_detail(payload: dict) -> str:
    """The first paths a home-write row names, `~`-relative; '' when the row names none."""
    paths = [str(one) for one in (payload.get('paths') or []) if str(one)]
    return 'paths: ' + ', '.join(paths) if paths else ''


def _event_page_repo(payload: dict, event: dict) -> str:
    """The project of a journal row: its payload repo, else the envelope project, else the
    cwd bucket, else the host bucket."""
    repo = str(payload.get('repo') or '')
    if repo:
        return repo
    project = str(event.get('project') or '')
    if project:
        return project
    return _event_page_project('', event)


def _event_page_project(cwd: str, event: dict) -> str:
    """The project bucket of a journal row without a payload repo: its cwd bucket, else the
    host bucket (a setting changed on the machine, not in a project)."""
    project = _tool_stats_project_for_cwd(str(event.get('cwd') or cwd or ''))
    return project or TOOL_STATS_HOST_BUCKET


def _event_page_bucket(rec: dict, data: dict, _key) -> None:
    """One record into its day×project bucket: totals by area and by level."""
    bucket = data.setdefault(_key(rec['t']), {}).setdefault(rec['project'], {})
    bucket['events'] = bucket.get('events', 0) + 1
    bucket[f"events_{rec['level']}"] = bucket.get(f"events_{rec['level']}", 0) + 1
    bucket[f"area_{rec['area']}"] = bucket.get(f"area_{rec['area']}", 0) + 1


def _event_page_item(rec: dict, items: dict) -> None:
    """One record into `items.events`, keyed by its content so the hour pass re-uses the key."""
    key = f"{rec['t']:.6f}|{rec['area']}|{rec['level']}|{rec['title']}|{rec['detail']}"
    row = {
        't': rec['t'],
        'at': datetime.fromtimestamp(rec['t']).strftime('%Y-%m-%dT%H:%M'),
        'area': rec['area'], 'level': rec['level'], 'project': rec['project'],
        'title': rec['title'], 'detail': rec['detail']}
    if rec.get('subject'):
        row['subject'] = rec['subject']
    if rec.get('fixed_at'):
        row['fixed_at'] = rec['fixed_at']
        row['fixed_note'] = str(rec.get('fixed_note') or '')
        row['fixed_by'] = rec.get('fixed_by') or 'auto'
    items.setdefault('events', {})[key] = row


def _event_page_cap_items(items: dict) -> None:
    """`items.events` keeps at most `EVENT_PAGE_ITEMS_CAP` rows, newest first."""
    rows = items.get('events')
    if rows and len(rows) > EVENT_PAGE_ITEMS_CAP:
        kept = dict(sorted(rows.items(), key=lambda pair: pair[1]['t'], reverse=True)
                    [:EVENT_PAGE_ITEMS_CAP])
        items['events'] = kept
