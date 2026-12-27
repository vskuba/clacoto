"""The event HTTP contract as one pure function: request bytes in, status/headers/body out.

Search: event HTTP request contract, post an event with a bearer token, event API status answers,
event rate limit per token.
Documentation: event

There is no server here and the core gets none. `event_request(method, headers, body, now=None)`
runs the whole contract in the fixed order: method, body length, token, Content-Type, JSON,
fields, rate. The caller's server only hands it the request and sends the answer back.

* wrong method: 405; body over 16 KiB: 413
* missing or wrong token: the same 401 body (`Authorization: Bearer TOKEN`)
* missing or non-JSON Content-Type: 415
* malformed JSON, a non-object, or a wrong field: 400 and the reason names the field
* more than 60 valid requests a minute for one token: 429
* success: 201 `{"ok": true}`

There is no CORS header at all and the token never appears in the answer, a log, an exception
or the journal. The token's name is the event `source`.
"""
import hashlib
import json
import threading
import time
from collections.abc import Mapping

from clacoto.event_.event_note import EVENT_NOTE_FIELDS, event_note, event_note_check
from clacoto.event_.event_token import event_token_check

EVENT_REQUEST_MAX_BYTES = 16 * 1024
EVENT_REQUEST_MAX_PER_MINUTE = 60
EVENT_REQUEST_RATE_WINDOW_S = 60
# The request body's fields: the contract fields without `source` (the token names it).
EVENT_REQUEST_FIELDS = ('area', 'level', 'title', 'detail', 'project', 't')
# In-process sliding windows keyed by the token's SHA-256, never by its plaintext. Public so a
# test can clear it; the window list itself stays private to the lock below.
EVENT_REQUEST_RATE = {}
_EVENT_REQUEST_RATE_LOCK = threading.Lock()


def event_request(method, headers, body: bytes, now=None) -> dict:
    """Run the event HTTP contract: `{status, headers, body}` for one request, no server needed.

    Search: event HTTP request contract, post an event with a bearer token, event API status
    answers, event rate limit per token.

    `headers` is a mapping or a list of pairs and is read case-insensitively; `body` is bytes.
    `now` overrides the clock for the time and rate checks (tests); no token is stored in the
    answer, logged, raised in an exception or written to the journal. The success body is the
    JSON text `{"ok": true}`; a refusal is `{"ok": false, "error": ...}`.
    """
    try:
        current = _event_request_time(now)
        if str(method or '') != 'POST':
            return _event_request_answer(405, {'ok': False, 'error': 'method must be POST'})
        raw = _event_request_bytes(body)
        if len(raw) > EVENT_REQUEST_MAX_BYTES:
            return _event_request_answer(413, {'ok': False, 'error': 'body is too large'})
        token = _event_request_bearer(headers)
        name = event_token_check(token) if token else ''
        if not token or not name:
            return _event_request_answer(401, {'ok': False,
                                               'error': 'a valid event token is required'})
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
        rate_key = hashlib.sha256(token.encode('utf-8')).hexdigest()
        if not _event_request_rate_allow(rate_key, current):
            return _event_request_answer(429, {'ok': False, 'error': 'too many requests'})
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


def _event_request_bearer(headers) -> str:
    """The bearer token of `Authorization: Bearer TOKEN`, or '' when absent/malformed."""
    value = _event_request_header(headers, 'authorization').strip()
    if not value:
        return ''
    parts = value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        return ''
    return parts[1].strip()


def _event_request_rate_allow(key: str, now: float) -> bool:
    """One token's sliding window: 60 requests in 60 s, the 61st refused; the oldest expires
    when `now - first >= 60`. The lock makes concurrent callers inside one process count right."""
    with _EVENT_REQUEST_RATE_LOCK:
        stamps = EVENT_REQUEST_RATE.setdefault(key, [])
        stamps[:] = [one for one in stamps if now - one < EVENT_REQUEST_RATE_WINDOW_S]
        if len(stamps) >= EVENT_REQUEST_MAX_PER_MINUTE:
            return False
        stamps.append(now)
        return True
