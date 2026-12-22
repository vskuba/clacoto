"""Golden test of the approved terminal looks: each sample input vs its `.ans` file.

The contract `hooks/claude_hook/hook_widgets.json` names, for every human-visible hook of the
core, the renderer and the samples beside it. A sample is a fixed JSON input and the exact
output (ANSI colours included). This test renders the fixed input with the **current** renderer
and compares byte for byte: a changed renderer without a re-approved look fails here.

After an approved renderer change regenerate the goldens with:

    CLACOTO_HOOK_WIDGETS_BLESS=1 ... pytest hooks/claude_hook/tests/claude_hook_widgets_test.py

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

def _render(spec: str, value):
    module, _, func = spec.partition(':')
    target = getattr(importlib.import_module(module), func)
    return str(target(value))

