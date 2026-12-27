"""The event note form and its one Python entry: fields checked once, cleaned, then stored or sent.

Search: add an event note, write one event to the journal, declare an event for the Events page,
check an event's area level title and detail.

Documentation: event

The Python way is `event_note(area, level, title, detail='', project='', t=None, source='')`.
It checks the contract fields, removes control characters from text, makes the title and area
one line, then writes one `event.note` through `clacoto_journal_append(..., live=True)`. It never
throws: a refused event answers `{"ok": False, "error": <reason>}`, and the reason names the
field that failed. HTML in a title or detail stays literal text; the journal's own secret scrub
runs after this module and remains in force. Every note carries an `id`; the same id lands
once.

The terminal way calls the same function:

    cct event_.event_note --area Files --level warn --title "..." \\
        [--detail ... --project ... --source ... --t EPOCH --token-file FILE]
"""
import argparse
import json
import math
import sys
import time
import unicodedata
import uuid

# The contract the Events page accepts. The same constants are used by the HTTP door.
EVENT_NOTE_LEVELS = ('info', 'warn', 'bad')
EVENT_NOTE_AREA_CHARS = 40
EVENT_NOTE_TITLE_CHARS = 200
EVENT_NOTE_DETAIL_CHARS = 2000
EVENT_NOTE_FUTURE_S = 5 * 60
EVENT_NOTE_ID_CHARS = 80
EVENT_NOTE_FIELDS = ('area', 'level', 'title', 'detail', 'project', 't', 'source', 'id')


class _EventNoteError(ValueError):
    """A private field error: helpers raise it, `event_note_check` turns it into a reason."""


def event_note(area, level, title, detail='', project='', t=None, source='', id=None,
               token_file='') -> dict:
    """Add one event note; never throws, answers `{ok, error}` with the reason when refused.

    Search: add an event note, write one event note, report an event to the Events page,
    validate event note fields.

    Args:
        area: the short area label, 1-40 characters, one line (for example `Files`).
        level: `info`, `warn` or `bad`.
        title: the one-line title, 1-200 characters; HTML is kept as plain text.
        detail: optional text, at most 2000 characters.
        project: optional project or repository name.
        t: optional Unix seconds; empty means now, and more than five minutes in the future
            is refused.
        source: who says it; the caller names it in Python and at the terminal, and the HTTP
            door fills in the token name.
        id: optional event id (up to 80 characters); empty means a fresh one.
        token_file: the caller's token file, used when the call goes through the API.

    Returns:
        dict: `{"ok": True, "error": ""}` when written, otherwise `{"ok": False, "error": text}`.
    """
    try:
        payload, error = event_note_check(area, level, title, detail, project, t, source, id=id)
        if error:
            return {'ok': False, 'error': error}
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        ok = clacoto_journal_append(
            'event.note',
            {'area': payload['area'], 'level': payload['level'], 'title': payload['title'],
             'detail': payload['detail'], 'project': payload['project'], 't': payload['t'],
             'source': payload['source'], 'id': payload['id']},
            project=payload['project'], ts=payload['t'], live=True)
        if not ok:
            return {'ok': False, 'error': 'event was not written'}
        return {'ok': True, 'error': ''}
    except Exception:                    # noqa: BLE001 — a refused event must not break the caller
        return {'ok': False, 'error': 'event was not written'}


def event_note_check(area, level, title, detail='', project='', t=None, source='', now=None,
                     id=None):
    """Validate and clean one event's fields; return `(payload, error)` with an empty error on success.

    Search: validate event note fields, clean event text, check event time area title detail,
    prepare an event note payload.

    The payload carries exactly the contract fields; control characters are removed and the
    title and area are folded to one line. `now` is for the HTTP door's deterministic time
    check; empty means the current clock. `id` empty means a fresh hex id.
    """
    try:
        return ({'area': _event_note_required_text(area, 'area', EVENT_NOTE_AREA_CHARS,
                                                   one_line=True),
                 'level': _event_note_level(level),
                 'title': _event_note_required_text(title, 'title', EVENT_NOTE_TITLE_CHARS,
                                                    one_line=True),
                 'detail': _event_note_optional_text(detail, 'detail', EVENT_NOTE_DETAIL_CHARS),
                 'project': _event_note_optional_text(project, 'project', None, one_line=True),
                 't': _event_note_time(t, now),
                 'source': _event_note_optional_text(source, 'source', None, one_line=True),
                 'id': _event_note_id(id)}, '')
    except _EventNoteError as bad:
        return {}, str(bad)
    except Exception:                    # noqa: BLE001 — validation answers a reason, never raises
        return {}, 'event fields could not be checked'


