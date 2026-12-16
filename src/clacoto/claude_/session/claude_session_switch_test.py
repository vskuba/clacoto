"""The tools column: a hint with lists by project and the "⚒runs/finds" column itself;
the command line (`claude_session_switch_main`) the core panel entry delegates to."""
import json
import re

import pytest

from clacoto.claude_.session import claude_session_switch as switch


@pytest.fixture(autouse=True)
def no_extensions(monkeypatch):
    """There are no harness extensions: the glyphs and hints of the "bg" column are neutral, without foreign motors."""
    monkeypatch.setattr(switch.claude_plugin_ext, 'claude_plugin_ext_modules', lambda prefix='': [])


def strip_ansi(text: str) -> str:
    """The text of a line without colors (SGR) and links (OSC 8) — for checking the geometry of the grid."""
    return re.sub(r'\x1b\[[0-9;]*m|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)', '', text)


def test_tools_tip_lists_project_first_then_shared_layer():
    tools = {'runs': 4, 'finds': 1, 'failed': 0, 'tools': {'clacoto.web_.web_shot': 3, 'db_.db_query': 1},
             'projects': {'app': {'db_.db_query': 1}, 'clacoto': {'clacoto.web_.web_shot': 3}}}
    text = switch._claude_session_switch_tools_block('This session', tools)
    assert text.index('Project app') < text.index('db_.db_query') < text.index('Universal — Clacoto') \
        < text.index('clacoto.web_.web_shot')


def test_tools_tip_without_projects_keeps_one_list():
    text = switch._claude_session_switch_tools_block('This session', {'runs': 1, 'tools': {'a_.a_x': 1}})
    assert '<br>1. a_.a_x — 1' in text and 'Project' not in text


def test_tools_cell_shows_runs_and_finds():
    """The parts of "⚒runs/finds" sit in one line, all to the right; runs are lilac (183), finds muted (103).
    Neither runs nor finds — a gray dash, without the glyph."""
    assert switch._claude_session_switch_tools({'runs': 1522, 'finds': 319}) == \
        '\x1b[38;5;183m⚒1522/\x1b[38;5;103m319\x1b[0m'
    assert switch._claude_session_switch_tools({'runs': 0, 'finds': 5}) == \
        '\x1b[38;5;183m     ⚒0/\x1b[38;5;103m5\x1b[0m'
    assert switch._claude_session_switch_tools({}) == '\x1b[90m        –\x1b[0m'


def test_tools_cell_compresses_long_numbers():
    """Long numbers are compressed as today: runs from 10000, finds from 1000 — "9k+"."""
    assert switch._claude_session_switch_tools({'runs': 12345, 'finds': 1234}) == \
        '\x1b[38;5;183m ⚒9k+/\x1b[38;5;103m9k+\x1b[0m'


def test_tools_cell_is_always_nine_cells():
    """The width is constant for any numbers — the grid of the status line does not drift."""
    for tools in ({}, {'runs': 7}, {'finds': 319}, {'runs': 9999, 'finds': 999},
                  {'runs': 12345, 'finds': 1234}):
        assert len(strip_ansi(switch._claude_session_switch_tools(tools))) == \
            switch.CLAUDE_SESSION_SWITCH_TOOLS_WIDTH, tools


def test_tools_cell_ignores_recipe_records():
    """The "⚒" column does not change from recipe entries (the "℞" column was removed on 2026-12-07)."""
    assert switch._claude_session_switch_tools({'runs': 7, 'recipes': 3}) == \
        '\x1b[38;5;183m     ⚒7/\x1b[38;5;103m0\x1b[0m'
    assert not hasattr(switch, '_claude_session_switch_recipes')


