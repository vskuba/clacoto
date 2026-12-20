"""Tests of the server: raising/repeating/putting-out are decided by state files and port signs — everything in tmp_path.

There are no real processes or sockets: `Popen`, the port and `proc_ps_kill` are
stand-ins, the state files move into tmp_path.
"""
import json
import os

import clacoto_tools.net_.net_serve as net_serve
from clacoto_tools.net_.net_serve import net_serve_down, net_serve_status, net_serve_up


# ————— the key and the state —————

def test_key_is_stable_per_directory(tmp_path):
    """The key is 12 hex chars from the sha1 of the absolute path: one directory — one key."""
    d1, d2 = tmp_path / 'a', tmp_path / 'b'
    d1.mkdir(); d2.mkdir()
    key = net_serve._net_serve_key(str(d1))
    assert key == net_serve._net_serve_key(str(d1))
    assert key != net_serve._net_serve_key(str(d2))
    assert int(key, 16) >= 0 and len(key) == 12


def test_state_read_accepts_only_dicts_with_port(tmp_path, monkeypatch):
    """Broken JSON, a list, or a dict without a port — the state is absent ({})"""
    _to_tmp(monkeypatch, tmp_path)
    path = _state_path(tmp_path, str(tmp_path))

    path.write_text('{"pid": 1, "port": 8080}')
    assert net_serve._net_serve_state_read(str(tmp_path)) == {'pid': 1, 'port': 8080}
    path.write_text('{broken')
    assert net_serve._net_serve_state_read(str(tmp_path)) == {}
    path.write_text('[1, 2]')
    assert net_serve._net_serve_state_read(str(tmp_path)) == {}
    path.write_text('{"pid": 1}')
    assert net_serve._net_serve_state_read(str(tmp_path)) == {}
    path.unlink()
    assert net_serve._net_serve_state_read(str(tmp_path)) == {}


def test_alive_asks_the_process_not_the_world(monkeypatch):
    """Alive — signal 0 without an error; dead (ProcessLookupError) — False."""
    def kill(pid, sig):
        assert sig == 0
        if pid == 4242:
            return
        raise ProcessLookupError

    monkeypatch.setattr(net_serve.os, 'kill', kill)
    assert net_serve._net_serve_alive(4242) is True
    assert net_serve._net_serve_alive(1) is False


# ————— up —————

def test_up_without_directory_says_so(tmp_path):
    """No directory — an honest error, nothing gets raised."""
    res = net_serve_up(str(tmp_path / 'no-such'))
    assert res['ok'] is False and 'no directory' in res['error']


def test_up_reuses_live_server_of_same_directory(tmp_path, monkeypatch):
    """The same directory with a live server — reused, without a new process."""
    _to_tmp(monkeypatch, tmp_path)
    _write_state(tmp_path, str(tmp_path), port=8111, pid=4242)
    monkeypatch.setattr(net_serve, '_net_serve_alive', lambda pid: True)
    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: False)
    monkeypatch.setattr(net_serve.subprocess, 'Popen', _boom_popen)

    res = net_serve_up(str(tmp_path))
    assert res == {'ok': True, 'url': 'http://127.0.0.1:8111',
                   'port': 8111, 'pid': 4242, 'reused': True}


def test_up_reuse_refuses_other_port(tmp_path, monkeypatch):
    """Another port is asked for while the directory is already served — a refusal naming down."""
    _to_tmp(monkeypatch, tmp_path)
    _write_state(tmp_path, str(tmp_path), port=8111, pid=4242)
    monkeypatch.setattr(net_serve, '_net_serve_alive', lambda pid: True)
    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: False)

    res = net_serve_up(str(tmp_path), port=9999)
    assert res['ok'] is False and ':8111' in res['error'] and ':9999' in res['error']


def test_up_does_not_touch_foreign_holder_of_state_port(tmp_path, monkeypatch):
    """The state is alive by port, but the process is gone — the port went to others: an error, not a substitution."""
    _to_tmp(monkeypatch, tmp_path)
    _write_state(tmp_path, str(tmp_path), port=8111, pid=4242)
    monkeypatch.setattr(net_serve, '_net_serve_alive', lambda pid: False)
    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: False)

    res = net_serve_up(str(tmp_path))
    assert res['ok'] is False and 'held by someone else' in res['error']


def test_up_refuses_busy_requested_port(tmp_path, monkeypatch):
    """A fresh attempt at a taken requested port — a refusal before any Popen."""
    _to_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: port != 8123)
    monkeypatch.setattr(net_serve.subprocess, 'Popen', _boom_popen)

    res = net_serve_up(str(tmp_path), port=8123)
    assert res['ok'] is False and 'port :8123 already taken' in res['error']


def test_up_spawns_detached_child_and_reports_url(tmp_path, monkeypatch):
    """The raising: the child as a separate session, the child writes the state itself — up waits for the port."""
    _to_tmp(monkeypatch, tmp_path)
    _write_state(tmp_path, str(tmp_path), port=7777, pid=1)          # a dead state
    monkeypatch.setattr(net_serve, '_net_serve_alive', lambda pid: False)
    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: True)
    monkeypatch.setattr(net_serve, 'net_port_wait', lambda port, **kw: True)

    seen = {}

    def popen(args, stdout=None, stderr=None, start_new_session=None):
        seen['args'], seen['session'] = args, start_new_session
        assert not _state_path(tmp_path, str(tmp_path)).exists(), 'the old state was not removed'
        _write_state(tmp_path, str(tmp_path), port=8123, pid=555)     # the child wrote itself in
        return _Proc()

    monkeypatch.setattr(net_serve.subprocess, 'Popen', popen)
    res = net_serve_up(str(tmp_path))

    assert res == {'ok': True, 'url': 'http://127.0.0.1:8123',
                   'port': 8123, 'pid': 555, 'reused': False}
    assert seen['session'] is True
    assert ['-m', net_serve.NET_SERVE_MARK, 'serve', str(tmp_path)] == seen['args'][1:5]


