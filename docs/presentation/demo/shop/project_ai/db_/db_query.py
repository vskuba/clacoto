"""
Разовый select к базе заказов: строки заказа, статусы, суммы.

Ищут словами: запрос к базе заказов; поднять заказ из базы; выбрать заказы по номеру.

Адрес и база — из реестра сред проекта (`project_ai/project_ai_/project_ai_env.py`),
учётка — из `.env.local` ключами `SHOP_DEV_MYSQL_*`. Механика — py_modules,
`project_.project_db`: правки сюда не относятся, только чтение.

    project_ai/bin/project_ai db_query "select * from orders where no='ORD-1008'"
    project_ai/bin/project_ai db_query "select status, count(*) from orders group by status" --env dev
"""
import argparse
import sys

from mysql_.mysql_query import mysql_query_format
from project_.project_db import project_db_query
from project_ai_.project_ai_env import SHOP_ENV


def db_query(sql: str, env: str = 'dev', service: str = 'orders',
            limit: int = 0) -> dict:
    """Выполнить select в базу заказов; вернуть `{columns, rows, affected}`.

    Args:
        sql: запрос, подстановки — `%s`.
        env: среда из реестра сред.
        service: сервис, чья база (по реестру `databases`).
        limit: обрезать выдачу до N строк.
    """
    return project_db_query(sql, env=env, service=service, limit=limit, env_reg=SHOP_ENV)


def main(argv=None) -> int:
    """CLI: один запрос — таблицей наружу; код возврата — по результату."""
    ap = argparse.ArgumentParser(description='Один select к базе заказов')
    ap.add_argument('sql')
    ap.add_argument('--env', default='dev')
    ap.add_argument('--service', default='orders')
    ap.add_argument('--limit', type=int, default=0)
    ns = ap.parse_args(argv if argv is not None else sys.argv[1:])
    result = db_query(ns.sql, env=ns.env, service=ns.service, limit=ns.limit)
    print(mysql_query_format(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
