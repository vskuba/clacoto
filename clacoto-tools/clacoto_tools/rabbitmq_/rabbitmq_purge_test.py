"""rabbitmq_purge tests: the drain checks (environment, queue name, depth, consumers) and a summary without values.

`rabbitmq_mgmt_request` is replaced in both purge and peek (preview goes to the network through
peek): the order and body of every call are visible. The live brokers are not touched by the
tests; the stand-in answers a queue on GET and a list of messages on POST …/get.
"""
import json
import runpy
import sys
import urllib.request

import pytest

import clacoto_tools.rabbitmq_.rabbitmq_purge as purge
import clacoto_tools.rabbitmq_.rabbitmq_peek as peek_mod

CONF = {'prod': {'host': 'rb.example.com', 'user': 'u', 'password': 'p', 'port': 443},
        'dev': {'host': 'rb.dev.example.com', 'user': 'u', 'password': 'p', 'port': 443}}

QUEUE = {'name': 'orders_dl', 'messages': 3, 'messages_ready': 3,
         'messages_unacknowledged': 0, 'consumers': 0, 'message_stats': {}}
MESSAGES = [{'routing_key': 'rk1', 'exchange': 'ex', 'payload': '{"secret": "hunter2", "id": 1}'},
            {'routing_key': '', 'payload': '[1, 2]'},
            {'payload': 'not json'}]


# ————— preview: a summary without values —————


def test_preview_unknown_env_lists_known():
    with pytest.raises(RuntimeError, match=r"environment 'stage' is not in the config; available: dev, prod"):
        purge.rabbitmq_purge_preview('stage', 'v', 'q', CONF)


def test_preview_maps_depth_from_queue_get(monkeypatch):
    _capture(monkeypatch, results=[(QUEUE, None), ([], None)])

    view = purge.rabbitmq_purge_preview('prod', '/', 'orders_dl', CONF)

    assert view['depth'] == {'messages': 3, 'ready': 3, 'unacked': 0, 'consumers': 0}
    got = _capture.calls[0]
    assert got['method'] == 'GET' and got['path'] == 'queues/%2F/orders_dl'
    assert got['scheme'] == 'https' and got['port'] == 443


def test_preview_hides_payload_values(monkeypatch):
    """The showcase gives key names and length; payload values are nowhere in the answer."""
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES, None)])

    view = purge.rabbitmq_purge_preview('prod', 'vh', 'orders_dl', CONF)

    assert view['sample'][0] == {'routing_key': 'rk1', 'exchange': 'ex',
                                 'payload_keys': ['secret', 'id'], 'payload_length': 30}
    assert view['sample'][1]['payload_keys'] == []   # a json array — no top-level keys
    assert view['sample'][2]['payload_keys'] == []   # not json — length only
    assert 'hunter2' not in json.dumps(view, ensure_ascii=False)


def test_preview_peek_goes_requeue_safe(monkeypatch):
    """The showcase peeks with peek: ack_requeue_true — the preview is not obliged to remove."""
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES, None)])

    purge.rabbitmq_purge_preview('prod', 'vh', 'orders_dl', CONF, sample=3)

    get_call = [c for c in _capture.calls if c['method'] == 'POST'][-1]
    assert get_call['path'] == 'queues/vh/orders_dl/get'
    assert get_call['body']['ackmode'] == 'ack_requeue_true'
    assert get_call['body']['count'] == 3


def test_preview_zero_sample_skips_peek(monkeypatch):
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES, None)])

    view = purge.rabbitmq_purge_preview('prod', 'vh', 'orders_dl', CONF, sample=0)

    assert view['sample'] == []
    assert [c['method'] for c in _capture.calls] == ['GET']


# ————— drain: checks —————


def test_drain_unknown_env_lists_known():
    with pytest.raises(RuntimeError, match=r"environment 'stage' is not in the config"):
        purge.rabbitmq_purge_drain('stage', 'v', 'q_dl', CONF, expect=1)


def test_drain_refuses_prod_before_any_request(monkeypatch):
    """Prod is closed by the default allow_envs — and refuses, before even knocking at the broker."""
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES, None)])

    with pytest.raises(RuntimeError, match=r"not in allow_envs.*prod is opened by the caller"):
        purge.rabbitmq_purge_drain('prod', 'vh', 'orders_dl', CONF, expect=3)

    assert _capture.calls == []


