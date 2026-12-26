"""
Re-send dead letter messages from a DLQ back into the work queue: dry-run first, a real move by permission.

Search: re-send messages from a dead letter queue back to the work queue, move dead letter messages back to the queue, republish a message from a DLQ, return a dead message to the original queue, shovel from a dead letter queue, replay rejected messages
Documentation: rabbitmq

The loss-free mechanic is a temporary dynamic shovel created on the broker
(`PUT /api/parameters/shovel/{vhost}/{name}`, `ack-mode` 'on-confirm'): the source drops
a message only after the destination has confirmed publishing it — a crash, a broker
error, a timeout leave the rest in the DLQ, nothing is lost. The HTTP get→publish way is
deliberately absent: `…/get` with `ack_requeue_false` takes the message OFF the source
before anything publishes it, and a crash between the two calls loses it — for
dead-lettered payment events that window is unacceptable. No shovel plugin on the broker
(a 404 on `/api/shovels`) — refusal, the lossy path is not a fallback. `preview` reads
with requeue only, as `rabbitmq_peek` does — read-only by construction.

One shovel carries ONE destination, so a real move first peeks the head of the source
(read-only, up to `PLAN_PEEK` messages) and builds the plan. Where a message goes back
(`_destination`, by priority):

1. `to_queue` — everything into one queue (`--to`);
2. the message's own `routing_key` — in a DLQ it is usually the name of the original
   queue: the DLX republishes with the key the message was given;
3. the first `x-death` entry — the `exchange` + `routing-keys` from life before death
   (an `unroutable` message has an empty key, only `x-death` saves it).

A head message without any key — refusal before a shovel is created; `to_queue` rescues
it. Different destinations among the peeked head — refusal too: a shovel cannot filter
per message, pass `--to` and everything lands in one staging queue. The judgement covers
the first `PLAN_PEEK` messages; what lives deeper is visible through `preview`.

The shovel republishes messages as they are: `x-death`/`x-first-death-*` headers stay
with the message — the price of a transfer that never copies the payload through the
tool. Payload VALUES therefore cannot leak into the reports at all.

## Checks of a real move (before the first request)

* the environment is not in `allow_envs` — refusal (prod opens only from the caller);
* a prod-looking host/vhost (a name holding `prod`) without `allow_prod` — refusal;
* the source is not `_dl`-shaped and not `unroutable` — refusal, unless `allow_any_queue`;
* the source has live consumers — refusal: the shovel would pull from under them;
* after the plan: the destination queue/exchange does not exist — refusal (otherwise the
  shovel would declare a queue itself or publish into the void);
* the shovel plugin is not enabled — refusal.

Progress is polled through `GET /api/shovels/{vhost}` until the shovel terminates or
disappears (a dynamic shovel with `src-delete-after` deletes itself when done); the
parameter is deleted in `finally` regardless — on an error or a timeout too. `moved` is
the depth before minus the depth after. A silent success is not trusted: `terminated`
with a non-empty `reason`/`error` (a died shovel says the same word as a done one) is a
refusal naming the reason, and `moved` smaller than asked while the source still holds
messages is a refusal too. Either way NOTHING is lost — on-confirm the unconfirmed stayed
in the DLQ — and the CLI exits 1 with the reason in the line.

The access config and the scheme are as in `rabbitmq_fleet`/`rabbitmq_purge`
(`~/.config/rabbitmq_mgmt.json`, https); the shovel connects to the same host over
amqps:5671 — the URI with credentials is never printed. A broker whose certificate the
shovel's Erlang (≥26) client does not trust dies with a peer-verification reason: point
it at the CA file with `--cacertfile` (goes to `src-tls`/`dest-tls`, `verify`
'verify_peer'); empty — the broker's defaults.

CLI:

    # dry run: depth, routing keys, destinations, death reasons — nothing is taken
    python3 -m rabbitmq_.rabbitmq_resend stage acme_orders orders_dl
    # move at most 20 messages; a prod-looking address — only with --allow-prod
    python3 -m rabbitmq_.rabbitmq_resend stage acme_orders orders_dl --limit 20 --yes
    # destinations differ — into one queue
    python3 -m rabbitmq_.rabbitmq_resend dev acme_orders unroutable --to orders --yes

Exit codes: 0 — ok (a preview too), 1 — an error or a refusal.
"""
import argparse
import re
import time
import urllib.parse
import uuid

