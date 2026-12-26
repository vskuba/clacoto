"""rabbitmq_resend tests: destination priority, move checks, the shovel lifecycle — loss-free on every branch.

`rabbitmq_mgmt_request` is replaced with a stateful stand-in of a broker: GET answers the
queue depth and the destination existence, `POST …/get` peeks WITH requeue (a peek never
empties the queue), `/api/shovels` plays the shovel status by a script, and PUT/DELETE of
the shovel parameter are recorded. The stand-in empties the queue only at the moment the
shovel completes — an error before it leaves every message in place, which is exactly
what the loss-free tests assert. Live brokers are not touched by the tests.
"""
import io
import json
import re
import runpy
import sys
import urllib.error
import urllib.request

import pytest

import clacoto_tools.rabbitmq_.rabbitmq_resend as resend

CONF = {'prod': {'host': 'rb.example.com', 'user': 'u', 'password': 'p', 'port': 443},
        'dev': {'host': 'rb.dev.example.com', 'user': 'u', 'password': 'p', 'port': 443},
        'stage': {'host': 'rb.stage.example.com', 'user': 'u', 'password': 'p', 'port': 443}}
PROD_HOST = {'stage': {'host': 'rb-production.example.com', 'user': 'u', 'password': 'p',
                       'port': 443}}
SOURCE = 'orders_dl'

# M1 — a rejected message: in the DLQ it carries its queue as routing_key (case 2).
M1 = {'routing_key': 'orders', 'exchange': 'dlx',
      'payload': '{"secret": "hunter2", "id": 1}', 'payload_encoding': 'string',
      'properties': {'contentType': 'application/json',
                     'headers': [['x-death', 'list', []], ['trace_id', 'string', 't-1']],
                     'x-death': [{'orders_dl': [{'reason': 'rejected', 'queue': 'orders',
                                                 'exchange': 'main',
                                                 'routing-keys': ['orders'],
                                                 'time': '2026-11-01T00:00:00'}]}]}}
# M2 — unroutable: an empty routing_key, the road home only through x-death (case 3).
M2 = {'routing_key': '', 'payload': 'bm90IGpzb24=', 'payload_encoding': 'base64',
      'properties': {'x-death': [{'queue': 'unroutable', 'reason': 'unroutable',
                                  'exchange': 'events', 'routing-keys': ['order.created'],
                                  'time': '2026-11-02T00:00:00'}]}}
# M3 — a message without properties: routing_key only.
M3 = {'routing_key': 'orders', 'payload': 'plain text', 'payload_encoding': 'string',
      'properties': {}}
ORPHAN = {'routing_key': '', 'payload': '{}', 'payload_encoding': 'string',
          'properties': {}}


def queue_json(msgs, consumers=0, ready=None):
    n = len(msgs) if ready is None else int(ready)
    return {'name': SOURCE, 'messages': n, 'messages_ready': n,
            'messages_unacknowledged': 0, 'consumers': consumers, 'message_stats': {}}


# ————— preview: the dry run that takes nothing —————


def test_preview_unknown_env_lists_known():
    with pytest.raises(RuntimeError,
                       match=r"environment 'stage' is not in the config; available: dev, prod"):
        resend.rabbitmq_resend_preview('stage', 'v', SOURCE,
                                       {k: CONF[k] for k in ('prod', 'dev')})


def test_preview_reads_depth_and_asks_broker_with_requeue_true(monkeypatch):
    broker = _broker(monkeypatch, [M1, M2, M3])

    view = resend.rabbitmq_resend_preview('dev', 'vh', SOURCE, CONF)

    assert view['depth'] == {'messages': 3, 'ready': 3, 'unacked': 0, 'consumers': 0}
    assert view['dry_run'] is True
    assert view['destinations'] == ['events -> order.created', 'orders']
    assert [m for m, _, _ in broker.calls] == ['GET', 'POST']
    assert broker.calls[0][1] == 'queues/vh/orders_dl'
    assert broker.calls[1][2]['ackmode'] == 'ack_requeue_true'
    assert broker.queue == [M1, M2, M3]                           # nothing left the queue


