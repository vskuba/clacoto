"""Tests of `circleci_release` — offline: `git` and the API are replaced, no real repository or network.

The value of the tag is the order: `fetch` before the sha lookup (otherwise
`git tag -a <tag> <sha>` on a clone without fresh objects fails with
`fatal: bad object type`). The value of the trace is three decisions: lines
ordered by start time with the timeless jobs moving to the end, reading times
out of the job card (the job list often lacks them), and that a job without
`started_at` — queued or an approvals-stuck `hold-prod` — does not crash the
breakdown. Plus the outcome format: keys only get appended to `RESULT=`.
"""
import itertools
import time

import pytest

import clacoto_tools.circleci_.circleci_api as api
import clacoto_tools.circleci_.circleci_release as release

_SHA = 'a' * 40
_SLUG = 'gh/AcmeCorp/app'
_PIPE = 687


def test_release_tag_fetches_before_resolving_sha(monkeypatch):
    """The first command is `git fetch origin --tags`; the tag goes onto the sha from the fresh ls-remote."""
    calls = []
    monkeypatch.setattr(release, '_run',
                        _fake_run(calls, {'refs/heads/master': _SHA, 'refs/tags/v3.7.41': 'b' * 40}))

    got = release.circleci_release_tag('/repo', tag='v3.7.42')

    assert calls[0] == ['git', '-C', '/repo', 'fetch', 'origin', '--tags', '--quiet']
    assert ['git', '-C', '/repo', 'tag', '-a', 'v3.7.42', _SHA, '-m', 'v3.7.42'] in calls
    assert ['git', '-C', '/repo', 'push', 'origin', 'v3.7.42'] in calls
    assert got == {'tag': 'v3.7.42', 'sha': _SHA}


def test_release_tag_unknown_sha_raises_after_fetch(monkeypatch):
    """No ref even after fetch — RuntimeError says straight about the unknown sha."""
    calls = []
    monkeypatch.setattr(release, '_run', _fake_run(calls, {'refs/heads/main': _SHA}))

    with pytest.raises(RuntimeError, match='the sha of ref .* unknown'):
        release.circleci_release_tag('/repo', tag='v3.7.42', ref='refs/heads/release')

    assert 'fetch' in calls[0]
    assert not any('tag' == argv[3] for argv in calls)  # the tag was not put


def test_release_tag_existing_tag_raises_without_tagging(monkeypatch):
    """The tag is already on origin — an error before any needless actions with the tag."""
    calls = []
    monkeypatch.setattr(release, '_run',
                        _fake_run(calls, {'refs/heads/master': _SHA, 'refs/tags/v3.7.42': 'b' * 40}))

    with pytest.raises(RuntimeError, match='already on origin'):
        release.circleci_release_tag('/repo', tag='v3.7.42')

    assert not any('tag' == argv[3] for argv in calls)


def test_tag_semver_reads_release_refs():
    """`refs/tags/[v]X.Y.Z[^]` becomes three numbers: the optional `v`, the optional `^`."""
    assert release.circleci_release_tag_semver('refs/tags/v3.7.41') == (3, 7, 41)
    assert release.circleci_release_tag_semver('refs/tags/0.1.10') == (0, 1, 10)
    assert release.circleci_release_tag_semver('refs/tags/v1.2.3^') == (1, 2, 3)


def test_tag_semver_is_none_for_other_refs():
    """A branch, an unfinished version, the peel suffix `^{}`, a bare tag name — None."""
    for ref in ('refs/heads/master', 'refs/tags/v3.7', 'refs/tags/v3.7.41.2',
                'refs/tags/v3.7.41^{}', 'refs/tags/versionish', 'v3.7.41'):
        assert release.circleci_release_tag_semver(ref) is None, ref


def test_next_tag_reads_refs_through_the_public_parser(monkeypatch):
    """`next_tag` is built on `tag_semver`: the highest patch rolls up, the prefix filters out
    the tags that carry no mark, a branch never takes part."""
    monkeypatch.setattr(release, '_run', _fake_run(
        [], {'refs/tags/v0.1.9': _SHA, 'refs/tags/v0.2.0': _SHA, 'refs/tags/9.9.9': _SHA,
             'refs/heads/master': _SHA}))

    assert release.circleci_release_next_tag('/repo', prefix='v') == 'v0.2.1'


# ── the trace ──

