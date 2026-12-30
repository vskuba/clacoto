"""Tests for the release check: what it writes, what it leaves alone, and the check of `deploy_ship`."""
import subprocess
from pathlib import Path

import pytest

import clacoto.deploy_.deploy_integrate as di
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_ship_release as dr
import clacoto.pipeline_.pipeline_mark as pm
import clacoto.pipeline_.pipeline_release as pr
import clacoto.pipeline_.pipeline_step_environment as build_step
import clacoto.pipeline_.pipeline_step_checks as checks_step
import clacoto.pipeline_.pipeline_step_lock as lock_step
from clacoto.deploy_.deploy_lekalo14 import DeployLekalo14Lock
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403
from clacoto.deploy_.deploy_ship_test_helpers import _commit, _feature, _git, _make_repo, _row
from clacoto.pipeline_.pipeline_mark import pipeline_mark_fault, pipeline_mark_path, pipeline_mark_read


def test_a_release_without_a_check_does_not_start(tmp_path, _real_check):
    """No mark: nothing is landed, and the report names the command to run first."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    before = _git(repo, 'rev-parse', 'master')
    res = ds.deploy_ship(repo, ['feature'], push=True, worktree_root=tmp_path / 'base',
                         claude_home=tmp_path / 'claude', data_dir=tmp_path / 'data')
    assert not res['ok'] and _row(res, 'checked')['reason'] == 'not_checked'
    assert res['error'].endswith('feature --check')
    assert _git(repo, 'rev-parse', 'master') == before


def test_a_checked_branch_is_released_and_a_changed_one_is_not(tmp_path, _real_check):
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


def test_the_landing_repeats_no_test_of_a_checked_state(tmp_path, monkeypatch, _real_check):
    """The mark stands for the checks; a mark of another tree does not."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    res = _check(repo, tmp_path)
    assert res['ok'], res['error']

    def no_room(*_args):
        raise RuntimeError('no room')
    monkeypatch.setattr(checks_step, '_checks', no_room)
    other = di.deploy_integrate(str(repo), ['feature'], worktree_root=str(tmp_path / 'base'), checked_tree='0' * 40)
    assert not other['ok'] and 'no room' in other['error']
    done = ds.deploy_ship(repo, ['feature'], push=True, worktree_root=tmp_path / 'base',
                          claude_home=tmp_path / 'claude', data_dir=tmp_path / 'data')
    assert _row(done, 'integrate')['result'] == 'ok', done['error']


