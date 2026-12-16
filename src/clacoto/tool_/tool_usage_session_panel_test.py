"""The core panel entry: the counts provider is registered before the switch main runs, and the
table built through it carries the `tools` column; standalone the column stays empty.

The integration sandbox puts `~` into a temporary directory with one session file and a real
tools journal; the external mechanics of the live table (tmux, `/proc`, transcripts, extensions)
are doubles, the counts themselves go through the real `tool_usage_session_counts`.
"""
import json
import os
import re

import pytest

import clacoto.claude_.session.claude_session_live as live
import clacoto.claude_.session.claude_session_switch as switch
import clacoto.tool_.tool_usage_session_panel as panel
from clacoto.tool_.tool_usage_session import tool_usage_session_counts


def test_panel_registers_the_provider_before_the_main_runs(monkeypatch):
    """The delegation carries argv and the exit code; the provider is the core's session counts."""
    seen = {}

    def fake_main(argv):
        seen['argv'] = argv
        seen['provider'] = live.claude_session_live_counts_provider()
        return 3

    monkeypatch.setattr(live, '_CLAUDE_SESSION_LIVE_COUNTS_PROVIDER', None)
    monkeypatch.setattr(panel, 'claude_session_switch_main', fake_main)
    assert panel.tool_usage_session_panel(['serve', '--port', '9']) == 3
    assert seen['provider'] is tool_usage_session_counts
    assert seen['argv'] == ['serve', '--port', '9']


def test_panel_table_carries_the_tools_column(panel_sandbox, capsys):
    """End to end: panel entry → provider → switch main → table → live list → journal counts."""
    assert panel.tool_usage_session_panel(['table', '--rows', '5']) == 0
    out = _strip_ansi(capsys.readouterr().out)
    assert '⚒2/3' in out and 'app: New session' in out


def test_standalone_switch_table_works_with_an_empty_tools_column(panel_sandbox, capsys):
    """Without the core entry the panel still builds; the tools column is a gray dash."""
    assert switch.claude_session_switch_main(['table', '--rows', '5']) == 0
    out = _strip_ansi(capsys.readouterr().out)
    assert 'app: New session' in out and '⚒' not in out


@pytest.fixture
def panel_sandbox(tmp_path, monkeypatch):
    """One live session in a temporary `HOME`, a journal with 2 runs and 3 finds of it; no tmux."""
    home = tmp_path / 'home'
    sessions = home / '.claude' / 'sessions'
    sessions.mkdir(parents=True)
    (sessions / '101.json').write_text(json.dumps(
        {'pid': 101, 'sessionId': 's1', 'name': 'app', 'status': 'idle', 'kind': 'interactive',
         'cwd': '/home/u/app', 'statusUpdatedAt': 1}), encoding='utf-8')
    journal = tmp_path / 'usage.jsonl'
    rows = ([{'t': 1, 'kind': 'run', 'name': 'a_.a_x', 'session': 's1', 'project': 'app', 'rc': 0}] * 2
            + [{'t': 1, 'kind': 'find', 'query': 'q', 'session': 's1'}] * 3)
    journal.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    real_exists = os.path.exists

    def exists(path):
        name = str(path)
        return name == '/proc/101' if name.startswith('/proc/') else real_exists(path)

    monkeypatch.setattr(live.os.path, 'exists', exists)
    monkeypatch.setattr(live, '_CLAUDE_SESSION_LIVE_COUNTS_PROVIDER', None)
    monkeypatch.setattr(live, '_CLAUDE_SESSION_LIVE_AGENTS', {})
    monkeypatch.setattr(live, 'claude_plugin_ext', None)
    monkeypatch.setattr(live, 'tmux_panes', lambda: [])
    monkeypatch.setattr(live, 'claude_session_tokens', lambda sessions: {})
    monkeypatch.setattr(live, '_claude_session_live_agents', lambda: {})
    monkeypatch.setattr(live, 'claude_session_host', lambda pid, tmux_session='', c=None: 'PyCharm')
    monkeypatch.setattr(live, 'proc_ps_ancestors', lambda pid, *a: [])
    monkeypatch.setattr(live, 'claude_session_ready_mark', lambda rows, shown: None)
    monkeypatch.setattr(switch, 'claude_plugin_ext', None)
    monkeypatch.setattr(switch, 'claude_session_restore_snapshot', lambda every: None)
    monkeypatch.setattr(switch, 'claude_session_close_armed', lambda: set())
    monkeypatch.setattr(switch, 'claude_session_pin_armed', lambda: set())
    monkeypatch.setattr(switch, 'CLAUDE_SESSION_SWITCH_TITLES', str(tmp_path / 'titles.json'))
    return tmp_path


def _strip_ansi(text: str) -> str:
    """The line text without colors (SGR) and links (OSC 8) — the numbers sit between color codes."""
    return re.sub(r'\x1b\[[0-9;]*m|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)', '', text)
