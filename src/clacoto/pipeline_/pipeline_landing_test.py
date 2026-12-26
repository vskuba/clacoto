"""The landing loop's frozen behaviour: whole row lists, default heads and tags.

Search: frozen integration rows, landing behaviour before the pipeline split, default head and tags.

Every case runs the real `deploy_integrate` on the synthetic repositories and fake check
commands of `deploy_integrate_test`; the expected rows, default head and local tags were
written down from that loop before the steps moved out of `deploy_integrate.py`.
"""
import os
from unittest import mock

import pytest

from clacoto.pipeline_ import pipeline_step_checks as _fast_module
from clacoto.deploy_.deploy_integrate_test import (
    _base_repo,
    _commit,
    _counters_branch,
    _counters_repo,
    _dependent_extension,
    _git,
    _profile,
    _repo,
    _run,
    _version_declarations,
)
from clacoto_tools.config_.config_root import config_root_git


def test_freeze_clean_land(tmp_path):
    """A clean landing lands its pick, bumps the declared patch and tags it locally."""
    _check_case('clean_land', *_case_clean_land(tmp_path))


def test_freeze_clean_run_without_land(tmp_path):
    """A clean run without `--land` stops after verifying and skips the land row."""
    _check_case('clean_run_without_land', *_case_clean_run_without_land(tmp_path))


def test_freeze_pick_conflict(tmp_path):
    """A real pick conflict stops the single loop before any check."""
    _check_case('pick_conflict', *_case_pick_conflict(tmp_path))


def test_freeze_conflict_solved_by_counters(tmp_path):
    """Two branches editing the same shared counters are merged by the counter rules."""
    _check_case('conflict_solved_by_counters', *_case_conflict_solved_by_counters(tmp_path))


def test_freeze_precheck_red(tmp_path):
    """A red precheck stops the run at the precheck row."""
    _check_case('precheck_red', *_case_check_red(tmp_path, 'precheck'))


def test_freeze_lint_red(tmp_path):
    """A red lint stops the run at the lint row."""
    _check_case('lint_red', *_case_check_red(tmp_path, 'lint'))


def test_freeze_test_red(tmp_path):
    """A red test stops the run at the test row."""
    _check_case('test_red', *_case_check_red(tmp_path, 'test'))


def test_freeze_smoke_red(tmp_path):
    """A red smoke stops the run at the smoke row."""
    _check_case('smoke_red', *_case_check_red(tmp_path, 'smoke'))


def test_freeze_no_smoke(tmp_path):
    """`--no-smoke` leaves the smoke row skipped and the run green."""
    _check_case('no_smoke', *_case_no_smoke(tmp_path))


def test_freeze_fast_selection(tmp_path):
    """The fast selection runs only the selected test and marks the test row fast."""
    _check_case('fast_selection', *_case_fast_selection(tmp_path))


def test_freeze_dependent_red(tmp_path):
    """A red extension test stops the run at the dependent row."""
    _check_case('dependent_red', *_case_dependent_red(tmp_path))


def test_freeze_downstream_skipped(tmp_path):
    """A profile without `downstream` skips the downstream row."""
    _check_case('downstream_skipped', *_case_downstream_skipped(tmp_path))


def test_freeze_wrong_identity(tmp_path):
    """A commit e-mail different from the profile identity stops before the landing."""
    _check_case('wrong_identity', *_case_wrong_identity(tmp_path))


def test_freeze_default_branch_moved(tmp_path):
    """A default branch that moved during the run refuses the landing."""
    _check_case('default_branch_moved', *_case_default_branch_moved(tmp_path))


def test_freeze_tracked_changes_in_main_checkout(tmp_path):
    """A tracked modification in the main checkout refuses the landing."""
    _check_case('tracked_changes_in_main_checkout',
                *_case_tracked_changes_in_main_checkout(tmp_path))


def test_freeze_no_bump(tmp_path):
    """`--no-bump` skips the bump commit but tags the declared version on the landed commit."""
    _check_case('no_bump', *_case_no_bump(tmp_path))


def test_freeze_already_landed(tmp_path):
    """A second run after the landing is a green no-op."""
    _check_case('already_landed', *_case_already_landed(tmp_path))


