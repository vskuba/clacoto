"""Tests for deploy_batch: the group expansion, the pure bisect plan and the fast-lane call.

No worktree and no subprocess here but the read-only git calls of the grouping; the bisect
planner is driven by a fake `run` callable that answers from a set of known-red subsets.
"""
import subprocess

from pathlib import Path

from clacoto.deploy_.deploy_batch import (deploy_batch_bisect, deploy_batch_docs_only,
                                          deploy_batch_format, deploy_batch_groups)


# ————— the grouping —————

def test_branches_expand_to_commits_ahead_in_order(tmp_path):
    """A branch group carries its ahead commits oldest first; the group order is the caller's."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'first')
    _commit(repo, 'a.txt', 'one\n', 'first-a')
    _commit(repo, 'b.txt', 'two\n', 'first-b')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'second')
    _commit(repo, 'c.txt', 'three\n', 'second-a')
    _git(repo, 'checkout', '-q', 'master')

    groups, notes = deploy_batch_groups(repo, 'master', ['second', 'first'])

    assert [one['ref'] for one in groups] == ['second', 'first']
    assert [one['shas'] for one in groups[0:1]] == [_git_shas(repo, 'master..second')]
    assert groups[1]['shas'] == _git_shas(repo, 'master..first')
    subjects = _git(repo, 'log', '--reverse', '--format=%s', 'master..first').splitlines()
    assert subjects == ['first-a', 'first-b']           # oldest first, as the picks apply it
    assert notes == []


def test_a_branch_with_nothing_ahead_is_an_empty_group_with_a_note(tmp_path):
    """A merged branch contributes an empty group and a note, never a failure."""
    repo = _repo(tmp_path)
    _git(repo, 'branch', 'flat')

    groups, notes = deploy_batch_groups(repo, 'master', ['flat'])

    assert groups == [{'ref': 'flat', 'shas': [], 'branch': True}]
    assert notes == ['flat: nothing ahead of master']


def test_a_bare_sha_is_a_group_of_one_and_an_unknown_ref_raises(tmp_path):
    """A commit ref is its own group; a typo stops the batch with git's own words."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'side')
    _commit(repo, 'a.txt', 'one\n', 'side commit')
    sha = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')

    groups, _notes = deploy_batch_groups(repo, 'master', [sha])
    assert groups == [{'ref': sha, 'shas': [sha], 'branch': False}]

    try:
        deploy_batch_groups(repo, 'master', ['no-such-ref'])
        raise AssertionError('an unknown ref must raise')
    except RuntimeError as err:
        assert 'unknown ref' in str(err)


# ————— the bisect plan —————

def test_bisect_finds_the_breaking_middle_group():
    """Four groups, the set breaks as soon as group 1 joins: prefix 1 green, 1 culprit."""
    run = _fake_run({(0, 1), (0, 1, 2), (0, 1, 2, 3), (1,), (1, 2), (1, 3)})
    plan = deploy_batch_bisect(run, 4)
    assert plan['culprits'] == [1]
    assert plan['green'] == [0, 2, 3]
    assert all(one['indices'] != [0, 1, 2, 3] for one in plan['runs'])   # the paid full set


def test_bisect_single_group_costs_no_extra_run():
    """One group, one known-red run: it is its own culprit, no second suite is paid."""
    run = _fake_run({(0,)})
    plan = deploy_batch_bisect(run, 1)
    assert plan == {'green': [], 'culprits': [0], 'runs': []}


def test_bisect_keeps_the_green_tail_after_a_breaking_prefix():
    """Group 0 breaks everything; the tail groups stay green and are kept in order."""
    run = _fake_run({(0,), (0, 1), (0, 1, 2)})
    plan = deploy_batch_bisect(run, 3)
    assert plan['green'] == [1, 2] and plan['culprits'] == [0]
    assert len(run.calls) <= 1 + 2          # halving + the tail probe, each run reported


def test_bisect_reports_every_extra_run():
    """Each re-run is a row of the plan: the subset it tried and what it answered."""
    run = _fake_run({(0, 1), (1,)})
    plan = deploy_batch_bisect(run, 2)
    assert [(one['indices'], one['green']) for one in plan['runs']] == [([0], True)]
    assert plan['green'] == [0] and plan['culprits'] == [1]
    assert 'run 1' in deploy_batch_format(plan)


def test_bisect_all_green_prefix_still_probes_the_tail_alone():
    """The full set was red yet its whole prefix is green: the last group is the culprit."""
    run = _fake_run({(0, 1, 2)})
    plan = deploy_batch_bisect(run, 3)
    assert plan['green'] == [0, 1] and plan['culprits'] == [2]


def test_bisect_two_groups_never_repeats_the_paid_full_set():
    """Two groups, the set is red: the prefix probe and the tail alone — the full set again
    is never run, its red answer is inherited."""
    run = _fake_run({(0, 1), (0,)})
    plan = deploy_batch_bisect(run, 2)
    assert run.calls == [(0,), (1,)]
    assert plan['green'] == [1] and plan['culprits'] == [0]


# ————— the fast lane classification —————

def test_docs_only_accepts_docs_and_assets_alone():
    """Markdown, HTML and images are the fast lane; one code line moves it to the suite."""
    assert deploy_batch_docs_only(['docs/tool/deploy_integrate.md', 'docs/reference/clacoto_about.html',
                                   'site/img/logo.png', 'LICENSE.md'])


def test_docs_only_refuses_code_tests_and_config():
    """A source, test, config or lock path is code; so is a file with no extension."""
    for paths in (['src/clacoto/deploy_/deploy_integrate.py'],
                  ['tests/x_test.py'], ['conftest.py'], ['pyproject.toml'],
                  ['uv.lock'], ['docs/diagram'], ['README.md', 'hooks/hook.py']):
        assert not deploy_batch_docs_only(paths), paths
    assert not deploy_batch_docs_only([])


# ————— helpers —————
def _fake_run(red_subsets):
    """A run callable: red for the listed tuples of indices, green otherwise; counts calls."""
    calls = []
    red = {frozenset(one) for one in red_subsets}

    def run(indices):
        calls.append(tuple(indices))
        return frozenset(indices) not in red
    run.calls = calls
    return run

def _repo(tmp_path, name='demo') -> Path:
    """A synthetic repo on master with one base commit."""
    repo = tmp_path / name
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, 'file.txt', 'base\n', 'base')
    return repo


def _commit(repo, file, text, message) -> None:
    """Write one file and commit everything under the test identity."""
    (repo / file).write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _git_shas(repo, spec) -> list:
    """`rev-list --reverse` as a list — the expected group contents."""
    return _git(repo, 'rev-list', '--reverse', spec).split()


def _git(repo, *args) -> str:
    """A git call that must succeed, under the test identity."""
    got = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                          '-C', str(repo), *args], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, (args, got.stderr)
    return got.stdout.strip()
