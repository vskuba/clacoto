"""Storage for the OAuth 2.1 authorization server: clients, codes, tokens, pending authorizations.

Search: oauth storage clients codes tokens, authorization server store memory mysql, oauth ddl tables
Documentation: oauth

One small async interface, two implementations: in-memory for tests and single-process
servers, MySQL through the layer's `mysql_get_db_async` pool for real deployments. Records
are plain dicts (JSON-serializable values only, epoch seconds for times) so the provider
never depends on a driver; the MySQL store serializes lists/dicts as JSON text columns.

Records (all fields except the marked optional ones are always present):

- client: `client_id`, `client_name`, `client_uri`, `logo_uri`, `contacts`, `tos_uri`,
  `policy_uri`, `jwks_uri`, `jwks`, `software_id`, `software_version`, `application_type`,
  `token_endpoint_auth_method`, `grant_types` (list), `response_types` (list),
  `scope` (space-separated string or None), `redirect_uris` (list of strings),
  `client_secret`, `client_secret_expires_at` (epoch or None), `client_id_issued_at`,
  `source` ('dcr' | 'cimd'), `extra` (dict of any other metadata, usually {}).
- code: `code_hash`, `client_id`, `redirect_uri`, `redirect_uri_provided_explicitly` (bool),
  `code_challenge`, `scopes` (list), `resource` (or None), `subject` (or None), `user` (dict),
  `used` (bool), `family_id` (the token family minted from this code, or None),
  `expires_at` (epoch), `created_at` (epoch). The plaintext code is never stored.
- token: `token_hash`, `kind` ('access' | 'refresh'), `client_id`, `subject` (or None),
  `user` (dict), `scopes` (list), `resource` (or None), `expires_at` (epoch or None),
  `family_id`, `generation` (int, 1 for the first pair), `state` ('active' | 'rotated' |
  'revoked'), `replaced_by` (hash of the next refresh token, or None), `created_at`.
  The plaintext token is never stored — only its SHA-256 hash.
- pending: `pending_id`, `csrf_secret` (the HMAC key the consent token is bound to),
  `client_id`, `params` (dict: state, scopes, code_challenge, redirect_uri,
  redirect_uri_provided_explicitly, resource), `expires_at` (epoch), `created_at` (epoch).

`consume_code` marks the code used and writes the family id in the same atomic
statement (a second call answers the same record with `used` True, so a replay can
revoke the family it minted); `pop_pending` is an atomic take-once read.
`rotate_token` is a compare-and-set: only an `active` token flips to `rotated`, so two
concurrent exchanges of one refresh token cannot both win. A revoked family is a
durable marker (`mark_family_revoked` / `is_family_revoked`), set before its tokens
are flipped, so a mint that is still in flight sees it and gives up.

The DDL: `oauth_ddl(prefix)` returns the CREATE TABLE statements; `OAUTH_DDL` is the
default-prefixed version. The layer runs no migrations — a project copies the statements
into its own timestamped migration and changes the table names there if it wants.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any, Callable, Protocol

# Default TTLs, in seconds. Access tokens are short (1 h); refresh tokens live a month;
# authorization codes die in 60 s (RFC 6749 §10.5 allows 10 minutes, MCP uses 60 s);
# a consent screen left open is forgotten after 5 minutes.
OAUTH_ACCESS_TTL = 3600
OAUTH_REFRESH_TTL = 30 * 24 * 3600
OAUTH_CODE_TTL = 60
OAUTH_PENDING_TTL = 300


def oauth_token_hash(plain: str) -> str:
    """SHA-256 hex of a code or token — the right hash for high-entropy random values.

    Search: hash oauth token for storing, sha256 code hash lookup

    The same reasoning as API keys (`mcp_auth_key_hash`): 256 random bits need no slow
    hash, and a lookup by hash runs on every request.
    """
    return hashlib.sha256((plain or '').encode('utf-8')).hexdigest()


def oauth_ddl(prefix: str = 'oauth_') -> tuple[str, ...]:
    """The CREATE TABLE statements for the five OAuth tables, under a name prefix.

    Search: oauth tables ddl, create oauth clients codes tokens tables

    Returns:
        tuple[str, ...]: one statement per table, ready to paste into a migration.
        `expires_at` / `created_at` are epoch seconds (BIGINT), matching the dict
        records the store keeps; `*_json` columns hold JSON text for lists/dicts.
    """
    c, k, t, p, f = (f'{prefix}clients', f'{prefix}codes', f'{prefix}tokens',
                     f'{prefix}pending', f'{prefix}families')
    return (
        f'CREATE TABLE IF NOT EXISTS `{c}` ('
        'client_id VARCHAR(512) NOT NULL PRIMARY KEY, '
        'client_name VARCHAR(512) NULL, client_uri VARCHAR(1024) NULL, logo_uri VARCHAR(1024) NULL, '
        'contacts_json JSON NULL, tos_uri VARCHAR(1024) NULL, policy_uri VARCHAR(1024) NULL, '
        'jwks_uri VARCHAR(1024) NULL, jwks_json JSON NULL, software_id VARCHAR(256) NULL, '
        'software_version VARCHAR(64) NULL, application_type VARCHAR(32) NULL, '
        'token_endpoint_auth_method VARCHAR(32) NULL, grant_types_json JSON NOT NULL, '
        'response_types_json JSON NOT NULL, scope VARCHAR(2048) NULL, redirect_uris_json JSON NOT NULL, '
        'client_secret VARCHAR(256) NULL, client_secret_expires_at BIGINT NULL, '
        'client_id_issued_at BIGINT NULL, source VARCHAR(16) NOT NULL DEFAULT \'dcr\', '
        'extra_json JSON NOT NULL, created_at BIGINT NOT NULL, '
        'INDEX idx_clients_source (source)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
        f'CREATE TABLE IF NOT EXISTS `{k}` ('
        'code_hash CHAR(64) NOT NULL PRIMARY KEY, '
        'client_id VARCHAR(512) NOT NULL, redirect_uri VARCHAR(2048) NOT NULL, '
        'redirect_uri_provided_explicitly TINYINT(1) NOT NULL DEFAULT 0, '
        'code_challenge VARCHAR(128) NOT NULL, scopes_json JSON NOT NULL, resource VARCHAR(2048) NULL, '
        'subject VARCHAR(512) NULL, user_json JSON NOT NULL, used TINYINT(1) NOT NULL DEFAULT 0, '
        'family_id CHAR(64) NULL, expires_at BIGINT NOT NULL, '
        'created_at BIGINT NOT NULL, INDEX idx_codes_client (client_id), '
        'INDEX idx_codes_expires (expires_at)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
        f'CREATE TABLE IF NOT EXISTS `{t}` ('
        'token_hash CHAR(64) NOT NULL PRIMARY KEY, kind VARCHAR(16) NOT NULL, '
        'client_id VARCHAR(512) NOT NULL, subject VARCHAR(512) NULL, user_json JSON NOT NULL, '
        'scopes_json JSON NOT NULL, resource VARCHAR(2048) NULL, expires_at BIGINT NULL, '
        'family_id CHAR(64) NOT NULL, generation INT NOT NULL DEFAULT 1, '
        'state VARCHAR(16) NOT NULL DEFAULT \'active\', replaced_by CHAR(64) NULL, '
        'created_at BIGINT NOT NULL, INDEX idx_tokens_family (family_id), '
        'INDEX idx_tokens_client (client_id), INDEX idx_tokens_expires (expires_at)) '
        'ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
        f'CREATE TABLE IF NOT EXISTS `{p}` ('
        'pending_id CHAR(64) NOT NULL PRIMARY KEY, csrf_secret VARCHAR(128) NOT NULL, '
        'client_id VARCHAR(512) NOT NULL, params_json JSON NOT NULL, '
        'expires_at BIGINT NOT NULL, created_at BIGINT NOT NULL, '
        'INDEX idx_pending_expires (expires_at)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
        f'CREATE TABLE IF NOT EXISTS `{f}` ('
        'family_id CHAR(64) NOT NULL PRIMARY KEY, revoked_at BIGINT NOT NULL) '
        'ENGINE=InnoDB DEFAULT CHARSET=utf8mb4',
    )


# The default-prefixed DDL, for projects that copy the statements as-is.
OAUTH_DDL = oauth_ddl()


class OAuthStore(Protocol):
    """The storage interface the provider talks to; see the module docstring for record shapes."""

    async def get_client(self, client_id: str) -> dict | None: ...
    async def put_client(self, record: dict) -> None: ...
    async def get_code(self, code_hash: str) -> dict | None: ...
    async def put_code(self, record: dict) -> None: ...
    async def consume_code(self, code_hash: str, family_id: str | None = None) -> dict | None: ...
    async def put_token(self, record: dict) -> None: ...
    async def get_token(self, token_hash: str) -> dict | None: ...
    async def update_token(self, token_hash: str, fields: dict) -> bool: ...
    async def rotate_token(self, token_hash: str, replaced_by: str | None) -> bool: ...
    async def tokens_in_family(self, family_id: str) -> list[dict]: ...
    async def mark_family_revoked(self, family_id: str) -> None: ...
    async def is_family_revoked(self, family_id: str) -> bool: ...
    async def put_pending(self, record: dict) -> None: ...
    async def peek_pending(self, pending_id: str) -> dict | None: ...
    async def pop_pending(self, pending_id: str) -> dict | None: ...
    async def sweep_expired(self, now: int | None = None, *, family_grace: int = 3600) -> dict[str, int]: ...


def oauth_store_new_memory() -> 'OAuthStoreMemory':
    """An in-process dict store — tests and single-worker servers.

    Search: in memory oauth store, oauth store for tests
    """
    return OAuthStoreMemory()


class OAuthStoreMemory:
    """Dict store with one lock per take-once read: `consume_code` / `pop_pending` are atomic."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self._clients: dict[str, dict] = {}
        self._codes: dict[str, dict] = {}
        self._tokens: dict[str, dict] = {}
        self._pending: dict[str, dict] = {}
        self._revoked_families: dict[str, int] = {}  # family_id -> revoked_at epoch

    async def get_client(self, client_id: str) -> dict | None:
        record = self._clients.get(client_id)
        return dict(record) if record else None

    async def put_client(self, record: dict) -> None:
        self._clients[record['client_id']] = dict(record)

    async def get_code(self, code_hash: str) -> dict | None:
        record = self._codes.get(code_hash)
        return dict(record) if record else None

    async def put_code(self, record: dict) -> None:
        self._codes[record['code_hash']] = dict(record)

    async def consume_code(self, code_hash: str, family_id: str | None = None) -> dict | None:
        async with self._lock:
            record = self._codes.get(code_hash)
            if record is None:
                return None
            if record.get('used'):
                return {**dict(record), 'used': True}
            record['used'] = True
            record['family_id'] = family_id
            return {**dict(record), 'used': False}

    async def put_token(self, record: dict) -> None:
        self._tokens[record['token_hash']] = dict(record)

    async def get_token(self, token_hash: str) -> dict | None:
        record = self._tokens.get(token_hash)
        return dict(record) if record else None

    async def update_token(self, token_hash: str, fields: dict) -> bool:
        record = self._tokens.get(token_hash)
        if record is None:
            return False
        record.update(fields)
        return True

    async def rotate_token(self, token_hash: str, replaced_by: str | None) -> bool:
        async with self._lock:
            record = self._tokens.get(token_hash)
            if record is None or record.get('state') != 'active':
                return False
            record['state'] = 'rotated'
            record['replaced_by'] = replaced_by
            return True

    async def tokens_in_family(self, family_id: str) -> list[dict]:
        return [dict(record) for record in self._tokens.values() if record.get('family_id') == family_id]

    async def mark_family_revoked(self, family_id: str) -> None:
        async with self._lock:
            self._revoked_families[family_id] = int(time.time())

    async def is_family_revoked(self, family_id: str) -> bool:
        return family_id in self._revoked_families

    async def put_pending(self, record: dict) -> None:
        self._pending[record['pending_id']] = dict(record)

    async def peek_pending(self, pending_id: str) -> dict | None:
        record = self._pending.get(pending_id)
        return dict(record) if record else None

    async def pop_pending(self, pending_id: str) -> dict | None:
        async with self._lock:
            record = self._pending.pop(pending_id, None)
        return dict(record) if record else None

    async def sweep_expired(self, now: int | None = None, *, family_grace: int = 3600) -> dict[str, int]:
        """Drop expired codes / pending / tokens, and old family markers.

        A family marker goes only once it is older than `family_grace` **and** no token
        of the family still lives (expires_at NULL or in the future) — the marker must
        outlive every token it revokes. Clients never expire. Returns counts per table.
        """
        if now is None:
            now = int(time.time())
        counts = {}
        before = len(self._codes)
        self._codes = {k: v for k, v in self._codes.items() if v.get('expires_at', 0) > now}
        counts['codes'] = before - len(self._codes)
        before = len(self._pending)
        self._pending = {k: v for k, v in self._pending.items() if v.get('expires_at', 0) > now}
        counts['pending'] = before - len(self._pending)
        before = len(self._tokens)
        self._tokens = {k: v for k, v in self._tokens.items()
                        if v.get('expires_at') is None or v['expires_at'] > now}
        counts['tokens'] = before - len(self._tokens)
        doomed = [family_id for family_id, revoked_at in self._revoked_families.items()
                  if revoked_at < now - family_grace and not any(
                      token.get('family_id') == family_id
                      and (token.get('expires_at') is None or token['expires_at'] > now)
                      for token in self._tokens.values())]
        for family_id in doomed:
            del self._revoked_families[family_id]
        counts['families'] = len(doomed)
        return counts


