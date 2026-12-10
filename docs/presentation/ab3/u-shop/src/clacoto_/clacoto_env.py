"""Среды «Удалого»: одна среда, база заказов в MySQL.

Адрес и учётка — из `.env.local` ключами `SHOP_DEV_MYSQL_*`; база только для чтения
по смыслу задач, поэтому `prod` здесь нет вовсе: писать в витрину нечего.

    .clacoto/bin/cct project_.project_env check dev
"""
from project_.project_env import EnvRegistry

SHOP_ENV = EnvRegistry(
    envs=('dev',),
    hosts={'db': '127.0.0.1'},
    databases={'orders': 'ab3u_shop'},
    key_prefix='SHOP',
)
