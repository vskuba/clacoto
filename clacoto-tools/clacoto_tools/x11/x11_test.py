"""X11 session tests: DISPLAY parsing, Xauthority search, equipping env and argv — offline.

Sockets, files, environment and the home directory are stand-ins: not a single real TCP
connect or trip into the real `~/.cache`. What is checked is the port arithmetic, the
candidate walk order, the "no X server" decision, the temporary profile's permissions
and the argv assembly — not that the mocks were called.
"""
import os
import runpy
import socket
import sys
import types

import pytest

import clacoto_tools.x11.x11 as x11
from clacoto_tools.x11.x11 import (X11_XAUTH_CANDIDATES, x11_display_env, x11_display_find,
                       x11_display_is_open, x11_display_num, x11_firefox_binary_find,
                       x11_fingerprint_eval, x11_launch_args, x11_xauthority_find)


# ————— DISPLAY parsing —————


def test_x11_display_num_plain_and_hosted_forms():
    """':1' → 1, 'host:1' → 1, 'unix:0' → 0: the number is taken from the tail after the last ":"."""
    assert x11_display_num(':1') == (1, None)
    assert x11_display_num('host:1') == (1, None)
    assert x11_display_num('unix:0') == (0, None)
    assert x11_display_num('lighthouse:12') == (12, None)


def test_x11_display_num_screen_after_slash_dropped():
    """The tail after the slash is not the number: ':12/1' stays screen 12."""
    assert x11_display_num(':12/1') == (12, None)


@pytest.mark.parametrize('raw', ['', None, 'abc', ':x', ':'])
def test_x11_display_num_without_number_is_error(raw):
    """Without a screen number — a clear refusal, not 0: otherwise the connect would always go to :6000."""
    num, err = x11_display_num(raw)
    assert num is None and 'DISPLAY' in err and ':N' in err


def test_x11_display_num_accepts_screen_after_dot():
    """X11 syntax allows `hostname:display.screen`; ':0.0' is screen 0."""
    assert x11_display_num(':0.0') == (0, None)


# ————— whether the X server is open —————


def test_x11_display_is_open_connects_to_6000_plus_number(tmp_path, monkeypatch):
    """':2' → connect to 127.0.0.1:6002; the socket is closed, a timeout set — no hanging connect."""
    log, socks = _sockets(monkeypatch, open_ports=(6002,))
    assert x11_display_is_open('host:2') == (True, None)
    assert log == [('127.0.0.1', 6002)]
    assert len(socks) == 1 and socks[0].closed and socks[0].timeout == 1.0


def test_x11_display_is_open_refused_is_false_not_error(monkeypatch):
    """ECONNREFUSED — "no listener" (False), not an error: this decision is how headless is chosen."""
    _sockets(monkeypatch, open_ports=())
    assert x11_display_is_open(':1') == (False, None)


def test_x11_display_is_open_socket_error_names_port(monkeypatch):
    """An OSError on connect is named together with the port — the text shows where it could not reach."""
    _sockets(monkeypatch, raise_oserror=True)
    result, err = x11_display_is_open(':1')
    assert result is None and '6001' in err


def test_x11_display_is_open_bad_display_propagates_reason(monkeypatch):
    """DISPLAY without a number — a parsing refusal, the socket is not opened at all."""
    log, _ = _sockets(monkeypatch, open_ports=(6001,))
    result, err = x11_display_is_open('bogus')
    assert result is None and ':N' in err
    assert log == []


# ————— DISPLAY search —————


def test_x11_display_find_keeps_env_value_when_listening(monkeypatch):
    """DISPLAY from env with a listener on it — take it, do not touch the fallbacks."""
    log, _ = _sockets(monkeypatch, open_ports=(6004,))
    assert x11_display_find({'DISPLAY': ':4'}) == (':4', None)
    assert log == [('127.0.0.1', 6004)]


def test_x11_display_find_trims_spaces_of_env_value(monkeypatch):
    """Spaces at the edges of DISPLAY are environment junk, not part of the name."""
    _sockets(monkeypatch, open_ports=(6004,))
    assert x11_display_find({'DISPLAY': ' :4 '}) == (':4', None)


def test_x11_display_find_falls_back_to_gdm_one(monkeypatch):
    """DISPLAY empty — the gdm session sits on :1, name it."""
    log, _ = _sockets(monkeypatch, open_ports=(6001,))
    assert x11_display_find({'DISPLAY': ''}) == (':1', None)
    assert log == [('127.0.0.1', 6001)]


def test_x11_display_find_walks_fallbacks_in_order(monkeypatch):
    """No listener on :1 — the walk continues to :0, the candidate order matters."""
    log, _ = _sockets(monkeypatch, open_ports=(6000,))
    assert x11_display_find({}) == (':0', None)
    assert log == [('127.0.0.1', 6001), ('127.0.0.1', 6000)]


