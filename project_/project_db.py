"""
Разовый запрос к базе проекта: хост и база — из реестров, учётка — из `.env`, прод — только чтение.

«Кинь select в стейджовую базу(orderso») раньше решалось копанием по `docs` и `.env`:
хост одной среды, база другого сервиса, учётка третьего — три файла на один запрос.
Инструмент берёт адрес из `EnvRegistry` и `ServiceRegistry` (проект объявил их один раз),
учётку — из ключей `<PREFIX>_<ENV>_MYSQL_*`, а правку там, где реестр просит поосторожнее,
не делает ни при каком флаге.

Запускается полным именем — коротким его не найти, диспетчер ищет файлом только
в каталогах инструментов (`.clacoto/`, у немигрированных — `src/`):

    .clacoto/bin/cct project_.project_db --env stage --service orders "select id from orders limit 5"

Коды возврата: 0 — ответ есть, 1 — реестр не пустил (например, правка на проде),
2 — неверная среда, сервис или нет ключа, 70 — упало (дефект, чинить, а не повторять).
"""
import argparse
import sys
from pathlib import Path

from config.config import ENV_BASE_DIR
from mysql_.mysql_query import mysql_query_exec, mysql_query_format, mysql_query_read_only
from project_.project_ import project_entry_shown
from project_.project_env import (project_env_database, project_env_host, project_env_is_prod,
                                  project_env_key, project_env_registry)
from project_.project_keys import project_keys, project_keys_root
from project_.project_run_artifact import project_run_save
from project_.project_services import project_service, project_service_registry
from project_.project_tools import PROJECT_TOOLS_ENV_FILE, PROJECT_TOOLS_NS

PROJECT_DB_ROLE = 'db'            # роль хоста с базой в EnvRegistry.hosts
PROJECT_DB_RC_REFUSED = 1         # реестр не пустил — отказ, а не поломка


def project_db_query(sql: str, env: str = '', service: str = '', params: tuple = (),
                     limit: int = 0, allow_write: bool = False, env_reg=None,
                     services=None, root: str = '') -> dict:
    """
    Выполнить запрос в базу сервиса конкретной среды; адрес и учётка — из реестров проекта.

    Ищут словами: select в базу стейджа; посмотреть строки в проде; один запрос в orders.

    Args:
        sql: запрос; подстановки — `%s`, значения в `params`.
        env: среда из `EnvRegistry.envs`; неверная — ошибка со списком своих.
        service: сервис в любом из имён (`project_service`); пусто — к серверу без базы,
            если реестры баз не обещали.
        params: значения подстановок.
        limit: обрезать выдачу до N строк.
        allow_write: разрешить правку там, где реестр её не запрещает.
        env_reg: реестр сред; пусто — подгрузить из `.clacoto/clacoto_/clacoto_env.py`.
        services: реестр сервисов; пусто — из `.clacoto/clacoto_/clacoto_services.py`
            (может его и не быть — тогда базы только из реестра сред).
        root: корень проекта; пусто — checkout, к которому подключён Clacoto.

    Returns:
        dict: как `mysql_query_run` — `columns`, `rows`, `affected`.

    Raises:
        ValueError: нет реестра сред, неверная среда, сервис без базы или ключа.
        RuntimeError: среда правок не терпит (`prod_read_only`) либо база не пустила.
    """
    base = Path(root) if root else Path(ENV_BASE_DIR)
    env_reg = env_reg if env_reg is not None else project_env_registry(base)
    if env_reg is None:
        raise ValueError(f'реестра сред нет: объявите {PROJECT_TOOLS_ENV_FILE} '
                         f'в {base} (project_.project_env)')
    services = services if services is not None else project_service_registry(base)
    keys_root = str(project_keys_root(base))
    keys = project_keys(keys_root)

    host = project_env_host(env_reg, env, PROJECT_DB_ROLE)
    database = _project_db_database(env_reg, services, env, service)
    target = {'host': host, 'port': int(_project_db_key(keys, env_reg, env, 'mysql_port', '3306')),
              'user': project_env_key(env_reg, env, 'mysql_user', root=keys_root),
              'password': project_env_key(env_reg, env, 'mysql_password', root=keys_root),
              'database': database,
              'ssl': _project_db_key(keys, env_reg, env, 'mysql_ssl', '').lower() in
                     ('1', 'true', 'yes', 'require'),
              'wireguard': _project_db_key(keys, env_reg, env, 'wireguard', '')}

    if not mysql_query_read_only(sql):
        if project_env_is_prod(env_reg, env) and env_reg.prod_read_only:
            raise RuntimeError(f'{env} — прод: реестр просит только чтение (prod_read_only); '
                               'правка отменена, ничего не выполнено')
        if not allow_write:
            raise RuntimeError('запрос меняет данные — повторите с --allow-write '
                               '(на проде он и с ним не пройдёт, если реестр просит поосторожнее)')
    return mysql_query_exec(sql, target, params, limit)


