"""Tests for `deploy_wait`: the waiting loop, "did the commit arrive", gh answer parsing — offline.

`gh` and `ssh` are not called: the `_shell` wrapper is a stand-in, the clock is fake.
Only a pair of harmless shell commands (`printf`, `exit`) runs live — to check that
the wrapper honestly looks at the exit code, not at the network.
"""
import json
import types

import pytest

import clacoto.deploy_.deploy_wait as wait_mod
from clacoto.deploy_.deploy_wait import (deploy_wait_format, deploy_wait_landed,
                                 deploy_wait_run)


# ————— did the commit arrive —————

def test_landed_full_commit_matches_probe_output(monkeypatch):
    """The probe prints the same full commit we expect — `landed` is true, new-building tails are eaten."""
    monkeypatch.setattr(wait_mod, '_shell', lambda command, cwd=None: 'a1b2c3d4e5f6\n')
    got = deploy_wait_landed('a1b2c3d4e5f6', 'ssh host cat .commit')
    assert got == {'want': 'a1b2c3d4e5f6', 'got': 'a1b2c3d4e5f6', 'landed': True}


def test_landed_compares_seven_first_chars_either_side(monkeypatch):
    """Seven characters suffice on both sides: a short hash against a full one matches."""
    monkeypatch.setattr(wait_mod, '_shell', lambda command, cwd=None: 'a1b2c3d4e5f6')
    assert deploy_wait_landed('a1b2c3d', 'probe')['landed'] is True
    monkeypatch.setattr(wait_mod, '_shell', lambda command, cwd=None: 'a1b2c3d')
    assert deploy_wait_landed('a1b2c3d4e5f6', 'probe')['landed'] is True


def test_landed_old_commit_is_false_with_what_is_running(monkeypatch):
    """Prod runs a different commit: `landed` is false, and `got` says what exactly runs."""
    monkeypatch.setattr(wait_mod, '_shell', lambda command, cwd=None: 'deadbeef12')
    got = deploy_wait_landed('a1b2c3d4', 'probe')
    assert got['landed'] is False and got['got'] == 'deadbeef12'


def test_landed_empty_probe_output_means_not_landed(monkeypatch):
    """The probe is silent (no `.git`, no stamp file) — this is "did not arrive", not a crash."""
    monkeypatch.setattr(wait_mod, '_shell', lambda command, cwd=None: '')
    got = deploy_wait_landed('a1b2c3d', 'cat missing')
    assert got['landed'] is False and got['got'] == ''


def test_landed_needs_commit_and_passes_probe_verbatim(monkeypatch):
    """Without a commit there is nothing to compare against — RuntimeError; the probe goes verbatim, with its own quotes."""
    with pytest.raises(RuntimeError):
        deploy_wait_landed('   ', 'probe')

    seen = []
    monkeypatch.setattr(wait_mod, '_shell',
                        lambda command, cwd=None: seen.append(command) or 'a1b2c3d')
    deploy_wait_landed(' a1b2c3d ', "ssh host 'git rev-parse HEAD'")   # spaces in want are trimmed
    assert seen == ["ssh host 'git rev-parse HEAD'"]


# ————— the waiting loop —————

def test_run_returns_completed_run_without_waiting(monkeypatch):
    """The run is already completed — the answer is immediate, nothing to sleep for, "the latest" is not sought."""
    monkeypatch.setattr(wait_mod, '_run_view',
                        lambda run_id, repo_dir: {'status': 'completed',
                                                  'conclusion': 'success', 'title': 'deploy'})
    monkeypatch.setattr(wait_mod, '_last_run', lambda *a: pytest.fail('nothing to seek'))
    clock = _Clock()
    monkeypatch.setattr(wait_mod, 'time', _fake_time(clock))

    run = deploy_wait_run('42')
    assert run['id'] == '42' and run['conclusion'] == 'success'
    assert clock.slept == []


def test_run_polls_until_complete_and_counts_sleeps(monkeypatch):
    """The wait loop: two "still running" with pauses, then completion; `waited` is by the clock."""
    views = iter(['in_progress', 'in_progress', 'completed'])
    monkeypatch.setattr(wait_mod, '_run_view',
                        lambda run_id, repo_dir: {'status': next(views),
                                                  'conclusion': None, 'title': ''})
    clock = _Clock(step=10)
    monkeypatch.setattr(wait_mod, 'time', _fake_time(clock))

    run = deploy_wait_run('7', every=20, limit=1800)
    assert run['status'] == 'completed' and run['waited'] == 30
    assert clock.slept == [20, 20]


def test_run_timeout_says_so_instead_of_hanging(monkeypatch):
    """The limit is exhausted — the outcome is "wait timed out", not an eternal wait and not an extra pause."""
    monkeypatch.setattr(wait_mod, '_run_view',
                        lambda run_id, repo_dir: {'status': 'in_progress',
                                                  'conclusion': None, 'title': ''})
    clock = _Clock(step=10)
    monkeypatch.setattr(wait_mod, 'time', _fake_time(clock))

    run = deploy_wait_run('7', every=5, limit=0)
    assert run['conclusion'] == 'wait timed out'
    assert clock.slept == []


def test_run_zero_every_sleeps_at_least_a_second(monkeypatch):
    """`every=0` does not turn the wait into a busy-loop: the pause rounds up to a second."""
    views = iter(['in_progress', 'completed'])
    monkeypatch.setattr(wait_mod, '_run_view',
                        lambda run_id, repo_dir: {'status': next(views),
                                                  'conclusion': None, 'title': ''})
    clock = _Clock(step=1)
    monkeypatch.setattr(wait_mod, 'time', _fake_time(clock))

    deploy_wait_run('7', every=0, limit=1800)
    assert clock.slept == [1]


