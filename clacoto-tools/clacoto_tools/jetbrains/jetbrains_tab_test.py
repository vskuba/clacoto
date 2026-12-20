"""Tests for `jetbrains_tab`: title comparison, answer parsing, IDE choice — offline, without an IDE.

The plugin's HTTP layer is a stand-in (`_jetbrains_tab_get` / `urllib.request.urlopen`): the live ports
63342+ are not polled at all. The real logic is checked — normalization of titles with
Claude Code icons, matching around "…" (the header shortens in the middle), the IDE walk order
(strictly by folder first), the CLI exit codes.
"""
import runpy
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

import clacoto_tools.jetbrains.jetbrains_tab as tab_mod
from clacoto_tools.jetbrains.jetbrains_tab import (
    JETBRAINS_TAB_PORT,
    JETBRAINS_TAB_PORTS,
    _jetbrains_tab_get,
    _jetbrains_tab_match,
    _jetbrains_tab_norm,
    _jetbrains_tab_ports,
    jetbrains_tab_attach,
    jetbrains_tab_new,
    jetbrains_tab_select,
)


# ————— title normalization —————

def test_norm_strips_spinner_and_icons():
    """The Claude Code icons at the start (✳, Braille spinner) and the spaces are removed."""
    assert _jetbrains_tab_norm('✳ Claude Code') == 'Claude Code'
    assert _jetbrains_tab_norm('⠂ Project') == 'Project'
    assert _jetbrains_tab_norm('✳⠂⠐ x') == 'x'
    assert _jetbrains_tab_norm('*** goal') == 'goal'


def test_norm_keeps_leading_digits_and_trims_spaces():
    """A digit is an alphanumeric sign, do not strip it; the spaces at the edges — strip."""
    assert _jetbrains_tab_norm('123 step') == '123 step'
    assert _jetbrains_tab_norm('  spaced  ') == 'spaced'


def test_norm_empty_and_icon_only():
    """Empty, None, and icons only — an empty string, no exception."""
    assert _jetbrains_tab_norm('') == ''
    assert _jetbrains_tab_norm(None) == ''
    assert _jetbrains_tab_norm('✳✳ ✳') == ''


# ————— title comparison —————

def test_match_equal_titles_and_refuses_empty():
    """An exact match — true; an empty side at all — false."""
    assert _jetbrains_tab_match('Claude Code', 'Claude Code') is True
    assert _jetbrains_tab_match('', 'x') is False
    assert _jetbrains_tab_match('x', '') is False
    assert _jetbrains_tab_match('', '') is False


def test_match_prefix_without_ellipsis_is_not_enough():
    """Without "…" the match is exact only: a truncated title without the ellipsis is not a tab."""
    assert _jetbrains_tab_match('Claude', 'Claude Code') is False
    assert _jetbrains_tab_match('Claude Code', 'Claude') is False


def test_match_ellipsis_covers_middle_cut():
    """The header cuts in the middle: "start…end" catches the full title."""
    assert _jetbrains_tab_match('Platforms for…age of IT projects',
                                'Platforms for promotion and baggage of IT projects') is True


def test_match_ellipsis_needs_both_ends():
    """One side of the ellipsis is not enough — not that tab."""
    assert _jetbrains_tab_match('Platforms for…tails', 'Platforms for other affairs') is False
    assert _jetbrains_tab_match('bad…ginning of IT projects', 'other beginning of IT projects') is False


def test_match_ellipsis_short_anchors_rejected():
    """Too short anchors (less than 6 characters together) have no right to match everything."""
    assert _jetbrains_tab_match('ab…cd', 'abcd') is False
    assert _jetbrains_tab_match('abc…d', 'abcd') is False


# ————— parsing the tab list —————

