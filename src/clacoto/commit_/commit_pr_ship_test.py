"""
Tests of the public ship helpers: retry until success, PR number without a race.

Network — stubbed: `subprocess.run` and `time.sleep` of the module, no live gh/git or api.github.com
is touched by the test.
"""
from collections import namedtuple

import pytest

from clacoto.commit_ import commit_pr_ship as m

Done = namedtuple('Done', 'returncode stdout stderr')


@pytest.fixture
def no_wait(monkeypatch):
    """Retry pauses — into a list, not a real sleep."""
    sleeps = []
    monkeypatch.setattr(m.time, 'sleep', lambda s: sleeps.append(s))
    return sleeps


def test_retry_gives_stdout_after_failures(monkeypatch, no_wait):
    """Two i/o misses, the third attempt succeeded: stdout present, two pauses."""
    bag = [(1, '', 'dial tcp: i/o timeout'), (1, '', 'dial tcp: i/o timeout'), (0, 'ok-out', '')]

    def run(argv, cwd=None, capture_output=False, text=False):
        code, out, err = bag.pop(0)
        return Done(code, out, err)

    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.commit_pr_ship_retry(['git', 'push'], cwd='.') == 'ok-out'
    assert len(no_wait) == 2 and len(bag) == 0


def test_retry_raises_with_command_and_tail(monkeypatch, no_wait):
    """All attempts missed: `RuntimeError` with the command and the stderr tail."""
    def run(argv, cwd=None, capture_output=False, text=False):
        return Done(1, '', 'could not read from remote repository')

    monkeypatch.setattr(m.subprocess, 'run', run)
    with pytest.raises(RuntimeError) as bad:
        m.commit_pr_ship_retry(['git', 'push', '-u', 'origin', 'br'], cwd='.', attempts=2)
    assert 'git push -u origin br' in str(bad.value)
    assert 'remote repository' in str(bad.value)


def test_pr_ensure_takes_existing_without_create(monkeypatch):
    """An open PR head→base already exists — create is not called at all."""
    def run(argv, cwd=None, capture_output=False, text=False):
        assert argv[:3] == ['gh', 'pr', 'list']
        assert '--state' in argv and 'open' in argv
        return Done(0, '[{"number": 7}]', '')

    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.commit_pr_ship_pr_ensure('.', 'br', 'master', 't', 'b') == 7


def test_pr_ensure_creates_when_absent(monkeypatch, no_wait):
    """No PR — create and take the number by list without state (view cannot --head)."""
    calls = []

    def run(argv, cwd=None, capture_output=False, text=False):
        calls.append(' '.join(argv[:3]))
        if argv[:3] == ['gh', 'pr', 'list']:
            return Done(0, '[]' if 'open' in argv else '[{"number": 12}]', '')
        assert argv[:3] == ['gh', 'pr', 'create']
        return Done(0, 'https://github.com/o/r/pull/12', '')

    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.commit_pr_ship_pr_ensure('.', 'br', 'master', 't', 'body') == 12
    assert 'gh pr create' in calls


def test_pr_ensure_races_already_exists(monkeypatch, no_wait):
    """Race: create says "already exists" — take the number from list, do not fall."""
    def run(argv, cwd=None, capture_output=False, text=False):
        if argv[:3] == ['gh', 'pr', 'create']:
            return Done(1, '', 'pull request already exists for branch "br"')
        return Done(0, '[]' if 'open' in argv else '[{"number": 5}]', '')

    monkeypatch.setattr(m.subprocess, 'run', run)
    assert m.commit_pr_ship_pr_ensure('.', 'br', 'master', 't', 'b') == 5


def test_pr_ensure_propagates_real_failure(monkeypatch, no_wait):
    """create missed not by race — outward, with the gh text."""
    def run(argv, cwd=None, capture_output=False, text=False):
        if argv[:3] == ['gh', 'pr', 'list']:
            return Done(0, '[]', '')
        return Done(1, '', 'gh: HTTP 403 Resource not accessible by integration')

    monkeypatch.setattr(m.subprocess, 'run', run)
    with pytest.raises(RuntimeError, match='HTTP 403'):
        m.commit_pr_ship_pr_ensure('.', 'br', 'master', 't', 'b')


def test_helpers_are_public_not_private():
    """Naming rule: helpers are public, no old private names left."""
    assert callable(m.commit_pr_ship_retry) and callable(m.commit_pr_ship_pr_ensure)
    assert not hasattr(m, '_retry') and not hasattr(m, '_pr_ensure')
