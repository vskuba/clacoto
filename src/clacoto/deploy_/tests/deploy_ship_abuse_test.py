"""Abuse cases: one test each, error names what, the state, and the next command."""
import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.pipeline_.pipeline_switch_time as switch_time
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_service_live as dlive
import clacoto.deploy_.deploy_service as dsvc
from claude_plugin import claude_plugin_venv
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403

with socket.socket() as _probe:              # a port of its own for every test worker
    _probe.bind(('127.0.0.1', 0))
    _PORT = _probe.getsockname()[1]


def test_two_releases_at_once_second_names_the_holder(tmp_path, monkeypatch):
    """The second release refuses at once and names the holder's pid."""
    repo, _remote = _make_repo(tmp_path, name='first')
    _feature(repo)
    other, _other_remote = _make_repo(tmp_path, name='second')
    _feature(other)
    _fake_bins(tmp_path, monkeypatch)
    data = tmp_path / 'runtime-data'
    entered, release = threading.Event(), threading.Event()
    old_build = dl.claude_plugin_venv_release_build

    def blocking_build(data_dir, payload, timeout=None):
        if not entered.is_set():
            entered.set()
            assert release.wait(10)
        return old_build(data_dir, payload, timeout=timeout)

    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build', blocking_build)
    holder = {}
    worker = threading.Thread(target=lambda: holder.__setitem__(
        'res', ds.deploy_ship(repo, ['feature'], push=True,
                              worktree_root=tmp_path / 'base-first',
                              claude_home=tmp_path / 'claude', data_dir=data)))
    worker.start()
    assert entered.wait(10)
    second = ds.deploy_ship(other, ['feature'], push=True,
                            worktree_root=tmp_path / 'base-second',
                            claude_home=tmp_path / 'claude', data_dir=data)
    release.set()
    worker.join(10)
    assert holder['res']['ok'], holder['res']['error']
    assert not second['ok']
    row = _row(second, 'lock')
    assert row['result'] == 'failed' and 'another release is running' in row['detail']
    assert 'pid' in row['detail'] and str(os.getpid()) in row['detail']


def test_lock_file_of_a_killed_release_does_not_block(tmp_path, monkeypatch):
    """A leftover lock file with a dead pid is just a file: the next release takes the flock."""
    repo, claude, first = _first_release(tmp_path, monkeypatch)
    data = Path(first['data_dir'])
    (data / 'ship.lock').write_text(json.dumps({'pid': 999999, 'user': 'old'}), encoding='utf-8')
    _bump(repo, '0.2.0')
    again = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert again['ok'], again['error']
    assert ds._ship_current_stamp(data) == again['release']['stamp']


@pytest.mark.parametrize('content', ['', '{"stamp": "x"', 'not json at all'])
def test_release_list_truncated_empty_or_not_json(tmp_path, monkeypatch, content):
    """A broken list for the new stamp is refused, not overwritten; the machine stays old."""
    repo, claude, first = _first_release(tmp_path, monkeypatch)
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    _bump(repo, '0.2.0')
    stamp = _stamp_for(repo, claude, data)
    path = data / 'releases' / f'{stamp}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    assert str(path) in res['error'] and 'release list is unreadable' in res['error']
    assert ds._ship_current_stamp(data) == old_stamp


def test_release_list_edited_by_hand_is_not_mistaken_for_live(tmp_path, monkeypatch):
    """A hand-edited `live` result on a stamp that is not current does not skip the release."""
    repo, claude, first = _first_release(tmp_path, monkeypatch)
    data = Path(first['data_dir'])
    _bump(repo, '0.2.0')
    stamp = _stamp_for(repo, claude, data)
    payload = ds._ship_new_release(stamp, ds._ship_package_rows(
        repo, _git(repo, 'rev-parse', 'master'), update=True, claude_home=claude), {},
        data / 'releases' / f'{stamp}.json')
    ds._ship_release_mark(data, payload, 'live', '')
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert res['ok'], res['error']
    assert ds._ship_current_stamp(data) == stamp


