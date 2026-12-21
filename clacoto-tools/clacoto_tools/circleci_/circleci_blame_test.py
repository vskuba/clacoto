"""Tests of `circleci_blame` — offline: the API and logs are replaced, no live CircleCI.

The diagnosis is built from output markers, and we check it on real log slices:
the behat block is taken only after `--- Failed scenarios:` (before the mark,
feature mentions are just step comments), the tally from the summary line,
deduplication and capping; phpunit — numbered tests and `Failed asserting`; apt
— network lines; markers are resolved by the map's priority. Plus the duration
guess map with its boundaries, and the pipeline breakdown: `failed` gets only
failed/errored/canceled, deploy's log is never asked.
"""
import pytest

import clacoto_tools.circleci_.circleci_blame as blame

_BEHAT_LOG = """
Application booted
    Then I see the cart                # features/cart.feature:10
--- Failed scenarios:

    fpm | features/cart.feature:72 (on line 72)
    fpm | features/cart.feature:72
    fpm | features/checkout.feature:14

3 scenarios (1 passed, 2 failed)
"""

_PHPUNIT_LOG = """
There were 3 failures:

1) CartTest::test_total
Failed asserting that 3 matches expected 4.
2) CartTest::test_price
Failed asserting that 19.99 matches expected 20.
3) CartTest::test_flag
Failed asserting that true is false.
Failed asserting that true is false.

FAILURES!
Tests: 10, Assertions: 12, Failures: 3.
"""

_APT_LOG = """
Reading package lists...
E: Failed to fetch https://deb.debian.org/debian/pkg.deb  Could not connect
W: Temporary failure resolving 'deb.debian.org'
"""


# ————— the duration guess —————

def test_blame_guess_maps_plain_job_duration_card():
    """The map boundaries for regular jobs: 60 — still "stopped before the build",
    260 — already "deeper", 500 — "after the build, tests"; exactly at the border — the next zone."""
    assert blame._guess(0, 'app-tests') == 'stopped before the build: config/authorization'
    assert blame._guess(60, 'app-tests') == 'stopped before the build: config/authorization'
    assert blame._guess(61, 'app-tests') == 'image build failed at the network layer (apt/downloads)'
    assert blame._guess(259, 'app-tests') == 'image build failed at the network layer (apt/downloads)'
    assert blame._guess(260, 'app-tests') == 'build failed deeper (dependencies, image scripts)'
    assert blame._guess(499, 'app-tests') == 'build failed deeper (dependencies, image scripts)'
    assert blame._guess(500, 'app-tests') == 'failure after the build — tests'
    assert blame._guess(3600, 'app-tests') == 'failure after the build — tests'


def test_blame_guess_maps_deploy_phases():
    """Deploy has its own minute map: under an hour — readiness-wait, beyond — rollout."""
    assert blame._guess(30, 'deploy-dev') == 'deploy stopped before acting: cluster access/context'
    assert blame._guess(59, 'deploy-dev') == 'deploy stopped before acting: cluster access/context'
    assert blame._guess(60, 'deploy-dev').startswith('deploy ran and rolled back')
    assert blame._guess(599, 'deploy-dev').startswith('deploy ran and rolled back')
    assert blame._guess(600, 'deploy-dev') == 'deploy hung on the rollout timeout — check the stand pods'


# ————— the job duration —————

def test_blame_seconds_from_job_card(monkeypatch):
    """A job card with `Z` times — whole seconds; without the card and with swapped
    times — 0, without breaking the breakdown."""
    monkeypatch.setattr(blame, 'circleci_api_job', lambda job_id: {
        'started_at': '2026-12-05T10:00:00Z', 'stopped_at': '2026-12-05T10:05:30Z'})

    assert blame._seconds('j1') == 330

    monkeypatch.setattr(blame, 'circleci_api_job',
                        lambda job_id: {'started_at': '2026-12-05T10:05:30Z',
                                        'stopped_at': '2026-12-05T10:00:00Z'})
    assert blame._seconds('j1') == 0  # stop before start — no negative duration

    def _gone(job_id):
        raise RuntimeError('404 jobs/j1')

    monkeypatch.setattr(blame, 'circleci_api_job', _gone)
    assert blame._seconds('j1') == 0  # the card is unavailable — 0, the breakdown lives on


# ————— the behat block breakdown —————

def test_blame_behat_tally_prefers_summary_line():
    assert blame._behat_tally('36 scenarios (34 passed, 2 failed)') == '2 of 36 scenarios'
    assert blame._behat_tally('behat ran but no summary here') == 'scenarios failed'


def test_blame_behat_scenarios_take_only_block_after_mark():
    """Before the `features/...` mark — step comments, not failures; we take the block
    after the mark, up to the summary line: dedup, `(on line N)` is kept, no more than 8 are listed."""
    got = blame._behat_scenarios(_BEHAT_LOG)

    assert got == ['features/cart.feature:72 (on line 72)',
                   'features/cart.feature:72',
                   'features/checkout.feature:14']
    assert all('cart.feature:10' not in s for s in got)  # from a step comment — not taken


