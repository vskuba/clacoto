"""Tests for tests_panel: client, session cache per run and panel port — without network.

No live panel: login is stubbed by a fake uvicorn_panel_login, and cookie aliveness
by a fake client with a scripted response code. Real httpx
is created only to check its settings and closed on the spot.
"""
import asyncio
import types

import pytest

import clacoto.tests_.tests_panel as panel


# ————— client —————


def test_client_does_not_follow_redirects():
    """The panel refuses with a redirect to login; a client following the redirect goes green in vain."""
    client = panel.tests_panel_client(base_url='http://127.0.0.1:9')
    try:
        assert client.follow_redirects is False
        assert client.timeout.read == panel.TESTS_PANEL_TIMEOUT
    finally:
        _close(client)


def test_client_passes_cookies_and_base_url_through():
    """Cookies and address reach httpx as given; without cookies — an anonymous client."""
    client = panel.tests_panel_client(cookies={'session': 'abc'}, base_url='http://127.0.0.1:9')
    try:
        assert client.cookies.get('session') == 'abc'
        assert str(client.base_url).rstrip('/') == 'http://127.0.0.1:9'
    finally:
        _close(client)


def test_client_timeout_override(monkeypatch):
    """A long handle is called with its own timeout; zero — means the constant default."""
    client = panel.tests_panel_client(timeout=5.0)
    try:
        assert client.timeout.read == 5.0
    finally:
        _close(client)


# ————— login and session cache —————


def test_first_login_enters_once_and_caches(sessions, monkeypatch):
    """First login — one uvicorn_panel_login per "address, login" pair; the cookie in the cache."""
    logins: list = []
    monkeypatch.setattr(panel, 'uvicorn_panel_login', _fake_login(logins))
    monkeypatch.setattr(panel, 'tests_panel_client', _no_client)

    cookies = asyncio.run(panel.tests_panel_login('admin', 'pw', base_url='http://p:8000'))

    assert cookies == {'sid': 'fresh1'}
    assert logins == [('http://p:8000', 'admin', 'pw')]
    assert sessions[('http://p:8000', 'admin')] == cookies


def test_live_session_reused_without_relogin(sessions, monkeypatch):
    """Cookie in the cache and probe answers 200 — do not repeat login, save 309 ms."""
    sessions[('http://p:8000', 'admin')] = {'sid': 'old'}
    logins: list = []
    seen = {'probes': []}
    monkeypatch.setattr(panel, 'uvicorn_panel_login', _fake_login(logins))
    monkeypatch.setattr(panel, 'tests_panel_client', _probe_client(200, seen))

    cookies = asyncio.run(panel.tests_panel_login('admin', 'pw', base_url='http://p:8000'))

    assert cookies == {'sid': 'old'} and logins == []
    assert seen == {'probes': ['/auth/me'], 'cookies': {'sid': 'old'}}


def test_dead_session_triggers_relogin(sessions, monkeypatch):
    """Probe answered not 200 — the session is dead, log in again and refresh the cache."""
    sessions[('http://p:8000', 'admin')] = {'sid': 'stale'}
    logins: list = []
    monkeypatch.setattr(panel, 'uvicorn_panel_login', _fake_login(logins))
    monkeypatch.setattr(panel, 'tests_panel_client', _probe_client(401, {'probes': []}))

    cookies = asyncio.run(panel.tests_panel_login('admin', 'pw', base_url='http://p:8000'))

    assert logins == [('http://p:8000', 'admin', 'pw')]
    assert cookies == {'sid': 'fresh1'}
    assert sessions[('http://p:8000', 'admin')] == {'sid': 'fresh1'}


def test_probe_route_is_overridable(sessions, monkeypatch):
    """The cheap check handle can be changed by argument — the scripted path arrived."""
    sessions[('http://x:1', 'u')] = {'sid': 's'}
    seen = {'probes': []}
    monkeypatch.setattr(panel, 'tests_panel_client', _probe_client(200, seen))

    asyncio.run(panel.tests_panel_login('u', 'p', base_url='http://x:1', probe='/whoami'))

    assert seen['probes'] == ['/whoami']


