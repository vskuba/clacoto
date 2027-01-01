"""The event note form and its one Python entry: fields checked once, cleaned, then stored or sent.

Search: add an event note, write one event to the journal, declare an event for the Events page,
check an event's area level title and detail.

Documentation: event

The Python way is `event_note(area, level, title, detail='', project='', t=None, source='')`.
It checks the contract fields, removes control characters from text, makes the title and area
one line, resolves the caller's token owner, then posts the note to `POST /api/events`. When
the service does not answer in time the note goes into the outbox as a 0600 JSON file and the
service delivers it later. It never throws: a refused event answers `{"ok": False, "error":
<reason>}`, and the reason names the field that failed. HTML in a title or detail stays literal
text; the journal's own secret scrub runs in the service and remains in force. Every note
carries an `id`; the same id lands once. The token never appears in the answer or a log.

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
from pathlib import Path

# The contract the Events page accepts. The same constants are used by the HTTP door.
EVENT_NOTE_LEVELS = ('info', 'warn', 'bad')
EVENT_NOTE_AREA_CHARS = 40
EVENT_NOTE_TITLE_CHARS = 200
EVENT_NOTE_DETAIL_CHARS = 2000
EVENT_NOTE_FUTURE_S = 5 * 60
EVENT_NOTE_ID_CHARS = 80
EVENT_NOTE_SUBJECT_CHARS = 160
EVENT_NOTE_FIELDS = ('area', 'level', 'title', 'detail', 'project', 't', 'source', 'id',
                     'subject', 'closes', 'answered')


def event_note(area, level, title, detail='', project='', t=None, source='', id=None,
               token_file='', token='', timeout=None, now=None, subject='', closes=False,
               answered=False) -> dict:
    """Add one event note through the API; never throws, answers `{ok, error}`.

    Search: add an event note, write one event note, report an event to the Events page,
    validate event note fields, send an event through the API.

    Args:
        area: the short area label, 1-40 characters, one line (for example `Files`).
        level: `info`, `warn` or `bad`.
        title: the one-line title, 1-200 characters; HTML is kept as plain text.
        detail: optional text, at most 2000 characters.
        project: optional project or repository name.
        t: optional Unix seconds; empty means now, and more than five minutes in the future
            is refused.
        source: kept for the form check only; the API fills the source from the token owner.
        id: optional event id (up to 80 characters); empty means a fresh one.
        subject: optional stable one-line fact the event is about (for example
            `job:acme-addon/nightly`); empty means no subject.
        closes: whether this event closes the earlier trouble of its `subject`.
        answered: whether a person answered the subject (not a job that works again).
        token_file: the caller's token file; empty — the core's own token file.
        token: the caller's plaintext token (for Python callers); empty — read a file/env.
        timeout: seconds to wait for the API; None — 0.3.
        now: epoch seconds for the time check; None — the wall clock.

    Returns:
        dict: `{"ok": True, "error": ""}` when accepted (also when queued in the outbox),
        otherwise `{"ok": False, "error": text}`. The token never appears in the answer.
    """
    try:
        current = time.time() if now is None else float(now)
        payload, error = event_note_check(area, level, title, detail, project, t, source,
                                          now=current, id=id, subject=subject, closes=closes,
                                          answered=answered)
        if error:
            return {'ok': False, 'error': error}
        token_text = _event_note_token(token, token_file)
        if not token_text:
            return {'ok': False, 'error': 'a valid token is required'}
        from clacoto.token_.token_filter import token_filter_owner
        owner = token_filter_owner(token_text)
        if not owner:
            return {'ok': False, 'error': 'a valid token is required'}
        body = {key: payload[key] for key in
                ('area', 'level', 'title', 'detail', 'project', 't', 'id')}
        for key in ('subject', 'closes', 'answered'):
            if key in payload:
                body[key] = payload[key]
        wait = EVENT_NOTE_TIMEOUT_S if timeout is None else float(timeout)
        try:
            status, answer = _event_note_post(body, token_text, wait)
        except Exception:                    # noqa: BLE001 — no answer inside the limit: queue it
            return _event_note_queue(body, owner)
        if 200 <= status < 300:
            return {'ok': True, 'error': ''}
        if status >= 500:
            return _event_note_queue(body, owner)
        reason = str((answer or {}).get('error') or 'event was not accepted')
        return {'ok': False, 'error': reason}
    except Exception:                    # noqa: BLE001 — a refused event must not break the caller
        return {'ok': False, 'error': 'event was not written'}


EVENT_NOTE_TIMEOUT_S = 0.3
EVENT_NOTE_CORE_TOKEN_NAME = 'clacoto'
EVENT_NOTE_CORE_TOKEN_REL = '.local/state/clacoto/token'


def event_note_check(area, level, title, detail='', project='', t=None, source='', now=None,
                     id=None, subject='', closes=False, answered=False):
    """Validate and clean one event's fields; return `(payload, error)` with an empty error on success.

    Search: validate event note fields, clean event text, check event time area title detail,
    prepare an event note payload.

    The payload carries the contract fields; `subject`, `closes` and `answered` appear only
    when the event names a subject, closes one or answers one, so an old sender keeps the
    exact old payload.
    Control characters are removed and the title and area are folded to one line. `now` is
    for the HTTP door's deterministic time check; empty means the current clock. `id` empty
    means a fresh hex id.
    """
    try:
        payload = {'area': _event_note_required_text(area, 'area', EVENT_NOTE_AREA_CHARS,
                                                     one_line=True),
                   'level': _event_note_level(level),
                   'title': _event_note_required_text(title, 'title', EVENT_NOTE_TITLE_CHARS,
                                                      one_line=True),
                   'detail': _event_note_optional_text(detail, 'detail', EVENT_NOTE_DETAIL_CHARS),
                   'project': _event_note_optional_text(project, 'project', None, one_line=True),
                   't': _event_note_time(t, now),
                   'source': _event_note_optional_text(source, 'source', None, one_line=True),
                   'id': _event_note_id(id)}
        clean_subject = _event_note_subject(subject)
        flag = _event_note_closes(closes)
        answered_flag = _event_note_answered(answered)
        if clean_subject:
            payload['subject'] = clean_subject
        if flag:
            payload['closes'] = True
        if answered_flag:
            payload['answered'] = True
        return payload, ''
    except _EventNoteError as bad:
        return {}, str(bad)
    except Exception:                    # noqa: BLE001 — validation answers a reason, never raises
        return {}, 'event fields could not be checked'


class _EventNoteError(ValueError):
    """A private field error: helpers raise it, `event_note_check` turns it into a reason."""


def _event_note_token(token: str, token_file: str) -> str:
    """The caller's token text: explicit token, token file, else the core file.

    Search: read event token, caller token file for event note, token from environment.

    An explicit token or token file that is absent is an error, never silently replaced by the
    core's token. The core's own writers pass none and use `~/.local/state/clacoto/token`,
    issued lazily when a release has not written it yet.
    """
    if token:
        return str(token).strip()
    if token_file:
        return _event_note_read_token(Path(token_file))
    core_file = Path.home() / EVENT_NOTE_CORE_TOKEN_REL
    if not core_file.is_file():
        try:
            from clacoto.token_.token_issue import token_issue_addon_issue
            token_issue_addon_issue(EVENT_NOTE_CORE_TOKEN_NAME)
        except Exception:                    # noqa: BLE001 — no token store: no token
            return ''
    return _event_note_read_token(core_file)


def _event_note_read_token(path: Path) -> str:
    """The trimmed token text of one file, or '' when it cannot be read."""
    try:
        return path.read_text(encoding='utf-8').strip()
    except OSError:
        return ''


def _event_note_post(body: dict, token_text: str, timeout: float) -> tuple:
    """One `POST /api/events` call inside the timeout; answers `(status, JSON object)`.

    Search: send event note to API, post event to local service.
    """
    import http.client
    from clacoto.api_.api_server import api_server_port_resolve
    port = api_server_port_resolve()
    raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        connection.request('POST', '/api/events', body=raw, headers={
            'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token_text})
        response = connection.getresponse()
        text = response.read()
        try:
            data = json.loads(text.decode('utf-8')) if text else {}
        except (UnicodeDecodeError, ValueError):
            data = {}
        return response.status, data if isinstance(data, dict) else {}
    finally:
        connection.close()


def _event_note_queue(body: dict, owner: str) -> dict:
    """Put one event into the outbox and answer ok; a failed write answers ok false."""
    try:
        from clacoto.event_.event_outbox import event_outbox_write
        event_outbox_write(body, owner)
        return {'ok': True, 'error': ''}
    except Exception:                    # noqa: BLE001 — a failed queue is a refused event
        return {'ok': False, 'error': 'event was not written'}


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


def _event_note_subject(value):
    """Optional stable subject text, one line, at most `EVENT_NOTE_SUBJECT_CHARS`."""
    if value is None:
        value = ''
    return _event_note_optional_text(value, 'subject', EVENT_NOTE_SUBJECT_CHARS, one_line=True)


def _event_note_answered(value):
    """Whether the event answers its subject: only a boolean is accepted."""
    if not isinstance(value, bool):
        raise _EventNoteError('answered must be true or false')
    return value


def _event_note_closes(value):
    """Whether an event closes its subject: only a boolean is accepted."""
    if not isinstance(value, bool):
        raise _EventNoteError('closes must be true or false')
    return value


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
    ap.add_argument('--subject', default='', help='stable fact this event is about')
    ap.add_argument('--closes', action='store_true', help='close the earlier trouble of the subject')
    ap.add_argument('--answered', action='store_true', help='a person answered the subject')
    ap.add_argument('--token-file', default='', help='file holding the caller token')
    ns = ap.parse_args(argv)
    result = event_note(ns.area, ns.level, ns.title, detail=ns.detail, project=ns.project,
                        t=ns.t, source=ns.source, token_file=ns.token_file,
                        subject=ns.subject, closes=ns.closes, answered=ns.answered)
    if result['ok']:
        print(json.dumps(result, ensure_ascii=False))
        return 0
    print(result['error'], file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