def test_timeline_orders_jobs_by_start_over_workflows(monkeypatch):
    """Lines by start time, not by workflow order; the timeless — to the end."""
    _api(monkeypatch, {
        'setup': [_job('setup', start='2026-11-18T09:30:00Z', stop='2026-11-18T09:30:41Z',
                       number=1)],
        'build-n-deploy': [
            _job('deploy-prod', start='2026-11-18T09:41:15Z', stop='2026-11-18T09:45:02Z',
                 number=4),
            _job('hold-prod', start='2026-11-18T09:32:14Z', stop='2026-11-18T09:41:12Z'),
            _job('tests', status='queued'),
        ],
    })

    rows = release.circleci_release_timeline(_SLUG, _PIPE)

    assert [r['name'] for r in rows] == ['setup', 'hold-prod', 'deploy-prod', 'tests']
    assert _lines(rows) == [
        'setup success 2026-11-18T09:30:00Z..2026-11-18T09:30:41Z (41s)',
        'hold-prod success 2026-11-18T09:32:14Z..2026-11-18T09:41:12Z (8m58s)',
        'deploy-prod success 2026-11-18T09:41:15Z..2026-11-18T09:45:02Z (3m47s)',
        'tests queued -..- (-)',
    ]
    # a duration longer than an hour — by hours, minutes with two digits
    assert release._dur_text(7384) == '2h03m'


def test_timeline_milliseconds_and_offset_normalized_to_utc(monkeypatch):
    """Fractional seconds and an offset: one UTC format in the line, the order does not break."""
    _api(monkeypatch, {'wf': [
        _job('build', start='2026-11-18T09:31:02.417Z', stop='2026-11-18T09:32:11.900Z'),
        _job('late', start='2026-11-18T12:32:12+03:00', stop='2026-11-18T09:33:12Z'),
    ]})

    rows = release.circleci_release_timeline(_SLUG, _PIPE)

    assert [r['name'] for r in rows] == ['build', 'late']
    assert rows[0]['started_at'] == '2026-11-18T09:31:02Z'
    assert rows[0]['seconds'] == 69  # 1m08s, not 1m09s from rounding up
    assert rows[1]['started_at'] == '2026-11-18T09:32:12Z'


def test_timeline_jobs_without_start_do_not_crash(monkeypatch):
    """Queued and an approvals-stuck hold without times — a line with `-`, the card is not called."""
    calls = _api(monkeypatch, {'wf': [
        _job('build', status='success', start='2026-11-18T09:31:02Z',
             stop='2026-11-18T09:36:02Z', number=2),
        _job('hold-prod', status='blocked', number=0),
        _job('deploy-prod', status='not_run', number=0),
    ]})

    rows = release.circleci_release_timeline(_SLUG, _PIPE)

    # the tail without a start sorts by name: the line order does not depend on the API answer
    assert _lines(rows)[1:] == ['deploy-prod not_run -..- (-)', 'hold-prod blocked -..- (-)']
    assert [r['seconds'] for r in rows[1:]] == [None, None]
    assert calls == []  # for unstarted jobs the card is not begged for


def test_timeline_stop_read_from_job_card(monkeypatch):
    """The job list has only the start — the stop and duration are read out of the job card."""
    calls = _api(monkeypatch,
                 {'wf': [_job('deploy-prod', start='2026-11-18T09:41:15Z', number=4)]},
                 cards={'deploy-prod': {'started_at': '2026-11-18T09:41:15Z',
                                        'finished_at': '2026-11-18T09:45:02Z'}})

    rows = release.circleci_release_timeline(_SLUG, _PIPE)

    assert calls == ['deploy-prod']
    assert _lines(rows) == [
        'deploy-prod success 2026-11-18T09:41:15Z..2026-11-18T09:45:02Z (3m47s)']
    assert rows[0]['job_number'] == 4 and rows[0]['workflow'] == 'wf'


def test_timeline_unreachable_job_card_leaves_row_without_times(monkeypatch):
    """The job card is unavailable — the trace still comes together, the job stays without times."""
    _api(monkeypatch, {'wf': [_job('deploy-prod', start='2026-11-18T09:41:15Z')]})

    rows = release.circleci_release_timeline(_SLUG, _PIPE)

    assert _lines(rows) == ['deploy-prod success 2026-11-18T09:41:15Z..- (-)']


