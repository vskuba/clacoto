"""
Drain N messages from a queue (DLQ) — a preview without values and a removal with a depth check.

Search: remove messages from a dlq, clean a dead letter queue, purge queue
Documentation: rabbitmq

Usually DLQs are cleaned: in the main queue the consumers will return the messages
with the same deaths, and the dead ones lie in `_dl` and wake up alerts. `rabbitmq_queue_purge`
(`DELETE …/contents`) erases the queue WHOLESALE without a single check — here it is the
same `POST …/get` as in `rabbitmq_peek`, but with `ackmode: ack_requeue_false`:
the handed-out messages are removed, and exactly `expect` of them.

## What is here

* `rabbitmq_purge_preview` — the queue depth + up to `sample` messages WITHOUT payload
  values (routing_key, exchange, top-level key names, length): values in a DLQ
  lie with live credentials and tokens — they must not go to the terminal;
* `rabbitmq_purge_drain` — removes exactly `expect` messages, but only after passing
  the checks (the order — before the first request to the broker):
  1. the environment is not in `allow_envs` — refusal (prod is opened only by an explicit
     `allow_envs=('prod', ...)` from the caller's side);
  2. the queue name is not a `_dl`-suffix and not `unroutable` — refusal; take
     `allow_any_queue` yourself only understanding what you are cleaning;
  3. the current `ready != expect` — the depth has drifted between preview and drain, take
     a fresh preview (someone published or a consumer managed to take);
  4. the queue has live consumers — drain would pull messages from under them,
     taking from a live queue — not here.

⚠ Peek (`rabbitmq_peek`) messages it **leaves**, drain — **removes**: the ackmode is
opposite. Do not move `ack_requeue_true` from peek to drain and back —
the argument is drawn out into `DRAIN_ACKMODE` and is not given outwards.

⚠ `removed` may turn out less than `expect` if the queue shrank between the depth GET and the
POST get: we count by the fact and return as many as actually went.

The access config and port are as in `rabbitmq_fleet` (`~/.config/rabbitmq_mgmt.json`,
scheme='https'); peek requests go through `rabbitmq_peek` — one connection mechanic.

CLI:

    # preview (removes nothing)
    python3 -m rabbitmq_.rabbitmq_purge prod acme_accounts apm_transaction_dl
    # remove exactly 5 messages
    python3 -m rabbitmq_.rabbitmq_purge prod acme_accounts apm_transaction_dl --expect 5 --yes
    # prod is opened by an explicit flag; foreign queue names — --any-queue
    python3 -m rabbitmq_.rabbitmq_purge prod acme_accounts some_queue --expect 2 --yes \\
        --allow-prod --any-queue --conf ./rabbitmq_mgmt.json
"""
import argparse
import json
import urllib.parse

from clacoto_tools.rabbitmq_.rabbitmq_ import rabbitmq_mgmt_request
from clacoto_tools.rabbitmq_.rabbitmq_fleet import rabbitmq_fleet_conf
from clacoto_tools.rabbitmq_.rabbitmq_peek import PEEK_TRUNCATE, rabbitmq_peek
from clacoto_tools.rabbitmq_.rabbitmq_stats import rabbitmq_stats_row

DRAIN_ACKMODE = 'ack_requeue_false'  # messages taken by drain are removed from the broker
DLQ_SUFFIX = '_dl'                   # the same suffixes as in rabbitmq_stats
SAFE_QUEUES = ('unroutable',)        # a queue without a DLQ suffix, but by meaning — a junk one


