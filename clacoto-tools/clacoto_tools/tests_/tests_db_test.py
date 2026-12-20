"""Tests for tests_db: database address substitution, pinning on the module, cleanup order — without network and without .env.

Nothing live here: DNS is stubbed, .env layers are substituted with fake modules,
background tasks — pure asyncio. So the tests run both in a container and on the host.
"""
import asyncio
import os
import socket
import sys
import types

import clacoto_tools.tests_.tests_db as db


# ————— address —————


def test_reachable_swaps_host_when_name_does_not_resolve(monkeypatch):
    """A compose name does not resolve on the host — the 127.0.0.1 address and the published port step in."""
    monkeypatch.setattr(db, 'tests_db_env_load', lambda: None)
    monkeypatch.setattr(socket, 'getaddrinfo', _never_resolves)
    monkeypatch.setenv('MYSQL_HOST', 'app_mysql')
    monkeypatch.setenv('MYSQL_PORT_HOST', '33071')

    assert db.tests_db_reachable() is True
    assert os.environ['MYSQL_HOST'] == '127.0.0.1'
    assert os.environ['MYSQL_PORT'] == '33071'


def test_reachable_keeps_address_when_name_resolves(monkeypatch):
    """In a container the name resolves — substitute nothing, answer False."""
    monkeypatch.setattr(db, 'tests_db_env_load', lambda: None)
    monkeypatch.setattr(socket, 'getaddrinfo', _resolves)
    monkeypatch.setenv('MYSQL_HOST', 'app_mysql')
    monkeypatch.delenv('MYSQL_PORT', raising=False)

    assert db.tests_db_reachable() is False
    assert os.environ['MYSQL_HOST'] == 'app_mysql'
    assert 'MYSQL_PORT' not in os.environ


def test_reachable_falls_to_default_port_without_published_one(monkeypatch):
    """No published port (MYSQL_PORT_HOST) — the default from the argument is taken."""
    monkeypatch.setattr(db, 'tests_db_env_load', lambda: None)
    monkeypatch.setattr(socket, 'getaddrinfo', _never_resolves)
    monkeypatch.delenv('MYSQL_PORT_HOST', raising=False)

    assert db.tests_db_reachable(default_port='3308') is True
    assert os.environ['MYSQL_PORT'] == '3308'


def test_reachable_pins_module_address_too(monkeypatch):
    """The same address is pinned on the already imported module, not only in env."""
    module = types.SimpleNamespace(host='mysql', port=3306)
    monkeypatch.setitem(sys.modules, 'clacoto_tools.mysql_.mysql_', module)
    monkeypatch.setattr(db, 'tests_db_env_load', lambda: None)
    monkeypatch.setattr(socket, 'getaddrinfo', _never_resolves)
    monkeypatch.setenv('MYSQL_PORT_HOST', '33071')

    assert db.tests_db_reachable() is True
    assert (module.host, module.port) == ('127.0.0.1', 33071)


# ————— pinning on the module —————


def test_pin_writes_host_and_numeric_port(monkeypatch):
    """A module already reading the address at import gets the new address as a number."""
    module = types.SimpleNamespace(host='mysql', port=3306)
    monkeypatch.setitem(sys.modules, 'clacoto_tools.mysql_.mysql_', module)

    db.tests_db_pin('127.0.0.1', '33071')

    assert module.host == '127.0.0.1'
    assert isinstance(module.port, int)
    assert module.port == 33071


def test_pin_silent_when_db_module_not_imported(monkeypatch):
    """The database module is not in sys.modules yet — pinning is silently skipped, no crash."""
    monkeypatch.delitem(sys.modules, 'clacoto_tools.mysql_.mysql_', raising=False)

    db.tests_db_pin('127.0.0.1', '3306')


# ————— .env layers —————


def test_env_load_lays_both_layers_in_order(monkeypatch):
    """First .env, then .env.local over it, both over the environment — as in config.config."""
    calls: list = []
    dotenv = types.ModuleType('dotenv')
    dotenv.load_dotenv = lambda path, override: calls.append((path, override))
    cfg = types.ModuleType('clacoto_tools.config_.config_')
    cfg.ENV_PATH, cfg.ENV_LOCAL_PATH = '/inst/.env', '/inst/.env.local'
    monkeypatch.setitem(sys.modules, 'dotenv', dotenv)
    monkeypatch.setitem(sys.modules, 'clacoto_tools.config_.config_', cfg)

    db.tests_db_env_load()

    assert calls == [('/inst/.env', True), ('/inst/.env.local', True)]


def test_env_load_silent_without_dotenv(monkeypatch):
    """A suite that does not need python-dotenv is not obliged to install it."""
    monkeypatch.setitem(sys.modules, 'dotenv', None)

    db.tests_db_env_load()


# ————— cleanup —————


def test_after_stops_tasks_before_pool_close(monkeypatch):
    """First background tasks, then pool: the other way — the suite hangs, see the module docstring."""
    order: list = []

    async def fake_stop():
        order.append('tasks')

    async def fake_close():
        order.append('pool')

    pool = types.ModuleType('clacoto_tools.mysql_.mysql_')
    pool.mysql_pool_close = fake_close
    monkeypatch.setitem(sys.modules, 'clacoto_tools.mysql_.mysql_', pool)
    monkeypatch.setattr(db, 'tests_db_tasks_stop', fake_stop)

    asyncio.run(db.tests_db_after())

    assert order == ['tasks', 'pool']


def test_tasks_stop_cancels_and_awaits_background_tasks():
    """Cancelled tasks are waited out on the spot: no whistle after a green suite."""
    async def scenario():
        async def idle():
            await asyncio.sleep(3600)

        tasks = [asyncio.ensure_future(idle()) for _ in range(3)]
        await asyncio.sleep(0)  # the tasks managed to start and sit in await
        await db.tests_db_tasks_stop()
        return tasks

    tasks = asyncio.run(scenario())
    assert len(tasks) == 3 and all(task.cancelled() for task in tasks)


def test_tasks_stop_silent_when_nothing_to_cancel():
    """No background — cleanup invents nothing and does not hang."""
    async def scenario():
        await db.tests_db_tasks_stop()
        return 'reached'

    assert asyncio.run(scenario()) == 'reached'


# ————— helpers —————


def _never_resolves(host, port=None, **kwargs):
    raise socket.gaierror('name does not resolve')


def _resolves(host, port=None, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (host, 0))]