from clacoto_tools.rabbitmq_.rabbitmq_ import rabbitmq_mgmt_request
from clacoto_tools.rabbitmq_.rabbitmq_fleet import rabbitmq_fleet_conf
from clacoto_tools.rabbitmq_.rabbitmq_peek import PEEK_TRUNCATE
from clacoto_tools.rabbitmq_.rabbitmq_purge import DLQ_SUFFIX, SAFE_QUEUES
from clacoto_tools.rabbitmq_.rabbitmq_stats import rabbitmq_stats_row

PLAN_PEEK = 1000                      # head messages whose destinations make the shovel plan
SHOVEL_PREFIX = 'clacoto-resend'      # a temporary shovel's name: visible, own, deletable
SHOVEL_POLL = 0.5                     # seconds between status checks
SHOVEL_TIMEOUT = 300.0                # a move that did not finish by now is interrupted
PROD_LOOK_RX = re.compile(r'prod', re.IGNORECASE)    # 'prod'/'production' in a host or vhost


def rabbitmq_resend_preview(env: str, vhost: str, source: str, conf: dict | None = None,
                            limit: int = 0, to_queue: str = '', sample: int = 10) -> dict:
    """What a re-send would move: depth, routing keys, destinations, death reasons; takes nothing.

    Search: re-send messages from a dead letter queue back to the work queue, look what a
    DLQ replay would move, preview a dead letter queue resend

    Args:
        env: the environment from the config (`prod`/`stage`/`dev`).
        vhost: the virtual host.
        source: the source queue (usually a DLQ).
        conf: the environments config (`rabbitmq_fleet_conf`); None — the default file.
        limit: the cap of a future move; 0 — everything ready (the cap only shortens the listing).
        to_queue: force one destination queue for all messages; empty — the original routing key.
        sample: how many head messages to list; 0 — depth only.

    Returns:
        {'env', 'vhost', 'source', 'depth': {'messages','ready','unacked','consumers'},
        'to_queue', 'dry_run': True, 'destinations': [...], 'sample': [{'routing_key',
        'destination', 'deaths'}]}, `destination` — {'exchange','routing_key'} or None
        (nowhere to re-send).
    """
    conf = conf or rabbitmq_fleet_conf()
    one = _conn(env, conf)
    depth = _depth(one, vhost, source)
    count = min(int(sample), int(limit)) if int(limit) > 0 else int(sample)
    msgs = _fetch(one, vhost, source, count, truncate=PEEK_TRUNCATE) if int(count) > 0 else []
    sample_rows = [{'routing_key': m.get('routing_key', ''),
                    'destination': _destination(m, to_queue),
                    'deaths': _death_lines(m)} for m in msgs]
    return {'env': env, 'vhost': vhost, 'source': source, 'depth': depth,
            'to_queue': to_queue, 'dry_run': True,
            'destinations': sorted({_dest_str(r['destination']) for r in sample_rows}),
            'sample': sample_rows}