def oauth_store_new_mysql(db_factory=None, prefix: str = 'oauth_') -> 'OAuthStoreMySQL':
    """A MySQL store over the layer's async pool (`mysql_get_db_async`).

    Search: mysql oauth store, oauth clients tokens in mysql

    Args:
        db_factory: callable returning an async context manager yielding a cursor with
            `execute` / `fetchone` / `fetchall` / `rowcount` — `mysql_get_db_async` by
            default. Tests pass a fake; the driver loads lazily, at first use.
        prefix: table prefix, matching the DDL from `oauth_ddl(prefix)`.
    """
    return OAuthStoreMySQL(db_factory, prefix)


class OAuthStoreMySQL:
    """The store over `mysql_get_db_async`: one query per call, JSON text for lists/dicts."""

    def __init__(self, db_factory=None, prefix: str = 'oauth_'):
        self._db_factory = db_factory
        self._prefix = prefix

    # ── clients ──

    async def get_client(self, client_id: str) -> dict | None:
        async with self._db() as db:
            await db.execute(f'SELECT * FROM `{self._prefix}clients` WHERE client_id = %s', (client_id,))
            row = await db.fetchone()
        return _client_from_row(row) if row else None

    async def put_client(self, record: dict) -> None:
        columns = ('client_id', 'client_name', 'client_uri', 'logo_uri', 'contacts_json', 'tos_uri',
                   'policy_uri', 'jwks_uri', 'jwks_json', 'software_id', 'software_version',
                   'application_type', 'token_endpoint_auth_method', 'grant_types_json',
                   'response_types_json', 'scope', 'redirect_uris_json', 'client_secret',
                   'client_secret_expires_at', 'client_id_issued_at', 'source', 'extra_json',
                   'created_at')
        values = tuple(_client_row_value(record, column) for column in columns)
        async with self._db() as db:
            await db.execute(
                f'INSERT INTO `{self._prefix}clients` ({", ".join(f"`{c}`" for c in columns)}) '
                f'VALUES ({", ".join(["%s"] * len(columns))}) '
                'ON DUPLICATE KEY UPDATE ' + ', '.join(f'`{c}` = VALUES(`{c}`)' for c in columns[1:]),
                values)

    # ── codes ──

    async def get_code(self, code_hash: str) -> dict | None:
        async with self._db() as db:
            await db.execute(f'SELECT * FROM `{self._prefix}codes` WHERE code_hash = %s', (code_hash,))
            row = await db.fetchone()
        return _code_from_row(row) if row else None

    async def put_code(self, record: dict) -> None:
        async with self._db() as db:
            await db.execute(
                f'INSERT INTO `{self._prefix}codes` (code_hash, client_id, redirect_uri, '
                'redirect_uri_provided_explicitly, code_challenge, scopes_json, resource, subject, '
                'user_json, used, family_id, expires_at, created_at) '
                'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)',
                (record['code_hash'], record['client_id'], record['redirect_uri'],
                 1 if record['redirect_uri_provided_explicitly'] else 0, record['code_challenge'],
                 _json(record['scopes']), record.get('resource'), record.get('subject'),
                 _json(record.get('user') or {}), 1 if record.get('used') else 0,
                 record.get('family_id'), record['expires_at'], record['created_at']))

    async def consume_code(self, code_hash: str, family_id: str | None = None) -> dict | None:
        # The UPDATE ... WHERE used = 0 rowcount decides the winner when two workers
        # race on the same code; family_id is written in that same statement.
        async with self._db() as db:
            await db.execute(f'SELECT * FROM `{self._prefix}codes` WHERE code_hash = %s', (code_hash,))
            row = await db.fetchone()
            if not row:
                return None
            if row.get('used'):
                return _code_from_row(row)
            await db.execute(
                f'UPDATE `{self._prefix}codes` SET used = 1, `family_id` = %s '
                'WHERE code_hash = %s AND used = 0', (family_id, code_hash))
            if db.rowcount:
                record = _code_from_row(row)
                record['used'] = False
                record['family_id'] = family_id
                return record
            # Loser of the race: re-read as a current read (FOR UPDATE), not the
            # REPEATABLE READ snapshot — a plain SELECT in an open transaction
            # would still show used = 0 and no family_id. The row may have been
            # swept meanwhile: then there is no winner record to report.
            await db.execute(
                f'SELECT * FROM `{self._prefix}codes` WHERE code_hash = %s FOR UPDATE', (code_hash,))
            row = await db.fetchone()
            if not row:
                return None
            record = _code_from_row(row)
            record['used'] = True
            return record

    # ── tokens ──

    async def put_token(self, record: dict) -> None:
        async with self._db() as db:
            await db.execute(
                f'INSERT INTO `{self._prefix}tokens` (token_hash, kind, client_id, subject, user_json, '
                'scopes_json, resource, expires_at, family_id, generation, state, replaced_by, '
                'created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) '
                'ON DUPLICATE KEY UPDATE state = VALUES(state), replaced_by = VALUES(replaced_by)',
                (record['token_hash'], record['kind'], record['client_id'], record.get('subject'),
                 _json(record.get('user') or {}), _json(record['scopes']), record.get('resource'),
                 record.get('expires_at'), record['family_id'], record['generation'],
                 record['state'], record.get('replaced_by'), record['created_at']))

    async def get_token(self, token_hash: str) -> dict | None:
        async with self._db() as db:
            await db.execute(f'SELECT * FROM `{self._prefix}tokens` WHERE token_hash = %s', (token_hash,))
            row = await db.fetchone()
        return _token_from_row(row) if row else None

    async def update_token(self, token_hash: str, fields: dict) -> bool:
        allowed = {'state', 'replaced_by', 'expires_at', 'scopes', 'resource', 'subject', 'user'}
        sets, values = [], []
        for key, value in fields.items():
            if key in ('scopes', 'user'):
                sets.append(f'`{key}_json` = %s'); values.append(_json(value))
            elif key in allowed:
                sets.append(f'`{key}` = %s'); values.append(value)
        if not sets:
            return False
        async with self._db() as db:
            await db.execute(f'UPDATE `{self._prefix}tokens` SET {", ".join(sets)} WHERE token_hash = %s',
                             (*values, token_hash))
            return bool(db.rowcount)

    async def rotate_token(self, token_hash: str, replaced_by: str | None) -> bool:
        async with self._db() as db:
            await db.execute(
                f"UPDATE `{self._prefix}tokens` SET `state` = 'rotated', `replaced_by` = %s "
                'WHERE token_hash = %s AND state = \'active\'', (replaced_by, token_hash))
            return bool(db.rowcount)

    async def tokens_in_family(self, family_id: str) -> list[dict]:
        async with self._db() as db:
            await db.execute(f'SELECT * FROM `{self._prefix}tokens` WHERE family_id = %s ORDER BY generation',
                             (family_id,))
            rows = await db.fetchall() or []
        return [_token_from_row(row) for row in rows]

    # ── revoked families ──

    async def mark_family_revoked(self, family_id: str) -> None:
        async with self._db() as db:
            await db.execute(
                f'INSERT INTO `{self._prefix}families` (family_id, revoked_at) VALUES (%s, %s) '
                'ON DUPLICATE KEY UPDATE revoked_at = VALUES(revoked_at)',
                (family_id, int(time.time())))

    async def is_family_revoked(self, family_id: str) -> bool:
        async with self._db() as db:
            await db.execute(f'SELECT 1 FROM `{self._prefix}families` WHERE family_id = %s',
                             (family_id,))
            return await db.fetchone() is not None

    # ── pending authorizations ──

    async def put_pending(self, record: dict) -> None:
        async with self._db() as db:
            await db.execute(
                f'INSERT INTO `{self._prefix}pending` (pending_id, csrf_secret, client_id, params_json, '
                'expires_at, created_at) VALUES (%s, %s, %s, %s, %s, %s)',
                (record['pending_id'], record['csrf_secret'], record['client_id'], _json(record['params']),
                 record['expires_at'], record['created_at']))

    async def peek_pending(self, pending_id: str) -> dict | None:
        async with self._db() as db:
            await db.execute(f'SELECT * FROM `{self._prefix}pending` WHERE pending_id = %s', (pending_id,))
            row = await db.fetchone()
        if not row:
            return None
        return {'pending_id': row['pending_id'], 'csrf_secret': row['csrf_secret'],
                'client_id': row['client_id'],
                'params': _load_json(row['params_json'], {}), 'expires_at': row['expires_at'],
                'created_at': row['created_at']}

    async def pop_pending(self, pending_id: str) -> dict | None:
        async with self._db() as db:
            await db.execute(f'SELECT * FROM `{self._prefix}pending` WHERE pending_id = %s', (pending_id,))
            row = await db.fetchone()
            if not row:
                return None
            await db.execute(f'DELETE FROM `{self._prefix}pending` WHERE pending_id = %s', (pending_id,))
            if not db.rowcount:
                return None
        return {'pending_id': row['pending_id'], 'csrf_secret': row['csrf_secret'],
                'client_id': row['client_id'],
                'params': _load_json(row['params_json'], {}), 'expires_at': row['expires_at'],
                'created_at': row['created_at']}

    # ── housekeeping ──

    async def sweep_expired(self, now: int | None = None, *, family_grace: int = 3600) -> dict[str, int]:
        """Drop expired codes / pending / tokens, and old family markers (see the memory store).

        A family marker goes only once it is older than `family_grace` **and** no token
        of the family still lives (`expires_at` NULL or in the future). Clients never
        expire. Returns counts per table, from each DELETE's rowcount.
        """
        if now is None:
            now = int(time.time())
        async with self._db() as db:
            counts: dict[str, int] = {}
            for key, sql in (
                    ('codes', f'DELETE FROM `{self._prefix}codes` WHERE expires_at <= %s'),
                    ('pending', f'DELETE FROM `{self._prefix}pending` WHERE expires_at <= %s'),
                    ('tokens', f'DELETE FROM `{self._prefix}tokens` '
                               'WHERE expires_at IS NOT NULL AND expires_at <= %s')):
                await db.execute(sql, (now,))
                counts[key] = int(db.rowcount or 0)
            await db.execute(
                f'DELETE f FROM `{self._prefix}families` f WHERE f.revoked_at < %s AND NOT EXISTS ('
                f'SELECT 1 FROM `{self._prefix}tokens` t WHERE t.family_id = f.family_id '
                'AND (t.expires_at IS NULL OR t.expires_at > %s))',
                (now - family_grace, now))
            counts['families'] = int(db.rowcount or 0)
            return counts

    # ── implementation details ──

    def _db(self):
        if self._db_factory is not None:
            return self._db_factory()
        from clacoto_tools.mysql_.mysql_ import mysql_get_db_async
        return mysql_get_db_async()


