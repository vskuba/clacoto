"""
Tests for rabbitmq_peek: the peek request body (the main thing — ack_requeue_true), the death strip, CLI — offline.

`rabbitmq_mgmt_request` is replaced: what is checked is WHAT the module sends to the management API and UNPACKS
in the answer. `POST …/get` with `ackmode: ack_requeue_false` removes messages — these tests hold
the hardcoded `ack_requeue_true` and forbid peek from growing a "take forever" parameter.
"""
import inspect
import json
import runpy
import sys
import urllib.request

import pytest

import clacoto_tools.rabbitmq_.rabbitmq_peek as peek

CONF = {'prod': {'host': 'rb.example.com', 'user': 'u', 'password': 'p', 'port': 443}}


# ————— peek request —————


def test_peek_unknown_env_lists_known():
    with pytest.raises(RuntimeError, match=r"environment 'stage' is not in the config; available: prod"):
        peek.rabbitmq_peek('stage', 'v', 'q', conf=CONF)


def test_peek_posts_get_endpoint_with_vhost_quoted(monkeypatch):
    """The endpoint is POST /api/queues/{vhost}/{queue}/get, vhost and queue are escaped (not GET get_messages)."""
    calls = _capture(monkeypatch)

    peek.rabbitmq_peek('prod', '/', 'apm_dl', 2, conf=CONF)

    call = calls[0]
    assert call['method'] == 'POST' and call['scheme'] == 'https'
    assert call['path'] == 'queues/%2F/apm_dl/get'
    assert call['host'] == 'rb.example.com' and call['port'] == 443


def test_peek_body_is_requeue_safe_and_bounded(monkeypatch):
    """Body: ack_requeue_true (messages stay), encoding auto, truncate 8192, count as int."""
    calls = _capture(monkeypatch)

    peek.rabbitmq_peek('prod', 'vh', 'dlq', '3', conf=CONF)

    body = calls[0]['body']
    assert body['ackmode'] == 'ack_requeue_true'
    assert body['encoding'] == 'auto' and body['truncate'] == peek.PEEK_TRUNCATE
    assert body['count'] == 3  # the string count from CLI is cast to int


def test_peek_has_no_way_to_take_messages_out(monkeypatch):
    """peek has neither an ackmode parameter nor any other channel into the body: take forever — impossible."""
    params = inspect.signature(peek.rabbitmq_peek).parameters

    assert list(params) == ['env', 'vhost', 'queue', 'count', 'conf']
    calls = _capture(monkeypatch)
    peek.rabbitmq_peek('prod', 'vh', 'q', conf=CONF)
    assert calls[0]['body']['ackmode'] == 'ack_requeue_true'


def test_peek_error_becomes_runtime_error(monkeypatch):
    _capture(monkeypatch, results=[(None, 'HTTP 401')])

    with pytest.raises(RuntimeError, match='HTTP 401'):
        peek.rabbitmq_peek('prod', 'vh', 'q', conf=CONF)


# ————— answer parsing —————


def test_peek_maps_message_fields_with_defaults(monkeypatch):
    """Message fields — as they are; missing ones are not invented: '' / False / empty strip."""
    _capture(monkeypatch, results=[([{'payload': 'body1', 'routing_key': 'rk',
                                      'redelivered': True,
                                      'properties': {'x-death': [
                                          {'dlq': [{'reason': 'rejected',
                                                    'time': '2026-11-19 10:00:00'}]}]}},
                                     {}], None)])

    msgs = peek.rabbitmq_peek('prod', 'vh', 'q', conf=CONF)

    assert msgs[0]['payload'] == 'body1' and msgs[0]['routing_key'] == 'rk'
    assert msgs[0]['redelivered'] is True and msgs[0]['exchange'] == ''
    assert msgs[0]['deaths'] == ['rejected @ 2026-11-19 10:00:00 -> dlq']
    assert msgs[1] == {'payload': '', 'payload_encoding': '', 'routing_key': '',
                       'exchange': '', 'redelivered': False, 'deaths': []}


def test_peek_no_messages_is_empty_list(monkeypatch):
    _capture(monkeypatch, results=[(None, None)])

    assert peek.rabbitmq_peek('prod', 'vh', 'q', conf=CONF) == []


# ————— death strip —————


