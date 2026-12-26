"""
Tests of the code review checkpoint (`claude_hook_gate_code_review`): the batch of edits, the
threshold of three files, the nit budget — on a fictitious
transcript in `tmp_path`, without a network and without the owner's live memory.

The memory — a file under `tmp_path`, the clock is real (in the `covered` binding it cannot
be substituted — there are no rot checks here, they are in `claude_hook_gate_test.py`).
"""
import json
import re
from pathlib import Path

import pytest

from clacoto.hook_.claude_hook.gate import claude_hook_gate
from clacoto.hook_.claude_hook.gate import claude_hook_gate_code_review as gate
from clacoto.hook_.claude_hook.gate.claude_hook_gate_code_review import (claude_hook_gate_code_review_verdict,
                                                      claude_hook_gate_code_review_edits,
                                                      claude_hook_gate_code_review_format)

PASS = 'CLAUDE_GATE_CODE_REVIEW_PASS'
SESSION = 'sess-code-1'


def test_edits_keeps_code_files_once_each_in_order(tmp_path):
    """The threshold is by files, not by edits: a repeat to the same file — one entry, prose and junk — out."""
    rows = [
        _call('Edit', tmp_path / 'a.py'),
        _call('Write', tmp_path / 'docs' / 'readme.md'),          # prose — not a batch
        _call('Edit', tmp_path / 'node_modules' / 'x' / 'lib.js'),  # foreign built — out
        _call('Edit', tmp_path / 'a.py'),                          # repeat — not a second file
        _call('MultiEdit', tmp_path / 'b.js'),
        _call('Edit', tmp_path / 'a.html'),                        # the markup is judged by another checkpoint
        _call('Bash', command='pytest -q'),
    ]

    assert claude_hook_gate_code_review_edits('', rows=rows) == \
        [str(tmp_path / 'a.py'), str(tmp_path / 'b.js')]


def test_edits_reads_notebook_and_other_harness_rows():
    """`notebook_path` is also an edit; the row shape of another harness (name in lowercase) is parsed the same way."""
    rows = [
        {'type': 'tool/call', 'data': {'name': 'edit',
                                       'arguments': json.dumps({'file_path': 'srv/deep.py'})}, 'time': '1'},
        _call('NotebookEdit', notebook_path='nb.ipynb'),
    ]

    assert claude_hook_gate_code_review_edits('', rows=rows) == ['srv/deep.py', 'nb.ipynb']


def test_no_code_edits_clears_episode(tmp_path):
    """The session did not touch code — the episode is forgotten: the counter of yesterday's nits must not wait for a new batch."""
    seen = tmp_path / 'seen.json'
    claude_hook_gate.claude_hook_gate_note(SESSION, seen, {'asks': 2})                  # yesterday's debt
    transcript = _transcript(tmp_path, [_call('Write', tmp_path / 'docs' / 'note.md')])

    verdict = claude_hook_gate_code_review_verdict(str(tmp_path / 'note.md'), transcript, SESSION, seen_path=seen)

    assert verdict['block'] is False and verdict['why'] == 'no code edits'
    assert claude_hook_gate.claude_hook_gate_asked(SESSION, seen) == 0


def test_two_files_are_quiet_below_threshold(tmp_path):
    """Two files are not yet a batch: the rule "three files no longer read as a whole" does not take the threshold."""
    seen = tmp_path / 'seen.json'
    files = [_touch(tmp_path, f'{name}.py') for name in ('one', 'two')]
    transcript = _transcript(tmp_path, [_call('Edit', one) for one in files])

    verdict = claude_hook_gate_code_review_verdict(str(files[1]), transcript, SESSION, seen_path=seen)

    assert verdict['block'] is False and 'threshold 3' in verdict['why']
    assert claude_hook_gate.claude_hook_gate_asked(SESSION, seen) == 0                 # the question was not over-asked


def test_three_files_block_once_and_repeat_is_quiet(tmp_path):
    """A batch of three holds the question exactly once: the second call of the same batch is silent."""
    seen = tmp_path / 'seen.json'
    files = [_touch(tmp_path, f'{name}.py') for name in ('alpha', 'beta', 'gamma')]
    transcript = _transcript(tmp_path, [_call('Edit', one) for one in files])

    first = claude_hook_gate_code_review_verdict(str(files[2]), transcript, SESSION, seen_path=seen)
    second = claude_hook_gate_code_review_verdict(str(files[2]), transcript, SESSION, seen_path=seen)

    assert first['block'] is True and len(first['found']) == 3
    assert 'code files in the batch: 3' in first['why']
    assert second['block'] is False and '0 new files' in second['why']
    assert claude_hook_gate.claude_hook_gate_asked(SESSION, seen) == 1


def test_the_hook_runs_no_checks(tmp_path):
    """A file full of faults is only named: the rules are checked before the tests of a landing, never here."""
    dirty = tmp_path / 'note_book.py'
    dirty.write_text('def _hidden():\n    return 1\n\n\ndef shown(:\n', encoding='utf-8')
    files = [dirty, _touch(tmp_path, 'beta.py'), _touch(tmp_path, 'gamma.py')]
    transcript = _transcript(tmp_path, [_call('Edit', one) for one in files])

    verdict = claude_hook_gate_code_review_verdict(str(files[0]), transcript, SESSION, seen_path=tmp_path / 'seen.json')

    assert set(verdict) == {'block', 'found', 'why'} and verdict['block'] is True
    source = Path(gate.__file__).read_text(encoding='utf-8')
    assert not re.findall(r'^\s*(?:from|import) .*(?:lint|code_deps|overengineering|tool_typo)', source, re.M)


