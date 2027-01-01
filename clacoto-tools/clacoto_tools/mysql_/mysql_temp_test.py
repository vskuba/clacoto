"""`mysql_temp_test`: docker is a stand-in, no container, no network, no real home, no wall clock.

Offline strategy: every docker call is `subprocess.run`, substituted by a small fake
that remembers the argument lists and answers by command; the clock is a fake that
only moves when the code sleeps. What is checked is the tool's own logic: the
`docker run` arguments, the port read back, the readiness probe, and the label rules.
"""
import json
import subprocess
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import pytest

import clacoto_tools.mysql_.mysql_temp as mod


def test_up_starts_on_tmpfs_and_reads_port_back(monkeypatch):
    """Up starts `-d` on tmpfs with the label, reads back the docker-picked port, and returns the url."""
    fake = _install_fake(monkeypatch)
    _install_clock(monkeypatch)
    result = mod.mysql_temp_up('testdb')
    run = _only(fake.calls, ['docker', 'run'])
    assert run[:3] == ['docker', 'run', '-d'] and '--rm' not in run
    assert '--tmpfs' in run and run[run.index('--tmpfs') + 1] == '/var/lib/mysql'
    assert f'{mod.MYSQL_TEMP_LABEL}=1' in run
    assert '-p' in run and run[run.index('-p') + 1] == '127.0.0.1:0:3306'
    assert 'MYSQL_DATABASE=project' in run and 'MYSQL_USER=developer' in run
    assert run[-1] == 'mysql:8.0'
    assert any(one[:3] == ['docker', 'port', 'testdb'] for one in fake.calls)
    probe = _only(fake.calls, ['docker', 'exec'])
    assert '-h127.0.0.1' in probe and 'SELECT 1' in probe and probe[-1] == 'project'
    assert result == {'name': 'testdb', 'host': '127.0.0.1', 'port': 54321,
                      'database': 'project', 'user': 'developer',
                      'url': 'mysql://developer:password@127.0.0.1:54321/project',
                      'seconds': result['seconds']}
    assert isinstance(result['seconds'], float)


def test_up_explicit_port_and_missing_network(monkeypatch):
    """An explicit port skips the read-back, a missing network is created labelled, and options go after the image."""
    fake = _install_fake(monkeypatch)
    _install_clock(monkeypatch)
    result = mod.mysql_temp_up('testdb', port=3307, network='tests-net', alias='db',
                               options=('--sql-mode=NO_ENGINE_SUBSTITUTION',))
    assert result['port'] == 3307
    assert not any(one[:2] == ['docker', 'port'] for one in fake.calls)
    create = _only(fake.calls, ['docker', 'network', 'create'])
    assert create[-1] == 'tests-net' and f'{mod.MYSQL_TEMP_LABEL}=1' in create
    assert fake.calls.index(create) < fake.calls.index(_only(fake.calls, ['docker', 'run']))
    run = _only(fake.calls, ['docker', 'run'])
    assert run[run.index('-p') + 1] == '127.0.0.1:3307:3306'
    assert '--network' in run and run[run.index('--network') + 1] == 'tests-net'
    assert '--network-alias' in run and run[run.index('--network-alias') + 1] == 'db'
    assert run.index('--sql-mode=NO_ENGINE_SUBSTITUTION') > run.index('mysql:8.0')


def test_up_keeps_an_existing_network(monkeypatch):
    """An existing network is used as is, not created again."""
    fake = _install_fake(monkeypatch)
    fake.networks['tests-net'] = _network_info()
    _install_clock(monkeypatch)
    mod.mysql_temp_up('testdb', network='tests-net')
    assert not any(one[:3] == ['docker', 'network', 'create'] for one in fake.calls)
    run = _only(fake.calls, ['docker', 'run'])
    assert '--network' in run and run[run.index('--network') + 1] == 'tests-net'
    assert '--network-alias' in run and run[run.index('--network-alias') + 1] == 'mysql'