def test_blame_behat_scenarios_capped_at_eight():
    block = '\n'.join(f'fpm | features/f{i}.feature:{i}' for i in range(10))
    log = f'--- Failed scenarios:\n\n{block}\n\n10 scenarios (0 passed, 10 failed)\n'

    assert len(blame._behat_scenarios(log)) == 8


# ————— the job failure reason from the log —————

def test_blame_failure_deploy_does_not_ask_the_log(monkeypatch):
    """Deploy's log is short and about helm/kubectl — no test markers expected, no call made."""
    fetch, calls = _log_by_number({9: _PHPUNIT_LOG})
    monkeypatch.setattr(blame, 'circleci_api_job_log', fetch)

    got = blame.circleci_blame_failure('gh/o/r', 9, 'deploy-dev')

    assert got == {'cause': '', 'evidence': [], 'from_log': False}
    assert calls == []


def test_blame_failure_unreachable_log_is_silent_fallback(monkeypatch):
    def _gone(slug, job_number, step='', all_steps=False):
        raise RuntimeError('404 job')

    monkeypatch.setattr(blame, 'circleci_api_job_log', _gone)

    assert blame.circleci_blame_failure('gh/o/r', 2, 'app-tests') == {
        'cause': '', 'evidence': [], 'from_log': False}


def test_blame_failure_behat_marks_report_scenarios(monkeypatch):
    monkeypatch.setattr(blame, 'circleci_api_job_log',
                        _log_by_number({2: _BEHAT_LOG})[0])

    got = blame.circleci_blame_failure('gh/o/r', 2, 'app-tests')

    assert got['cause'] == 'behat: 2 of 3 scenarios' and got['from_log'] is True
    assert got['evidence'][0] == 'features/cart.feature:72 (on line 72)'


def test_blame_failure_phpunit_collects_tests_capped_at_four(monkeypatch):
    """Phpunit evidence — the `N)` headers and `Failed asserting` lines: dedup in
    place, no more than four lines are listed."""
    monkeypatch.setattr(blame, 'circleci_api_job_log',
                        _log_by_number({2: _PHPUNIT_LOG})[0])

    got = blame.circleci_blame_failure('gh/o/r', 2, 'phpunit-tests')

    assert got['cause'] == 'phpunit: failures'
    assert got['evidence'] == ['1) CartTest::test_total',
                               'Failed asserting that 3 matches expected 4.',
                               '2) CartTest::test_price',
                               'Failed asserting that 19.99 matches expected 20.']


def test_blame_failure_apt_network_marked(monkeypatch):
    """The network during apt is visible via `E: Failed to fetch` / `Temporary failure resolving`."""
    monkeypatch.setattr(blame, 'circleci_api_job_log',
                        _log_by_number({1: _APT_LOG})[0])

    got = blame.circleci_blame_failure('gh/o/r', 1, 'build')

    assert got['cause'] == 'build: network while fetching packages'
    assert got['evidence'] == [_APT_LOG.splitlines()[2], _APT_LOG.splitlines()[3]]


def test_blame_failure_behat_wins_over_phpunit_when_both_marked(monkeypatch):
    """The marker map order is the priority: behat before phpunit; both marks in the log — behat is to blame."""
    log = _PHPUNIT_LOG + '\n' + _BEHAT_LOG
    monkeypatch.setattr(blame, 'circleci_api_job_log', _log_by_number({2: log})[0])

    got = blame.circleci_blame_failure('gh/o/r', 2, 'app-tests')

    assert got['cause'].startswith('behat:')


def test_blame_failure_without_marks_returns_last_lines(monkeypatch):
    """No markers — the last non-empty log lines as they are, empty ones do not count."""
    log = 'step one\nstep two\n\n   \nstep three\nstep four\n'
    monkeypatch.setattr(blame, 'circleci_api_job_log', _log_by_number({2: log})[0])

    got = blame.circleci_blame_failure('gh/o/r', 2, 'app-tests')

    assert got['cause'] == 'no markers — the last log lines'
    assert got['evidence'] == ['step two', 'step three', 'step four']


