"""Tests of `uvicorn_panel`: the address from compose, JSON login and auto re-login on 401 — offline.

Docker and the panel are substituted: what is checked is the parsing of
`compose ps --format json` (states, ports, publishing), the priority of an explicit
`BASE_URL` and its ignoring with `root`, the login's format (JSON, not a form), the
refusal's text (the name is there — the password is not) and that a stale cookie is fixed
by the client itself, not by the caller.
"""
import asyncio
import json
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import clacoto_tools.config_.config_root as root_mod
import clacoto_tools.uvicorn_.uvicorn_panel as panel_mod
from clacoto_tools.uvicorn_.uvicorn_panel import UvicornPanelClient, uvicorn_panel_base, uvicorn_panel_login


# ————— the panel's address —————

def test_uvicorn_panel_base_prefers_explicit_url(monkeypatch):
    """BASE_URL is set — that is what we return, not going to compose; the trailing slash is cut."""
    monkeypatch.setattr(panel_mod, 'config_setting', lambda key, *a: 'http://panel.example/' if key == 'BASE_URL' else '')
    def boom(*a, **kw):
        raise AssertionError('reaching out to compose is forbidden')
    monkeypatch.setattr(subprocess, 'run', boom)
    assert asyncio.run(uvicorn_panel_base()) == 'http://panel.example'


def test_uvicorn_panel_base_takes_published_port(monkeypatch):
    """Without BASE_URL — the first published port of a raised uvicorn service."""
    monkeypatch.setattr(panel_mod, 'config_setting', lambda key, *a: '')
    rows = _compose_rows({'Service': 'app-uvicorn-1', 'State': 'running',
                          'Publishers': [{'PublishedPort': 8011, 'TargetPort': 80}]})
    _fake_compose(monkeypatch, rows)
    assert asyncio.run(uvicorn_panel_base()) == 'http://127.0.0.1:8011'


def test_uvicorn_panel_base_skips_stopped_and_zero_ports(monkeypatch):
    """A dead service and an unset port 0 — not an address: we take a living one with a real port."""
    monkeypatch.setattr(panel_mod, 'config_setting', lambda key, *a: '')
    rows = _compose_rows(
        {'Service': 'old-uvicorn-1', 'State': 'exited', 'Publishers': [{'PublishedPort': 8010}]},
        {'Service': 'app-uvicorn-1', 'State': 'running',
         'Publishers': [{'PublishedPort': 0}, {'PublishedPort': 8012}]})
    _fake_compose(monkeypatch, rows)
    assert asyncio.run(uvicorn_panel_base()) == 'http://127.0.0.1:8012'


def test_uvicorn_panel_base_ignores_non_uvicorn_by_default(monkeypatch):
    """Without an argument a uvicorn service is looked for: a neighboring nginx with a port is not the panel."""
    monkeypatch.setattr(panel_mod, 'config_setting', lambda key, *a: '')
    rows = _compose_rows(
        {'Service': 'nginx-1', 'State': 'running', 'Publishers': [{'PublishedPort': 80}]},
        {'Service': 'app-uvicorn-1', 'State': 'running', 'Publishers': [{'PublishedPort': 8011}]})
    _fake_compose(monkeypatch, rows)
    assert asyncio.run(uvicorn_panel_base()) == 'http://127.0.0.1:8011'


def test_uvicorn_panel_base_filters_by_service_and_port(monkeypatch):
    """The service/port arguments narrow the choice; a mismatched port — a skipped publication."""
    monkeypatch.setattr(panel_mod, 'config_setting', lambda key, *a: '')
    rows = _compose_rows(
        {'Service': 'app-uvicorn-1', 'State': 'running',
         'Publishers': [{'PublishedPort': 8011}, {'PublishedPort': 8099}]})
    _fake_compose(monkeypatch, rows)
    assert asyncio.run(uvicorn_panel_base(port='8099')) == 'http://127.0.0.1:8099'


def test_uvicorn_panel_base_raises_when_nothing_published(monkeypatch):
    """Not one raised service with a port — a ValueError with a hint about the container."""
    monkeypatch.setattr(panel_mod, 'config_setting', lambda key, *a: '')
    _fake_compose(monkeypatch, _compose_rows({'Service': 'x-uvicorn-1', 'State': 'exited',
                                              'Publishers': []}))
    with pytest.raises(ValueError) as e:
        asyncio.run(uvicorn_panel_base())
    assert 'is the container raised' in str(e.value)


def test_uvicorn_panel_base_with_root_ignores_own_base_url(monkeypatch):
    """With `root` one's own BASE_URL is not looked at: a neighbor is called by its checkout's port."""
    seen = []
    def settings(key, *a):
        seen.append(key)
        return 'http://my-own-panel:9000'
    monkeypatch.setattr(panel_mod, 'config_setting', settings)
    rows = _compose_rows({'Service': 'app-uvicorn-1', 'State': 'running',
                          'Publishers': [{'PublishedPort': 8013}]})
    _fake_compose(monkeypatch, rows)
    got = asyncio.run(uvicorn_panel_base(root='/other/checkout'))
    assert got == 'http://127.0.0.1:8013' and seen == []