def test_tools_column_cells_and_tip_zones(monkeypatch, tmp_path):
    """The grid: the tools column is 9 cells right after the state; the orphan has the same empty cells;
    the hint zones follow the column (tools 98–107, motors from 140)."""
    monkeypatch.setattr(switch, 'claude_session_live_list', lambda: [_row()])
    monkeypatch.setattr(switch, 'claude_session_live_orphans', lambda every: [_orphan()])
    monkeypatch.setattr(switch, 'claude_session_restore_snapshot', lambda every: None)
    monkeypatch.setattr(switch, 'claude_session_close_armed', lambda: set())
    monkeypatch.setattr(switch, 'CLAUDE_SESSION_SWITCH_TITLES', str(tmp_path / 'titles.json'))
    lines = [strip_ansi(line) for line in switch.claude_session_switch_table(2).split('\n')]
    row, orphan = lines[0], lines[1]
    after = 13 + switch.CLAUDE_SESSION_SWITCH_NAME   # the cell right after the plate of the name (80 cells)
    assert row[12:after].strip() == 'clacoto: Sessions dashboard'   # the prefix is the name of the cwd folder
    assert row[after + 3:after + 7] == '–   '                      # no goal — a dash
    assert row[after + 9:after + 17] == 'waiting '                   # the state, 8 cells
    assert row[after + 18:after + 27] == '⚒1522/319'               # the tools, 9 cells
    assert row[after + 28:after + 40] == '    1k/345  '            # the tokens of the session
    assert row[after + 41:after + 53] == '    8k/900  '            # the subscription window
    assert row[after + 54:after + 58] == ' 42%'                    # the share of the window
    assert row[after + 60] == '2'                                  # the subagent glyph: a neutral plate with a number
    assert orphan[after + 18:after + 27] == ' ' * 9                # the orphan: the same 9 empty cells
    assert orphan[after + 60] == '–'                               # no background work — a dash
    tips = json.loads((tmp_path / 'titles.json').read_text(encoding='utf-8'))
    tools_tip = next(tip for tip in tips if tip['full'].startswith('<html><b>This session</b>'))
    assert (tools_tip['from'], tools_tip['to']) == (switch.CLAUDE_SESSION_SWITCH_NAME + 18,
                                                    switch.CLAUDE_SESSION_SWITCH_NAME + 27)
    agent_tip = next(tip for tip in tips if tip['full'].startswith('<html><b>2</b>'))
    assert (agent_tip['from'], agent_tip['to']) == (switch.CLAUDE_SESSION_SWITCH_NAME + 60,
                                                    switch.CLAUDE_SESSION_SWITCH_NAME + 61)


def test_pin_cell_two_wide_takes_the_gap_between_cross_and_radio():
    """" ⚑ " — three cells between the cross and the radio, a space on each side. Not an emoji:
    the IDE terminal does not draw them."""
    assert strip_ansi(switch._claude_session_switch_pin(False)) == ' ⚑ '
    # An armed move sits on a red background, like the reddening cross — the glyph is the same.
    assert strip_ansi(switch._claude_session_switch_pin(True)) == ' ⚑ '
    assert '\x1b[1;97;41m⚑' in switch._claude_session_switch_pin(True)
    # The color says whether the move is allowed: blue — yes, red — the session is working.
    assert switch.CLAUDE_SESSION_SWITCH_PIN_OK + '⚑' in switch._claude_session_switch_pin(False)
    assert switch.CLAUDE_SESSION_SWITCH_PIN_NO + '⚑' in switch._claude_session_switch_pin(False, busy=True)


# ————— the command line (the core panel entry delegates to it) —————

def test_main_serve_passes_the_port(monkeypatch):
    """`serve` hands the port to the server (the default when none is given) and exits 0."""
    seen = {}
    monkeypatch.setattr(switch, 'claude_session_switch_serve', lambda port: seen.update(port=port))
    assert switch.claude_session_switch_main(['serve', '--port', '8123']) == 0
    assert seen['port'] == 8123
    assert switch.claude_session_switch_main(['serve']) == 0
    assert seen['port'] == switch.CLAUDE_SESSION_SWITCH_PORT


