"""Tests of the WireGuard forward: config checking, proxy-config assembly and the process's life.

Neither the real `wireproxy` nor a tunnel: `Popen`, the free port and the port wait are
stand-ins, and the temp files move into tmp_path.
"""
import os
import subprocess

import pytest

import clacoto_tools.net_.net_wireguard as wg


# ————— whether the system interface is up —————

def test_up_reads_sys_class_net(monkeypatch):
    """The answer comes from /sys/class/net/<iface>: a directory there — it is up."""
    monkeypatch.setattr(wg, 'Path', _sysfs({'wg0'}))
    assert wg.net_wireguard_up('wg0') is True
    assert wg.net_wireguard_up('wg1') is False
    assert wg.net_wireguard_up() is True        # wg0 by default


# ————— where the binary is —————

def test_bin_prefers_env_then_path_then_home(tmp_path, monkeypatch):
    """The search order: WIREPROXY_BIN, then PATH, then ~/go/bin; nowhere — RuntimeError."""
    a = tmp_path / 'from-env'
    b = tmp_path / 'from-path'
    a.write_text('')
    b.write_text('')
    monkeypatch.setenv('WIREPROXY_BIN', str(a))
    monkeypatch.setattr(wg.shutil, 'which', lambda name: str(b))
    assert wg.net_wireguard_bin() == str(a)          # env outweighs PATH

    monkeypatch.setenv('WIREPROXY_BIN', '')
    assert wg.net_wireguard_bin() == str(b)

    monkeypatch.setattr(wg.shutil, 'which', lambda name: None)
    go = tmp_path / 'go' / 'bin'
    go.mkdir(parents=True)
    home_bin = go / 'wireproxy'
    home_bin.write_text('')

    class _Home(type(wg.Path())):
        @classmethod
        def home(cls):
            return cls(str(tmp_path))

    monkeypatch.setattr(wg, 'Path', _Home)
    assert wg.net_wireguard_bin() == str(home_bin)

    monkeypatch.setenv('WIREPROXY_BIN', str(tmp_path / 'no-such'))
    with pytest.raises(RuntimeError, match='go install'):
        wg.net_wireguard_bin()


# ————— the tcp forward —————

def test_tcp_writes_proxy_conf_and_yields_local_port(tmp_path, monkeypatch):
    """The happy road: the config is assembled, the process started, the port given; on exit — terminate."""
    conf = tmp_path / 'peer.conf'
    conf.write_text('[Interface]\nPrivateKey = x\n')
    proc = _Popen([], events=[])
    made = _patch_tcp(monkeypatch, tmp_path, proc, port_up=True)

    with wg.net_wireguard_tcp(str(conf), 'db.example.com', 3306) as (host, port):
        assert (host, port) == ('127.0.0.1', 34567)
        body = open(made['proxy_conf'], encoding='utf-8').read()
        assert f'WGConfig = {conf}' in body
        assert 'BindAddress = 127.0.0.1:34567' in body
        assert 'Target = db.example.com:3306' in body

    assert proc.events == ['terminate', 'wait']       # the live child was put out gently
    assert not os.path.exists(made['proxy_conf'])     # the secret temp is gone
    assert made['popen_args'] == ['/bin/wp', '-s', '-c', made['proxy_conf']]


def test_tcp_failure_dumps_stderr_and_cleans_conf(tmp_path, monkeypatch):
    """The port not taken — a RuntimeError with the stderr tail, the process killed, the temp gone."""
    conf = tmp_path / 'peer.conf'
    conf.write_text('[Interface]\n')
    proc = _Popen([], err='handshake failed: bad key')
    made = _patch_tcp(monkeypatch, tmp_path, proc, port_up=False)

    with pytest.raises(RuntimeError, match='did not bring up.*handshake failed'):
        with wg.net_wireguard_tcp(str(conf), 'db.example.com', 3306):
            pass
    assert proc.events == ['kill'] and not os.path.exists(made['proxy_conf'])


def test_tcp_without_conf_refuses_before_any_process(tmp_path, monkeypatch):
    """No config — we fall before any launch: zero processes, zero temp files."""
    calls = []
    monkeypatch.setattr(wg, '_free_port', lambda: calls.append(1) or 34567)

    with pytest.raises(RuntimeError, match='no WireGuard config'):
        with wg.net_wireguard_tcp(str(tmp_path / 'missing.conf'), 'h', 1):
            pass
    assert calls == []


