"""Tests of `circleci_board` — offline: the API is replaced, the network and gh are untouched.

The board's whole value is in its decisions, and we check them: the verdict from
workflow statuses (the spawned `build-n-deploy` does not let a target close
early), exit-code ranking, the waiting loop (a line per change, stopping on
hold, timeout), riding out 404 "Pipeline run not found" — a race or API lag on
incident days — and the fallback status source, the GitHub statuses of the
commit, when the CircleCI API does not serve pipelines.
"""
import itertools
import json
import time

import pytest

import clacoto_tools.circleci_.circleci_api as api
import clacoto_tools.circleci_.circleci_board as board
from clacoto_tools.circleci_.circleci_board import (circleci_board_exit, circleci_board_line,
                                      circleci_board_snapshot, circleci_board_state,
                                      circleci_board_targets, circleci_board_wait)


# ── the workflow verdict ──

def test_state_success_needs_every_workflow_success():
    assert circleci_board_state({'setup': 'success', 'build-n-deploy': 'success'}) == 'success'
    assert circleci_board_state({'setup': 'success', 'build-n-deploy': 'hold'}) == 'hold'


def test_state_spawned_workflow_keeps_target_running():
    # `setup` spawns `build-n-deploy` in the same pipeline: setup=success alone is not an outcome
    assert circleci_board_state({'setup': 'success', 'build-n-deploy': 'running'}) == 'running'
    assert circleci_board_state({'setup': 'success', 'build-n-deploy': 'queued'}) == 'running'


def test_state_failed_only_after_all_final():
    assert circleci_board_state({'setup': 'success', 'build-n-deploy': 'failed'}) == 'failed'
    assert circleci_board_state({'a': 'errored', 'b': 'hold'}) == 'failed'
    assert circleci_board_state({'a': 'not_run', 'b': 'success'}) == 'failed'
    # a failure with an unfinished neighbor is not a verdict yet
    assert circleci_board_state({'a': 'failed', 'b': 'queued'}) == 'running'


def test_state_empty_without_workflows():
    assert circleci_board_state({}) == 'empty'


# ── exit codes ──

def test_exit_zero_when_all_success():
    assert circleci_board_exit([_row(), _row(branch='staging')]) == 0


def test_exit_four_failed_outranks_waiting():
    assert circleci_board_exit([_row(), _row(branch='staging', state='failed')]) == 4
    assert circleci_board_exit([_row(state='failed'), _row(branch='staging', state='running')]) == 4


def test_exit_three_while_something_runs_or_empty():
    assert circleci_board_exit([_row(), _row(branch='staging', state='running')]) == 3
    assert circleci_board_exit([_row(state='empty')]) == 3


def test_exit_five_when_someone_waits_approval():
    assert circleci_board_exit([_row(), _row(branch='staging', state='hold')]) == 5


# ── the snapshot and the line format ──

def test_snapshot_shows_on_hold_as_hold(monkeypatch):
    monkeypatch.setattr(board, 'circleci_api_latest_jobs',
                        lambda slug, branch: _got(setup='success', **{'build-n-deploy': 'on_hold'}))
    rows = circleci_board_snapshot([('gh/AcmeCorp/app', 'dev')])
    assert rows[0]['workflows']['build-n-deploy'] == 'hold'
    assert rows[0]['state'] == 'hold'
    assert rows[0]['sha'] == 'a1b2c3d'
    line = circleci_board_line(rows[0])
    assert 'build-n-deploy=hold' in line and 'on_hold' not in line
    assert '#687' in line and '[hold]' in line


def test_snapshot_branch_without_pipelines(monkeypatch):
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', lambda slug, branch: {})
    rows = circleci_board_snapshot([('gh/AcmeCorp/app', 'nov')])
    assert rows[0]['state'] == 'empty'
    assert '—' in circleci_board_line(rows[0])


# ── targets ──

