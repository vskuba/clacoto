"""Tests for `commit_pr`: where the branch commits went — offline.

git walks a local repository in tmp_path, `gh` is stubbed: `subprocess.run`
is intercepted by argv[0], answer JSON is hand-made; the test touches no network.
"""
import json
import subprocess
from collections import namedtuple

import pytest

from clacoto.commit_ import commit_pr as m

Done = namedtuple('Done', 'returncode stdout stderr')
_real_run = subprocess.run


@pytest.fixture
def repo(tmp_path):
    """origin + clone: `master` with the base, `dev` with two commits; both branches pushed."""
    origin, work = tmp_path / 'origin.git', tmp_path / 'work'
    _git(tmp_path, 'init', '-q', '--bare', '-b', 'master', str(origin))
    _git(tmp_path, 'clone', '-q', str(origin), str(work))
    _git(work, 'config', 'user.email', 't@t')
    _git(work, 'config', 'user.name', 't')
    _commit(work, 'base.txt', 'init: base')
    _git(work, 'push', '-q', 'origin', 'master')
    _git(work, 'checkout', '-qb', 'dev')
    sha1 = _commit(work, 'a.txt', 'dev_: first module fix')
    sha2 = _commit(work, 'b.txt', 'dev_: second fix too')
    _git(work, 'push', '-qu', 'origin', 'dev')
    return {'work': work, 'sha1': sha1, 'sha2': sha2}


def test_commits_in_open_pr(repo, monkeypatch):
    """An open PR with the dev head covers both commits; no orphans."""
    _gh(monkeypatch, [_pr(head=repo['sha2'])])
    view = m.commit_pr_view(base='master', root=str(repo['work']))
    assert view['branch'] == 'dev'
    assert [c['where'] for c in view['commits']] == ['in open PR #7'] * 2
    assert view['orphan'] is False


def test_merged_head_covers_old_commit_only(repo, monkeypatch):
    """The PR merged at the first commit: the second after its head is orphaned."""
    _gh(monkeypatch, [_pr(state='MERGED', head=repo['sha1'],
                          merged='2026-01-02T03:04:05Z')])
    view = m.commit_pr_view(base='master', root=str(repo['work']))
    where = {c['sha']: c['where'] for c in view['commits']}
    assert where[_git(repo['work'], 'rev-parse', '--short', repo['sha1'])] == \
        'in merged PR #7, base not pulled yet'
    assert 'ORPHANED' in where[_git(repo['work'], 'rev-parse', '--short', repo['sha2'])]
    assert view['orphan'] is True


def test_open_pr_wins_over_merged_cover(repo, monkeypatch):
    """A commit covered by both an old merged and an open PR — the open one is shown."""
    _gh(monkeypatch, [_pr(7, 'MERGED', repo['sha1'], merged='2026-01-02T03:04:05Z'),
                      _pr(9, 'OPEN', repo['sha2'])])
    view = m.commit_pr_view(base='master', root=str(repo['work']))
    assert [c['where'] for c in view['commits']] == ['in open PR #9'] * 2


def test_prs_of_other_branch_are_ignored(repo, monkeypatch):
    """A foreign branch PR does not count: own commits without own PR are orphaned."""
    _gh(monkeypatch, [_pr(head=repo['sha2'], branch='other')])
    view = m.commit_pr_view(base='master', root=str(repo['work']))
    assert view['prs'] == [] and view['orphan'] is True


def test_pr_without_head_oid_covers_nothing(repo, monkeypatch):
    """Empty PR head — nothing to check against: the commit is uncovered, not "contained"."""
    _gh(monkeypatch, [_pr(head='')])
    view = m.commit_pr_view(base='master', root=str(repo['work']))
    assert view['orphan'] is True


def test_gh_absent_means_all_orphan(repo, monkeypatch):
    """gh unavailable — not a crash but an honest "in no PR" for all commits."""
    _gh(monkeypatch, fail=True)
    view = m.commit_pr_view(base='master', root=str(repo['work']))
    assert view['orphan'] is True and len(view['commits']) == 2