def test_preview_hides_payload_values(monkeypatch):
    _broker(monkeypatch, [M1, M2, M3])

    view = resend.rabbitmq_resend_preview('dev', 'vh', SOURCE, CONF)

    assert 'hunter2' not in json.dumps(view, ensure_ascii=False)
    assert 'bm90IGpzb24=' not in json.dumps(view, ensure_ascii=False)


def test_preview_destination_priority_and_deaths(monkeypatch):
    _broker(monkeypatch, [M1, M2, M3, ORPHAN])

    rows = resend.rabbitmq_resend_preview('dev', 'vh', SOURCE, CONF)['sample']

    assert rows[0]['destination'] == {'exchange': '', 'routing_key': 'orders'}
    assert rows[0]['deaths'] == ['rejected @ 2026-11-01T00:00:00 -> orders']
    assert rows[1]['destination'] == {'exchange': 'events', 'routing_key': 'order.created'}
    assert rows[2]['destination'] == {'exchange': '', 'routing_key': 'orders'}
    assert rows[3]['destination'] is None                         # nowhere to re-send


def test_preview_to_queue_forces_one_destination(monkeypatch):
    _broker(monkeypatch, [M1, M2, ORPHAN])

    view = resend.rabbitmq_resend_preview('dev', 'vh', SOURCE, CONF, to_queue='retry')

    assert view['destinations'] == ['retry']


def test_preview_sample_zero_lists_only_depth(monkeypatch):
    broker = _broker(monkeypatch, [M1])

    view = resend.rabbitmq_resend_preview('dev', 'vh', SOURCE, CONF, sample=0)

    assert view['sample'] == []
    assert [m for m, _, _ in broker.calls] == ['GET']


def test_preview_limit_shortens_the_listing(monkeypatch):
    broker = _broker(monkeypatch, [M1, M2, M3])

    view = resend.rabbitmq_resend_preview('dev', 'vh', SOURCE, CONF, limit=1)

    assert len(view['sample']) == 1
    assert broker.calls[1][2]['count'] == 1


# ————— move checks: refusal before the broker even sees a change —————


def test_move_closed_env_refuses_without_a_single_request(monkeypatch):
    broker = _broker(monkeypatch, [M1])

    with pytest.raises(RuntimeError, match='not in allow_envs'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF, allow_envs=('stage',))

    assert broker.calls == []


def test_move_env_prod_needs_allow_envs(monkeypatch):
    broker = _broker(monkeypatch, [M1])

    with pytest.raises(RuntimeError, match='not in allow_envs'):
        resend.rabbitmq_resend_move('prod', 'vh', SOURCE, CONF)

    assert broker.calls == []


def test_move_prod_looking_host_refuses(monkeypatch):
    broker = _broker(monkeypatch, [M1])

    with pytest.raises(RuntimeError, match='looks like production'):
        resend.rabbitmq_resend_move('stage', 'vh', SOURCE, PROD_HOST)

    assert broker.calls == []


def test_move_foreign_source_refuses_without_a_request(monkeypatch):
    broker = _broker(monkeypatch, [M1], source='just_orders')

    with pytest.raises(RuntimeError, match='does not look like a DLQ'):
        resend.rabbitmq_resend_move('dev', 'vh', 'just_orders', CONF)
    assert broker.calls == []

    out = resend.rabbitmq_resend_move('dev', 'vh', 'just_orders', CONF,
                                      allow_any_queue=True)
    assert out['moved'] == 1                                      # the flag clears the check