def test_targets_from_args_and_cross_product(monkeypatch):
    # The prefix is machine knowledge (`CIRCLECI_BOARD_PREFIX`): the test does not depend on the author's environment.
    monkeypatch.setattr(board, 'CIRCLECI_BOARD_PREFIX', 'gh/AcmeCorp/')
    assert circleci_board_targets(['gh/org/app:dev']) == [('gh/org/app', 'dev')]
    assert circleci_board_targets([], repos='app,other', branches='dev,staging') == [
        ('gh/AcmeCorp/app', 'dev'), ('gh/AcmeCorp/app', 'staging'),
        ('gh/AcmeCorp/other', 'dev'), ('gh/AcmeCorp/other', 'staging')]
    # a repo with a slash is already org/repo, the prefix is not doubled
    assert circleci_board_targets([], repos='other-org/app', branches='dev') == \
        [('gh/other-org/app', 'dev')]


def test_targets_reject_without_branch():
    with pytest.raises(SystemExit):
        circleci_board_targets(['gh/org/app'])
    with pytest.raises(SystemExit):
        circleci_board_targets([], repos='app')


def test_targets_reject_slug_without_vcs_prefix(capsys):
    """A short name instead of a slug — an explicit error with the format and code 2, not a 404 from the API."""
    with pytest.raises(SystemExit) as stop:
        circleci_board_targets(['acme-service-x:dev'])
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert 'acme-service-x' in err and 'gh/<org>/<repo>' in err
    # a vcs prefix of any kind is accepted, the org is not checked
    assert circleci_board_targets(['bb/org/app:dev']) == [('bb/org/app', 'dev')]
    assert circleci_board_targets(['gh-enterprise/gh.example/org/app:dev']) == \
        [('gh-enterprise/gh.example/org/app', 'dev')]


# ── waiting ──

def test_wait_prints_each_change_and_returns_final(monkeypatch):
    seq = [_got(setup='running'),
           _got(setup='success', **{'build-n-deploy': 'running'}),
           _got(setup='success', **{'build-n-deploy': 'success'})]
    it = iter(seq)
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', lambda slug, branch: next(it))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    emitted = []
    rows, timed_out = circleci_board_wait([('gh/AcmeCorp/app', 'dev')],
                                          timeout=100, interval=0, emit=emitted.append)
    assert not timed_out
    assert rows[0]['state'] == 'success' and circleci_board_exit(rows) == 0
    # the first snapshot + two changes, no duplicates
    assert len(emitted) == 3


def test_wait_stops_on_hold_and_quiets_without_changes(monkeypatch):
    monkeypatch.setattr(board, 'circleci_api_latest_jobs',
                        lambda slug, branch: _got(setup='success', **{'build-n-deploy': 'on_hold'}))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    emitted = []
    rows, timed_out = circleci_board_wait([('gh/AcmeCorp/app', 'dev')],
                                          timeout=0, interval=0, emit=emitted.append)
    assert not timed_out and rows[0]['state'] == 'hold'
    assert len(emitted) == 1  # an unchanged snapshot prints once


def test_wait_timeout_reports_not_final(monkeypatch):
    monkeypatch.setattr(board, 'circleci_api_latest_jobs',
                        lambda slug, branch: _got(setup='success', **{'build-n-deploy': 'running'}))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    rows, timed_out = circleci_board_wait([('gh/AcmeCorp/app', 'dev')],
                                          timeout=0, interval=0, emit=lambda row: None)
    assert timed_out and circleci_board_exit(rows) == 3


# ── waiting: a workflows 404 on a pipeline the API does not serve yet ──