def test_run_without_id_adopts_last_matching_run(monkeypatch):
    """An empty `run_id` — the number comes from "the last matching one", then we wait on it."""
    monkeypatch.setattr(wait_mod, '_last_run', lambda repo_dir, workflow='': '77')
    monkeypatch.setattr(wait_mod, '_run_view',
                        lambda run_id, repo_dir: {'status': 'completed',
                                                  'conclusion': 'success', 'title': ''})
    monkeypatch.setattr(wait_mod, 'time', _fake_time(_Clock()))

    run = deploy_wait_run('', workflow='oracle')
    assert run['id'] == '77'


# ————— the outcome in words —————

def test_format_names_deploy_outcome(monkeypatch):
    """Every CI outcome is named with a familiar sign, the number and the wait are in the line."""
    ok = deploy_wait_format({'id': 5, 'conclusion': 'success', 'waited': 61, 'title': 't'})
    assert '#5' in ok and '✓ succeeded' in ok and '61 s' in ok
    assert '✗ FAILED' in deploy_wait_format({'conclusion': 'failure'})
    assert '⊘ cancelled' in deploy_wait_format({'conclusion': 'cancelled'})
    assert 'timed_out' in deploy_wait_format({'conclusion': 'timed_out'})   # unknown — as is


def test_format_warns_when_old_code_still_running():
    """A green deploy, but prod is old — the second warning line must sound."""
    text = deploy_wait_format({'id': 9, 'conclusion': 'success', 'waited': 0, 'title': ''},
                              {'landed': False, 'got': 'abc1234'})
    assert 'STILL OLD (abc1234)' in text and 'Too early to check behaviour' in text
    assert 'the very commit' not in text


def test_format_landed_true_and_empty_got():
    """Arrived — "the very commit" without a warning; a silent probe — "?" not emptiness."""
    assert 'the very commit' in deploy_wait_format(
        {'conclusion': 'success'}, {'landed': True, 'got': 'a1b2c3d'})
    assert 'STILL OLD (?)' in deploy_wait_format(
        {'conclusion': 'success'}, {'landed': False, 'got': ''})


def test_format_title_is_cut_to_48_chars():
    """A long title is cut to 48 characters — the report line does not spread out."""
    text = deploy_wait_format({'conclusion': 'success', 'title': 'T' * 60})
    assert 'T' * 48 + '"' in text and 'T' * 49 not in text


# ————— parsing gh answers —————

def test_last_run_prefers_row_matching_workflow(monkeypatch):
    """"The latest" is often a status notification; filtering by process name takes the deploy."""
    rows = [{'databaseId': 11, 'workflowName': 'On Deploy Status', 'name': 'ping'},
            {'databaseId': 12, 'workflowName': 'Deploy to Oracle Cloud', 'name': 'push'}]
    monkeypatch.setattr(wait_mod, '_shell',
                        lambda command, cwd=None: json.dumps(rows))
    from clacoto.deploy_.deploy_wait import _last_run
    assert _last_run('.', workflow='oracle') == '12'
    assert _last_run('.') == '11'                       # without a filter — the freshest


def test_last_run_missing_or_junk_raises(monkeypatch):
    """Neither a match nor JSON from gh — a clear error, not a `KeyError` outward."""
    monkeypatch.setattr(wait_mod, '_shell',
                        lambda command, cwd=None: json.dumps([{'databaseId': 1,
                                                               'workflowName': 'x', 'name': 'y'}]))
    from clacoto.deploy_.deploy_wait import _last_run
    with pytest.raises(RuntimeError, match='run not found'):
        _last_run('.', workflow='nope')

    monkeypatch.setattr(wait_mod, '_shell', lambda command, cwd=None: 'not json at all')
    with pytest.raises(RuntimeError, match='not-JSON'):
        _last_run('.')


def test_run_view_maps_gh_fields(monkeypatch):
    """`gh run view` → `{status, conclusion, title}`; a non-numeric id does not go into the command."""
    monkeypatch.setattr(wait_mod, '_shell', lambda command, cwd=None:
                        json.dumps({'status': 'completed', 'conclusion': 'success',
                                    'displayTitle': 'deploy'}))
    from clacoto.deploy_.deploy_wait import _run_view
    assert _run_view('42', '.') == {'status': 'completed', 'conclusion': 'success',
                                    'title': 'deploy'}
    with pytest.raises(ValueError):
        _run_view('rm -rf', '.')                        # the id from the gh answer must be a number


# ————— live shell: exit codes only, no network —————

def test_shell_returns_stdout_even_when_exit_nonzero():
    """stdout exists — we answer with it, the exit code does not override the output."""
    from clacoto.deploy_.deploy_wait import _shell
    assert _shell('printf abc') == 'abc'
    assert _shell('echo out; exit 5').strip() == 'out'


def test_shell_silent_failure_becomes_runtime_error():
    """A silent failure (empty stdout, nonzero code) — RuntimeError with the stderr inside."""
    from clacoto.deploy_.deploy_wait import _shell
    with pytest.raises(RuntimeError, match='boom'):
        _shell('echo boom >&2; exit 4')


# ————— fakes —————

class _Clock:
    """Fake clock: every `monotonic` call steps `step` forward; pauses are recorded."""

    def __init__(self, step=1):
        self.now = 0.0
        self.step = step
        self.slept = []

    def monotonic(self):
        value = self.now
        self.now += self.step
        return value

    def sleep(self, seconds):
        self.slept.append(seconds)


def _fake_time(clock):
    """A stand-in `time` module: only what `deploy_wait` calls."""
    return types.SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep)
