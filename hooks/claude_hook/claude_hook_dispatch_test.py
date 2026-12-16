"""
Tests for the hook dispatcher: one stdin per group, the order of checks, "first find
takes", one stumble does not silence the group, and the table does not drift from the checkpoint.

The real checkpoint modules, with only their answering function swapped: the wiring is checked —
whom the dispatcher calls, in what order, and what it does with the answer — not the subject
of each checkpoint; those have their own tests.
"""
import json
import subprocess
import sys
from pathlib import Path

import claude_hook.claude_hook_dispatch as dispatch
import claude_hook.claude_hook_recipe_show as recipe_show
import claude_hook.claude_hook_tool_usage as tool_usage
import claude_hook.gate.claude_hook_gate_deploy as deploy
import claude_hook.gate.claude_hook_gate_find_first as find_first
import claude_hook.gate.claude_hook_gate_stray_file as stray_file
import claude_hook.gate.claude_hook_gate_tool_exists_check as tool_exists
import claude_hook.gate.claude_hook_gate_tool_shadow as tool_shadow

BASH = {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': '.'}
WRITE = {'tool_name': 'Edit', 'tool_input': {'file_path': 'a.py'}, 'cwd': '.'}


def test_groups_cover_grouped_hooks_of_the_table():
    """Every grouped hook of the project_setup table stands in its group — and the other way round."""
    from clacoto.project.project_setup import PROJECT_SETUP_HOOKS

    table = {(spec['group'], spec['file']) for spec in PROJECT_SETUP_HOOKS if spec.get('group')}
    wired = {(group, dispatch.CLAUDE_HOOK_DISPATCH_CHECKS[name]['file'])
             for group, names in dispatch.CLAUDE_HOOK_DISPATCH_GROUPS.items() for name in names}

    assert table == wired


def test_check_tools_match_their_own_gate():
    """The tools in the dispatcher table — the same as the checkpoint itself: the wiring does not widen or narrow."""
    assert dispatch.CLAUDE_HOOK_DISPATCH_CHECKS['find_first']['tools'] \
        == find_first.CLAUDE_HOOK_GATE_FIND_FIRST_TOOLS
    assert dispatch.CLAUDE_HOOK_DISPATCH_CHECKS['tool_exists']['tools'] \
        == tool_exists.CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_TOOLS
    assert dispatch.CLAUDE_HOOK_DISPATCH_CHECKS['tool_shadow']['tools'] \
        == tool_shadow.CLAUDE_HOOK_GATE_TOOL_SHADOW_TOOLS
    assert dispatch.CLAUDE_HOOK_DISPATCH_CHECKS['deploy']['tools'] \
        == deploy.CLAUDE_HOOK_GATE_DEPLOY_TOOLS
    assert dispatch.CLAUDE_HOOK_DISPATCH_CHECKS['stray_file']['tools'] \
        == stray_file.CLAUDE_HOOK_GATE_STRAY_FILE_TOOLS


def test_first_note_blocks_and_silences_the_rest(monkeypatch, capsys):
    """The first find cancels the call; the rest of the checks are not called: Claude does not listen twice."""
    calls = []
    # `find_first` is of the new shape already — it answers with an object, not with a find.
    monkeypatch.setattr(find_first, 'claude_hook_gate_find_first',
                        lambda data: calls.append('find') or
                        {'permissionDecision': 'deny', 'permissionDecisionReason': 'found before'})
    monkeypatch.setattr(deploy, 'claude_hook_gate_deploy', lambda data: calls.append('deploy') or {})

    assert dispatch.claude_hook_dispatch_run('pre-bash', BASH) == 2
    assert calls == ['find']
    assert 'found before' in capsys.readouterr().err


def test_second_check_speaks_when_first_is_silent(monkeypatch, capsys):
    """A silent first is no ground for the second to be silent: check after check, while the group lives."""
    monkeypatch.setattr(find_first, 'claude_hook_gate_find_first', lambda data: {})
    monkeypatch.setattr(deploy, 'claude_hook_gate_deploy',
                        lambda data: {'permissionDecision': 'deny',
                                      'permissionDecisionReason': 'rollout stopped'})

    assert dispatch.claude_hook_dispatch_run('pre-bash', BASH) == 2
    assert 'rollout stopped' in capsys.readouterr().err


MULTI = {'tool_name': 'MultiEdit',
         'tool_input': {'file_path': 'a.py', 'edits': [{'old_string': 'x', 'new_string': 'y'}]},
         'cwd': '.'}


def test_multiedit_reaches_every_pre_write_gate(monkeypatch):
    """`MultiEdit` in the matcher is no decoration: the gates read its `file_path`, the checkpoint also its `edits`.

    Search: multiedit handled as edit-like input by gates
    """
    calls = []
    monkeypatch.setattr(find_first, 'claude_hook_gate_find_first', lambda data: calls.append('find') or {})
    monkeypatch.setattr(tool_exists, 'claude_hook_gate_tool_exists_check',
                        lambda data: calls.append('exists') or {})
    monkeypatch.setattr(tool_shadow, 'claude_hook_gate_tool_shadow', lambda data: calls.append('shadow') or {})

    assert dispatch.claude_hook_dispatch_run('pre-write', MULTI) == 0
    assert calls == ['find', 'exists', 'shadow']


def test_two_shows_answer_with_one_json(monkeypatch, capsys):
    """One process — one JSON on stdout: the remarks of both shows come merged into a single object.

    Search: one merged json per hook call, dispatch shows joined
    """
    monkeypatch.setattr(recipe_show, 'claude_hook_recipe_show', lambda data: {'systemMessage': 'first hint'})
    monkeypatch.setattr(tool_usage, 'claude_hook_tool_usage', lambda data: {'systemMessage': 'second hint'})

    assert dispatch.claude_hook_dispatch_run('post-bash', BASH) == 0

    out = capsys.readouterr().out

    assert out.count('\n') == 1, 'one answer object per call'
    assert json.loads(out)['systemMessage'] == 'first hint\nsecond hint'


def test_checks_run_in_table_order(monkeypatch):
    """The order of checks in a group — the table's order: "search first", "is there a ready one", then the twins."""
    calls = []
    monkeypatch.setattr(find_first, 'claude_hook_gate_find_first', lambda data: calls.append('find') or {})
    monkeypatch.setattr(tool_exists, 'claude_hook_gate_tool_exists_check',
                        lambda data: calls.append('exists') or {})
    monkeypatch.setattr(tool_shadow, 'claude_hook_gate_tool_shadow',
                        lambda data: calls.append('shadow') or {})

    assert dispatch.claude_hook_dispatch_run('pre-write', WRITE) == 0
    assert calls == ['find', 'exists', 'shadow']


def test_other_tool_passes_without_touching_checks(monkeypatch):
    """Not their tool — no check of the group is called, silently and with a zero."""
    def _never(data):
        raise AssertionError('should not have been called')

    monkeypatch.setattr(find_first, 'claude_hook_gate_find_first', _never)
    monkeypatch.setattr(tool_exists, 'claude_hook_gate_tool_exists_check', _never)
    monkeypatch.setattr(tool_shadow, 'claude_hook_gate_tool_shadow', _never)
    monkeypatch.setattr(deploy, 'claude_hook_gate_deploy', _never)
    monkeypatch.setattr(stray_file, 'claude_hook_gate_stray_file', _never)

    assert dispatch.claude_hook_dispatch_run('pre-bash', {'tool_name': 'Read'}) == 0
    assert dispatch.claude_hook_dispatch_run('pre-write', {'tool_name': 'Read'}) == 0


def test_broken_check_does_not_silence_the_group(monkeypatch, capsys):
    """One check's stumble — a line in stderr, the group goes on; silence from breakage is not allowed."""
    def _boom(data):
        raise RuntimeError('check broke down')

    monkeypatch.setattr(find_first, 'claude_hook_gate_find_first', _boom)
    monkeypatch.setattr(deploy, 'claude_hook_gate_deploy',
                        lambda data: {'permissionDecision': 'deny',
                                      'permissionDecisionReason': 'the second spoke'})

    assert dispatch.claude_hook_dispatch_run('pre-bash', BASH) == 2

    err = capsys.readouterr().err
    assert 'check broke down' in err and 'the second spoke' in err


def test_broken_module_still_passes_group(monkeypatch, capsys):
    """A checkpoint you cannot even import — the same fate: stderr and the next checks."""
    monkeypatch.setitem(dispatch.CLAUDE_HOOK_DISPATCH_CHECKS, 'deploy',
                        {'file': 'hooks/claude_hook/gate/claude_hook_gate_deploy.py',
                         'module': 'no_such_module_zz9', 'look': '_look', 'tools': ('Bash',)})
    monkeypatch.setattr(find_first, 'claude_hook_gate_find_first', lambda data: {})

    assert dispatch.claude_hook_dispatch_run('pre-bash', BASH) == 0
    assert 'gate "deploy" failed, call allowed' in capsys.readouterr().err


def test_post_bash_checks_never_block(monkeypatch):
    """The post group has nothing to cancel: neither show nor journal give finds and do not block."""
    monkeypatch.setattr(recipe_show, 'claude_hook_recipe_show', lambda data: {})
    # The journal hook is of the new shape already — it answers with an object, not with a find.
    monkeypatch.setattr(tool_usage, 'claude_hook_tool_usage', lambda data: {})

    assert dispatch.claude_hook_dispatch_run('post-bash', BASH) == 0


def test_a_hook_of_the_new_shape_blocks_by_its_answer(monkeypatch, capsys):
    """`func` in the table — the group reads the answer object: a block lives in its keys.

    Search: dispatch of both hook shapes, block keys of the answer object
    """
    monkeypatch.setattr(recipe_show, 'claude_hook_recipe_show', lambda data: {})
    monkeypatch.setattr(tool_usage, 'claude_hook_tool_usage',
                        lambda data: {'decision': 'block', 'reason': 'the journal says no'})

    assert dispatch.claude_hook_dispatch_run('post-bash', BASH) == 2
    assert 'the journal says no' in capsys.readouterr().err


def test_a_hook_of_the_new_shape_says_without_blocking(monkeypatch, capsys):
    """`systemMessage` of a show hook reaches stdout as JSON, and the call still goes through."""
    monkeypatch.setattr(recipe_show, 'claude_hook_recipe_show', lambda data: {})
    monkeypatch.setattr(tool_usage, 'claude_hook_tool_usage',
                        lambda data: {'systemMessage': 'a recipe would fit here'})

    assert dispatch.claude_hook_dispatch_run('post-bash', BASH) == 0

    got = capsys.readouterr()

    assert got.err == ''
    assert json.loads(got.out)['systemMessage'] == 'a recipe would fit here'


def test_main_reads_stdin_once(monkeypatch, capsys):
    """That is what the whole thing was for: the pipe is read once for the whole group."""
    reads = []

    class _Stdin:
        def read(self):
            reads.append(1)

            return json.dumps(BASH)

    monkeypatch.setattr(sys, 'stdin', _Stdin())
    monkeypatch.setattr(find_first, 'claude_hook_gate_find_first', lambda data: {})
    monkeypatch.setattr(deploy, 'claude_hook_gate_deploy', lambda data: {})

    assert dispatch._main(['pre-bash']) == 0
    assert len(reads) == 1


def test_main_without_group_passes_with_note(capsys):
    """A command without a group — a pass with a hint: a mis-written hook must not silence the work."""
    assert dispatch._main([]) == 0
    assert 'usage' in capsys.readouterr().err


def test_cli_unknown_group_passes(capsys):
    """Live run: an unknown group — code 0 and a line in stderr, stdin does not matter."""
    got = subprocess.run([sys.executable, str(Path(dispatch.__file__)), 'bogus-group-zz'],
                         input=json.dumps(BASH), capture_output=True, text=True, check=False)

    assert got.returncode == 0 and 'is unknown' in got.stderr