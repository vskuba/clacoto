"""
Tests of the "same-named twin" checkpoint (`claude_hook_gate_tool_shadow`).

The checkpoint's memory is pointed at `tmp_path` everywhere — the real `~/.cache/` is not
touched. The floors are laid by hand and passed through `roots`: the live repository is never
scanned and the priority is decided by the file tree, not by the machine's `sys.path`.
"""
import pytest

from clacoto.hook_.claude_hook.gate import claude_hook_gate_tool_shadow as gate
from clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_shadow import (claude_hook_gate_tool_shadow_verdict,
                                                           claude_hook_gate_tool_shadow_format)

NOW = 1_800_000_000.0


def test_first_attempt_shows_twin_second_passes(tmp_path):
    """⚠⚠ The law of cancellation: shown once with the twins named, the second attempt goes."""
    seen = tmp_path / 'seen.json'
    proj, lay = _floors(tmp_path)
    where, roots = proj / 'jira_' / 'api.py', [proj, lay]

    verdict = claude_hook_gate_tool_shadow_verdict(where, roots, seen_path=seen, now=NOW)
    assert verdict['block'] is True and verdict['why'] == 'the twins are shown for the first time'
    note = claude_hook_gate_tool_shadow_format(verdict)
    assert 'api.py' in note and 'second attempt' in note and 'hidden' in note

    again = claude_hook_gate_tool_shadow_verdict(where, roots, seen_path=seen, now=NOW)
    assert again['block'] is False and again['why'] == 'the twins were already shown'


def test_the_hidden_side_is_shown_too(tmp_path):
    """The symmetric case: a write to the later floor — the copy will never be imported."""
    seen = tmp_path / 'seen.json'
    proj, lay = _floors(tmp_path)
    (proj / 'jira_' / 'api.py').write_text('A = 1\n', encoding='utf-8')

    verdict = claude_hook_gate_tool_shadow_verdict(lay / 'jira_' / 'api.py', [proj, lay], seen_path=seen, now=NOW)
    assert verdict['block'] is True
    assert verdict['rows'][0]['kind'] == 'module'
    assert verdict['rows'][0]['hidden'] == str(lay / 'jira_' / 'api.py')


