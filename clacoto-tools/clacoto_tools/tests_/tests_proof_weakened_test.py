"""Tests for tests_proof_weakened: tree comparison and content-bound confirms."""

import json

import clacoto_tools.tests_.tests_proof_lang_python as adapter
import clacoto_tools.tests_.tests_proof_weakened as weakened


def test_weakened_ignores_moved_reformatted_test(monkeypatch, tmp_path):
    """A reformatted and moved test is the same syntax tree."""
    old = 'def test_add():\n    assert add(1, 2) == 3\n'
    new = '\n\ndef test_add():\n    assert add(1,2)==3\n'
    findings = _run(monkeypatch, tmp_path, old, new)
    assert findings == []


def test_weakened_finds_removed_and_loosened_assertions(monkeypatch, tmp_path):
    """A removed assertion and a looser comparison are both reported."""
    old = ('def test_add():\n    assert add(1, 2) == 3\n'
           '    assert add(2, 2) == 4\n')
    new = ('def test_add():\n    assert add(1, 2) >= 3\n')
    findings = _run(monkeypatch, tmp_path, old, new)
    assert [(item['kind'], item['line']) for item in findings] == [
        ('assertion_removed', 1), ('loosened', 2)]


def test_weakened_expected_change_requires_unchanged_function(monkeypatch, tmp_path):
    """An expected value change is a finding only when the tested function did not change."""
    old = 'def test_sub():\n    assert sub(5, 2) == 3\n'
    new = 'def test_sub():\n    assert sub(5, 2) == 4\n'
    found = _run(monkeypatch, tmp_path, old, new)
    assert [item['kind'] for item in found] == ['expected_changed']
    changed = [{'file': 'calc.py', 'qualified': 'sub', 'new_range': (1, 2),
                'old_range': (1, 2), 'new_source': '', 'old_source': '',
                'signature_changed': False, 'is_new': False}]
    assert _run(monkeypatch, tmp_path, old, new, changed=changed) == []


def test_weakened_confirmation_expires_when_test_changes(monkeypatch, tmp_path):
    """A confirmation suppresses a finding only for the hashed test content."""
    old = 'def test_sub():\n    assert sub(5, 2) == 3\n'
    new = 'def test_sub():\n    assert sub(5, 2) == 4\n'
    confirmation = [{
        'check': 'weakened', 'file': 'test_calc.py',
        'hash': weakened.tests_proof_weakened_hash(new),
        'reason': 'the old value is documented elsewhere'}]
    assert _run(monkeypatch, tmp_path, old, new,
                confirms=confirmation) == []
    changed_new = new.replace('assert sub(5, 2) == 4',
                              'assert sub(5, 2) == 4  # changed')
    found = _run(monkeypatch, tmp_path, old, changed_new,
                 confirms=confirmation)
    assert [item['kind'] for item in found] == ['expected_changed']


def test_weakened_finds_added_skip(monkeypatch, tmp_path):
    """A skip decorator added to a test is reported."""
    old = 'def test_add():\n    assert add(1, 2) == 3\n'
    new = ('import pytest\n\n\n'
           '@pytest.mark.skip(reason="later")\n'
           'def test_add():\n    assert add(1, 2) == 3\n')
    found = _run(monkeypatch, tmp_path, old, new)
    assert [(item['kind'], item['line']) for item in found] == [('skip_added', 4)]


def _run(monkeypatch, tmp_path, old, new, changed=None, confirms=None):
    """Run the weakened check over stubbed base and head test sources."""
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_changed_files',
                        lambda repo, base, head: ['test_calc.py'])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_functions',
                        lambda repo, base, head: changed or [])
    monkeypatch.setattr(
        adapter, 'tests_proof_lang_python_file_text',
        lambda repo, ref, path: old if ref == 'base' else new)
    if confirms is not None:
        (tmp_path / 'tests_proof_confirms.json').write_text(
            json.dumps({'confirms': confirms}), encoding='utf-8')
    return weakened.tests_proof_weakened_run(
        {'repo': str(tmp_path), 'base': 'base', 'head': 'head',
         'command': 'pytest'})