def test_waiting_succeeds_after_failures(monkeypatch):
    """Readiness polls until the real query answers, not on the first failed probe."""
    fake = _install_fake(monkeypatch, probe_plan=[1, 1, 0])
    _install_clock(monkeypatch)
    result = mod.mysql_temp_up('testdb')
    assert result['name'] == 'testdb' and result['port'] == 54321
    assert fake.probes == 3


def test_timeout_removes_new_container_and_shows_log(monkeypatch):
    """A container that never answers is removed, and the error carries the tail of its log."""
    fake = _install_fake(monkeypatch, probe_plan=[1])
    fake.logs = 'tail: MySQL failed to start\nready never came'
    _install_clock(monkeypatch)
    with pytest.raises(RuntimeError, match='did not become ready') as caught:
        mod.mysql_temp_up('testdb', timeout=3)
    assert 'ready never came' in str(caught.value)
    assert any(one == ['docker', 'rm', '-f', '-v', 'testdb'] for one in fake.calls)
    assert any(one == ['docker', 'logs', '--tail', '50', 'testdb'] for one in fake.calls)


def test_a_stopped_server_is_told_at_once_and_leaves_nothing(monkeypatch):
    """A server that stopped ends the wait on the first probe: its exit code, its log, no container, no network."""
    fake = _install_fake(monkeypatch, probe_plan=[1])
    fake.born, fake.logs = {'State': {'Running': False, 'ExitCode': 7}}, 'unknown variable'
    clock = _install_clock(monkeypatch)
    with pytest.raises(RuntimeError, match='stopped with exit code 7') as caught:
        mod.mysql_temp_up('testdb', network='tests-net')
    assert 'unknown variable' in str(caught.value) and clock['now'] == 0
    assert not fake.containers and not fake.networks


def test_a_failed_run_is_cleaned_but_a_name_taken_meanwhile_is_not(monkeypatch):
    """Docker keeps a container whose port was busy: it goes; one that someone started under the same name stays."""
    for error, removed in (('port is already allocated', True),
                           ('The container name "/testdb" is already in use by container "abc"', False)):
        fake = _install_fake(monkeypatch)
        fake.run_error = error
        _install_clock(monkeypatch)
        with pytest.raises(RuntimeError, match='docker run'):
            mod.mysql_temp_up('testdb')
        assert any(one[:2] == ['docker', 'rm'] for one in fake.calls) is removed


def test_existing_name_refused_without_touching_it(monkeypatch):
    """A container with the name already exists — a clear error, and nothing starts or stops."""
    fake = _install_fake(monkeypatch)
    fake.containers['testdb'] = _container_info('testdb')
    _install_clock(monkeypatch)
    with pytest.raises(RuntimeError, match='already exists'):
        mod.mysql_temp_up('testdb')
    assert not any(one[:2] == ['docker', 'run'] for one in fake.calls)
    assert not any(one[:2] == ['docker', 'rm'] for one in fake.calls)


def test_up_rejects_a_bad_name(monkeypatch):
    """An empty or non-docker name is refused before any docker call."""
    fake = _install_fake(monkeypatch)
    with pytest.raises(ValueError, match='not a docker container name'):
        mod.mysql_temp_up('bad/name')
    assert fake.calls == []


def test_down_removes_labelled_container_and_empty_network(monkeypatch):
    """Down removes a labelled container and its labelled network when no other container uses it."""
    fake = _install_fake(monkeypatch)
    fake.containers['testdb'] = _container_info('testdb', networks={'tests-net': {}})
    fake.networks['tests-net'] = _network_info()
    result = mod.mysql_temp_down('testdb')
    assert result['removed'] is True and result['networks_removed'] == ['tests-net']
    assert result['networks_kept'] == [] and result['network'] == 'tests-net'
    assert any(one == ['docker', 'rm', '-f', '-v', 'testdb'] for one in fake.calls)
    assert any(one == ['docker', 'network', 'rm', 'tests-net'] for one in fake.calls)


