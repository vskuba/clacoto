"""
Слить N сообщений из очереди (DLQ) — предпросмотр без значений и удаление с проверкой глубины.

Ищут словами: удалить сообщения из DLQ; почистить dead letter очередь; purge queue.

Чистят обычно DLQ: в основную очередь консьюмеры вернут сообщения теми же
смертями, а мёртвые лежат в `_dl` и будят алерты. `rabbitmq_queue_purge`
(`DELETE …/contents`) стирает очередь ЦЕЛИКОМ без единой проверки — здесь тот
же `POST …/get`, что у `rabbitmq_peek`, но с `ackmode: ack_requeue_false`:
выданные сообщения удаляются, и ровно `expect` штук.

## Что здесь

* `rabbitmq_purge_preview` — глубина очереди + до `sample` сообщений БЕЗ значений
  payload (routing_key, exchange, имена верхних ключей, длина): значения в DLQ
  лежат живыми кредитиалами и токенами — в терминал им нельзя;
* `rabbitmq_purge_drain` — удаляет ровно `expect` сообщений, но только пройдя
  заставы (порядок — до первого запроса к брокеру):
  1. среды нет в `allow_envs` — отказ (прод открывается только явным
     `allow_envs=('prod', ...)` со стороны вызывающего);
  2. имя очереди не `_dl`-хвост и не `unroutable` — отказ, сними сам
     `allow_any_queue` только понимая, что чистшь;
  3. текущий `ready != expect` — глубина уползла между preview и drain, снимай
     preview заново (кто-то публиковал или консюмер успел взять);
  4. у очереди живые консьюмеры — drain будет тянуть сообщения из-под них,
     снятие с живой очереди — не сюда.

⚠ Peek (`rabbitmq_peek`) сообщения **оставляет**, drain — **удаляет**: ackmode
противоположный. Не переноси `ack_requeue_true` из peek в drain и наоборот —
аргумент выведен в `DRAIN_ACKMODE`, наружу не отдаётся.

⚠ `removed` может оказаться меньше `expect`, если между GET глубины и POST get
очередь оскудела: считаемся с фактом, возвращаем столько, сколько реально ушло.

Конфиг доступов и порт — как у `rabbitmq_fleet` (`~/.config/rabbitmq_mgmt.json`,
scheme='https'), peek-запросы идут через `rabbitmq_peek` — одна механика соединения.

CLI:

    # предпросмотр (ничего не удаляет)
    python3 -m rabbitmq_.rabbitmq_purge prod acme_accounts apm_transaction_dl
    # удалить ровно 5 сообщений
    python3 -m rabbitmq_.rabbitmq_purge prod acme_accounts apm_transaction_dl --expect 5 --yes
    # прод открывается явным флагом; чужие имена очередей — --any-queue
    python3 -m rabbitmq_.rabbitmq_purge prod acme_accounts some_queue --expect 2 --yes \\
        --allow-prod --any-queue --conf ./rabbitmq_mgmt.json
"""
import argparse
import json
import urllib.parse

from rabbitmq_.rabbitmq_ import rabbitmq_mgmt_request
from rabbitmq_.rabbitmq_fleet import rabbitmq_fleet_conf
from rabbitmq_.rabbitmq_peek import PEEK_TRUNCATE, rabbitmq_peek
from rabbitmq_.rabbitmq_stats import rabbitmq_stats_row

DRAIN_ACKMODE = 'ack_requeue_false'  # выданные drain'ом сообщения удаляются с брокера
DLQ_SUFFIX = '_dl'                   # те же хвосты, что у rabbitmq_stats
SAFE_QUEUES = ('unroutable',)        # очередь без DLQ-хвоста, но по смыслу — мусорная