def _event_note_level(value):
    """The level, or a private error naming it when it is not `info`, `warn` or `bad`."""
    if not isinstance(value, str) or value not in EVENT_NOTE_LEVELS:
        raise _EventNoteError(f"level must be one of {', '.join(EVENT_NOTE_LEVELS)}")
    return value


def _event_note_required_text(value, field, limit, *, one_line):
    """Required text within its character limit; a bad value raises the private error."""
    if not isinstance(value, str):
        raise _EventNoteError(f'{field} must be text')
    text = _event_note_text(value, one_line=one_line)
    if not text:
        raise _EventNoteError(f'{field} is required')
    if len(text) > limit:
        raise _EventNoteError(f'{field} must be at most {limit} characters')
    return text


def _event_note_optional_text(value, field, limit, *, one_line=False):
    """Optional text: empty is empty; the limit is checked when one is given."""
    if not isinstance(value, str):
        raise _EventNoteError(f'{field} must be text')
    text = _event_note_text(value, one_line=one_line)
    if limit is not None and len(text) > limit:
        raise _EventNoteError(f'{field} must be at most {limit} characters')
    return text


def _event_note_id(value):
    """An event id: optional text up to 80 characters one line; empty means a fresh hex id."""
    if value is None or value == '':
        return uuid.uuid4().hex
    text = _event_note_required_text(value, 'id', EVENT_NOTE_ID_CHARS, one_line=True)
    return text


def _event_note_text(value, *, one_line=False):
    """Remove control characters; line breaks become spaces; one-line fields fold whitespace."""
    out = []
    for char in value:
        code = ord(char)
        if char == '\r':
            continue
        if char in ('\n', '\t', '\v', '\f') or char in ('\u2028', '\u2029'):
            out.append(' ')
        elif code < 32 or code == 127 or 0x80 <= code <= 0x9f \
                or unicodedata.category(char) in ('Cc', 'Cf'):
            continue
        else:
            out.append(char)
    text = ''.join(out)
    return ' '.join(text.split()) if one_line else text


def _event_note_time(value, now):
    """Unix seconds: empty means now, a non-finite value is refused and more than five minutes ahead is refused."""
    try:
        current = time.time() if now is None else float(now)
    except (TypeError, ValueError):
        current = time.time()
    try:
        stamp = current if value is None else float(value)
    except (TypeError, ValueError):
        raise _EventNoteError('t must be a number of unix seconds') from None
    if isinstance(value, bool) or not math.isfinite(stamp):
        raise _EventNoteError('t must be a finite number of unix seconds')
    if stamp > current + EVENT_NOTE_FUTURE_S:
        raise _EventNoteError('t must not be more than 5 minutes in the future')
    return stamp


def _main(argv: list) -> int:
    """CLI: add one event note from the terminal through the same `event_note` function."""
    ap = argparse.ArgumentParser(prog='event_note', description=__doc__)
    ap.add_argument('--area', required=True, help='short area label, 1-40 characters')
    ap.add_argument('--level', required=True, help='info, warn or bad')
    ap.add_argument('--title', required=True, help='one-line title, 1-200 characters')
    ap.add_argument('--detail', default='', help='optional detail text, up to 2000 characters')
    ap.add_argument('--project', default='', help='optional project or repository name')
    ap.add_argument('--source', default='', help='who says it')
    ap.add_argument('--t', type=float, default=None, help='Unix seconds when it happened')
    ap.add_argument('--token-file', default='', help='file holding the caller token')
    ns = ap.parse_args(argv)
    result = event_note(ns.area, ns.level, ns.title, detail=ns.detail, project=ns.project,
                        t=ns.t, source=ns.source, token_file=ns.token_file)
    if result['ok']:
        print(json.dumps(result, ensure_ascii=False))
        return 0
    print(result['error'], file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
