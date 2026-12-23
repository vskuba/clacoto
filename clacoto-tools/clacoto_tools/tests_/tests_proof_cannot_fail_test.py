"""Tests for tests_proof_cannot_fail: static findings and trace conditionals."""

import json
from pathlib import Path

import clacoto_tools.tests_.tests_proof_cannot_fail as cannot_fail
import clacoto_tools.tests_.tests_proof_lang_python as adapter


def test_cannot_fail_finds_no_assertion_constant_and_return(monkeypatch, tmp_path):
    """A silent test, constant assertion and assertion after return are found."""
    source = (
        'def test_silent():\n    add(1, 2)\n\n\n'
        'def test_constant():\n    assert True\n\n\n'
        'def test_after_return():\n    return\n    assert add(1, 2) == 3\n')
    found = _run(monkeypatch, tmp_path, source)
    assert [(item['kind'], item['line']) for item in found] == [
        ('no_assertion', 1), ('constant_assertion', 6),
        ('after_return', 11)]


def test_cannot_fail_follows_helper_into_conftest(monkeypatch, tmp_path):
    """A helper defined in conftest.py counts as an assertion."""
    (tmp_path / 'conftest.py').write_text(
        'def check_it():\n    assert True\n', encoding='utf-8')
    source = 'def test_helper():\n    check_it()\n'
    assert _run(monkeypatch, tmp_path, source) == []


def test_cannot_fail_conditional_ran_and_unrun(monkeypatch, tmp_path):
    """A sole conditional assertion is judged by its trace line."""
    source = (
        'def test_conditional():\n'
        '    if False:\n'
        '        assert add(1, 2) == 3\n')
    ran = [('test_calc.py::test_conditional', [
        (str((tmp_path / 'test_calc.py').resolve()), 2)])]
    found = _run_with_trace(monkeypatch, tmp_path, source, ran)
    assert [item['kind'] for item in found] == ['conditional_assertion']
    ran = [('test_calc.py::test_conditional', [
        (str((tmp_path / 'test_calc.py').resolve()), 3)])]
    assert _run_with_trace(monkeypatch, tmp_path, source, ran) == []


def test_cannot_fail_confirmation_expires_when_test_changes(monkeypatch, tmp_path):
    """A confirmation is bound to the test source content."""
    source = 'def test_silent():\n    add(1, 2)\n'
    confirmation = [{
        'check': 'cannot_fail', 'file': 'test_calc.py',
        'hash': cannot_fail.tests_proof_cannot_fail_hash(source),
        'reason': 'the assertion lives in a fixture'}]
    assert _run(monkeypatch, tmp_path, source, confirms=confirmation) == []
    changed = 'def test_silent():\n    add(1, 2)\n    add(3, 4)\n'
    found = _run(monkeypatch, tmp_path, changed, confirms=confirmation)
    assert [item['kind'] for item in found] == ['no_assertion']


def test_cannot_fail_ignores_false_constants(monkeypatch, tmp_path):
    """A false constant assertion can fail and is not a silent test."""
    source = (
        'def test_false():\n    assert False, "a real failure"\n\n\n'
        'def test_empty():\n    assert []\n')
    assert _run(monkeypatch, tmp_path, source) == []

def _run(monkeypatch, tmp_path, source, confirms=None):
    """Stub the adapter and run the cannot-fail check over one test file."""
    _stub_adapter(monkeypatch, tmp_path, source)
    if confirms is not None:
        (tmp_path / 'tests_proof_confirms.json').write_text(
            json.dumps({'confirms': confirms}), encoding='utf-8')
    return cannot_fail.tests_proof_cannot_fail_run(
        {'repo': str(tmp_path), 'base': 'base', 'head': 'head',
         'command': 'pytest'})


def _run_with_trace(monkeypatch, tmp_path, source, trace):
    """Run the check with a fake coverage map for the conditional trace."""
    _stub_adapter(monkeypatch, tmp_path, source)
    per_test = {}
    for nodeid, lines in trace:
        per_test[nodeid] = {(path, line) for path, line in lines}
    monkeypatch.setattr(
        adapter, 'tests_proof_lang_python_coverage',
        lambda repo, command, files: {'per_test': per_test, 'session': set(),
                                      'returncode': 0})
    return cannot_fail.tests_proof_cannot_fail_run(
        {'repo': str(tmp_path), 'base': 'base', 'head': 'head',
         'command': 'pytest'})


def _stub_adapter(monkeypatch, tmp_path, source):
    """Stub changed test files and their head text."""
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_changed_files',
                        lambda repo, base, head: ['test_calc.py'])
    monkeypatch.setattr(
        adapter, 'tests_proof_lang_python_file_text',
        lambda repo, ref, path: source)