# ── implementation details ──

def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _load_json(raw, default):
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _client_row_value(record: dict, column: str) -> Any:
    if column.endswith('_json'):
        key = column[:-len('_json')]
        if key == 'contacts':
            return _json(record.get('contacts') or [])
        if key == 'jwks':
            return _json(record.get('jwks')) if record.get('jwks') is not None else None
        if key == 'extra':
            return _json(record.get('extra') or {})
        return _json(record.get(key) or [])
    return record.get(column)


def _client_from_row(row: dict) -> dict:
    record = dict(row)
    record['contacts'] = _load_json(row.get('contacts_json'), [])
    record['jwks'] = _load_json(row.get('jwks_json'), None)
    record['grant_types'] = _load_json(row.get('grant_types_json'), [])
    record['response_types'] = _load_json(row.get('response_types_json'), [])
    record['redirect_uris'] = _load_json(row.get('redirect_uris_json'), [])
    record['extra'] = _load_json(row.get('extra_json'), {})
    for column in ('contacts_json', 'jwks_json', 'grant_types_json', 'response_types_json',
                   'redirect_uris_json', 'extra_json'):
        record.pop(column, None)
    record['created_at'] = record.get('created_at') or 0
    return record


def _code_from_row(row: dict) -> dict:
    record = dict(row)
    record['redirect_uri_provided_explicitly'] = bool(row.get('redirect_uri_provided_explicitly'))
    record['scopes'] = _load_json(row.get('scopes_json'), [])
    record['user'] = _load_json(row.get('user_json'), {})
    record['used'] = bool(row.get('used'))
    record.pop('scopes_json', None); record.pop('user_json', None)
    return record


def _token_from_row(row: dict) -> dict:
    record = dict(row)
    record['scopes'] = _load_json(row.get('scopes_json'), [])
    record['user'] = _load_json(row.get('user_json'), {})
    record.pop('scopes_json', None); record.pop('user_json', None)
    return record
