"""The repository lints as tests: declared names are collected, a finding or a missing lint fails.

Search: tests of repository lints in the test run.
"""
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from clacoto_tools.tests_ import tests_lint, tests_seam
from clacoto_tools.tests_.tests_lint import TestsLintError

DECLARED = '[tool.clacoto.tests]\nlints = ["docs"]\n'


def _repo(tmp_path, text=DECLARED):
    (tmp_path / 'pyproject.toml').write_text(text, encoding='utf-8')
    return tmp_path


def _child(repo, *args):
    """A real pytest over the repository with one subscriber whose `docs` lint reads `finding.txt`."""
    (repo / 'conftest.py').write_text(
        "import pathlib\n"
        "from clacoto_tools.tests_ import tests_seam\n"
        "def _docs(root):\n"
        "    spot = pathlib.Path(root) / 'finding.txt'\n"
        "    return spot.read_text().splitlines() if spot.is_file() else []\n"
        "tests_seam._TESTS_SEAM_SUBSCRIPTIONS = [{'lints': {'docs': _docs}}]\n"
        "pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n", encoding='utf-8')
    (repo / 'sample_test.py').write_text('def test_one():\n    pass\n', encoding='utf-8')
    floor = str(Path(tests_lint.__file__).resolve().parents[2])
    env = {**os.environ, 'PYTHONPATH': floor}
    return subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-rA', *args],
                          cwd=repo, env=env, capture_output=True, text=True, timeout=60, check=False)


def test_declared_names_are_read_and_a_broken_table_is_an_error(tmp_path):
    """No file and no table mean no lints; a table that cannot be read never means that."""
    assert tests_lint.tests_lint_declared(tmp_path) == []
    assert tests_lint.tests_lint_declared(_repo(tmp_path, '[project]\nname = "one"\n')) == []
    assert tests_lint.tests_lint_declared(_repo(tmp_path)) == ['docs']
    for broken in ('[tool.clacoto.tests]\nlints = "docs"\n', '[tool.clacoto.tests]\nlints = [\n'):
        with pytest.raises(TestsLintError):
            tests_lint.tests_lint_declared(_repo(tmp_path, broken))


def test_a_check_nobody_provides_fails(tmp_path, monkeypatch):
    """"Cannot run" is a failure, and the findings are listed with their number."""
    monkeypatch.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS', [])
    with pytest.raises(TestsLintError, match='cannot run'):
        tests_lint.tests_lint_run(tmp_path, 'docs')
    monkeypatch.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS',
                        [{'lints': {'docs': lambda root: ['a.md:1: x'], 'clean': lambda root: []}}])
    with pytest.raises(TestsLintError, match='expected 0 findings, found 1\na.md:1: x'):
        tests_lint.tests_lint_run(tmp_path, 'docs')
    tests_lint.tests_lint_run(tmp_path, 'clean')


def test_a_run_of_single_tests_carries_no_lints(tmp_path):
    """Files and folders get the lints added once; a run that names one test does not."""
    root = _repo(tmp_path)
    config = SimpleNamespace(rootpath=root, args=['a_test.py'])
    tests_lint.tests_lint_add(config)
    tests_lint.tests_lint_add(config)
    assert config.args == ['a_test.py', str(root / 'pyproject.toml')]
    single = SimpleNamespace(rootpath=root, args=['a_test.py::test_one'])
    tests_lint.tests_lint_add(single)
    assert single.args == ['a_test.py::test_one']


def test_a_real_run_passes_then_fails_on_a_finding(tmp_path):
    """The whole suite, one chosen file and `pyproject.toml` alone all run the lint."""
    repo = _repo(tmp_path)
    clean = _child(repo)
    assert clean.returncode == 0 and '2 passed' in clean.stdout, clean.stdout + clean.stderr
    assert '1 passed' in _child(repo, 'pyproject.toml').stdout
    (repo / 'finding.txt').write_text('docs/tool/one.md:1: title: broken\n', encoding='utf-8')
    red = _child(repo, 'sample_test.py')
    assert red.returncode == 1 and '1 failed, 1 passed' in red.stdout, red.stdout + red.stderr
    assert 'expected 0 findings, found 1' in red.stdout and 'docs/tool/one.md:1: title: broken' in red.stdout
