"""Proof of the approved core hook looks: one sample family per hook, declared by file name.

Every sample is `widgets/<hook id>_<state>.json` beside its expected draw `.ans`; the single
silent sample is `<hook id>_silent.json` with an empty `.ans`. `widget_proof` checks the file
names, the widget states, the exact bytes and that every hook has both a speaking and a silent
sample, and proves each sample's `prompt` against the agent text its hook builds for the same
payload. The core additionally demands a `prompt` on every sample of a state that speaks to the
agent — the loop and outcome prompts, whose modules build no sample text, are matched here
against the texts their hooks really build. The owner-approved three-step recipe and the old
data without bars are still named here.

Search: hook widgets proof test, approved terminal output, hook sample file names
"""
import json
from pathlib import Path

from clacoto.hook_.claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_widget
from clacoto.hook_.claude_hook.claude_hook_tool_stats import claude_hook_tool_stats_widget
from clacoto.hook_.claude_hook.claude_hook_code_review import claude_hook_code_review_widget
from clacoto.hook_.claude_hook.claude_hook_deploy import claude_hook_deploy_widget
from clacoto.hook_.claude_hook.claude_hook_find_first import claude_hook_find_first_widget
from clacoto.hook_.claude_hook.claude_hook_retro_out import claude_hook_retro_out_widget
from clacoto.hook_.claude_hook.claude_hook_shared_tmp import claude_hook_shared_tmp_widget
from clacoto.hook_.claude_hook.claude_hook_test_sandbox import claude_hook_test_sandbox_widget
from clacoto.hook_.claude_hook.claude_hook_tool_exists_check import (
    claude_hook_tool_exists_check_widget)
from clacoto.hook_.claude_hook.claude_hook_tool_shadow import claude_hook_tool_shadow_widget
from clacoto.tool_.outcome.outcome_draft import outcome_draft_widget
from clacoto.tool_.tool_loop_creation import tool_loop_creation_widget
from clacoto.widget_.widget_proof import widget_proof, widget_proof_prompt_matches

HERE = Path(__file__).resolve().parent.parent
WIDGETS = {
    'find_first': claude_hook_find_first_widget,
    'tool_exists': claude_hook_tool_exists_check_widget,
    'tool_shadow': claude_hook_tool_shadow_widget,
    'code_review': claude_hook_code_review_widget,
    'shared_tmp': claude_hook_shared_tmp_widget,
    'test_sandbox': claude_hook_test_sandbox_widget,
    'deploy': claude_hook_deploy_widget,
    'recipe_show': claude_hook_recipe_show_widget,
    'loop': tool_loop_creation_widget,
    'outcome': outcome_draft_widget,
    'tool_stats': claude_hook_tool_stats_widget,
    'retro_out': claude_hook_retro_out_widget,
}


def test_the_twelve_core_hook_samples_are_proven():
    """All twelve hooks' speaking and silent samples pass `widget_proof`; the old-data sample stays named."""
    assert widget_proof(HERE / 'widgets', WIDGETS) == []
    primary = json.loads((HERE / 'widgets' / 'recipe_show_mixed-chain.json').read_text(encoding='utf-8'))
    steps = primary['shown'][0]['steps']
    assert [step['text'] for step in steps] == [
        'take a screenshot of a page', 'query the stage database', 'translate a poem into Klingon']
    assert [step['verdict'] for step in steps] == ['confident', 'confident', 'none']
    old_data = json.loads((HERE / 'widgets' / 'recipe_show_old-data.json').read_text(encoding='utf-8'))
    choices = old_data['shown'][0]['steps'][0]['choices']
    assert choices and all('weight' not in row and 'confidence' not in row for row in choices)


def test_every_speaking_core_sample_declares_its_prompt():
    """A core sample carries a `prompt` when, and only when, the agent reads something in that state."""
    from clacoto.clacoto.clacoto_hook_widgets import _clacoto_hook_widgets_agent_example_field
    from clacoto.hook_.hook import HOOKS
    from clacoto.widget_.widget_proof import _widget_proof_format_text

    # A refused prompt of the person never reaches the agent: a `UserPromptSubmit` hook that only blocks tells it nothing.
    speaking = {one.name for one in HOOKS
                if _clacoto_hook_widgets_agent_example_field(one.outcomes)
                and (tuple(one.events) != ('UserPromptSubmit',) or 'additionalContext' in one.outcomes)}
    missing, wrong = [], []
    for path in sorted((HERE / 'widgets').glob('*.json')):
        hook, state = _sample_owner(path.stem)
        if hook not in speaking or state in ('silent', 'failure'):
            continue
        payload = json.loads(path.read_text(encoding='utf-8'))
        prompt = payload.get('prompt')
        if _widget_proof_format_text(WIDGETS[hook], payload) == '':
            if prompt is not None:
                wrong.append(f'{hook}/{state}')
        elif prompt is None:
            missing.append(f'{hook}/{state}')
        elif not (isinstance(prompt, list) and prompt
                  and all(isinstance(one, str) for one in prompt)
                  and any(one.strip() for one in prompt)):
            wrong.append(f'{hook}/{state}')
    assert not missing, f'samples without a `prompt`: {missing}'
    assert not wrong, f'samples with a blank or non-line `prompt`: {wrong}'


def test_the_outcome_draft_prompt_matches_the_block_reason():
    """The outcome sample's prompt skeletons the real Stop block reason built from its lines."""
    from clacoto.tool_.outcome.outcome_draft import outcome_draft_block_format

    payload = json.loads((HERE / 'widgets' / 'outcome_draft.json').read_text(encoding='utf-8'))
    matched, bad = widget_proof_prompt_matches(payload['prompt'],
                                               outcome_draft_block_format(payload['lines']))
    assert matched, bad


def _sample_owner(stem: str) -> tuple:
    """`(hook, state)` of a core sample stem by the longest hook name of the map."""
    hooks = [one for one in WIDGETS if stem.startswith(one + '_')]
    hook = max(hooks, key=len) if hooks else ''
    return hook, stem[len(hook) + 1:]
