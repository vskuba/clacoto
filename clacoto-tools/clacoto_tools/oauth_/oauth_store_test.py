"""Checks for oauth_store: memory take-once reads, token hash, DDL, MySQL row mapping — no DB."""
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio
import json

from clacoto_tools.oauth_.oauth_store import (OAUTH_DDL, OAuthStoreMySQL, oauth_ddl,
                                              oauth_store_new_memory, oauth_token_hash)


def test_token_hash_is_sha256_hex():
    assert oauth_token_hash('abc') == 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
    assert oauth_token_hash('x') != 'x'


def test_ddl_has_five_tables_under_a_prefix():
    statements = oauth_ddl(prefix='demo_')
    assert len(statements) == 5
    assert all(f'`demo_{name}`' in statement for statement, name
               in zip(statements, ('clients', 'codes', 'tokens', 'pending', 'families')))
    assert len(OAUTH_DDL) == 5 and '`oauth_clients`' in OAUTH_DDL[0]


def test_memory_store_clients_codes_tokens_pending_roundtrip():
    async def scenario():
        store = oauth_store_new_memory()
        await store.put_client({'client_id': 'c1', 'redirect_uris': ['https://x/cb'], 'scope': 'read'})
        assert (await store.get_client('c1'))['redirect_uris'] == ['https://x/cb']
        assert await store.get_client('nope') is None
        await store.put_code({'code_hash': 'h1', 'client_id': 'c1', 'scopes': ['read']})
        assert (await store.consume_code('h1'))['code_hash'] == 'h1'
        assert (await store.consume_code('h1'))['used'] is True  # single-use: marked, not deleted
        await store.put_token({'token_hash': 't1', 'kind': 'access', 'family_id': 'f1',
                               'generation': 1, 'state': 'active', 'scopes': ['read']})
        assert (await store.get_token('t1'))['kind'] == 'access'
        assert await store.update_token('t1', {'state': 'revoked'}) is True
        assert (await store.get_token('t1'))['state'] == 'revoked'
        assert await store.update_token('nope', {'state': 'revoked'}) is False
        assert [row['token_hash'] for row in await store.tokens_in_family('f1')] == ['t1']
        await store.put_pending({'pending_id': 'p1', 'csrf_secret': 'c', 'params': {'state': 's'}})
        assert (await store.peek_pending('p1'))['csrf_secret'] == 'c'
        assert (await store.pop_pending('p1'))['pending_id'] == 'p1'
        assert await store.pop_pending('p1') is None
    asyncio.run(scenario())


def test_mysql_store_put_and_get_client_roundtrips_json_columns():
    db = _FakeDb()
    store = OAuthStoreMySQL(db_factory=db, prefix='oauth_')

    async def scenario():
        await store.put_client({'client_id': 'c1', 'client_name': 'Claude',
                                'redirect_uris': ['https://claude.ai/api/mcp/auth_callback'],
                                'grant_types': ['authorization_code'], 'response_types': ['code'],
                                'contacts': ['a@b.c'], 'scope': 'read', 'client_secret': 's',
                                'source': 'dcr', 'extra': {'k': 'v'}, 'created_at': 42})
        db.next_row = {'client_id': 'c1', 'client_name': 'Claude', 'client_uri': None,
                       'logo_uri': None, 'contacts_json': json.dumps(['a@b.c']), 'tos_uri': None,
                       'policy_uri': None, 'jwks_uri': None, 'jwks_json': None,
                       'software_id': None, 'software_version': None, 'application_type': None,
                       'token_endpoint_auth_method': 'none', 'grant_types_json': json.dumps(['authorization_code']),
                       'response_types_json': json.dumps(['code']), 'scope': 'read',
                       'redirect_uris_json': json.dumps(['https://claude.ai/api/mcp/auth_callback']),
                       'client_secret': 's', 'client_secret_expires_at': None,
                       'client_id_issued_at': None, 'source': 'dcr', 'extra_json': json.dumps({'k': 'v'}),
                       'created_at': 42}
        fetched = await store.get_client('c1')
        assert fetched['redirect_uris'] == ['https://claude.ai/api/mcp/auth_callback']
        assert fetched['contacts'] == ['a@b.c'] and fetched['extra'] == {'k': 'v'}
        assert 'redirect_uris_json' not in fetched
    asyncio.run(scenario())


