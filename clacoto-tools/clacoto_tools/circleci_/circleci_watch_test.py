"""Tests of `circleci_watch` — offline: the API is replaced by a snapshot queue, time — by a counter.

The value of probe is the exact line format on which the watchman catches the
change: first the workflow, then its jobs, an empty branch — `—`, the branch
order preserved. The value of waiting is in the decisions: the workflows
themselves count as terminal (the jobs — as they are), a foreign revision is
waited through silently, empty workflows are not the finale yet, and past
`limit` — `timeout` even on a branch without pipelines. A finale on the same
tick as the limit outranks the limit: the finality check sits before the
deadline check.
"""
import pytest

import clacoto_tools.circleci_.circleci_watch as watch

_REV_A = 'a' * 40
_REV_B = 'b' * 40
_SLUG = 'gh/AcmeCorp/app'


# ————— probe: the snapshot format —————

def test_probe_line_lists_workflow_then_its_jobs(monkeypatch):
    """The line is exactly the one where a watchman catches the change with a
    `name=(success|failed)` regex: the workflow with its status, then its jobs — in dict order."""
    _poll(monkeypatch, [_pipe(workflows={
        'build-n-deploy': {'status': 'failed', 'jobs': {
            **_job('build', 'success', 1), **_job('deploy-dev', 'failed', 2)}}})])

    text = watch.circleci_watch_probe(_SLUG, ('dev',))

    assert text == 'dev#687 build-n-deploy=failed build=success deploy-dev=failed'


def test_probe_branch_without_pipelines_is_a_dash(monkeypatch):
    _poll(monkeypatch, [{}])

    assert watch.circleci_watch_probe(_SLUG, ('nov',)) == 'nov —'


def test_probe_keeps_branch_order_one_line_per_branch(monkeypatch):
    """Lines — as many as the branches, in the same order: humans and watchmen read them by eye."""
    results = [_pipe(number=687, workflows={'w': {'status': 'failed', 'jobs': {}}}),
               _pipe(number=685, workflows={'w': {'status': 'running', 'jobs': {}}})]
    _poll(monkeypatch, results)

    text = watch.circleci_watch_probe(_SLUG, ('dev', 'staging'))

    assert text.splitlines() == ['dev#687 w=failed', 'staging#685 w=running']


def test_probe_slug_falls_back_to_git_remote(monkeypatch):
    calls = _poll(monkeypatch, [{}])
    monkeypatch.setattr(watch, 'circleci_api_slug', lambda *a: 'gh/o/r')

    watch.circleci_watch_probe('', ('dev',))

    assert calls == [('gh/o/r', 'dev')]


# ————— branch: waiting for a terminal state —————

def test_branch_final_on_first_look_returns_without_sleeping(monkeypatch):
    """All success already at first glance — no pauses; waited=0, status by workflow."""
    clock = _clock(monkeypatch)
    _poll(monkeypatch, [_pipe(workflows={
        'build-n-deploy': {'status': 'success', 'jobs': _job('deploy-dev', 'success')}})])

    got = watch.circleci_watch_branch(_SLUG, 'dev')

    assert got['status'] == 'success' and got['waited'] == 0
    assert clock.slept == []


def test_branch_not_all_final_keeps_sleeping_then_reports_failed(monkeypatch):
    """A running workflow — not the finale, we wait; when all became final but not
    all success (and `canceled` is not success either) — the total is `failed`, exactly one pause."""
    clock = _clock(monkeypatch)
    _poll(monkeypatch, [
        _pipe(workflows={'w1': {'status': 'success', 'jobs': {}},
                         'w2': {'status': 'running', 'jobs': {}}}),
        _pipe(workflows={'w1': {'status': 'success', 'jobs': {}},
                         'w2': {'status': 'canceled', 'jobs': {}}}),
    ])

    got = watch.circleci_watch_branch(_SLUG, 'dev', every=30)

    assert clock.slept == [30] and got['waited'] == 30
    assert got['status'] == 'failed'


def test_branch_foreign_revision_is_waited_silently(monkeypatch):
    """A foreign revision is final — but we wait for ours: it is passed over
    silently, the pipeline of our own revision is returned."""
    _clock(monkeypatch)
    _poll(monkeypatch, [
        _pipe(number=686, revision=_REV_B, workflows={'w': {'status': 'failed', 'jobs': {}}}),
        _pipe(number=687, revision=_REV_A, workflows={'w': {'status': 'success', 'jobs': {}}}),
    ])

    got = watch.circleci_watch_branch(_SLUG, 'dev', every=10, expect_sha='aaaa')

    assert got['number'] == 687 and got['status'] == 'success'