def rabbitmq_purge_preview(env: str, vhost: str, queue: str, conf: dict,
                           sample: int = 5) -> dict:
    """Queue depth + a head showcase WITHOUT payload values (removes nothing).

    Search: look at what is in the dlq before deleting, a queue preview without printing secrets

    Args:
        env: the environment from the config (`prod`/`stage`/`dev`).
        vhost: the virtual host.
        queue: the queue (usually a DLQ).
        conf: the environments config (`rabbitmq_fleet_conf`); None — the default file.
        sample: how many head messages to show; 0 — depth only.

    Returns:
        {'env', 'vhost', 'queue', 'depth': {'messages', 'ready', 'unacked',
        'consumers'}, 'sample': [{'routing_key', 'exchange', 'payload_keys',
        'payload_length'}]}.

    ⚠ Payload values are absent from the answer by construction: only the top-level
    key names and the length are taken. Do not add values to the output — DLQs hold
    foreign creds precisely because whatever could not be parsed lands there.
    """
    conf = conf or rabbitmq_fleet_conf()
    one = _conn(env, conf)
    depth = _depth(one, vhost, queue)
    msgs = rabbitmq_peek(env, vhost, queue, int(sample), conf=conf) if int(sample) > 0 else []
    return {'env': env, 'vhost': vhost, 'queue': queue, 'depth': depth,
            'sample': [{'routing_key': m['routing_key'], 'exchange': m['exchange'],
                        'payload_keys': _payload_keys(m['payload']),
                        'payload_length': len(m['payload'] or '')}
                       for m in msgs]}


def rabbitmq_purge_drain(env: str, vhost: str, queue: str, conf: dict, expect: int,
                        allow_envs: tuple = ('dev', 'stage'),
                        allow_any_queue: bool = False) -> dict:
    """Remove exactly `expect` messages from a queue; the checks — before the first request.

    Search: remove messages from a dlq, clean a dead letter queue, purge queue

    Args:
        env: the environment; `prod` passes only if it is in `allow_envs` (the caller
            decides itself whether it opened prod).
        vhost: the virtual host.
        queue: the queue; without `allow_any_queue` only a `_dl`-suffix and
            `unroutable` pass.
        conf: the environments config (`rabbitmq_fleet_conf`); None — the default file.
        expect: how many messages to remove; compared against the live `ready`.
        allow_envs: the environments where removal is allowed; by default prod is closed.
        allow_any_queue: True — disable the queue-name check.

    Returns:
        {'env', 'vhost', 'queue', 'removed', 'depth_before': {...},
        'messages': [{'routing_key', 'payload_keys'}]} — a summary without values,
        `removed` — how many actually went.

    ⚠ The endpoint is `POST …/get` with `ack_requeue_false`, NOT `DELETE …/contents`:
    the second erases the queue wholly and without checks.
    """
    conf = conf or rabbitmq_fleet_conf()
    one = _conn(env, conf)
    if env not in allow_envs:
        raise RuntimeError(f'environment {env!r} is not in allow_envs={list(allow_envs)} — '
                           f'removal is closed; prod is opened by the caller explicitly '
                           f'(allow_envs=({env!r}, ...))')
    if not allow_any_queue and not (queue.endswith(DLQ_SUFFIX) or queue in SAFE_QUEUES):
        raise RuntimeError(f"queue {queue!r} does not look like a DLQ (suffix {DLQ_SUFFIX!r} "
                           f"or a name from {list(SAFE_QUEUES)}); foreign queues — only with "
                           f'allow_any_queue=True')
    depth = _depth(one, vhost, queue)
    if depth['ready'] != int(expect):
        raise RuntimeError(f'depth changed, re-preview: ready={depth["ready"]} ≠ '
                           f'expect={int(expect)} — the depth has drifted since preview')
    if depth['consumers'] > 0:
        raise RuntimeError(f"queue {queue!r} has consumers "
                           f'(consumers={depth["consumers"]}) — drain would take messages '
                           f'from under them; wait or stop the consumers')
    path = (f'queues/{urllib.parse.quote(vhost, safe="")}/'
            f'{urllib.parse.quote(queue, safe="")}/get')
    body = {'count': int(expect), 'ackmode': DRAIN_ACKMODE, 'encoding': 'auto',
            'truncate': PEEK_TRUNCATE}
    got, err = rabbitmq_mgmt_request('POST', one['host'], path, one['user'], one['password'],
                                     one['port'], body=body, scheme='https')
    if err:
        raise RuntimeError(err)
    msgs = got or []
    return {'env': env, 'vhost': vhost, 'queue': queue, 'removed': len(msgs),
            'depth_before': depth,
            'messages': [{'routing_key': m.get('routing_key', ''),
                          'payload_keys': _payload_keys(m.get('payload', ''))}
                         for m in msgs]}


