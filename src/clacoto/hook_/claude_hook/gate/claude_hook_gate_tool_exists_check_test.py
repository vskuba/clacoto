"""
Tests of the "first look whether this is already in the common layer" checkpoint
(`claude_hook_gate_tool_exists_check`).

The checkpoint's memory is pointed everywhere at `tmp_path`: the real `~/.cache/` is not
touched in the tests. The marks (`tool_instead`) are stubbed almost everywhere — otherwise each test
would spend a second and a half building the layer's inventory; one test calls it for real, to
check that the checkpoint really stands on the marks, not on a stub.
"""
import json
from pathlib import Path

import pytest

from clacoto.hook_.claude_hook.gate import claude_hook_gate_tool_exists_check as gate
from clacoto.hook_.claude_hook.gate.claude_hook_gate import CLAUDE_HOOK_GATE_SEEN_FOR
from clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_exists_check import (claude_hook_gate_tool_exists_check_verdict,
                                                             claude_hook_gate_tool_exists_check_format)
from clacoto.tool_ import tool_instead as instead_core

NOW = 1_800_000_000.0

# Where the checkpoint has the right to write: a neutral path outside the blind places.
FILE = '/repo/app/send.py'

# Code with the browser mark and without it.
CODE_WITH_MARK = 'import playwright\npage.goto(url)\n'
CODE_CLEAN = 'def add(a, b):\n    return a + b\n'

# The `tool_instead`-shape candidate — the stub returns it instead of the layer inventory.
CANDIDATES = [{'mark': 'page script screenshot login', 'line': 'import playwright',
               'tools': [{'where': 'web_/web_drive_page.py', 'name': 'web_drive_page',
                          'summary': 'Run the script on a live page.'}]}]


class TestWhatItWatches:
    """Written Fields — the tests of it."""
    """What It Watches — the tests of it."""
    def test_clean_code_passes(self, tmp_path, _stub_marks):
        """Clean code passes."""
        got = _check(tmp_path, code=CODE_CLEAN)

        assert got['block'] is False
        assert got['found'] == []
        assert got['why'] == 'no marks'

    @pytest.mark.parametrize('path', ['/repo/README.md', '/repo/notes.txt',
                                      '/repo/config.json', '/repo/index.html', '/repo/app'])
    def test_prose_is_not_code(self, tmp_path, _stub_marks, path):
        """Prose is not code."""
        got = _check(tmp_path, path=path)

        assert got['block'] is False
        assert got['why'] == 'not code'
        assert _stub_marks == []                     # ⚠ the inventory for prose is not called

    @pytest.mark.parametrize('suffix', ['.py', '.sh', '.sql', '.js'])
    def test_scripts_are_code(self, tmp_path, _stub_marks, suffix):
        """Scripts are code."""
        assert _check(tmp_path, path=f'/repo/app/run{suffix}')['block'] is True

    def test_no_path_is_not_code(self, tmp_path, _stub_marks):
        """No path is not code."""
        assert _check(tmp_path, path=None)['block'] is False

    @pytest.mark.parametrize('path', [
        '/repo/clacoto/tool_/x.py',              # the common layer
        '/repo/scratchpad/x.py',                    # drafts
        '/repo/app/.venv/lib/site.py',              # foreign code in the sandbox
        '/repo/web/node_modules/lib.js',
        '/repo/db/migrations/0001_init.py',         # own commit
        str(Path(gate.__file__).resolve().parent / 'x.py'),   # ⚠⚠ the checkpoint's own home
    ])
    def test_blind_paths_pass(self, tmp_path, _stub_marks, path):
        """Blind paths pass."""
        got = _check(tmp_path, path=path)

        assert got['block'] is False
        assert got['why'] == 'a blind path'
        assert _stub_marks == []                     # ⚠⚠ marks are not searched for in itself

    def test_valve_passes(self, tmp_path, monkeypatch):
        """Valve passes."""
        monkeypatch.setenv(gate.CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS, '1')
        got = _check(tmp_path)

        assert got['block'] is False
        assert gate.CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS in got['why']


class TestItHoldsOnlyOnce:
    """It Holds Only Once — the tests of it."""
    def test_first_attempt_is_cancelled(self, tmp_path, _stub_marks):
        """First attempt is cancelled."""
        got = _check(tmp_path)

        assert got['block'] is True
        assert got['why'] == 'the candidates are shown for the first time'
        assert got['found'] == CANDIDATES

    def test_second_attempt_passes(self, tmp_path, _stub_marks):
        """Second attempt passes."""
        assert _check(tmp_path)['block'] is True
        again = _check(tmp_path)

        assert again['block'] is False
        assert again['why'] == 'the candidates were already shown'
        assert again['found'] == CANDIDATES         # the candidates are attached to the pass too

    def test_memory_is_written_by_check_itself(self, tmp_path, _stub_marks):
        """⚠⚠ The memory is written by the checkpoint itself: if the caller forgets — it will stand to the death."""
        _check(tmp_path)
        record = _memory(tmp_path)[FILE]

        assert record['asks'] == 1
        assert record['at'] == NOW

    def test_other_files_keep_being_asked(self, tmp_path, _stub_marks):
        """Other files keep being asked."""
        assert _check(tmp_path, path=FILE)['block'] is True
        assert _check(tmp_path, path='/repo/app/other.py')['block'] is True

    def test_memory_expires_after_a_day(self, tmp_path, _stub_marks):
        """After a day the same file is cancelled one more time — the episode starts over."""
        assert _check(tmp_path)['block'] is True
        assert _check(tmp_path)['block'] is False
        assert _check(tmp_path, now=NOW + CLAUDE_HOOK_GATE_SEEN_FOR + 60)['block'] is True

    def test_forgotten_when_markers_leave(self, tmp_path, _stub_marks):
        """The episode is closed (no more marks) — tomorrow the same write is cancelled again."""
        assert _check(tmp_path)['block'] is True
        assert _check(tmp_path, code=CODE_CLEAN)['block'] is False
        assert _memory(tmp_path) == {}              # the episode is dropped, not expired
        assert _check(tmp_path)['block'] is True