def test_branch_workflows_not_upyet_are_not_final(monkeypatch):
    """The 404 race: the pipeline exists, workflows are not readable yet (empty dict) — not the finale."""
    clock = _clock(monkeypatch)
    _poll(monkeypatch, [
        _pipe(workflows={}),
        _pipe(workflows={'w': {'status': 'success', 'jobs': {}}}),
    ])

    got = watch.circleci_watch_branch(_SLUG, 'dev', every=30)

    assert clock.slept == [30] and got['status'] == 'success'


def test_branch_timeout_after_limit_keeps_last_snapshot(monkeypatch):
    """Past `limit` — status `timeout`, the last snapshot is kept, not lost."""
    _clock(monkeypatch)
    _poll(monkeypatch, [_pipe(workflows={'w': {'status': 'running', 'jobs': {}}})])

    got = watch.circleci_watch_branch(_SLUG, 'dev', every=600, limit=1200)

    assert got['status'] == 'timeout' and got['waited'] == 1200
    assert got['number'] == 687  # the last snapshot survived to the return


def test_branch_without_pipelines_times_out_without_raising(monkeypatch):
    """A branch without pipelines at all (`{}`) — the same `timeout`, without a KeyError on revision."""
    _clock(monkeypatch)
    _poll(monkeypatch, [{}])

    got = watch.circleci_watch_branch(_SLUG, 'dev', every=600, limit=600)

    assert got == {'waited': 600, 'status': 'timeout'}


def test_branch_final_on_the_limit_tick_wins_over_timeout(monkeypatch):
    """A finale on the very tick the deadline falls — is a finale: the finality check
    runs before the deadline, otherwise a fresh result is forgone in vain."""
    _clock(monkeypatch)
    _poll(monkeypatch, [
        _pipe(workflows={'w': {'status': 'running', 'jobs': {}}}),
        _pipe(workflows={'w': {'status': 'success', 'jobs': {}}}),
    ])

    got = watch.circleci_watch_branch(_SLUG, 'dev', every=100, limit=100)

    assert got['status'] == 'success' and got['waited'] == 100


# ————— CLI: return codes —————

def test_cli_probe_exit_code_per_status(monkeypatch, capsys):
    """0 — all success, 4 — some failed/errored, 3 — still running; the snapshot text is printed."""
    cases = [('dev#1 w=success', 0), ('dev#1 w=failed', 4), ('dev#1 w=errored', 4),
             ('dev#1 w=running', 3), ('dev#1 w=on_hold', 3), ('dev#1 w=queued', 3),
             ('dev —', 0)]
    for text, code in cases:
        monkeypatch.setattr(watch, 'circleci_watch_probe', lambda *a, **k: text)

        with pytest.raises(SystemExit) as gone:
            watch._cli(['--probe'])

        assert gone.value.code == code, text
        assert text in capsys.readouterr().out


def test_cli_wait_prints_breakdown_and_exits_by_status(monkeypatch, capsys):
    """Wait to the finale: a header with the number/revision, the breakdown by
    workflows and jobs; success — 0, failed — 4."""
    got = {'number': 687, 'status': 'failed', 'waited': 120, 'revision': _REV_A,
           'workflows': {'build-n-deploy': {'status': 'failed',
                                           'jobs': _job('deploy-dev', 'failed', 12)}}}
    monkeypatch.setattr(watch, 'circleci_watch_branch', lambda *a, **k: got)

    with pytest.raises(SystemExit) as gone:
        watch._cli(['--branch', 'dev'])

    assert gone.value.code == 4
    out = capsys.readouterr().out
    assert 'pipeline #687 failed (120s) rev aaaaaaa' in out
    assert 'build-n-deploy: failed' in out and 'deploy-dev: failed #12' in out


class _Clock:
    """Monotonic time per sleep call: we wait a quota of rounds, not real seconds."""

    def __init__(self):
        self.now = 0.0
        self.slept = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def _job(name: str, status: str, number: int = 1) -> dict:
    return {name: {'status': status, 'job_number': number, 'id': name}}


def _pipe(number: int = 687, revision: str = _REV_A, workflows: dict | None = None) -> dict:
    """A snapshot of `circleci_api_latest_jobs`: {workflow: {'status', 'jobs': {...}}}."""
    return {'number': number, 'state': 'executed', 'revision': revision,
            'workflows': workflows if workflows is not None else {}}


def _clock(monkeypatch) -> _Clock:
    c = _Clock()
    monkeypatch.setattr(watch, 'time', c)
    return c


def _poll(monkeypatch, results: list) -> list:
    """latest_jobs — an answer queue per call; the last answer repeats so the branch
    "loops" on it until the limit. Returns a list of (slug, branch)."""
    calls = []

    def fake(slug, branch):
        calls.append((slug, branch))
        return results.pop(0) if len(results) > 1 else (results[0] if results else {})

    monkeypatch.setattr(watch, 'circleci_api_latest_jobs', fake)
    return calls
