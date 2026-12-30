"""Live MySQL checks for oauth_store: round-trips and 50x two-connection races.

Skipped without a database: start a disposable container, e.g.

    docker run -d --name oauthkit-mysql -p 3339:3306 -e MYSQL_ROOT_PASSWORD=rootpw \\
        -e MYSQL_DATABASE=oauthkit --default-authentication-plugin=mysql_native_password mysql:8.0

The tables are emptied, so only a database named `oauthkit` or `*_test` is accepted. Env: OAUTH_LIVE_HOST / OAUTH_LIVE_PORT / OAUTH_LIVE_DB /
OAUTH_LIVE_USER / OAUTH_LIVE_PASSWORD (defaults: 127.0.0.1:3339 oauthkit root/rootpw).
"""
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio
import json
import os
import time
import uuid

import pytest

from clacoto_tools.oauth_.oauth_provider import oauth_provider_new
from clacoto_tools.oauth_.oauth_store import oauth_ddl, oauth_store_new_mysql, oauth_token_hash

try:
    import aiomysql
    from aiomysql import DictCursor
except ImportError:  # pragma: no cover - the mysql extra is not installed
    aiomysql = None

HOST = os.environ.get('OAUTH_LIVE_HOST', '127.0.0.1')
PORT = int(os.environ.get('OAUTH_LIVE_PORT', '3339'))
DATABASE = os.environ.get('OAUTH_LIVE_DB', 'oauthkit')
USER = os.environ.get('OAUTH_LIVE_USER', 'root')
PASSWORD = os.environ.get('OAUTH_LIVE_PASSWORD', 'rootpw')
TABLES = ('oauth_clients', 'oauth_codes', 'oauth_tokens', 'oauth_pending', 'oauth_families')


class _DbCM:
    """Cursor context manager matching `mysql_get_db_async`'s API, over an aiomysql pool."""

    def __init__(self, pool, autocommit):
        self._pool = pool
        self._autocommit = autocommit

    async def __aenter__(self):
        self._conn = await self._pool.acquire()
        self._cursor = await self._conn.cursor(DictCursor)
        return self._cursor

    async def __aexit__(self, exc_type, *exc):
        try:
            if not self._autocommit:
                if exc_type is None:
                    await self._conn.commit()
                else:
                    await self._conn.rollback()
        finally:
            await self._cursor.close()
            self._pool.release(self._conn)


def _factory(pool, autocommit=True):
    def make():
        return _DbCM(pool, autocommit)
    return make


async def _make_pool(autocommit=True):
    return await aiomysql.create_pool(host=HOST, port=PORT, db=DATABASE, user=USER,
                                      password=PASSWORD, autocommit=autocommit,
                                      cursorclass=DictCursor, minsize=1, maxsize=10,
                                      connect_timeout=3)


def _database_check(name):
    """The run empties the tables: refuse a database that is not a test one."""
    if name != 'oauthkit' and not name.endswith('_test'):
        raise RuntimeError(f'OAUTH_LIVE_DB={name!r}: this run empties the oauth tables, '
                           'use a database named oauthkit or *_test.')


def test_only_a_test_database_is_emptied():
    _database_check('oauthkit')
    _database_check('shop_test')
    for name in ('shop', 'test_shop_prod', ''):
        with pytest.raises(RuntimeError, match='empties'):
            _database_check(name)


async def _open_pool(autocommit=True):
    _database_check(DATABASE)
    if aiomysql is None:
        pytest.skip('aiomysql not available')
    try:
        pool = await _make_pool(autocommit)
    except Exception as err:  # noqa: BLE001 - no server on the port: skip the whole module
        pytest.skip(f'no live MySQL at {HOST}:{PORT}: {err}')
    async with pool.acquire() as conn:
        async with conn.cursor() as cursor:
            for statement in oauth_ddl():
                await cursor.execute(statement)
            await conn.commit()
    async with pool.acquire() as conn:
        async with conn.cursor() as cursor:
            for table in TABLES:
                await cursor.execute(f'TRUNCATE TABLE `{table}`')
            await conn.commit()
    return pool


async def _close_pool(pool):
    pool.close()
    await pool.wait_closed()


def _live(fn):
    """Run an `async def fn(pool)` in one event loop, with a fresh, emptied database."""
    def wrapper():
        async def scenario():
            pool = await _open_pool()
            try:
                await fn(pool)
            finally:
                await _close_pool(pool)
        asyncio.run(scenario())
    return wrapper