def rabbitmq_purge_preview(env: str, vhost: str, queue: str, conf: dict,
                           sample: int = 5) -> dict:
    """Глубина очереди + витрина head БЕЗ значений payload (ничего не удаляет).

    Ищут словами: посмотреть, что в DLQ, перед удалением; предпросмотр очереди
    без вывода секретов.

    Args:
        env: среда из конфига (`prod`/`stage`/`dev`).
        vhost: виртуальный хост.
        queue: очередь (обычно DLQ).
        conf: конфиг сред (`rabbitmq_fleet_conf`); None — файл по умолчанию.
        sample: сколько сообщений head показать; 0 — только глубина.

    Returns:
        {'env', 'vhost', 'queue', 'depth': {'messages', 'ready', 'unacked',
        'consumers'}, 'sample': [{'routing_key', 'exchange', 'payload_keys',
        'payload_length'}]}.

    ⚠ Значения payload в ответе отсутствуют по построению: берутся только имена
    верхних ключей и длина. Не добавляй в вывод значения — в DLQ лежат чужие
    креды ровно потому, что туда сваливают то, что не сумели разобрать.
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
    """Удалить ровно `expect` сообщений из очереди; заставы — до первого запроса.

    Ищут словами: удалить сообщения из DLQ; почистить dead letter очередь;
    purge queue.

    Args:
        env: среда; `prod` проходит только если он в `allow_envs` (вызывающий
            решает сам, прод ли он открыл).
        vhost: виртуальный хост.
        queue: очередь; без `allow_any_queue` проходят только `_dl`-хвост и
            `unroutable`.
        conf: конфиг сред (`rabbitmq_fleet_conf`); None — файл по умолчанию.
        expect: сколько сообщений удалить; сверяется с живым `ready`.
        allow_envs: среды, которым разрешено удаление; по умолчанию прод закрыт.
        allow_any_queue: True — отключить проверку имени очереди.

    Returns:
        {'env', 'vhost', 'queue', 'removed', 'depth_before': {...},
        'messages': [{'routing_key', 'payload_keys'}]} — сводка без значений,
        `removed` — сколько реально ушло.

    ⚠ Эндпоинт — `POST …/get` с `ack_requeue_false`, а НЕ `DELETE …/contents`:
    second стирает очередь целиком и без проверок.
    """
    conf = conf or rabbitmq_fleet_conf()
    one = _conn(env, conf)
    if env not in allow_envs:
        raise RuntimeError(f'среда {env!r} не в allow_envs={list(allow_envs)} — '
                           f'удаление закрыто; прод открывается вызывающим явно '
                           f'(allow_envs=({env!r}, ...))')
    if not allow_any_queue and not (queue.endswith(DLQ_SUFFIX) or queue in SAFE_QUEUES):
        raise RuntimeError(f'очередь {queue!r} не похожа на DLQ (хвост {DLQ_SUFFIX!r} '
                           f'или имя из {list(SAFE_QUEUES)}); чужие очереди — только с '
                           f'allow_any_queue=True')
    depth = _depth(one, vhost, queue)
    if depth['ready'] != int(expect):
        raise RuntimeError(f'depth changed, re-preview: ready={depth["ready"]} ≠ '
                           f'expect={int(expect)} — глубина уползла с момента preview')
    if depth['consumers'] > 0:
        raise RuntimeError(f'у очереди {queue!r} консьюмеры '
                           f'(consumers={depth["consumers"]}) — drain снял бы сообщения '
                           f'из-под них; дождись или останови консьюмеров')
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


# ── приватное ──


def _conn(env: str, conf: dict) -> dict:
    """Креды среды из конфига; тот же текст отказа, что у соседей по кроличьему слою."""
    if env not in conf:
        raise RuntimeError(f'среды {env!r} нет в конфиге; есть: '
                           f'{", ".join(sorted(conf))}')
    return conf[env]


def _depth(one: dict, vhost: str, queue: str) -> dict:
    """GET очереди → {'messages','ready','unacked','consumers'} (разбор — у rabbitmq_stats)."""
    path = f'queues/{urllib.parse.quote(vhost, safe="")}/{urllib.parse.quote(queue, safe="")}'
    got, err = rabbitmq_mgmt_request('GET', one['host'], path, one['user'], one['password'],
                                     one['port'], scheme='https')
    if err:
        raise RuntimeError(err)
    row = rabbitmq_stats_row(got if isinstance(got, dict) else {})
    return {'messages': row['messages'], 'ready': row['ready'],
            'unacked': row['unacked'], 'consumers': row['consumers']}


def _payload_keys(payload) -> list:
    """Имена верхних ключей json-payload'а; не json или не объект — [] (значения не трогаем)."""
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
    ap.add_argument('--expect', type=int, default=0, help='сколько удалить (нужен с --yes)')
    ap.add_argument('--yes', action='store_true', help='удалить; без него — только preview')
    ap.add_argument('--allow-prod', action='store_true', help="добавить 'prod' в allow_envs")
    ap.add_argument('--any-queue', action='store_true', help='разрешить очереди не-DLQ')
    ap.add_argument('--conf', default='', help='json-файл конфига сред; по умолчанию ~/.config/rabbitmq_mgmt.json')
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
            print('только предпросмотр: ничего не удалено; для удаления — --expect '
                  f"{view['depth']['ready']} --yes")
            raise SystemExit(0)
        if not args.expect:
            raise RuntimeError('с --yes нужен --expect N (N = готовый к удалению ready из preview)')
        out = rabbitmq_purge_drain(args.env, args.vhost, args.queue, conf, args.expect,
                                   allow_envs=tuple(['dev', 'stage'] + (['prod'] if args.allow_prod else [])),
                                   allow_any_queue=args.any_queue)
    except RuntimeError as exc:
        raise SystemExit(f'ошибка: {exc}')
    print(f"removed={out['removed']}")
    for n, m in enumerate(out['messages'], 1):
        print(f"  [{n}] routing_key={m['routing_key']!r} keys={m['payload_keys']}")
    raise SystemExit(0)


if __name__ == '__main__':
    _main()
