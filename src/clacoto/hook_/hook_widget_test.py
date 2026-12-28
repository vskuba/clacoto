"""The common widget: one approved sample per role, blessed byte for byte.

Search: common hook widget samples, hook_widget_common proof
"""
import os
from pathlib import Path

from clacoto.hook_.hook_widget import hook_widget_common
from clacoto.widget_.widget_proof import widget_proof


def test_common_widget_samples_are_proven():
    """One approved sample per role: gate, show and record, drawn byte for byte."""
    problems = widget_proof(Path(__file__).with_name('widgets'),
                            {'common_gate': _common, 'common_show': _common,
                             'common_record': _common})
    assert problems == []


def test_common_widget_badges_by_role():
    """Badge and tone come from the kind: gate STOPPED, show TOLD AGENT, record NO ANSWER."""
    from clacoto.widget_.widget_terminal import _widget_terminal_plain
    cases = [('find_first', 'gate', '[STOPPED]'),
             ('recipe_show', 'show', '[TOLD AGENT]'),
             ('outcome_draft', 'record', '[NO ANSWER]')]
    for name, kind, badge in cases:
        plain = _widget_terminal_plain(
            __import__('clacoto.widget_.widget_terminal', fromlist=['widget_terminal'])
            .widget_terminal(hook_widget_common(name, kind, 'does it', 'it happened')))
        assert badge in plain.split('\n')[0]
        assert plain.split('\n')[1] == 'it happened'


def test_common_widget_badge_comes_from_the_outcome():
    """With an event and an answer the badge is the outcome's, not the kind's."""
    from clacoto.widget_.widget_terminal import _widget_terminal_plain, widget_terminal
    deny = {'hookSpecificOutput': {'permissionDecision': 'deny'}}
    plain = _widget_terminal_plain(widget_terminal(hook_widget_common(
        'find_first', 'gate', 'does it', 'it happened',
        event='PreToolUse', answer=deny)))
    assert '[DENY]' in plain.split('\n')[0]
    allowed = {'hookSpecificOutput': {'permissionDecision': 'allow'}}
    plain = _widget_terminal_plain(widget_terminal(hook_widget_common(
        'find_first', 'gate', 'does it', 'it happened',
        event='PreToolUse', answer=allowed)))
    assert '[ALLOW]' in plain.split('\n')[0]
    plain = _widget_terminal_plain(widget_terminal(hook_widget_common(
        'outcome_draft', 'record', 'does it', 'it happened',
        event='UserPromptSubmit', answer={})))
    assert '[NO ANSWER]' in plain.split('\n')[0]


def test_common_widget_unknown_kind_falls_back_to_record():
    """An unknown kind shows the record badge, never an exception."""
    from clacoto.widget_.widget_terminal import _widget_terminal_plain, widget_terminal
    widget = hook_widget_common('some_hook', 'weird', 'does it', 'it happened')
    assert '[NO ANSWER]' in _widget_terminal_plain(widget_terminal(widget)).split('\n')[0]
    assert widget.state == ''


def _common(payload):
    if payload.get('silent'):
        from clacoto.widget_.widget import Widget
        return Widget(state='silent', parts=())
    return hook_widget_common(payload.get('name', ''), payload.get('kind', ''),
                              payload.get('does', ''), payload.get('happened', ''),
                              state='common')
