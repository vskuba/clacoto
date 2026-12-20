"""Tests for the `base` argument — offline: the transport is replaced with an address recorder."""
import asyncio

import pytest

import clacoto_tools.browser.browser_upstream as upstream
import clacoto_tools.browser.browser_session as session
import clacoto_tools.browser.browser_proxy as proxy_mod
import clacoto_tools.browser.scenario.browser_scenario_store as store


@pytest.fixture
def transport(monkeypatch):
    _Client.seen = []
    monkeypatch.setattr(upstream.httpx, 'AsyncClient', _Client)
    return _Client.seen


def test_without_base_address_is_module_default(transport):
    asyncio.run(upstream.browser_upstream_request('GET', '/browser/session'))

    assert transport == [('GET', upstream.BROWSER_UPSTREAM_URL + '/browser/session')]


def test_base_changes_a_single_request(transport):
    asyncio.run(upstream.browser_upstream_request(
        'GET', '/browser/session', base='http://manual:8000'))

    assert transport == [('GET', 'http://manual:8000/browser/session')]


def test_shot_and_close_carry_base(transport):
    asyncio.run(session.browser_session_shot('s1', base='http://manual:8000'))
    asyncio.run(session.browser_session_close('s1', base='http://manual:8000'))

    assert ('POST', 'http://manual:8000/browser/session/s1/capture') in transport
    assert ('DELETE', 'http://manual:8000/browser/session/s1') in transport


def test_base_silently_defaults(transport):
    """A call without `base` — exactly the old address: callers didn't notice the edit."""
    asyncio.run(session.browser_session_close('s1'))

    assert transport == [('DELETE', upstream.BROWSER_UPSTREAM_URL + '/browser/session/s1')]


def test_proxy_check_whole_trips_go_to_base(transport):
    """Open, navigate and close of the check — all into one container, not split."""
    asyncio.run(proxy_mod.browser_proxy_reach('http://p:1', 'https://site/x',
                                             base='http://manual:8000'))

    assert [url for _, url in transport] == [
        'http://manual:8000/browser/session',
        'http://manual:8000/browser/session/s1/goto',
        'http://manual:8000/browser/session/s1',
    ]


def test_scenario_run_carries_base(transport, monkeypatch):
    async def _no_journal(run_id, result):
        return 7

    monkeypatch.setattr(store, '_run_save', _no_journal)

    answer = asyncio.run(store.browser_scenario_execute(
        {'id': 5, 'name': 'x', 'steps': '[{"action": "wait_ms", "value": "1"}]',
         'status': 'active'},
        base='http://manual:8000'))

    assert transport == [('POST', 'http://manual:8000/browser/scenario/run')]
    assert answer['run_id'] == 7


class _Response:
    status_code = 200
    content = b'{"session": {"session_id": "s1"}}'

    def json(self):
        return {'session': {'session_id': 's1'}}


class _Client:
    """A stand-in for `httpx.AsyncClient`: instead of the network — a list of trip addresses."""

    seen = []

    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def request(self, method, url, json=None, headers=None):
        _Client.seen.append((method, url))
        return _Response()
