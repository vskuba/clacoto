"""Tests for tests_proof_lines: uncovered added lines and content-bound confirms.

The adapter is stubbed with a fake coverage map in the real shape: sets of
`(absolute file, line)` per node and for the session.
"""
import json

import clacoto_tools.tests_.tests_proof_lines as lines
import clacoto_tools.tests_.tests_proof_lang_python as adapter


def test_confirm_hash_ignores_surrounding_whitespace():
    """The same line with different indentation is the same confirmation."""
    assert lines.tests_proof_lines_confirm_hash('    return 1') == \
        lines.tests_proof_lines_confirm_hash('return 1')


def test_lines_flags_uncovered_added_line(monkeypatch, tmp_path):
    """An added line no test and no import ran is one `not_run` finding."""
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_lines',
                        lambda repo, base, head: [
                            {'file': 'calc.py', 'line': 3, 'text': '    return 0'}])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_coverage',
                        lambda repo, command, files: {
                            'per_test': {}, 'session': set(), 'returncode': 0})
    result = lines.tests_proof_lines_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD', 'command': 'pytest'})
    assert result['findings'] == [{
        'check': 'lines', 'kind': 'not_run', 'file': 'calc.py', 'line': 3,
        'message': 'changed line not run by any test: return 0'}]


def test_lines_skips_covered_and_confirmed_lines(monkeypatch, tmp_path):
    """A covered line and a content-confirmed line produce no finding."""
    (tmp_path / 'tests_proof_confirms.json').write_text(json.dumps({'confirms': [
        {'file': 'calc.py', 'hash': lines.tests_proof_lines_confirm_hash('return 0'),
         'reason': 'platform-only path'}]}), encoding='utf-8')
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_lines',
                        lambda repo, base, head: [
                            {'file': 'calc.py', 'line': 3, 'text': '    return 0'},
                            {'file': 'calc.py', 'line': 4, 'text': '    return a + b'}])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_coverage',
                        lambda repo, command, files: {
                            'per_test': {'test_calc.py::test_add': {
                                (str(tmp_path / 'calc.py'), 4)}},
                            'session': set(), 'returncode': 0})
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_file_text',
                        lambda repo, ref, path: (
                            'def add(a, b):\n    if a:\n        return a + b\n'
                            '    return a + b\n'))
    result = lines.tests_proof_lines_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD', 'command': 'pytest'})
    assert result['findings'] == []


def test_lines_skips_coverage_when_nothing_changed(monkeypatch, tmp_path):
    """No added executable lines means no test run at all."""
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_lines',
                        lambda repo, base, head: [])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_coverage',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            AssertionError('coverage must not run')))
    result = lines.tests_proof_lines_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD', 'command': 'pytest'})
    assert result == {'findings': [], 'coverage': None}