def test_drain_allows_prod_only_when_caller_opens_envs(monkeypatch):
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES, None)])

    out = purge.rabbitmq_purge_drain('prod', 'vh', 'orders_dl', CONF, expect=3,
                                     allow_envs=('dev', 'stage', 'prod'))

    assert out['removed'] == 3


def test_drain_refuses_non_dlq_name_before_any_request(monkeypatch):
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES, None)])

    with pytest.raises(RuntimeError, match='does not look like a DLQ'):
        purge.rabbitmq_purge_drain('dev', 'vh', 'orders_failed', CONF, expect=3)

    assert _capture.calls == []


@pytest.mark.parametrize('queue', ['orders_dl', 'unroutable'])
def test_drain_accepts_dl_shaped_names(monkeypatch, queue):
    _capture(monkeypatch, results=[({**QUEUE, 'name': queue}, None), (MESSAGES, None)])

    assert purge.rabbitmq_purge_drain('dev', 'vh', queue, CONF, expect=3)['removed'] == 3


def test_drain_any_queue_lifts_name_check(monkeypatch):
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES, None)])

    out = purge.rabbitmq_purge_drain('dev', 'vh', 'orders_failed', CONF, expect=3,
                                     allow_any_queue=True)

    assert out['removed'] == 3


def test_drain_refuses_depth_mismatch(monkeypatch):
    """ready drifted from expect — the removal stopped with a direct word about re-preview."""
    _capture(monkeypatch, results=[({**QUEUE, 'messages_ready': 4}, None), (MESSAGES, None)])

    with pytest.raises(RuntimeError, match=r'depth changed, re-preview: ready=4 ≠ expect=3'):
        purge.rabbitmq_purge_drain('dev', 'vh', 'orders_dl', CONF, expect=3)

    assert [c['method'] for c in _capture.calls] == ['GET']  # POST get not called


def test_drain_refuses_consumers(monkeypatch):
    _capture(monkeypatch, results=[({**QUEUE, 'consumers': 2}, None), (MESSAGES, None)])

    with pytest.raises(RuntimeError, match='has consumers'):
        purge.rabbitmq_purge_drain('dev', 'vh', 'orders_dl', CONF, expect=3)

    assert [c['method'] for c in _capture.calls] == ['GET']


# ————— drain: removal —————


def test_drain_posts_get_with_requeue_false_exact_count(monkeypatch):
    """The removal — POST …/get with ack_requeue_false and count=expect (not DELETE …/contents)."""
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES, None)])

    out = purge.rabbitmq_purge_drain('dev', 'vh', 'orders_dl', CONF, expect=3)

    post = _capture.calls[-1]
    assert post['method'] == 'POST' and post['scheme'] == 'https'
    assert post['path'] == 'queues/vh/orders_dl/get'
    assert post['body'] == {'count': 3, 'ackmode': 'ack_requeue_false',
                            'encoding': 'auto', 'truncate': peek_mod.PEEK_TRUNCATE}
    assert not any(c['method'] == 'DELETE' for c in _capture.calls)
    assert out['removed'] == 3
    assert out['depth_before'] == {'messages': 3, 'ready': 3, 'unacked': 0, 'consumers': 0}
    assert out['messages'][0] == {'routing_key': 'rk1', 'payload_keys': ['secret', 'id']}
    assert out['messages'][1]['routing_key'] == '' and out['messages'][1]['payload_keys'] == []
    assert 'hunter2' not in json.dumps(out, ensure_ascii=False)


def test_drain_reports_fewer_removed_than_expect(monkeypatch):
    """The queue shrank between the depth GET and the POST get: removed — the fact, not expect."""
    _capture(monkeypatch, results=[(QUEUE, None), (MESSAGES[:1], None)])

    assert purge.rabbitmq_purge_drain('dev', 'vh', 'orders_dl', CONF, expect=3)['removed'] == 1


def test_drain_error_becomes_runtime_error(monkeypatch):
    _capture(monkeypatch, results=[(QUEUE, None), (None, 'HTTP 406')])

    with pytest.raises(RuntimeError, match='HTTP 406'):
        purge.rabbitmq_purge_drain('dev', 'vh', 'orders_dl', CONF, expect=3)


# ————— CLI —————