def rabbitmq_resend_move(env: str, vhost: str, source: str, conf: dict | None = None,
                         limit: int = 0, to_queue: str = '',
                         allow_envs: tuple = ('dev', 'stage'), allow_prod: bool = False,
                         allow_any_queue: bool = False,
                         plan_peek: int = PLAN_PEEK, cacertfile: str = '') -> dict:
    """Move messages from a DLQ back into the work queue with a temporary shovel; the checks — before the first request.

    Search: re-send messages from a dead letter queue back to the work queue, move dead
    letter messages back to the queue, replay a rejected message into the original queue

    The move never removes messages itself: a dynamic shovel with `ack-mode` 'on-confirm'
    transfers them broker-side, so an error at any moment leaves the rest in the source.

    Args:
        env: the environment; `prod` passes only when it is in `allow_envs` (the caller decides).
        vhost: the virtual host.
        source: the source queue; without `allow_any_queue` only a `_dl`-suffix name
            and `unroutable` pass.
        conf: the environments config (`rabbitmq_fleet_conf`); None — the default file.
        limit: at most this many messages (`src-delete-after`); 0 — everything ready at
            the check moment (`queue-length`).
        to_queue: force one destination queue for all messages; empty — the routing key
            of the message itself, then the `x-death` routing key.
        allow_envs: environments where a move is allowed; by default prod is closed.
        allow_prod: prod-looking HOST/VHOST (a name holding `prod`) opens only by this flag.
        allow_any_queue: True — disable the source-name check.
        plan_peek: how many head messages the destination plan is judged on.
        cacertfile: a CA file for the shovel's amqps TLS (`src-tls`/`dest-tls`, verify
            'verify_peer'); empty — the broker's defaults.

    Returns:
        {'env', 'vhost', 'source', 'depth_before', 'depth_after', 'dry_run': False,
        'moved', 'shovel', 'plan': [{'routing_key', 'destination', 'reasons'}]} — without
        payload values; `plan` — what the peeked head said before the shovel started.

    ⚠ Different destinations among the peeked head — refusal: one shovel is one
    destination; `to_queue` (--to) moves everything into one queue instead.
    ⚠ A shovel that `terminated` with a `reason` (TLS, auth, a lost queue — the word is
    the same for a died one and a done one), or moved less than asked while the source is
    still non-empty — refusal naming the reason; nothing is lost, the CLI exits 1.
    """
    conf = conf or rabbitmq_fleet_conf()
    one = _conn(env, conf)
    if env not in allow_envs:
        raise RuntimeError(f'environment {env!r} is not in allow_envs={list(allow_envs)} — '
                           f'a move is closed; prod is opened by the caller explicitly '
                           f'(allow_envs=({env!r}, ...))')
    if not allow_prod and (PROD_LOOK_RX.search(str(one['host']))
                           or PROD_LOOK_RX.search(str(vhost))):
        raise RuntimeError(f'address {one["host"]!r}/{vhost!r} looks like production — '
                           f'a move is closed; an explicit allow_prod (--allow-prod) opens it')
    if not allow_any_queue and not (source.endswith(DLQ_SUFFIX) or source in SAFE_QUEUES):
        raise RuntimeError(f"source {source!r} does not look like a DLQ (suffix {DLQ_SUFFIX!r} "
                           f"or a name from {list(SAFE_QUEUES)}); foreign sources — only with "
                           f'allow_any_queue=True')
    depth = _depth(one, vhost, source)
    if depth['consumers'] > 0:
        raise RuntimeError(f"source {source!r} has consumers "
                           f"(consumers={depth['consumers']}) — the shovel would pull messages "
                           f'from under them; wait or stop the consumers')
    remaining = int(limit) if int(limit) > 0 else int(depth['ready'] or 0)
    if remaining <= 0:
        return {'env': env, 'vhost': vhost, 'source': source, 'depth_before': depth,
                'depth_after': depth, 'dry_run': False, 'moved': 0, 'shovel': '', 'plan': []}
    # The plan is made on a safe peek (requeue): nothing has left the source yet, so a
    # refusal here costs nothing.
    msgs = _fetch(one, vhost, source, min(int(plan_peek), remaining), truncate=PEEK_TRUNCATE)
    plan = [{'routing_key': m.get('routing_key', ''), 'destination': _destination(m, to_queue),
             'reasons': sorted({str(ev.get('reason', '?')) for ev in _xdeath(m)})}
            for m in msgs]
    if not plan:
        # the queue emptied itself between the depth and the peek — nothing to shovel.
        return {'env': env, 'vhost': vhost, 'source': source, 'depth_before': depth,
                'depth_after': depth, 'dry_run': False, 'moved': 0, 'shovel': '', 'plan': []}
    for n, row in enumerate(plan, 1):
        if row['destination'] is None:
            raise RuntimeError(f'message #{n} of the head has no routing key and no x-death '
                               f'routing key — nowhere to re-send; pass to_queue')
    groups = {_dest_str(row['destination']) for row in plan}
    if len(groups) > 1:
        raise RuntimeError(f'nothing moved: the head of the queue resolves to '
                           f'{len(groups)} different destinations '
                           f'({", ".join(sorted(groups))}) — a shovel carries one destination; '
                           f'pass to_queue (--to) or split the DLQ')
    dest = plan[0]['destination']
    _shovel_require(one, vhost)
    _require_destination(one, vhost, dest)
    name = f'{SHOVEL_PREFIX}-{uuid.uuid4().hex[:8]}'
    _shovel_add(one, vhost, name, source, dest, int(limit) if int(limit) > 0 else 0,
                cacertfile)
    try:
        _shovel_wait(one, vhost, name, source)
    finally:
        _shovel_delete(one, vhost, name)
    after = _depth(one, vhost, source)
    moved = max(0, int(depth['messages']) - int(after['messages']))
    expected = min(int(limit) or int(depth['messages']), int(depth['messages']))
    if moved < expected and int(after['messages']) > 0:
        raise RuntimeError(f'the shovel finished but moved {moved} of {expected}: '
                           f'{after["messages"]} still sit in {source!r} — nothing is lost '
                           f'(on-confirm left them in the source); look into the broker log '
                           f'for {name!r} and repeat the move')
    return {'env': env, 'vhost': vhost, 'source': source, 'depth_before': depth,
            'depth_after': after, 'dry_run': False, 'moved': moved, 'shovel': name,
            'plan': plan}


