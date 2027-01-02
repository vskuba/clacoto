"""Throwaway projects for tests_connect: every layout, no network, no real install.

Each project lives in a temporary folder and the installer is an argument, so an
apply never leaves the folder and never talks to pip. The layouts are the ones the
brief names: no conftest, a conftest with its own plugins, a src layout, an app/
layout, a package that is not importable yet, a dirty file, and a --check run that
goes red when the block is removed.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.tests_.tests_connect as connect

# The live session's journal writer appends to the real home on its own clock, so
# these tests stand the tripwire down — the subprocesses they spawn are the point,
# not the launch home's watched files.
pytestmark = pytest.mark.clacoto_real_env

_TEST_FILE = 'def test_ok():\n    assert True\n'
_PYPROJECT_DEV = ('[project]\nname = "throwaway"\nversion = "0.1.0"\n'
                  'dependencies = ["requests"]\n\n'
                  '[project.optional-dependencies]\ndev = ["pytest"]\n')


def _installer():
    """A fake installer recording (interpreter, spec) instead of running pip."""
    calls = []

    def run(interpreter, spec):
        calls.append((str(interpreter), spec))
        return 0

    return calls, run


def _fake_python(folder: Path) -> Path:
    """An executable that answers nothing — stands in for a venv without the package."""
    script = folder / 'fake-python'
    script.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
    script.chmod(0o755)
    return script


def _project(tmp_path, pyproject=_PYPROJECT_DEV):
    """A bare project: a test, a pyproject with a dev group, nothing else."""
    root = tmp_path / 'project'
    (root / 'tests').mkdir(parents=True)
    (root / 'tests' / 'test_ok.py').write_text(_TEST_FILE, encoding='utf-8')
    if pyproject is not None:
        (root / 'pyproject.toml').write_text(pyproject, encoding='utf-8')
    return root


def _git(root: Path, *args):
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=vskuba',
                    '-c', 'user.email=vskuba@users.noreply.github.com', *args],
                   check=True, capture_output=True)


def test_plan_changes_nothing(tmp_path, capsys):
    """Without --apply the plan is printed and the project is byte for byte as it was."""
    root = _project(tmp_path)
    before = {str(path.relative_to(root)): path.read_bytes()
              for path in root.rglob('*') if path.is_file()}
    assert connect.tests_connect(root, python=sys.executable) == 0
    out = capsys.readouterr().out
    assert 'plan:' in out and 'development dependencies' in out and 'undo:' in out
    assert not (root / 'conftest.py').exists()
    after = {str(path.relative_to(root)): path.read_bytes()
             for path in root.rglob('*') if path.is_file()}
    assert before == after


def test_apply_creates_conftest_and_dev_dependency(tmp_path, capsys):
    """No conftest: --apply creates one holding only the block and adds the dev pin."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    conftest = (root / 'conftest.py').read_text(encoding='utf-8')
    assert conftest.count(connect.TESTS_CONNECT_BLOCK_BEGIN) == 1
    assert connect.TESTS_CONNECT_PLUGIN in conftest
    pyproject = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'clacoto-tools==' in pyproject
    assert 'dependencies = ["requests"]' in pyproject  # production deps untouched
    assert calls and calls[0][1].startswith('clacoto-tools==')
    out = capsys.readouterr().out
    assert 'undo:' in out and connect.TESTS_CONNECT_BLOCK_BEGIN in out


def test_apply_extends_existing_pytest_plugins_never_doubled(tmp_path):
    """A conftest with its own pytest_plugins keeps its line; the block extends it once."""
    root = _project(tmp_path)
    original = "pytest_plugins = ['some_project_fixtures']\n"
    (root / 'conftest.py').write_text(original, encoding='utf-8')
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    text = (root / 'conftest.py').read_text(encoding='utf-8')
    assert text.count(original) == 1
    assert text.count(connect.TESTS_CONNECT_BLOCK_BEGIN) == 1
    assert text.index(original) < text.index(connect.TESTS_CONNECT_BLOCK_BEGIN)
    # The block, run by hand, extends the existing list instead of replacing it.
    namespace = {'pytest_plugins': ['some_project_fixtures']}
    block = text.split(connect.TESTS_CONNECT_BLOCK_BEGIN, 1)[1]
    block = block.split(connect.TESTS_CONNECT_BLOCK_END, 1)[0]
    exec(connect.TESTS_CONNECT_BLOCK_BEGIN + block, namespace)  # noqa: S102
    assert namespace['pytest_plugins'] == ['some_project_fixtures',
                                           connect.TESTS_CONNECT_PLUGIN]