def test_each_url_and_login_cached_separately(sessions, monkeypatch):
    """"Address, login" pairs — different keys: the third same login from the cache, not anew."""
    logins: list = []
    monkeypatch.setattr(panel, 'uvicorn_panel_login', _fake_login(logins))
    monkeypatch.setattr(panel, 'tests_panel_client', _probe_client(200, {'probes': []}))

    async def scenario():
        return (await panel.tests_panel_login('root', 'pw1', base_url='http://p:1'),
                await panel.tests_panel_login('admin', 'pw2', base_url='http://p:1'),
                await panel.tests_panel_login('root', 'pw1', base_url='http://p:1'))

    first, _second, third = asyncio.run(scenario())

    assert logins == [('http://p:1', 'root', 'pw1'), ('http://p:1', 'admin', 'pw2')]
    assert third == first == {'sid': 'fresh1'}


def test_forget_drops_cached_sessions(sessions, monkeypatch):
    """Forgotten sessions — again one login: one-off scripts need a clean start."""
    logins: list = []
    monkeypatch.setattr(panel, 'uvicorn_panel_login', _fake_login(logins))

    asyncio.run(panel.tests_panel_login('u', 'p', base_url='http://p:1'))
    panel.tests_panel_forget()
    assert sessions == {}
    asyncio.run(panel.tests_panel_login('u', 'p', base_url='http://p:1'))

    assert len(logins) == 2


def test_default_url_comes_from_constant(sessions, monkeypatch):
    """Without base_url — the address from TESTS_PANEL_URL: env is read once per run."""
    monkeypatch.setattr(panel, 'TESTS_PANEL_URL', 'http://localhost:8123')
    logins: list = []
    monkeypatch.setattr(panel, 'uvicorn_panel_login', _fake_login(logins))

    asyncio.run(panel.tests_panel_login('u', 'p'))

    assert logins == [('http://localhost:8123', 'u', 'p')]
    assert ('http://localhost:8123', 'u') in sessions


# ————— client with session —————


def test_as_returns_client_carrying_session_cookies(sessions, monkeypatch):
    """tests_panel_as = login + client: the account cookies reached httpx."""
    monkeypatch.setattr(panel, 'uvicorn_panel_login', _fake_login([]))
    made: dict = {}

    def fake_client(cookies=None, base_url='', timeout=0):
        made.update(cookies=cookies, base_url=base_url)
        return types.SimpleNamespace(role='client')

    monkeypatch.setattr(panel, 'tests_panel_client', fake_client)

    client = asyncio.run(panel.tests_panel_as('op', 'pw', base_url='http://p:1'))

    assert client.role == 'client'
    assert made == {'cookies': {'sid': 'fresh1'}, 'base_url': 'http://p:1'}


# ————— panel port —————


def test_port_from_urls_with_port():
    """Port from an address with a port — both with and without a path: the path after the port does not interfere."""
    assert panel.tests_panel_port('http://127.0.0.1:8000') == 8000
    assert panel.tests_panel_port('http://panel.local:8123/api') == 8123


def test_port_from_default_constant(monkeypatch):
    """Without args — the port of the installation the run walks into."""
    monkeypatch.setattr(panel, 'TESTS_PANEL_URL', 'http://localhost:8000')

    assert panel.tests_panel_port() == 8000


def test_port_falls_back_to_80_when_url_has_no_port():
    assert panel.tests_panel_port('https://panel.example.com') == 80


# ————— helpers —————


@pytest.fixture
def sessions(monkeypatch):
    """Fresh session cache per test: file order must not decide whether "before" logged in."""
    store: dict = {}
    monkeypatch.setattr(panel, '_sessions', store)

    return store


def _close(client):
    """The docstring promises an unclosed client — we close it here, manually."""
    async def drain():
        await client.aclose()

    asyncio.run(drain())


def _fake_login(calls):
    """uvicorn_panel_login stub: remembers calls, gives a fresh cookie for each."""
    async def login(url, username, password):
        calls.append((url, username, password))
        return {'sid': f'fresh{len(calls)}'}

    return login


def _probe_client(status, seen):
    """Client factory for the aliveness check: get() remembers the route and returns status."""
    def client(cookies=None, base_url='', timeout=0):
        seen['cookies'] = cookies

        class _Http:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def get(self, probe):
                seen['probes'].append(probe)
                return types.SimpleNamespace(status_code=status)

        return _Http()

    return client


def _no_client(cookies=None, base_url='', timeout=0):
    raise AssertionError('there must be no client at the first login')