def test_move_source_with_consumers_refuses_after_one_get(monkeypatch):
    broker = _broker(monkeypatch, [M1], consumers=2)

    with pytest.raises(RuntimeError, match='has consumers'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert [m for m, _, _ in broker.calls] == ['GET']


def test_move_empty_source_makes_no_shovel(monkeypatch):
    broker = _broker(monkeypatch, [])

    out = resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert out['moved'] == 0
    assert [m for m, _, _ in broker.calls] == ['GET']


def test_move_race_emptied_queue_makes_no_shovel(monkeypatch):
    # the depth said 1, the peek arrived when the queue was already drained.
    broker = _broker(monkeypatch, [], ready=1)

    out = resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert out['moved'] == 0
    assert [m for m, _, _ in broker.calls] == ['GET', 'POST']


# ————— move: the shovel lifecycle —————


def test_move_creates_one_shovel_and_moves_everything(monkeypatch):
    broker = _broker(monkeypatch, [M1, M3])

    out = resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert out['moved'] == 2
    assert out['depth_after']['messages'] == 0
    assert broker.queue == []
    assert broker.shovel['src-queue'] == SOURCE
    assert broker.shovel['dest-queue'] == 'orders'
    assert 'dest-exchange' not in broker.shovel
    assert broker.shovel['ack-mode'] == 'on-confirm'
    assert broker.shovel['src-delete-after'] == 'queue-length'
    assert broker.shovel['src-uri'] == 'amqps://u:p@rb.dev.example.com/vh'
    assert broker.shovel['src-protocol'] == 'amqp'
    assert 'src-tls' not in broker.shovel                         # TLS opts — only by request
    assert broker.shovel_name.startswith('clacoto-resend-')
    assert out['shovel'] == broker.shovel_name
    assert broker.deletes == 1                                    # the parameter is gone
    assert [m for m, _, _ in broker.calls] == ['GET', 'POST', 'GET', 'GET', 'PUT',
                                               'GET', 'DELETE', 'GET']
    assert out['plan'][0]['reasons'] == ['rejected']


def test_move_never_uses_a_removing_get(monkeypatch):
    broker = _broker(monkeypatch, [M1, M3])

    resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    # the loss-free promise at transport level: the tool only peeks, the shovel moves.
    assert all(c['ackmode'] == 'ack_requeue_true'
               for m, p, c in broker.calls if m == 'POST' and p.endswith('/get'))


def test_move_limit_becomes_src_delete_after(monkeypatch):
    broker = _broker(monkeypatch, [M1, M3, M1, M3])

    out = resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF, limit=2)

    assert broker.shovel['src-delete-after'] == 2
    assert out['moved'] == 2
    assert len(broker.queue) == 2                                 # the rest waits in the DLQ


def test_move_to_queue_rescues_orphans_and_mixed_destinations(monkeypatch):
    broker = _broker(monkeypatch, [M1, M2, ORPHAN], known=('retry',))

    out = resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF, to_queue='retry')

    assert broker.shovel['dest-queue'] == 'retry'
    assert out['moved'] == 3
    assert broker.queue == []


def test_move_x_death_destination_becomes_exchange_and_key(monkeypatch):
    broker = _broker(monkeypatch, [M2])

    out = resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert broker.shovel['dest-exchange'] == 'events'
    assert broker.shovel['dest-exchange-key'] == 'order.created'
    assert 'dest-queue' not in broker.shovel
    assert out['moved'] == 1


def test_move_encodes_the_root_vhost_in_uris(monkeypatch):
    broker = _broker(monkeypatch, [M1])

    resend.rabbitmq_resend_move('dev', '/', SOURCE, CONF)

    assert broker.shovel['src-uri'] == 'amqps://u:p@rb.dev.example.com/%2F'
    assert broker.shovel['dest-uri'] == broker.shovel['src-uri']


def test_move_cacertfile_goes_to_both_tls_sections(monkeypatch):
    broker = _broker(monkeypatch, [M1])

    resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF, cacertfile='/etc/ca.pem')

    assert broker.shovel['src-tls'] == {'cacertfile': '/etc/ca.pem', 'verify': 'verify_peer'}
    assert broker.shovel['dest-tls'] == broker.shovel['src-tls']


