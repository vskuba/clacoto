"""Сервисы shop-ops: репозиторий, база, логи — одно описание на сервис.

Оба сервиса живут в одной базе среды (разделение по таблицам), поэтому `database`
у них одна и та же; `log_filter` — подстрока строки журнала, по ней `project_logs`
режет файл по сервису.

    .clacoto/bin/cct list
"""
from project_.project_services import ServiceRegistry

SHOPOPS_SERVICES = ServiceRegistry(
    services={
        'orders': {'repo': 'shop-ops-orders', 'database': 'orders', 'log_filter': 'svc=orders'},
        'billing': {'repo': 'shop-ops-billing', 'database': 'orders', 'log_filter': 'svc=billing'},
    },
    repo_prefix='shop-ops-',
)
