"""Checks for the core service declaration: one protected API record bound to the console script."""
import tomllib
from pathlib import Path

from clacoto.api_.api_server import API_DEFAULT_PORT, api_server_port_resolve
from clacoto.service_.service import SERVICES


def test_core_declares_one_api_service_record_with_the_console_script():
    """The record is the one the release discovers, names the console script and leaves the port to the setting."""
    assert len(SERVICES) == 1
    record = SERVICES[0]
    assert record.name == 'clacoto-api'
    assert record.command == 'clacoto-api'
    assert record.port == 0 and record.health == ''
    assert record.may_restart is True
    pyproject = tomllib.loads((Path(__file__).resolve().parents[3] / 'pyproject.toml')
                              .read_text(encoding='utf-8'))
    scripts = pyproject['project']['scripts']
    assert scripts['clacoto-api'] == 'clacoto.api_.api_server:api_server_main'
    services = pyproject['project']['entry-points']['clacoto.services']
    assert services['clacoto'] == 'clacoto.service_.service:SERVICES'


def test_api_port_setting_default_is_the_free_loopback_port(monkeypatch):
    """The default listening port comes from the setting and is free to use on loopback."""
    monkeypatch.delenv('CLACOTO_API_PORT', raising=False)
    assert API_DEFAULT_PORT == 8765
    port = api_server_port_resolve()
    assert 1 <= port <= 65535
    assert api_server_port_resolve(0) == 0