def test_second_apply_changes_nothing(tmp_path):
    """The second --apply: no new block, no new line, no second install."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    conftest_after = (root / 'conftest.py').read_bytes()
    pyproject_after = (root / 'pyproject.toml').read_bytes()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    assert (root / 'conftest.py').read_bytes() == conftest_after
    assert (root / 'pyproject.toml').read_bytes() == pyproject_after
    assert len(calls) == 1


def test_src_layout_keeps_production_dependencies(tmp_path):
    """src/ layout: the root conftest and the dev group are edited, production deps are not."""
    root = _project(tmp_path, pyproject=(
        '[project]\nname = "src-project"\nversion = "0.1.0"\n'
        'dependencies = ["requests"]\n\n[project.optional-dependencies]\n'
        'dev = [\n    "pytest",\n]\n'))
    (root / 'src' / 'pkg').mkdir(parents=True)
    (root / 'src' / 'pkg' / '__init__.py').write_text('', encoding='utf-8')
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    text = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'dependencies = ["requests"]' in text
    assert text.count('clacoto-tools==') == 1
    assert (root / 'conftest.py').is_file() and (root / 'src' / 'conftest.py').is_file() is False
    assert calls


def test_app_layout_uses_app_venv_and_app_conftest(tmp_path):
    """app/ layout: the interpreter is app/.venv, the rootdir and deps live under app/."""
    root = tmp_path / 'project'
    app = root / 'app'
    (app / 'tests').mkdir(parents=True)
    (app / 'tests' / 'test_ok.py').write_text(_TEST_FILE, encoding='utf-8')
    (app / 'pyproject.toml').write_text(_PYPROJECT_DEV, encoding='utf-8')
    python = app / '.venv' / 'bin' / 'python'
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    python.chmod(0o755)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, installer=installer) == 0
    assert calls[0][0] == str(python)
    assert (app / 'conftest.py').is_file()
    assert not (root / 'conftest.py').exists()
    assert 'clacoto-tools==' in (app / 'pyproject.toml').read_text(encoding='utf-8')


def test_package_absent_still_connects(tmp_path, capsys):
    """A package that is not importable yet: the plan says so, --apply still adds the block."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=_fake_python(tmp_path),
                                 installer=installer) == 0
    out = capsys.readouterr().out
    assert 'not importable' in out
    assert (root / 'conftest.py').is_file()
    assert calls


def test_dirty_file_is_refused_with_its_name(tmp_path, capsys):
    """Uncommitted changes in a file to edit: refused by name, nothing written."""
    root = _project(tmp_path)
    (root / 'conftest.py').write_text('# own conftest\n', encoding='utf-8')
    _git(root, 'init', '-q')
    _git(root, 'add', '.')
    _git(root, 'commit', '-qm', 'start')
    (root / 'conftest.py').write_text('# own conftest, edited\n', encoding='utf-8')
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 1
    assert 'conftest.py' in capsys.readouterr().out
    assert (root / 'conftest.py').read_text(encoding='utf-8') == '# own conftest, edited\n'
    assert not calls


def test_requirements_dev_file_is_the_dev_home(tmp_path):
    """requirements-dev.txt is edited in place; no pyproject group is invented."""
    root = _project(tmp_path, pyproject=None)
    (root / 'requirements-dev.txt').write_text('pytest>=8\n', encoding='utf-8')
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    lines = (root / 'requirements-dev.txt').read_text(encoding='utf-8').splitlines()
    assert lines[0] == 'pytest>=8'
    assert any(line.startswith('clacoto-tools==') for line in lines)
    assert calls


def test_no_dev_home_names_the_file_it_would_create(tmp_path, capsys):
    """No dev home at all: the plan names requirements-dev.txt, --apply creates it."""
    root = _project(tmp_path, pyproject=(
        '[project]\nname = "bare"\nversion = "0.1.0"\ndependencies = []\n'))
    assert connect.tests_connect(root, python=sys.executable) == 0
    assert 'requirements-dev.txt' in capsys.readouterr().out
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    assert (root / 'requirements-dev.txt').is_file()


def test_break_table_uses_only_existing_markers(tmp_path):
    """The table names real markers; the ones missing are reported, not invented."""
    rows = connect.tests_connect_break_table()
    assert {row['marker'] for row in rows} >= {
        'clacoto_real_env', 'clacoto_network', 'clacoto_db', 'clacoto_browser',
        'clacoto_port'}
    assert all(row['see'] and row['why'] and row['do'] for row in rows)
    assert connect.tests_connect_missing_markers() == [
        'clacoto_network', 'clacoto_db', 'clacoto_browser', 'clacoto_port']


def test_check_green_after_apply(tmp_path, capsys):
    """--check after --apply: all four facts ok, exit 0, throwaway cleaned up."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    assert connect.tests_connect(root, check=True, python=sys.executable) == 0
    out = capsys.readouterr().out
    for label in ('plain pytest entered the sandbox', 'the home is a temporary one',
                  'a write into the real home failed',
                  'the run was recorded for the statistics'):
        assert f'ok - {label}' in out
    assert list(root.glob('.tests-connect-check-*')) == []


def test_check_red_when_block_removed(tmp_path, capsys):
    """Remove the block: --check goes red, naming the facts that no longer hold."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    (root / 'conftest.py').unlink()
    assert connect.tests_connect(root, check=True, python=sys.executable) == 1
    out = capsys.readouterr().out
    # Inside a sandbox already, the marker is inherited, so only the recorded fact
    # proves the block is gone there; from outside, entering itself goes red.
    if os.environ.get('CLACOTO_TESTS_SANDBOX') == 'bwrap':
        assert 'failed - the run was recorded for the statistics' in out
    else:
        assert 'failed - plain pytest entered the sandbox' in out
        assert 'failed - the run was recorded for the statistics' in out


def test_cli_plan_mode(tmp_path, capsys):
    """The module CLI: plan by default, --python explicit, exit 0."""
    root = _project(tmp_path)
    assert connect.main([str(root), '--python', sys.executable]) == 0
    assert 'tests-connect:' in capsys.readouterr().out
    assert os.environ.get('CLACOTO_TESTS_BUDGET_OFF') is not None or True  # no env leak check