def test_freeze_batch_green(tmp_path):
    """A green batch picks every branch, runs one check cycle and lands the set."""
    _check_case('batch_green', *_case_batch_green(tmp_path))


def test_freeze_batch_with_one_conflicting_branch(tmp_path):
    """A conflicting branch is skipped while the rest of the batch lands."""
    _check_case('batch_with_one_conflicting_branch',
                *_case_batch_with_one_conflicting_branch(tmp_path))


def test_freeze_batch_red_with_one_culprit(tmp_path):
    """A red batch bisects to the culprit and lands the green set."""
    _check_case('batch_red_with_one_culprit', *_case_batch_red_with_one_culprit(tmp_path))


def test_freeze_merge_commit_refused(tmp_path):
    """A ref carrying a merge commit is refused before any work."""
    _check_case('merge_commit_refused', *_case_merge_commit_refused(tmp_path))


def test_freeze_unknown_ref(tmp_path):
    """An unknown ref is refused with a pick failure row."""
    _check_case('unknown_ref', *_case_unknown_ref(tmp_path))


@pytest.fixture(autouse=True)
def _frozen_git_identity(monkeypatch):
    """Fixed dates and identities make the frozen default heads reproducible."""
    values = {
        'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
        'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com',
        'GIT_AUTHOR_DATE': '2001-02-03T04:05:06 +0000',
        'GIT_COMMITTER_DATE': '2001-02-03T04:05:06 +0000',
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def _observe(repo, outcome):
    """The frozen observation: rows as (step, result, reason), default head and tags."""
    head = config_root_git(repo, 'rev-parse', 'master')
    tags = config_root_git(repo, 'tag', '--list').splitlines()
    if isinstance(outcome, BaseException):
        return {'rows': [], 'head': head, 'tags': tags, 'error': str(outcome)}
    rows = [(one['step'], one['result'], one['reason']) for one in outcome['steps']]
    return {'rows': rows, 'head': head, 'tags': tags}


def _check_case(name, repo, outcome):
    """Compare one case with the values frozen from the pre-pipeline loop."""
    assert _observe(repo, outcome) == _EXPECTED[name]


def _case_clean_land(tmp_path):
    repo = _repo(tmp_path)
    _version_declarations(repo)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    return repo, _run(repo, ['feature'], tmp_path, land=True)


def _case_clean_run_without_land(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to verify')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    return repo, _run(repo, ['feature'], tmp_path)


def _case_pick_conflict(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'file.txt', 'feature\n', 'feature edit')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'file.txt', 'master\n', 'master edit')
    _profile(repo)
    return repo, _run(repo, ['feature'], tmp_path)


def _case_conflict_solved_by_counters(tmp_path):
    repo = _counters_repo(tmp_path)
    _counters_branch(repo, 'left', level=6, names=('a:one', 'a:two', 'a:left'))
    _counters_branch(repo, 'right', level=6, names=('a:one', 'a:two', 'a:right'))
    _profile(repo)
    return repo, _run(repo, ['left', 'right'], tmp_path, batch=False)


def _case_check_red(tmp_path, name):
    repo = _repo(tmp_path)
    if name == 'test':
        _profile(repo, test='false')
        return repo, _run(repo, ['HEAD'], tmp_path)
    _profile(repo)
    body = {
        'precheck': 'echo \'CLACOTO_JSON:[{"level":"stop","where":"fake:1","what":"bad"}]\'',
        'lint': 'case "$*" in *clacoto.deploy_.deploy_lint*) echo lint-bad; exit 1;; *) echo \'CLACOTO_JSON:[]\';; esac',
        'smoke': 'case "$*" in *deploy_smoke*) echo \'CLACOTO_JSON:[{"level":"stop","where":"fake:1","what":"bad"}]\';; *) echo \'CLACOTO_JSON:[]\';; esac',
    }[name]
    script = tmp_path / 'fake-checks-python'
    script.write_text('#!/bin/sh\n' + body + '\n', encoding='utf-8')
    script.chmod(0o755)
    env = {key: value for key, value in os.environ.items()
           if key != 'CLACOTO_TESTS_FULL'}
    launch = lambda core_root, checks_land: {'python': str(script), 'env': env}
    with mock.patch.object(_fast_module, '_integrate_checks_launch', launch):
        return repo, _run(repo, ['HEAD'], tmp_path)


def _case_no_smoke(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo)
    return repo, _run(repo, ['HEAD'], tmp_path, no_smoke=True)


def _case_fast_selection(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo)
    _commit(repo, 'selected_env_test.py', 'def test_selected():\n    pass\n',
            'a selected test that checks the fast marker')
    _commit(repo, 'unselected_boom_test.py', 'def test_boom():\n    assert False\n',
            'an unselected failing test')
    decision = {'full': False, 'reasons': [], 'tests': ['selected_env_test.py']}
    with mock.patch.object(_fast_module, '_fast_select',
                           lambda wt, default, python: decision):
        return repo, _run(repo, ['HEAD'], tmp_path, fast=True)


def _case_dependent_red(tmp_path):
    repo = _base_repo(tmp_path)
    _profile(repo)
    _dependent_extension(tmp_path, 'def test_red():\n    assert False\n')
    return repo, _run(repo, ['HEAD'], tmp_path)


def _case_downstream_skipped(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo)
    return repo, _run(repo, ['HEAD'], tmp_path)


def _case_wrong_identity(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'authored')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo, identity_email='other@example.com')
    return repo, _run(repo, ['feature'], tmp_path, land=True)


