"""Tests of `uvicorn_dev`: waiting for /health and restarting a compose service — offline, without docker.

Docker and HTTP are replaced with fakes: what is checked is the parsing of
`compose ps --format json` (JSONL with garbage and a Names field instead of Service), the
choice of the restart/up command, and the health-waiting loop — success after a failed
attempt and an explicit refusal by timeout.
"""
import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import clacoto_tools.config_.config_root as root_mod
import clacoto_tools.uvicorn_.uvicorn_dev as dev
import clacoto_tools.uvicorn_.uvicorn_panel as panel_mod


def test_uvicorn_dev_health_returns_base_on_first_success(monkeypatch):
    """The panel answers right away — the base url is returned as is, with the slash cut."""
    asked = _pool(monkeypatch, [200])
    got = asyncio.run(dev.uvicorn_dev_health('http://127.0.0.1:8011/'))
    assert got == 'http://127.0.0.1:8011'
    assert asked == ['http://127.0.0.1:8011/health']


def test_uvicorn_dev_health_falls_back_to_panel_base(monkeypatch):
    """The base is not named — the address is taken from `uvicorn_panel_base`, health calls it."""
    asked = _pool(monkeypatch, [200])
    async def fake_base():
        return 'http://127.0.0.1:8012/'
    monkeypatch.setattr(panel_mod, 'uvicorn_panel_base', fake_base)
    assert asyncio.run(dev.uvicorn_dev_health()) == 'http://127.0.0.1:8012'
    assert asked == ['http://127.0.0.1:8012/health']


def test_uvicorn_dev_health_retries_until_healthy(monkeypatch):
    """The first request into a not-yet-raised uvicorn is not a token but an attempt: keep waiting."""
    asked = _pool(monkeypatch, [502, 404, 200])
    assert asyncio.run(dev.uvicorn_dev_health('http://h:1', timeout=5)) == 'http://h:1'
    assert len(asked) == 3


def test_uvicorn_dev_health_timeout_raises_with_reason(monkeypatch):
    """No health within `timeout` — TimeoutError, the named address and the last reason."""
    _pool(monkeypatch, [503])
    with pytest.raises(TimeoutError) as e:
        asyncio.run(dev.uvicorn_dev_health('http://h:1', timeout=0))
    assert 'http://h:1' in str(e.value) and 'HTTP 503' in str(e.value)


def test_uvicorn_dev_health_timeout_names_exception(monkeypatch):
    """Connection refused on the road to the panel — the reason is in the refusal's text, not empty."""
    class _Client:
        async def get(self, url):
            raise ConnectionError('connection refused')

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_client(timeout=10, **kw):
        yield _Client()

    monkeypatch.setattr(dev, 'http_pool_client', fake_client)
    with pytest.raises(TimeoutError) as e:
        asyncio.run(dev.uvicorn_dev_health('http://h:1', timeout=0))
    assert 'connection refused' in str(e.value)


def test_uvicorn_dev_up_restarts_found_service(monkeypatch):
    """The service is found by substring — it will be restarted and the healthy panel's address returned."""
    calls, health = _compose(monkeypatch, [{'Service': 'app-uvicorn-1'}])
    got = asyncio.run(dev.uvicorn_dev_up('uvicorn'))
    assert got == 'http://127.0.0.1:8011'
    assert calls[1][0] == ['docker', 'compose', 'restart', 'app-uvicorn-1']
    assert health == [30]


def test_uvicorn_dev_up_without_restart_does_up_dash_d(monkeypatch):
    """`restart=False` — the container still stands dead: `up -d`, not a restart."""
    calls, _ = _compose(monkeypatch, [{'Service': 'app-uvicorn-1'}])
    asyncio.run(dev.uvicorn_dev_up('uvicorn', restart=False))
    assert calls[1][0] == ['docker', 'compose', 'up', '-d', 'app-uvicorn-1']


def test_uvicorn_dev_up_skips_garbage_lines_and_uses_names(monkeypatch):
    """JSONL with garbage lines and a service without Service — the name is taken from Names."""
    calls, _ = _compose(monkeypatch, ['not json', '', {'Names': ['solo-uvicorn-x']}])
    asyncio.run(dev.uvicorn_dev_up('uvicorn'))
    assert calls[1][0] == ['docker', 'compose', 'restart', 'solo-uvicorn-x']


def test_uvicorn_dev_up_missing_service_raises_before_restart(monkeypatch):
    """There is no service with such a substring — RuntimeError before any restart."""
    calls, _ = _compose(monkeypatch, [{'Service': 'nginx'}])
    with pytest.raises(RuntimeError) as e:
        asyncio.run(dev.uvicorn_dev_up('uvicorn'))
    assert 'no service' in str(e.value)
    assert len(calls) == 1        # things did not reach a restart


def test_uvicorn_dev_up_asks_compose_from_main_root(monkeypatch):
    """Compose remembers the project by the raising directory — we ask the main checkout."""
    calls, _ = _compose(monkeypatch, [{'Service': 'app-uvicorn-1'}], root=Path('/main/root'))
    asyncio.run(dev.uvicorn_dev_up('uvicorn'))
    assert calls[0][1]['cwd'] == '/main/root'


class _Resp:
    def __init__(self, status_code):
        self.status_code = status_code
        self.is_success = 200 <= status_code < 300


def _pool(monkeypatch, statuses):
    """A stand-in for http_pool_client: GET answers with the codes from `statuses` in turn."""
    asked = []

    class _Client:
        async def get(self, url):
            asked.append(url)
            return _Resp(statuses[min(len(asked) - 1, len(statuses) - 1)])

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_client(timeout=10, **kw):
        yield _Client()

    monkeypatch.setattr(dev, 'http_pool_client', fake_client)
    return asked


# ————— restarting the service —————

def _compose(monkeypatch, rows, root=Path('/proj/main'), restart_rc=0):
    """A stand-in for subprocess: `compose ps` returns JSONL of lines, a restart is written into calls."""
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        if 'ps' in cmd:
            out = '\n'.join(json.dumps(r) if isinstance(r, dict) else str(r) for r in rows)
            return subprocess.CompletedProcess(cmd, 0, out, '')
        return subprocess.CompletedProcess(cmd, restart_rc, '', '')

    monkeypatch.setattr(subprocess, 'run', fake_run)
    monkeypatch.setattr(root_mod, 'config_root_main_root', lambda _ignored=None: root)
    health = []
    async def fake_health(base='', timeout=30):
        health.append(timeout)
        return 'http://127.0.0.1:8011'
    monkeypatch.setattr(dev, 'uvicorn_dev_health', fake_health)
    return calls, health