def test_gh_answer_not_json_raises(repo, monkeypatch):
    """gh answer not JSON — RuntimeError with the answer tail, not a silent empty list."""
    _gh(monkeypatch, junk=True)
    with pytest.raises(RuntimeError, match='not JSON'):
        m.commit_pr_view(base='master', root=str(repo['work']))


def test_default_base_is_origin_master(repo, monkeypatch):
    """Default base — the first found, `origin/master`."""
    _gh(monkeypatch, [])
    view = m.commit_pr_view(root=str(repo['work']))
    assert view['base'] == 'origin/master' and view['branch'] == 'dev'


def test_format_words(repo):
    """Outcome in words: counters, a PR line with closing date, an orphan warning."""
    view = {'branch': 'dev', 'base': 'origin/master',
            'commits': [{'sha': 'aaa1111', 'subject': 'dev_: fix',
                         'where': 'in open PR #7'}],
            'prs': [_pr(merged='2026-01-02T03:04:05Z')], 'orphan': True}
    text = m.commit_pr_format(view)
    assert 'commits not arrived 1' in text and 'branch PRs: 1' in text
    assert '  aaa1111  in open PR #7: dev_: fix' in text
    assert '· PR #7 «Branch dev» — open, closed 2026-01-02' in text
    assert '⚠ some commits will go nowhere' in text
    assert 'branch PRs: none' in m.commit_pr_format({**view, 'prs': [], 'orphan': False})


def test_create_without_orphans_raises():
    """No orphans — nothing to open, RuntimeError right away."""
    view = {'branch': 'dev', 'base': 'origin/master',
            'commits': [{'sha': 'a', 'subject': 's', 'where': 'in open PR #1'}]}
    with pytest.raises(RuntimeError, match='nothing to carry'):
        m.commit_pr_create(view, root='.')


def test_create_builds_pr_from_orphans(monkeypatch):
    """Second PR: body — the orphan list with their message bodies, base without origin/."""
    calls = []

    def run(argv, root='', code=False, allow_fail=False):
        calls.append(list(argv))
        if argv[0] == 'gh':
            return 'https://github.com/o/r/pull/9\n'
        if '--format=%s' in argv:
            return 'dev_: old fix\n'
        if '--format=%b' in argv:
            return 'why: base moved on\n'
        return ''
    monkeypatch.setattr(m, '_run', run)

    got = m.commit_pr_create(_orphans(), root='.')
    assert got == {'url': 'https://github.com/o/r/pull/9'}
    gh = next(c for c in calls if c[0] == 'gh')
    assert gh[gh.index('--head') + 1] == 'dev'
    assert gh[gh.index('--base') + 1] == 'master'
    body = gh[gh.index('--body') + 1]
    assert '- new1111: dev_: new' in body and '  why: base moved on' in body


def test_create_title_is_clean_subject(monkeypatch):
    """PR title — the subject without the trailing line break."""
    calls = []

    def run(argv, root='', code=False, allow_fail=False):
        calls.append(list(argv))
        if argv[0] == 'gh':
            return 'https://github.com/o/r/pull/9\n'
        return 'dev_: old fix\n' if '--format=%s' in argv else ''
    monkeypatch.setattr(m, '_run', run)

    m.commit_pr_create(_orphans(), root='.')
    gh = next(c for c in calls if c[0] == 'gh')
    assert gh[gh.index('--title') + 1] == 'dev_: old fix'


def test_retry_gives_stdout_and_grows_the_wait(monkeypatch):
    """The runner: i/o misses, the third try answers; the wait between tries grows.

    Search: retried gh git runner stdout growing wait attempts
    """
    bag = [(1, '', 'dial tcp: i/o timeout'), (1, '', 'dial tcp: i/o timeout'), (0, 'ok-out', '')]
    waits = []
    monkeypatch.setattr(m.time, 'sleep', lambda s: waits.append(s))

    def run(argv, cwd=None, capture_output=False, text=False):
        code, out, err = bag.pop(0)
        return Done(code, out, err)

    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.commit_pr_retry(['git', 'push'], cwd='.') == 'ok-out'
    assert waits == [4, 8]