def test_current_missing_dangling_absolute_or_real_folder(tmp_path, monkeypatch):
    """Whatever `current` is, the next release ends with a link to the new generation."""
    for kind in ('missing', 'dangling', 'absolute', 'folder'):
        sub = tmp_path / kind
        sub.mkdir()
        repo, _remote = _make_repo(sub, plugin=True)
        claude = sub / 'claude'
        _registry(claude, 'demo@demo', '0' * 40, '0.9.0')
        _fake_bins(sub, monkeypatch)
        monkeypatch.setenv('FAKE_TOOL_LOG', str(sub / 'tool.log'))
        monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
        monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
        first = ds.deploy_ship(repo, update=True, worktree_root=sub / 'base',
                               claude_home=claude)
        assert first['ok'], (kind, first['error'])
        data = Path(first['data_dir'])
        old_stamp = first['release']['stamp']
        link = data / 'venvs' / 'current'
        if kind == 'missing':
            link.unlink()
        elif kind == 'dangling':
            link.unlink()
            os.symlink('no-such-stamp', link)
        elif kind == 'absolute':
            link.unlink()
            os.symlink(str(data / 'venvs' / old_stamp), link)
        else:
            link.unlink()
            link.mkdir()
        _bump(repo, '0.2.0')
        again = ds.deploy_ship(repo, update=True, worktree_root=sub / 'base',
                               claude_home=claude)
        assert again['ok'], (kind, again['error'])
        assert link.is_symlink() and Path(os.readlink(link)).name == again['release']['stamp'], kind


def test_previous_generation_deleted_says_so_before_the_switch(tmp_path, monkeypatch):
    """A missing way back stops at the switch, not during a rollback."""
    repo, claude, first = _first_release(tmp_path, monkeypatch)
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    (data / 'venvs' / old_stamp).rename(tmp_path / 'hidden-generation')
    _bump(repo, '0.2.0')
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    row = _row(res, 'switch')
    assert row['result'] == 'failed' and row['reason'] == 'previous_missing'
    assert old_stamp in row['detail'] and 'still on' in row['detail'] and 'next:' in row['detail']
    assert not any(one['step'] == 'publish' for one in res['steps'])
    payload = json.loads(Path(res['release']['path']).read_text(encoding='utf-8'))
    assert payload['result'] == 'failed' and 'previous generation' in payload['reason']


def test_no_space_on_disk_during_the_real_build(tmp_path, monkeypatch):
    """The builder's error names the disk; `current` and the old release stay."""
    repo, claude, first = _first_release(tmp_path, monkeypatch)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    real_run = claude_plugin_venv._venv_run
    calls = {'count': 0}

    def no_space(argv, log, run=None, timeout=None):
        calls['count'] += 1
        if calls['count'] == 1:
            raise OSError('No space left on device')
        return real_run(argv, log, run=run, timeout=timeout)

    monkeypatch.setattr(claude_plugin_venv, '_venv_run', no_space)
    _bump(repo, '0.2.0')
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    assert 'No space left on device' in _row(res, 'build')['detail']
    assert ds._ship_current_stamp(data) == old_stamp


def test_network_lost_during_the_real_build(tmp_path, monkeypatch):
    """A network error in the install step fails the build, not the switch."""
    repo, claude, first = _first_release(tmp_path, monkeypatch)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    real_run = claude_plugin_venv._venv_run

    def no_network(argv, log, run=None, timeout=None):
        if 'pip' in str(argv) and 'install' in str(argv):
            raise RuntimeError('network unreachable')
        return real_run(argv, log, run=run, timeout=timeout)

    monkeypatch.setattr(claude_plugin_venv, '_venv_run', no_network)
    _bump(repo, '0.2.0')
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    assert 'network unreachable' in _row(res, 'build')['detail']
    assert ds._ship_current_stamp(data) == old_stamp


def test_foreign_process_on_the_service_port(tmp_path, monkeypatch):
    """The spare-port check is green, the live port answers another version: roll back."""
    repo, extension, claude, data, old_stamp = _service_release(tmp_path, monkeypatch)
    server = _foreign_server('9.9.9', _PORT)
    try:
        new_head = _bump_extension(extension, '1.0.1')
        _add_registry_entry(claude, 'ext@ext', new_head, '1.0.1', extension)
        res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                             claude_home=claude)
        assert not res['ok']
        assert _row(res, 'check')['result'] == 'ok'
        assert _row(res, 'live_check')['result'] == 'failed'
        assert ds._ship_current_stamp(data) == old_stamp
    finally:
        server.shutdown()
        server.server_close()