def test_x11_display_find_ignores_dead_env_display(monkeypatch):
    """DISPLAY is set but no server on it — take the live fallback, not the dead one from env."""
    _sockets(monkeypatch, open_ports=(6001,))
    assert x11_display_find({'DISPLAY': ':7'}) == (':1', None)


def test_x11_display_find_without_listener_says_work_headless(monkeypatch):
    """Neither env nor fallbacks — a refusal with both numbers and direct advice to go headless."""
    _sockets(monkeypatch, open_ports=())
    display, err = x11_display_find({})
    assert display is None
    assert ':1' in err and ':0' in err and 'headless' in err


def test_x11_display_find_default_env_is_process_environment(monkeypatch):
    """Without the env argument os.environ is taken, not an empty map."""
    _sockets(monkeypatch, open_ports=(6004,))
    _fs(monkeypatch, environ={'DISPLAY': ':4'})
    assert x11_display_find() == (':4', None)


# ————— Xauthority search —————


def test_x11_xauthority_env_value_wins(monkeypatch):
    """Xauthority from env and the file exists — take it, do not touch the candidates."""
    _fs(monkeypatch, files={'/run/user/1000/custom/Xauth'},
        environ={'XAUTHORITY': '/run/user/1000/custom/Xauth'})
    assert x11_xauthority_find(':1') == ('/run/user/1000/custom/Xauth', None)


def test_x11_xauthority_stale_env_value_falls_to_candidates(monkeypatch):
    """The daemon's Xauthority points to a nonexistent file — go to the candidates by uid."""
    _fs(monkeypatch, files={'/run/user/1000/gdm/Xauthority'},
        environ={'XAUTHORITY': '/run/user/9999/gdm/Xauthority'})
    assert x11_xauthority_find()[0] == '/run/user/1000/gdm/Xauthority'


def test_x11_xauthority_lightdm_candidate_used(monkeypatch):
    """A lightdm system: the file lies at its own path — it is the one named."""
    _fs(monkeypatch, files={'/run/lightdm/Xauthority'})
    assert x11_xauthority_find()[0] == '/run/lightdm/Xauthority'


def test_x11_xauthority_missing_lists_tried_paths(monkeypatch):
    """Nothing found — the refusal lists every tried path with the uid substituted."""
    _fs(monkeypatch, files=set(), environ={'USER': 'alice'})
    path, err = x11_xauthority_find()
    assert path is None
    assert 'Xauthority' in err
    for cand in X11_XAUTH_CANDIDATES:
        assert cand.format(uid=1000, user='alice') in err


def test_x11_xauthority_home_candidate_uses_user_name(monkeypatch):
    """The home Xauthority lies in /home/<user name>, not in /home/<uid>."""
    _fs(monkeypatch, files={'/home/alice/.Xauthority'}, environ={'USER': 'alice'}, getuid=1000)
    assert x11_xauthority_find() == ('/home/alice/.Xauthority', None)


# ————— equipping the env for a headed launch —————


def test_x11_display_env_fills_display_xauth_and_profile(tmp_path, monkeypatch):
    """Ready env: DISPLAY+XAUTHORITY+MOZ_HEADLESS in the map, the profile named, foreign variables intact."""
    _sockets(monkeypatch, open_ports=(6001,))
    _fs(monkeypatch, files={'/run/user/1000/gdm/Xauthority'})
    profile = tmp_path / 'prof'
    res, err = x11_display_env(profile_dir=str(profile), env={'PATH': '/bin'})
    assert err is None
    assert res['display'] == ':1' and res['xauthority'] == '/run/user/1000/gdm/Xauthority'
    assert res['profile_dir'] == str(profile)
    assert res['env']['DISPLAY'] == ':1'
    assert res['env']['XAUTHORITY'] == '/run/user/1000/gdm/Xauthority'
    assert res['env']['MOZ_HEADLESS'] == '0' and res['env']['DISPLAY_DIR'] == str(profile)
    assert res['env']['PATH'] == '/bin'


def test_x11_display_env_creates_tmp_profile_private(tmp_path, monkeypatch):
    """No profile — it is created under tmp_profile_root and accessible only to the owner (0700)."""
    _sockets(monkeypatch, open_ports=(6001,))
    _fs(monkeypatch, files={'/run/user/1000/gdm/Xauthority'})
    res, err = x11_display_env(tmp_profile_root=str(tmp_path / 'root'))
    assert err is None
    profile = tmp_path / 'root' / 'firefox'
    assert res['profile_dir'] == str(profile) and profile.is_dir()
    assert profile.stat().st_mode & 0o777 == 0o700