def test_living_init_shown_glue_silent(tmp_path):
    """Creating the project's `__init__.py` over the layer's package with code is a loss; over glue is not."""
    seen = tmp_path / 'seen.json'
    lay = tmp_path / 'lay'
    (lay / 'panel_').mkdir(parents=True)
    (lay / 'db_').mkdir()
    (lay / 'panel_' / '__init__.py').write_text('PANEL = True\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    (proj / 'panel_').mkdir(parents=True)
    (proj / 'db_').mkdir(parents=True)
    (lay / 'db_' / '__init__.py').write_text(
        'from pkgutil import extend_path\n__path__ = extend_path(__path__, __name__)\n', encoding='utf-8')

    verdict = claude_hook_gate_tool_shadow_verdict(proj / 'panel_' / '__init__.py', [proj, lay],
                                          seen_path=seen, now=NOW)
    assert verdict['block'] is True and verdict['rows'][0]['kind'] == 'init'
    assert claude_hook_gate_tool_shadow_verdict(proj / 'db_' / '__init__.py', [proj, lay],
                                        seen_path=seen, now=NOW)['why'] == 'no shadow'


def test_quiet_cases(tmp_path):
    """Prose, a twinless file, and blind layer places: the checkpoint does not mix in."""
    seen = tmp_path / 'seen.json'
    proj, lay = _floors(tmp_path)
    roots = [proj, lay]

    assert claude_hook_gate_tool_shadow_verdict(proj / 'jira_' / 'notes.md', roots,
                                        seen_path=seen)['why'] == 'not a package file'
    assert claude_hook_gate_tool_shadow_verdict(proj / 'jira_' / 'brand_new.py', roots,
                                        seen_path=seen)['why'] == 'no shadow'

    deep = tmp_path / 'clacoto' / 'jira_' / 'api.py'            # the layer directory by the segment
    deep.parent.mkdir(parents=True)
    assert claude_hook_gate_tool_shadow_verdict(deep, [deep.parent, lay],
                                        seen_path=seen)['why'] == 'a blind path'
    home = tmp_path / 'home' / '.clacoto' / 'core' / 'jira_' / 'api.py'   # the layer home by the string
    home.parent.mkdir(parents=True)
    assert claude_hook_gate_tool_shadow_verdict(home, [home.parent, lay],
                                        seen_path=seen)['why'] == 'a blind path'


def test_project_clacoto_tools_floor_is_not_blind(tmp_path):
    """The project's own `.clacoto/tools` floor — exactly where the checkpoint must stand."""
    seen = tmp_path / 'seen.json'
    tools = tmp_path / 'proj' / '.clacoto' / 'tools'
    (tools / 'jira_').mkdir(parents=True)
    lay = tmp_path / 'lay'
    (lay / 'jira_').mkdir(parents=True)
    (lay / 'jira_' / 'api.py').write_text('A = 2\n', encoding='utf-8')

    verdict = claude_hook_gate_tool_shadow_verdict(tools / 'jira_' / 'api.py', [tools, lay],
                                           seen_path=seen, now=NOW)
    assert verdict['block'] is True and verdict['rows'][0]['package'] == 'jira_'


def test_twin_moved_away_reopens_the_episode(tmp_path):
    """The hidden copy disappeared — the memory is forgotten, tomorrow's write is shown again."""
    seen = tmp_path / 'seen.json'
    proj, lay = _floors(tmp_path)
    where, roots = proj / 'jira_' / 'api.py', [proj, lay]

    assert claude_hook_gate_tool_shadow_verdict(where, roots, seen_path=seen, now=NOW)['block'] is True
    (lay / 'jira_' / 'api.py').unlink()
    assert claude_hook_gate_tool_shadow_verdict(where, roots, seen_path=seen, now=NOW)['why'] == 'no shadow'
    (lay / 'jira_' / 'api.py').write_text('A = 2\n', encoding='utf-8')
    assert claude_hook_gate_tool_shadow_verdict(where, roots, seen_path=seen, now=NOW)['block'] is True


def test_valve_releases_everything(tmp_path, monkeypatch):
    """The environment valve lets the whole checkpoint through without looking."""
    monkeypatch.setenv(gate.CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS, '1')
    proj, lay = _floors(tmp_path)
    verdict = claude_hook_gate_tool_shadow_verdict(proj / 'jira_' / 'api.py', [proj, lay],
                                           seen_path=tmp_path / 'seen.json')
    assert verdict['block'] is False and 'released' in verdict['why']


def test_the_event_answers_with_a_dict():
    """The shape's contract: minimal and broken events — an answer, never a traceback."""
    event = {'tool_name': 'Write', 'tool_input': {'file_path': '/p/plain_file_never_shadowing.py',
                                                  'content': 'x = 1\n'}}

    assert gate.claude_hook_gate_tool_shadow(event) == {}
    assert gate.claude_hook_gate_tool_shadow({}) == {}
    assert gate.claude_hook_gate_tool_shadow(None) == {}


def test_the_card_says_what_the_wiring_says():
    """The card must agree with hooks.json and the valve the gate reads."""
    assert gate.HOOK['event'] == 'PreToolUse'
    assert gate.HOOK['kind'] == 'gate'
    assert gate.HOOK['valve'] == gate.CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """No valve, no foreign memory place from the environment — the checkpoint looks only at the arguments."""
    monkeypatch.delenv(gate.CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS, raising=False)
    monkeypatch.delenv('CLAUDE_GATE_SPOT_DIR', raising=False)


def _floors(tmp_path, name='jira_'):
    """Project floor and layer floor of the same-named package; the twin on the layer, the write in the project."""
    proj, lay = tmp_path / 'proj', tmp_path / 'lay'
    (proj / name).mkdir(parents=True)
    (lay / name).mkdir(parents=True)
    (lay / name / 'api.py').write_text('A = 2\n', encoding='utf-8')
    return proj, lay
