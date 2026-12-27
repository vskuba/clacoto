"""The event HTTP contract: request bytes in, status/headers/body out (until the API serves it).

Search: event HTTP request contract, post an event with a bearer token, event API status answers.

Documentation: event

`event_request(method, headers, body, now=None)` runs the contract in a fixed order: method,
body length, token and right (through `token_check`, which counts every request), Content-Type,
JSON, fields. There is no server here. The caller's server only hands it the request and sends
the answer back.
"""
import json
import time
from collections.abc import Mapping

from clacoto.event_.event_note import EVENT_NOTE_FIELDS, event_note, event_note_check
from clacoto.token_.token_check import token_check, token_check_bearer

EVENT_REQUEST_MAX_BYTES = 16 * 1024
# The request body's fields: the contract fields without `source` (the token names it).
EVENT_REQUEST_FIELDS = ('area', 'level', 'title', 'detail', 'project', 't')


def event_request(method, headers, body: bytes, now=None) -> dict:
    """Run the event HTTP contract: `{status, headers, body}` for one request, no server needed.

    Search: event HTTP request contract, post an event with a bearer token, event API status answers.

    `headers` is a mapping or a list of pairs and is read case-insensitively; `body` is bytes.
    `now` overrides the clock for the time and rate checks (tests); the token never appears in
    the answer. The success body is the JSON text `{"ok": true}`; a refusal is
    `{"ok": false, "error": ...}`.
    """
    try:
        current = _event_request_time(now)
        if str(method or '') != 'POST':
            return _event_request_answer(405, {'ok': False, 'error': 'method must be POST'})
        raw = _event_request_bytes(body)
        if len(raw) > EVENT_REQUEST_MAX_BYTES:
            return _event_request_answer(413, {'ok': False, 'error': 'body is too large'})
        token = token_check_bearer(headers)
        checked = token_check(token, 'events', now=current)
        if not checked['ok']:
            return _event_request_answer(checked['status'],
                                         {'ok': False, 'error': checked['error']})
        name = checked['owner']
        content_type = _event_request_header(headers, 'content-type')
        if content_type.split(';', 1)[0].strip().lower() != 'application/json':
            return _event_request_answer(415, {'ok': False,
                                               'error': 'Content-Type must be application/json'})
        try:
            data = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            return _event_request_answer(400, {'ok': False, 'error': 'body must be valid JSON'})
        if not isinstance(data, dict):
            return _event_request_answer(400, {'ok': False, 'error': 'body must be a JSON object'})
        for key in data:
            if key not in EVENT_REQUEST_FIELDS:
                return _event_request_answer(400, {'ok': False,
                                                   'error': f'{key} is not an accepted field'})
        payload, error = event_note_check(
            data.get('area'), data.get('level'), data.get('title'), data.get('detail', ''),
            data.get('project', ''), data.get('t'), source='', now=current)
        if error:
            return _event_request_answer(400, {'ok': False, 'error': error})
        result = event_note(payload['area'], payload['level'], payload['title'],
                           detail=payload['detail'], project=payload['project'],
                           t=payload['t'], source=name)
        if result.get('ok'):
            return _event_request_answer(201, {'ok': True})
        reason = str(result.get('error') or '')
        if any(reason.startswith(field) for field in EVENT_NOTE_FIELDS):
            return _event_request_answer(400, {'ok': False, 'error': reason})
        return _event_request_answer(500, {'ok': False, 'error': 'event was not written'})
    except Exception:                    # noqa: BLE001 — the answer must not leak a token or raise
        return _event_request_answer(500, {'ok': False, 'error': 'event request failed'})


def _event_request_answer(status: int, answer: dict) -> dict:
    """One HTTP answer with only the JSON content type (never a CORS header)."""
    return {'status': int(status), 'headers': {'Content-Type': 'application/json'},
            'body': json.dumps(answer, ensure_ascii=False)}


def _event_request_time(now) -> float:
    """The request time: the caller's clock when given, else the wall clock."""
    if now is None:
        return time.time()
    try:
        return float(now)
    except (TypeError, ValueError):
        return time.time()


def _event_request_bytes(body) -> bytes:
    """The request body as bytes; None is empty, text is UTF-8, bytes stay as they are."""
    if body is None:
        return b''
    if isinstance(body, (bytes, bytearray)):
        return bytes(body)
    if isinstance(body, str):
        return body.encode('utf-8')
    return bytes(body)


def _event_request_header(headers, wanted: str) -> str:
    """One request header value, matched case-insensitively; mapping or list of pairs."""
    target = str(wanted).lower()
    if not headers:
        return ''
    try:
        items = headers.items() if isinstance(headers, Mapping) else headers
        for key, value in items:
            if str(key).lower() == target:
                return str(value or '')
    except (AttributeError, TypeError, ValueError):
        return ''
    return ''