def test_service_that_exits_on_start_is_a_check_failure(tmp_path, monkeypatch):
    """A spare-port start that exits is a check failure, not a live one."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _ext_remote, head = _custom_service_package(
        tmp_path, '    sys.exit(0)\n')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    spawned, stopped = _fake_service_start(
        monkeypatch, _FakeServiceProc(returncode=0),
        lambda *args, **kwargs: {'ok': False, 'reason': 'no answer'})
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    assert 'exited' in _row(res, 'check')['detail']
    assert len(spawned) == 1 and stopped and stopped[0].returncode == 0
    assert not (Path(res['data_dir']) / 'venvs' / 'current').is_symlink()


def test_service_that_hangs_on_start(tmp_path, monkeypatch):
    """A start that never answers is red at the fake service deadline, not a hang."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _ext_remote, head = _custom_service_package(
        tmp_path, '    import time\n    time.sleep(30)\n')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    sleeps = _fake_service_clock(monkeypatch)
    health_timeouts = []

    def fake_health(record, port=None, timeout=0.0):
        health_timeouts.append(timeout)
        return {'ok': False, 'reason': 'no answer'}

    spawned, stopped = _fake_service_start(
        monkeypatch, _FakeServiceProc(), fake_health)
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    assert 'health is red' in _row(res, 'check')['detail']
    assert len(spawned) == 1 and len(stopped) == 1
    assert len(sleeps) == 300 and set(sleeps) == {0.1}
    assert health_timeouts[0] == 1.0 and health_timeouts[-1] == 0.05


def test_service_that_answers_with_the_wrong_version(tmp_path, monkeypatch):
    """Spare-port health must name the release version."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _ext_remote, head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0', port=_PORT, health_version='9.9.9')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    sleeps = _fake_service_clock(monkeypatch)

    def fake_health(record, port=None, timeout=0.0):
        return {'ok': True, 'json': {'service': 'ext', 'version': '9.9.9'}}

    _spawned, _stopped = _fake_service_start(
        monkeypatch, _FakeServiceProc(), fake_health)
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    assert _row(res, 'check')['result'] == 'failed'
    assert '9.9.9' in _row(res, 'check')['detail']
    assert len(sleeps) == 300
    assert not (Path(res['data_dir']) / 'venvs' / 'current').is_symlink()


def test_unit_edited_by_hand_is_restored_byte_for_byte(tmp_path, monkeypatch):
    """Rollback restores the hand-edited unit text from the check snapshot."""
    repo, extension, claude, data, old_stamp = _service_release(tmp_path, monkeypatch)
    unit = Path(os.environ['HOME']) / '.config' / 'systemd' / 'user' / 'ext.service'
    assert unit.is_file()
    edited = unit.read_text(encoding='utf-8') + '# hand edit\n'
    unit.write_text(edited, encoding='utf-8')
    new_head = _bump_extension(extension, '1.0.1')
    _add_registry_entry(claude, 'ext@ext', new_head, '1.0.1', extension)
    _FAKE_RELEASE_FLAGS['live_red'] = True
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    assert ds._ship_current_stamp(data) == old_stamp
    state = _ship_machine_state(data, claude)
    assert state['units']['ext.service']['text'].decode(encoding='utf-8') == edited


def test_plugin_registry_missing(tmp_path, monkeypatch):
    """No registry at all: the release runs, publish is skipped as not installed."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert res['ok'], res['error']
    assert _row(res, 'publish')['result'] == 'skipped'
    assert _row(res, 'publish')['reason'] == 'not_installed'


def test_plugin_registry_broken(tmp_path, monkeypatch):
    """A registry that is not JSON stops the release list, naming the registry."""
    repo, claude, first = _first_release(tmp_path, monkeypatch)
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    registry = claude / 'plugins' / 'installed_plugins.json'
    registry.write_text('not json', encoding='utf-8')
    _bump(repo, '0.2.0')
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert not res['ok']
    assert 'registry' in res['error'].lower()
    assert ds._ship_current_stamp(data) == old_stamp


def test_release_to_an_older_version(tmp_path, monkeypatch):
    """Releasing 0.0.9 after 0.1.0 builds and switches that older list."""
    repo, claude, first = _first_release(tmp_path, monkeypatch)
    data = Path(first['data_dir'])
    _bump(repo, '0.0.9')
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert res['ok'], res['error']
    payload = json.loads((data / 'releases' / f'{res["release"]["stamp"]}.json').read_text(encoding='utf-8'))
    assert payload['packages'][0]['version'] == '0.0.9'
    assert ds._ship_current_stamp(data) == res['release']['stamp']


def test_read_only_data_folder(tmp_path, monkeypatch):
    """A data folder that takes no writes fails before anything switches."""
    data = tmp_path / 'readonly-data'
    data.mkdir()
    os.chmod(data, 0o500)
    try:
        repo, _remote = _make_repo(tmp_path, plugin=True)
        claude = tmp_path / 'claude'
        _registry(claude, 'demo@demo', '0' * 40, '0.9.0')
        _fake_bins(tmp_path, monkeypatch)
        monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
        res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                             claude_home=claude, data_dir=str(data))
        assert not res['ok']
        assert _row(res, 'release')['result'] == 'failed'
        assert 'Permission' in res['error']
    finally:
        os.chmod(data, 0o700)