def test_blame_latest_collects_failed_jobs_with_causes(monkeypatch):
    """In `failed` — only failed/errored/canceled in dict order; the duration guess
    gets the reason from the log, deploy's log is not asked."""
    log_calls = _latest(monkeypatch, {
        **_j('setup', 'errored', 1, 'j1'),
        **_j('app-tests', 'failed', 2, 'j2'),
        **_j('deploy-dev', 'canceled', 3, 'j3'),
        **_j('docs', 'success', 4, 'j4'),
    })

    got = blame.circleci_blame_latest('gh/o/r', 'dev')

    assert [f['name'] for f in got['failed']] == ['setup', 'app-tests', 'deploy-dev']
    setup, tests, deploy = got['failed']
    assert setup['seconds'] == 0  # the card is unavailable — we guess from 0
    assert setup['guess'] == 'stopped before the build: config/authorization'
    assert setup['cause'] == 'build: network while fetching packages'
    assert tests['seconds'] == 330 and tests['from_log'] is True
    assert tests['cause'] == 'behat: 2 of 3 scenarios'
    assert deploy['cause'] == '' and deploy['from_log'] is False
    assert deploy['guess'] == 'deploy stopped before acting: cluster access/context'
    assert log_calls == [1, 2]  # deploy (3) — the log was untouched
    assert got['status'] == 'failed'
    assert got['jobs'] == {'setup': 'errored', 'app-tests': 'failed',
                           'deploy-dev': 'canceled', 'docs': 'success'}
    assert got['number'] == 687


def test_blame_latest_success_pipeline_reports_nothing_failed(monkeypatch):
    _latest(monkeypatch, _j('build', 'success', 1, 'j1'), wf_status='success')

    got = blame.circleci_blame_latest('gh/o/r', 'dev')

    assert got['failed'] == [] and got['status'] == 'success'


def test_blame_latest_branch_without_pipelines(monkeypatch):
    monkeypatch.setattr(blame, 'circleci_api_latest_jobs', lambda slug, branch: {})

    assert blame.circleci_blame_latest('gh/o/r', 'dev') == {
        'number': None, 'failed': [], 'jobs': {}}


def test_blame_latest_slug_falls_back_to_git_remote(monkeypatch):
    seen = {}
    monkeypatch.setattr(blame, 'circleci_api_latest_jobs',
                        lambda slug, branch: seen.update(slug=slug, branch=branch) or {})
    monkeypatch.setattr(blame, 'circleci_api_slug', lambda *a: 'gh/o/r')

    blame.circleci_blame_latest('', 'staging')

    assert seen == {'slug': 'gh/o/r', 'branch': 'staging'}


# ————— CLI —————

def test_blame_cli_prints_cause_and_guess_fallback(monkeypatch, capsys):
    """CLI: the probe line first, then per job; deploy's `cause` is empty — a line
    with the `guess:` hint instead of the reason from the log."""
    _latest(monkeypatch, {
        **_j('app-tests', 'failed', 2, 'j2'),
        **_j('deploy-dev', 'canceled', 3, 'j3'),
    })
    monkeypatch.setattr(blame, 'circleci_watch_probe',
                        lambda slug, branches: 'dev#687 w=failed')

    blame._cli(['--slug', 'gh/o/r', '--branches', 'dev'])

    out = capsys.readouterr().out.splitlines()
    assert out[0] == 'dev#687 w=failed'
    assert '  dev #687 app-tests: 330s — behat: 2 of 3 scenarios' in out
    assert '      features/cart.feature:72 (on line 72)' in out
    assert ('  dev #687 deploy-dev: 0s — guess: deploy stopped before acting: '
            'cluster access/context') in out


def _log_by_number(logs: dict):
    """A `circleci_api_job_log` stand-in: the log by job number, foreign numbers — 404."""
    calls = []

    def fetch(slug, job_number, step='', all_steps=False):
        calls.append(job_number)
        if job_number not in logs:
            raise RuntimeError(f'404 job {job_number}')
        return logs[job_number]

    return fetch, calls


# ————— the last pipeline breakdown —————

def _latest(monkeypatch, workflows: dict, number: int = 687, wf_status: str = 'failed') -> dict:
    """An API chain stand-in: a pipeline with `workflows`, job cards — 404,
    except those listed in `cards`; logs — from `logs`."""
    logs = {'app-tests': _BEHAT_LOG, 'setup': _APT_LOG}
    fetch, log_calls = _log_by_number(
        {n: logs[name] for name, n in (('app-tests', 2), ('setup', 1)) if name in logs})
    cards = {'j2': {'started_at': '2026-12-05T10:00:00Z',
                    'stopped_at': '2026-12-05T10:05:30Z'}}

    def card(job_id):
        if job_id not in cards:
            raise RuntimeError(f'404 jobs/{job_id}')
        return cards[job_id]

    monkeypatch.setattr(blame, 'circleci_api_latest_jobs', lambda slug, branch: {
        'number': number, 'state': 'executed', 'revision': 'c' * 40,
        'workflows': {'build-n-deploy': {'status': wf_status, 'jobs': workflows}}})
    monkeypatch.setattr(blame, 'circleci_api_job', card)
    monkeypatch.setattr(blame, 'circleci_api_job_log', fetch)
    monkeypatch.setattr(blame, 'circleci_api_slug', lambda *a: 'gh/o/r')
    return log_calls


def _j(name, status, number, job_id):
    return {name: {'status': status, 'job_number': number, 'id': job_id}}