def test_mysql_consume_code_second_call_is_none_on_rowcount_zero():
    db = _FakeDb()
    store = OAuthStoreMySQL(db_factory=db, prefix='oauth_')

    async def scenario():
        db.next_row = {'code_hash': 'h', 'client_id': 'c1', 'redirect_uri': 'https://x/cb',
                       'redirect_uri_provided_explicitly': 1, 'code_challenge': 'ch',
                       'scopes_json': json.dumps(['read']), 'resource': None, 'subject': 'u1',
                       'user_json': json.dumps({'id': 'u1'}), 'expires_at': 999, 'created_at': 1}
        db.rowcounts = [1]
        first = await store.consume_code('h')
        assert first['scopes'] == ['read'] and first['redirect_uri_provided_explicitly'] is True
        db.next_row = None
        assert await store.consume_code('h') is None
    asyncio.run(scenario())


def test_memory_rotate_token_is_compare_and_set():
    async def scenario():
        store = oauth_store_new_memory()
        await store.put_token({'token_hash': 'r1', 'kind': 'refresh', 'family_id': 'f1',
                               'generation': 1, 'state': 'active', 'scopes': ['read']})
        assert await store.rotate_token('r1', 'r2') is True
        assert (await store.get_token('r1'))['state'] == 'rotated'
        assert (await store.get_token('r1'))['replaced_by'] == 'r2'
        assert await store.rotate_token('r1', 'r3') is False  # already rotated: lost the race
        assert await store.rotate_token('nope', 'r3') is False
    asyncio.run(scenario())


def test_memory_consume_code_sets_family_atomically():
    async def scenario():
        store = oauth_store_new_memory()
        await store.put_code({'code_hash': 'h1', 'client_id': 'c1', 'scopes': ['read']})
        first = await store.consume_code('h1', 'fam-1')
        assert first['used'] is False and first['family_id'] == 'fam-1'
        second = await store.consume_code('h1', 'fam-2')
        assert second['used'] is True and second['family_id'] == 'fam-1'  # winner's family kept
        assert await store.is_family_revoked('fam-1') is False
        await store.mark_family_revoked('fam-1')
        assert await store.is_family_revoked('fam-1') is True
    asyncio.run(scenario())


def test_mysql_rotate_token_rowcount_zero_means_lost_race():
    db = _FakeDb()
    store = OAuthStoreMySQL(db_factory=db, prefix='oauth_')

    async def scenario():
        db.rowcounts = [1]
        assert await store.rotate_token('r1', 'r2') is True
        sql, args = db.executed[-1]
        assert "AND state = 'active'" in sql and args == ('r2', 'r1')
        db.rowcounts = [0]
        assert await store.rotate_token('r1', 'r3') is False
    asyncio.run(scenario())


def test_mysql_consume_code_rowcount_zero_is_replay_with_winner_family():
    db = _FakeDb()
    store = OAuthStoreMySQL(db_factory=db, prefix='oauth_')
    base = {'code_hash': 'h1', 'client_id': 'c1', 'redirect_uri': 'https://x/cb',
            'redirect_uri_provided_explicitly': 1, 'code_challenge': 'ch',
            'scopes_json': json.dumps(['read']), 'resource': None, 'subject': 'u1',
            'user_json': json.dumps({'id': 'u1'}), 'expires_at': 999, 'created_at': 1}
    db.next_rows = [{**base, 'used': 0, 'family_id': None},
                    {**base, 'used': 1, 'family_id': 'fam-winner'}]
    db.rowcounts = [1, 0, 1]  # SELECT, UPDATE ... WHERE used = 0 loses, FOR UPDATE re-read

    async def scenario():
        record = await store.consume_code('h1', 'fam-loser')
        assert record['used'] is True and record['family_id'] == 'fam-winner'
        sql, args = db.executed[1]
        assert 'SET used = 1, `family_id` = %s' in sql and 'AND used = 0' in sql
        assert args == ('fam-loser', 'h1')
        # The winner is read back as a current read, not the snapshot.
        assert 'FOR UPDATE' in db.executed[2][0]
    asyncio.run(scenario())


