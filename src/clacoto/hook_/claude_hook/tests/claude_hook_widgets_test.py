"""Proof of the approved core hook looks: one sample family per hook, declared by file name.

Every sample is `widgets/<hook id>_<state>.json` beside its expected draw `.ans`; the single
silent sample is `<hook id>_silent.json` with an empty `.ans`. `widget_proof` checks the file
names, the widget states, the exact bytes and that every hook has both a speaking and a silent
sample. The owner-approved three-step recipe and the old data without bars are still named here.

Search: hook widgets proof test, approved terminal output, hook sample file names
"""
import json
from pathlib import Path

from clacoto.hook_.claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_widget
from clacoto.hook_.claude_hook.claude_hook_tool_stats import claude_hook_tool_stats_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_code_review import claude_hook_gate_code_review_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_deploy import claude_hook_gate_deploy_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_find_first import claude_hook_gate_find_first_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_retro_out import claude_hook_gate_retro_out_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_shared_tmp import claude_hook_gate_shared_tmp_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_stray_file import claude_hook_gate_stray_file_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_test_sandbox import claude_hook_gate_test_sandbox_widget
from clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_exists_check import (
    claude_hook_gate_tool_exists_check_widget)
from clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_shadow import claude_hook_gate_tool_shadow_widget
from clacoto.tool_.outcome.outcome_draft import outcome_draft_widget
from clacoto.tool_.tool_loop_creation import tool_loop_creation_widget
from clacoto.widget_.widget_proof import widget_proof

HERE = Path(__file__).resolve().parent.parent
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
    'retro_out': claude_hook_gate_retro_out_widget,
}


def test_the_thirteen_core_hook_samples_are_proven():
    """All thirteen hooks' speaking and silent samples pass `widget_proof`; the old-data sample stays named."""
    assert widget_proof(HERE / 'widgets', WIDGETS) == []
    primary = json.loads((HERE / 'widgets' / 'recipe_show_mixed-chain.json').read_text(encoding='utf-8'))
    steps = primary['shown'][0]['steps']
    assert [step['text'] for step in steps] == [
        'take a screenshot of a page', 'query the stage database', 'translate a poem into Klingon']
    assert [step['verdict'] for step in steps] == ['confident', 'confident', 'none']
    old_data = json.loads((HERE / 'widgets' / 'recipe_show_old-data.json').read_text(encoding='utf-8'))
    choices = old_data['shown'][0]['steps'][0]['choices']
    assert choices and all('weight' not in row and 'confidence' not in row for row in choices)
