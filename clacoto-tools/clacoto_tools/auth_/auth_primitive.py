"""Auth primitives shared across all projects.

Search: auth primitives for projects, token from request headers, password hash for the database, api key bearer
Documentation: auth_primitive

Everything that is the same in any service with tokens and passwords: how to
accept a token from headers, how to hash and compare a password, how to
generate a token. Role models (who is an admin, who may do what) are not here —
each project decides those itself.

A token is accepted two ways: `Authorization: Bearer <token>` (the standard)
and `X-API-KEY: <token>` (what integrations are used to). The `Bearer` prefix
is optional — a bare token in `Authorization` is accepted too, since curl
sends it that way more often than the spec says.

Passwords are stored as hashes (`bcrypt`). A dummy hash (`AUTH_DUMMY_HASH`)
stands for a nonexistent login: comparing against it costs exactly as much as
against a real one, so response timing cannot be used to enumerate usernames.
"""

from __future__ import annotations

import secrets

import bcrypt

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# fastapi (~60 MB RSS, logfire and requests behind it) at call time, not at import:
# Request lives in annotations only (strings, via __future__). This module is imported
# by every auth test in every worker — a top-level fastapi import lands in all of them.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Request': ('fastapi', 'Request'),
})


# Headers a token is accepted from. Two, because `Bearer` is the standard and
# `X-API-KEY` is what integrations are used to.
AUTH_TOKEN_HEADERS = ('authorization', 'x-api-key')
AUTH_TOKEN_PREFIX = 'bearer '

# Dummy hash for a nonexistent login: comparing against it costs exactly as
# much as against a real one, so response timing cannot enumerate usernames.
AUTH_DUMMY_HASH = bcrypt.hashpw(b'-', bcrypt.gensalt()).decode()


def auth_password_hash(password: str) -> str:
    """Hash of a password for storing in the database. The plaintext is never stored.

    Search: hash a password for storing, never store plaintext password, password hash check for the database
    """
    return bcrypt.hashpw(str(password).encode(), bcrypt.gensalt()).decode()


def auth_token_new() -> str:
    """A new access token. 32 bytes of randomness — nothing to enumerate.

    Search: generate a new access token, random token for auth, token nobody can enumerate
    """
    return secrets.token_urlsafe(32)


def auth_token_of(request: Request) -> str:
    """Token from request headers. None present — empty string.

    Search: read the token from request headers, bearer token extraction, x-api-key header to token

    The `Bearer` prefix is optional: a bare token in `Authorization` is
    accepted too — curl sends it that way more often than the spec, and
    rejecting it would be harsh.
    """
    for name in AUTH_TOKEN_HEADERS:
        value = str(request.headers.get(name) or '').strip()
        if not value:
            continue
        if value.lower().startswith(AUTH_TOKEN_PREFIX):
            return value[len(AUTH_TOKEN_PREFIX):].strip()

        return value

    return ''


async def auth_token_user(token: str, db, query: str) -> dict | None:
    """Owner of a token given its string. No such owner — None; the caller decides.

    Search: which user owns this token, token to user lookup, resolve token to account

    `db` and `query` come from outside: the primitive opens no connection
    itself and knows nothing of the project's schema — which table to look at,
    what to select (id, username, role and their JOINs) is up to the caller.
    All that is expected of `db` is `execute`/`fetchone`, which is exactly what
    `mysql_get_db_async` provides.
    """
    await db.execute(query, (str(token),))
    row = await db.fetchone()
    return row if row else None