def _case_default_branch_moved(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo, test='git -C ../../demo commit --allow-empty -qm "default moves"')
    return repo, _run(repo, ['feature'], tmp_path, land=True)


def _case_tracked_changes_in_main_checkout(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo)
    (repo / 'file.txt').write_text('edited\n', encoding='utf-8')
    return repo, _run(repo, ['HEAD'], tmp_path, land=True)


def _case_no_bump(tmp_path):
    repo = _repo(tmp_path)
    _version_declarations(repo)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    return repo, _run(repo, ['feature'], tmp_path, land=True, no_bump=True)


def _case_already_landed(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'landed once')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    first = _run(repo, ['feature'], tmp_path, land=True)
    assert first['ok'], first['error']
    return repo, _run(repo, ['feature'], tmp_path, land=True)


def _case_batch_green(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo)
    for name, file in (('one', 'a.py'), ('two', 'b.py'), ('three', 'c.py')):
        _git(repo, 'checkout', '-qb', name)
        _commit(repo, file, f'{name}\n', name)
        _git(repo, 'checkout', '-q', 'master')
    return repo, _run(repo, ['one', 'two', 'three'], tmp_path, land=True, no_bump=True)


def _case_batch_with_one_conflicting_branch(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo)
    _git(repo, 'checkout', '-qb', 'first')
    _commit(repo, 'file.txt', 'first\n', 'first edit')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'clash')
    _commit(repo, 'file.txt', 'clash\n', 'clash edit')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'second')
    _commit(repo, 'free.txt', 'second\n', 'second file')
    _git(repo, 'checkout', '-q', 'master')
    return repo, _run(repo, ['first', 'clash', 'second'], tmp_path, land=True, no_bump=True)


def _case_batch_red_with_one_culprit(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, test='test ! -e bad.txt')
    _git(repo, 'checkout', '-qb', 'good')
    _commit(repo, 'good.txt', 'x\n', 'good')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'bad')
    _commit(repo, 'bad.txt', 'x\n', 'bad')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'late')
    _commit(repo, 'late.txt', 'x\n', 'late')
    _git(repo, 'checkout', '-q', 'master')
    return repo, _run(repo, ['good', 'bad', 'late'], tmp_path, land=True, no_bump=True)


def _case_merge_commit_refused(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'side')
    _commit(repo, 'side.txt', 'side\n', 'side work')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'master.txt', 'master\n', 'master work')
    _git(repo, 'checkout', '-q', 'side')
    _git(repo, 'merge', '--no-ff', '-q', 'master', '-m', 'merge master')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    try:
        outcome = _run(repo, ['side'], tmp_path)
    except RuntimeError as err:
        outcome = err
    else:
        raise AssertionError('the merge commit was not refused')
    return repo, outcome


def _case_unknown_ref(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo)
    return repo, _run(repo, ['no-such-thing'], tmp_path)