def test_uvicorn_panel_login_posts_json_not_form(monkeypatch):
    """The panel's contract is a JSON body: a form-encode would give a 422 on correct input."""
    sent = _login_client(monkeypatch)
    got = asyncio.run(uvicorn_panel_login('http://p:1', 'admin', 'pw'))
    assert dict(got) == {'session': 'abc'}
    [(url, kw)] = sent
    assert url == 'http://p:1/auth/login'
    assert kw['json'] == {'username': 'admin', 'password': 'pw'}
    assert 'data' not in kw and 'files' not in kw


def test_uvicorn_panel_login_failure_names_user_hides_password(monkeypatch):
    """A refusal of the refusal: the address and the name — yes, the password — never."""
    _login_client(monkeypatch, status_code=401, text='nope')
    with pytest.raises(RuntimeError) as e:
        asyncio.run(uvicorn_panel_login('http://p:1', 'admin', 'secret-pw'))
    msg = str(e.value)
    assert 'http://p:1' in msg and 'admin' in msg and 'nope' in msg
    assert 'secret-pw' not in msg


# ————— the client with auto re-login —————

def test_uvicorn_panel_client_logs_in_with_env_credentials(monkeypatch):
    """A ready client: base cut, the cookie from the login, credentials from settings — on repeat."""
    async def fake_base(root=''):
        return 'http://127.0.0.1:8011/'
    monkeypatch.setattr(panel_mod, 'uvicorn_panel_base', fake_base)
    monkeypatch.setattr(panel_mod, 'config_setting',
                        lambda key, default='', root='': {'ADMIN_USERNAME': 'boss',
                                                          'ADMIN_PASSWORD': 'pw'}.get(key, default))
    monkeypatch.setattr(panel_mod, 'http_pool_transport',
                        lambda **kw: httpx.MockTransport(lambda r: httpx.Response(200)))
    logged = []
    async def fake_login(base, user, password):
        logged.append((base, user, password))
        cookies = httpx.Cookies()
        cookies.set('session', 'x')
        return cookies
    monkeypatch.setattr(panel_mod, 'uvicorn_panel_login', fake_login)

    async def go():
        client = await panel_mod.uvicorn_panel_client()
        await client.aclose()
        return client
    client = asyncio.run(go())
    assert logged == [('http://127.0.0.1:8011', 'boss', 'pw')]
    assert client._credentials == ('boss', 'pw')
    assert dict(client.cookies) == {'session': 'x'}


def test_uvicorn_panel_client_relogins_on_401_and_resends(monkeypatch):
    """The cookie died after a panel restart: 401 — log back in and repeat the same request."""
    seen = []
    def handler(request):
        seen.append(request.headers.get('cookie', ''))
        if 'session=' not in request.headers.get('cookie', ''):
            return httpx.Response(401)
        return httpx.Response(200, json={'ok': True})

    async def fake_login(base, user, password):
        cookies = httpx.Cookies()
        cookies.set('session', 'fresh')
        return cookies
    monkeypatch.setattr(panel_mod, 'uvicorn_panel_login', fake_login)

    async def go():
        client = UvicornPanelClient(base_url='http://127.0.0.1:9',
                                    transport=httpx.MockTransport(handler))
        client._credentials = ('admin', 'pw')
        try:
            return await client.get('/admin/list'), seen
        finally:
            await client.aclose()
    (r, seen) = asyncio.run(go())
    assert r.status_code == 200
    assert len(seen) == 2 and seen[0] == '' and 'session=fresh' in seen[1]


def test_uvicorn_panel_client_without_credentials_returns_401(monkeypatch):
    """There are no credentials — there is no re-login: a 401 is returned as is, not hidden."""
    calls = []
    async def fake_login(*a):
        calls.append(a)
        return httpx.Cookies()
    monkeypatch.setattr(panel_mod, 'uvicorn_panel_login', fake_login)

    async def go():
        client = UvicornPanelClient(base_url='http://127.0.0.1:9',
                                    transport=httpx.MockTransport(lambda r: httpx.Response(401)))
        try:
            return await client.get('/admin/list')
        finally:
            await client.aclose()
    r = asyncio.run(go())
    assert r.status_code == 401 and calls == []


def _compose_rows(*rows):
    return '\n'.join(json.dumps(r) for r in rows)


def _fake_compose(monkeypatch, stdout, cwd_seen=None):
    def fake_run(cmd, **kw):
        if cwd_seen is not None:
            cwd_seen.append(kw.get('cwd'))
        return subprocess.CompletedProcess(cmd, 0, stdout, '')
    monkeypatch.setattr(subprocess, 'run', fake_run)
    monkeypatch.setattr(root_mod, 'config_root_main_root', lambda root='': Path('/main'))


# ————— login —————

def _login_client(monkeypatch, status_code=200, text=''):
    sent = []
    cookies = httpx.Cookies()
    cookies.set('session', 'abc')

    class _C:
        async def post(self, url, **kw):
            sent.append((url, kw))
            return SimpleNamespace(status_code=status_code, text=text, cookies=cookies)

    @asynccontextmanager
    async def fake_client(timeout=10, **kw):
        yield _C()

    monkeypatch.setattr(panel_mod, 'http_pool_client', fake_client)
    return sent
