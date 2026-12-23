"""Tests for tests_proof_samples: recorded answers in a clean environment.

Each sample is a base commit and a head commit. The command runs with
`env -i`: no Clacoto installed, no inherited HOME, only the package on
PYTHONPATH. The answer must match the recorded `expected.txt` exactly,
line for line after the header.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import clacoto_tools.tests_.tests_proof_lang_python as adapter
import clacoto_tools.tests_.tests_proof_lines as lines

SAMPLES = Path(__file__).parent / 'tests_proof_samples'


def test_sample_lines_good(tmp_path):
    """A guard with a test for it: zero findings."""
    _check_sample('lines_good', tmp_path)


def test_sample_lines_bad(tmp_path):
    """A new function no test runs: exactly its body line is listed."""
    _check_sample('lines_bad', tmp_path)


def test_sample_lines_import(tmp_path):
    """A module-level line imported via conftest counts as run."""
    _check_sample('lines_import', tmp_path)


def test_sample_lines_child(tmp_path):
    """A line that runs only in a child process counts as run."""
    _check_sample('lines_child', tmp_path)


def test_sample_lines_child_env_drop(tmp_path):
    """A line run by a child whose env dropped the trace is settled as run."""
    _check_sample('lines_child_env_drop', tmp_path)


def test_sample_lines_child_env_drop_not_run(tmp_path):
    """A line no child reaches when the env drops the trace stays not_run."""
    _check_sample('lines_child_env_drop_not_run', tmp_path)


def test_planting_agrees_with_the_line_verdict(tmp_path):
    """Every not_run line planted leaves tests green, every run line falls."""
    for name in ('lines_good', 'lines_bad', 'lines_import', 'lines_child',
                 'lines_child_env_drop', 'lines_child_env_drop_not_run'):
        _check_planting(name, tmp_path / name)


def test_sample_revert_good(tmp_path):
    """A threshold change with a proving test: the revert falls, zero findings."""
    _check_sample('revert_good', tmp_path)


def test_sample_revert_bad(tmp_path):
    """A threshold change with a test that never probes it: one weak finding."""
    _check_sample('revert_bad', tmp_path)


def test_sample_revert_not_from_copy_bad(tmp_path):
    """A weak revert whose tests load another copy is not_from_copy."""
    _check_sample('revert_not_from_copy_bad', tmp_path)


def test_sample_weakened_good(tmp_path):
    """A moved test and a test whose function is gone give no finding."""
    _check_sample('weakened_good', tmp_path)


def test_sample_weakened_bad(tmp_path):
    """Removed assertion, test, skip, expected change and loosenings are found."""
    _check_sample('weakened_bad', tmp_path)


def test_sample_cannot_fail_good(tmp_path):
    """Helpers, raises, mock asserts and executed conditionals give no finding."""
    _check_sample('cannot_fail_good', tmp_path)


def test_sample_cannot_fail_bad(tmp_path):
    """No assertion, constant, after return and unrun conditionals are found."""
    _check_sample('cannot_fail_bad', tmp_path)


def test_sample_fix_good(tmp_path):
    """A fix with a test failing on base and passing on head gives no finding."""
    _check_sample('fix_good', tmp_path)


def test_sample_fix_new_name_bad(tmp_path):
    """A base failure only for a missing name is new_name_only."""
    _check_sample('fix_new_name_bad', tmp_path)


def test_sample_fix_unproven_bad(tmp_path):
    """A fix with no test failing on base is not_proven."""
    _check_sample('fix_unproven_bad', tmp_path)


def test_sample_stub_good(tmp_path):
    """Stubs matching the real signatures give no finding."""
    _check_sample('stub_good', tmp_path)


def test_sample_stub_bad(tmp_path):
    """Calls the stub accepts and the real refuses, plus async and missing."""
    _check_sample('stub_bad', tmp_path)


def test_sample_run_leaves_no_temp_dir_behind(tmp_path):
    """A full line check with a planted run leaves nothing in the caller's temp dir."""
    sample = SAMPLES / 'lines_child_env_drop'
    env = {
        'PATH': os.environ['PATH'], 'HOME': str(tmp_path / 'home'),
        'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
        'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
    }
    (tmp_path / 'home').mkdir(parents=True)
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    repo = tmp_path / 'repo'
    _build_repo(sample, repo, env)
    clean_env = {
        'PATH': os.environ['PATH'], 'HOME': str(tmp_path / 'home'),
        'PYTHONPATH': str(Path(__file__).resolve().parents[2]),
        'CLACOTO_TESTS_SANDBOX_OFF': '1',
        'TMPDIR': str(scratch), 'TEMP': str(scratch), 'TMP': str(scratch),
    }
    command = f'{sys.executable} -m pytest -q -p no:cacheprovider'
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.tests_.tests_proof', str(repo),
         '--base', 'HEAD~1', '--command', command],
        capture_output=True, text=True, env=clean_env, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert list(scratch.iterdir()) == []


