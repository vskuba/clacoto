"""Tests for tests_proof_lang_python: diff lines, executable filter, splice, coverage.

Real git and a real tiny pytest run are used: the adapter's contract is
measured against the tools it wraps, not against a fake of them.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import clacoto_tools.tests_.tests_proof_lang_python as adapter


_BASE = 'def add(a, b):\n    return a + b\n'
_HEAD = 'def add(a, b):\n    if a < 0:\n        return 0\n    return a + b\n'


def test_executable_lines_skips_def_headers_and_comments():
    """Body lines are executable; def headers, decorators and comments are not."""
    source = (
        '# a comment\n'
        'def f(x):\n'
        '    """docstring"""\n'
        '    if x:\n'
        '        return 1\n'
        '    return 0\n'
    )
    executable = adapter.tests_proof_lang_python_executable_lines(source)
    assert 4 in executable and 5 in executable and 6 in executable
    assert 1 not in executable and 2 not in executable


def test_executable_lines_skips_docstrings():
    """A multi-line docstring is data, not a statement that runs."""
    source = (
        'def f():\n'
        '    """First line.\n'
        '    Second line.\n'
        '    """\n'
        '    return 1\n'
    )
    executable = adapter.tests_proof_lang_python_executable_lines(source)
    assert executable == {5}


def test_changed_lines_keeps_only_added_executable_lines(tmp_path):
    """The new guard line is reported; the unchanged return is not."""
    repo = _repo(tmp_path, _BASE, _HEAD)
    found = adapter.tests_proof_lang_python_changed_lines(repo, 'HEAD~1', 'HEAD')
    assert [(item['file'], item['line']) for item in found] == [('calc.py', 2), ('calc.py', 3)]
    assert found[0]['text'].strip() == 'if a < 0:'


def test_changed_functions_reports_body_change_and_new_function(tmp_path):
    """A changed body is matched by name; a function only in head is new."""
    head = _HEAD + '\ndef bonus(x):\n    return x * 2\n'
    repo = _repo(tmp_path, _BASE, head)
    changed = adapter.tests_proof_lang_python_changed_functions(repo, 'HEAD~1', 'HEAD')
    by_name = {item['qualified']: item for item in changed}
    assert by_name['add']['is_new'] is False
    assert by_name['add']['signature_changed'] is False
    assert by_name['bonus']['is_new'] is True
    assert by_name['bonus']['old_range'] is None


def test_changed_functions_ignores_unchanged_function(tmp_path):
    """Reformatting-free identical functions are not reported as changed."""
    repo = _repo(tmp_path, _BASE, _BASE)
    assert adapter.tests_proof_lang_python_changed_functions(repo, 'HEAD~1', 'HEAD') == []


def test_splice_replaces_whole_function_and_body_only():
    """Whole splice swaps def+body; body-only keeps the new signature line."""
    source = 'def f(x):\n    return x + 1\n'
    whole = adapter.tests_proof_lang_python_splice(
        source, (1, 2), 'def f(x):\n    return x + 2')
    assert whole == 'def f(x):\n    return x + 2\n'
    body_only = adapter.tests_proof_lang_python_splice(
        source, (1, 2), 'def f(x):\n    return x + 2', body_only=True)
    assert body_only == 'def f(x):\n    return x + 2\n'


def test_coverage_maps_lines_to_the_test_that_ran_them(tmp_path):
    """A real pytest run attributes the executed body line to its test node."""
    repo = _repo(tmp_path, _BASE, _HEAD)
    # The guard condition runs for every call; its body line does not,
    # while the fall-through return does.
    result = adapter.tests_proof_lang_python_coverage(
        repo, [sys.executable, '-m', 'pytest', '-q'], ['calc.py'])
    assert result['returncode'] == 0
    target = str((repo / 'calc.py').resolve())
    nodes = result['per_test']
    assert any((target, 4) in lines for lines in nodes.values())
    assert all((target, 3) not in lines for lines in nodes.values())


def test_tests_run_leaves_nothing_the_child_wrote_in_tmp(monkeypatch, tmp_path):
    """A test command's own temp files land in the tool's temp tree and are removed."""
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    monkeypatch.setenv('TMPDIR', str(scratch))
    monkeypatch.setattr(tempfile, 'tempdir', str(scratch))
    code = ('import os, pathlib\n'
            'pathlib.Path(os.environ["TMPDIR"], "left.txt").write_text("x")\n')
    returncode, failed = adapter.tests_proof_lang_python_tests_run(
        str(tmp_path), [sys.executable, '-c', code], ['test_x.py::test_a'])
    assert returncode == 0 and failed == []
    assert list(scratch.iterdir()) == []


def test_coverage_leaves_nothing_the_child_wrote_in_tmp(monkeypatch, tmp_path):
    """The traced run's temp files are removed together with the trace directory."""
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    monkeypatch.setenv('TMPDIR', str(scratch))
    monkeypatch.setattr(tempfile, 'tempdir', str(scratch))
    code = ('import os, pathlib\n'
            'pathlib.Path(os.environ["TMPDIR"], "left.txt").write_text("x")\n')
    adapter.tests_proof_lang_python_coverage(
        str(tmp_path), [sys.executable, '-c', code], ['calc.py'])
    assert list(scratch.iterdir()) == []


def test_strip_positionals_keeps_option_values():
    """File arguments go; `-n 8` and `--dist worksteal` stay as pairs."""
    argv = ['python', '-m', 'pytest', '-q', '-n', '8', '--dist', 'worksteal',
            '-p', 'no:cacheprovider', 'a_test.py', 'b_test.py']
    assert adapter._strip_positionals(argv) == [
        'python', '-m', 'pytest', '-q', '-n', '8', '--dist', 'worksteal',
        '-p', 'no:cacheprovider']

def _git(repo, *args):
    """Run a git command in a repo, failing loudly."""
    subprocess.run(['git', '-C', str(repo), *args], check=True,
                   capture_output=True, text=True,
                   env={'PATH': '/usr/bin:/bin:/usr/local/bin', 'HOME': str(repo),
                        'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                        'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'})


def _repo(tmp_path, base_src, head_src):
    """A repo with a base commit and a head commit carrying the given calc.py."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'calc.py').write_text(base_src)
    (repo / 'test_calc.py').write_text(
        'from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'base')
    (repo / 'calc.py').write_text(head_src)
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'head', '--allow-empty')
    return repo