def test_down_refuses_an_unlabelled_container(monkeypatch):
    """Down leaves a container without the label exactly as it was."""
    fake = _install_fake(monkeypatch)
    fake.containers['plain'] = _container_info('plain', labelled=False)
    with pytest.raises(RuntimeError, match='not a clacoto mysql_temp container'):
        mod.mysql_temp_down('plain')
    assert not any(one[:2] == ['docker', 'rm'] for one in fake.calls)


def test_down_leaves_a_network_others_use(monkeypatch):
    """Down removes the container but keeps a labelled network with other containers on it."""
    fake = _install_fake(monkeypatch)
    fake.containers['testdb'] = _container_info('testdb', networks={'tests-net': {}})
    fake.networks['tests-net'] = _network_info(containers={'other-id': {}})
    result = mod.mysql_temp_down('testdb')
    assert result['networks_removed'] == [] and result['networks_kept'] == ['tests-net']
    assert not any(one[:3] == ['docker', 'network', 'rm'] for one in fake.calls)


def test_down_unknown_container(monkeypatch):
    """Down says plainly when there is no container with the name."""
    fake = _install_fake(monkeypatch)
    with pytest.raises(RuntimeError, match='no container named'):
        mod.mysql_temp_down('ghost')
    assert not any(one[:2] == ['docker', 'rm'] for one in fake.calls)


def test_list_only_labelled_containers(monkeypatch):
    """List returns only rows carrying the label, with the leading slash stripped from names."""
    fake = _install_fake(monkeypatch, ps_rows=(
        '/testdb\tid-1\tmysql:8.0\tUp 2 minutes\t127.0.0.1:54321->3306/tcp\t1\n'
        '/plain\tid-2\tmysql:8.0\tUp 3 minutes\t3306/tcp\t\n'
        'broken line\n'))
    rows = mod.mysql_temp_list()
    assert rows == [{'name': 'testdb', 'id': 'id-1', 'image': 'mysql:8.0',
                     'status': 'Up 2 minutes', 'ports': '127.0.0.1:54321->3306/tcp'}]


def test_cli_up_prints_url_and_remove_command(monkeypatch, capsys):
    """The `up` CLI prints the url and the down command, and forwards `--option` after the image."""
    fake = _install_fake(monkeypatch)
    _install_clock(monkeypatch)
    code = mod._main(['up', 'testdb', '--option', '--sql-mode=NO_ENGINE_SUBSTITUTION',
                      '--timeout', '10'])
    assert code == 0
    out = capsys.readouterr().out
    assert 'mysql://developer:password@127.0.0.1:54321/project' in out
    assert 'python -m clacoto_tools.mysql_.mysql_temp down testdb' in out
    run = _only(fake.calls, ['docker', 'run'])
    assert '--sql-mode=NO_ENGINE_SUBSTITUTION' in run


def test_cli_down_and_list(monkeypatch, capsys):
    """The `down` CLI prints the removal and `list` prints one name per line."""
    monkeypatch.setattr(mod, 'mysql_temp_down',
                        lambda name: {'name': name, 'removed': True, 'ok': True,
                                      'network': '', 'networks_removed': [],
                                      'networks_kept': []})
    monkeypatch.setattr(mod, 'mysql_temp_list',
                        lambda: [{'name': 'one', 'id': '1', 'image': 'mysql:8.0',
                                  'status': 'Up', 'ports': ''},
                                 {'name': 'two', 'id': '2', 'image': 'mysql:8.0',
                                  'status': 'Exited', 'ports': ''}])
    assert mod._main(['down', 'one']) == 0
    assert 'removed one' in capsys.readouterr().out
    assert mod._main(['list']) == 0
    assert capsys.readouterr().out.splitlines() == ['one', 'two']


# ————— helpers —————