def test_a_neighbour_or_a_library_that_changed_asks_for_a_new_check(tmp_path, monkeypatch, _real_check):
    """The tests ran with them, so the mark is of no use after they moved; the report names them."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    monkeypatch.setattr(pr, 'pipeline_mark_around', lambda _main: {'beside': 'a' * 40, 'libraries': 'one'})
    assert _check(repo, tmp_path)['ok']
    ask = dict(data_dir=tmp_path / 'data', repo_name=repo.name, main=repo, live='', refs=['feature'],
               head=_git(repo, 'rev-parse', 'master'))
    monkeypatch.setattr(pm, 'pipeline_mark_around', lambda _main: {'beside': 'b' * 40, 'libraries': 'one', 'new': 'c'})
    assert pipeline_mark_fault(**ask) == 'changed after the check: beside, new'
    monkeypatch.setattr(pr, 'pipeline_mark_around', pm.pipeline_mark_around)
    assert 'landing' in [one['step'] for one in _check(repo, tmp_path)['steps']], 'the tests run again'
    assert pipeline_mark_fault(**ask) == ''


def test_the_core_is_marked_with_every_repository_beside_it(tmp_path, monkeypatch):
    """An edit that is not committed changes nothing; a commit does."""
    core, _remote = _make_repo(tmp_path)
    beside, _other = _make_repo(tmp_path, name='beside')
    (core / 'src' / 'clacoto' / 'clacoto').mkdir(parents=True)
    monkeypatch.setattr(pm, 'deploy_tests_roots', lambda main: [main, beside])
    first = pm.pipeline_mark_around(core)
    assert first['beside'] == _git(beside, 'rev-parse', 'HEAD') and first['libraries']
    (beside / 'draft.txt').write_text('x', encoding='utf-8')
    assert pm.pipeline_mark_around(core) == first
    _commit(beside, 'more.txt', 'x', 'one more')
    assert pm.pipeline_mark_around(core)['beside'] != first['beside']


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


def test_a_plugin_in_a_subfolder_is_checked_itself_and_not_the_empty_root(tmp_path, monkeypatch):
    """The list holds the new state of the plugin, and the lock reads the rules of its folder."""
    repo, _remote = _make_repo(tmp_path, name='several')
    _git(repo, 'rm', '-q', 'pyproject.toml')
    _commit(repo, 'one/pyproject.toml', '[project]\nname = "one"\nversion = "0.2.0"\ndependencies = []\n', 'plugin one')
    _commit(repo, 'one/.lekalo14/patterns.yaml', 'patterns: []\n', 'the rules of one')
    monkeypatch.setattr(lock_step, '_ship_live_commit', lambda *_a: 'f' * 40)
    monkeypatch.setattr(lock_step, 'deploy_lekalo14_command', lambda: ['lekalo14'])
    seen = {}

    def lock(root, *_rest):
        seen['rules'] = (root / '.lekalo14' / 'patterns.yaml').is_file()
        return DeployLekalo14Lock(base='f' * 40)

    def build(run):
        seen['rows'] = [(one['name'], one['subdirectory'], one['source'] == run.copy.as_uri())
                        for one in run.release['packages'] if one['commit'] == _git(run.copy, 'rev-parse', 'HEAD')]

    monkeypatch.setattr(lock_step, 'deploy_lekalo14_lock', lock)
    monkeypatch.setattr(pr, 'PIPELINE_RELEASE_STEPS', tuple(
        pr.PipelineStep(one.name, one.branch, build if one.name == 'environment' else one.action)
        for one in pr.PIPELINE_RELEASE_STEPS if one.name in ('lock', 'versions', 'environment')))
    res = _check(repo / 'one', tmp_path, refs=())
    assert res['ok'], res['error']
    assert seen == {'rules': True, 'rows': [('one', 'one', True)]}


def test_the_live_commit_of_a_plugin_in_a_subfolder_is_found(tmp_path, monkeypatch):
    """A release list marks such a plugin with its folder; without the commit its lock would be skipped."""
    repo, _remote = _make_repo(tmp_path, name='several')
    _commit(repo, 'one/pyproject.toml', '[project]\nname = "one"\nversion = "0.2.0"\n', 'plugin one')
    monkeypatch.setattr(dr, '_ship_current_list_stamp', lambda _data: 'live')
    monkeypatch.setattr(dr, '_ship_read_release', lambda _path: {'packages': [
        {'name': 'other', 'commit': 'a' * 40}, {'name': 'one', 'subdirectory': 'one', 'commit': 'b' * 40}]})
    assert dr._ship_live_commit(tmp_path / 'data', repo / 'one') == 'b' * 40


def test_a_step_without_an_installation_says_why():
    """A library that an installed package pins is not built by itself."""
    class Run:
        pinned = 'pinned by a neighbour'
    assert build_step.pipeline_step_environment(Run) == 'pinned by a neighbour'


def _red(_run):
    raise pr.PipelineStop('no room')


@pytest.fixture
def _real_check(_release_mark_off):
    """The real check: the other release tests run without it."""
    _release_mark_off.undo()


def _check(repo, tmp_path, refs=('feature',)):
    return pr.pipeline_release_check(repo, refs, tmp_path / 'data', tmp_path / 'claude', tmp_path / 'base')


def test_the_landing_report_prints_every_inner_step_seconds(monkeypatch):
    """The check report names the seconds of each inner landing step, not only the step."""
    import clacoto.pipeline_.pipeline_step_landing as landing_step

    class Run:
        main = Path('.')
        refs = ['feature']
        work_root = Path('.')
        landed = ''

    got = {'ok': True, 'head': 'a' * 40, 'ahead': ['x'],
           'steps': [
               {'step': 'worktree', 'result': 'ok', 'sec': 1.25},
               {'step': 'pick', 'result': 'ok', 'sec': 2.5},
               {'step': 'test', 'result': 'fail', 'sec': 9.0}]}
    monkeypatch.setattr(landing_step, 'deploy_integrate', lambda *_a, **_k: got)
    detail = landing_step.pipeline_step_landing(Run())
    assert 'worktree 1.25s' in detail and 'pick 2.50s' in detail
    assert 'test' not in detail
    res = {'repo': 'core', 'default': 'master', 'head': 'b' * 40, 'steps': [
        {'step': 'landing', 'result': 'ok', 'sec': 3.0, 'detail': detail, 'reason': ''}],
        'consent': '', 'ok': True, 'error': ''}
    text = ds._ship_check_format(res)
    assert 'worktree 1.25s' in text and 'pick 2.50s' in text