def test_main_table_prints_the_table(monkeypatch, capsys):
    """`table --rows N` prints the built table with the row limit and exits 0."""
    monkeypatch.setattr(switch, 'claude_session_switch_table', lambda rows: f'TABLE {rows}')
    assert switch.claude_session_switch_main(['table', '--rows', '7']) == 0
    assert capsys.readouterr().out == 'TABLE 7\n'


def test_main_to_reports_the_reason_and_the_exit_code(monkeypatch, capsys):
    """`to` prints the refusal reason and exits 1; a successful switch prints 'switched', exits 0."""
    monkeypatch.setattr(switch, 'claude_session_switch_to', lambda session_id: 'not in tmux')
    assert switch.claude_session_switch_main(['to', 's1']) == 1
    assert capsys.readouterr().out == 'not in tmux\n'
    monkeypatch.setattr(switch, 'claude_session_switch_to', lambda session_id: '')
    assert switch.claude_session_switch_main(['to', 's1']) == 0
    assert capsys.readouterr().out == 'switched\n'


# ————— the public short helper (the frozen session surface, docs/ecosystem.md §4.1) —————

def test_switch_short_is_public_and_documented():
    """The truncation helper is a public function with a docstring and a Search line — an extension may import it."""
    assert callable(switch.claude_session_switch_short)
    doc = switch.claude_session_switch_short.__doc__ or ''
    assert doc.strip() and 'Search:' in doc


def test_switch_short_old_private_name_is_the_same_object():
    """The old private name stays as an alias: the callers that imported it before keep working."""
    assert switch._claude_session_switch_short is switch.claude_session_switch_short


def test_switch_short_collapses_whitespace_and_cuts_with_ellipsis():
    """One line of at most `limit` characters: whitespace collapsed, exactly the limit — no cut, over it — an ellipsis."""
    short = switch.claude_session_switch_short
    assert short('  a   b\n c ', 10) == 'a b c'
    assert short('abcdef', 6) == 'abcdef'
    assert short('abcdefg', 6) == 'abcde…'
    assert short('', 5) == ''


def test_table_truncates_names_through_the_public_short(monkeypatch, tmp_path):
    """The table's name cells go through the public name — the frozen name is the working one, not only the alias."""
    monkeypatch.setattr(switch, 'claude_session_switch_short', lambda text, limit: 'SHORT')
    monkeypatch.setattr(switch, 'claude_session_live_list', lambda: [_row()])
    monkeypatch.setattr(switch, 'claude_session_live_orphans', lambda every: [])
    monkeypatch.setattr(switch, 'claude_session_restore_snapshot', lambda every: None)
    monkeypatch.setattr(switch, 'claude_session_close_armed', lambda: set())
    monkeypatch.setattr(switch, 'CLAUDE_SESSION_SWITCH_TITLES', str(tmp_path / 'titles.json'))
    line = strip_ansi(switch.claude_session_switch_table(1).split('\n')[0])
    assert 'SHORT' in line and 'Sessions dashboard' not in line


def _row(**over):
    """A session line with fixed values for checking the geometry of the columns."""
    row = {'pid': 42, 'sessionId': 's1', 'title': 'Sessions dashboard', 'cwd': '/home/user/clacoto',
           'pane': '', 'host': 'PyCharm', 'job': '', 'visible': True, 'status': 'idle', 'ready': False,
           'agents': [{'motor': 2}], 'question': '', 'goal': {}, 'wakeup': {}, 'shells': [], 'kind': 'idle',
           'tokens_in': 1200, 'tokens_out': 345, 'window_in': 8000, 'window_out': 900, 'window_pct': 42,
           'tools': {'runs': 1522, 'finds': 319}, 'account': ''}
    row.update(over)
    return row


def _orphan(**over):
    """An orphan without an owner on screen: the same cells as a session has, but empty."""
    row = {'owner': 's2', 'pid': 43, 'project': 'acme-app', 'title': 'Background motor',
           'state': 'hidden', 'copies': 1, 'agents': []}
    row.update(over)
    return row
