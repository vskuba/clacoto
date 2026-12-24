"""
A one-off query to the project database: the host and database come from the registries, the credentials from `.env`, prod is read only.

Search: one-off query to the project database, hosts and db from registries prod read only, sql against the project db with env credentials
Documentation: project_db

"Throw a select into the stage database (orders)" used to be solved by digging through `docs` and
`.env`: the host of one environment, the database of another service, the credentials of a third —
three files per query. The tool takes the address from `EnvRegistry` and `ServiceRegistry` (the
project declared them once), the credentials from the `<PREFIX>_<ENV>_MYSQL_*` keys, and where the
registry asks for care it makes no edit under any flag.

It runs under its full name — the short one is not found, the dispatcher looks for a file only in
the tool directories (`.clacoto/`, `src/` in non-migrated ones):

    cct project.project_db --env stage --service orders "select id from orders limit 5"

Return codes: 0 — there is an answer, 1 — a registry refused (an edit on prod, for instance), 2 —
a wrong environment, service or a missing key, 70 — it crashed (a defect, fix it, do not repeat).
"""
import argparse
import sys
from pathlib import Path

from clacoto_tools.config_.config_ import ENV_BASE_DIR
from clacoto_tools.mysql_.mysql_query import mysql_query_exec, mysql_query_format, mysql_query_read_only
from clacoto.project.project import project_entry_shown
from clacoto.project.project_env import (project_env_database, project_env_host, project_env_is_prod,
                                  project_env_key, project_env_registry)
from clacoto.project.project_keys import project_keys, project_keys_root
from clacoto.project.project_run_artifact import project_run_save
from clacoto.project.project_services import project_service, project_service_registry
from clacoto.project.project_tools import PROJECT_TOOLS_ENV_FILE, PROJECT_TOOLS_NS

PROJECT_DB_ROLE = 'db'            # the role of the database host in EnvRegistry.hosts
PROJECT_DB_RC_REFUSED = 1         # a registry refused — a refusal, not a breakdown


def project_db_query(sql: str, env: str = '', service: str = '', params: tuple = (),
                     limit: int = 0, allow_write: bool = False, env_reg=None,
                     services=None, root: str = '') -> dict:
    """
    Run a query against the database of a service in a given environment; the address and credentials come from the project registries.

    Search: a select into the stage database; look at the rows on prod; one query into orders.

    Args:
        sql: the query; the placeholders are `%s`, the values go in `params`.
        env: an environment from `EnvRegistry.envs`; a wrong one — an error listing the known ones.
        service: the service by any of its names (`project_service`); empty — to the server without
            a database, if the registries promised none.
        params: the placeholder values.
        limit: cut the output to N rows.
        allow_write: allow an edit where the registry does not forbid it.
        env_reg: the environment registry; empty — load it from `.clacoto/clacoto_/clacoto_env.py`.
        services: the service registry; empty — from `.clacoto/clacoto_/clacoto_services.py`
            (there may be none — then the databases come from the environment registry only).
        root: the project root; empty — the checkout Clacoto is attached to.

    Returns:
        dict: as in `mysql_query_run` — `columns`, `rows`, `affected`.

    Raises:
        ValueError: there is no environment registry, the environment is wrong, or the service has no database or key.
        RuntimeError: the environment tolerates no edits (`prod_read_only`), or the database refused.
    """
    base = Path(root) if root else Path(ENV_BASE_DIR)
    env_reg = env_reg if env_reg is not None else project_env_registry(base)
    if env_reg is None:
        raise ValueError(f'there is no environment registry: declare {PROJECT_TOOLS_ENV_FILE} '
                         f'in {base} (clacoto.project.project_env)')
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
            raise RuntimeError(f'{env} is prod: the registry asks for read only (prod_read_only); '
                               'the edit is cancelled, nothing ran')
        if not allow_write:
            raise RuntimeError('the query changes data — repeat it with --allow-write '
                               '(on prod it does not pass even with it, if the registry asks for care)')
    return mysql_query_exec(sql, target, params, limit)


def project_db_save(result: dict, sql: str, env: str, service: str, cmd: str = 'db') -> Path:
    """
    Save the trace of a query: its text, the address without credentials, the answer sizes — into an artifact.

    Search: save the query trace to an artifact, store query text address and sizes, journal the db query

    Row values are never written — the file is metadata, not a dump; it lies in `runs`
    (`project_run_save`, mode 0600).

    Args:
        result: the answer of `project_db_query`.
        sql: the query as the tool understood it.
        env: the environment; service: the service (the canonical name).
        cmd: the signature in the file name.

    Returns:
        Path: the artifact file.
    """
    return project_run_save({'sql': sql, 'env': env, 'service': service,
                             'columns': result.get('columns') or [],
                             'rows': len(result.get('rows') or ()),
                             'affected': result.get('affected', 0)}, cmd=cmd)


def _main(argv=None) -> int:
    """CLI: `project_db "select…" --env stage --service orders [--allow-write] [--save]`."""
    parser = argparse.ArgumentParser(
        prog=f'{project_entry_shown()} project.project_db',
        description='one query into the project database: the address and database come from the registries, the credentials from .env')
    parser.add_argument('sql', help='the query; the placeholders are %%s, the values go in --param')
    parser.add_argument('--env', required=True, help='an environment from EnvRegistry')
    parser.add_argument('--service', default='', help='a service from ServiceRegistry (by any name)')
    parser.add_argument('--param', action='append', default=[], help='a value for %%s, repeat it for several')
    parser.add_argument('--limit', type=int, default=0, help='cut the output to N rows')
    parser.add_argument('--allow-write', action='store_true',
                        help='allow an edit where the registry does not forbid it')
    parser.add_argument('--style', choices=('table', 'json', 'csv'), default='table')
    parser.add_argument('--save', action='store_true', help='save the trace of the query (without values)')
    parser.add_argument('--root', default='', help='the project root; empty — the checkout of this Clacoto')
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


# ------------------------------------------------------------------ the internals

def _project_db_database(env_reg, services, env: str, service: str) -> str:
    """The database of a service: the environment registry first (it differs by environment), then the service field."""
    record = None
    name = service
    if services is not None and service:
        record = project_service(services, service)     # a foreign name — ValueError listing the known ones
        name = record['name']
    if name in env_reg.databases:
        return project_env_database(env_reg, env, name)
    if record is not None and record.get('database'):
        return str(record['database'])
    if not env_reg.databases and (record is None or not service):
        return ''                                       # the registries promised no databases — to the server
    known = ', '.join(sorted(env_reg.databases)) or 'none'
    raise ValueError(f'the registry of environments has no database for the service {service!r}; known: {known}')


def _project_db_key(keys: dict, env_reg, env: str, field: str, default: str) -> str:
    """An optional environment key (port, ssl, tunnel): a default is not a credential."""
    return str(keys.get('_'.join((env_reg.key_prefix, env, field)).upper(), default) or default)


if __name__ == '__main__':
    sys.exit(_main())
