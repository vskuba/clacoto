"""
Ошибки в журнале магазина: строки ERROR и номера заказов в них.

Ищут словами: найти ошибки в логе; разбор журнала заказов; какие заказы падали.

Файл логов объявлен источником в `project_ai/project_ai_/project_ai_logs.py`, читает его
слой (`project_.project_logs`); номера заказов — токеном `order=…` из тех же строк.

    project_ai/bin/project_ai log_errors                     # все ERROR за всё время
    project_ai/bin/project_ai log_errors "timeout"           # подстрока внутри ERROR
    project_ai/bin/project_ai log_errors --orders            # только номера заказов
"""
import argparse
import re
import sys

from project_.project_logs import project_logs_search

LOG_ERRORS_ORDER = re.compile(r'order=([A-Z]+-\d+)')


def log_errors_find(query: str = 'ERROR', env: str = 'dev', limit: int = 200,
                    since: str = '') -> dict:
    """Найти строки ошибок в журнале; вернуть `{lines, orders}` — строки и номера заказов.

    Args:
        query: подстрока для фильтра (по умолчанию `ERROR`).
        env: среда — по ней выбирается источник логов.
        limit: не больше записей.
        since: окно: `1h`/`30m`/`2d` или пусто — без окна, весь журнал.
    """
    hits = project_logs_search(query, env=env, limit=limit, since=since)
    lines = [hit['_source']['line'] for hit in hits]
    orders = sorted({m for line in lines for m in LOG_ERRORS_ORDER.findall(line)})
    return {'lines': lines, 'orders': orders}


def main(argv=None) -> int:
    """CLI: строки ошибок (или только номера заказов) наружу."""
    ap = argparse.ArgumentParser(description='Ошибки в журнале магазина')
    ap.add_argument('query', nargs='?', default='ERROR')
    ap.add_argument('--env', default='dev')
    ap.add_argument('--since', default='', help='окно: 1h/2d; пусто — весь журнал')
    ap.add_argument('--orders', action='store_true', help='только номера заказов')
    ns = ap.parse_args(argv if argv is not None else sys.argv[1:])
    found = log_errors_find(ns.query, env=ns.env, since=ns.since)
    print('\n'.join(found['orders']) if ns.orders else '\n'.join(found['lines']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
