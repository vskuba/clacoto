"""The one token filter before any API request: 401, 403, 429 or the owner's name.

Search: filter an API token, bearer token filter, token right check, API rate limit,
constant time token comparison, unknown token limit.

Documentation: token_api

The filter runs before every API route: a missing or unknown token answers the same 401; a
known token without the route's right answers 403; over the limit answers 429. The supplied
token is hashed and compared with every stored SHA-256 using `hmac.compare_digest`, never
stopping at the first match. Every request with a known token counts in that token's sliding
window (also a request that later fails the right check); unknown tokens share one separate
small window so guessing is expensive. A successful match records `last_used` at most once a
minute. The token never appears in the answer.
"""
import hashlib
import hmac
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path

from clacoto.event_.event_store import event_store_add
from clacoto.token_.token_store import token_store_path, token_store_read, token_store_touch

TOKEN_FILTER_KNOWN_MAX = 60
TOKEN_FILTER_UNKNOWN_MAX = 10
TOKEN_FILTER_WINDOW_S = 60.0
# In-process sliding windows keyed by the token's SHA-256 (known) or `unknown:<client>`;
# public so a test can clear it between cases.
TOKEN_FILTER_RATE = {}
_TOKEN_FILTER_RATE_LOCK = threading.Lock()
_TOKEN_FILTER_STORE_TROUBLE = {}
_TOKEN_FILTER_STORE_LOCK = threading.Lock()
_TOKEN_FILTER_ANSWER_401 = 'a valid token is required'


def token_filter_check(token, right, path='', now=None, client='', journal_path='') -> dict:
    """Check one bearer token for one right; answer `{ok, status, owner, rights, error}`.

    Search: check an API token, authorize a bearer token, token rate limit, token owner name.

    Args:
        token: the bearer token text; empty is missing.
        right: the API route's right name.
        path: the token store path; empty — the real home's store.
        now: epoch seconds for the rate window and last_used; empty — the wall clock.
        client: the caller address for the separate unknown-token window.
        journal_path: explicit journal path for a store-failure event; empty — its default.

    Returns:
        dict: on success `{ok: True, status: 200, owner: name, rights: [...], error: ''}`;
        on refusal `{ok: False, status: 401|403|429, owner: '', rights: [], error: text}`.
    """
    try:
        current = time.time() if now is None else float(now)
        value = str(token or '')
        records = _token_filter_records(path, journal_path)
        if not value:
            if not _token_filter_rate_allow(_token_filter_unknown_key(client), current,
                                           TOKEN_FILTER_UNKNOWN_MAX):
                return _token_filter_refusal(429, 'too many requests')
            return _token_filter_refusal(401, _TOKEN_FILTER_ANSWER_401)
        digest = hashlib.sha256(value.encode('utf-8')).hexdigest()
        owner = _token_filter_owner(records, digest)
        if not owner:
            if not _token_filter_rate_allow(_token_filter_unknown_key(client), current,
                                           TOKEN_FILTER_UNKNOWN_MAX):
                return _token_filter_refusal(429, 'too many requests')
            return _token_filter_refusal(401, _TOKEN_FILTER_ANSWER_401)
        entry = records[owner]
        if not _token_filter_rate_allow(digest, current, TOKEN_FILTER_KNOWN_MAX):
            return _token_filter_refusal(429, 'too many requests')
        token_store_touch(owner, now=current, path=path)
        if not isinstance(right, str) or right not in entry.get('rights', []):
            return _token_filter_refusal(403, 'this token has no right for that')
        return {'ok': True, 'status': 200, 'owner': owner, 'error': '',
                'rights': list(entry.get('rights') or [])}
    except Exception:                    # noqa: BLE001 — a broken check answers 401, never leaks
        return _token_filter_refusal(401, _TOKEN_FILTER_ANSWER_401)


def token_filter_owner(token, path='') -> str:
    """The owner name of a plaintext token ('' when missing or unknown); never raises.

    Search: token owner name, who owns a token, resolve token name locally.

    The API fills `source` from the checked token; a client that must queue an event while the
    service is down resolves the same owner here without sending the token anywhere. A client
    that cannot read the store says nothing about the service: only the service reports that.
    """
    value = str(token or '')
    if not value:
        return ''
    try:
        records = token_store_read(path if path else None)
        digest = hashlib.sha256(value.encode('utf-8')).hexdigest()
        return _token_filter_owner(records, digest)
    except Exception:                    # noqa: BLE001 — an unreadable store is no owner
        return ''


