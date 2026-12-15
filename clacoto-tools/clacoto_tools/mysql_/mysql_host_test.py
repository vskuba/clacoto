"""`mysql_host_test`: finding the working database address — docker and `.env` are substituted.

Offline strategy: docker and the network are `subprocess.run`, `net_port_free` and
`config_setting`; all three are substituted. Parsing the port line, the order of the
container search and the branches of `mysql_host_address` are own logic, and that is what we check.
"""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.mysql_host as mod


# ————— the outward port from a docker line —————


def test_port_parse_finds_published():
    assert mod._port_parse('33060/tcp, 0.0.0.0:3302->3306/tcp, [::]:3302->3306/tcp',
                           3306) == 3302


def test_port_parse_not_published_is_zero():
    assert mod._port_parse('3306/tcp', 3306) == 0
    assert mod._port_parse('0.0.0.0:33060->3306/tcp', 3307) == 0


# ————— the container list —————


def test_docker_ps_parses_three_fields(monkeypatch):
    """docker ps rows parse into (name, service, ports); a line without three fields is dropped."""
    monkeypatch.setattr(mod, 'config_root_main_root', lambda root='': '/proj')
    seen = {}

    def fake_run(command, **kw):
        seen['command'] = command
        return SimpleNamespace(returncode=0, stdout='db-1\tdb\t0.0.0.0:3302->3306/tcp\nbroken\n',
                               stderr='')

    monkeypatch.setattr(mod.subprocess, 'run', fake_run)
    rows = mod._docker_ps()

    assert rows == [('db-1', 'db', '0.0.0.0:3302->3306/tcp')]  # a line without the three fields is garbage
    assert f'label={mod.MYSQL_HOST_LABEL_DIR}=/proj' in seen['command']


def test_docker_ps_silent_on_trouble(monkeypatch):
    """Docker absent or failing is "no containers", not an exception."""
    # Docker may be absent entirely — that is not a failure, it is "no containers".
    monkeypatch.setattr(mod, 'config_root_main_root', lambda root='': '/proj')

    def boom(*a, **kw):
        raise OSError('no docker')

    monkeypatch.setattr(mod.subprocess, 'run', boom)
    assert mod._docker_ps() == []

    monkeypatch.setattr(mod.subprocess, 'run',
                        lambda *a, **kw: SimpleNamespace(returncode=1, stdout='', stderr='nope'))
    assert mod._docker_ps() == []


def test_container_find_prefers_named_service(monkeypatch):
    monkeypatch.setattr(mod, '_docker_ps', lambda root='': [
        ('proj-x-1', 'other', '0.0.0.0:3301->3306/tcp'),
        ('proj-db-1', 'db', '0.0.0.0:3302->3306/tcp'),
    ])
    assert mod._container_find('db', 3306) == ('proj-db-1', 3302)


def test_container_find_falls_back_to_any_of_project(monkeypatch):
    # The service was renamed — look for any project container with this port.
    monkeypatch.setattr(mod, '_docker_ps',
                        lambda root='': [('proj-x-1', 'other', '0.0.0.0:3301->3306/tcp')])
    assert mod._container_find('db', 3306) == ('proj-x-1', 3301)


def test_container_find_empty_when_port_hidden(monkeypatch):
    monkeypatch.setattr(mod, '_docker_ps', lambda root='': [('p-1', 'db', '3306/tcp')])
    assert mod._container_find('db', 3306) == ()


# ————— the working address —————


def test_address_keeps_env_when_answers(monkeypatch):
    _env(monkeypatch, {'MYSQL_HOST': 'db-host', 'MYSQL_PORT': '3307'})
    monkeypatch.setattr(mod, 'mysql_host_reachable', lambda *a, **kw: True)

    assert mod.mysql_host_address() == ('db-host', 3307)


def test_address_falls_to_published_port(monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(mod, 'mysql_host_reachable', lambda *a, **kw: False)
    monkeypatch.setattr(mod, '_published_port', lambda *a, **kw: 3302)

    assert mod.mysql_host_address() == ('127.0.0.1', 3302)


def test_address_raises_when_nothing_found(monkeypatch):
    """Neither the env address reachable nor a published port — a RuntimeError, not a silent guess."""
    _env(monkeypatch)
    monkeypatch.setattr(mod, 'mysql_host_reachable', lambda *a, **kw: False)
    monkeypatch.setattr(mod, '_published_port', lambda *a, **kw: 0)
    monkeypatch.setattr(mod, 'config_root_main_root', lambda root='': '/proj')
    with pytest.raises(RuntimeError, match='Database unavailable.*Is compose up'):
        mod.mysql_host_address()


def test_reachable_is_inverted_port_free(monkeypatch):
    seen = {}

    def free(port, host='', timeout=2.0):
        seen.update(port=port, host=host)
        return False  # the port is taken — so someone is listening

    monkeypatch.setattr(mod, 'net_port_free', free)
    assert mod.mysql_host_reachable('h', 3306) is True
    assert seen == {'port': 3306, 'host': 'h'}


def test_container_name_or_empty(monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(mod, '_container_find', lambda *a, **kw: ('proj-db-1', 3302))
    assert mod.mysql_host_container() == 'proj-db-1'

    monkeypatch.setattr(mod, '_container_find', lambda *a, **kw: ())
    assert mod.mysql_host_container() == ''


# ————— helpers —————


def _fail(what):
    raise what


def _env(monkeypatch, values=None):
    """`.env`-stand-in: MySQL keys come from the dictionary, everything else — silence."""
    values = values or {}

    def setting(key, default='', root=''):
        return values.get(key, default)

    monkeypatch.setattr(mod, 'config_setting', setting)
