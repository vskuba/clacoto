"""Heartbeat tests: the setting, cookie selection, online/offline/error verdicts — offline, the step is substituted."""
import asyncio

import httpx
import pytest

import clacoto_tools.http_.http_heartbeat as hb
from clacoto_tools.http_.http_heartbeat import (http_heartbeat_check, http_heartbeat_client,
                                  http_heartbeat_cookies, http_heartbeat_ready,
                                  http_heartbeat_send, http_heartbeat_send_many)

CONFIG = {
    'base': 'https://site.test',
    'beat': {'path': '/beat', 'body': 'mode=online'},
    'alive': [{'path': '/state', 'auth_field': 'auth'}],
    'unread': {'path': '/stats', 'method': 'GET', 'field': 'unreadMail'},
}
COOKIES = {'sid': '1'}


# ————— the setting —————

def test_ready_needs_base_and_a_step():
    assert http_heartbeat_ready({'base': 'https://x', 'beat': {'path': '/b'}}) is True
    assert http_heartbeat_ready({'base': 'https://x', 'alive': [{'path': '/a'}]}) is True
    assert http_heartbeat_ready({'beat': {'path': '/b'}}) is False      # nowhere to go
    assert http_heartbeat_ready({'base': 'https://x'}) is False          # where to go is there, why — no
    assert http_heartbeat_ready(None) is False


def test_ready_empty_alive_list_is_not_ready():
    assert http_heartbeat_ready({'base': 'https://x', 'alive': []}) is False


# ————— cookie selection by domain —————

def test_cookies_filters_by_site_domain():
    state = {'cookies': [
        {'domain': '.site.com', 'name': 'sid', 'value': '1'},
        {'domain': 'www.site.com', 'name': 'w', 'value': '2'},
        {'domain': 'cdn.other.com', 'name': 'x', 'value': '3'},
    ]}
    assert http_heartbeat_cookies(state, 'https://www.site.com/lk') == {'sid': '1', 'w': '2'}


def test_cookies_needs_base_or_no_state():
    assert http_heartbeat_cookies({'cookies': [{'domain': 'site.com', 'name': 'a', 'value': '1'}]},
                                  '') == {}                             # nothing to filter — quiet
    assert http_heartbeat_cookies({}, 'https://site.com') == {}
    assert http_heartbeat_cookies({'cookies': None}, 'https://site.com') == {}


def test_cookies_base_without_scheme_works():
    state = {'cookies': [{'domain': '.site.com', 'name': 's', 'value': 'v'}]}
    assert http_heartbeat_cookies(state, 'site.com/lk') == {'s': 'v'}


# ————— send —————

def test_send_needs_beat_and_cookies():
    assert asyncio.run(http_heartbeat_send(None, {}, CONFIG)) is False            # no cookies
    assert asyncio.run(http_heartbeat_send(None, COOKIES, {'base': 'https://x'})) is False  # no beat


def test_send_true_and_swallows_errors(monkeypatch):
    _step_responder(monkeypatch, {})
    assert asyncio.run(http_heartbeat_send(None, COOKIES, CONFIG)) is True

    async def boom(*a, **kw):
        raise httpx.ConnectError('site down')

    monkeypatch.setattr(hb, 'http_heartbeat_step_call', boom)
    assert asyncio.run(http_heartbeat_send(None, COOKIES, CONFIG)) is False   # a hindrance — a skip, not an outcome


# ————— check: three outcomes —————

def test_check_without_cookies_is_offline(monkeypatch):
    _step_responder(monkeypatch, {})
    out = asyncio.run(http_heartbeat_check(None, {}, CONFIG))
    assert out['status'] == 'offline' and 'cookie' in out['error']
    assert out['unread'] == -1                       # did not ask — not zero


def test_check_online_counts_unread(monkeypatch):
    _step_responder(monkeypatch, {'/state': _Resp(payload={'auth': 'live'}),
                                  '/stats': _Resp(payload={'unreadMail': 7})})
    out = asyncio.run(http_heartbeat_check(None, COOKIES, CONFIG))
    assert out['status'] == 'online'
    assert out['unread'] == 7
    assert out['ms'] >= 0 and out['error'] == ''