def test_wait_treats_fresh_pipeline_404_as_pending_then_recovers(monkeypatch, capsys):
    """404 on a fresh pipeline's workflows — pending: the next tick tries again."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs',
                        _raises([_wf404(), _wf404(),
                                 _got(setup='success', **{'build-n-deploy': 'success'})]))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    emitted = []
    rows, timed_out = circleci_board_wait([('gh/AcmeCorp/app', 'dev')],
                                          timeout=100, interval=0, emit=emitted.append)
    assert not timed_out
    assert rows[0]['state'] == 'success' and circleci_board_exit(rows) == 0
    # a pending tick does not print twice, the finale is a separate line; the remark is one
    assert len(emitted) == 2
    # pending names the pipeline: not `empty` and not "no pipelines", but the lag verdict
    assert emitted[0]['state'] == board.CIRCLECI_BOARD_LAG
    assert emitted[0]['number'] == 687 and emitted[0]['sha'] == 'a1b2c3d'
    line = circleci_board_line(emitted[0])
    assert 'no pipelines' not in line and '#687' in line and 'pending (CircleCI API lag)' in line
    err = capsys.readouterr().err
    assert 'CircleCI API lags' in err and 'status.circleci.com' in err
    assert err.count('CircleCI API lags') == 1


def test_wait_waits_out_incident_lag_until_timeout(monkeypatch, capsys):
    """An incident (25+ minutes of "Issues with loading pipeline data"): pending until
    timeout, not a refusal and not a remark every tick."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', _raises([_wf404()]))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    clock = itertools.count(0, 3)  # ticks of 3 sec: we ride out the 5-sec window twice
    monkeypatch.setattr(time, 'monotonic', lambda: next(clock))
    rows, timed_out = circleci_board_wait([('gh/AcmeCorp/app', 'dev')],
                                          timeout=5, interval=0, emit=lambda row: None)
    assert timed_out and rows[0]['state'] == board.CIRCLECI_BOARD_LAG
    assert circleci_board_exit(rows) == 3
    assert capsys.readouterr().err.count('CircleCI API lags') == 1


def test_wait_workflow_404_of_old_pipeline_waits_too(monkeypatch):
    """The pipeline age is no argument: an "Issues with loading pipeline
    data" incident is ridden out for hours, a 404 with the pipeline card is waited
    until timeout, not thrown on the first tick, whether the pipeline lived 25 or 50 minutes."""
    calls = []

    def fake(slug, branch):
        calls.append(1)
        raise _wf404(age=7000)

    monkeypatch.setattr(board, 'circleci_api_latest_jobs', fake)
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    clock = itertools.count(0, 3)
    monkeypatch.setattr(time, 'monotonic', lambda: next(clock))
    rows, timed_out = circleci_board_wait([('gh/AcmeCorp/app', 'dev')],
                                          timeout=5, interval=0, emit=lambda row: None)
    assert timed_out and len(calls) >= 2  # not one tick with a traceback, but a loop to the window
    assert rows[0]['state'] == board.CIRCLECI_BOARD_LAG
    assert circleci_board_exit(rows) == 3


def test_wait_other_404_raises_at_once(monkeypatch):
    """404 without a pipeline card (a foreign endpoint, a foreign slug) — not a race: it flies right away."""
    err = api.CircleCiNotFound(404, 'https://circleci.com/api/v2/project/app/pipeline',
                               '{"message":"Found no pipelines for this user"}')
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', _raises([err]))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    with pytest.raises(api.CircleCiNotFound):
        circleci_board_wait([('gh/AcmeCorp/app', 'dev')],
                            timeout=100, interval=0, emit=lambda row: None)


def test_snapshot_without_wait_fresh_pipeline_404_is_pending(monkeypatch):
    """A single snapshot has nothing to wait with, but a lag-404 is neither a traceback
    nor "no pipelines": the line names the pipeline by number and sha with the lag verdict."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', _raises([_wf404()]))
    rows = circleci_board_snapshot([('gh/AcmeCorp/app', 'dev')])
    assert rows[0]['state'] == board.CIRCLECI_BOARD_LAG
    assert rows[0]['number'] == 687 and rows[0]['sha'] == 'a1b2c3d'
    assert circleci_board_exit(rows) == 3
    line = circleci_board_line(rows[0])
    assert 'no pipelines' not in line and '#687' in line and '[pending (CircleCI API lag)]' in line


def test_snapshot_without_wait_old_pipeline_404_is_pending(monkeypatch):
    """The pipeline age changes nothing: a 404 with its card is lag even in a
    single snapshot, the line names the pipeline, not a traceback."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', _raises([_wf404(age=99999)]))
    rows = circleci_board_snapshot([('gh/AcmeCorp/app', 'dev')])
    assert rows[0]['state'] == board.CIRCLECI_BOARD_LAG and rows[0]['number'] == 687
    assert circleci_board_exit(rows) == 3


