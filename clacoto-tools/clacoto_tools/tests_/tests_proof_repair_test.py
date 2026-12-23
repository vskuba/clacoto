"""Tests for tests_proof_fix: applicability and new-name detection."""

import subprocess

import clacoto_tools.tests_.tests_proof_repair as repair


def test_fix_only_runs_for_a_subject_starting_with_fix(tmp_path):
    """A commit subject whose first word is fix enables the check."""
    repo = _repo(tmp_path, 'fix: the limit')
    assert repair._says_fix(repo, 'HEAD~1', 'HEAD') is True


def test_fix_skips_other_commit_subjects(tmp_path):
    """A subject not starting with fix does not enable the check."""
    repo = _repo(tmp_path, 'change the limit')
    assert repair._says_fix(repo, 'HEAD~1', 'HEAD') is False
    assert repair.tests_proof_repair_run(
        {'repo': str(repo), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}) == []


def test_fix_new_name_only_error_texts():
    """A missing name on the old code is new_name_only; a plain assert is not."""
    assert repair._new_name_only("NameError: name 'added' is not defined") is True
    assert repair._new_name_only(
        "AttributeError: module 'calc' has no attribute 'added'") is True
    assert repair._new_name_only('AssertionError: assert 10 == 5') is False


def _repo(tmp_path, subject):
    """A tiny git repository with a base and a head commit."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    env = {'PATH': __import__('os').environ['PATH'], 'HOME': str(tmp_path),
           'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    subprocess.run(['git', 'init', '-q', '-b', 'master'], cwd=repo,
                   check=True, env=env)
    (repo / 'calc.py').write_text('def limit(x):\n    return min(x, 10)\n',
                                  encoding='utf-8')
    subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True, env=env)
    subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'base'],
                   check=True, env=env)
    (repo / 'calc.py').write_text('def limit(x):\n    return min(x, 5)\n',
                                  encoding='utf-8')
    subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True, env=env)
    subprocess.run(['git', '-C', str(repo), 'commit', '-qm', subject],
                   check=True, env=env)
    return repo
