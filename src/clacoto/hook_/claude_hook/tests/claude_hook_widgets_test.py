"""Golden test of the approved terminal looks: each sample input vs its `.ans` file.

The contract `src/clacoto/hook_/claude_hook/hook_widgets.json` names, for every human-visible hook of the
core, the renderer and the samples beside it. A sample is a fixed JSON input and the exact
output (ANSI colours included). This test renders the fixed input with the **current** renderer
and compares byte for byte: a changed renderer without a re-approved look fails here.

After an approved renderer change regenerate the goldens with:

    CLACOTO_HOOK_WIDGETS_BLESS=1 ... pytest src/clacoto/hook_/claude_hook/tests/claude_hook_widgets_test.py

Search: hook widgets golden test, approved terminal output, regenerate hook samples
"""
import importlib
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
CONTRACT = HERE / 'hook_widgets.json'
BLESS_ENV = 'CLACOTO_HOOK_WIDGETS_BLESS'


def test_approved_samples_match_the_current_renderers():
    """Every sample of the contract renders to its approved golden output, byte for byte."""
    contract = json.loads(CONTRACT.read_text(encoding='utf-8'))
    failures = []
    for hook in contract.get('hooks') or []:
        for sample in hook.get('samples') or []:
            if sample.get('kind') == 'historical':
                continue
            spec = sample.get('renderer') or hook.get('renderer')
            input_path = CONTRACT.parent / sample['input']
            golden_path = CONTRACT.parent / sample['golden']
            got = _render(spec, json.loads(input_path.read_text(encoding='utf-8')))
            if os.environ.get(BLESS_ENV) == '1':
                golden_path.write_text(got, encoding='utf-8')
            expected = golden_path.read_text(encoding='utf-8')
            if got != expected:
                failures.append(f"{hook['id']}/{sample['id']}: renderer output differs from {sample['golden']}")
    assert not failures, '\n'.join(failures)


def test_every_sample_file_is_present_and_named_in_the_contract():
    """No sample points at a missing input/golden and no orphan sample files linger."""
    contract = json.loads(CONTRACT.read_text(encoding='utf-8'))
    named = set()
    for hook in contract.get('hooks') or []:
        for sample in hook.get('samples') or []:
            named.add(sample['input'])
            named.add(sample['golden'])
            assert (CONTRACT.parent / sample['input']).is_file(), sample['input']
            assert (CONTRACT.parent / sample['golden']).is_file(), sample['golden']
    widgets = CONTRACT.parent / 'widgets'
    present = {path.relative_to(CONTRACT.parent).as_posix()
               for path in widgets.glob('*') if path.is_file()}
    assert present == named, sorted(present - named) + sorted(named - present)

def test_every_declared_state_has_a_sample_and_the_sample_reaches_it():
    """Completeness: each renderer state has a sample, and the sample resolves to that state."""
    from clacoto.clacoto.clacoto_hook_widgets import (clacoto_hook_widgets_state_of,
                                                       clacoto_hook_widgets_state_ids,
                                                       clacoto_hook_widgets_verify_declaration)
    issues = clacoto_hook_widgets_verify_declaration(CONTRACT)
    assert not issues, '\n'.join(issues)
    contract = json.loads(CONTRACT.read_text(encoding='utf-8'))
    for hook in contract.get('hooks') or []:
        ids = clacoto_hook_widgets_state_ids(hook.get('states'))
        sample_ids = [sample['id'] for sample in hook.get('samples') or []]
        assert set(ids) == set(sample_ids), (hook['id'], ids, sample_ids)
        for sample in hook.get('samples') or []:
            value = json.loads((CONTRACT.parent / sample['input']).read_text(encoding='utf-8'))
            assert clacoto_hook_widgets_state_of(hook['state_of'], value) == sample['id'], (
                hook['id'], sample['id'])


def test_every_declared_text_is_plain_english():
    """The base is English only: titles and notes are plain strings without a second language."""
    contract = json.loads(CONTRACT.read_text(encoding='utf-8'))
    for hook in contract['hooks']:
        texts = [hook['title'], hook['what'],
                 *(sample[field] for sample in hook.get('samples') or [] for field in ('label', 'note'))]
        for text in texts:
            assert isinstance(text, str) and text, hook['id']
            assert not any('\u0400' <= char <= '\u04ff' for char in text), text


def test_the_search_hint_contract_keeps_the_owner_approved_skew_samples():
    """The three-step sample, the no-bar old data and the blue old look are declared by name."""
    contract = json.loads(CONTRACT.read_text(encoding='utf-8'))
    hint = next(hook for hook in contract['hooks'] if hook['id'] == 'recipe_show')
    samples = {sample['id']: sample for sample in hint['samples']}
    primary = json.loads((CONTRACT.parent / samples['mixed-chain']['input']).read_text(encoding='utf-8'))
    steps = primary['shown'][0]['steps']
    assert [step['text'] for step in steps] == [
        'take a screenshot of a page', 'query the stage database', 'translate a poem into Klingon']
    assert [step['verdict'] for step in steps] == ['confident', 'confident', 'none']
    old_data = json.loads((CONTRACT.parent / samples['old-data']['input']).read_text(encoding='utf-8'))
    choices = old_data['shown'][0]['steps'][0]['choices']
    assert choices and all('weight' not in row and 'confidence' not in row for row in choices)
    old_look = (CONTRACT.parent / samples['old-look']['golden']).read_text(encoding='utf-8')
    assert samples['old-look'].get('kind') == 'historical'
    assert '\x1b[38;5;75mRecipe:' in old_look


def _render(spec: str, value):
    module, _, func = spec.partition(':')
    target = getattr(importlib.import_module(module), func)
    return str(target(value))
