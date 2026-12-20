"""Tests for auth primitives: token intake from headers, password hashing, token owner — offline.

The database is a fake (the primitive only expects `execute`/`fetchone` from `db`), headers are
real `starlette.datastructures.Headers` (case-insensitive header names, like HTTP).
bcrypt is not mocked: we check the real behaviour of the hash, the salts and the dummy hash.
"""
import asyncio
import re
import string

import bcrypt
import pytest
from starlette.datastructures import Headers

from clacoto_tools.auth_.auth_primitive import (AUTH_DUMMY_HASH, AUTH_TOKEN_HEADERS, AUTH_TOKEN_PREFIX,
                                  auth_password_hash, auth_token_new, auth_token_of,
                                  auth_token_user)

URL_SAFE = set(string.ascii_letters + string.digits + '-_')


# ————— token from headers —————

def test_bearer_prefix_is_stripped():
    """`Authorization: Bearer <tok>` — the token used is the one without the prefix."""
    assert auth_token_of(_request(authorization='Bearer tok-abc')) == 'tok-abc'


def test_bearer_prefix_case_insensitive():
    """`Bearer`/`BEARER`/`bearer` — a prefix, not part of the token; compared case-insensitively."""
    for prefix in ('Bearer', 'BEARER', 'bearer', 'BeArEr'):
        assert auth_token_of(_request(authorization=f'{prefix} tok-abc')) == 'tok-abc', prefix


def test_bare_token_in_authorization_is_accepted():
    """A bare token in `Authorization` is accepted: curl sends it that way more often than the spec."""
    assert auth_token_of(_request(authorization='raw-token-42')) == 'raw-token-42'


def test_api_key_header_is_accepted():
    """`X-API-KEY` — the second way; HTTP header-name case does not matter."""
    assert auth_token_of(_request(**{'x-api-key': 'key-77'})) == 'key-77'
    assert auth_token_of(_request(**{'X-API-KEY': 'key-77'})) == 'key-77'


def test_authorization_wins_over_api_key():
    """Both headers — the first in `AUTH_TOKEN_HEADERS` wins, i.e. `authorization`."""
    assert AUTH_TOKEN_HEADERS[0] == 'authorization'
    assert auth_token_of(_request(authorization='Bearer tok-a', **{'x-api-key': 'tok-b'})) == 'tok-a'


def test_empty_authorization_falls_through_to_api_key():
    """An empty (or whitespace) `authorization` is not a token; fall through to `x-api-key`."""
    assert auth_token_of(_request(authorization='', **{'x-api-key': 'tok-b'})) == 'tok-b'
    assert auth_token_of(_request(authorization='   ', **{'x-api-key': 'tok-b'})) == 'tok-b'


def test_no_headers_gives_empty_string():
    """No headers at all — empty string, not an exception: the caller decides."""
    assert auth_token_of(_request()) == ''
    # a header is present, but not one of the token headers
    assert auth_token_of(_request(**{'x-some-other': 'noise'})) == ''


def test_spaces_around_prefix_and_token_are_trimmed():
    """Spaces at the header edges and after `Bearer` are useless to the token — trimmed."""
    assert auth_token_of(_request(authorization='   Bearer   tok-abc   ')) == 'tok-abc'


def test_prefix_constant_matches_documented_one():
    """The prefix is exactly `bearer ` with a space: without it a `bearer` inside a token would be cut."""
    assert AUTH_TOKEN_PREFIX == 'bearer '


# ————— token generation —————

def test_token_is_url_safe_header():
    """The token goes into a header — so URL-safe characters only and a decent length."""
    token = auth_token_new()
    assert len(token) >= 40
    assert set(token) <= URL_SAFE


def test_tokens_do_not_repeat():
    """32 bytes of randomness: a hundred tokens in a row — a hundred distinct ones."""
    assert len({auth_token_new() for _ in range(100)}) == 100


# ————— password hashing —————

@pytest.fixture(scope='module')
def hashed_password():
    """One real bcrypt hash for the whole file: the default cost is expensive (~0.2 s/hash)."""
    password = 's3cret-pa$$'
    return password, auth_password_hash(password)


def test_password_hash_verifies_with_checkpw(hashed_password):
    """The primitive's hash is valid bcrypt: `checkpw` of the plaintext says yes."""
    password, password_hash = hashed_password
    assert bcrypt.checkpw(password.encode(), password_hash.encode())


def test_password_hash_shape_is_bcrypt(hashed_password):
    """What goes into the database is a `$2b$<cost>$...` string, not the plaintext and not md5."""
    _, password_hash = hashed_password
    assert re.fullmatch(r'\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}', password_hash)


def test_password_hash_is_salted():
    """One password twice — different hashes: salting works, identical rows are invisible in the base."""
    password = 'same-password'
    first = auth_password_hash(password)
    second = auth_password_hash(password)
    assert first != second
    assert bcrypt.checkpw(password.encode(), second.encode())


def test_wrong_password_does_not_verify(hashed_password):
    """A one-character typo — `checkpw` already says no."""
    _, password_hash = hashed_password
    assert not bcrypt.checkpw(b's3cret-pa33', password_hash.encode())


def test_non_string_password_is_stringified():
    """A non-string (a number from a form) is hashed as its `str` — otherwise `.encode()` would break."""
    password_hash = auth_password_hash(12345)
    assert bcrypt.checkpw(b'12345', password_hash.encode())
    assert not bcrypt.checkpw(b'123456', password_hash.encode())


def test_dummy_hash_is_real_hash_of_placeholder():
    """The dummy for a nonexistent login is a real bcrypt hash of `-`: comparing against it
    costs as much as against a live hash, so usernames cannot be enumerated by timing."""
    assert bcrypt.checkpw(b'-', AUTH_DUMMY_HASH.encode())
    assert not bcrypt.checkpw(b'anything-else', AUTH_DUMMY_HASH.encode())


# ————— token owner —————

def test_owner_row_returned_and_token_bound_as_parameter():
    """A row exists — it is returned; the token goes as a query parameter, not by concatenation."""
    db = _FakeDb(row={'id': 7, 'username': 'ivan'})
    row = asyncio.run(auth_token_user('tok-abc', db, 'SELECT id, username FROM tokens WHERE token=%s'))
    assert row == {'id': 7, 'username': 'ivan'}
    assert db.calls == [('SELECT id, username FROM tokens WHERE token=%s', ('tok-abc',))]


def test_missing_owner_is_none():
    """No row — `None`, the caller decides; an empty dict row also counts as no row."""
    assert asyncio.run(auth_token_user('tok', _FakeDb(row=None), 'q')) is None
    assert asyncio.run(auth_token_user('tok', _FakeDb(row={}), 'q')) is None
    assert asyncio.run(auth_token_user('tok', _FakeDb(row=()), 'q')) is None


def test_non_string_token_bound_as_string():
    """The token is coerced to a string before binding: the driver sees a parameter of the right type."""
    db = _FakeDb(row={'id': 1})
    asyncio.run(auth_token_user(12345, db, 'q'))
    assert db.calls[0][1] == ('12345',)


# ————— fakes —————


def _request(**headers):
    """A forged request: only `headers`, and real ones — `Headers` is case-insensitive on names."""
    return type('Request', (), {'headers': Headers(headers)})()


class _FakeDb:
    """The primitive's minimum from `db`: `execute`/`fetchone` that record calls."""

    def __init__(self, row):
        self.row = row
        self.calls = []

    async def execute(self, query, params=None):
        self.calls.append((query, params))

    async def fetchone(self):
        return self.row