def _first_release(tmp_path, monkeypatch, plugin=True, profile=None, data_dir=None):
    repo, _remote = _make_repo(tmp_path, plugin=plugin, profile=profile)
    claude = tmp_path / 'claude'
    _registry(claude, 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tmp_path / 'tool.log'))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    kwargs = {'worktree_root': tmp_path / 'base', 'claude_home': claude}
    if data_dir:
        kwargs['data_dir'] = str(data_dir)
    res = ds.deploy_ship(repo, update=True, **kwargs)
    assert res['ok'], res['error']
    return repo, claude, res


def _bump(repo, new_version):
    """The next version as a release wants it: the same number everywhere, committed and pushed."""
    _bump_core_version(repo, new=new_version)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', f'version {new_version}')
    _git(repo, 'push', '-q', 'origin', 'master')
    return _git(repo, 'rev-parse', 'master')


def _stamp_for(repo, claude, data):
    base = ds._ship_current_release(data)
    head = _git(repo, 'rev-parse', 'master')
    target = ds._ship_package_rows(repo, head, update=True, claude_home=claude)
    packages = ds._ship_release_merge(base['packages'], target)
    return ds._ship_release_stamp(packages, {}, ds._ship_core_version(packages))


def _foreign_server(version, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({'service': 'ext', 'version': version}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _bump_extension(extension, new_version):
    path = extension / 'pyproject.toml'
    path.write_text(path.read_text(encoding='utf-8').replace('1.0.0', new_version),
                     encoding='utf-8')
    service = extension / 'ext' / 'service_' / 'service.py'
    service.write_text(service.read_text(encoding='utf-8').replace(
        'VERSION = "1.0.0"', f'VERSION = "{new_version}"'), encoding='utf-8')
    _git(extension, 'add', '-A')
    _git(extension, 'commit', '-qm', f'bump to {new_version}')
    _git(extension, 'push', '-q', 'origin', 'master')
    return _git(extension, 'rev-parse', 'HEAD')


def _service_release(tmp_path, monkeypatch, port=_PORT, **package_kwargs):
    repo, _remote = _make_release_repo(tmp_path)
    extension, _ext_remote, head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0', port=port, **package_kwargs)
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tmp_path / 'tool.log'))
    server = _foreign_server('1.0.0', port)
    try:
        first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                               claude_home=claude)
        assert first['ok'], first['error']
    finally:
        server.shutdown()
        server.server_close()
    return repo, extension, claude, Path(first['data_dir']), first['release']['stamp']


class _FakeServiceProc:
    """A spawned service process stub with a fixed poll return code."""

    def __init__(self, returncode=None):
        self.pid = 424242
        self.returncode = returncode

    def poll(self):
        return self.returncode


def _fake_service_start(monkeypatch, proc, health):
    """Stub service spawn, health and stop; return the spawned argv list and stopped list."""
    spawned = []
    stopped = []
    monkeypatch.setattr(dsvc, 'deploy_integrate_shared_spawn',
                        lambda argv, **kwargs: spawned.append(argv) or proc)
    monkeypatch.setattr(dsvc, 'systemd_service_record_health_ask', health)
    monkeypatch.setattr(dsvc, 'deploy_integrate_shared_stop',
                        lambda one: stopped.append(one))
    return spawned, stopped


def _fake_service_clock(monkeypatch):
    """Install a fake deploy_ship_switch clock whose sleep advances it; return the sleeps."""
    clock = {'now': 0.0}
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock['now'] += seconds

    fake = SimpleNamespace(monotonic=lambda: clock['now'], sleep=fake_sleep)
    for module in (switch_time, dsvc, dlive):
        monkeypatch.setattr(module, 'time', fake)
    return sleeps


def _custom_service_package(tmp_path, body):
    module = '''import argparse, sys
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
SERVICES = [ServiceRecord(name="ext", description="ext service", command="ext-serve",
                          port=PORT_OF_TEST, health="/health", may_restart=True, wait_s=1,
                          schedule="", env={})]
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=PORT_OF_TEST)
    args = parser.parse_args()
'''.replace('PORT_OF_TEST', str(_PORT)) + body
    modules = {'ext/__init__.py': '', 'ext/service_/__init__.py': '',
               'ext/service_/service.py': module}
    points = ('[console_scripts]\next-serve = ext.service_.service:main\n\n'
              '[clacoto.services]\next.service_.service = ext.service_.service:SERVICES\n')
    return _make_release_package(tmp_path / 'ext', 'ext', '1.0.0', modules=modules,
                                 entry_points=points)
