"""Own badges of recipe_show and loop: rewording and switching off in place.

Search: own badges tests, recipe_show badge override, loop badge override.
"""
import json
from pathlib import Path

import pytest

from clacoto.widget_.widget_terminal import widget_terminal


def _load(name):
    here = Path(__file__).resolve().parent / 'claude_hook' / 'widgets'
    return json.loads((here / name).read_text(encoding='utf-8'))


def _plain(widget, color=True):
    return widget_terminal(widget, color=color)


def _set(monkeypatch, value):
    import clacoto_tools.config_.config_setting as cfg
    monkeypatch.setattr(cfg, 'config_setting_get', lambda key, default=None: value)


def test_loop_badge_rewords_and_switches_off(monkeypatch):
    """hooks.badges rewords CREATE; hooks.outcomes_off silences the nudge."""
    from clacoto.tool_.tool_loop_creation import tool_loop_creation_widget
    payload = _load('loop_auto-create.json')
    assert '[CREATE]' in _plain(tool_loop_creation_widget(payload))
    _set(monkeypatch, {'Stop': {'create': {'word': 'MAKE IT', 'colour': 'blue'}}})
    text = _plain(tool_loop_creation_widget(payload))
    assert '[MAKE IT]' in text and '[CREATE]' not in text
    _set(monkeypatch, [{'hook': 'clacoto/loop', 'event': 'Stop', 'outcome': 'create'}])
    assert tool_loop_creation_widget(payload).state == 'silent'


def test_recipe_show_badge_rewords_and_switches_off(monkeypatch):
    """hooks.badges rewords FOUND; outcomes_off hides only that verdict's blocks."""
    from clacoto.hook_.claude_hook.claude_hook_recipe_show import \
        claude_hook_recipe_show_widget
    payload = _load('recipe_show_found.json')
    assert '[FOUND]' in _plain(claude_hook_recipe_show_widget(payload))
    _set(monkeypatch, {'PostToolUse': {'confident': {'word': 'HIT', 'colour': 'blue'}}})
    text = _plain(claude_hook_recipe_show_widget(payload))
    assert '[HIT]' in text and '[FOUND]' not in text
    _set(monkeypatch, [{'hook': 'clacoto/recipe_show', 'event': 'PostToolUse',
                        'outcome': 'confident'}])
    assert claude_hook_recipe_show_widget(payload).state == 'silent'
    assert _plain(claude_hook_recipe_show_widget(payload)) == ''
