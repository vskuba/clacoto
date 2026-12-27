"""Core events go to the API through the same event note client and the same page table.

Search: core event through API, write release setting disk machine event as note,
core event note helper.

Documentation: event

Every core event that appears on the Events page (release, switch, rollback, setting change,
tests wrote home, out of memory, failed service, disk) is first mapped by `event_page_note` to
the page record it always had, then sent through `event_note` with the caller's token. The
page reads `event.note` for these new rows and still reads the old kinds.
"""
from clacoto.event_.event_note import event_note
from clacoto.event_.event_page import event_page_note


def event_core_note(kind, payload, *, project='', cwd='', t=None, id=None) -> dict:
    """Write one core page event through the API as an `event.note`; never throws.

    Search: write core event through API, send core event note, release event note.

    Args:
        kind: the old journal kind whose page mapping applies (e.g. `deploy.release`).
        payload: the old payload dict the mapping reads.
        project: envelope project when the payload names none.
        cwd: working folder for the project bucket and the old display.
        t: event time; empty — now.
        id: optional event id for dedupe/replay.

    Returns:
        dict: `{ok, error}` from `event_note`; a kind the page does not show is skipped as ok.
    """
    record = event_page_note(kind, payload, project=project, cwd=cwd, t=t)
    if record is None:
        return {'ok': True, 'error': '', 'skipped': True}
    return event_note(record['area'], record['level'], record['title'],
                      detail=record['detail'], project=record['project'], t=record['t'],
                      id=id)