def _store(pool, autocommit=True):
    return oauth_store_new_mysql(db_factory=_factory(pool, autocommit))


def _code_record(code_hash, **overrides):
    record = {'code_hash': code_hash, 'client_id': 'c1', 'redirect_uri': 'https://x/cb',
              'redirect_uri_provided_explicitly': True, 'code_challenge': 'ch',
              'scopes': ['read'], 'resource': None, 'subject': 'u1',
              'user': {'id': 'u1'}, 'used': False, 'family_id': None,
              'expires_at': int(time.time()) + 3600, 'created_at': int(time.time())}
    record.update(overrides)
    return record


def _token_record(token_hash, kind='refresh', family_id='fam-1', **overrides):
    record = {'token_hash': token_hash, 'kind': kind, 'client_id': 'c1', 'subject': 'u1',
              'user': {'id': 'u1'}, 'scopes': ['read'], 'resource': None,
              'expires_at': int(time.time()) + 3600, 'family_id': family_id,
              'generation': 1, 'state': 'active', 'replaced_by': None,
              'created_at': int(time.time())}
    record.update(overrides)
    return record


@_live
async def test_live_roundtrip_client_code_token_pending_family(pool):
    store = _store(pool)
    await store.put_client({'client_id': 'c1', 'redirect_uris': ['https://x/cb'],
                            'scope': 'read', 'source': 'dcr', 'extra': {},
                            'created_at': int(time.time())})
    assert (await store.get_client('c1'))['redirect_uris'] == ['https://x/cb']
    await store.put_code(_code_record('h-code'))
    assert (await store.get_code('h-code'))['scopes'] == ['read']
    assert (await store.consume_code('h-code', 'fam-1'))['used'] is False
    assert (await store.consume_code('h-code', 'fam-2'))['used'] is True
    await store.put_token(_token_record('h-tok', kind='access'))
    assert (await store.get_token('h-tok'))['state'] == 'active'
    assert await store.rotate_token('h-tok', 'h-next') is True
    assert (await store.get_token('h-tok'))['replaced_by'] == 'h-next'
    await store.put_pending({'pending_id': 'p1', 'csrf_secret': 's', 'client_id': 'c1',
                             'params': {'state': 'st'}, 'expires_at': int(time.time()) + 300,
                             'created_at': int(time.time())})
    assert (await store.pop_pending('p1'))['params'] == {'state': 'st'}
    assert await store.pop_pending('p1') is None
    await store.mark_family_revoked('fam-1')
    assert await store.is_family_revoked('fam-1') is True
    assert await store.is_family_revoked('fam-other') is False


async def _race_consume(pool, autocommit, iterations=50):
    store_a, store_b = _store(pool, autocommit), _store(pool, autocommit)
    winners = 0
    for _ in range(iterations):
        code_hash = uuid.uuid4().hex
        await store_a.put_code(_code_record(code_hash))
        first, second = await asyncio.gather(
            store_a.consume_code(code_hash, 'fam-a'), store_b.consume_code(code_hash, 'fam-b'))
        assert first is not None and second is not None
        outcomes = sorted([first, second], key=lambda record: record['used'])
        assert outcomes[0]['used'] is False and outcomes[1]['used'] is True, outcomes
        assert outcomes[1]['family_id'] == outcomes[0]['family_id'], outcomes
        winners += 1
    return winners


@_live
async def test_live_consume_code_race_autocommit_50(pool):
    assert await _race_consume(pool, autocommit=True) == 50


@_live
async def test_live_consume_code_race_open_transaction_50(pool):
    # The snapshot trap: an open transaction re-SELECTs the pre-UPDATE row, so the
    # loser must still come back used=True with the winner's family (FOR UPDATE).
    pool_tx = await _make_pool(autocommit=False)
    try:
        assert await _race_consume(pool_tx, autocommit=False) == 50
    finally:
        pool_tx.close()
        await pool_tx.wait_closed()


@_live
async def test_live_rotate_token_race_50(pool):
    store_a, store_b = _store(pool), _store(pool)
    for _ in range(50):
        token_hash = uuid.uuid4().hex
        await store_a.put_token(_token_record(token_hash))
        results = await asyncio.gather(store_a.rotate_token(token_hash, 'next-a'),
                                       store_b.rotate_token(token_hash, 'next-b'))
        assert sorted(results) == [False, True], results
    print('rotate_token race: exactly one True, 50/50')


