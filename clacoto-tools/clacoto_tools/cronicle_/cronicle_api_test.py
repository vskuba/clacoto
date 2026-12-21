"""Tests for `cronicle_api`: address, key, request bodies and refusal parsing — offline, transport replaced.

The network is not started: `httpx.AsyncClient` is replaced with a recorder,
the environment with a dictionary. We parse what lives as a decision in the
code: header instead of parameter, string refusal `code`, empty `timing` as a
refusal, "today" in the display timezone.
"""
import asyncio
import datetime
import httpx
import pytest
import types

import clacoto_tools.cronicle_.cronicle_api as api


# ————— fakes —————

class _Answer:
    """Cronicle response: body `body`, status — `status`; `broken` — body is not JSON."""

    def __init__(self, body, status=200, broken=False):
        self._body, self.status_code, self._broken = body, status, broken

    def json(self):
        if self._broken:
            raise ValueError('not json')
        return self._body


class _Transport:
    """Replacement for `httpx.AsyncClient`: instead of the network — a record of trips and a prepared answer."""

    def __init__(self, answer, error=None):
        self.calls, self.answer, self.error = [], answer, error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def _result(self):
        if self.error:
            raise self.error
        return self.answer

    async def get(self, url, params=None, headers=None):
        self.calls.append(('get', url, params, headers))
        return self._result()

    async def post(self, url, json=None, headers=None):
        self.calls.append(('post', url, json, headers))
        return self._result()


def _setup(monkeypatch, answer=None, error=None, key='k-1', **env):
    """Environment as a dictionary, transport as a replacement; key set by default."""
    values = {'CRONICLE_API_KEY': key, **env}
    monkeypatch.setattr(api, 'config_get',
                        lambda name, default='': values.get(name.upper(), default))
    transport = _Transport(answer if answer is not None else _Answer({'code': 0}), error)
    monkeypatch.setattr(api, 'httpx', types.SimpleNamespace(
        AsyncClient=lambda **kw: transport, HTTPError=httpx.HTTPError))
    return transport


# ————— address and key —————

def test_base_default_and_override(monkeypatch):
    """Without `CRONICLE_URL` — the compose service name; a trailing slash is cleaned off the address."""
    _setup(monkeypatch)
    assert api.cronicle_api_base() == 'http://cronicle:3012'

    _setup(monkeypatch, CRONICLE_URL='http://host:3013/')
    assert api.cronicle_api_base() == 'http://host:3013'


def test_key_absent_means_refusal_before_any_request(monkeypatch):
    """Without a key the trip does not start at all — and the text says where to create the key."""
    transport = _setup(monkeypatch, key='')
    with pytest.raises(RuntimeError, match='CRONICLE_API_KEY'):
        asyncio.run(api.cronicle_api_schedule())
    assert transport.calls == []


# ————— schedule / history —————

def test_schedule_gets_rows_with_key_in_header(monkeypatch):
    """`get_schedule`: limit as parameter, key as header (not in the address!), rows as a list."""
    transport = _setup(monkeypatch, _Answer({'code': 0, 'rows': [{'id': 'e1'}]}))
    assert asyncio.run(api.cronicle_api_schedule(limit=7)) == [{'id': 'e1'}]

    method, url, params, headers = transport.calls[0]
    assert method == 'get' and url == 'http://cronicle:3012/api/app/get_schedule/v1'
    assert params == {'limit': 7}
    assert headers == {'X-API-Key': 'k-1'} and 'api_key' not in str(params)


def test_schedule_without_rows_is_empty_list(monkeypatch):
    """Answer without `rows` — empty list, not `None`: the caller iterates right away."""
    _setup(monkeypatch, _Answer({'code': 0}))
    assert asyncio.run(api.cronicle_api_schedule()) == []


def test_history_passes_limit_default_hundred(monkeypatch):
    """History — the same mechanism: `get_history` with the default limit of a hundred."""
    transport = _setup(monkeypatch, _Answer({'code': 0, 'rows': [{'id': 'r1'}]}))
    assert asyncio.run(api.cronicle_api_history()) == [{'id': 'r1'}]
    assert transport.calls[0][2] == {'limit': 100}


# ————— switch and event schedule —————