def test_budget_three_batches_then_silence(tmp_path):
    """Three questions per day — then silence: on the fourth batch the checkpoint is silent, though the threshold is taken."""
    seen = tmp_path / 'seen.json'
    transcript = tmp_path / 'transcript.jsonl'

    for batch in range(1, 5):
        files = [_touch(tmp_path, f'b{batch}_f{i}.py') for i in range(3)]
        _write_rows(transcript, [_call('Edit', one) for one in files])

        verdict = claude_hook_gate_code_review_verdict(str(files[0]), str(transcript), SESSION, seen_path=seen)

        if batch <= 3:
            assert verdict['block'] is True, f'batch {batch} must hold the question'
        else:
            assert verdict['block'] is False and 'budget is exhausted' in verdict['why']
            assert len(verdict['found']) == 3                    # the batch is visible, no question

    assert claude_hook_gate.claude_hook_gate_asked(SESSION, seen) == 3


def test_unwritable_memory_self_disarms(tmp_path, monkeypatch):
    """⚠ The memory does not write — the checkpoint disarms itself: without the counter the question would shout at every edit."""
    afile = tmp_path / 'afile'
    afile.write_text('x', encoding='utf-8')                      # the directory will not exist
    monkeypatch.chdir(tmp_path)                                  # and the git hint too
    files = [_touch(tmp_path, f'{name}.py') for name in ('u1', 'u2', 'u3')]
    transcript = _transcript(tmp_path, [_call('Edit', one) for one in files])

    verdict = claude_hook_gate_code_review_verdict(str(files[0]), transcript, SESSION,
                                      seen_path=afile / 'seen.json')

    assert verdict['block'] is False and 'the memory did not write' in verdict['why']


def test_valve_releases_without_reading_transcript(tmp_path, monkeypatch):
    """The valve `CLAUDE_HOOK_GATE_CODE_REVIEW_PASS=1` — one edit without the question, the memory is untouched."""
    monkeypatch.setenv(PASS, '1')
    seen = tmp_path / 'seen.json'
    files = [_touch(tmp_path, f'{name}.py') for name in ('v1', 'v2', 'v3')]
    transcript = _transcript(tmp_path, [_call('Edit', one) for one in files])

    verdict = claude_hook_gate_code_review_verdict(str(files[0]), transcript, SESSION, seen_path=seen)

    assert verdict['block'] is False and PASS in verdict['why']
    assert claude_hook_gate.claude_hook_gate_asked(SESSION, seen) == 0


def test_format_names_files_and_cuts_after_six(tmp_path):
    """The remark — the first six batch files and an honest "… and N more"; not holding — empty."""
    found = [f'pkg/deep/module_{i}.py' for i in range(8)]
    text = claude_hook_gate_code_review_format({'block': True, 'found': found})

    assert found[5] in text and found[6] not in text and '… and 2 more' in text
    assert 'CLAUDE_GATE_CODE_REVIEW_PASS' in text
    assert claude_hook_gate_code_review_format({'block': False, 'found': found}) == ''


def test_the_event_passes_on_a_prose_edit(tmp_path):
    """The hook shape on non-code: the path is there, the batch is not — a silent answer."""
    assert gate.claude_hook_gate_code_review(
        {'session_id': SESSION, 'transcript_path': str(tmp_path / 't.jsonl'),
         'tool_input': {'file_path': str(tmp_path / 'note.md')}}) == {}
    assert gate.claude_hook_gate_code_review({}) == {}
    assert gate.claude_hook_gate_code_review(None) == {}


def test_the_card_says_what_the_wiring_says():
    """The card must agree with hooks.json and the valve the checkpoint reads."""
    assert gate.HOOK['event'] == 'PostToolUse'
    assert gate.HOOK['matcher'] == 'Write|Edit|MultiEdit'
    assert gate.HOOK['kind'] == 'gate'
    assert gate.HOOK['valve'] == gate.CLAUDE_HOOK_GATE_CODE_REVIEW_PASS


def test_rules_path_without_layer_nearby(tmp_path, monkeypatch):
    """In a folder without the layer the path to the rules is the full one, inside the layer itself: the checkpoint does not fall silently."""
    import clacoto.hook_.claude_hook.gate.claude_hook_gate_code_review as gate
    monkeypatch.chdir(tmp_path)
    assert Path(gate._rules_rel()).is_file()


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """No valve, no place replacement from the owner's environment."""
    monkeypatch.delenv(PASS, raising=False)
    monkeypatch.delenv(claude_hook_gate.CLAUDE_HOOK_GATE_SPOT_DIR, raising=False)


# --- Private: below all publics (rule/code_layout.md, §1) --------------------------

def _call(name, path=None, command=None, notebook_path=None):
    """A Claude Code transcript row: a call of the edit tool (or `Bash`)."""
    tool_input = {}
    if path is not None:
        tool_input['file_path'] = str(path)
    if notebook_path is not None:
        tool_input['notebook_path'] = str(notebook_path)
    if command is not None:
        tool_input['command'] = command

    return {'timestamp': '2026-01-01T00:00:00.000Z',
            'message': {'content': [{'type': 'tool_use', 'name': name, 'input': tool_input}]}}


def _write_rows(spot, rows):
    spot.write_text('\n'.join(json.dumps(one) for one in rows) + '\n', encoding='utf-8')
    return str(spot)


def _transcript(tmp_path, rows):
    return _write_rows(tmp_path / 'transcript.jsonl', rows)


def _touch(tmp_path, name):
    spot = tmp_path / name
    spot.write_text('def helper():\n    return 1\n', encoding='utf-8')
    return spot


if __name__ == '__main__':
    raise SystemExit(pytest.main([__file__, '-q']))