def test_tcp_already_dead_child_is_just_forgotten(tmp_path, monkeypatch):
    """The child died on its own (poll != None) — no terminate sent, the temp is removed anyway."""
    conf = tmp_path / 'peer.conf'
    conf.write_text('[Interface]\n')
    proc = _Popen([], code=1)                          # died without a signal
    made = _patch_tcp(monkeypatch, tmp_path, proc, port_up=True)

    with wg.net_wireguard_tcp(str(conf), 'h', 1) as got:
        assert got == ('127.0.0.1', 34567)
    assert proc.events == [] and not os.path.exists(made['proxy_conf'])


def test_tcp_stubborn_child_escalates_to_kill(tmp_path, monkeypatch):
    """It did not get up within terminate+3 s — SIGKILL; the temp config is removed anyway."""
    conf = tmp_path / 'peer.conf'
    conf.write_text('[Interface]\n')

    class Stubborn(_Popen):
        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired('wireproxy', 3)

    proc = Stubborn([], events=[])
    made = _patch_tcp(monkeypatch, tmp_path, proc, port_up=True)

    with wg.net_wireguard_tcp(str(conf), 'h', 1):
        pass
    assert proc.events == ['terminate', 'kill'] and not os.path.exists(made['proxy_conf'])


def test_tcp_missing_bin_leaves_no_temp_config(tmp_path, monkeypatch):
    """No wireproxy binary — the call fails before a temp config is created."""
    conf = tmp_path / 'peer.conf'
    conf.write_text('[Interface]\n')
    orphan = str(tmp_path / 'wireproxy-orphan.conf')

    def mkstemp(prefix='tmp', suffix=''):
        fd = os.open(orphan, os.O_CREAT | os.O_WRONLY, 0o600)
        return fd, orphan

    def missing_bin():
        raise RuntimeError('no wireproxy')

    monkeypatch.setattr(wg, '_free_port', lambda: 34567)
    monkeypatch.setattr(wg, 'net_wireguard_bin', missing_bin)
    monkeypatch.setattr(wg.tempfile, 'mkstemp', mkstemp)

    with pytest.raises(RuntimeError, match='no wireproxy'):
        with wg.net_wireguard_tcp(str(conf), 'db.example.com', 3306):
            pass
    assert not os.path.exists(orphan)


# ————— stand-ins —————

class _Popen:
    """The wireproxy process: signal events into a list, stderr on request."""

    def __init__(self, args, events=None, code=None, err=''):
        self.args = args
        self.events = events if events is not None else []
        self.code = code
        self.err = err

    def poll(self):
        return self.code

    def kill(self):
        self.events.append('kill')
        self.code = -9                                 # after SIGKILL the process is dead

    def terminate(self):
        self.events.append('terminate')

    def wait(self, timeout=None):
        self.events.append('wait')
        return 0

    def communicate(self, timeout=None):
        return '', self.err


def _sysfs(existing):
    """A Path stand-in for `net_wireguard_up`: exists() — membership in a set of names."""
    class _P:
        def __init__(self, *parts):
            self.name = parts[-1]

        def exists(self):
            return self.name in existing

    return _P


def _patch_tcp(monkeypatch, tmp_path, proc, port_up):
    """All of tcp's externals — into tmp_path and replaced calls; returns the `made` log."""
    made = {'proxy_conf': str(tmp_path / 'wireproxy-test.conf'),
            'popen_args': None}

    def popen(args, **kwargs):
        made['popen_args'] = args
        return proc

    def mkstemp(prefix='tmp', suffix=''):
        fd = os.open(made['proxy_conf'], os.O_CREAT | os.O_WRONLY, 0o600)
        return fd, made['proxy_conf']

    monkeypatch.setattr(wg, '_free_port', lambda: 34567)
    monkeypatch.setattr(wg, 'net_wireguard_bin', lambda: '/bin/wp')
    monkeypatch.setattr(wg, 'net_port_wait', lambda port, **kw: port_up)
    monkeypatch.setattr(wg.tempfile, 'mkstemp', mkstemp)
    monkeypatch.setattr(wg.subprocess, 'Popen', popen)
    return made
