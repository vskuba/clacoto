"""The proof of the twelve core hooks' samples, byte for byte, by file name.

Search: widget proof, sample byte for byte, two step view proof, approved look.
Documentation: widget
"""
from pathlib import Path

from clacoto.hook_.claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_widget
from clacoto.hook_.claude_hook.claude_hook_tool_stats import claude_hook_tool_stats_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_code_review import claude_hook_gate_code_review_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_deploy import claude_hook_gate_deploy_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_find_first import claude_hook_gate_find_first_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_shared_tmp import claude_hook_gate_shared_tmp_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_stray_file import claude_hook_gate_stray_file_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_test_sandbox import claude_hook_gate_test_sandbox_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_exists_check import (
    claude_hook_gate_tool_exists_check_widget)
from clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_shadow import claude_hook_gate_tool_shadow_widget
from clacoto.tool_.outcome.outcome_draft import outcome_draft_widget
from clacoto.tool_.tool_loop_creation import tool_loop_creation_widget
from clacoto.widget_.widget_proof import widget_proof

HERE = Path(__file__).resolve().parents[2] / 'hook_' / 'claude_hook' / 'widgets'
WIDGETS = {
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


def test_the_twelve_core_hook_samples_are_proven():
    """All twelve hooks' speaking and silent samples pass `widget_proof`."""
    assert widget_proof(HERE, WIDGETS) == []