# ── private ──


def _conn(env: str, conf: dict) -> dict:
    """Environment credentials from the config; the same refusal text as the rabbit layer neighbours."""
    if env not in conf:
        raise RuntimeError(f'environment {env!r} is not in the config; available: '
                           f'{", ".join(sorted(conf))}')
    return conf[env]


def _api(method: str, one: dict, path: str, body: dict | None = None) -> tuple:
    """One management call for this module: https, the environment's credentials."""
    return rabbitmq_mgmt_request(method, one['host'], path, one['user'], one['password'],
                                 one['port'], body=body, scheme='https')


def _depth(one: dict, vhost: str, queue: str) -> dict:
    """GET a queue → {'messages','ready','unacked','consumers'} (parsing — in rabbitmq_stats)."""
    path = f'queues/{urllib.parse.quote(vhost, safe="")}/{urllib.parse.quote(queue, safe="")}'
    got, err = _api('GET', one, path)
    if err:
        raise RuntimeError(err)
    row = rabbitmq_stats_row(got if isinstance(got, dict) else {})
    return {'messages': row['messages'], 'ready': row['ready'],
            'unacked': row['unacked'], 'consumers': row['consumers']}


def _fetch(one: dict, vhost: str, queue: str, count: int, truncate: int = 0) -> list:
    """One page of `POST …/get` with requeue — the message STAYS in the queue; peek only.

    `truncate` shortens the payload in the answer; properties (the `x-death` of the plan)
    are not touched by truncation.
    """
    path = (f'queues/{urllib.parse.quote(vhost, safe="")}/'
            f'{urllib.parse.quote(queue, safe="")}/get')
    body = {'count': int(count), 'ackmode': 'ack_requeue_true', 'encoding': 'auto'}
    if int(truncate) > 0:
        body['truncate'] = int(truncate)
    got, err = _api('POST', one, path, body)
    if err:
        raise RuntimeError(err)
    return got or []


def _uri(one: dict, vhost: str) -> str:
    """The shovel's AMQP URI: amqps to the standard 5671 port of the console host. Never printed."""
    return (f'amqps://{urllib.parse.quote(str(one["user"]))}:'
            f'{urllib.parse.quote(str(one["password"]))}@{one["host"]}/'
            f'{urllib.parse.quote(vhost or "/", safe="")}')


def _shovel_require(one: dict, vhost: str) -> None:
    """Is the shovel plugin alive: the 404 on the status endpoint — the plugin is off; refusal."""
    _, err = _api('GET', one, f'shovels/{urllib.parse.quote(vhost, safe="")}')
    if err and 'HTTP 404' in err:
        raise RuntimeError('the shovel plugin is not enabled on this broker — a re-send '
                           'refuses; the lossy get/publish path is not a fallback')
    if err:
        raise RuntimeError(err)