def test_timeline_duration_from_api_field_when_stop_absent(monkeypatch):
    """The duration from the API answer (`duration`) does not invent a stop: there may be none."""
    _api(monkeypatch, {'wf': [_job('build', status='running',
                                  start='2026-11-18T09:31:00Z', duration=95)]})

    rows = release.circleci_release_timeline(_SLUG, _PIPE)

    assert _lines(rows) == ['build running 2026-11-18T09:31:00Z..- (1m35s)']


def test_timeline_unknown_pipeline_raises(monkeypatch):
    """No pipeline number — a RuntimeError with a clear text, not an empty list."""
    monkeypatch.setattr(release, 'circleci_api_pipeline', lambda *a, **k: {})

    with pytest.raises(RuntimeError, match='not visible'):
        release.circleci_release_timeline(_SLUG, 999)


# ── the deployment times ──

def test_deploy_times_take_latest_successful_deploy(monkeypatch):
    """`deployed_at` — the stop of the latest successful `deploy*`; a failed one is not counted."""
    rows = [
        {'name': 'deploy-dev', 'status': 'success', 'stopped_at': '2026-11-18T09:20:00Z'},
        {'name': 'deploy-stage', 'status': 'failed', 'stopped_at': '2026-11-18T09:25:00Z'},
        {'name': 'deploy-prod', 'status': 'success', 'stopped_at': '2026-11-18T09:45:02Z'},
        {'name': 'hold-prod', 'status': 'success', 'stopped_at': '2026-11-18T09:41:12Z'},
    ]

    assert release.circleci_release_deploy_times(rows) == {
        'deployed_at': '2026-11-18T09:45:02Z', 'hold_approved_at': '2026-11-18T09:41:12Z'}


def test_deploy_times_empty_while_hold_waits(monkeypatch):
    """The pipeline stood for approval: neither a deployment nor a button — no keys at all."""
    rows = [{'name': 'hold-prod', 'status': 'blocked', 'stopped_at': ''}]

    assert release.circleci_release_deploy_times(rows) == {}


def test_wait_until_done_adds_timeline_and_deployed_at(monkeypatch):
    """Reached success — the result has the trace and `deployed_at` with `hold_approved_at`."""
    monkeypatch.setattr(release, 'circleci_api_latest_jobs',
                        lambda slug, branch: _last(**{'build-n-deploy': 'success'}))
    _api(monkeypatch, {'wf': [
        _job('hold-prod', start='2026-11-18T09:32:14Z', stop='2026-11-18T09:41:12Z'),
        _job('deploy-prod', start='2026-11-18T09:41:15Z', stop='2026-11-18T09:45:02Z', number=4),
    ]})

    got = release.circleci_release_wait(_SLUG, 'v3.1.72')

    assert got['state'] == 'success' and got['number'] == _PIPE
    assert [r['name'] for r in got['timeline']] == ['hold-prod', 'deploy-prod']
    assert got['deployed_at'] == '2026-11-18T09:45:02Z'
    assert got['hold_approved_at'] == '2026-11-18T09:41:12Z'


def test_wait_on_hold_has_no_deployed_at(monkeypatch):
    """Stood on approvals: no `deployed_at` in the result, the trace is there."""
    monkeypatch.setattr(release, 'circleci_api_latest_jobs',
                        lambda slug, branch: _last(**{'build-n-deploy': 'on_hold'}))
    _api(monkeypatch, {'wf': [_job('build', start='2026-11-18T09:31:00Z',
                                   stop='2026-11-18T09:36:00Z'),
                              _job('hold-prod', status='blocked')]})

    got = release.circleci_release_wait(_SLUG, 'v3.1.72')

    assert got['state'] == 'hold'
    assert 'deployed_at' not in got and 'hold_approved_at' not in got
    assert _lines(got['timeline'])[-1] == 'hold-prod blocked -..- (-)'


def test_wait_keeps_state_when_timeline_api_fails(monkeypatch):
    """The trace is unavailable — the waiting does not crash, the outcome does not change, the reason is named."""
    monkeypatch.setattr(release, 'circleci_api_latest_jobs',
                        lambda slug, branch: _last(**{'build-n-deploy': 'failed'}))
    monkeypatch.setattr(release, 'circleci_api_pipeline',
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError('404 pipeline')))

    got = release.circleci_release_wait(_SLUG, 'v3.1.72')

    assert got['state'] == 'failed' and 'timeline' not in got
    assert '404' in got['timeline_error']


