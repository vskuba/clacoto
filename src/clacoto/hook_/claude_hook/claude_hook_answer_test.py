"""Tests of the shared hook answer: the event shapes, the details, the failure look."""
from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import (
    claude_hook_gate_answer, claude_hook_gate_answer_failure_widget)
from clacoto.widget_.widget_message import widget_message
from clacoto.widget_.widget_plain import widget_plain


def test_pre_tool_use_deny_is_full_text_in_reason_three_lines_in_system_message():
    """PreToolUse: the agent gets the full text, the person only the three lines."""
    answer = claude_hook_gate_answer('PreToolUse', _widget(), 'the full agent text')
    assert answer['permissionDecision'] == 'deny'
    assert answer['permissionDecisionReason'] == 'the full agent text'
    head = answer['systemMessage'].splitlines()[0]
    assert '[STOPPED]' in head and '"report_build.py"' in head
    assert 'the full agent text' not in answer['systemMessage']


def test_post_tool_use_has_no_block_and_additional_context():
    """PostToolUse: no decision: block — the full text rides additionalContext."""
    answer = claude_hook_gate_answer('PostToolUse', _widget(), 'the full agent text')
    assert answer == {'additionalContext': 'the full agent text',
                      'systemMessage': answer['systemMessage']}
    assert 'decision' not in answer and 'reason' not in answer
    assert 'the full agent text' not in answer['systemMessage']


def test_stop_reason_is_three_lines_then_details_full_text_in_additional_context():
    """Stop: reason = three lines, a blank line, dim details; full text in additionalContext."""
    answer = claude_hook_gate_answer('Stop', _widget(), 'the full agent text',
                                     details='the dim details')
    assert answer['decision'] == 'block'
    assert answer['additionalContext'] == 'the full agent text'
    lines = answer['reason'].splitlines()
    assert '[STOPPED]' in lines[0] and '"report_build.py"' in lines[0]
    assert 'no tool search in the last hour' in lines[1]
    assert lines[2].startswith('\x1b[38;5;75m→ cct find "…"')
    assert lines[3] == ''
    assert 'the dim details' in lines[4]


def test_stop_without_details_is_just_the_three_lines():
    """Stop without details: the reason is the three lines alone."""
    answer = claude_hook_gate_answer('Stop', _widget(), 'the full agent text')
    assert len(answer['reason'].splitlines()) == 3
    assert answer['additionalContext'] == 'the full agent text'


def test_answer_follows_no_color_rule(monkeypatch):
    """Under NO_COLOR the systemMessage has no escape, the badge stays [BADGE]."""
    monkeypatch.setenv('NO_COLOR', '1')
    answer = claude_hook_gate_answer('PreToolUse', _widget(), 'text')
    assert '\x1b' not in answer['systemMessage']
    assert answer['systemMessage'].splitlines()[0] == \
        'SEARCH FIRST  [STOPPED]  "report_build.py"'


def test_failure_widget_names_the_short_hook_and_the_error_type():
    """The broken hook: short name as subject, only the error type as why."""
    widget = claude_hook_gate_answer_failure_widget(
        {'func': 'claude_hook_gate_deploy', 'error': 'RuntimeError: sample failure',
         'kind': 'crash'})
    assert widget.state == 'failure'
    assert widget_plain(widget) == (
        'HOOK  [BROKEN]  "deploy"\n'
        'the check was skipped: RuntimeError')


def test_failure_widget_shortens_other_func_prefixes():
    """A non-gate func drops the claude_hook_ prefix too."""
    widget = claude_hook_gate_answer_failure_widget(
        {'func': 'claude_hook_recipe_show', 'error': 'ValueError: bad'})
    assert widget_plain(widget).splitlines()[0] == 'HOOK  [BROKEN]  "recipe_show"'


def _widget():
    return widget_message('SEARCH FIRST', 'STOPPED', 'bad', 'report_build.py',
                          'no tool search in the last hour', 'cct find "…"')