# ————— move refusals: nothing has left the source yet —————


def test_move_mixed_destinations_refuse_before_any_touch(monkeypatch):
    broker = _broker(monkeypatch, [M1, M2])

    with pytest.raises(RuntimeError, match=r'different destinations .*orders'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert not any(m == 'PUT' for m, _, _ in broker.calls)
    assert not any(p.startswith('shovels') for _, p, _ in broker.calls)
    assert broker.queue == [M1, M2]


def test_move_orphan_without_to_queue_refuses(monkeypatch):
    broker = _broker(monkeypatch, [M1, ORPHAN])

    with pytest.raises(RuntimeError, match='nowhere to re-send'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert not any(m == 'PUT' for m, _, _ in broker.calls)
    assert len(broker.queue) == 2


def test_move_missing_destination_queue_refuses(monkeypatch):
    broker = _broker(monkeypatch, [M1], known=(SOURCE,))

    with pytest.raises(RuntimeError, match="destination queue 'orders' does not exist"):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert not any(m == 'PUT' for m, _, _ in broker.calls)


def test_move_missing_destination_exchange_refuses(monkeypatch):
    broker = _broker(monkeypatch, [M2], exchanges=())

    with pytest.raises(RuntimeError, match="destination exchange 'events' does not exist"):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert not any(m == 'PUT' for m, _, _ in broker.calls)


def test_move_without_shovel_plugin_refuses_loss_free(monkeypatch):
    broker = _broker(monkeypatch, [M1], plugin=False)

    with pytest.raises(RuntimeError, match='shovel plugin is not enabled'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert not any(m == 'PUT' for m, _, _ in broker.calls)
    assert broker.queue == [M1]                                   # the lossy path did NOT run


# ————— move failure modes: nothing is lost, the shovel always goes away —————


def test_move_broker_error_mid_move_keeps_rest_and_deletes_shovel(monkeypatch):
    broker = _broker(monkeypatch, [M1, M3, M1], statuses=('error',))

    with pytest.raises(RuntimeError, match='status went away mid-move'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert len(broker.queue) == 3                                 # not a single message lost
    assert broker.deletes == 1                                    # the finally deleted it


def test_move_publish_failure_mid_batch_refuses_naming_the_gap(monkeypatch):
    # the shovel confirmed ONE message and died quietly: 'terminated' without a reason
    # is NOT trusted — the count says the truth, the rest never left the source.
    broker = _broker(monkeypatch, [M1, M3, M1], statuses=('terminated',), transferred=1)

    with pytest.raises(RuntimeError, match=r'moved 1 of 3.*still sit'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert len(broker.queue) == 2
    assert broker.deletes == 1                                    # the finally deleted it


def test_move_terminated_with_reason_refuses_naming_the_reason(monkeypatch):
    # a died shovel says 'terminated' as a done one — the reason field tells them apart.
    broker = _broker(monkeypatch, [M1, M3], statuses=('terminated',), transferred=0,
                     reason='failed to establish TLS connection: peer verify failed')

    with pytest.raises(RuntimeError, match='peer verify failed'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert len(broker.queue) == 2                                 # nothing confirmed, nothing lost
    assert broker.deletes == 1


def test_move_terminated_clean_with_all_moved_succeeds(monkeypatch):
    broker = _broker(monkeypatch, [M1, M3], statuses=('terminated',), reason='')

    out = resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert out['moved'] == 2                             # done one: no reason, full move
    assert broker.queue == []
    assert broker.deletes == 1


def test_move_stuck_shovel_times_out_and_gets_deleted(monkeypatch):
    broker = _broker(monkeypatch, [M1, M3], statuses=('running',))
    monkeypatch.setattr(resend, 'SHOVEL_TIMEOUT', 0.05)
    monkeypatch.setattr(resend, 'SHOVEL_POLL', 0.01)

    with pytest.raises(RuntimeError, match='did not finish within'):
        resend.rabbitmq_resend_move('dev', 'vh', SOURCE, CONF)

    assert len(broker.queue) == 2                                 # nothing was confirmed
    assert broker.deletes == 1


# ————— CLI —————


def test_cli_dry_run_default_touches_nothing(monkeypatch, tmp_path, capsys):
    broker = _cli(monkeypatch, ['dev', 'vh', SOURCE], _broker(monkeypatch, [M1, M3]), tmp_path)

    out = capsys.readouterr().out
    assert 'messages=2' in out and 'ready=2' in out
    assert 'preview only' in out
    assert [m for m, _, _ in broker.calls] == ['GET', 'POST']
    assert 'hunter2' not in out


def test_cli_yes_moves_and_reports_moved(monkeypatch, tmp_path, capsys):
    broker = _cli(monkeypatch, ['dev', 'vh', SOURCE, '--yes'],
                  _broker(monkeypatch, [M1, M3]), tmp_path)

    out = capsys.readouterr().out
    assert 'moved=2' in out
    assert any(m == 'PUT' for m, _, _ in broker.calls)
    assert broker.deletes == 1


def test_cli_yes_mixed_destinations_exit_with_refusal(monkeypatch, tmp_path):
    broker = _cli(monkeypatch, ['dev', 'vh', SOURCE, '--yes'],
                  _broker(monkeypatch, [M1, M2]), tmp_path, raises='different destinations')

    assert not any(m == 'PUT' for m, _, _ in broker.calls)
    assert len(broker.queue) == 2                                 # nothing moved, nothing lost


def test_cli_yes_terminated_with_reason_exits_with_it(monkeypatch, tmp_path):
    broker = _cli(monkeypatch, ['dev', 'vh', SOURCE, '--yes', '--cacertfile', '/etc/ca.pem'],
                  _broker(monkeypatch, [M1], statuses=('terminated',), transferred=0,
                          reason='unable to authenticate'), tmp_path,
                  raises='unable to authenticate')

    assert broker.deletes == 1                                    # removed even on refusal
    assert broker.shovel['src-tls']['cacertfile'] == '/etc/ca.pem'
    assert len(broker.queue) == 1                                 # exit 1, the message stayed


def test_cli_yes_to_queue_and_limit(monkeypatch, tmp_path, capsys):
    broker = _cli(monkeypatch, ['dev', 'vh', SOURCE, '--to', 'retry', '--limit', '1', '--yes'],
                  _broker(monkeypatch, [M1, M2, ORPHAN], known=('retry',)), tmp_path)

    out = capsys.readouterr().out
    assert 'moved=1' in out and 'rest in orders_dl: 2' in out
    assert broker.shovel['dest-queue'] == 'retry'
    assert broker.shovel['src-delete-after'] == 1


# ————— test stand-ins: private, after the tests —————


class _Broker:
    """Stand-in of the management API: the queue drains ONLY when the shovel completes.

    Args:
        statuses: the answers of the status endpoint polls: 'running' (forever),
            'terminated', 'gone' (the shovel deleted itself — the default success),
            'error' (the status call itself fails).
        transferred: how many messages a completing shovel moves; None — as many as
            `src-delete-after` orders.
    """

    def __init__(self, messages=(), consumers=0, source=SOURCE, known=('orders',),
                 exchanges=('events',), plugin=True, statuses=('gone',), transferred=None,
                 ready=None, reason=''):
        self.queue = [dict(m) for m in messages]
        self.source = source
        self.consumers = consumers
        self.ready = ready
        self.reason = reason
        self.known = set(known)
        self.exchanges = set(exchanges)
        self.plugin = plugin
        self.statuses = list(statuses)
        self.transferred = transferred
        self.calls = []
        self.shovel = None                     # the value of the PUT shovel parameter
        self.shovel_name = ''
        self.deletes = 0
        self.polled = 0
        self.done = False

    def request(self, method, host, path, user=None, password=None, port=None,
                timeout=None, body=None, scheme='http'):
        self.calls.append((method, path, body))
        parts = path.split('/')
        kind = parts[0]
        if kind == 'queues' and method == 'GET':
            name = parts[-1]
            if name == self.source:
                return queue_json(self.queue, self.consumers, self.ready), None
            if name in self.known:
                return {'name': name}, None
            return None, f'GET …/{name} -> HTTP 404: Not Found'
        if kind == 'exchanges':
            if parts[-1] in self.exchanges:
                return {'name': parts[-1]}, None
            return None, f'GET …/{parts[-1]} -> HTTP 404: Not Found'
        if kind == 'queues' and method == 'POST':                  # …/get — a peek, requeue
            return self.queue[:int(body['count'])], None
        if kind == 'shovels':
            if not self.plugin:
                return None, 'GET …/shovels -> HTTP 404: Not Found'   # the plugin is off
            if self.polled == 0:                                   # the liveness probe
                self.polled += 1
                return [], None
            step = self.statuses[min(self.polled - 1, len(self.statuses) - 1)]
            self.polled += 1
            if step == 'error':
                return None, 'GET …/shovels -> unreachable: connection refused'
            if step in ('gone', 'terminated'):
                if not self.done:                                  # the transfer completes NOW
                    self._drain()
                    self.done = True
                if step == 'gone':
                    return [], None
                row = {'name': self.shovel_name, 'state': 'terminated'}
                if self.reason:                          # a died shovel says 'terminated' too
                    row['reason'] = self.reason
                return [row], None
            return [{'name': self.shovel_name, 'state': 'running'}], None
        if kind == 'parameters' and method == 'PUT':
            self.shovel_name = parts[-1]
            self.shovel = body['value']
            return {}, None
        if kind == 'parameters' and method == 'DELETE':
            self.deletes += 1
            # a done dynamic shovel deletes itself — a 404 here is the norm, not an error
            return (None, 'DELETE … -> HTTP 404: not found') if self.done else ({}, None)
        raise AssertionError(f'unexpected call {method} {path}')

    def _drain(self):
        n = self.transferred
        if n is None:
            after = self.shovel['src-delete-after']
            n = len(self.queue) if after == 'queue-length' else min(int(after), len(self.queue))
        _, self.queue[:] = self.queue[:int(n)], self.queue[int(n):]


def _broker(monkeypatch, messages=(), **knobs) -> _Broker:
    broker = _Broker(messages, **knobs)
    monkeypatch.setattr(resend, 'rabbitmq_mgmt_request', broker.request)
    return broker


class _Resp:
    def __init__(self, raw):
        self._raw = raw

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _cli(monkeypatch, argv, broker, tmp_path, raises=None):
    """runpy of the module with urlopen wired to the stand-in; `raises` — expected refusal text."""
    conf_file = tmp_path / 'conf.json'
    conf_file.write_text(json.dumps(CONF), encoding='utf-8')

    def fake(request, timeout=None, context=None):
        path = request.full_url.split('/api/', 1)[1]
        body = json.loads(request.data) if request.data else None
        got, err = broker.request(request.get_method(), 'rb.dev.example.com', path,
                                  'u', 'p', 443, body=body, scheme='https')
        if err:                                                   # a real 404, like a broker's
            code = int(re.search(r'HTTP (\d{3})', err).group(1))
            raise urllib.error.HTTPError(request.full_url, code, err, {}, io.BytesIO(err.encode()))
        return _Resp(b'' if got is None else json.dumps(got).encode('utf-8'))

    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    monkeypatch.setattr(sys, 'argv', ['rabbitmq_resend'] + argv + ['--conf', str(conf_file)])
    try:
        runpy.run_module('clacoto_tools.rabbitmq_.rabbitmq_resend', run_name='__main__')
    except SystemExit as exit_:
        if raises is not None:
            assert re.search(raises, str(exit_.code)), exit_.code
        elif exit_.code not in (0, None):
            raise AssertionError(str(exit_.code)) from None
    return broker