def test_list_parses_rows_per_port(monkeypatch):
    """A `project\\ttitle` line — a dictionary; the row's port is the port it came from."""
    def fake_get(port, path):
        return 'alpha\tClaude Code\nalpha\trunner\n' if port == JETBRAINS_TAB_PORT else ''
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get', fake_get)
    assert tab_mod.jetbrains_tab_list() == [
        {'port': JETBRAINS_TAB_PORT, 'project': 'alpha', 'title': 'Claude Code'},
        {'port': JETBRAINS_TAB_PORT, 'project': 'alpha', 'title': 'runner'},
    ]


def test_list_line_without_tab_keeps_project_only(monkeypatch):
    """A line without a tab — the project with an empty title, the parser does not crumble."""
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get', lambda port, path: 'solo' if port == JETBRAINS_TAB_PORT else '')
    [row] = tab_mod.jetbrains_tab_list()
    assert row == {'port': JETBRAINS_TAB_PORT, 'project': 'solo', 'title': ''}


def test_list_scans_every_candidate_port_once(monkeypatch):
    """The walk — every port in order, exactly one request per port, the address is /list."""
    calls = []
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get',
                        lambda port, path: calls.append((port, path)) or '')
    assert tab_mod.jetbrains_tab_list() == []
    assert [port for port, _ in calls] == list(_jetbrains_tab_ports())
    assert all(path == '/api/claude-tab/list' for _, path in calls)


def test_ports_are_consecutive_range():
    """The ports are consecutive from the first one, exactly `JETBRAINS_TAB_PORTS` of them: 63342, 63343, …"""
    ports = list(_jetbrains_tab_ports())
    assert ports[0] == JETBRAINS_TAB_PORT
    assert len(ports) == JETBRAINS_TAB_PORTS
    assert ports == list(range(JETBRAINS_TAB_PORT, JETBRAINS_TAB_PORT + JETBRAINS_TAB_PORTS))


def test_select_sends_raw_title_of_found_tab(monkeypatch):
    """Matching on the normalized one, the plugin gets the tab's exact name (with the icon), URL-escaped."""
    _tabs(monkeypatch, [{'port': 63345, 'project': 'p', 'title': '✳ Claude Code'}])
    calls = []

    def fake_get(port, path):
        calls.append((port, path))
        return 'selected p'
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get', fake_get)
    assert jetbrains_tab_select('Claude Code') == 'p'
    [(port, path)] = calls
    assert port == 63345
    assert path == '/api/claude-tab?' + urllib.parse.urlencode({'title': '✳ Claude Code'})


def test_select_matches_ellipsis_title(monkeypatch):
    """The full title from the CLI finds the tab with the truncated header."""
    _tabs(monkeypatch, [{'port': 63343, 'project': 'spot', 'title': 'Platforms for…age of IT projects'}])
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get', lambda port, path: 'selected spot')
    assert jetbrains_tab_select('Platforms for promotion and baggage of IT projects') == 'spot'


def test_select_prefers_project_of_session(monkeypatch):
    """Among identical "Claude Code" the session project's tab is called first; its dead port — then the rest."""
    _tabs(monkeypatch, [{'port': 63342, 'project': 'a', 'title': 'Claude Code'},
                        {'port': 63343, 'project': 'b', 'title': 'Claude Code'}])
    calls = []

    def fake_get(port, path):
        calls.append(port)
        return '' if port == 63343 else 'selected a'  # tab b is dead — take a
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get', fake_get)
    assert jetbrains_tab_select('Claude Code', project='b') == 'a'
    assert calls == [63343, 63342]


def test_select_without_project_keeps_list_order(monkeypatch):
    """No project given — the list's order, the first answer wins."""
    _tabs(monkeypatch, [{'port': 63342, 'project': 'a', 'title': 'Claude Code'},
                        {'port': 63343, 'project': 'b', 'title': 'Claude Code'}])
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get', lambda port, path: 'selected a')
    assert jetbrains_tab_select('Claude Code') == 'a'


