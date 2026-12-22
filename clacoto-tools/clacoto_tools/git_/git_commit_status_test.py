"""Tests for `git_commit_status`: what CI answered for the commit — without gh and without network.

`subprocess.run` is stubbed: gh and git answers are prepared, but the decisions — merging
statuses with check-runs, remote parsing, head check and CLI exit codes —
are the module's.
"""
import subprocess
from collections import namedtuple

import pytest

from clacoto_tools.git_ import git_commit_status as m

Done = namedtuple('Done', 'returncode stdout stderr')


def test_repo_path_forms(monkeypatch):
    """`org/repo` from ssh- and https-remote github.com; a foreign host — RuntimeError."""
    for url, want in [('git@github.com:org/repo.git', '/org/repo'),
                      ('https://github.com/org/repo.git', '/org/repo'),
                      ('https://github.com/org/repo/', '/org/repo')]:
        _fake(monkeypatch, url + '\n')
        assert m._repo_path('.') == want, url
    _fake(monkeypatch, 'https://gitlab.com/o/r.git\n')
    with pytest.raises(RuntimeError, match='github.com'):
        m._repo_path('.')


def test_gh_missing_raises_clearly(monkeypatch):
    """No gh in the system — RuntimeError "gh not installed", not a traceback."""
    def run(argv, **kw):
        raise FileNotFoundError('gh')
    monkeypatch.setattr(m.subprocess, 'run', run)
    with pytest.raises(RuntimeError, match='gh not installed'):
        m.git_commit_status_checks('abc', repo='o/r')


def test_gh_error_wrapped_with_stderr(monkeypatch):
    """gh api errored — RuntimeError with the stderr tail."""
    def run(argv, **kw):
        raise subprocess.CalledProcessError(1, argv, stderr=b'HTTP 422 too large')
    monkeypatch.setattr(m.subprocess, 'run', run)
    with pytest.raises(RuntimeError, match='HTTP 422'):
        m.git_commit_status_checks('abc', repo='o/r')


def test_checks_merges_status_and_check_runs(monkeypatch):
    """Two sources together: old status, a fallen check-run and a running one without conclusion."""
    def gh(path):
        assert path.startswith('repos/o/r/commits/full_sha')
        if path.endswith('/status'):
            return _status_payload()
        return {'check_runs': [
            {'name': 'build-dev', 'status': 'completed', 'conclusion': 'failure',
             'html_url': 'h1'},
            {'name': 'setup', 'status': 'IN_PROGRESS', 'conclusion': None}]}
    monkeypatch.setattr(m, '_gh', gh)
    got = m.git_commit_status_checks('full_sha', repo='o/r')
    assert got['state'] == 'failure' and got['sha'] == 'full_sha'
    assert got['checks'] == {'ci/legacy': {'state': 'success', 'target_url': 'u1'},
                             'build-dev': {'state': 'failure', 'target_url': 'h1'},
                             'setup': {'state': 'in_progress', 'target_url': ''}}
    assert got['branch_head'] == ''


def test_check_run_overrides_same_context(monkeypatch):
    """A check-run with the same name overrides the old status — the fresher statement matters."""
    def gh(path):
        if path.endswith('/status'):
            return {'sha': 's', 'state': 'success',
                    'statuses': [{'context': 'build', 'state': 'success',
                                  'target_url': 'old'}]}
        return {'check_runs': [{'name': 'build', 'status': 'completed',
                                'conclusion': 'success'}]}
    monkeypatch.setattr(m, '_gh', gh)
    assert m.git_commit_status_checks('s', repo='o/r')['checks'] == \
        {'build': {'state': 'success', 'target_url': ''}}


def test_check_runs_absence_is_tolerated(monkeypatch):
    """No check-runs (ancient enterprise) — one status is enough, not a crash."""
    def gh(path):
        if path.endswith('/check-runs'):
            raise RuntimeError('gh api: 404')
        return {'sha': 's', 'statuses': [{'context': 'ci', 'state': 'pending'}]}
    monkeypatch.setattr(m, '_gh', gh)
    got = m.git_commit_status_checks('s', repo='o/r')
    assert got['state'] == 'pending'
    assert got['checks'] == {'ci': {'state': 'pending', 'target_url': ''}}


def test_is_head_prefix_and_mismatch(monkeypatch):
    """Run freshness: full sha and prefix — yes, another sha and empty answer — no."""
    _ls(monkeypatch, 'a' * 40 + '\trefs/heads/main\n')
    assert m.git_commit_status_is_head('a' * 40, 'main') is True
    assert m.git_commit_status_is_head('aaa', 'main') is True
    assert m.git_commit_status_is_head('b' * 40, 'main') is False
    _ls(monkeypatch, '')
    assert m.git_commit_status_is_head('a' * 40, 'ghost') is False


def test_is_head_failure_raises(monkeypatch):
    """ls-remote fell — RuntimeError with the branch, not a silent "not head"."""
    _ls(monkeypatch, fail=True)
    with pytest.raises(RuntimeError, match='ls-remote main'):
        m.git_commit_status_is_head('a' * 40, 'main')


@pytest.mark.parametrize('state, code', [('success', 0), ('pending', 3),
                                         ('failure', 4)])
def test_cli_exit_code_by_state(state, code, monkeypatch, capsys):
    """CLI codes: success 0, pending 3, everything else 4; output carries sha and checks."""
    monkeypatch.setattr(m, 'git_commit_status_checks', lambda sha, repo='': {
        'sha': sha, 'state': state, 'branch_head': '',
        'checks': {'ci': {'state': state, 'target_url': ''}}})
    with pytest.raises(SystemExit) as bad:
        m._cli(['deadbeef'])
    assert bad.value.code == code
    out = capsys.readouterr().out
    assert f'deadbee: {state}' in out and f'  ci: {state}' in out


def test_cli_head_resolves_through_git(monkeypatch, capsys):
    """Default sha HEAD — taken from git rev-parse before the gh request."""
    monkeypatch.setattr(m.subprocess, 'run',
                        lambda argv, **kw: Done(0, 'f' * 40 + '\n', ''))
    monkeypatch.setattr(m, 'git_commit_status_checks', lambda sha, repo='': {
        'sha': sha, 'state': 'success', 'branch_head': '', 'checks': {}})
    with pytest.raises(SystemExit) as bad:
        m._cli([])
    assert bad.value.code == 0
    assert 'fffffff: success' in capsys.readouterr().out


def _fake(monkeypatch, stdout=''):
    """Command stub: any command prints the prepared stdout."""
    def run(argv, **kw):
        return Done(0, stdout, '')
    monkeypatch.setattr(m.subprocess, 'run', run)


def _status_payload(state='failure'):
    return {'sha': 'full_sha', 'state': state,
            'statuses': [{'context': 'ci/legacy', 'state': 'success',
                         'target_url': 'u1'}]}


def _ls(monkeypatch, out='', fail=False):
    def run(argv, **kw):
        assert argv[:2] == ['git', '-C'] and 'ls-remote' in argv
        if fail:
            raise subprocess.CalledProcessError(128, argv, stderr=b'nope')
        return Done(0, out, '')
    monkeypatch.setattr(m.subprocess, 'run', run)
