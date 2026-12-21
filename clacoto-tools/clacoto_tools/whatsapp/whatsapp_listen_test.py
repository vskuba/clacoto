"""Tests for `whatsapp_listen` — offline: node and processes are faked, nothing starts or dies for real.

The decisions are checked, not mechanics: whether start duplicates a live listener,
whether a dead pid file is told from a live one, whether the socket is awaited, and whether death and timeout are reported honestly.
"""
import signal

import pytest

from clacoto_tools.whatsapp import whatsapp_listen as m


# ————— _pid / alive —————

def test_no_pid_file_means_not_running(_home):
    assert m._pid() is None
    assert m.whatsapp_listen_alive() is False


def test_stale_or_garbage_pid_file_is_not_alive(_home, monkeypatch):
    """Garbage in the pid file and a dead process mean "not running", not a crash."""
    _write_pid(_home, 'not a number')
    assert m._pid() is None

    def kill_boom(pid, sig):
        raise ProcessLookupError()
    monkeypatch.setattr(m.os, 'kill', kill_boom)
    _write_pid(_home, '424242\n')
    assert m._pid() is None and m.whatsapp_listen_alive() is False


def test_live_pid_file_means_alive(_home, monkeypatch):
    monkeypatch.setattr(m.os, 'kill', lambda pid, sig: None)
    _write_pid(_home, '24681')
    assert m._pid() == 24681 and m.whatsapp_listen_alive() is True


# ————— stop —————

def test_stop_of_not_running_is_ok_without_kill(_home, monkeypatch):
    def kill(*a):
            raise AssertionError('nothing to kill')
    monkeypatch.setattr(m.os, 'kill', kill)
    assert m.whatsapp_listen_stop() == {'ok': True, 'stopped': None}


def test_stop_terminates_live_listener(_home, monkeypatch):
    killed = []
    # sig=0 is the liveness probe from _pid; we care about the real kills.
    monkeypatch.setattr(m.os, 'kill', lambda pid, sig: killed.append((pid, sig)) if sig else None)
    _write_pid(_home, '24681')
    assert m.whatsapp_listen_stop() == {'ok': True, 'stopped': 24681}
    assert killed == [(24681, signal.SIGTERM)]


# ————— start —————

def test_start_of_running_listener_does_not_spawn_second(_home, monkeypatch):
    """A live listener is not duplicated: a second connection would kick the first out."""
    monkeypatch.setattr(m.os, 'kill', lambda pid, sig: None)
    monkeypatch.setattr(m.subprocess, 'Popen',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('do not start a second one')))
    _write_pid(_home, '24681')
    assert m.whatsapp_listen_start() == {'ok': True, 'pid': 24681, 'already': True}


def test_start_waits_for_socket_and_launches_detached(_home, monkeypatch):
    """Start raises `node listen.mjs` in its own session and waits for the socket to appear."""
    seen = {}

    def fake_popen(argv, **kw):
        seen.update(argv=argv, kw=kw)
        return _FakeProc(make_sock=True)(argv, **kw)

    monkeypatch.setattr(m.subprocess, 'Popen', fake_popen)
    got = m.whatsapp_listen_start()
    assert got == {'ok': True, 'pid': 4321}
    assert seen['argv'] == ['node', 'listen.mjs']
    assert seen['kw']['cwd'] == m.WHATSAPP_LISTEN_BRIDGE and seen['kw']['start_new_session'] is True
    assert (_home / 'whatsapp_listener.log').exists()   # the listener log sits in its folder, not in cwd


def test_start_reports_listener_that_died(_home, monkeypatch):
    """The listener exited at once — the code is named, no point awaiting the socket."""
    monkeypatch.setattr(m.subprocess, 'Popen', _FakeProc(poll_result=3))
    got = m.whatsapp_listen_start()
    assert got['ok'] is False and 'the listener exited (code 3)' in got['error']


def test_start_reports_socket_timeout(_home, monkeypatch):
    """No socket within the allotted time — an explicit error, not an endless wait."""
    monkeypatch.setattr(m, 'WHATSAPP_LISTEN_WAIT', 0)
    monkeypatch.setattr(m.subprocess, 'Popen', _FakeProc(poll_result=None))
    got = m.whatsapp_listen_start()
    assert got['ok'] is False and 'did not open the socket' in got['error']


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """The listener home is a temp folder; the wait is 1 s, but the needed branches resolve on iteration one."""
    home = tmp_path / 'listen_home'
    monkeypatch.setattr(m, 'WHATSAPP_LISTEN_HOME', home)
    monkeypatch.setattr(m, 'WHATSAPP_LISTEN_WAIT', 1)
    return home


def _write_pid(home, pid_text):
    home.mkdir(parents=True, exist_ok=True)
    (home / 'whatsapp_listener.pid').write_text(pid_text)


class _FakeProc:
    """A Popen stub: the exit code comes from the argument, the socket is created on the test's demand."""

    def __init__(self, poll_result=None, make_sock=None):
        self.pid = 4321
        self._poll = poll_result
        self.returncode = poll_result
        self._make_sock = make_sock

    def __call__(self, *argv, **kw):
        if self._make_sock:
            (m.WHATSAPP_LISTEN_HOME / 'whatsapp.sock').touch()
        return self

    def poll(self):
        return self._poll
