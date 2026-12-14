"""Tests of `claude_session_host`: which application shows the session — by process ancestors.

`/proc/<pid>/exe` and `tmux_clients` are doubles. The module's own logic is checked: looking for an
application mark in the executable path (the nearest ancestor outweighs the far one), case
insensitivity, skipping ancestors without `/proc`, switching to the tmux client instead of the server.
"""
import pytest

import clacoto.claude_.session.claude_session_host as host


@pytest.fixture(autouse=True)
def exes(monkeypatch):
    """The `exe` paths and the ancestor chains come from dicts; no entry — `FileNotFoundError`, as for a dead one.

    The doubles' state is returned: `{'table': {pid: exe}, 'ancestors': {pid: [pid…]}, 'calls': […]}`.
    """
    state = {'table': {}, 'ancestors': {}, 'calls': []}
    real_readlink = host.os.readlink

    def readlink(path):
        parts = str(path).split('/')
        if len(parts) != 4 or parts[:2] != ['', 'proc'] or parts[3] != 'exe':
            return real_readlink(path)              # foreign calls are real, the double is only for /proc
        state['calls'].append(path)
        if parts[2] not in state['table']:
            raise FileNotFoundError(2, 'No such file or directory', path)
        return state['table'][parts[2]]

    monkeypatch.setattr(host.os, 'readlink', readlink)
    monkeypatch.setattr(host, 'proc_ps_ancestors', lambda pid, *a: state['ancestors'].get(int(pid), []))
    return state


def _chain(exes, table, ancestors=None):
    exes['table'].update(table)
    exes['ancestors'] = ancestors or {}


def test_host_recognized_by_own_executable(exes):
    """The session is started straight from the IDE shell — the application shows in its executable."""
    _chain(exes, {'4242': '/snap/phpstorm/733/bin/phpstorm'})
    assert host.claude_session_host(4242) == 'PhpStorm'


def test_host_taken_from_ancestor_when_own_exe_unknown(exes):
    """The shell and tmux are no mark: the ancestor whose tab hosts all this gives the answer."""
    _chain(exes, {'4242': '/usr/bin/zsh', '700': '/usr/bin/tmux', '7': '/usr/libexec/gnome-terminal-server'},
           {4242: [700, 7]})          # `proc_ps_ancestors` returns the whole chain, near to far
    assert host.claude_session_host(4242) == 'Terminal'


def test_nearest_match_wins_over_ancestor(exes):
    """Whoever is nearer to the session owns the window: kitty inside PyCharm is kitty."""
    _chain(exes, {'4242': '/usr/bin/kitty', '7': '/usr/share/pycharm/pycharm'}, {4242: [7]})
    assert host.claude_session_host(4242) == 'kitty'


def test_host_empty_when_no_app_recognized(exes):
    """No ancestor carries a mark — empty, not the first application from the list."""
    _chain(exes, {'4242': '/usr/bin/bash', '7': '/usr/lib/systemd/systemd'}, {4242: [7]})
    assert host.claude_session_host(4242) == ''


def test_exe_path_matched_regardless_of_case(exes):
    """The path is compared in lower case: `/usr/share/Code/Code` is VS Code."""
    _chain(exes, {'4242': '/usr/share/Code/Code'})
    assert host.claude_session_host(4242) == 'VS Code'


def test_ancestors_without_proc_entry_are_skipped(exes):
    """The ancestor is already dead — `/proc/<pid>/exe` is unavailable: the chain goes on, not cut off."""
    _chain(exes, {'4242': '/usr/bin/tmux', '7': '/usr/bin/wezterm'}, {4242: [6, 7]})
    assert host.claude_session_host(4242) == 'WezTerm'


def test_pid_may_come_as_string(exes):
    """`pid` arrives from the session file as a string — the path to `/proc` does not change from it."""
    _chain(exes, {'4242': '/usr/bin/rustrover'})
    assert host.claude_session_host('4242') == 'RustRover'


def test_marks_are_lowercase_because_paths_are_lowered():
    """Marks are looked for in the lower-case path: a mark with a capital would never have worked."""
    assert all(mark == mark.lower() for mark, _ in host.CLAUDE_SESSION_HOST_APPS)
    assert all(app for _, app in host.CLAUDE_SESSION_HOST_APPS), 'every mark has a name'


# ————— the session in tmux —————

def test_host_of_tmux_session_looks_at_its_client(exes, monkeypatch):
    """A session in tmux is a descendant of the server, not of the IDE: the client showing it is examined."""
    _chain(exes, {'4242': '/usr/bin/tmux', '9': '/usr/bin/tmux', '7': '/usr/share/pycharm/pycharm'},
           {9: [7]})
    monkeypatch.setattr(host, 'tmux_clients', lambda: [{'session': 'dev', 'pid': 9}])
    assert host.claude_session_host(4242, 'dev') == 'PyCharm'
    assert '/proc/4242/exe' not in exes['calls'], 'the session process is not examined'


def test_host_of_tmux_session_without_client_is_empty(exes, monkeypatch):
    """Nobody shows the tmux session — there is no application; `/proc` of the process itself is untouched."""
    _chain(exes, {'4242': '/usr/bin/tmux', '7': '/usr/share/pycharm/pycharm'}, {4242: [7]})
    monkeypatch.setattr(host, 'tmux_clients', lambda: [{'session': 'other', 'pid': 9}])
    assert host.claude_session_host(4242, 'dev') == ''
    assert exes['calls'] == []


def test_clients_may_be_passed_once_for_the_whole_table(exes, monkeypatch):
    """`clients` is ready — tmux is not pulled for every line of the table."""
    _chain(exes, {'9': '/usr/bin/alacritty'})

    def no_tmux():
        raise AssertionError('there is no need to ask tmux')

    monkeypatch.setattr(host, 'tmux_clients', no_tmux)
    assert host.claude_session_host(4242, 'dev', clients=[{'session': 'dev', 'pid': 9}]) == 'Alacritty'


def test_tmux_clients_asked_once_per_call(exes, monkeypatch):
    """Without a ready list the clients are asked exactly once per call."""
    asked = []
    _chain(exes, {'9': '/usr/bin/tmux', '7': '/usr/lib/konsole'}, {9: [7]})

    def clients():
        asked.append(1)
        return [{'session': 'dev', 'pid': 9}]

    monkeypatch.setattr(host, 'tmux_clients', clients)
    assert host.claude_session_host(4242, 'dev') == 'Konsole'
    assert asked == [1]
