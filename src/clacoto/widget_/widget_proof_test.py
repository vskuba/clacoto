"""The proof of the two-step base: every sample of four hooks, byte for byte.

Search: widget proof, sample byte for byte, two step view proof, recipe loop find_first code_review widget.
Documentation: widget

After the migration: every sample of all twelve core hooks turns into a widget
with the hook's own `<_module>_widget` function and the drawn text is compared
with the `.ans` file byte for byte. The wording lives in the hooks, not here.
The empty samples are checked as "no parts": a silent hook says nothing, and a
widget without parts prints nothing.
"""

import json
from pathlib import Path

import pytest

from clacoto.hook_.claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_widget
from clacoto.hook_.claude_hook.claude_hook_tool_stats import claude_hook_tool_stats_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_code_review import claude_hook_gate_code_review_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_deploy import claude_hook_gate_deploy_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_find_first import claude_hook_gate_find_first_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_shared_tmp import claude_hook_gate_shared_tmp_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_stray_file import (
    claude_hook_gate_stray_file_stop_widget, claude_hook_gate_stray_file_widget)
from clacoto.hook_.claude_hook.gate.claude_hook_gate_test_sandbox import claude_hook_gate_test_sandbox_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_exists_check import (
    claude_hook_gate_tool_exists_check_widget)
from clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_shadow import claude_hook_gate_tool_shadow_widget
from clacoto.tool_.outcome.outcome_draft import outcome_draft_widget
from clacoto.tool_.tool_loop_creation import tool_loop_creation_widget
from clacoto.widget_.widget import Widget
from clacoto.widget_.widget_plain import widget_plain
from clacoto.widget_.widget_terminal import widget_terminal


ROOT = Path(__file__).resolve().parents[1] / 'hook_' / 'claude_hook'
CONTRACT = json.loads((ROOT / 'hook_widgets.json').read_text(encoding='utf-8'))
HOOKS = ('find_first', 'tool_exists', 'tool_shadow', 'code_review', 'shared_tmp',
         'test_sandbox', 'deploy', 'stray_file', 'recipe_show', 'loop', 'outcome', 'tool_stats')
SAMPLES = [
    (hook['id'], sample)
    for hook in CONTRACT['hooks']
    if hook['id'] in HOOKS
    for sample in hook['samples']
]


def _sample_ids():
    return [f'{hook_id}-{sample["id"]}' for hook_id, sample in SAMPLES]


def test_proof_covers_every_sample_of_the_twelve_hooks():
    """The proof lists all 85 samples of the twelve core hooks."""
    assert len(SAMPLES) == 85


@pytest.mark.parametrize(('hook_id', 'sample'), SAMPLES, ids=_sample_ids())
def test_sample_draws_byte_for_byte(hook_id, sample):
    """The widget of one sample draws exactly the bytes of its .ans file."""
    payload = json.loads((ROOT / sample['input']).read_text(encoding='utf-8'))
    expected = (ROOT / sample['golden']).read_bytes().decode('utf-8')
    widget = _widget_for(hook_id, payload)
    if not expected:
        assert widget.parts == (), f'{hook_id}-{sample["id"]}: a silent hook has no parts'
        return
    color = payload['color'] if 'color' in payload else False
    assert widget_terminal(widget, color=color) == expected
    assert '\x1b' not in widget_plain(widget)


_WIDGETS = {
    'find_first': claude_hook_gate_find_first_widget,
    'tool_exists': claude_hook_gate_tool_exists_check_widget,
    'tool_shadow': claude_hook_gate_tool_shadow_widget,
    'code_review': claude_hook_gate_code_review_widget,
    'shared_tmp': claude_hook_gate_shared_tmp_widget,
    'test_sandbox': claude_hook_gate_test_sandbox_widget,
    'deploy': claude_hook_gate_deploy_widget,
    'stray_file': claude_hook_gate_stray_file_widget,
    'recipe_show': claude_hook_recipe_show_widget,
    'loop': tool_loop_creation_widget,
    'outcome': outcome_draft_widget,
    'tool_stats': claude_hook_tool_stats_widget,
}


def _widget_for(hook_id: str, payload: dict) -> Widget:
    """Turn one sample input into a Widget, with the hook's own widget function."""
    if hook_id == 'stray_file' and 'fresh' in payload:
        return claude_hook_gate_stray_file_stop_widget(payload)
    return _WIDGETS[hook_id](payload)


