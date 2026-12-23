"""Tests for tests_proof_lines: uncovered added lines and content-bound confirms.

The adapter is stubbed with a fake coverage map in the real shape: sets of
`(absolute file, line)` per node and for the session.
"""
import json
from pathlib import Path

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


def test_plant_inserts_an_exit_before_the_statement(tmp_path):
    """The planted exit keeps indentation and writes the marker before exiting."""
    source = 'def bonus(x):\n    return x * 2\n'
    planted = lines.tests_proof_lines_plant(source, 2, str(tmp_path / 'mark'))
    assert planted.splitlines()[1].strip().startswith('__import__(')
    assert planted.splitlines()[2] == '    return x * 2'
    assert str(tmp_path / 'mark') in planted.splitlines()[1]


def test_plant_keeps_future_imports_first():
    """A plant at the top of the file stays after the future import."""
    source = 'from __future__ import annotations\nimport os\n'
    planted = lines.tests_proof_lines_plant(source, 1, '/tmp/mark')
    assert planted.splitlines()[0] == 'from __future__ import annotations'
    assert '/tmp/mark' in planted.splitlines()[1]


def test_lines_settles_dropped_environment_by_planting(monkeypatch, tmp_path):
    """A line in doubt because a child dropped the env is settled by planting."""
    source = 'def add(a, b):\n    return a + b\n\n\ndef bonus(x):\n    return x * 2\n'
    (tmp_path / 'calc.py').write_text(source, encoding='utf-8')
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_lines',
                        lambda repo, base, head: [
                            {'file': 'calc.py', 'line': 6, 'text': '    return x * 2'}])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_coverage',
                        lambda repo, command, files: {
                            'per_test': {
                                'test_calc.py::test_add': {
                                    (str(tmp_path / 'calc.py'), 2)},
                                'test_calc.py::test_child': set(),
                                'other_test.py::test_other': set()},
                            'session': set(), 'returncode': 0, 'dropped_env': True})
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_file_text',
                        lambda repo, ref, path: source)
    calls = []

    def settle(repo, command, file, source, lines_):
        calls.append((file, sorted(lines_)))
        return {6}

    monkeypatch.setattr(lines, 'tests_proof_lines_settle', settle)
    result = lines.tests_proof_lines_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD', 'command': 'pytest'})
    assert result['findings'] == []
    assert calls == [('calc.py', [6])]


def test_lines_dropped_environment_line_not_reached_is_not_run(monkeypatch, tmp_path):
    """A line the planted exit never reaches is a plain not_run."""
    source = 'def bonus(x):\n    return x * 2\n'
    (tmp_path / 'calc.py').write_text(source, encoding='utf-8')
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_lines',
                        lambda repo, base, head: [
                            {'file': 'calc.py', 'line': 2, 'text': '    return x * 2'}])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_coverage',
                        lambda repo, command, files: {
                            'per_test': {'test_calc.py::test_child': set()},
                            'session': set(), 'returncode': 0, 'dropped_env': True})
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_file_text',
                        lambda repo, ref, path: source)
    monkeypatch.setattr(lines, 'tests_proof_lines_settle',
                        lambda *args, **kwargs: set())
    result = lines.tests_proof_lines_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD', 'command': 'pytest'})
    assert result['findings'] == [{
        'check': 'lines', 'kind': 'not_run', 'file': 'calc.py', 'line': 2,
        'message': 'changed line not run by any test: return x * 2'}]


def test_lines_settle_runs_the_whole_test_command(monkeypatch, tmp_path):
    """The planting run uses the whole test command, not only traced tests."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    source = 'def f():\n    return 1\n'
    (repo / 'calc.py').write_text(source, encoding='utf-8')
    seen = []

    def run(copy, command, nodeids=None, timeout=300):
        seen.append((command, nodeids))
        marker = Path(copy).parent / 'markers' / 'plant-0'
        marker.write_text('x', encoding='utf-8')
        return 0, []

    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_run', run)
    ran = lines.tests_proof_lines_settle(
        str(repo), 'pytest', 'calc.py', source, [2], timeout=5)
    assert ran == {2}
    assert seen == [('pytest', None)]