def test_select_skips_refused_and_goes_to_next(monkeypatch):
    """"selected" only with the answer prefix: one plugin's refusal — an attempt at the next tab."""
    _tabs(monkeypatch, [{'port': 63342, 'project': 'p1', 'title': 'Claude Code'},
                        {'port': 63343, 'project': 'p2', 'title': 'Claude Code'}])
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get',
                        lambda port, path: 'not found' if port == 63342 else 'selected p2')
    assert jetbrains_tab_select('Claude Code') == 'p2'


def test_select_no_match_asks_nothing_but_list(monkeypatch):
    """No matches — empty and not a single select request: the IDEs are not poked for nothing."""
    _tabs(monkeypatch, [{'port': 63342, 'project': 'other', 'title': 'runner'}])
    calls = []
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get', lambda port, path: calls.append(path) or '')
    assert jetbrains_tab_select('Claude Code') == ''
    assert calls == []


def test_new_strict_hit_skips_non_strict_round(monkeypatch):
    """An IDE recognized the folder (strict) — the second round is not needed; the answer "opened <project>" is the result."""
    calls = _recorder(monkeypatch, lambda port, path: 'opened P' if port == JETBRAINS_TAB_PORT + 1 else '')
    assert jetbrains_tab_new('/tmp/proj') == 'P'
    assert len(calls) == 2 and all(_strict_of(path) == '1' for _, path in calls)


def test_new_falls_back_to_any_alive_ide(monkeypatch):
    """No IDE recognized the folder — the tab in the first alive one: all strict first, then non-strict."""
    def answer(port, path):
        if _strict_of(path) == '0' and port == JETBRAINS_TAB_PORT + 2:
            return 'opened projX'
        return ''
    calls = _recorder(monkeypatch, answer)
    assert jetbrains_tab_new('/tmp/proj') == 'projX'
    strict_flags = [_strict_of(path) for _, path in calls]
    assert strict_flags[:JETBRAINS_TAB_PORTS] == ['1'] * JETBRAINS_TAB_PORTS  # the strict round first
    assert strict_flags[JETBRAINS_TAB_PORTS] == '0'
    assert calls[-1][0] == JETBRAINS_TAB_PORT + 2  # after that the non-strict were not gone to


def test_attach_sends_cwd_and_session_strict_first(monkeypatch):
    """The attach request carries the folder, the tmux session, and strict=1 escaped."""
    calls = _recorder(monkeypatch, lambda port, path: 'opened P')
    assert jetbrains_tab_attach('/tmp/proj', 'shop') == 'P'
    [(_, path)] = calls
    assert path.startswith('/api/claude-tab/attach?')
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
    assert query == {'cwd': ['/tmp/proj'], 'session': ['shop'], 'strict': ['1']}


def test_attach_strict_only_never_opens_foreign_ide(monkeypatch):
    """strict_only: only the strict round, a foreign IDE gets no tab; did not work out — empty."""
    calls = _recorder(monkeypatch, lambda port, path: '')
    assert jetbrains_tab_attach('/tmp/proj', 'shop', strict_only=True) == ''
    assert len(calls) == JETBRAINS_TAB_PORTS
    assert all(_strict_of(path) == '1' for _, path in calls)


def test_open_returns_empty_when_all_answers_negative(monkeypatch):
    """Not a single "opened" — empty (an old plugin without /attach answers off-target)."""
    _recorder(monkeypatch, lambda port, path: 'failed')
    assert jetbrains_tab_new('/tmp/proj') == ''


@pytest.mark.parametrize('boom', [urllib.error.URLError('refused'), OSError('down'), ValueError('bad')])
def test_get_swallows_any_transport_failure(monkeypatch, boom):
    """A dead port, refused, a broken address — an empty answer instead of an exception (an IDE has no tab)."""
    def raise_(*_args, **_kwargs):
        raise boom
    monkeypatch.setattr(urllib.request, 'urlopen', raise_)
    assert _jetbrains_tab_get(63342, '/api/claude-tab/list') == ''