def test_enable_switch_travels_as_flag(monkeypatch):
    """`update_event`: identifier as string, switch as 1/0, service `code` cut off."""
    transport = _setup(monkeypatch, _Answer({'code': 0, 'result': 'ok'}))
    assert asyncio.run(api.cronicle_api_enable('e7', True)) == {'result': 'ok'}
    assert transport.calls[0][2] == {'id': 'e7', 'enabled': 1}

    asyncio.run(api.cronicle_api_enable('e7', False))
    assert transport.calls[1][2] == {'id': 'e7', 'enabled': 0}


def test_timing_empty_is_refusal_not_schedule(monkeypatch):
    """Empty `timing` in Cronicle is "every minute": passing it silently means racing the browser."""
    transport = _setup(monkeypatch)
    for timing in ({}, {'hours': [], 'minutes': []}, None):
        with pytest.raises(ValueError, match='every minute'):
            asyncio.run(api.cronicle_api_timing('e7', timing))
    assert transport.calls == []


def test_timing_sends_given_schedule_untouched(monkeypatch):
    """Non-empty schedule goes as is, in the `timing` field of the same `update_event`."""
    transport = _setup(monkeypatch)
    asyncio.run(api.cronicle_api_timing('e7', {'hours': [2], 'minutes': [0]}))
    assert transport.calls[0][2] == {'id': 'e7', 'timing': {'hours': [2], 'minutes': [0]}}


# ————— creating an event —————

def test_create_defaults_when_no_template(monkeypatch):
    """Without a sample — defaults `general/urlplug/allgrp`, event created enabled."""
    transport = _setup(monkeypatch, _Answer({'code': 0, 'id': 'new1'}))
    created = asyncio.run(api.cronicle_api_create('My job', {'url': 'http://x'},
                                                  {'hours': [2]}))
    assert created == 'new1'
    body = transport.calls[0][2]
    assert body['title'] == 'My job' and body['enabled'] == 1
    assert (body['category'], body['plugin'], body['target']) == ('general', 'urlplug', 'allgrp')
    assert body['timing'] == {'hours': [2]} and body['params'] == {'url': 'http://x'}


def test_create_takes_identifiers_from_template(monkeypatch):
    """`category/plugin/target` are installation identifiers: taken from the sample, not from memory."""
    transport = _setup(monkeypatch, _Answer({'code': 0, 'id': 'n2'}))
    asyncio.run(api.cronicle_api_create('j', {}, {},
                                        like={'category': 'cat9', 'plugin': 'urlplug',
                                              'target': 'main'},
                                        timeout=60, enabled=0))
    body = transport.calls[0][2]
    assert (body['category'], body['target']) == ('cat9', 'main')
    assert body['timeout'] == 60 and body['enabled'] == 0   # extra overrides the default


def test_create_without_id_in_answer_is_empty_string(monkeypatch):
    """An answer without the `id` field does not crash the parsing — empty string instead of a fall."""
    _setup(monkeypatch, _Answer({'code': 0}))
    assert asyncio.run(api.cronicle_api_create('j', {}, {})) == ''


# ————— response parsing and refusals —————

def test_string_error_code_is_failure_not_crash(monkeypatch):
    """`code` can be a string (`session`, `api`): this is a refusal as Cronicle text, not a `ValueError`."""
    _setup(monkeypatch, _Answer({'code': 'session', 'description': 'Invalid or missing API key'}))
    with pytest.raises(RuntimeError, match='session.*Invalid or missing API key'):
        asyncio.run(api.cronicle_api_schedule())


@pytest.mark.parametrize('code', [0, '0', None, ''])
def test_success_codes_pass_and_service_key_stripped(monkeypatch, code):
    """Success is zero in any guise; `code` is cut from the answer, the rest goes to the caller."""
    _setup(monkeypatch, _Answer({'code': code, 'rows': []}))
    assert asyncio.run(api.cronicle_api_schedule()) == []


def test_non_json_answer_named(monkeypatch):
    """HTML instead of JSON (fallen proxy) — the status is named, not a parsing `TypeError`."""
    _setup(monkeypatch, _Answer(None, status=502, broken=True))
    with pytest.raises(RuntimeError, match='non-JSON.*502'):
        asyncio.run(api.cronicle_api_history())