def test_x11_display_env_existing_profile_left_alone(tmp_path, monkeypatch):
    """The profile already exists — do not recreate it and do not touch a live profile's permissions."""
    _sockets(monkeypatch, open_ports=(6001,))
    _fs(monkeypatch, files={'/run/user/1000/gdm/Xauthority'})
    profile = tmp_path / 'live'
    profile.mkdir()
    profile.chmod(0o755)
    res, err = x11_display_env(profile_dir=str(profile))
    assert err is None and profile.stat().st_mode & 0o777 == 0o755


def test_x11_display_env_refuses_without_x_server(tmp_path, monkeypatch):
    """DISPLAY named, no listener — the launch is not equipped, the reason named."""
    _sockets(monkeypatch, open_ports=())
    res, err = x11_display_env(display=':3', profile_dir=str(tmp_path))
    assert res is None and ':3' in err and 'X server' in err


def test_x11_display_env_refuses_without_xauthority(tmp_path, monkeypatch):
    """X server present, Xauthority not found — a refusal suffices, the browser would give Access denied."""
    _sockets(monkeypatch, open_ports=(6001,))
    _fs(monkeypatch, files=set())
    res, err = x11_display_env(profile_dir=str(tmp_path))
    assert res is None and 'Xauthority' in err


def test_x11_display_env_names_profile_failure(tmp_path, monkeypatch):
    """Temporary profile could not be created — the path and reason in the refusal, not a bare exception."""
    _sockets(monkeypatch, open_ports=(6001,))
    _fs(monkeypatch, files={'/run/user/1000/gdm/Xauthority'})
    blocker = tmp_path / 'file'
    blocker.write_text('')
    res, err = x11_display_env(tmp_profile_root=str(blocker))
    assert res is None and 'profile' in err and str(blocker) in err


# ————— Firefox binary and launch argv —————


def test_x11_firefox_binary_found_in_nested_dir(tmp_path, monkeypatch):
    """The ms-playwright walk finds the binary deep inside (`collect-*/firefox/firefox`)."""
    leaf = tmp_path / 'firefox-107' / 'firefox'
    leaf.mkdir(parents=True)
    binary = leaf / 'firefox'
    binary.write_text('#!/bin/sh\n')
    binary.chmod(0o755)
    _fs(monkeypatch, environ={})
    assert x11_firefox_binary_find(root=str(tmp_path)) == (str(binary), None)


def test_x11_firefox_binary_needs_exec_bit(tmp_path, monkeypatch):
    """A `firefox` file without the exec bit is not a binary: a Popen launch would fail later, silently."""
    dead = tmp_path / 'firefox'
    dead.write_text('')
    dead.chmod(0o644)
    _fs(monkeypatch, environ={})
    path, err = x11_firefox_binary_find(root=str(tmp_path))
    assert path is None and 'Firefox' in err


def test_x11_firefox_binary_env_root_used(tmp_path, monkeypatch):
    """PLAYWRIGHT_BROWSERS_PATH without an explicit root — the same search over it."""
    binary = tmp_path / 'firefox'
    binary.write_text('#!/bin/sh\n')
    binary.chmod(0o755)
    _fs(monkeypatch, environ={'PLAYWRIGHT_BROWSERS_PATH': str(tmp_path)})
    assert x11_firefox_binary_find() == (str(binary), None)


def test_x11_firefox_binary_missing_lists_roots(tmp_path, monkeypatch):
    """Nothing found — the refusal names the search roots, including the home cache."""
    home_cache = tmp_path / 'empty-cache'
    _fs(monkeypatch, environ={}, expanduser=lambda p: str(home_cache))
    path, err = x11_firefox_binary_find(root=str(tmp_path))
    assert path is None and str(tmp_path) in err and str(home_cache) in err


def test_x11_launch_args_shape_with_extra_tail(tmp_path, monkeypatch):
    """Headed-Firefox argv: binary, `-no-remote -profile DIR`, `-display`, tail, about:blank."""
    _sockets(monkeypatch, open_ports=())
    argv, err = x11_launch_args(str(tmp_path / 'prof'), env={'DISPLAY': ':4'},
                                firefox_binary='/opt/firefox/firefox', extra_args=('-foreground',))
    assert err is None
    assert argv == ['/opt/firefox/firefox', '-no-remote', '-profile', str(tmp_path / 'prof'),
                    '-display', ':4', '-foreground', 'about:blank']


def test_x11_launch_args_finds_display_when_env_silent(tmp_path, monkeypatch):
    """DISPLAY not passed — argv takes it from the search, not launching Firefox without a display."""
    _sockets(monkeypatch, open_ports=(6001,))
    argv, err = x11_launch_args(str(tmp_path / 'prof'), env={},
                                firefox_binary='/opt/firefox/firefox')
    assert err is None and argv[argv.index('-display') + 1] == ':1'