class _FakeDocker:
    """A stateful stand-in for `subprocess.run`: it answers docker by command and remembers every list."""

    born = None    # what `docker inspect` says of a container started here

    def __init__(self, probe_plan, ps_rows):
        self.calls = []
        self.containers = {}
        self.networks = {}
        self.probe_plan = list(probe_plan)
        self.ps_rows = ps_rows
        self.logs = ''
        self.run_error = ''
        self.probes = 0

    def __call__(self, command, **kw):
        assert isinstance(command, list) and 'shell' not in kw
        self.calls.append(list(command))
        if command[:2] == ['docker', 'inspect']:
            info = self.containers.get(command[2])
            return _done(command, 0, json.dumps([info]), '') if info else _done(command, 1, '', '[]')
        if command[:3] == ['docker', 'network', 'inspect']:
            info = self.networks.get(command[3])
            return _done(command, 0, json.dumps([info]), '') if info else _done(command, 1, '', 'No such network')
        if command[:3] == ['docker', 'network', 'create']:
            self.networks[command[-1]] = _network_info()
            return _done(command, 0, 'net-id\n', '')
        if command[:3] == ['docker', 'network', 'rm']:
            self.networks.pop(command[3], None)
            return _done(command, 0, command[3] + '\n', '')
        if command[:2] == ['docker', 'run']:
            if self.run_error:
                return _done(command, 125, '', self.run_error)
            self.containers.setdefault(command[command.index('--name') + 1], self.born)
            return _done(command, 0, 'container-id\n', '')
        if command[:2] == ['docker', 'port']:
            return _done(command, 0, '127.0.0.1:54321\n', '')
        if command[:2] == ['docker', 'exec']:
            self.probes += 1
            outcome = self.probe_plan[min(self.probes - 1, len(self.probe_plan) - 1)] if self.probe_plan else 0
            return _done(command, outcome, '1\n' if outcome == 0 else '', '' if outcome == 0 else 'ERROR 2002')
        if command[:2] == ['docker', 'logs']:
            return _done(command, 0, self.logs, '')
        if command[:2] == ['docker', 'rm']:
            self.containers.pop(command[-1], None)
            return _done(command, 0, command[-1] + '\n', '')
        if command[:2] == ['docker', 'ps']:
            return _done(command, 0, self.ps_rows, '')
        raise AssertionError(f'unexpected docker call: {command}')


def _install_fake(monkeypatch, probe_plan=(0,), ps_rows=''):
    """Substitute `subprocess.run` with a `_FakeDocker` and return it."""
    fake = _FakeDocker(probe_plan, ps_rows)
    monkeypatch.setattr(mod.subprocess, 'run', fake)
    return fake


def _install_clock(monkeypatch):
    """Freeze the clock: `monotonic` only moves when the code sleeps, so tests never decide by real time."""
    clock = {'now': 0.0}
    monkeypatch.setattr(mod.time, 'monotonic', lambda: clock['now'])
    monkeypatch.setattr(mod.time, 'sleep', lambda seconds: clock.__setitem__('now', clock['now'] + seconds))
    return clock


def _container_info(name, labelled=True, networks=None):
    """An `docker inspect` entry for a container, labelled or not, attached to `networks`."""
    return {'Id': 'abc', 'Name': '/' + name,
            'Config': {'Labels': {mod.MYSQL_TEMP_LABEL: '1'} if labelled else {}},
            'NetworkSettings': {'Networks': networks or {}}}


def _network_info(labelled=True, containers=None):
    """A `docker network inspect` entry, labelled or not, with `containers` attached to it."""
    return {'Name': 'tests-net',
            'Labels': {mod.MYSQL_TEMP_LABEL: '1'} if labelled else {},
            'Containers': containers or {}}


def _done(command, returncode, stdout, stderr):
    """A completed-process stand-in for the fake."""
    return subprocess.CompletedProcess(command, returncode, stdout, stderr)


def _only(calls, prefix):
    """The one call starting with `prefix`; a missing or repeated call is a test failure."""
    found = [one for one in calls if one[:len(prefix)] == prefix]
    assert len(found) == 1, f'{prefix} expected once in {calls}'
    return found[0]
