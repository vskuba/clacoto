"""Tests for `commit_style`: commit messages against the style `<module>: what and why`.

Finding decisions — on stub `git log`/`git ls-files` output; the last test
runs the same through a live local git in tmp_path — against real outputs.
"""
import subprocess
from collections import namedtuple

import pytest

from clacoto.commit_ import commit_style as m

Done = namedtuple('Done', 'returncode stdout stderr')


def test_good_subject_is_clean(monkeypatch):
    """A module file in the repo, text longer than 12 chars — no findings."""
    _git_out(monkeypatch, ['abc1234 commit_: add branch check against master'],
             ['commit_/commit_pr.py', 'docs/pr.md'])
    assert m.commit_style_lint(1, 'HEAD', '.') == []


def test_module_can_be_directory_or_file_stem(monkeypatch):
    """Both a directory (`docs`) and a file stem (`commit_pr`) count as a module."""
    files = ['commit_/commit_pr.py', 'docs/pr.md']
    _git_out(monkeypatch, ['abc1234 docs: finish the section about shipping',
                           'def5678 commit_pr: build the file check'], files)
    assert m.commit_style_lint(2, 'HEAD', '.') == []


def test_subject_without_format(monkeypatch):
    """No `<module>: ` — a "no format" finding, subject truncated to 70 chars."""
    subject = 'merge branch main ' + 'x' * 80
    _git_out(monkeypatch, [f'dead111 {subject}'], [])
    assert m.commit_style_lint(1, 'HEAD', '.') == [
        {'ref': 'dead111', 'subject': subject[:70],
         'why': 'no `<module>: <what and why>` format'}]


def test_unknown_module_flagged(monkeypatch):
    """Prefix present, no such module in the repository — "module not in the repository"."""
    _git_out(monkeypatch, ['aa1122 ghost_: the text part is sufficient'],
             ['commit_/commit_pr.py'])
    found = m.commit_style_lint(1, 'HEAD', '.')
    assert [f['why'] for f in found] == ['module `ghost_` not in the repository']


def test_stop_word_and_thin_body(monkeypatch):
    """"fix" — the stop list, a shorty below 12 chars — both findings about "without what and why"."""
    _git_out(monkeypatch, ['bb2233 commit_: Fix', 'cc3344 commit_: short'],
             ['commit_/commit_pr.py'])
    found = m.commit_style_lint(2, 'HEAD', '.')
    assert [f['ref'] for f in found] == ['bb2233', 'cc3344']
    assert {f['why'] for f in found} == {'subject without "what and why"'}


def test_two_flags_on_one_commit(monkeypatch):
    """No module and empty subject — two independent findings on one commit."""
    _git_out(monkeypatch, ['dd4455 ghost_: fix'], ['commit_/commit_pr.py'])
    found = m.commit_style_lint(1, 'HEAD', '.')
    assert [f['why'] for f in found] == ['module `ghost_` not in the repository',
                                         'subject without "what and why"']


def test_only_n_last_subjects_checked(monkeypatch):
    """n limits the history window: a bad old commit beyond n does not surface."""
    _git_out(monkeypatch, ['ee5566 commit_: fresh style fix',
                           'ff6677 wip'], ['commit_/commit_pr.py'])
    assert [f['ref'] for f in m.commit_style_lint(1, 'HEAD', '.')] == []
    assert [f['ref'] for f in m.commit_style_lint(2, 'HEAD', '.')] == ['ff6677']


def test_real_repo_history(tmp_path):
    """Live git: Good is clean by style, "wip" — a "no format" finding."""
    repo = tmp_path / 'r'
    repo.mkdir()

    def git(*argv):
        got = subprocess.run(['git', '-C', str(repo), *argv],
                             capture_output=True, text=True)
        assert got.returncode == 0, got.stderr
    git('init', '-q', '-b', 'main')
    git('config', 'user.email', 't@t')
    git('config', 'user.name', 't')
    (repo / 'tool_x.py').write_text('x = 1\n')
    git('add', '-A')
    git('commit', '-qm', 'tool_x: add value parsing cache')
    (repo / 'tool_y.py').write_text('y = 2\n')
    git('add', '-A')
    git('commit', '-qm', 'wip')

    # log newest-first: the fresh "wip" is visible even at n=1, at n=2 it is one finding,
    # the clean "tool_x: ..." adds nothing.
    assert [f['subject'] for f in m.commit_style_lint(1, 'HEAD', str(repo))] == ['wip']
    found = m.commit_style_lint(2, 'HEAD', str(repo))
    assert [(f['subject'], f['why']) for f in found] == \
        [('wip', 'no `<module>: <what and why>` format')]


def test_failed_git_call_is_an_error(monkeypatch):
    """A broken ref is not an empty history: the git text becomes a RuntimeError."""
    def run(argv, capture_output=False, text=False):
        return Done(128, '', "fatal: bad revision 'nope'")
    monkeypatch.setattr(m, 'run', run)
    with pytest.raises(RuntimeError, match='bad revision'):
        m.commit_style_lint(1, 'nope', '.')


def test_cli_failed_git_call_exits_nonzero(tmp_path, capsys):
    """The CLI reports the git text and exits 1 instead of printing `findings: 0`."""
    assert m.commit_style_main(['nope', '--root', str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert err.startswith('error: ') and err.strip() != 'error:'


def _git_out(monkeypatch, subjects, files):
    """run stub: log gives the first n subjects, ls-files — a path list."""
    def run(argv, capture_output=False, text=False):
        argv = list(argv)
        if 'ls-files' in argv:
            return Done(0, ''.join(p + '\n' for p in files), '')
        assert 'log' in argv, argv
        # the module calls `git log -N`: take the number from the argument, minus separately.
        n = int(next(a[1:] for a in argv if a[1:].isdigit()))
        return Done(0, ''.join(s + '\n' for s in subjects[:n]), '')
    monkeypatch.setattr(m, 'run', run)