def _require_destination(one: dict, vhost: str, dest: dict) -> None:
    """The destination exists: otherwise the shovel would declare a queue or publish into the void."""
    if dest['exchange']:
        path = (f'exchanges/{urllib.parse.quote(vhost, safe="")}/'
                f'{urllib.parse.quote(dest["exchange"], safe="")}')
        kind = f'exchange {dest["exchange"]!r}'
    else:
        path = (f'queues/{urllib.parse.quote(vhost, safe="")}/'
                f'{urllib.parse.quote(dest["routing_key"], safe="")}')
        kind = f'queue {dest["routing_key"]!r}'
    _, err = _api('GET', one, path)
    if err and 'HTTP 404' in err:
        raise RuntimeError(f'the destination {kind} does not exist in {vhost!r} — a re-send '
                           f'refuses: a shovel would declare the queue itself')
    if err:
        raise RuntimeError(err)


def _shovel_add(one: dict, vhost: str, name: str, source: str, dest: dict,
                count: int, cacertfile: str = '') -> None:
    """PUT the temporary dynamic shovel: on-confirm acks, self-delete after N or the queue length."""
    uri = _uri(one, vhost)
    value = {'src-protocol': 'amqp', 'src-uri': uri, 'src-queue': source,
             'dest-protocol': 'amqp', 'dest-uri': uri, 'ack-mode': 'on-confirm',
             'src-delete-after': int(count) if int(count) > 0 else 'queue-length'}
    if cacertfile:
        tls = {'cacertfile': str(cacertfile), 'verify': 'verify_peer'}
        value['src-tls'], value['dest-tls'] = dict(tls), tls
    if dest['exchange']:
        value['dest-exchange'] = dest['exchange']
        value['dest-exchange-key'] = dest['routing_key']
    else:
        value['dest-queue'] = dest['routing_key']
    _, err = _api('PUT', one, f'parameters/shovel/'
                              f'{urllib.parse.quote(vhost, safe="")}/'
                              f'{urllib.parse.quote(name, safe="")}', {'value': value})
    if err:
        raise RuntimeError(f'the broker did not accept the temporary shovel: {err}')


def _shovel_wait(one: dict, vhost: str, name: str, source: str) -> None:
    """Poll the status until the shovel terminates or disappears (a done dynamic shovel deletes itself)."""
    deadline = time.monotonic() + SHOVEL_TIMEOUT
    while True:
        rows, err = _api('GET', one, f'shovels/{urllib.parse.quote(vhost, safe="")}')
        if err:
            raise RuntimeError(f'the shovel status went away mid-move (the parameter is '
                               f'deleted anyway): {err}')
        row = next((r for r in rows or [] if isinstance(r, dict) and r.get('name') == name),
                   None)
        if row is None:
            return
        if row.get('state') == 'terminated':
            reason = str(row.get('reason') or row.get('error') or '').strip()
            if reason:                                   # a died one says 'terminated' too
                raise RuntimeError(f'shovel {name!r} terminated with an error: {reason} — '
                                   f'what is not confirmed is still in {source!r}, nothing '
                                   f'is lost; fix the cause (amqps TLS — --cacertfile) '
                                   f'and repeat the move')
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(f'shovel {name!r} did not finish within {SHOVEL_TIMEOUT:g}s — '
                               f'interrupted; what was not confirmed is still in the source')
        time.sleep(SHOVEL_POLL)


def _shovel_delete(one: dict, vhost: str, name: str) -> None:
    """Delete the shovel parameter: always, from `finally`; 404 — it deleted itself, that is ok."""
    _, err = _api('DELETE', one, f'parameters/shovel/'
                                f'{urllib.parse.quote(vhost, safe="")}/'
                                f'{urllib.parse.quote(name, safe="")}')
    if err and 'HTTP 404' not in err:
        raise RuntimeError(f'shovel {name!r} was NOT removed — it may keep moving messages '
                           f'forever; delete the shovel parameter by hand: {err}')


