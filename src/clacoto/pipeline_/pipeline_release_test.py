"""Tests for the release check: what it writes, what it leaves alone, and the gate of `deploy_ship`."""
import subprocess

import pytest

import clacoto.deploy_.deploy_ship as ds
import clacoto.pipeline_.pipeline_release as pr
import clacoto.pipeline_.pipeline_step_environment as build_step
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403
from clacoto.deploy_.deploy_ship_test_helpers import _commit, _feature, _git, _make_repo, _row
from clacoto.pipeline_.pipeline_mark import pipeline_mark_fault, pipeline_mark_path, pipeline_mark_read


def test_a_release_without_a_check_does_not_start(tmp_path, _gate):
    """No mark: nothing is landed, and the report names the command to run first."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    before = _git(repo, 'rev-parse', 'master')
    res = ds.deploy_ship(repo, ['feature'], push=True, worktree_root=tmp_path / 'base',
                         claude_home=tmp_path / 'claude', data_dir=tmp_path / 'data')
    assert not res['ok'] and _row(res, 'checked')['reason'] == 'not_checked'
    assert res['error'].endswith('feature --check')
    assert _git(repo, 'rev-parse', 'master') == before


def test_a_checked_branch_is_released_and_a_changed_one_is_not(tmp_path, _gate):
    """The mark holds for the branch as it was, also after the landing with its version commit."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    base = _git(repo, 'rev-parse', 'master')
    res = _check(repo, tmp_path)
    assert res['ok'], res['error']
    assert _git(repo, 'rev-parse', 'master') == base, 'the check lands nothing'
    assert 'check' not in _git(repo, 'worktree', 'list').replace(str(tmp_path), ''), 'its copy is gone'
    ask = dict(data_dir=tmp_path / 'data', repo_name=repo.name, main=repo)
    assert pipeline_mark_fault(**ask, live='', refs=['feature'], head=base) == ''
    assert 'went live' in pipeline_mark_fault(**ask, live='other', refs=['feature'], head=base)
    done = ds.deploy_ship(repo, ['feature'], push=True, worktree_root=tmp_path / 'base',
                          claude_home=tmp_path / 'claude', data_dir=tmp_path / 'data')
    assert [one['result'] for one in done['steps'] if one['step'] in ('checked', 'landed')] == ['ok', 'ok'], done['error']
    head = _git(repo, 'rev-parse', 'master')
    assert pipeline_mark_fault(**ask, live='', head=head) == ''
    _commit(repo, 'more.txt', 'x', 'one more')
    assert 'not the checked one' in pipeline_mark_fault(**ask, live='', head=_git(repo, 'rev-parse', 'master'))


def test_the_installer_can_fetch_the_checked_commit(tmp_path, monkeypatch):
    """The picked commit is on no branch, so an installer finds it only at the address of the copy."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _git(repo, 'commit', '-q', '--allow-empty', '-m', 'the default branch went on')
    seen = []

    def build(run):
        row = next(one for one in run.release['packages'] if one['commit'] == _git(run.copy, 'rev-parse', 'HEAD'))
        clone = tmp_path / 'clone'
        subprocess.run(['git', 'clone', '-q', '--no-local', row['source'], str(clone)], check=True)
        seen.append(_git(clone, 'cat-file', '-t', row['commit']))

    monkeypatch.setattr(pr, 'PIPELINE_RELEASE_STEPS', tuple(
        pr.PipelineStep(one.name, one.branch, build if one.name == 'environment' else one.action)
        for one in pr.PIPELINE_RELEASE_STEPS if one.name in ('versions', 'environment')))
    _check(repo, tmp_path)
    assert seen == ['commit']


def test_both_halves_report_and_no_mark_is_left(tmp_path, monkeypatch):
    """A red suite and a red build stand in one report; the mark is not written."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    monkeypatch.setattr(pr, 'PIPELINE_RELEASE_STEPS', tuple(
        one if one.name not in ('landing', 'environment') else pr.PipelineStep(one.name, one.branch, _red) for one in pr.PIPELINE_RELEASE_STEPS))
    res = _check(repo, tmp_path)
    assert not res['ok'] and 'landing: no room' in res['error'] and 'environment: no room' in res['error']
    assert not pipeline_mark_path(tmp_path / 'data', repo.name).exists()
    text = ds._ship_check_format(res)
    assert 'NOT READY' in text and 'no room' in text


def test_a_checked_landing_is_not_checked_twice(tmp_path, monkeypatch):
    """The same state against another live release repeats only the installation."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    first = _check(repo, tmp_path)
    assert first['ok'], first['error']
    again = _check(repo, tmp_path)
    assert again['ok'] and 'landing' not in [one['step'] for one in again['steps']]
    assert pipeline_mark_read(tmp_path / 'data', repo.name)['tree'] == again['tree']


def test_a_step_without_an_installation_says_why():
    """A library that an installed package pins is not built by itself."""
    class Run:
        pinned = 'pinned by a neighbour'
    assert build_step.pipeline_step_environment(Run) == 'pinned by a neighbour'


def _red(_run):
    raise pr.PipelineStop('no room')


@pytest.fixture
def _gate(_release_mark_off):
    """The real gate: the other release tests run without it."""
    _release_mark_off.undo()


def _check(repo, tmp_path, refs=('feature',)):
    return pr.pipeline_release_check(repo, refs, tmp_path / 'data', tmp_path / 'claude', tmp_path / 'base')