_EXPECTED = {'clean_land': {'rows': [('worktree', 'ok', ''),
                         ('pick', 'ok', ''),
                         ('counters', 'skip', ''),
                         ('precheck', 'ok', ''),
                         ('lint', 'ok', ''),
                         ('test', 'ok', ''),
                         ('smoke', 'ok', ''),
                         ('dependent', 'skip', ''),
                         ('downstream', 'skip', ''),
                         ('identity', 'skip', ''),
                         ('land', 'ok', ''),
                         ('bump', 'ok', ''),
                         ('gc', 'ok', '')],
                'head': 'f58041c34e9e09bbeca4846855d686adef856d54',
                'tags': ['v0.1.1']},
 'clean_run_without_land': {'rows': [('worktree', 'ok', ''),
                                     ('pick', 'ok', ''),
                                     ('counters', 'skip', ''),
                                     ('precheck', 'ok', ''),
                                     ('lint', 'ok', ''),
                                     ('test', 'ok', ''),
                                     ('smoke', 'ok', ''),
                                     ('dependent', 'skip', ''),
                                     ('downstream', 'skip', ''),
                                     ('identity', 'skip', ''),
                                     ('land', 'skip', '')],
                            'head': '2c93553d3d379cec78835e9e5c4691a9494d95c7',
                            'tags': []},
 'pick_conflict': {'rows': [('worktree', 'ok', ''), ('pick', 'fail', 'error')],
                   'head': 'bd3172c4667212f58c6c41464822303f2109712d',
                   'tags': []},
 'conflict_solved_by_counters': {'rows': [('worktree', 'ok', ''),
                                          ('pick', 'ok', ''),
                                          ('counters', 'ok', ''),
                                          ('precheck', 'ok', ''),
                                          ('lint', 'ok', ''),
                                          ('test', 'ok', ''),
                                          ('smoke', 'ok', ''),
                                          ('dependent', 'skip', ''),
                                          ('downstream', 'skip', ''),
                                          ('identity', 'skip', ''),
                                          ('land', 'skip', '')],
                                 'head': '732d425be2fd3c5765a02c29441714381995d631',
                                 'tags': []},
 'precheck_red': {'rows': [('worktree', 'ok', ''),
                           ('pick', 'ok', ''),
                           ('counters', 'skip', ''),
                           ('precheck', 'fail', 'check_failed')],
                  'head': '2c93553d3d379cec78835e9e5c4691a9494d95c7',
                  'tags': []},
 'lint_red': {'rows': [('worktree', 'ok', ''),
                       ('pick', 'ok', ''),
                       ('counters', 'skip', ''),
                       ('precheck', 'ok', ''),
                       ('lint', 'fail', 'check_failed')],
              'head': '2c93553d3d379cec78835e9e5c4691a9494d95c7',
              'tags': []},
 'test_red': {'rows': [('worktree', 'ok', ''),
                       ('pick', 'ok', ''),
                       ('counters', 'skip', ''),
                       ('precheck', 'ok', ''),
                       ('lint', 'ok', ''),
                       ('test', 'fail', 'check_failed')],
              'head': 'c6da5834d982c1215c5259f8a737db164db6c042',
              'tags': []},
 'smoke_red': {'rows': [('worktree', 'ok', ''),
                        ('pick', 'ok', ''),
                        ('counters', 'skip', ''),
                        ('precheck', 'ok', ''),
                        ('lint', 'ok', ''),
                        ('test', 'ok', ''),
                        ('smoke', 'fail', 'check_failed')],
               'head': '2c93553d3d379cec78835e9e5c4691a9494d95c7',
               'tags': []},
 'no_smoke': {'rows': [('worktree', 'ok', ''),
                       ('pick', 'ok', ''),
                       ('counters', 'skip', ''),
                       ('precheck', 'ok', ''),
                       ('lint', 'ok', ''),
                       ('test', 'ok', ''),
                       ('smoke', 'skip', ''),
                       ('dependent', 'skip', ''),
                       ('downstream', 'skip', ''),
                       ('identity', 'skip', ''),
                       ('land', 'skip', '')],
              'head': '2c93553d3d379cec78835e9e5c4691a9494d95c7',
              'tags': []},
 'fast_selection': {'rows': [('worktree', 'ok', ''),
                             ('pick', 'ok', ''),
                             ('counters', 'skip', ''),
                             ('precheck', 'ok', ''),
                             ('lint', 'ok', ''),
                             ('test', 'ok', ''),
                             ('smoke', 'ok', ''),
                             ('dependent', 'skip', ''),
                             ('downstream', 'skip', ''),
                             ('identity', 'skip', ''),
                             ('land', 'skip', '')],
                    'head': 'bfeff4c14cc6a5e17f60294695c5cb2c62511fe2',
                    'tags': []},
 'dependent_red': {'rows': [('worktree', 'ok', ''),
                            ('pick', 'ok', ''),
                            ('counters', 'skip', ''),
                            ('precheck', 'ok', ''),
                            ('lint', 'ok', ''),
                            ('test', 'ok', ''),
                            ('smoke', 'ok', ''),
                            ('dependent', 'fail', 'dependent'),
                            ('dependent', 'fail', 'error')],
                   'head': '364a55d28a4bfc61744ee87e1b1c27933ee59ca9',
                   'tags': []},
 'downstream_skipped': {'rows': [('worktree', 'ok', ''),
                                 ('pick', 'ok', ''),
                                 ('counters', 'skip', ''),
                                 ('precheck', 'ok', ''),
                                 ('lint', 'ok', ''),
                                 ('test', 'ok', ''),
                                 ('smoke', 'ok', ''),
                                 ('dependent', 'skip', ''),
                                 ('downstream', 'skip', ''),
                                 ('identity', 'skip', ''),
                                 ('land', 'skip', '')],
                        'head': '2c93553d3d379cec78835e9e5c4691a9494d95c7',
                        'tags': []},
 'wrong_identity': {'rows': [('worktree', 'ok', ''),
                             ('pick', 'ok', ''),
                             ('counters', 'skip', ''),
                             ('precheck', 'ok', ''),
                             ('lint', 'ok', ''),
                             ('test', 'ok', ''),
                             ('smoke', 'ok', ''),
                             ('dependent', 'skip', ''),
                             ('downstream', 'skip', ''),
                             ('identity', 'fail', 'error')],
                    'head': 'f60a7c7e47cea540902b9a2019b6dcb9aa56a4cc',
                    'tags': []},
 'default_branch_moved': {'rows': [('worktree', 'ok', ''),
                                   ('pick', 'ok', ''),
                                   ('counters', 'skip', ''),
                                   ('precheck', 'ok', ''),
                                   ('lint', 'ok', ''),
                                   ('test', 'fail', 'check_failed')],
                          'head': '9411808b6c47a61cf82b5d2ea60997ea116769af',
                          'tags': []},
 'tracked_changes_in_main_checkout': {'rows': [('worktree', 'ok', ''),
                                               ('pick', 'ok', ''),
                                               ('counters', 'skip', ''),
                                               ('precheck', 'ok', ''),
                                               ('lint', 'ok', ''),
                                               ('test', 'ok', ''),
                                               ('smoke', 'ok', ''),
                                               ('dependent', 'skip', ''),
                                               ('downstream', 'skip', ''),
                                               ('identity', 'skip', ''),
                                               ('land', 'fail', 'error')],
                                      'head': '2c93553d3d379cec78835e9e5c4691a9494d95c7',
                                      'tags': []},
 'no_bump': {'rows': [('worktree', 'ok', ''),
                      ('pick', 'ok', ''),
                      ('counters', 'skip', ''),
                      ('precheck', 'ok', ''),
                      ('lint', 'ok', ''),
                      ('test', 'ok', ''),
                      ('smoke', 'ok', ''),
                      ('dependent', 'skip', ''),
                      ('downstream', 'skip', ''),
                      ('identity', 'skip', ''),
                      ('land', 'ok', ''),
                      ('bump', 'ok', ''),
                      ('gc', 'ok', '')],
             'head': '25fb47566fd0bf23b17c1b3f60b9819e4d0042f2',
             'tags': ['v0.1.0']},
 'already_landed': {'rows': [('worktree', 'ok', ''),
                             ('pick', 'ok', ''),
                             ('counters', 'skip', ''),
                             ('precheck', 'ok', ''),
                             ('lint', 'ok', ''),
                             ('test', 'ok', ''),
                             ('smoke', 'ok', ''),
                             ('dependent', 'skip', ''),
                             ('downstream', 'skip', ''),
                             ('identity', 'skip', ''),
                             ('land', 'ok', ''),
                             ('bump', 'skip', ''),
                             ('gc', 'ok', '')],
                    'head': '2df2e5bb934165e4396666d61e1070db037a1e59',
                    'tags': []},
 'batch_green': {'rows': [('worktree', 'ok', ''),
                          ('pick', 'ok', ''),
                          ('counters', 'skip', ''),
                          ('precheck', 'ok', ''),
                          ('lint', 'ok', ''),
                          ('test', 'ok', ''),
                          ('smoke', 'ok', ''),
                          ('dependent', 'skip', ''),
                          ('downstream', 'skip', ''),
                          ('identity', 'skip', ''),
                          ('land', 'ok', ''),
                          ('bump', 'skip', ''),
                          ('gc', 'ok', '')],
                 'head': 'a3144969c160ffefad3b1a0e48276e55ced18097',
                 'tags': []},
 'batch_with_one_conflicting_branch': {'rows': [('worktree', 'ok', ''),
                                                ('pick', 'fail', 'pick_conflict'),
                                                ('counters', 'skip', ''),
                                                ('precheck', 'ok', ''),
                                                ('lint', 'ok', ''),
                                                ('test', 'ok', ''),
                                                ('smoke', 'ok', ''),
                                                ('dependent', 'skip', ''),
                                                ('downstream', 'skip', ''),
                                                ('identity', 'skip', ''),
                                                ('land', 'ok', ''),
                                                ('bump', 'skip', ''),
                                                ('gc', 'ok', '')],
                                       'head': '9d65cfed0958b96d5c4b66e59d347479550d3b6c',
                                       'tags': []},
 'batch_red_with_one_culprit': {'rows': [('worktree', 'ok', ''),
                                         ('pick', 'ok', ''),
                                         ('counters', 'skip', ''),
                                         ('precheck', 'ok', ''),
                                         ('lint', 'ok', ''),
                                         ('test', 'fail', 'check_failed'),
                                         ('pick', 'ok', ''),
                                         ('counters', 'skip', ''),
                                         ('precheck', 'ok', ''),
                                         ('lint', 'ok', ''),
                                         ('test', 'ok', ''),
                                         ('smoke', 'ok', ''),
                                         ('dependent', 'skip', ''),
                                         ('downstream', 'skip', ''),
                                         ('bisect-run', 'ok', ''),
                                         ('pick', 'ok', ''),
                                         ('counters', 'skip', ''),
                                         ('precheck', 'ok', ''),
                                         ('lint', 'ok', ''),
                                         ('test', 'fail', 'check_failed'),
                                         ('bisect-run', 'fail', 'bisect_red'),
                                         ('pick', 'ok', ''),
                                         ('counters', 'skip', ''),
                                         ('precheck', 'ok', ''),
                                         ('lint', 'ok', ''),
                                         ('test', 'ok', ''),
                                         ('smoke', 'ok', ''),
                                         ('dependent', 'skip', ''),
                                         ('downstream', 'skip', ''),
                                         ('bisect-run', 'ok', ''),
                                         ('pick', 'ok', ''),
                                         ('counters', 'skip', ''),
                                         ('identity', 'skip', ''),
                                         ('land', 'ok', ''),
                                         ('bump', 'skip', ''),
                                         ('gc', 'ok', '')],
                                'head': '71a47e67490b1646c4881ef25cfa15bc1ea4f017',
                                'tags': []},
 'merge_commit_refused': {'rows': [],
                          'head': 'ec0ab457fecd5e065f5148bc2fbb24b701398980',
                          'tags': [],
                          'error': 'side: commit 7ded5bd87631 is a merge commit — git cherry-pick cannot '
                                   'pick a merge commit. Linearize the branch first: git rebase --onto '
                                   'master $(git merge-base master side) side, or pass the non-merge commits '
                                   '(git log --no-merges --reverse --format=%H master..side)'},
 'unknown_ref': {'rows': [('pick', 'fail', 'ref_expand')],
                 'head': '2c93553d3d379cec78835e9e5c4691a9494d95c7',
                 'tags': []}}