def test_snapshot_pipeline_with_empty_workflow_list_is_not_missing(monkeypatch):
    """The pipeline is readable, the workflow list is empty — the same race without 404:
    pending, not the `empty` verdict with a "no pipelines" line over an existing pipeline."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', lambda slug, branch: _got())
    rows = circleci_board_snapshot([('gh/AcmeCorp/app', 'dev')])
    assert rows[0]['state'] == board.CIRCLECI_BOARD_LAG and rows[0]['number'] == 687
    assert 'no pipelines' not in circleci_board_line(rows[0])


# ── the fallback source: GitHub statuses of the commit ──

def test_gh_jobs_maps_only_circleci_contexts(monkeypatch):
    """Only the `ci/circleci: <job>` contexts are taken — foreign checks pass by;
    GitHub states are translated into the board language; gh is called by org/repo and the full sha."""
    seen = {}

    def fake(sha, repo='', repo_dir='.'):
        seen['call'] = (sha, repo)
        return {'sha': sha, 'state': 'pending', 'branch_head': '',
                'checks': {'ci/circleci: build': {'state': 'success', 'target_url': ''},
                           'ci/circleci: tests': {'state': 'pending', 'target_url': ''},
                           'ci/circleci: deploy': {'state': 'failure', 'target_url': ''},
                           'ci/circleci: odd': {'state': 'weird', 'target_url': ''},
                           'setup-app/check': {'state': 'success', 'target_url': ''}}}

    monkeypatch.setattr(board, 'git_commit_status_checks', fake)
    assert board.circleci_board_gh_jobs('gh/AcmeCorp/app', 'a1b2c3d4e5f6') == {
        'build': 'success', 'tests': 'running', 'deploy': 'failed', 'odd': 'running'}
    assert seen['call'] == ('a1b2c3d4e5f6', 'AcmeCorp/app')


def test_gh_jobs_absent_where_gh_does_not_apply():
    """Not GitHub (bitbucket) or an empty sha — no fallback source, gh is not poked."""
    assert board.circleci_board_gh_jobs('bb/org/app', 'a1b2c3d4e5f6') == {}
    assert board.circleci_board_gh_jobs('gh/org/app', '') == {}


def test_lag_row_falls_back_to_github_statuses(monkeypatch):
    """The CircleCI API is silent (404 workflow), gh statuses are alive: the target line
    follows them, not `pending (CircleCI API lag)` in vain; the pipeline is named by number."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', _raises([_wf404()]))
    monkeypatch.setattr(board, 'git_commit_status_checks', lambda *a, **kw:
                        _gh_states(build='pending', tests='pending', deploy='pending'))
    rows = circleci_board_snapshot([('gh/AcmeCorp/app', 'dev')])
    assert rows[0]['workflows'] == {'build': 'running', 'tests': 'running',
                                    'deploy': 'running'}
    assert rows[0]['state'] == 'running' and rows[0]['number'] == 687
    line = circleci_board_line(rows[0])
    assert 'build=running' in line and '#687' in line and 'no pipelines' not in line


def test_gh_status_failure_is_target_failure(monkeypatch):
    """gh reported a job failure — the target is `failed`, exit code 4, not lag until timeout."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', _raises([_wf404()]))
    monkeypatch.setattr(board, 'git_commit_status_checks', lambda *a, **kw:
                        _gh_states(build='failure', tests='success', deploy='success'))
    rows = circleci_board_snapshot([('gh/AcmeCorp/app', 'dev')])
    assert rows[0]['state'] == 'failed' and circleci_board_exit(rows) == 4


def test_snapshot_empty_workflow_list_also_asks_github(monkeypatch):
    """In the race without 404 (an empty workflow list) the fallback source is the same."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', lambda slug, branch: _got())
    monkeypatch.setattr(board, 'git_commit_status_checks', lambda *a, **kw:
                        _gh_states(build='success'))
    rows = circleci_board_snapshot([('gh/AcmeCorp/app', 'dev')])
    assert rows[0]['workflows'] == {'build': 'success'} and rows[0]['state'] == 'success'


