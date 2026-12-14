"""The checks of the db tool: the address from the registries, the keys from .env, an edit only where it is allowed."""
import json

import pytest

import clacoto.project_.project_db as project_db
from clacoto.project_.project_db import _main, project_db_query, project_db_save
from clacoto.project_.project_env import EnvRegistry
from clacoto.project_.project_services import ServiceRegistry

ENV = EnvRegistry(envs=('dev', 'stage', 'prod'), key_prefix='SHOP',
                  hosts={'db': '{env}db.shop.example', 'api': '{env}api.shop.example'},
                  http_roles=('api',),
                  databases={'orders': 'orders', 'audit': '{name}_audit'})
SERVICES = ServiceRegistry(services={
    'orders': {'repo': 'shop-service-orders', 'database': 'orders'},
    'audit': {'repo': 'shop-service-audit'},
}, repo_prefix='shop-service-')

KEYS = ('SHOP_DEV_MYSQL_USER=root\nSHOP_DEV_MYSQL_PASSWORD=devpass\n'
        'SHOP_STAGE_MYSQL_USER=stageuser\nSHOP_STAGE_MYSQL_PASSWORD=stagepass\n'
        'SHOP_STAGE_MYSQL_PORT=3307\nSHOP_STAGE_WIREGUARD=wg0\n'
        'SHOP_PROD_MYSQL_USER=produser\nSHOP_PROD_MYSQL_PASSWORD=prodpass\n')


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project without git: `.env` with the keys of an imaginary shop, the registries are passed by hand."""
    (tmp_path / '.env').write_text(KEYS, encoding='utf-8')
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / 'clacoto_env.py').write_text(
        'from project_.project_env import EnvRegistry\n'
        "ENV = EnvRegistry(envs=('dev', 'stage', 'prod'), key_prefix='SHOP',\n"
        "                  hosts={'db': '{env}db.shop.example'}, databases={'orders': 'orders'})\n",
        encoding='utf-8')
    calls = []

    def fake_exec(sql, target, params=(), limit=0):
        calls.append({'sql': sql, 'target': target, 'params': params, 'limit': limit})
        return {'columns': ['id'], 'rows': [{'id': 1}], 'affected': 1}

    monkeypatch.setattr(project_db, 'mysql_query_exec', fake_exec)
    return tmp_path, calls


def query(root, sql='select 1', **kw):
    kw.setdefault('env_reg', ENV)
    kw.setdefault('services', SERVICES)
    return project_db_query(sql, root=str(root), **kw)


def test_select_resolves_host_database_and_keys(project):
    root, calls = project
    result = query(root, 'select id from orders', env='dev', service='orders')
    target = calls[0]['target']
    assert result['rows'] == [{'id': 1}]
    assert target == {'host': 'dev-db.shop.example', 'port': 3306, 'user': 'root',
                      'password': 'devpass', 'database': 'orders', 'ssl': False,
                      'wireguard': ''}


def test_service_in_any_name_and_env_templated_db(project):
    root, calls = project
    query(root, env='stage', service='shop-service-audit')
    assert calls[0]['target']['database'] == 'stage_audit'
    assert calls[0]['target']['host'] == 'stage-db.shop.example'
    assert calls[0]['target']['port'] == 3307 and calls[0]['target']['wireguard'] == 'wg0'


def test_wrong_env_names_the_valid_ones(project):
    root, calls = project
    with pytest.raises(ValueError, match=r'no environment .qa.*there are dev, stage, prod'):
        query(root, env='qa', service='orders')
    assert not calls


def test_unknown_service_and_absent_key_are_value_errors(project):
    root, _ = project
    with pytest.raises(ValueError, match=r'no service .ledger'):
        query(root, env='dev', service='ledger')
    (root / '.env').write_text('SHOP_DEV_MYSQL_USER=root\n', encoding='utf-8')
    with pytest.raises(ValueError, match='SHOP_DEV_MYSQL_PASSWORD') as err:
        query(root, env='dev', service='orders')
    assert 'devpass' not in str(err.value)            # the errors do not print values


def test_write_guard_by_flag_and_by_prod(project, monkeypatch):
    root, calls = project
    with pytest.raises(RuntimeError, match=r'--allow-write'):
        query(root, 'update orders set x = 1', env='dev', service='orders')
    query(root, 'update orders set x = 1', env='dev', service='orders', allow_write=True)
    assert len(calls) == 1

    prod_read_only = EnvRegistry(**{**vars(ENV), 'envs': ('prod',)})
    with pytest.raises(RuntimeError, match='is prod'):
        query(root, 'update orders set x = 1', env='prod', service='orders',
              allow_write=True, env_reg=prod_read_only)
    permissive = EnvRegistry(**{**vars(ENV), 'envs': ('prod',), 'prod_read_only': False})
    query(root, 'update orders set x = 1', env='prod', service='orders',
          allow_write=True, env_reg=permissive)
    assert len(calls) == 2                             # prod passed without the guard


def test_no_registries_of_databases_goes_to_server(project):
    root, calls = project
    bare = EnvRegistry(envs=('dev',), key_prefix='SHOP', hosts={'db': '{env}db.shop.example'})
    query(root, 'show databases', env='dev', env_reg=bare, services=None)
    assert calls[0]['target']['database'] == ''


def test_main_codes_and_output(project, capsys):
    root, _ = project
    capsys.readouterr()
    rc = _main(['select 1', '--env', 'dev', '--service', 'orders', '--root', str(root)])
    assert rc == 0 and 'id' in capsys.readouterr().out
    rc = _main(['update t set a = 1', '--env', 'dev', '--service', 'orders', '--root', str(root)])
    assert rc == 1                                     # a registry refused — a refusal, not a crash
    rc = _main(['select 1', '--env', 'qa', '--service', 'orders', '--root', str(root)])
    assert rc == 2                                     # there is no such environment
    with pytest.raises(SystemExit) as exits:
        _main(['select 1'])
    assert exits.value.code == 2                       # the environment was not named — usage


def test_save_writes_metadata_without_values(project, monkeypatch, tmp_path, capsys):
    root, _ = project
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    result = query(root, env='dev', service='orders')
    path = project_db_save(result, 'select id from orders', 'dev', 'orders')
    record = json.loads(path.read_text(encoding='utf-8'))
    assert record['sql'].startswith('select id') and record['rows'] == 1
    assert 'devpass' not in path.read_text(encoding='utf-8')
    assert path.stat().st_mode & 0o777 == 0o600
