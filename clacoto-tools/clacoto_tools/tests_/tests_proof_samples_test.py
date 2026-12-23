"""Tests for tests_proof_samples: recorded answers in a clean environment.

Each sample is a base commit and a head commit. The command runs with
`env -i`: no Clacoto installed, no inherited HOME, only the package on
PYTHONPATH. The answer must match the recorded `expected.txt` exactly,
line for line after the header.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

SAMPLES = Path(__file__).parent / 'tests_proof_samples'


def test_sample_lines_good(tmp_path):
    """A guard with a test for it: zero findings."""
    _check_sample('lines_good', tmp_path)


def test_sample_lines_bad(tmp_path):
    """A new function no test runs: exactly its body line is listed."""
    _check_sample('lines_bad', tmp_path)


def test_sample_revert_good(tmp_path):
    """A threshold change with a proving test: the revert falls, zero findings."""
    _check_sample('revert_good', tmp_path)


def test_sample_revert_bad(tmp_path):
    """A threshold change with a test that never probes it: one weak finding."""
    _check_sample('revert_bad', tmp_path)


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
    _git(dest, 'commit', '-qm', 'head', '--allow-empty', env=env)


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
    }
    command = f'{sys.executable} -m pytest -q -p no:cacheprovider'
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.tests_.tests_proof', str(repo),
         '--base', 'HEAD~1', '--command', command],
        capture_output=True, text=True, env=clean_env, timeout=120)
    expected = (sample / 'expected.txt').read_text(encoding='utf-8').splitlines()
    got = proc.stdout.splitlines()
    # Header line 0 names the repo; line 1 names the checks. Both are
    # fixed except the path, so compare from the findings onward.
    assert got[2:] == expected, f'{name}:\n{proc.stdout}\nSTDERR:\n{proc.stderr}'
    assert proc.returncode == (0 if expected[-1].startswith('findings: 0') else 1)