@_live
async def test_live_pop_pending_race_50(pool):
    store_a, store_b = _store(pool), _store(pool)
    for _ in range(50):
        pending_id = uuid.uuid4().hex
        await store_a.put_pending({'pending_id': pending_id, 'csrf_secret': 's',
                                   'client_id': 'c1', 'params': {'state': 'st'},
                                   'expires_at': int(time.time()) + 300,
                                   'created_at': int(time.time())})
        results = await asyncio.gather(store_a.pop_pending(pending_id),
                                       store_b.pop_pending(pending_id))
        assert sum(result is not None for result in results) == 1, results
    print('pop_pending race: exactly one got it, 50/50')


@_live
async def test_live_provider_code_and_refresh_exchange_races(pool):
    provider = oauth_provider_new('https://mcp.example.test', _store(pool),
                                  login_user=lambda request: {'id': 'user-1'},
                                  allowed_scopes=['read'],
                                  resource_urls=['https://mcp.example.test/mcp'])
    pairs = 0
    for _ in range(50):
        plain = uuid.uuid4().hex
        await provider.store.put_code(_code_record(oauth_token_hash(plain)))
        loaded = await provider.load_authorization_code(_client_for(provider), plain)
        assert loaded is not None
        results = await asyncio.gather(
            provider.exchange_authorization_code(_client_for(provider), loaded),
            provider.exchange_authorization_code(_client_for(provider), loaded),
            return_exceptions=True)
        won = sum(1 for r in results if hasattr(r, 'access_token'))
        assert won <= 1, results
        pairs += won
    print(f'provider code exchange race: at most one pair per code, {pairs} pairs in 50 races')

    pairs = 0
    for _ in range(50):
        refresh_plain = uuid.uuid4().hex
        await provider.store.put_token(_token_record(oauth_token_hash(refresh_plain),
                                                     family_id=uuid.uuid4().hex))
        loaded = await provider.load_refresh_token(_client_for(provider), refresh_plain)
        assert loaded is not None
        results = await asyncio.gather(
            provider.exchange_refresh_token(_client_for(provider), loaded, ['read']),
            provider.exchange_refresh_token(_client_for(provider), loaded, ['read']),
            return_exceptions=True)
        # One winner mints, the loser revokes the family — if the loser's revoke
        # lands before the winner's mint re-check, both end invalid_grant.
        won = sum(1 for r in results if hasattr(r, 'access_token'))
        assert won <= 1, results
        pairs += won
    print(f'provider refresh exchange race: at most one pair per token, {pairs} pairs in 50 races')


def _client_for(provider):
    from mcp.shared.auth import OAuthClientInformationFull
    return OAuthClientInformationFull(client_id='c1',
                                      redirect_uris=['https://x/cb'],
                                      token_endpoint_auth_method='none',
                                      grant_types=['authorization_code', 'refresh_token'],
                                      response_types=['code'])


@_live
async def test_live_sweep_expired(pool):
    now = int(time.time())
    store = _store(pool)
    await store.put_code(_code_record('old-code', expires_at=now - 10))
    await store.put_code(_code_record('live-code', expires_at=now + 1000))
    await store.put_pending({'pending_id': 'old-p', 'csrf_secret': 's', 'client_id': 'c1',
                             'params': {}, 'expires_at': now - 10, 'created_at': now})
    await store.put_token(_token_record('old-tok', expires_at=now - 10, family_id='fam-old'))
    await store.put_token(_token_record('live-tok', expires_at=now + 1000, family_id='fam-live'))
    await store.put_token(_token_record('open-tok', expires_at=None, family_id='fam-open'))
    async with pool.acquire() as conn:
        async with conn.cursor() as cursor:
            for family_id in ('fam-old', 'fam-live', 'fam-open'):
                await cursor.execute('INSERT INTO `oauth_families` VALUES (%s, %s)',
                                     (family_id, now - 7200))
            await conn.commit()
    counts = await store.sweep_expired(now=now)
    assert counts == {'codes': 1, 'pending': 1, 'tokens': 1, 'families': 1}, counts
    assert (await store.get_code('live-code')) is not None
    assert await store.is_family_revoked('fam-live') is True
    assert await store.is_family_revoked('fam-open') is True  # NULL-expiry token lives on
    assert await store.is_family_revoked('fam-old') is False
    print('live sweep counts:', counts)