def test_cli_wait_appends_keys_after_pipeline(monkeypatch, capsys):
    """The outcome line is compatible: `RESULT=… tag=… pipeline=…` unchanged, keys — at the end."""
    _cli_ready(monkeypatch)
    monkeypatch.setattr(release, 'circleci_api_latest_jobs',
                        lambda slug, branch: _last(**{'build-n-deploy': 'success'}))
    _api(monkeypatch, {'wf': [
        _job('hold-prod', start='2026-11-18T09:32:14Z', stop='2026-11-18T09:41:12Z'),
        _job('deploy-prod', start='2026-11-18T09:41:15Z', stop='2026-11-18T09:45:02Z'),
    ]})

    with pytest.raises(SystemExit) as stop:
        release._cli(['wait', '--repo', '/repo', '--tag', 'v3.1.72'])

    out = capsys.readouterr().out.splitlines()
    assert stop.value.code == 0
    assert out[-1].startswith(f'RESULT=SUCCESS tag=v3.1.72 pipeline={_PIPE} ')
    assert out[-1].endswith('deployed_at=2026-11-18T09:45:02Z '
                            'hold_approved_at=2026-11-18T09:41:12Z')
    assert '    deploy-prod success 2026-11-18T09:41:15Z..2026-11-18T09:45:02Z (3m47s)' in out


def test_cli_hold_result_keeps_code_five_and_no_deploy_keys(monkeypatch, capsys):
    """Hold: code 5 and the outcome has neither `deployed_at` nor `hold_approved_at`."""
    _cli_ready(monkeypatch)
    monkeypatch.setattr(release, 'circleci_api_latest_jobs',
                        lambda slug, branch: _last(**{'build-n-deploy': 'on_hold'}))
    _api(monkeypatch, {'wf': [_job('hold-prod', status='blocked')]})

    with pytest.raises(SystemExit) as stop:
        release._cli(['wait', '--repo', '/repo', '--tag', 'v3.1.72'])

    out = capsys.readouterr().out
    assert stop.value.code == 5
    assert f'RESULT=HOLD_WAITING_APPROVAL tag=v3.1.72 pipeline={_PIPE}\n' in out


def test_cli_timeline_by_tag_prints_rows_and_times(monkeypatch, capsys):
    """`timeline --tag` finds the tag pipeline itself and prints the trace with deployment times."""
    _cli_ready(monkeypatch)
    calls = _api(monkeypatch, {'wf': [
        _job('deploy-prod', start='2026-11-18T09:41:15Z', stop='2026-11-18T09:45:02Z'),
        _job('hold-prod', start='2026-11-18T09:32:14Z', stop='2026-11-18T09:41:12Z'),
    ]})

    release._cli(['timeline', '--repo', '/repo', '--tag', 'v3.1.72'])

    out = capsys.readouterr().out.splitlines()
    assert out[0] == f'pipeline #{_PIPE} {_SLUG}'
    assert out[1] == '  hold-prod success 2026-11-18T09:32:14Z..2026-11-18T09:41:12Z (8m58s)'
    assert out[-1] == '  deployed_at=2026-11-18T09:45:02Z hold_approved_at=2026-11-18T09:41:12Z'
    assert calls == []


def test_cli_timeline_needs_tag_or_pipeline(monkeypatch):
    _cli_ready(monkeypatch)
    with pytest.raises(SystemExit):
        release._cli(['timeline', '--repo', '/repo'])


def test_cli_timeline_without_visible_pipeline_stops(monkeypatch):
    """The CLI stops by name when the branch shows no visible pipeline."""
    _cli_ready(monkeypatch)
    monkeypatch.setattr(release, 'circleci_api_pipeline', lambda slug, branch='': {})

    with pytest.raises(SystemExit, match='not visible'):
        release._cli(['timeline', '--repo', '/repo', '--tag', 'v3.1.72'])


# ── a wrong repo name is a refusal (code 2), not a traceback ──

def test_cli_next_wrong_cwd_is_refusal(monkeypatch, capsys):
    """`next --repo <short name>` from the wrong cwd: git ls-remote fails — a code-2 refusal
    with the message on stderr, not an uncaught RuntimeError (the 12-04 crash)."""
    def boom(argv):
        raise RuntimeError("git -C short-name ls-remote --refs origin -> "
                           "fatal: cannot change to 'short-name': No such file or directory")
    monkeypatch.setattr(release, '_run', boom)

    with pytest.raises(SystemExit) as stop:
        release._cli(['next', '--repo', 'short-name'])

    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert 'error:' in err and 'short-name' in err