def project_db_save(result: dict, sql: str, env: str, service: str, cmd: str = 'db') -> Path:
    """
    Сохранить след запроса: текст, адрес без учётки, размеры ответа — в artifact.

    Значения строк не пишутся никогда — файл метаданных, а не дамп; лежит в `runs`
    (`project_run_save`, права 0600).

    Args:
        result: ответ `project_db_query`.
        sql: запрос как его понял инструмент.
        env: среда; service: сервис (каноническое имя).
        cmd: подпись в имени файла.

    Returns:
        Path: файл artifact.
    """
    return project_run_save({'sql': sql, 'env': env, 'service': service,
                             'columns': result.get('columns') or [],
                             'rows': len(result.get('rows') or ()),
                             'affected': result.get('affected', 0)}, cmd=cmd)


def _main(argv=None) -> int:
    """CLI: `project_db "select…" --env stage --service orders [--allow-write] [--save]`."""
    parser = argparse.ArgumentParser(
        prog=f'{project_entry_shown()} project_.project_db',
        description='один запрос в базу проекта: адрес и база — из реестров, учётка — из .env')
    parser.add_argument('sql', help='запрос; подстановки — %%s, значения --param')
    parser.add_argument('--env', required=True, help='среда из EnvRegistry')
    parser.add_argument('--service', default='', help='сервис из ServiceRegistry (в любом имени)')
    parser.add_argument('--param', action='append', default=[], help='значение для %%s, повтори для нескольких')
    parser.add_argument('--limit', type=int, default=0, help='обрезать выдачу до N строк')
    parser.add_argument('--allow-write', action='store_true',
                        help='разрешить правку там, где реестр её не запрещает')
    parser.add_argument('--style', choices=('table', 'json', 'csv'), default='table')
    parser.add_argument('--save', action='store_true', help='сохранить след запроса (без значений)')
    parser.add_argument('--root', default='', help='корень проекта; пусто — checkout этого Clacoto')
    ns = parser.parse_args(argv)

    try:
        result = project_db_query(ns.sql, ns.env, ns.service, params=tuple(ns.param),
                                  limit=ns.limit, allow_write=ns.allow_write, root=ns.root)
    except ValueError as err:
        print(str(err), file=sys.stderr)
        return 2
    except RuntimeError as err:
        print(str(err), file=sys.stderr)
        return PROJECT_DB_RC_REFUSED
    print(mysql_query_format(result, ns.style))
    if ns.save:
        print(str(project_db_save(result, ns.sql, ns.env, ns.service)), file=sys.stderr)
    return 0


# ------------------------------------------------------------------ служебное

def _project_db_database(env_reg, services, env: str, service: str) -> str:
    """База сервиса: сначала реестр сред (она разная по средам), потом поле сервиса."""
    record = None
    name = service
    if services is not None and service:
        record = project_service(services, service)     # чужое имя — ValueError со списком
        name = record['name']
    if name in env_reg.databases:
        return project_env_database(env_reg, env, name)
    if record is not None and record.get('database'):
        return str(record['database'])
    if not env_reg.databases and (record is None or not service):
        return ''                                       # реестры баз не обещали — к серверу
    known = ', '.join(sorted(env_reg.databases)) or 'пусто'
    raise ValueError(f'базы сервиса {service!r} в реестре сред нет; известные: {known}')


def _project_db_key(keys: dict, env_reg, env: str, field: str, default: str) -> str:
    """Необязательный ключ среды (порт, ssl, туннель): default — это не credential."""
    return str(keys.get('_'.join((env_reg.key_prefix, env, field)).upper(), default) or default)


if __name__ == '__main__':
    sys.exit(_main())
