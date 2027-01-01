"""The API's one writer of event notes: validate, dedupe by id and append one journal row.

Search: write an event note from the service, store event note with id, dedupe event notes by id.

Documentation: event

This module is the sink behind `POST /api/events`; `event_note` is the client that calls the
API. The sink never reads a token: the caller passes the token owner's name as `source`.
Every note has an `id`; an id already present in the journal (old rows without an id are
ignored) is not written again, so an outbox replay or a retried request lands the event once.
"""
import os
import threading
import time
from pathlib import Path

from clacoto.event_.event_note import event_note_check

_EVENT_STORE_LOCK = threading.Lock()
# target path -> (snapshot, ids) of the event.note ids already known in that journal.
_EVENT_STORE_CACHE = {}


def event_store_add(area, level, title, detail='', project='', t=None, source='', id=None,
                    now=None, journal_path='', subject='', closes=False, answered=False) -> dict:
    """Validate and append one event note, skipping an id the journal already holds.

    Search: add an event note to the journal, store note with source and id, dedupe event note.

    Args:
        area, level, title, detail, project, t: the note's contract fields.
        source: the token owner's name (or the core's own name).
        id: the event id; empty means a fresh one.
        now: epoch seconds for the time check; empty — the wall clock.
        journal_path: explicit journal file (tests/service); empty — the journal's own target.
        subject: optional stable subject the event is about.
        closes: whether the event closes the earlier trouble of its subject.
        answered: whether a person answered the subject.

    Returns:
        dict: `{ok, error, id, duplicate}`; `duplicate` true when the id was already stored.
    """
    try:
        payload, error = event_note_check(area, level, title, detail, project, t, source,
                                          now=now, id=id, subject=subject, closes=closes,
                                          answered=answered)
        if error:
            return {'ok': False, 'error': error, 'id': '', 'duplicate': False}
        target = _event_store_target(journal_path)
        if not target:
            return {'ok': False, 'error': 'event was not written', 'id': payload['id'],
                    'duplicate': False}
        with _EVENT_STORE_LOCK:
            ids, snapshot = _event_store_ids(target)
            if payload['id'] in ids:
                return {'ok': True, 'error': '', 'id': payload['id'], 'duplicate': True}
            from clacoto.clacoto.clacoto_journal import clacoto_journal_append
            stored = {'area': payload['area'], 'level': payload['level'],
                      'title': payload['title'], 'detail': payload['detail'],
                      'project': payload['project'], 't': payload['t'],
                      'source': payload['source'], 'id': payload['id']}
            for key in ('subject', 'closes', 'answered'):
                if key in payload:
                    stored[key] = payload[key]
            ok = clacoto_journal_append(
                'event.note', stored,
                project=payload['project'], ts=payload['t'], path=str(target), live=True)
            if not ok:
                return {'ok': False, 'error': 'event was not written', 'id': payload['id'],
                        'duplicate': False}
            ids.add(payload['id'])
            _EVENT_STORE_CACHE[str(target)] = (_event_store_snapshot(target), ids)
            return {'ok': True, 'error': '', 'id': payload['id'], 'duplicate': False}
    except Exception:                    # noqa: BLE001 — the API answers a reason, never raises
        return {'ok': False, 'error': 'event was not written', 'id': '', 'duplicate': False}


def event_store_known_ids(journal_path='') -> set:
    """The event.note ids already in the journal (all segments); empty when unreadable.

    Search: known event note ids, event ids in the journal.
    """
    target = _event_store_target(journal_path)
    if not target:
        return set()
    try:
        with _EVENT_STORE_LOCK:
            return set(_event_store_ids(target)[0])
    except Exception:                    # noqa: BLE001 — a read failure is an empty set
        return set()


def _event_store_target(journal_path: str):
    """The journal file for an explicit path or the live environment target; None under pytest."""
    if journal_path:
        return Path(journal_path)
    override = os.environ.get('CLACOTO_JOURNAL_FILE')
    if override:
        return Path(override)
    folder = os.environ.get('CLACOTO_JOURNAL_DIR')
    under_test = 'PYTEST_CURRENT_TEST' in os.environ
    if not folder and under_test:
        return None
    base = Path(folder) if folder else Path.home() / '.cache' / 'clacoto' / 'journal'
    return base / 'events.jsonl'


def _event_store_snapshot(target: Path):
    """The live segment's `(mtime_ns, size)`, or None when it does not exist yet."""
    try:
        info = target.stat()
        return (info.st_mtime_ns, info.st_size)
    except OSError:
        return None


def _event_store_ids(target: Path):
    """`(ids, snapshot)`: the event.note ids from the journal, cached by the live file snapshot."""
    snapshot = _event_store_snapshot(target)
    cached = _EVENT_STORE_CACHE.get(str(target))
    if cached is not None and cached[0] == snapshot:
        return cached[1], snapshot
    from clacoto.clacoto.clacoto_journal import clacoto_journal_load
    ids = set()
    try:
        for row in clacoto_journal_load(path=str(target), kind='event.note'):
            payload = row.get('payload') or {}
            value = payload.get('id')
            if isinstance(value, str) and value:
                ids.add(value)
    except Exception:                    # noqa: BLE001 — a broken journal reads as no ids
        ids = set()
    _EVENT_STORE_CACHE[str(target)] = (snapshot, ids)
    return ids, snapshot