def test_cli_next_no_semver_tag_is_refusal(monkeypatch, capsys):
    """Origin carries no semver tag — `next` refuses with code 2, not a traceback."""
    monkeypatch.setattr(release, '_run', _fake_run([], {'refs/heads/master': _SHA}))

    with pytest.raises(SystemExit) as stop:
        release._cli(['next', '--repo', '/repo'])

    assert stop.value.code == 2
    assert 'no semver tag' in capsys.readouterr().err


def test_cli_timeline_short_repo_is_refusal(monkeypatch, capsys):
    """`timeline --repo <short name>`: the slug lookup says `not a git clone` — code 2,
    not the rc-70 traceback of 12-08."""
    def slug(repo='.'):
        raise RuntimeError(f'not a git clone: {repo}')
    monkeypatch.setattr(release, 'circleci_api_slug', slug)

    with pytest.raises(SystemExit) as stop:
        release._cli(['timeline', '--repo', 'short-name', '--tag', 'v3.1.72'])

    assert stop.value.code == 2
    assert 'not a git clone' in capsys.readouterr().err


def test_wait_fresh_pipeline_404_is_pending_then_recovers(monkeypatch, capsys):
    """A just-pushed tag 404s on its workflows: pending, the next ticks retry, then success —
    not a traceback; the API-lag remark is printed once."""
    monkeypatch.setattr(release, 'circleci_api_latest_jobs',
                        _seq([_wf404(), _wf404(), _last(**{'build-n-deploy': 'success'})]))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    _api(monkeypatch, {'wf': [_job('deploy-prod', start='2026-11-18T09:41:15Z',
                                   stop='2026-11-18T09:45:02Z')]})

    got = release.circleci_release_wait(_SLUG, 'v3.1.72', timeout=100, interval=0)

    assert got['state'] == 'success' and got['number'] == _PIPE
    assert capsys.readouterr().err.count('CircleCI API lags') == 1


def test_wait_lag_persists_until_timeout(monkeypatch, capsys):
    """An incident-day lag: pending until the deadline (state timeout), polling on — not one
    tick with a traceback; the remark is one, not every tick."""
    calls = []

    def fake(slug, branch):
        calls.append(1)
        raise _wf404()
    monkeypatch.setattr(release, 'circleci_api_latest_jobs', fake)
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    clock = itertools.count(0, 3)
    monkeypatch.setattr(time, 'monotonic', lambda: next(clock))

    got = release.circleci_release_wait(_SLUG, 'v3.1.72', timeout=10, interval=0)

    assert got['state'] == 'timeout' and len(calls) >= 2
    assert capsys.readouterr().err.count('CircleCI API lags') == 1


def test_wait_foreign_404_without_card_propagates(monkeypatch):
    """A 404 without a pipeline card (a foreign endpoint) is a refusal on the merits, not lag."""
    err = api.CircleCiNotFound(404, 'https://circleci.com/api/v2/project/gh/AcmeCorp/app/pipeline',
                               '{"message":"Found no pipelines for this user"}')
    monkeypatch.setattr(release, 'circleci_api_latest_jobs', _seq([err]))
    monkeypatch.setattr(time, 'sleep', lambda s: None)

    with pytest.raises(api.CircleCiNotFound):
        release.circleci_release_wait(_SLUG, 'v3.1.72', timeout=100, interval=0)


def test_cli_wait_fresh_pipeline_lag_times_out_not_crash(monkeypatch, capsys):
    """The CLI over a persistent fresh-tag lag: RESULT=TIMEOUT, code 3 — not a rc-70 traceback."""
    _cli_ready(monkeypatch)
    monkeypatch.setattr(release, 'circleci_api_latest_jobs', _seq([_wf404()]))
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    clock = itertools.count(0, 3)
    monkeypatch.setattr(time, 'monotonic', lambda: next(clock))

    with pytest.raises(SystemExit) as stop:
        release._cli(['wait', '--repo', '/repo', '--tag', 'v3.1.72', '--timeout', '10'])

    assert stop.value.code == 3
    captured = capsys.readouterr()
    assert 'RESULT=TIMEOUT' in captured.out
    assert captured.err.count('CircleCI API lags') == 1