class TestWhatItSays:
    """What It Says — the tests of it."""
    def test_silent_when_passing(self):
        """Silent when passing."""
        assert claude_hook_gate_tool_exists_check_format({'block': False, 'found': []}) == ''

    def test_shows_candidates_and_way_out(self):
        """Shows candidates and way out."""
        said = claude_hook_gate_tool_exists_check_format({'block': True, 'found': CANDIDATES})

        assert 'write is cancelled' in said
        assert 'web_/web_drive_page.py:web_drive_page' in said
        assert 'tool_find' in said                  # ⚠ the way out in words is shown too
        assert 'repeat the write' in said           # ⚠ it is said that the repeat will pass


class TestWrittenFields:
    @pytest.mark.parametrize('tool_input, where, code', [
        ({'file_path': '/p/a.py', 'content': 'new whole file'}, '/p/a.py', 'new whole file'),
        # ⚠ For Edit — the new piece, not the old: otherwise an edit of any line in an old
        # file would be cancelled because of a mark in the old code.
        ({'file_path': '/p/a.py', 'old_string': 'import playwright', 'new_string': 'fixed'},
         '/p/a.py', 'fixed'),
        ({'notebook_path': '/p/n.ipynb', 'new_source': 'import playwright'},
         '/p/n.ipynb', 'import playwright'),
        # `MultiEdit` writes a batch to one file: the pieces of `edits` go as the written text.
        ({'file_path': '/p/a.py', 'edits': [{'old_string': 'x', 'new_string': 'a'},
                                            {'old_string': 'y', 'new_string': 'b'}]},
         '/p/a.py', 'a\nb'),
        ({}, '', ''),
        ({'file_path': '/p/a.py'}, '/p/a.py', ''),
    ])
    def test_written(self, tool_input, where, code):
        """Written."""
        assert gate._written({'tool_input': tool_input}) == (where, code)

    def test_written_without_input(self):
        """Written without input."""
        assert gate._written({}) == ('', '')


class TestHookView:
    """The hook function on the event: the default memory is in tmp too."""


    def test_first_write_denied_second_allowed(self, _stub_marks):
        """First write denied second allowed."""
        event = {'tool_name': 'Write', 'tool_input': {'file_path': FILE, 'content': CODE_WITH_MARK}}

        answer = gate.claude_hook_gate_tool_exists_check(event)
        assert answer['permissionDecision'] == 'deny'
        assert 'write is cancelled' in answer['permissionDecisionReason']
        assert gate.claude_hook_gate_tool_exists_check(event) == {}

    def test_prose_silent(self, _stub_marks):
        """Prose silent."""
        event = {'tool_name': 'Write', 'tool_input': {'file_path': '/p/README.md',
                                                      'content': CODE_WITH_MARK}}

        assert gate.claude_hook_gate_tool_exists_check(event) == {}

    def test_broken_event_answers_silently(self, _stub_marks):
        """The shape's contract: an event without the keys is an answer, never a traceback."""
        assert gate.claude_hook_gate_tool_exists_check({}) == {}
        assert gate.claude_hook_gate_tool_exists_check(None) == {}

    def test_the_card_says_what_the_wiring_says(self):
        """The card must agree with hooks.json and the valve the gate reads."""
        assert gate.HOOK['event'] == 'PreToolUse'
        assert gate.HOOK['kind'] == 'gate'
        assert gate.HOOK['valve'] == gate.CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS

    @pytest.fixture(autouse=True)
    def _seen_in_tmp(self, tmp_path, monkeypatch):
        monkeypatch.setattr(gate, 'CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN', _seen(tmp_path))


class TestRealMarks:
    """Real Marks — the tests of it."""
    def test_browser_script_finds_real_candidate(self, tmp_path):
        """The checkpoint stands on the real `tool_instead` marks, not on a stub."""
        got = _check(tmp_path, code=CODE_WITH_MARK)

        assert got['block'] is True
        assert any('web_' in tool['where'] for one in got['found'] for tool in one['tools'])


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """No valve, no foreign memory place from the environment — the checkpoint looks only at the arguments."""
    monkeypatch.delenv(gate.CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS, raising=False)
    monkeypatch.delenv('CLAUDE_GATE_SPOT_DIR', raising=False)


@pytest.fixture
def _stub_marks(monkeypatch):
    """`tool_instead` as a stub: a finding — if the code has a mark word."""
    calls = []

    def fake(code, root=None):
        calls.append(code)

        return CANDIDATES if 'playwright' in str(code) else []

    monkeypatch.setattr(instead_core, 'tool_instead', fake)     # the core: the hook holds no core name

    return calls


def _seen(tmp_path) -> Path:
    return tmp_path / 'seen.json'


def _check(tmp_path, path=FILE, code=CODE_WITH_MARK, now=NOW) -> dict:
    return claude_hook_gate_tool_exists_check_verdict(path, code, seen_path=_seen(tmp_path), now=now)


def _memory(tmp_path) -> dict:
    return json.loads(_seen(tmp_path).read_text(encoding='utf-8'))