def _xdeath(msg: dict) -> list:
    """`properties.x-death` as a flat list of death events, both API shapes.

    Shape A (queue-mapped): {'orders': [{'reason': ..., 'queue': ..., 'exchange': ...,
    'routing-keys': [...]}]}; shape B (flat): {'queue': ..., 'reason': ..., ...}.
    """
    out = []
    for entry in (msg.get('properties') or {}).get('x-death') or []:
        if 'reason' in entry or 'queue' in entry:
            out.append(entry)
        else:
            for events in entry.values():
                out.extend(ev for ev in (events or []) if isinstance(ev, dict))
    return out


def _destination(msg: dict, to_queue: str) -> dict | None:
    """Where to re-send: to_queue → own routing_key → first x-death routing key → None."""
    if to_queue:
        return {'exchange': '', 'routing_key': to_queue}
    if msg.get('routing_key'):
        return {'exchange': '', 'routing_key': msg['routing_key']}
    for ev in _xdeath(msg):
        for key in ev.get('routing-keys') or []:
            if key:
                return {'exchange': ev.get('exchange', ''), 'routing_key': key}
    return None


def _death_lines(msg: dict) -> list:
    """['reason @ time -> queue'] — the same display as `rabbitmq_peek` deaths."""
    return [f"{ev.get('reason', '?')} @ {ev.get('time', '?')} -> {ev.get('queue', '?')}"
            for ev in _xdeath(msg)]


def _dest_str(dest: dict | None) -> str:
    """A destination for a line: 'orders' or 'events -> order.created'; None — '???'."""
    if dest is None:
        return '???'
    return dest['routing_key'] if not dest['exchange'] \
        else f"{dest['exchange']} -> {dest['routing_key']}"


def _main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('env')
    ap.add_argument('vhost')
    ap.add_argument('source')
    ap.add_argument('--to', default='', help='one target queue for all; empty — the original routing key')
    ap.add_argument('--limit', type=int, default=0, help='how many to move; 0 — all ready')
    ap.add_argument('--sample', type=int, default=10, help='how many messages to list in the preview')
    ap.add_argument('--yes', action='store_true', help='move; without it — preview only')
    ap.add_argument('--allow-prod', action='store_true',
                    help="add 'prod' to allow_envs and open prod-looking hosts/vhosts")
    ap.add_argument('--any-queue', action='store_true', help='allow a source not named like a DLQ')
    ap.add_argument('--cacertfile', default='',
                    help='a CA file for the shovel TLS (amqps); empty — the broker defaults')
    ap.add_argument('--conf', default='', help='json file of the environments config; default ~/.config/rabbitmq_mgmt.json')
    args = ap.parse_args()
    try:
        conf = rabbitmq_fleet_conf(args.conf)
        if not args.yes:
            view = rabbitmq_resend_preview(args.env, args.vhost, args.source, conf,
                                           limit=args.limit, to_queue=args.to,
                                           sample=args.sample)
            depth = view['depth']
            print(f"{args.env} {args.vhost} {args.source}: messages={depth['messages']} "
                  f"ready={depth['ready']} unacked={depth['unacked']} "
                  f"consumers={depth['consumers']}")
            for n, row in enumerate(view['sample'], 1):
                print(f"  [{n}] routing_key={row['routing_key']!r} -> "
                      f"{_dest_str(row['destination'])}")
                for line in row['deaths']:
                    print(f'      death: {line}')
            print(f"preview only: nothing was moved; to move "
                  f"{args.limit or depth['ready']} — --yes")
            raise SystemExit(0)
        out = rabbitmq_resend_move(args.env, args.vhost, args.source, conf, limit=args.limit,
                                   to_queue=args.to, cacertfile=args.cacertfile,
                                   allow_envs=tuple(['dev', 'stage']
                                                    + (['prod'] if args.allow_prod else [])),
                                   allow_prod=args.allow_prod, allow_any_queue=args.any_queue)
    except RuntimeError as exc:
        raise SystemExit(f'error: {exc}')
    print(f"moved={out['moved']}")
    for n, row in enumerate(out['plan'], 1):
        print(f"  [{n}] routing_key={row['routing_key']!r} -> {_dest_str(row['destination'])} "
              f"reasons={row['reasons']}")
    left = out['depth_after']['messages']
    if left:
        print(f"  rest in {args.source}: {left}")
    raise SystemExit(0)


if __name__ == '__main__':
    _main()
