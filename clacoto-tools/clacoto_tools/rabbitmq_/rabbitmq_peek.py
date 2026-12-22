"""
Peek into a queue message without losing it.

Search: peek into a queue message without losing it, queue head view that requeues, read a message off the broker safely
Documentation: rabbitmq

`POST /api/queues/{vhost}/{queue}/get` — a tricky endpoint: with
`ackmode: ack_requeue_false` it **removes** the handed-out messages. On a live prod-DLQ this
already cost an investigation: the first peek showed the guilt, the second came empty —
the evidence was gone. Here `ack_requeue_true` is hardcoded and not exposed:
messages come back, but stay in the queue.

## What is here

* `rabbitmq_peek(env, vhost, queue, count)` — the queue head by payloads;
  `x-death` from properties unfolds into a readable `deaths` strip
  (`reason @ time -> queue`) — who and when dropped the message into the DLQ.

⚠ Peek takes the queue **head** (the oldest). The "last" message is when
ready is counted from the end; for a DLQ usually `count=ready` is taken and the tail is looked at.
⚠ Peek increases the deliver counter — `message_stats` will grow,
the messages stay intact.
⚠⚠ **The endpoint is `POST …/get` with a JSON body**, not `GET …/get_messages` (which does not
exist in the management API). There used to be a second one here, and its 404/406 on all environments
were taken for a cloud load balancer ban — "look for the body in the logs". Verified
2026-11-19 on prod: `POST …/get` through the same load balancer returns the message with
`x-death`, the queue after peek is of the same size.

The access config is the same as `rabbitmq_fleet`'s (`~/.config/rabbitmq_mgmt.json`).

CLI:

    python3 -m rabbitmq_.rabbitmq_peek --env prod --vhost acme_accounts \\
        --queue apm_transaction_notification_dl --count 2
"""
import argparse
import json
import urllib.parse

from clacoto_tools.rabbitmq_.rabbitmq_ import rabbitmq_mgmt_request
from clacoto_tools.rabbitmq_.rabbitmq_fleet import rabbitmq_fleet_conf

PEEK_TRUNCATE = 8192  # a longer payload is truncated — enough with a margin for DLQ analysis


def rabbitmq_peek(env: str, vhost: str, queue: str, count: int = 1,
                  conf: dict | None = None) -> list:
    """The queue head in words: [{'payload','routing_key','exchange','deaths'}].

    Search: peek into the head of the queue, see what is at the beginning, look without taking anything off the broker

    Args:
        env: the environment from the config (`prod`/`stage`/`dev`).
        vhost: the virtual host.
        queue: the queue (ordinary or DLQ).
        count: how many messages to take (the head, oldest-first).

    Returns:
        a list of messages; `payload` — text (utf-8), `deaths` — the death strip
        from `x-death` ([] for live messages).

    ⚠ `ack_requeue_true` is hardcoded: messages stay in the queue. Do not add
    a "take forever" parameter — it already cost one DLQ evidence.
    """
    conf = conf or rabbitmq_fleet_conf()
    if env not in conf:
        raise RuntimeError(f'environment {env!r} is not in the config; available: '
                           f'{", ".join(sorted(conf))}')
    one = conf[env]
    # The endpoint is `POST /api/queues/{vhost}/{queue}/get` with a JSON body. `GET …/get_messages`
    # does not exist in the management API at all: its 404/406 were taken for a load balancer ban.
    path = (f'queues/{urllib.parse.quote(vhost, safe="")}/'
            f'{urllib.parse.quote(queue, safe="")}/get')
    body = {'count': int(count), 'ackmode': 'ack_requeue_true', 'encoding': 'auto',
            'truncate': PEEK_TRUNCATE}
    got, err = rabbitmq_mgmt_request('POST', one['host'], path, one['user'], one['password'],
                                     one['port'], body=body, scheme='https')
    if err:
        raise RuntimeError(err)
    return [{'payload': m.get('payload', ''),
             'payload_encoding': m.get('payload_encoding', ''),
             'routing_key': m.get('routing_key', ''),
             'exchange': m.get('exchange', ''),
             'redelivered': m.get('redelivered', False),
             'deaths': _deaths(m)}
            for m in (got or [])]


def _deaths(msg: dict) -> list:
    """`properties.x-death` -> ['reason @ time -> queue'] (fresh ones first)."""
    out = []
    for entry in (msg.get('properties') or {}).get('x-death') or []:
        for queue, events in entry.items():
            for ev in (events or []):
                out.append(f"{ev.get('reason', '?')} @ {ev.get('time', '?')} -> {queue}")
    return out


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('--env', required=True)
    _P.add_argument('--vhost', required=True)
    _P.add_argument('--queue', required=True)
    _P.add_argument('--count', type=int, default=1)
    _P.add_argument('--config', default='')
    _C = _P.parse_args()
    try:
        msgs = rabbitmq_peek(_C.env, _C.vhost, _C.queue, _C.count,
                             rabbitmq_fleet_conf(_C.config))
    except RuntimeError as exc:
        raise SystemExit(f'error: {exc}')
    for n, m in enumerate(msgs, 1):
        print(f'--- message {n}/{len(msgs)} '
              f'(routing_key={m["routing_key"]!r} exchange={m["exchange"]!r} '
              f'redelivered={m["redelivered"]})')
        for line in m['deaths']:
            print(f'    death: {line}')
        payload = m['payload']
        try:  # json pretty, the rest as-is
            payload = json.dumps(json.loads(payload), ensure_ascii=False, indent=1)
        except ValueError:
            pass
        print(payload)
    if not msgs:
        print('empty: the head of the queue has no messages')
    raise SystemExit(0)