def test_cli_wait_foreign_404_is_refusal(monkeypatch, capsys):
    """The CLI over a foreign-endpoint 404: a code-2 refusal, not a traceback."""
    _cli_ready(monkeypatch)
    err = api.CircleCiNotFound(404, 'https://circleci.com/api/v2/project/gh/AcmeCorp/app/pipeline',
                               '{"message":"Found no pipelines for this user"}')
    monkeypatch.setattr(release, 'circleci_api_latest_jobs', _seq([err]))
    monkeypatch.setattr(time, 'sleep', lambda s: None)

    with pytest.raises(SystemExit) as stop:
        release._cli(['wait', '--repo', '/repo', '--tag', 'v3.1.72'])

    assert stop.value.code == 2
    assert 'error:' in capsys.readouterr().err


def _job(name: str, status: str = 'success', start: str = '', stop: str = '',
         number: int = 0, **over) -> dict:
    """The job card from `circleci_api_jobs`; no time — no key, as in the API."""
    job = {'name': name, 'status': status, 'job_number': number, 'id': name}
    if start:
        job['started_at'] = start
    if stop:
        job['stopped_at'] = stop
    return {**job, **over}


def _api(monkeypatch, jobs: dict, cards: dict | None = None,
         fetched: list | None = None) -> list:
    """The trace API is replaced: `jobs` — {workflow: [jobs]}, `cards` — job cards by uuid.

    To a job whose card is not in `cards` the endpoint answers 404 — the same way
    an unavailable card does in life. Returns the list of calls for the cards.
    """
    calls = fetched if fetched is not None else []
    cards = cards or {}

    def pipeline(slug, branch='', number=0):
        return {'id': 'pipe-1', 'number': int(number or _PIPE)}

    def card(job_id: str) -> dict:
        calls.append(job_id)
        if job_id not in cards:
            raise RuntimeError(f'404 jobs/{job_id}: Invalid ID.')
        return cards[job_id]

    monkeypatch.setattr(release, 'circleci_api_pipeline', pipeline)
    monkeypatch.setattr(release, 'circleci_api_workflows',
                        lambda pid: [{'id': name, 'name': name, 'status': 'success'}
                                     for name in jobs])
    monkeypatch.setattr(release, 'circleci_api_jobs', lambda wid: jobs[wid])
    monkeypatch.setattr(release, 'circleci_api_job', card)
    return calls


def _lines(rows: list) -> list:
    return [release.circleci_release_timeline_line(r) for r in rows]


# ── the tag: the order of git commands ──

def _fake_run(calls, refs):
    """`_run` as an origin from one answer: ls-remote gives `refs`, everything else — empty."""
    def run(argv):
        calls.append(argv)
        if 'ls-remote' in argv:
            return ''.join(f'{sha}\t{ref}\n' for ref, sha in refs.items())
        return ''
    return run


# ── waiting: the outcome plus the trace ──

def _last(**statuses) -> dict:
    """A pipeline snapshot as `circleci_api_latest_jobs` serves it."""
    return {'number': _PIPE, 'state': 'executed', 'revision': 'a' * 40,
            'workflows': {n: {'status': s, 'jobs': {}} for n, s in statuses.items()}}


# ── CLI: the outcome format ──

def _cli_ready(monkeypatch):
    monkeypatch.setattr(release, 'circleci_api_slug', lambda repo='.': _SLUG)


# ── a fresh-pipeline 404 is waited out as API lag (the circleci_board approach) ──

def _wf404() -> Exception:
    """404 "Pipeline run not found" with the pipeline card on the exception — lag, not a refusal."""
    err = api.CircleCiNotFound(404, 'https://circleci.com/api/v2/pipeline/p-1/workflow',
                               '{"message":"Pipeline run not found"}')
    err.pipeline = {'id': 'p-1', 'number': _PIPE, 'state': 'running',
                    'vcs': {'branch': 'v3.1.72', 'revision': _SHA}}
    return err


def _seq(items: list):
    """A `circleci_api_latest_jobs` stand-in by an answer queue; an exception is raised."""
    def fake(slug, branch):
        item = items.pop(0) if len(items) > 1 else items[0]
        if isinstance(item, BaseException):
            raise item
        return item
    return fake