def test_wait_finishes_on_github_statuses_without_circleci_recovery(monkeypatch):
    """A waiting run is brought to a finale by gh statuses without waiting for the
    CircleCI API to wake up: pending → success, exit 0, not a single traceback."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', _raises([_wf404()]))
    rounds = itertools.count(0, 2)  # one target per round; round 0 — running, round 2+ — success

    def fake(sha, repo='', repo_dir='.'):
        done = next(rounds) > 0
        return _gh_states(build='success', tests='success',
                          **{'deploy': 'success' if done else 'pending'})

    monkeypatch.setattr(board, 'git_commit_status_checks', fake)
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    emitted = []
    rows, timed_out = circleci_board_wait([('gh/AcmeCorp/app', 'dev')],
                                          timeout=100, interval=0, emit=emitted.append)
    assert not timed_out and rows[0]['state'] == 'success'
    assert circleci_board_exit(rows) == 0
    assert [r['state'] for r in emitted] == ['running', 'success']


# ── incident 2026-12-04 19:54: both targets in lag, --wait, a traceback and an early exit ──

def test_incident_cli_two_targets_waits_to_timeout_without_traceback(monkeypatch, capsys):
    """That very run of 2026-12-04 19:54: `--wait` over dev+staging, the CircleCI API
    answers 404 "Pipeline run not found" on the workflows of pipeline #523, gh is unavailable.
    Neither a traceback nor an "exit right away": targets are pending, the loop holds until timeout, rc 3."""
    def fake_jobs(slug, branch):
        raise _wf404(url=f'https://circleci.com/api/v2/pipeline/p-{branch}/workflow',
                     number=523, age=3600, revision='928350abcdef9')

    monkeypatch.setattr(board, 'circleci_api_latest_jobs', fake_jobs)
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    clock = itertools.count(0, 7)
    monkeypatch.setattr(time, 'monotonic', lambda: next(clock))
    with pytest.raises(SystemExit) as stop:
        board._cli(['gh/AcmeCorp/acme-service-deposit:dev',
                    'gh/AcmeCorp/acme-service-deposit:staging',
                    '--wait', '--timeout', '10', '--interval', '0'])
    assert stop.value.code == 3  # not 1 with a traceback
    out = capsys.readouterr()
    assert 'Traceback' not in out.err and 'Pipeline run not found' not in out.err
    assert out.err.count('CircleCI API lags') == 2  # once per target, not every tick
    assert '928350a' in out.out and '#523' in out.out
    assert out.out.count('pending (CircleCI API lag)') == 2


def test_incident_cli_waits_and_exits_zero_via_github_statuses(monkeypatch, capsys):
    """The same run but gh alive (as it was during the incident): the board waits,
    tracks targets by build/tests/deploy from GitHub statuses and exits 0 when all
    jobs are success — without waiting for the CircleCI API to serve the pipeline."""
    def fake_jobs(slug, branch):
        raise _wf404(url=f'https://circleci.com/api/v2/pipeline/p-{branch}/workflow',
                     number=523, age=3600, revision='928350abcdef9')

    monkeypatch.setattr(board, 'circleci_api_latest_jobs', fake_jobs)
    calls = []

    def fake_gh(sha, repo='', repo_dir='.'):
        calls.append((sha, repo))
        done = len(calls) >= 3  # the first round (both targets) — still running, the second — success
        return _gh_states(build='success' if done else 'pending',
                          tests='success' if done else 'pending',
                          deploy='success' if done else 'pending')

    monkeypatch.setattr(board, 'git_commit_status_checks', fake_gh)
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    with pytest.raises(SystemExit) as stop:
        board._cli(['gh/AcmeCorp/acme-service-deposit:dev',
                    'gh/AcmeCorp/acme-service-deposit:staging',
                    '--wait', '--interval', '0'])
    assert stop.value.code == 0
    out = capsys.readouterr()
    assert 'Traceback' not in out.err
    assert out.err.count('CircleCI API lags') == 2
    assert '#523' in out.out and '928350a' in out.out
    assert 'deploy=success' in out.out and 'build=success' in out.out
    assert all(s == '928350abcdef9' and r == 'AcmeCorp/acme-service-deposit'
               for s, r in calls)


# ── incident 2026-12-04 18:25: a fresh pipeline, a workflows 404, the first snapshot ──

def test_incident_wait_first_snapshot_no_traceback_no_no_pipelines(monkeypatch, capsys):
    """Exactly the deployment case: `--wait`, the very first snapshot — the workflows of
    a fresh pipeline give 404 "Pipeline run not found". Neither a traceback nor "no
    pipelines": the line names pipeline #687 with the pending verdict, rc 3,
    the API-lag remark — one line in stderr."""
    monkeypatch.setattr(board, 'circleci_api_latest_jobs', _raises([_wf404()]))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    clock = itertools.count(0, 5)  # one snapshot: after the first, the window check trips
    monkeypatch.setattr(time, 'monotonic', lambda: next(clock))
    with pytest.raises(SystemExit) as stop:
        board._cli(['gh/AcmeCorp/app:dev', '--wait', '--timeout', '3', '--interval', '0'])
    assert stop.value.code == 3
    out = capsys.readouterr()
    assert 'Traceback' not in out.err
    assert 'CircleCI API lags' in out.err and out.err.count('CircleCI API lags') == 1
    assert 'no pipelines' not in out.out
    assert '#687' in out.out and 'a1b2c3d' in out.out and 'pending (CircleCI API lag)' in out.out


# ── CLI ──

def test_cli_json_row_and_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(board, 'circleci_api_latest_jobs',
                        lambda slug, branch: _got(setup='success', **{'build-n-deploy': 'failed'}))
    with pytest.raises(SystemExit) as stop:
        board._cli(['gh/AcmeCorp/app:dev', '--json'])
    assert stop.value.code == 4
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]['workflows'] == {'setup': 'success', 'build-n-deploy': 'failed'}


def test_cli_needs_targets(monkeypatch):
    with pytest.raises(SystemExit):
        board._cli([])


def test_cli_slug_without_prefix_rc2_without_touching_api(monkeypatch, capsys):
    """The same case with a short slug reaches code 2 without a traceback and without an API request."""
    def boom(slug, branch):
        raise AssertionError('the API must not be touched')

    monkeypatch.setattr(board, 'circleci_api_latest_jobs', boom)
    with pytest.raises(SystemExit) as stop:
        board._cli(['acme-service-x:dev', '--wait'])
    assert stop.value.code == 2
    assert 'gh/<org>/<repo>' in capsys.readouterr().err


@pytest.fixture(autouse=True)
def _gh_unavailable(monkeypatch):
    """The fallback source is off by default: tests are offline, gh is not poked.
    Fallback tests have to substitute it themselves."""
    def boom(sha, repo='', repo_dir='.'):
        raise RuntimeError('gh is not called in a test')

    monkeypatch.setattr(board, 'git_commit_status_checks', boom)


def _got(number: int = 687, sha: str = 'a1b2c3d4e5f6', **workflows) -> dict:
    """A pipeline as `circleci_api_latest_jobs` serves it (an API stand-in)."""
    return {'number': number, 'state': 'running', 'revision': sha,
            'workflows': {n: {'status': s, 'jobs': {}} for n, s in workflows.items()}}


def _wf404(url: str = 'https://circleci.com/api/v2/pipeline/p-1/workflow',
           age: float = 0.0, number: int = 687,
           revision: str = 'a1b2c3d4e5f6') -> Exception:
    """404 "Pipeline run not found" as `circleci_api_latest_jobs` raises it:
    with the card of a pipeline living `age` seconds — the card's presence is
    what tells lag from a foreign-endpoint refusal."""
    err = api.CircleCiNotFound(404, url, '{"message":"Pipeline run not found"}')
    err.pipeline = {'id': 'p-1', 'number': number, 'state': 'running',
                    'vcs': {'branch': 'dev', 'revision': revision},
                    'created_at': (time.time() - age)}
    return err


def _gh_states(**jobs) -> dict:
    """The `git_commit_status_checks` answer: jobs under the `ci/circleci: <job>` context."""
    return {'sha': 'a1b2c3d4e5f6', 'state': 'pending', 'branch_head': '',
            'checks': {f'ci/circleci: {n}': {'state': s, 'target_url': ''}
                       for n, s in jobs.items()}}


def _raises(seq: list):
    """A `circleci_api_latest_jobs` stand-in by an answer queue; an exception — raised."""
    def fake(slug, branch):
        item = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(item, BaseException):
            raise item
        return item
    return fake


def _row(**over) -> dict:
    row = {'slug': 'gh/AcmeCorp/app', 'branch': 'dev', 'number': 687,
           'sha': 'a1b2c3d', 'workflows': {'setup': 'success'}, 'state': 'success'}
    return {**row, **over}