def test_mysql_consume_code_rowcount_zero_row_vanished_is_none():
    """The loser re-read finds no row (swept between UPDATE and re-read) — None, not a stale hit."""
    db = _FakeDb()
    store = OAuthStoreMySQL(db_factory=db, prefix='oauth_')
    base = {'code_hash': 'h1', 'client_id': 'c1', 'redirect_uri': 'https://x/cb',
            'redirect_uri_provided_explicitly': 1, 'code_challenge': 'ch',
            'scopes_json': json.dumps(['read']), 'resource': None, 'subject': 'u1',
            'user_json': json.dumps({'id': 'u1'}), 'expires_at': 999, 'created_at': 1}
    db.next_rows = [{**base, 'used': 0, 'family_id': None}, None]
    db.rowcounts = [1, 0, 1]

    async def scenario():
        assert await store.consume_code('h1', 'fam-loser') is None
        assert 'FOR UPDATE' in db.executed[2][0]
    asyncio.run(scenario())


def test_mysql_family_marker_roundtrip():
    db = _FakeDb()
    store = OAuthStoreMySQL(db_factory=db, prefix='oauth_')

    async def scenario():
        await store.mark_family_revoked('fam-1')
        sql, args = db.executed[-1]
        assert 'INSERT INTO `oauth_families`' in sql and args[0] == 'fam-1'
        db.next_row = {'family_id': 'fam-1', 'revoked_at': 42}
        assert await store.is_family_revoked('fam-1') is True
        db.next_row = None
        assert await store.is_family_revoked('fam-2') is False
    asyncio.run(scenario())


def test_memory_sweep_expired_keeps_live_and_unbounded_tokens():
    async def scenario():
        store = oauth_store_new_memory()
        await store.put_code({'code_hash': 'old', 'expires_at': 100})
        await store.put_code({'code_hash': 'live', 'expires_at': 10000})
        await store.put_pending({'pending_id': 'old-p', 'expires_at': 100})
        await store.put_token({'token_hash': 'old-t', 'expires_at': 100, 'family_id': 'fam-old'})
        await store.put_token({'token_hash': 'live-t', 'expires_at': 10000, 'family_id': 'fam-live'})
        await store.put_token({'token_hash': 'open-t', 'expires_at': None, 'family_id': 'fam-open'})
        store._revoked_families = {'fam-old': 100, 'fam-live': 100, 'fam-open': 100,
                                   'fam-recent': 4500}
        counts = await store.sweep_expired(now=5000, family_grace=3600)
        assert counts == {'codes': 1, 'pending': 1, 'tokens': 1, 'families': 1}
        assert list(store._codes) == ['live'] and list(store._pending) == []
        assert sorted(store._tokens) == ['live-t', 'open-t']
        # Old marker with only expired tokens goes; live / NULL-expiry families keep theirs.
        assert sorted(store._revoked_families) == ['fam-live', 'fam-open', 'fam-recent']
    asyncio.run(scenario())


def test_mysql_sweep_expired_aliased_family_delete():
    db = _FakeDb()
    db.rowcounts = [1, 1, 1, 1]
    store = OAuthStoreMySQL(db_factory=db, prefix='oauth_')

    async def scenario():
        counts = await store.sweep_expired(now=500, family_grace=3600)
        assert counts == {'codes': 1, 'pending': 1, 'tokens': 1, 'families': 1}
        assert 'WHERE expires_at <= %s' in db.executed[0][0]
        assert 'expires_at IS NOT NULL AND expires_at <= %s' in db.executed[2][0]
        family_sql, family_args = db.executed[3]
        assert 'DELETE f FROM `oauth_families` f' in family_sql
        assert 't.family_id = f.family_id' in family_sql
        assert '(t.expires_at IS NULL OR t.expires_at > %s)' in family_sql
        assert family_args == (500 - 3600, 500)
    asyncio.run(scenario())


# ── implementation details ──

class _FakeDb:
    """Minimal async cursor factory: records SQL, replays one row and a rowcount queue."""

    def __init__(self):
        self.next_row = None
        self.next_rows = []
        self.rowcounts = []
        self.executed = []

    def __call__(self):
        return _FakeCursor(self)

    def pop_rowcount(self):
        return self.rowcounts.pop(0) if self.rowcounts else 1


class _FakeCursor:
    def __init__(self, db):
        self._db = db
        self.rowcount = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def execute(self, sql, args=None):
        self._db.executed.append((sql, args))
        self.rowcount = self._db.pop_rowcount()

    async def fetchone(self):
        if self._db.next_rows:
            return self._db.next_rows.pop(0)
        return self._db.next_row

    async def fetchall(self):
        return self._db.next_rows
