"""The checks of the environment registry: environment names, host templates, databases, keys and the refusal on a foreign environment."""
import pytest

from clacoto.project_.project_env import (EnvRegistry, project_env_check, project_env_database,
                                  project_env_host, project_env_is_prod,
                                  project_env_key, project_env_registry)

ENV = EnvRegistry(
    envs=('dev', 'stage', 'prod'),
    hosts={'api': '{env}api.shop.example', 'db': '{env}db.shop.example'},
    http_roles=('api',),
    databases={'orders': 'orders', 'audit': '{name}_audit'},
    key_prefix='SHOP',
)


def test_host_prefix_rule_by_env():
    assert project_env_host(ENV, 'dev', 'db') == 'dev-db.shop.example'
    assert project_env_host(ENV, 'stage', 'db') == 'stage-db.shop.example'
    assert project_env_host(ENV, 'prod', 'db') == 'db.shop.example'     # prod has an empty prefix


def test_host_scheme_follows_http_roles():
    assert project_env_host(ENV, 'stage', 'api', scheme=True) == 'https://stage-api.shop.example'
    assert project_env_host(ENV, 'dev', 'db', scheme=True) == 'http://dev-db.shop.example'


def test_host_custom_env_prefix_overrides_rule():
    reg = EnvRegistry(envs=('preprod', 'prod'), hosts={'api': '{env}api.x'},
                      env_prefix={'preprod': 'pre-'}, prod_name='prod')
    assert project_env_host(reg, 'preprod', 'api') == 'pre-api.x'


def test_unknown_env_lists_the_real_ones():
    with pytest.raises(ValueError, match=r'no environment .gra.*there are dev, stage, prod'):
        project_env_host(ENV, 'gra', 'api')
    with pytest.raises(ValueError, match=r'no environment .gra'):
        project_env_is_prod(ENV, 'gra')
    with pytest.raises(ValueError, match=r'no environment .gra'):
        project_env_check(ENV, 'gra')
    with pytest.raises(ValueError, match=r'no environment .gra'):
        project_env_database(ENV, 'gra', 'orders')


def test_unknown_role_and_service_are_named_with_alternatives():
    with pytest.raises(ValueError, match=r'no role .queue.* api, db'):
        project_env_host(ENV, 'prod', 'queue')
    with pytest.raises(ValueError, match=r'no service .ledger.* audit, orders'):
        project_env_database(ENV, 'prod', 'ledger')


def test_database_template_per_env():
    assert project_env_database(ENV, 'dev', 'audit') == 'dev_audit'
    assert project_env_database(ENV, 'prod', 'audit') == 'prod_audit'   # {name} is the environment name


def test_check_resolves_the_whole_env():
    view = project_env_check(ENV, 'dev')
    assert view['prod'] is False
    assert view['hosts']['api'] == 'dev-api.shop.example'
    assert view['databases']['orders'] == 'orders'
    assert project_env_check(ENV, 'prod')['prod'] is True


def test_is_prod_exact_name_not_substring():
    reg = EnvRegistry(envs=('prodro', 'prod'), prod_name='prod')
    assert project_env_is_prod(reg, 'prod') is True
    assert project_env_is_prod(reg, 'prodro') is False


def test_env_key_composes_convention_and_validates_env(monkeypatch):
    seen = {}

    def fake_key(prefix, env, field, root=''):
        seen.update(prefix=prefix, env=env, field=field, root=root)
        return 'sekret'

    monkeypatch.setattr('clacoto.project_.project_env.project_key', fake_key)
    assert project_env_key(ENV, 'stage', 'mysql_password') == 'sekret'
    assert seen == {'prefix': 'SHOP', 'env': 'stage', 'field': 'mysql_password', 'root': ''}
    with pytest.raises(ValueError, match=r'no environment .gra'):
        project_env_key(ENV, 'gra', 'token')


def test_registry_loaded_from_project_file(tmp_path):
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('', encoding='utf-8')
    (pkg / 'clacoto_env.py').write_text(
        'from project_.project_env import EnvRegistry\n'
        "SHOP_ENV = EnvRegistry(envs=('dev',), hosts={'api': '{env}api.x'})\n",
        encoding='utf-8')
    reg = project_env_registry(tmp_path)
    assert isinstance(reg, EnvRegistry) and reg.envs == ('dev',)


def test_registry_missing_or_unfilled_file_is_none(tmp_path):
    assert project_env_registry(tmp_path) is None            # there is no file
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / 'clacoto_env.py').write_text('# the example is commented out\n', encoding='utf-8')
    assert project_env_registry(tmp_path) is None            # there is no registry in the file


def test_cli_help_prints_something(tmp_path, capsys):
    """`project_env --help` does not fall silent: a usage line plus the fate of the registry."""
    from clacoto.project_.project_env import project_env_main
    code = project_env_main(['--help', '--root', str(tmp_path)])
    out = capsys.readouterr().out
    assert code in (0, 1)
    assert 'usage: project_env' in out
    assert out.strip()                                    # and something is said about the registry


def test_cli_prints_declared_registry(tmp_path, capsys):
    """A declared registry — environments, hosts, databases and the key mask go outward."""
    from clacoto.project_.project_env import project_env_main
    decl = tmp_path / '.clacoto' / 'clacoto_'
    decl.mkdir(parents=True)
    (decl / 'clacoto_env.py').write_text(
        "from project_.project_env import EnvRegistry\n"
        "ENV = EnvRegistry(envs=('dev',), hosts={'db': '{env}db.example'}, "
        "http_roles=(), databases={'orders': 'orders'}, key_prefix='ACME')\n", encoding='utf-8')
    code = project_env_main(['--root', str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert 'environments: dev' in out and 'host db: {env}db.example' in out
    assert 'database orders: orders' in out and 'ACME_' in out


def test_cli_silent_project_names_the_file(tmp_path, capsys):
    """Not declared is not empty: the file that setup puts is named."""
    from clacoto.project_.project_env import project_env_main
    code = project_env_main(['--root', str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1 and 'not declared' in out and 'setup puts the file' in out