def test_up_reports_child_silence_as_failure(tmp_path, monkeypatch):
    """The child died, no state, the log is empty — "did not come up: silence", not a hang."""
    _to_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: True)

    class Dead(_Proc):
        def poll(self):
            return 1

    monkeypatch.setattr(net_serve.subprocess, 'Popen',
                        lambda args, **kw: Dead())
    res = net_serve_up(str(tmp_path))
    assert res['ok'] is False and 'did not come up' in res['error'] and 'silence' in res['error']


# ————— down —————

def test_down_kills_only_own_marker_and_clears_state(tmp_path, monkeypatch):
    """Our server is on the port — killed with SIGTERM, the state removed; foreign ones we do not touch."""
    _to_tmp(monkeypatch, tmp_path)
    _write_state(tmp_path, str(tmp_path), port=8111, pid=333)
    killed = _patch_killers(monkeypatch, targets=[
        {'pid': 333, 'cmdline': f'{os.sys.executable} -m net_.net_serve serve /x'},
        {'pid': 444, 'cmdline': 'nginx: master process'}])

    res = net_serve_down(str(tmp_path))
    assert res['ok'] is True and res['killed'] == [333] and killed == [333]
    assert not _state_path(tmp_path, str(tmp_path)).exists()


def test_down_leaves_foreign_service_alone(tmp_path, monkeypatch):
    """Only a foreign service on the port — down is powerless and safe: zero signals."""
    _to_tmp(monkeypatch, tmp_path)
    killed = _patch_killers(monkeypatch, targets=[{'pid': 444, 'cmdline': 'nginx'}])

    res = net_serve_down(port=8111)
    assert res['ok'] is False and killed == [] and 'no server of ours' in res['error']


def test_down_without_directory_and_port_refuses(tmp_path, monkeypatch):
    """Unknown which port to put out — a refusal, not a shot in the dark."""
    _to_tmp(monkeypatch, tmp_path)
    res = net_serve_down()
    assert res['ok'] is False and 'which port' in res['error']


def test_down_reports_process_that_did_not_die(tmp_path, monkeypatch):
    """The process did not die from the signal — ok False with the words "the process did not die"."""
    _to_tmp(monkeypatch, tmp_path)

    def kill(pid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(net_serve.os, 'kill', kill)
    monkeypatch.setattr(net_serve, 'proc_ps_kill',
                        lambda port: {'targets': [{'pid': 333, 'cmdline': 'clacoto_tools.net_.net_serve'}]})
    monkeypatch.setattr(net_serve, 'net_port_wait', lambda port, **kw: True)

    res = net_serve_down(port=8111)
    assert res['ok'] is False and res['killed'] == [] and res['error'] == 'the process did not die'


# ————— status —————

def test_status_without_anything_known_is_dead(tmp_path):
    """Neither a directory nor a port — dead and empty, without a single question to the system."""
    res = net_serve_status()
    assert res == {'ok': False, 'url': '', 'port': 0, 'alive': False}


def test_status_by_directory_reports_port_liveness(tmp_path, monkeypatch):
    """Status by directory: url and alive from the port's sign, nothing changes."""
    _to_tmp(monkeypatch, tmp_path)
    _write_state(tmp_path, str(tmp_path), port=8111, pid=333)
    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: False)
    res = net_serve_status(str(tmp_path))
    assert res == {'ok': True, 'url': 'http://127.0.0.1:8111', 'port': 8111, 'alive': True}

    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: True)
    assert net_serve_status(str(tmp_path))['alive'] is False


def test_status_by_port_ignores_state(tmp_path, monkeypatch):
    """The port is given directly — the directory's state is not asked."""
    _to_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(net_serve, 'net_port_free', lambda port, **kw: True)
    res = net_serve_status(port=9000)
    assert res == {'ok': True, 'url': 'http://127.0.0.1:9000', 'port': 9000, 'alive': False}


# ————— stand-ins —————

class _Proc:
    """A child that is alive and silent (poll — None)."""

    def poll(self):
        return None


def _boom_popen(*args, **kwargs):
    raise AssertionError('Popen must not be called in this scenario')


def _to_tmp(monkeypatch, tmp_path):
    """The state and log files — into tmp_path instead of /tmp."""
    monkeypatch.setattr(net_serve, 'NET_SERVE_STATE', str(tmp_path / 'net_serve-%s.json'))
    monkeypatch.setattr(net_serve, 'NET_SERVE_LOG', str(tmp_path / 'net_serve-%s.log'))


def _state_path(tmp_path, directory):
    return tmp_path / f"net_serve-{net_serve._net_serve_key(directory)}.json"


def _write_state(tmp_path, directory, port, pid):
    path = _state_path(tmp_path, directory)
    path.write_text(json.dumps({'pid': pid, 'port': port,
                                'directory': os.path.abspath(directory)}))


def _patch_killers(monkeypatch, targets):
    """Signals are written into a list, ports go "out" instantly."""
    killed = []

    def kill(pid, sig):
        assert sig == 15
        killed.append(pid)

    monkeypatch.setattr(net_serve.os, 'kill', kill)
    monkeypatch.setattr(net_serve, 'proc_ps_kill', lambda port: {'targets': targets})
    monkeypatch.setattr(net_serve, 'net_port_wait', lambda port, **kw: True)
    return killed
