"""Логи shop-ops: у каждой среды свой файл, сервис опознаётся по `svc=`.

Поиску не надо угадывать путь: источник назван по среде, `path` — шаблон от среды и
сервиса, `service_filter` — та же подстрока, что в реестре сервисов.

    .clacoto/bin/cct project_.project_logs "payment timeout" --env stage --service billing
"""
from project_.project_logs import LogSource

# journals/ лежит в выкладке: dev/stage/prod — разные файлы, ничего общего.
SHOPOPS_LOGS = LogSource(
    kind='file',
    env='',                                   # любая среда: путь зависит от {env}
    path='logs/{env}/{name}.log',
    service_filter='svc={name}',
)
