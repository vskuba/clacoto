"""Answer an open alert of the Events page: list the open bad/warn rows, then close one.

Search: list open alerts, answer an event alert, close a bad event, event answer command,
open warnings list, answer an alert with a note.
Documentation: event

CLI:

    cct event_.event_answer [--days N] [--json]
    cct event_.event_answer --done <id> --note "what was done"

The list is one line per subject, newest first: the short id (the first eight hex digits of
the subject's SHA-256), level, area, project, title, how many times the alert came and its
last time. Answering writes one `event.note` through `event_note` — API first, outbox when
the service is away — with `closes=true` and `answered=true` and the note as its detail, so
the page marks the row `fixed_by='answer'`. The rows come from `event_page_collect` only:
no second copy of the page rules.
"""
import argparse
import hashlib
import json
import sys
import time
from datetime import datetime


def event_answer_short_id(subject) -> str:
    """The short id of a subject: the first eight hex digits of its SHA-256.

    Search: short id of an event subject, alert id from subject, hash an event subject.
    """
    return hashlib.sha256(str(subject or '').encode('utf-8')).hexdigest()[:8]


def event_answer_open(journal=None, *, days=30, now=None, journal_path='',
                     closings=None) -> list:
    """The open alerts and warnings of the last `days` days, newest first, one row per subject.

    Search: open alerts list, open warnings, unanswered events, list bad warn rows.

    A row is open when a bad/warn row of its subject has no closing event at or after it.
    Each answer carries `id`, `subject`, `level`, `area`, `project`, `title`, `times`
    (how many open rows of the subject), `first` and `last` (epoch seconds of the oldest
    and newest open row). `journal` omitted — read the real journal (`days` window for the
    shown rows, all `event.note` rows for the closings, as the Events section does).
    """
    shown, closing_rows = _event_answer_load(journal, days, now, journal_path, closings)
    data, items = {}, {}
    from clacoto.event_.event_page import event_page_collect
    event_page_collect(shown, data, items, closings=closing_rows)
    return _event_answer_group(items)


def event_answer_mark_done(short_id, note, *, journal=None, days=30, now=None,
                           journal_path='', writer=None) -> dict:
    """Answer one open alert by its short id, writing the note through `event_note`.

    Search: answer an alert by id, mark an alert done, close an event with a note.

    Args:
        short_id: the short id from `event_answer_open`.
        note: what was done; required and not blank.
        writer: the note writer (default `event_note`); a callable taking
            `(area, level, title, detail=, project=, subject=, closes=, answered=)`.

    Returns:
        dict: `{ok, error, id, subject}`; `subject` is '' when the id is unknown.
    """
    if not isinstance(note, str) or not note.strip():
        return {'ok': False, 'error': 'note is required', 'id': str(short_id or ''),
                'subject': ''}
    shown, closing_rows = _event_answer_load(journal, days, now, journal_path, None)
    data, items = {}, {}
    from clacoto.event_.event_page import event_page_collect
    event_page_collect(shown, data, items, closings=closing_rows)
    rows = [row for row in items.get('events', {}).values()
            if row.get('level') in ('bad', 'warn') and row.get('subject')]
    rows.sort(key=lambda row: row['t'], reverse=True)
    for row in rows:
        if event_answer_short_id(row['subject']) != str(short_id or ''):
            continue
        if 'fixed_at' in row:
            if row.get('fixed_by') == 'answer':
                return {'ok': False, 'error': 'already answered', 'id': str(short_id),
                        'subject': row['subject']}
            continue
        return _event_answer_write(row, note.strip(), writer)
    return {'ok': False,
            'error': f'unknown id {short_id}; run `cct event_.event_answer` to list open alerts',
            'id': str(short_id or ''), 'subject': ''}


def event_answer_format(rows: list) -> str:
    """The open list as text, one line per subject, newest first; '' when none is open.

    Search: format open alerts list, print open warnings text, alert line format.
    """
    lines = []
    for row in rows:
        lines.append(
            f"{row['id']}  {row['level']}  {row['area']}  {row['project']}  "
            f"{row['title']}  — {row['times']} time(s), first "
            f"{_event_answer_time(row['first'])}, last {_event_answer_time(row['last'])}")
    return '\n'.join(lines)