def test_connection_error_names_class(monkeypatch):
    """Connection did not come up — the text carries the httpx error type and address, the search starts there."""
    _setup(monkeypatch, error=httpx.ConnectError('boom'))
    with pytest.raises(RuntimeError, match='Cronicle unreachable.*ConnectError'):
        asyncio.run(api.cronicle_api_schedule())


def test_connection_error_with_public_port_adds_hint(monkeypatch):
    """External port in `CRONICLE_URL` — the likely cause: a hint about 3012 is added to the text."""
    _setup(monkeypatch, error=httpx.ConnectError('boom'), CRONICLE_URL='http://cronicle:3013')
    with pytest.raises(RuntimeError, match='Check the port'):
        asyncio.run(api.cronicle_api_schedule())


def test_port_hint_quiet_on_correct_address(monkeypatch):
    """The hint is silent on the correct address: neither on the default nor with explicit 3012."""
    _setup(monkeypatch)
    assert api._cronicle_api_port_hint() == ''
    _setup(monkeypatch, CRONICLE_URL='http://whatever:3012')
    assert api._cronicle_api_port_hint() == ''


# ————— "today" from history —————

class _Now(datetime.datetime):
    """Parked clock: `now` answers a fixed moment, the rest of `datetime` is real."""
    moment = None

    @classmethod
    def now(cls, tz=None):
        return cls.moment


def _clock(monkeypatch, moment):
    _Now.moment = moment
    monkeypatch.setattr(api, 'datetime', types.SimpleNamespace(
        datetime=_Now, timedelta=datetime.timedelta, timezone=datetime.timezone))


def _ts(text):
    return datetime.datetime.fromisoformat(text).replace(tzinfo=datetime.timezone.utc).timestamp()


def test_last_ok_today_picks_freshest_success_per_event(monkeypatch):
    """History freshest first: per event — the first successful run, failures and other days skipped."""
    today = datetime.datetime(2026, 6, 15, 12, 0, tzinfo=datetime.timezone.utc)
    history = [
        {'event': 'e1', 'code': 0, 'time_start': _ts('2026-06-15T09:00')},   # fresh success — take it
        {'event': 'e1', 'code': 0, 'time_start': _ts('2026-06-15T02:00')},   # same day, older
        {'event': 'e2', 'code': 1, 'time_start': _ts('2026-06-15T10:00')},   # failure — not the verdict
        {'event': 'e2', 'code': 0, 'time_start': _ts('2026-06-15T08:00')},   # there is a success below
        {'event': 'e3', 'code': 0, 'time_start': _ts('2026-06-14T23:00')},   # yesterday — skip
        {'event': '', 'code': 0, 'time_start': _ts('2026-06-15T06:00')},     # no identifier
        {'event': 'e4', 'code': 0},                                          # no start time
        {'event': 'e5', 'code': '0', 'time_start': _ts('2026-06-15T07:30')}, # code as string — success
    ]
    _clock(monkeypatch, today)

    out = api.cronicle_api_last_ok_today(history)

    assert set(out) == {'e1', 'e2', 'e5'}
    assert out['e1']['time_start'] == _ts('2026-06-15T09:00'), 'the fresh one is taken, not the first encountered'
    assert out['e2']['code'] == 0, 'an event failure is not counted instead of a later success'


def test_last_ok_today_counts_day_in_display_tz(monkeypatch):
    """"Today" is in the display timezone: timezone +3 at 01:30 local is already another day than in UTC."""
    today = datetime.datetime(2026, 6, 15, 12, 0, tzinfo=datetime.timezone.utc)
    history = [{'event': 'e1', 'code': 0, 'time_start': _ts('2026-06-15T22:30')},
               {'event': 'e2', 'code': 0, 'time_start': _ts('2026-06-14T22:30')}]
    _clock(monkeypatch, today)

    assert set(api.cronicle_api_last_ok_today(history)) == {'e1'}               # UTC timezone
    assert set(api.cronicle_api_last_ok_today(history, offset_minutes=180)) == {'e2'}
    # +3: the run of the 15th at 22:30 UTC is already the 16th local (not today),
    # the run of the 14th at 22:30 is the 15th local (today).


def test_last_ok_today_empty_history():
    """Empty history — empty dictionary, no division and no falls."""
    assert api.cronicle_api_last_ok_today([]) == {}
