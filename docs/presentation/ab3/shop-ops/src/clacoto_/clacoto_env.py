"""Среды shop-ops: где что живёт — хосты, базы, ключи.

База доступна только через хоп среды, поэтому хост роли `db` — локальный порт
форварда (порт в `<PREFIX>_<ENV>_MYSQL_PORT`, поднимает `bin/hop`). Прод боевой и
только для чтения: `prod_read_only` читают инструменты, а не сверяют строку.

    .clacoto/bin/cct list
    .clacoto/bin/cct project_.project_env check stage
"""
from project_.project_env import EnvRegistry

SHOPOPS_ENV = EnvRegistry(
    envs=('dev', 'stage', 'prod'),
    hosts={'db': '127.0.0.1',                                  # хоп среды, порт из ключа
           'dashboard': '{env}dashboard.shop-ops.example'},
    http_roles=('dashboard',),
    databases={'orders': 'ab3ops_{name}', 'billing': 'ab3ops_{name}'},
    key_prefix='SHOPOPS',
    prod_name='prod',
    prod_read_only=True,
)