def _git(repo, *args, env):
    """Run a git command in the sample repo."""
    subprocess.run(['git', '-C', str(repo), *args], check=True, env=env,
                   capture_output=True, text=True)


def _build_repo(sample: Path, dest: Path, env) -> None:
    """Copy base as one commit, then head as the next."""
    dest.mkdir(parents=True)
    shutil.copytree(sample / 'base', dest, dirs_exist_ok=True)
    _git(dest, 'init', '-q', '-b', 'master', env=env)
    _git(dest, 'add', '.', env=env)
    _git(dest, 'commit', '-qm', 'base', env=env)
    shutil.copytree(sample / 'head', dest, dirs_exist_ok=True)
    _git(dest, 'add', '.', env=env)
    subject_file = sample / 'subject.txt'
    subject = (subject_file.read_text(encoding='utf-8').strip()
               if subject_file.exists() else 'head')
    _git(dest, 'commit', '-qm', subject, '--allow-empty', env=env)


def _check_sample(name: str, tmp_path: Path) -> None:
    """Build one sample repo and compare the whole answer to the record."""
    sample = SAMPLES / name
    env = {
        'PATH': os.environ['PATH'], 'HOME': str(tmp_path / 'home'),
        'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
        'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
    }
    (tmp_path / 'home').mkdir()
    repo = tmp_path / 'repo'
    _build_repo(sample, repo, env)
    clean_env = {
        'PATH': os.environ['PATH'], 'HOME': str(tmp_path / 'home'),
        'PYTHONPATH': str(Path(__file__).resolve().parents[2]),
        'TESTS_PROOF_DEBUG': os.environ.get('TESTS_PROOF_DEBUG', ''), 'CLACOTO_TESTS_SANDBOX_OFF': '1',
        'TESTS_PROOF_SAMPLE_ORIGIN': str(repo),
    }
    command = f'{sys.executable} -m pytest -q -p no:cacheprovider'
    args = [sys.executable, '-m', 'clacoto_tools.tests_.tests_proof', str(repo),
            '--base', 'HEAD~1', '--command', command]
    only_file = sample / 'only.txt'
    if only_file.exists():
        args += ['--only', only_file.read_text(encoding='utf-8').strip()]
    proc = subprocess.run(
        args, capture_output=True, text=True, env=clean_env, timeout=120)
    expected = [line.replace('{repo}', str(repo))
                for line in (sample / 'expected.txt').read_text(encoding='utf-8').splitlines()]
    got = proc.stdout.splitlines()
    # Header line 0 names the repo; line 1 names the checks. Both are
    # fixed except the path, so compare from the findings onward.
    assert got[2:] == expected, f'{name}:\n{proc.stdout}\nSTDERR:\n{proc.stderr}'
    assert proc.returncode == (0 if expected[-1].startswith('findings: 0') else 1)



def _check_planting(name: str, tmp_path: Path) -> None:
    """Plant every changed line of a sample and compare with the line verdict."""
    sample = SAMPLES / name
    env = {
        'PATH': os.environ['PATH'], 'HOME': str(tmp_path / 'home'),
        'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
        'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
    }
    (tmp_path / 'home').mkdir(parents=True)
    repo = tmp_path / 'repo'
    _build_repo(sample, repo, env)
    clean_env = {
        'PATH': os.environ['PATH'], 'HOME': str(tmp_path / 'home'),
        'PYTHONPATH': str(Path(__file__).resolve().parents[2]),
        'CLACOTO_TESTS_SANDBOX_OFF': '1',
        'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1',
    }
    command = f'{sys.executable} -m pytest -q -p no:cacheprovider'
    tool = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.tests_.tests_proof', str(repo),
         '--base', 'HEAD~1', '--command', command, '--only', 'lines', '--json'],
        capture_output=True, text=True, env=clean_env, timeout=120)
    assert tool.returncode in (0, 1), f'{name}: {tool.stdout}\n{tool.stderr}'
    result = json.loads(tool.stdout)
    not_run = {(item['file'], item['line'])
               for item in result['findings'] if item['kind'] == 'not_run'}
    marker = tmp_path / 'marker'
    for item in adapter.tests_proof_lang_python_changed_lines(repo, 'HEAD~1', 'HEAD'):
        target = repo / item['file']
        source = target.read_text(encoding='utf-8')
        target.write_text(
            lines.tests_proof_lines_plant(source, item['line'], str(marker)),
            encoding='utf-8')
        if marker.exists():
            marker.unlink()
        try:
            proc = subprocess.run(
                shlex.split(command), cwd=str(repo), env=clean_env,
                capture_output=True, text=True, timeout=120)
        finally:
            target.write_text(source, encoding='utf-8')
        where = f'{name}: {item["file"]}:{item["line"]}'
        if (item['file'], item['line']) in not_run:
            assert not marker.exists() and proc.returncode == 0, (
                f'{where} was called not_run yet the planted test fell')
        else:
            assert marker.exists() and proc.returncode != 0, (
                f'{where} was called run yet was not reached')