def test_retry_raises_with_command_and_tail(monkeypatch):
    """All attempts missed: `RuntimeError` carries the command and the stderr tail."""
    def run(argv, cwd=None, capture_output=False, text=False):
        return Done(1, '', 'could not read from remote repository')

    monkeypatch.setattr(m.subprocess, 'run', run)
    with pytest.raises(RuntimeError) as bad:
        m.commit_pr_retry(['git', 'push'], cwd='.', attempts=2)
    assert 'git push' in str(bad.value) and 'remote repository' in str(bad.value)


def test_gh_runs_the_cli_in_the_named_repo(monkeypatch):
    """`commit_pr_gh` — the gh command through the runner, in the repo directory."""
    seen = {}

    def run(argv, cwd=None, capture_output=False, text=False):
        seen.update(argv=list(argv), cwd=cwd)
        return Done(0, 'ok', '')

    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.commit_pr_gh('/repo', 'pr', 'view', '7', '--json', 'state') == 'ok'
    assert seen['argv'] == ['gh', 'pr', 'view', '7', '--json', 'state'] and seen['cwd'] == '/repo'


def test_ship_and_env_runners_are_the_one_runner(monkeypatch):
    """The ship's retry and both modules' `_gh` reach the world through this one runner.

    Search: ship env delegate one gh runner no copies
    """
    from clacoto.commit_ import commit_pr_env, commit_pr_ship

    calls = []

    def run(argv, cwd=None, capture_output=False, text=False):
        calls.append((list(argv), cwd))
        return Done(0, 'ok', '')

    monkeypatch.setattr(m.subprocess, 'run', run)            # stdlib — every module sees it

    assert commit_pr_ship.commit_pr_ship_retry(['git', 'push'], cwd='r') == 'ok'
    assert commit_pr_ship._gh('r', 'pr', 'view', '7') == 'ok'
    assert commit_pr_env._gh('r', 'pr', 'view', '7') == 'ok'

    assert calls == [(['git', 'push'], 'r'), (['gh', 'pr', 'view', '7'], 'r'),
                     (['gh', 'pr', 'view', '7'], 'r')]


def _git(cwd, *argv):
    got = _real_run(['git', *argv], cwd=str(cwd), capture_output=True, text=True)
    assert got.returncode == 0, (argv, got.stderr)
    return got.stdout.strip()


def _commit(work, name: str, msg: str) -> str:
    (work / name).write_text(f'{name} content\n')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-qm', msg)
    return _git(work, 'rev-parse', 'HEAD')


def _gh(monkeypatch, prs=None, fail=False, junk=False):
    """gh stub: git commands go for real, gh answers with a prepared response."""
    def run(argv, **kw):
        if argv[0] == 'gh':
            if fail:
                return Done(1, '', 'gh: auth needed')
            if junk:
                return Done(0, 'boom, not json', '')
            return Done(0, json.dumps(prs if prs is not None else []), '')
        return _real_run(argv, **kw)
    monkeypatch.setattr(m.subprocess, 'run', run)


def _pr(number=7, state='OPEN', head='', branch='dev', merged=None):
    return {'number': number, 'title': 'Branch dev', 'state': state,
            'headRefName': branch, 'headRefOid': head, 'mergedAt': merged}


def _orphans():
    return {'branch': 'dev', 'base': 'origin/master',
            'commits': [{'sha': 'new1111', 'subject': 'dev_: new',
                         'where': 'in no PR of the branch — ORPHANED'},
                        {'sha': 'old2222', 'subject': 'dev_: old',
                         'where': 'in no PR of the branch — ORPHANED'}]}