def test_deaths_orders_queues_and_events_into_lenta():
    """x-death -> "reason @ time -> queue", fresh ones first, the dict order is preserved."""
    msg = {'properties': {'x-death': [
        {'dlq_a': [{'reason': 'expired', 'time': 't1'}, {'reason': 'rejected', 'time': 't2'}]},
        {'dlq_b': [{'reason': 'rejected'}]},
    ]}}

    assert peek._deaths(msg) == ['expired @ t1 -> dlq_a', 'rejected @ t2 -> dlq_a',
                                 'rejected @ ? -> dlq_b']


@pytest.mark.parametrize('msg', [
    {},                                        # no properties
    {'properties': None},                      # null instead of dict
    {'properties': {'x-death': None}},         # x-death null
    {'properties': {'x-death': [{'q': None}]}},  # no events — and no strip
])
def test_deaths_silent_without_death_record(msg):
    """A live message has no x-death in any guise — an empty strip, not a crash."""
    assert peek._deaths(msg) == []


# ————— CLI —————


def test_cli_peek_prints_deaths_and_pretty_json(tmp_path, monkeypatch, capsys):
    """CLI: header with routing_key/redelivered, "death" lines, json payload with indentation, code 0."""
    cfg = _conf_file(tmp_path)
    messages = [{'payload': '{"amount": 1}', 'routing_key': 'rk', 'exchange': 'ex',
                 'redelivered': True, 'payload_encoding': 'string',
                 'properties': {'x-death': [{'dlq': [{'reason': 'rejected',
                                                      'time': 't'}]}]}}]
    _urlopen(monkeypatch, messages)
    monkeypatch.setattr(sys, 'argv', ['rabbitmq_peek', '--env', 'prod', '--vhost', 'vh',
                                      '--queue', 'dlq', '--count', '1', '--config', cfg])

    sys.modules.pop('clacoto_tools.rabbitmq_.rabbitmq_peek', None)  # otherwise runpy complains about the second entry
    with pytest.raises(SystemExit) as exc:
        runpy.run_module('clacoto_tools.rabbitmq_.rabbitmq_peek', run_name='__main__')

    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "routing_key='rk'" in out and 'redelivered=True' in out
    assert 'death: rejected @ t -> dlq' in out
    assert '"amount": 1' in out  # the payload is parsed and printed with indentation


def test_cli_peek_empty_queue_says_pusto(tmp_path, monkeypatch, capsys):
    """An empty queue — an explicit "empty", not silence: absence and breakage are distinguishable."""
    cfg = _conf_file(tmp_path)
    _urlopen(monkeypatch, [])
    monkeypatch.setattr(sys, 'argv', ['rabbitmq_peek', '--env', 'prod', '--vhost', 'vh',
                                      '--queue', 'dlq', '--config', cfg])

    sys.modules.pop('clacoto_tools.rabbitmq_.rabbitmq_peek', None)
    with pytest.raises(SystemExit):
        runpy.run_module('clacoto_tools.rabbitmq_.rabbitmq_peek', run_name='__main__')

    assert 'empty' in capsys.readouterr().out


# ————— stand-ins —————


def _conf_file(tmp_path):
    path = tmp_path / 'rabbitmq_mgmt.json'
    path.write_text(json.dumps({'prod': CONF['prod']}), encoding='utf-8')
    return str(path)


def _capture(monkeypatch, results=((None, None),)):
    """Replacement of rabbitmq_mgmt_request inside peek: collects calls, answers come from the list."""
    calls = []

    def fake(method, host, path, user, password, port, timeout=None, body=None, scheme='http'):
        calls.append({'method': method, 'host': host, 'path': path, 'port': port,
                      'body': body, 'scheme': scheme})
        return results[min(len(calls) - 1, len(results) - 1)]

    monkeypatch.setattr(peek, 'rabbitmq_mgmt_request', fake)
    return calls


class _Resp:
    def __init__(self, raw):
        self._raw = raw

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _urlopen(monkeypatch, payload):
    """The real HTTP layer before the urlopen stand-in: for runpy runs (there the module code is fresh)."""
    seen = []

    def fake(request, timeout=None, context=None):
        seen.append(request)
        return _Resp(json.dumps(payload).encode('utf-8'))

    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    return seen
