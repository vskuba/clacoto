"""
Queue statistics of a cloud console vhost: delivery counters, DLX, "received but not acknowledged".

Search: queue statistics of a vhost with dlx and not acked, how did the message get into the dl queue, delivery counters of rabbit queues
Documentation: rabbitmq

Born on a consumer DLQ analysis (2026-11). The question "how did the message get into
`_dl`" was solved not by looking at the message (`/get_messages` of the console LB is cut, see
`rabbitmq_peek`), but by the arithmetic of `message_stats` of the main queue: `get` 53896
against `ack` 53841 with `redeliver` 54 — of the 55 unacknowledged, 54 came back to the
queue on pod kill during a deploy, and exactly one was rejected into DLX (1 lies in the DLQ).
`rabbitmq_fleet` does not show such fields — it is about overview and cleanup, and this is about
analyzing one queue.

## Fields of a row

* `type`, `dlx` (`x-dead-letter-exchange` → routing key), `policy`;
* `messages` / `ready` / `unacked`, `consumers`;
* `publish`, `get`, `deliver`, `ack`, `redeliver` — cumulative `message_stats` counters
  **since the last node restart** (not for all time);
* `not_acked` = `get + deliver − ack` — how many handed-out messages are not
  acknowledged: rejected (nack/reject) or returned on channel break;
* `dead_est` = `not_acked − redeliver` (for queues with DLX) — an estimate of how many
  went to DLX: the ones returned on break are later delivered again and land
  in `redeliver`, the rejected ones do not. Compare with the number of messages in `_dl`.

⚠ **An empty `message_stats` on a DLQ means nothing.** A message that got there
dead-lettered is not counted as `publish` in the target queue: `_dl` with five fresh
messages shows `pub=0`. The conclusion "stats are empty — the message is old, before
the restart" is wrong (verified on `crypto_callback_processing_dl`, 2026-11).
The counters live on the main queue — look at `dead_est` there.

⚠ `consumers=0` on a queue with swarrot is normal: the consumer takes messages
via `basic.get` (`get` grows, not `deliver`) and is not counted as a subscriber.

The access config and port are as in `rabbitmq_fleet` (`~/.config/rabbitmq_mgmt.json`).

CLI:

    # all queues of the vhost: DLQ with messages on top
    python3 -m rabbitmq_.rabbitmq_stats --env prod --vhost acme_payment_gateway
    # a pair of queues
    python3 -m rabbitmq_.rabbitmq_stats --env prod --vhost acme_payment_gateway \\
        --queue check_payment_status --queue check_payment_status_dl

Read-only: nothing is published, taken or deleted.
"""
import argparse
import urllib.parse

from clacoto_tools.rabbitmq_.rabbitmq_ import rabbitmq_mgmt_get
from clacoto_tools.rabbitmq_.rabbitmq_fleet import rabbitmq_fleet_conf

RABBITMQ_STATS_DLQ_SUFFIX = '_dl'
RABBITMQ_STATS_COUNTERS = ('publish', 'get', 'deliver', 'ack', 'redeliver')


def rabbitmq_stats_queues(env: str, vhost: str, queues=(), conf: dict | None = None) -> list:
    """Queue statistics rows of a vhost (see `rabbitmq_stats_row`).

    Search: vhost queue statistics, rabbitmq queue depth, how many messages are in the queues

    Args:
        env: the environment from the config (`prod`/`stage`/`dev`).
        vhost: the virtual host.
        queues: queue names; empty — all queues of the vhost.
        conf: the environments config; None — `rabbitmq_fleet_conf()`.

    Returns:
        rows, sorted: DLQ with messages, others with messages, the rest.
    """
    conf = conf or rabbitmq_fleet_conf()
    if env not in conf:
        raise RuntimeError(f'environment {env!r} is not in the config; available: {", ".join(sorted(conf))}')
    one = conf[env]
    base = f'queues/{urllib.parse.quote(vhost, safe="")}'
    if queues:
        raw = [_get(one, f'{base}/{urllib.parse.quote(q, safe="")}') for q in queues]
    else:
        raw = _get(one, base) or []
    return rabbitmq_stats_sort([rabbitmq_stats_row(q) for q in raw])


def rabbitmq_stats_row(queue: dict) -> dict:
    """Management-API queue JSON → flat statistics row (no network).

    Search: flat statistics row from queue json, management api queue json flattened, counters of one queue in one dict
    """
    args = queue.get('arguments') or {}
    stats = queue.get('message_stats') or {}
    counters = {name: int(stats.get(name) or 0) for name in RABBITMQ_STATS_COUNTERS}
    messages = int(queue.get('messages') or 0)
    not_acked = counters['get'] + counters['deliver'] - counters['ack']
    dlx = args.get('x-dead-letter-exchange')
    return {
        'name': queue.get('name', ''),
        'type': queue.get('type', ''),
        'dlx': f"{dlx} -> {args.get('x-dead-letter-routing-key', '')}" if dlx else '',
        'policy': queue.get('policy') or '',
        'messages': messages,
        'ready': int(queue.get('messages_ready') or 0),
        'unacked': int(queue.get('messages_unacknowledged') or 0),
        'consumers': int(queue.get('consumers') or 0),
        **counters,
        'not_acked': not_acked,
        'dead_est': max(not_acked - counters['redeliver'], 0) if dlx else 0,
        'dlq': queue.get('name', '').endswith(RABBITMQ_STATS_DLQ_SUFFIX),
    }


def rabbitmq_stats_sort(rows: list) -> list:
    """DLQ with messages → others with messages → the rest; within — by name.

    Search: dlqs with messages first in the table, queue rows ordered by pain, sort queue statistics for the report
    """
    return sorted(rows, key=lambda r: (not (r['dlq'] and r['messages']), not r['messages'],
                                       r['name']))


def rabbitmq_stats_format(row: dict) -> str:
    """A table row: name, type, counters, not_acked, estimate of those gone to DLX.

    Search: table row of queue statistics, name type counters and not acked in a line, render a queue stats line
    """
    marks = []
    if row['dlx']:
        marks.append(f"dlx {row['dlx']}")
    if row['dead_est']:
        marks.append(f"~{row['dead_est']} went to DLX")
    return (f"{row['name']:<44} {row['type']:<8} msgs={row['messages']:<5} "
            f"ready={row['ready']:<5} unacked={row['unacked']:<4} cons={row['consumers']:<3} "
            f"pub={row['publish']:<7} get={row['get']:<7} deliver={row['deliver']:<7} "
            f"ack={row['ack']:<7} redeliver={row['redeliver']:<5} not_acked={row['not_acked']:<5}"
            + ('  ' + '; '.join(marks) if marks else ''))


def _get(one: dict, path: str):
    """GET the environment management API; error — RuntimeError with the broker text."""
    got, err = rabbitmq_mgmt_get(one['host'], path, one['user'], one['password'], one['port'],
                                 scheme='https')
    if err:
        raise RuntimeError(err)
    return got


def _main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--env', required=True)
    ap.add_argument('--vhost', required=True)
    ap.add_argument('--queue', action='append', default=[], help='repeatable; empty — all')
    ap.add_argument('--config', default='')
    args = ap.parse_args()
    try:
        rows = rabbitmq_stats_queues(args.env, args.vhost, args.queue,
                                     rabbitmq_fleet_conf(args.config))
    except RuntimeError as exc:
        raise SystemExit(f'error: {exc}')
    for row in rows:
        print(rabbitmq_stats_format(row))


if __name__ == '__main__':
    _main()