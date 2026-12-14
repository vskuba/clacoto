"""The checks of the service registry: any name → one record, the fields, the refusal on a foreign name."""
import pytest

from clacoto.project_.project_services import (ServiceRegistry, project_service,
                                       project_service_field, project_service_registry)

SERVICES = ServiceRegistry(
    services={
        'orders': {'repo': 'shop-service-orders', 'database': 'orders_db',
                   'vhost': 'api.shop.example'},
        'kassa': {'repo': 'shop-service-kassa', 'database': 'cash_register',
                  'vhost': 'Pay.shop.example', 'kind': 'php'},
    },
    repo_prefix='shop-service-',
)


def test_service_resolves_every_name_form():
    for mention in ('orders', 'shop-service-orders', 'orders_db', 'api.shop.example'):
        assert project_service(SERVICES, mention)['name'] == 'orders'
    assert project_service(SERVICES, 'cash_register')['name'] == 'kassa'
    assert project_service(SERVICES, 'pay.shop.example')['name'] == 'kassa'   # the host case does not matter


def test_service_record_carries_canonical_name_and_fields():
    record = project_service(SERVICES, 'kassa')
    assert record['name'] == 'kassa' and record['kind'] == 'php'


def test_unknown_service_lists_the_canonical_names():
    with pytest.raises(ValueError, match=r'no service .ledger.*kassa, orders'):
        project_service(SERVICES, 'ledger')


def test_service_field_one_field_or_named_error():
    assert project_service_field(SERVICES, 'cash_register', 'repo') == 'shop-service-kassa'
    assert project_service_field(SERVICES, 'kassa', 'kind') == 'php'
    with pytest.raises(ValueError, match=r'no field .queue.*database, repo, vhost'):
        project_service_field(SERVICES, 'orders', 'queue')


def test_registry_loaded_from_project_file(tmp_path):
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / 'clacoto_services.py').write_text(
        'from project_.project_services import ServiceRegistry\n'
        "SHOP_SERVICES = ServiceRegistry(services={'a': {'repo': 'r-a'}}, repo_prefix='r-')\n",
        encoding='utf-8')
    reg = project_service_registry(tmp_path)
    assert isinstance(reg, ServiceRegistry) and reg.repo_prefix == 'r-'


def test_registry_missing_or_unfilled_file_is_none(tmp_path):
    assert project_service_registry(tmp_path) is None
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / 'clacoto_services.py').write_text('# the example is commented out\n', encoding='utf-8')
    assert project_service_registry(tmp_path) is None


def test_cli_help_prints_something(tmp_path, capsys):
    """`project_services --help` does not fall silent: a usage line plus the fate of the registry."""
    from clacoto.project_.project_services import project_services_main
    code = project_services_main(['--help', '--root', str(tmp_path)])
    out = capsys.readouterr().out
    assert code in (0, 1)
    assert 'usage: project_services' in out
    assert out.strip()


def test_cli_lists_declared_services(tmp_path, capsys):
    """The declared services go line by line, the fields alphabetically: the output is stable between runs."""
    from clacoto.project_.project_services import project_services_main
    decl = tmp_path / '.clacoto' / 'clacoto_'
    decl.mkdir(parents=True)
    (decl / 'clacoto_services.py').write_text(
        "from project_.project_services import ServiceRegistry\n"
        "SERVICES = ServiceRegistry(services={'pay': {'token': 'T', 'host': 'h'}})\n",
        encoding='utf-8')
    code = project_services_main(['--root', str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0 and out.strip() == 'pay: host=h, token=T'