def test_cli_without_yes_previews_only(tmp_path, monkeypatch, capsys):
    cfg = _conf_file(tmp_path)
    seen = _urlopen(monkeypatch)
    monkeypatch.setattr(sys, 'argv', ['rabbitmq_purge', 'dev', 'vh', 'orders_dl',
                                      '--conf', cfg])

    sys.modules.pop('clacoto_tools.rabbitmq_.rabbitmq_purge', None)
    with pytest.raises(SystemExit) as exc:
        runpy.run_module('clacoto_tools.rabbitmq_.rabbitmq_purge', run_name='__main__')

    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert 'ready=3' in out and "routing_key='rk1'" in out
    assert 'preview only' in out and 'hunter2' not in out
    assert [r.get_method() for r in seen] == ['GET', 'POST']  # peek — the depth GET + the peek get


def test_cli_drain_needs_yes_and_expect(tmp_path, monkeypatch, capsys):
    cfg = _conf_file(tmp_path)
    _urlopen(monkeypatch)
    monkeypatch.setattr(sys, 'argv', ['rabbitmq_purge', 'dev', 'vh', 'orders_dl',
                                      '--expect', '3', '--conf', cfg])

    sys.modules.pop('clacoto_tools.rabbitmq_.rabbitmq_purge', None)
    with pytest.raises(SystemExit) as exc:  # no --yes — preview, no removal
        runpy.run_module('clacoto_tools.rabbitmq_.rabbitmq_purge', run_name='__main__')

    assert exc.value.code == 0
    assert 'removed' not in capsys.readouterr().out


def test_cli_refuses_prod_without_flag(tmp_path, monkeypatch, capsys):
    cfg = _conf_file(tmp_path)
    _urlopen(monkeypatch)
    monkeypatch.setattr(sys, 'argv', ['rabbitmq_purge', 'prod', 'vh', 'orders_dl',
                                      '--expect', '3', '--yes', '--conf', cfg])

    sys.modules.pop('clacoto_tools.rabbitmq_.rabbitmq_purge', None)
    with pytest.raises(SystemExit) as exc:
        runpy.run_module('clacoto_tools.rabbitmq_.rabbitmq_purge', run_name='__main__')

    assert 'allow_envs' in str(exc.value.code)


def test_cli_drain_with_allow_prod_posts_requeue_false(tmp_path, monkeypatch, capsys):
    cfg = _conf_file(tmp_path)
    seen = _urlopen(monkeypatch)
    monkeypatch.setattr(sys, 'argv', ['rabbitmq_purge', 'prod', 'vh', 'orders_dl',
                                      '--expect', '3', '--yes', '--allow-prod', '--conf', cfg])

    sys.modules.pop('clacoto_tools.rabbitmq_.rabbitmq_purge', None)
    with pytest.raises(SystemExit) as exc:
        runpy.run_module('clacoto_tools.rabbitmq_.rabbitmq_purge', run_name='__main__')

    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert 'removed=3' in out and 'hunter2' not in out
    assert seen[-1].data is not None
    assert json.loads(seen[-1].data)['ackmode'] == 'ack_requeue_false'


# ————— stand-ins —————


def _conf_file(tmp_path):
    path = tmp_path / 'rabbitmq_mgmt.json'
    path.write_text(json.dumps(CONF), encoding='utf-8')
    return str(path)


def _capture(monkeypatch, results=((None, None),)):
    """A rabbitmq_mgmt_request stand-in in purge and peek: collects calls, answers — by list.

    preview pulls GET (depth) through purge and POST get through peek — the stand-in
    must be in both modules, otherwise peek will go to the network.
    """
    _capture.calls = []

    def fake(method, host, path, user, password, port, timeout=None, body=None, scheme='http'):
        _capture.calls.append({'method': method, 'host': host, 'path': path, 'port': port,
                               'body': body, 'scheme': scheme})
        return results[min(len(_capture.calls) - 1, len(results) - 1)]

    monkeypatch.setattr(purge, 'rabbitmq_mgmt_request', fake)
    monkeypatch.setattr(peek_mod, 'rabbitmq_mgmt_request', fake)
    return _capture.calls


class _Resp:
    def __init__(self, raw):
        self._raw = raw

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _urlopen(monkeypatch):
    """The HTTP layer in front of the urlopen stand-in (runpy executes the fresh module code):
    on a queue GET — the queue, on POST …/get — the list of messages."""
    seen = []

    def fake(request, timeout=None, context=None):
        seen.append(request)
        if request.get_method() == 'POST':
            raw = json.dumps(MESSAGES)
        else:
            raw = json.dumps(QUEUE)
        return _Resp(raw.encode('utf-8'))

    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    return seen