def _event_answer_load(journal, days, now, journal_path, closings):
    """(shown rows, closing rows) for `days` days, from `journal` or the real journal."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 30
    if days <= 0:
        days = 30
    current = time.time() if now is None else float(now)
    if journal is not None:
        shown = [row for row in journal
                 if isinstance(row, dict) and float(row.get('t') or 0) >= current - days * 86400]
        return shown, list(journal if closings is None else closings)
    from clacoto.clacoto.clacoto_journal import clacoto_journal_load
    shown = clacoto_journal_load(path=journal_path, days=days)
    closing_rows = clacoto_journal_load(path=journal_path, kind='event.note') \
        if closings is None else list(closings)
    return shown, closing_rows


def _event_answer_group(items: dict) -> list:
    """`items.events` bad/warn rows without `fixed_at`, grouped by subject, newest first."""
    rows = [row for row in items.get('events', {}).values()
            if row.get('level') in ('bad', 'warn') and 'fixed_at' not in row
            and row.get('subject')]
    rows.sort(key=lambda row: row['t'], reverse=True)
    grouped = {}
    order = []
    for row in rows:
        subject = row['subject']
        entry = grouped.get(subject)
        if entry is None:
            entry = {'id': event_answer_short_id(subject), 'subject': subject,
                     'level': row['level'], 'area': row['area'], 'project': row['project'],
                     'title': row['title'], 'times': 0, 'first': row['t'],
                     'last': row['t']}
            grouped[subject] = entry
            order.append(entry)
        entry['times'] += 1
        entry['first'] = min(entry['first'], row['t'])
        entry['last'] = max(entry['last'], row['t'])
    return order


def _event_answer_write(row: dict, note: str, writer) -> dict:
    """One answering event.note for an open row through `event_note` (or `writer`)."""
    if writer is None:
        from clacoto.event_.event_note import event_note
        writer = event_note
    try:
        result = writer(row['area'], 'info', 'alert answered', detail=note,
                        project=row['project'], subject=row['subject'],
                        closes=True, answered=True)
    except Exception:                    # noqa: BLE001 — a writer failure is an answer, not a crash
        return {'ok': False, 'error': 'event was not written', 'id': row.get('id', ''),
                'subject': row['subject']}
    ok = bool(isinstance(result, dict) and result.get('ok'))
    return {'ok': ok, 'error': '' if ok else str((result or {}).get('error') or 'event was not written'),
            'id': event_answer_short_id(row['subject']), 'subject': row['subject']}


def _event_answer_time(stamp) -> str:
    """Epoch seconds as local `YYYY-MM-DD HH:MM` for the list text."""
    try:
        return datetime.fromtimestamp(float(stamp)).strftime('%Y-%m-%d %H:%M')
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def _main(argv: list) -> int:
    """CLI: list the open alerts, or answer one by short id with a note."""
    ap = argparse.ArgumentParser(prog='event_answer', description=__doc__)
    ap.add_argument('--days', type=int, default=30,
                    help='how many days back to list open alerts (default 30)')
    ap.add_argument('--json', action='store_true', help='print the list or answer as JSON')
    ap.add_argument('--done', default='', help='short id of the alert to answer')
    ap.add_argument('--note', default='', help='what was done (required with --done)')
    ap.add_argument('--journal-path', default='',
                    help='journal file to read (default: the real journal)')
    ns = ap.parse_args(argv)
    if ns.done:
        if not ns.note or not ns.note.strip():
            print('note is required', file=sys.stderr)
            return 1
        result = event_answer_mark_done(ns.done, ns.note, days=ns.days,
                                        journal_path=ns.journal_path)
        if ns.json:
            print(json.dumps(result, ensure_ascii=False))
        elif result['ok']:
            print(f"answered {result['id']}")
        else:
            print(result['error'], file=sys.stderr)
        return 0 if result['ok'] else 1
    if ns.note:
        print('--note needs --done', file=sys.stderr)
        return 1
    rows = event_answer_open(days=ns.days, journal_path=ns.journal_path)
    if ns.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    elif rows:
        print(event_answer_format(rows))
    else:
        print('no open alerts')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
