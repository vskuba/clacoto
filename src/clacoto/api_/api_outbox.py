"""The API service's outbox drain: take each queued event once, with its original time and id.

Search: drain event outbox, service takes queued events, deliver outbox events.

Documentation: token_api

The thread wakes at once on start and then polls the outbox folder; each valid file goes
through the same `event_store_add` sink as a live `POST /api/events`, with the source the
client resolved and the event's own time. A delivered or already-known id removes the file;
an event whose journal write is not possible stays for the next poll, and the service says so.
"""
import threading
import time

from clacoto.event_.event_outbox import (event_outbox_pending, event_outbox_read,
                                         event_outbox_remove)
from clacoto.event_.event_store import event_store_add

API_OUTBOX_FIELDS = ('area', 'level', 'title', 'detail', 'project', 't', 'id', 'subject',
                     'closes', 'answered')
API_OUTBOX_POLL_S = 0.5


def api_outbox_deliver(folder=None, journal_path='', now=None) -> dict:
    """Deliver every pending outbox file through the event store; answer counts.

    Search: deliver outbox events, drain queued event notes, replay outbox.

    Args:
        folder: explicit outbox folder (tests); empty — `~/.local/state/clacoto/outbox`.
        journal_path: explicit journal file (tests); empty — the journal's own target.
        now: clock used by the event time check; empty — the wall clock.

    Returns:
        dict: `{delivered, failed}`; delivered counts files removed (including a duplicate id).
    """
    delivered = 0
    failed = 0
    for path in event_outbox_pending(folder):
        data = event_outbox_read(path)
        if not data or any(key not in data for key in ('area', 'level', 'title', 'id')):
            failed += 1
            continue
        event_time = data.get('t')
        check_now = now
        if check_now is None:
            try:
                check_now = max(time.time(), float(event_time)) \
                    if isinstance(event_time, (int, float)) and not isinstance(event_time, bool) \
                    else time.time()
            except (TypeError, ValueError):
                check_now = time.time()
        result = event_store_add(
            data.get('area'), data.get('level'), data.get('title'), data.get('detail', ''),
            data.get('project', ''), event_time, source=str(data.get('source') or ''),
            id=data.get('id'), now=check_now, journal_path=journal_path,
            subject=data.get('subject', ''), closes=data.get('closes', False),
            answered=data.get('answered', False))
        if result.get('ok'):
            if event_outbox_remove(path):
                delivered += 1
            else:
                failed += 1
        else:
            failed += 1
    return {'delivered': delivered, 'failed': failed}


def api_outbox_start(context):
    """Start the daemon drain thread for one API context; answers the thread.

    Search: start outbox drain thread, service outbox worker.

    The thread drains immediately (so a service restart with a full outbox catches up at
    once), then waits on the context's stop event for the poll interval.
    """
    stop = context.stop_event

    def drain():
        while not stop.is_set():
            try:
                done = api_outbox_deliver(journal_path=context.journal_path, now=context.clock())
            except Exception as bad:             # noqa: BLE001 — retry next poll and report once
                context.part_failed('outbox', bad)
            else:
                if done['failed']:
                    context.part_failed('outbox', f"{done['failed']} queued events cannot be stored")
                else:
                    context.part_ok('outbox')
            stop.wait(API_OUTBOX_POLL_S)

    thread = threading.Thread(target=drain, name='clacoto-api-outbox', daemon=True)
    thread.start()
    return thread