def test_get_returns_body_and_replaces_undecodable(monkeypatch):
    """The body — as text; broken utf-8 bytes — the replacement character, not a crash."""
    monkeypatch.setattr(urllib.request, 'urlopen',
                        lambda url, timeout=None: _Response(b'hello'))
    assert _jetbrains_tab_get(63342, '/x') == 'hello'
    monkeypatch.setattr(urllib.request, 'urlopen',
                        lambda url, timeout=None: _Response(b'caf\xe9'))
    out = _jetbrains_tab_get(63342, '/x')
    assert out.startswith('caf') and len(out) == 4


def test_cli_list_prints_rows_and_exits_zero(monkeypatch, capsys):
    code, out = _run_cli(monkeypatch, capsys,
                         _ide({JETBRAINS_TAB_PORT: b'alpha\tClaude Code\n'}), 'list')
    assert code == 0
    assert 'alpha' in out and 'Claude Code' in out


def test_cli_select_found_prints_project_and_exits_zero(monkeypatch, capsys):
    code, out = _run_cli(monkeypatch, capsys,
                         _ide({JETBRAINS_TAB_PORT: b'alpha\tClaude Code\n'}, b'selected alpha'),
                         'select', 'Claude Code')
    assert (code, out.strip()) == (0, 'alpha')


def test_cli_select_missing_tab_exits_one(monkeypatch, capsys):
    code, out = _run_cli(monkeypatch, capsys,
                         _ide({JETBRAINS_TAB_PORT: b'alpha\trunner\n'}), 'select', 'Claude Code')
    assert code == 1
    assert 'no tab' in out


def test_cli_new_exits_one_without_alive_ide(monkeypatch, capsys):
    code, out = _run_cli(monkeypatch, capsys, _ide({}), 'new', '/tmp/proj')
    assert code == 1
    assert 'no IDE' in out


def test_cli_without_args_prints_help_and_exits_two(monkeypatch, capsys):
    code, out = _run_cli(monkeypatch, capsys, _ide({}))
    assert code == 2
    assert 'usage' in out.lower() or 'PYTHONPATH' in out


# ————— tab selection —————

def _tabs(monkeypatch, tabs):
    monkeypatch.setattr(tab_mod, 'jetbrains_tab_list', lambda: list(tabs))


# ————— opening a tab: new / attach —————

def _recorder(monkeypatch, answer):
    calls = []

    def fake_get(port, path):
        calls.append((port, path))
        return answer(port, path)
    monkeypatch.setattr(tab_mod, '_jetbrains_tab_get', fake_get)
    return calls


def _strict_of(path):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)['strict'][0]


# ————— the http layer —————

class _Response:
    """The IDE built-in server's answer: a context manager with a byte body."""

    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self):
        return self._body


# ————— CLI —————

def _run_cli(monkeypatch, capsys, fake_urlopen, *args):
    """The same run as `python -m jetbrains_.jetbrains_tab`, but with a replaced urlopen."""
    monkeypatch.setattr(urllib.request, 'urlopen', fake_urlopen)
    monkeypatch.setattr(sys, 'argv', ['jetbrains_tab', *args])
    with pytest.raises(SystemExit) as caught:
        runpy.run_path(str(Path(__file__).with_name('jetbrains_tab.py')), run_name='__main__')
    return caught.value.code, capsys.readouterr().out


def _ide(list_by_port, select_answer=''):
    """An IDE stand-in: /list per port, select — a common answer; the other ports are dead."""
    def fake(url, timeout=None):
        parts = urllib.parse.urlsplit(url)
        assert parts.hostname == '127.0.0.1'
        if parts.path == '/api/claude-tab/list':
            if parts.port in list_by_port:
                return _Response(list_by_port[parts.port])
        elif parts.path == '/api/claude-tab' and select_answer:
            return _Response(select_answer)
        raise urllib.error.URLError('connection refused')
    return fake