def test_x11_launch_args_without_binary_fails_before_sockets(tmp_path, monkeypatch):
    """Without a binary argv is not assembled at all — and sockets untouched (the check order matters)."""
    log, _ = _sockets(monkeypatch, open_ports=(6001,))
    _fs(monkeypatch, environ={}, expanduser=lambda p: str(tmp_path / 'none'))
    argv, err = x11_launch_args(str(tmp_path / 'prof'), env={})
    assert argv is None and 'Firefox' in err
    assert log == []


# ————— fingerprint JS probe —————


def test_x11_fingerprint_eval_reads_all_three_signals():
    """The probe is a self-invoking expression with webdriver, chrome and plugins: the spoof is visible through it."""
    js = x11_fingerprint_eval()
    assert js.startswith('(() =>') and js.rstrip().endswith('}))()')
    for signal in ('navigator.webdriver', 'window.chrome', 'navigator.plugins.length'):
        assert signal in js


# ————— CLI —————


def test_x11_cli_probe_prints_search_result(monkeypatch, capsys):
    """`probe` with dead sockets prints both the DISPLAY search and the Xauthority refusal — no tracebacks."""
    _patch_real_io(monkeypatch, open_ports=())
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.x11.x11', 'probe'])
    monkeypatch.delitem(sys.modules, 'clacoto_tools.x11.x11', raising=False)
    with pytest.raises(SystemExit) as got:      # the `__main__` hook always exits explicitly
        runpy.run_module('clacoto_tools.x11.x11', run_name='__main__')
    assert got.value.code == 0
    out = capsys.readouterr().out
    assert 'no X11 session' in out and 'Xauthority' in out


def test_x11_cli_env_without_session_exits_with_reason(monkeypatch, capsys):
    """`env` without an X session — code 1 and a clear reason in stderr, not printing an empty DISPLAY=."""
    _patch_real_io(monkeypatch, open_ports=())
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.x11.x11', 'env'])
    monkeypatch.delitem(sys.modules, 'clacoto_tools.x11.x11', raising=False)
    with pytest.raises(SystemExit) as got:
        runpy.run_module('clacoto_tools.x11.x11', run_name='__main__')
    assert got.value.code == 1
    assert 'DISPLAY is empty' in capsys.readouterr().err


# ————— stand-ins —————


X11_TEST_NO_HOME_CACHE = '/nonexistent/ms-playwright-home-cache'  # do not touch the live home cache


class _Delegate:
    """Wrapper over a module: only the named attributes are overridden, the rest as in the original."""

    def __init__(self, real, **overrides):
        self.__dict__['_real'] = real
        self.__dict__['_over'] = overrides

    def __getattr__(self, name):
        over = self.__dict__['_over']
        if name in over:
            return over[name]
        return getattr(self.__dict__['_real'], name)


def _fs(monkeypatch, files=None, environ=None, getuid=1000, expanduser=None):
    """The module's files and environment are stand-ins: `files` — which paths count as existing.

    The Playwright home cache (`~/.cache/ms-playwright`) always points to a nonexistent
    path: the user's live cache is not walked in tests.
    """
    existing = set(files or ())
    path = _Delegate(os.path, isfile=lambda p: str(p) in existing,
                     expanduser=expanduser or (lambda p: X11_TEST_NO_HOME_CACHE))
    env = {} if environ is None else dict(environ)
    monkeypatch.setattr(x11, 'os',
                        _Delegate(x11.os, path=path, environ=env, getuid=lambda: getuid))


def _sockets(monkeypatch, open_ports=(), raise_oserror=False):
    """socket in the module is a stand-in: only the ports from `open_ports` are open. Returns (addresses, sockets)."""
    log, socks = [], []

    class _Sock:
        def __init__(self):
            self.closed = False
            self.timeout = None

        def settimeout(self, seconds):
            self.timeout = seconds

        def connect_ex(self, addr):
            log.append(addr)
            if raise_oserror:
                raise OSError(101, 'Network is unreachable')
            return 0 if addr[1] in open_ports else 111

        def close(self):
            self.closed = True

    monkeypatch.setattr(x11, 'socket', types.SimpleNamespace(
        socket=lambda *args: socks.append(_Sock()) or socks[-1],
        AF_INET=socket.AF_INET, SOCK_STREAM=socket.SOCK_STREAM))
    return log, socks


def _patch_real_io(monkeypatch, open_ports=()):
    """The same, but on the real modules — for running the module via runpy (`__main__`)."""
    log = []

    class _Sock:
        def settimeout(self, seconds):
            pass

        def connect_ex(self, addr):
            log.append(addr)
            return 0 if addr[1] in open_ports else 111

        def close(self):
            pass

    monkeypatch.setattr(socket, 'socket', lambda *args: _Sock())
    monkeypatch.setattr(os.path, 'isfile', lambda p: False)
    monkeypatch.delenv('DISPLAY', raising=False)
    monkeypatch.delenv('XAUTHORITY', raising=False)
    return log