def test_check_beat_done_but_login_dropped_is_offline(monkeypatch):
    seen = []
    _step_responder(monkeypatch, {'/state': _Resp(payload={'auth': ''})}, seen)
    out = asyncio.run(http_heartbeat_check(None, COOKIES, CONFIG))
    assert out['status'] == 'offline' and 'did not accept the login' in out['error']
    assert '/beat' in seen                           # "I am here" went anyway — the counter is not reset
    assert '/stats' not in seen                      # they do not take a counter off a dead login


def test_check_any_alive_step_that_passes_means_online(monkeypatch):
    config = dict(CONFIG)
    config['alive'] = [{'path': '/dead'}, {'path': '/state', 'ok_mark': '//OK'}]
    _step_responder(monkeypatch, {'/dead': _Resp(status=404),
                                  '/state': _Resp(text='//OK')})
    out = asyncio.run(http_heartbeat_check(None, COOKIES, config))
    assert out['status'] == 'online'                 # a refusal of one cabinet endpoint decides nothing


def test_check_without_alive_config_beat_alone_keeps_online(monkeypatch):
    config = {'base': 'https://site.test', 'beat': {'path': '/beat'}}
    _step_responder(monkeypatch, {})
    assert asyncio.run(http_heartbeat_check(None, COOKIES, config))['status'] == 'online'


def test_check_unread_non_numeric_is_minus_one(monkeypatch):
    _step_responder(monkeypatch, {'/state': _Resp(payload={'auth': 'x'}),
                                  '/stats': _Resp(payload={'unreadMail': 'N/A'})})
    out = asyncio.run(http_heartbeat_check(None, COOKIES, CONFIG))
    assert out['status'] == 'online' and out['unread'] == -1


def test_check_site_unreachable_is_error_not_offline(monkeypatch):
    async def boom(*a, **kw):
        raise httpx.ConnectTimeout('site is silent')

    monkeypatch.setattr(hb, 'http_heartbeat_step_call', boom)
    out = asyncio.run(http_heartbeat_check(None, COOKIES, CONFIG))
    assert out['status'] == 'error'
    assert 'ConnectTimeout' in out['error']


def test_check_error_text_capped():
    out = hb._result('error', error='x' * 900)
    assert len(out['error']) == 500 and set(out) == {'status', 'unread', 'error', 'ms'}


# ————— the mass sweep —————

def test_send_many_answers_every_session(monkeypatch):
    async def fake_send(client, cookies, config, values=None):
        return bool(cookies)                      # with cookies we keep, without — we do not

    monkeypatch.setattr(hb, 'http_heartbeat_send', fake_send)
    out = asyncio.run(http_heartbeat_send_many(None, {'a': {'sid': '1'}, 'b': {}},
                                               {'base': 'https://x', 'beat': {'path': '/b'}}))
    assert out == {'a': True, 'b': False}


def test_send_many_isolated_failure_keeps_others(monkeypatch):
    async def fake_send(client, cookies, config, values=None):
        if cookies.get('bad'):
            raise RuntimeError('failure out of the blue')
        return True

    monkeypatch.setattr(hb, 'http_heartbeat_send', fake_send)
    out = asyncio.run(http_heartbeat_send_many(None, {'ok': {'sid': '1'}, 'x': {'bad': 1}},
                                               {'base': 'https://x', 'beat': {'path': '/b'}}))
    assert out == {'ok': True, 'x': False}


def test_send_many_empty_is_empty():
    assert asyncio.run(http_heartbeat_send_many(None, {}, CONFIG)) == {}


# ————— the shared client —————

def test_client_carries_browser_ua_and_no_shared_cookies():
    client = http_heartbeat_client(proxy='http://198.51.100.4:8080')
    assert client.headers['user-agent'] == hb.HTTP_HEARTBEAT_UA
    assert dict(client.cookies) == {}                # cookies per request, the client is shared
    asyncio.run(client.aclose())


class _Resp:
    def __init__(self, status=200, payload=None, text=''):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload


def _step_responder(monkeypatch, by_path, seen=None):
    """A substituted step: an answer by the step's `path`; a missing path — 200 empty."""
    async def fake(client, config, step, cookies, values=None):
        if seen is not None:
            seen.append(step.get('path'))
        return by_path.get(step.get('path'), _Resp())

    monkeypatch.setattr(hb, 'http_heartbeat_step_call', fake)