def token_filter_owner_may(owner, right, path='', journal_path='') -> bool:
    """Whether the named owner still holds a token with the right; never raises.

    Search: owner still has right, revoked token stops jobs, owner token right.

    Work an owner registered earlier runs only while this answers True: dropping the token
    stops the owner's jobs too. An unreadable store answers False and reports its trouble.
    """
    try:
        record = _token_filter_records(path, journal_path).get(str(owner or ''))
        return isinstance(record, dict) and right in (record.get('rights') or [])
    except Exception:                    # noqa: BLE001 — an unreadable store is no right
        return False


def token_filter_bearer(headers) -> str:
    """The bearer token of `Authorization: Bearer TOKEN`, or '' when absent/malformed.

    Search: bearer token from headers, read Authorization header.
    """
    value = _token_filter_header(headers, 'authorization').strip()
    if not value:
        return ''
    parts = value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        return ''
    return parts[1].strip()


def _token_filter_records(path, journal_path='') -> dict:
    """The store records; an unreadable store is empty (fail closed) and reported once."""
    target = str(Path(path) if path else token_store_path())
    try:
        records = token_store_read(path if path else None)
    except (ValueError, OSError) as bad:
        _token_filter_store_trouble(target, bad, journal_path)
        return {}
    _token_filter_store_ok(target)
    return records


def _token_filter_store_trouble(target: str, bad, journal_path='') -> None:
    """Report the start of an unreadable store: one stderr line and one bad event."""
    with _TOKEN_FILTER_STORE_LOCK:
        if target in _TOKEN_FILTER_STORE_TROUBLE:
            return
        _TOKEN_FILTER_STORE_TROUBLE[target] = True
    message = ' '.join(str(bad or 'token store is unreadable').split())
    print(f'clacoto-api: token store is not readable: {message}', file=sys.stderr, flush=True)
    event_store_add('Services', 'bad', 'token store is not readable',
                    detail='every API request is refused while the token store is unreadable',
                    source='clacoto-api', journal_path=journal_path)


def _token_filter_store_ok(target: str) -> None:
    """The store answered again: the next unreadable start reports again."""
    with _TOKEN_FILTER_STORE_LOCK:
        _TOKEN_FILTER_STORE_TROUBLE.pop(target, None)


def _token_filter_owner(records: dict, digest: str) -> str:
    """Compare the digest with every stored hash in constant time; the matching name or ''."""
    found = ''
    for name in sorted(records):
        stored = str(records[name].get('sha256') or '')
        if hmac.compare_digest(digest, stored):
            found = name
    return found


def _token_filter_refusal(status: int, error: str) -> dict:
    """One refusal answer; the 401 text is the same for a missing and an unknown token."""
    return {'ok': False, 'status': int(status), 'owner': '', 'rights': [], 'error': error}


def _token_filter_unknown_key(client) -> str:
    """The separate unknown-token window key for one client address."""
    return 'unknown:' + str(client or '')


def _token_filter_header(headers, wanted: str) -> str:
    """One header value matched case-insensitively; a mapping or a list of pairs."""
    target = str(wanted).lower()
    if not headers:
        return ''
    try:
        items = headers.items() if isinstance(headers, Mapping) \
            or callable(getattr(headers, 'items', None)) else headers
        for key, value in items:
            if str(key).lower() == target:
                return str(value or '')
    except (AttributeError, TypeError, ValueError):
        return ''
    return ''


def _token_filter_rate_allow(key: str, now: float, limit: int) -> bool:
    """One sliding window of `limit` requests per minute; every call is counted."""
    with _TOKEN_FILTER_RATE_LOCK:
        stamps = TOKEN_FILTER_RATE.setdefault(key, [])
        stamps[:] = [one for one in stamps if now - one < TOKEN_FILTER_WINDOW_S]
        if len(stamps) >= limit:
            return False
        stamps.append(now)
        return True