# ── private ──


def _conn(env: str, conf: dict) -> dict:
    """Environment credentials from the config; the same refusal text as the rabbit layer neighbours."""
    if env not in conf:
        raise RuntimeError(f'environment {env!r} is not in the config; available: '
                           f'{", ".join(sorted(conf))}')
    return conf[env]


def _depth(one: dict, vhost: str, queue: str) -> dict:
    """GET a queue → {'messages','ready','unacked','consumers'} (parsing — in rabbitmq_stats)."""
    path = f'queues/{urllib.parse.quote(vhost, safe="")}/{urllib.parse.quote(queue, safe="")}'
    got, err = rabbitmq_mgmt_request('GET', one['host'], path, one['user'], one['password'],
                                     one['port'], scheme='https')
    if err:
        raise RuntimeError(err)
    row = rabbitmq_stats_row(got if isinstance(got, dict) else {})
    return {'messages': row['messages'], 'ready': row['ready'],
            'unacked': row['unacked'], 'consumers': row['consumers']}


def _payload_keys(payload) -> list:
    """Top-level key names of a json payload; not json or not an object — [] (values are not touched)."""
    try:
        data = json.loads(payload)
    except (ValueError, TypeError):
        return []
    return list(data) if isinstance(data, dict) else []


def _main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('env')
    ap.add_argument('vhost')
    ap.add_argument('queue')
    ap.add_argument('--expect', type=int, default=0, help='how many to remove (required with --yes)')
    ap.add_argument('--yes', action='store_true', help='remove; without it — preview only')
    ap.add_argument('--allow-prod', action='store_true', help="add 'prod' to allow_envs")
    ap.add_argument('--any-queue', action='store_true', help='allow non-DLQ queues')
    ap.add_argument('--conf', default='', help='json file of the environments config; default ~/.config/rabbitmq_mgmt.json')
    args = ap.parse_args()
    try:
        conf = rabbitmq_fleet_conf(args.conf)
        view = rabbitmq_purge_preview(args.env, args.vhost, args.queue, conf)
        print(f"{args.env} {args.vhost} {args.queue}: messages={view['depth']['messages']} "
              f"ready={view['depth']['ready']} unacked={view['depth']['unacked']} "
              f"consumers={view['depth']['consumers']}")
        for n, m in enumerate(view['sample'], 1):
            print(f"  [{n}] routing_key={m['routing_key']!r} exchange={m['exchange']!r} "
                  f"keys={m['payload_keys']} len={m['payload_length']}")
        if not args.yes:
            print('preview only: nothing was deleted; to remove — --expect '
                  f"{view['depth']['ready']} --yes")
            raise SystemExit(0)
        if not args.expect:
            raise RuntimeError('--yes requires --expect N (N = the ready count from preview up for removal)')
        out = rabbitmq_purge_drain(args.env, args.vhost, args.queue, conf, args.expect,
                                   allow_envs=tuple(['dev', 'stage'] + (['prod'] if args.allow_prod else [])),
                                   allow_any_queue=args.any_queue)
    except RuntimeError as exc:
        raise SystemExit(f'error: {exc}')
    print(f"removed={out['removed']}")
    for n, m in enumerate(out['messages'], 1):
        print(f"  [{n}] routing_key={m['routing_key']!r} keys={m['payload_keys']}")
    raise SystemExit(0)


if __name__ == '__main__':
    _main()