"""Tests of `circleci_api_pipeline` — offline: `circleci_api_get` is replaced, HTTP is untouched.

The value of the pipeline search lies in two traps, and we check them: a tag
pipeline is not served by the `branch=` filter (its branch is empty and the name
is in `vcs.tag`), and the branch filter cannot be trusted — we compare on the
spot. The chain `circleci_api_latest_jobs` belongs here too; it searches with the
very same search.
"""
import io
import urllib.error

import pytest

import clacoto_tools.circleci_.circleci_api as api

_SLUG = 'gh/AcmeCorp/app'
_PIPE_URL = f'project/{_SLUG}/pipeline'
_TAG_PIPE = {'id': 'pipe-687', 'number': 687, 'state': 'executed',
             'vcs': {'tag': 'v3.1.72', 'revision': 'a' * 40}}
_MASTER_PIPE = {'id': 'pipe-686', 'number': 686, 'state': 'executed',
                'vcs': {'branch': 'master', 'revision': 'b' * 40}}


def test_pipeline_by_tag_repeats_request_without_filter(monkeypatch):
    """With the tag filter the API served foreign pipelines — a second pass without the filter."""
    got = _Get(**{_PIPE_URL: [{'items': [_MASTER_PIPE]}, {'items': [_TAG_PIPE]}]})
    monkeypatch.setattr(api, 'circleci_api_get', got)

    found = api.circleci_api_pipeline(_SLUG, branch='v3.1.72')

    assert found['id'] == 'pipe-687'
    assert got.branches() == ['v3.1.72', '']


def test_pipeline_by_branch_checked_on_place(monkeypatch):
    """The filter lied and brought a foreign branch first — the named one is taken."""
    got = _Get(**{_PIPE_URL: [{'items': [_TAG_PIPE, _MASTER_PIPE]}]})
    monkeypatch.setattr(api, 'circleci_api_get', got)

    found = api.circleci_api_pipeline(_SLUG, branch='master')

    assert found['id'] == 'pipe-686'
    assert got.branches() == ['master']  # no second pass needed: the match was found in the first


def test_pipeline_by_number_walks_pages(monkeypatch):
    """By number — pages are walked via `next_page_token` until the number turns up."""
    got = _Get(**{_PIPE_URL: [{'items': [_MASTER_PIPE], 'next_page_token': 'p2'},
                              {'items': [_TAG_PIPE]}]})
    monkeypatch.setattr(api, 'circleci_api_get', got)

    found = api.circleci_api_pipeline(_SLUG, number=687)

    assert found['id'] == 'pipe-687'
    assert [c.get('page-token') for c in got.calls] == ['', 'p2']


def test_pipeline_number_as_string_from_cli(monkeypatch):
    """A number as a string (from the CLI) — the same search, not a type miss."""
    monkeypatch.setattr(api, 'circleci_api_get', _Get(**{_PIPE_URL: [{'items': [_TAG_PIPE]}]}))

    assert api.circleci_api_pipeline(_SLUG, number='687')['id'] == 'pipe-687'


def test_pipeline_unknown_returns_empty_without_raising(monkeypatch):
    monkeypatch.setattr(api, 'circleci_api_get',
                        _Get(**{_PIPE_URL: [{'items': [_MASTER_PIPE]}]}))

    assert api.circleci_api_pipeline(_SLUG, branch='v9.9.9') == {}
    assert api.circleci_api_pipeline(_SLUG, number=12345) == {}


def test_latest_jobs_walks_chain_of_tag_pipeline(monkeypatch):
    """The chain behind a tag pipeline: workflows → jobs — with the same search as the card."""
    got = _Get(**{
        _PIPE_URL: [{'items': [_MASTER_PIPE]}, {'items': [_TAG_PIPE]}],
        'pipeline/pipe-687/workflow': [{'items': [{'id': 'wf-1', 'name': 'build-n-deploy',
                                                  'status': 'success'}]}],
        'workflow/wf-1/job': [{'items': [{'id': 'job-1', 'name': 'deploy-prod',
                                          'status': 'success', 'job_number': 4}]}],
    })
    monkeypatch.setattr(api, 'circleci_api_get', got)

    out = api.circleci_api_latest_jobs(_SLUG, branch='v3.1.72')

    assert out['number'] == 687 and out['revision'] == 'a' * 40
    assert out['workflows']['build-n-deploy']['jobs']['deploy-prod']['job_number'] == 4


def test_latest_jobs_counts_the_rerun_not_the_failed_first_run(monkeypatch):
    """A rerun workflow shares its name with the failed first run: the newest row counts."""
    old = {'id': 'wf-old', 'name': 'setup', 'status': 'failed',
           'created_at': '2026-12-31T08:31:06.113Z'}
    new = {'id': 'wf-new', 'name': 'setup', 'status': 'success',
           'created_at': '2026-12-31T08:33:39.038Z'}
    asked = []
    monkeypatch.setattr(api, 'circleci_api_pipeline', lambda *a, **k: _TAG_PIPE)
    monkeypatch.setattr(api, 'circleci_api_jobs', lambda wid: asked.append(wid) or [])
    for rows in ([new, old], [old, new]):
        monkeypatch.setattr(api, 'circleci_api_workflows', lambda pid, rows=rows: rows)
        out = api.circleci_api_latest_jobs(_SLUG, branch='v3.1.72')
        assert out['workflows'] == {'setup': {'status': 'success', 'jobs': {}}}
    assert asked == ['wf-new', 'wf-new']


def test_latest_jobs_empty_branch_returns_empty(monkeypatch):
    monkeypatch.setattr(api, 'circleci_api_get', _Get(**{_PIPE_URL: []}))

    assert api.circleci_api_latest_jobs(_SLUG, branch='nov') == {}


def test_latest_jobs_marks_workflow_404_with_pipeline_card(monkeypatch):
    """404 on workflows comes with the pipeline card on the exception — the card tells
    the waiters: the pipeline exists, workflows are not readable yet (lag)."""
    def fake_get(path, params=None, **over):
        if path.endswith('/workflow'):
            raise api.CircleCiNotFound(404, f'https://circleci.com/api/v2/{path}',
                                       '{"message":"Pipeline run not found"}')
        return {'items': [_MASTER_PIPE]}

    monkeypatch.setattr(api, 'circleci_api_get', fake_get)

    with pytest.raises(api.CircleCiNotFound) as bad:
        api.circleci_api_latest_jobs(_SLUG, branch='master')

    assert bad.value.pipeline['id'] == 'pipe-686'


def test_latest_jobs_marks_jobs_404_with_pipeline_card(monkeypatch):
    """404 with `workflow/<uuid>/job` — the same story: the exception carries the card
    too, otherwise a waiter would take the lag for a foreign-endpoint refusal and raise a traceback."""
    def fake_get(path, params=None, **over):
        if path.endswith('/job'):
            raise api.CircleCiNotFound(404, f'https://circleci.com/api/v2/{path}',
                                       '{"message":"Pipeline run not found"}')
        if path.endswith('/workflow'):
            return {'items': [{'id': 'wf-1', 'name': 'build', 'status': 'running'}]}
        return {'items': [_MASTER_PIPE]}

    monkeypatch.setattr(api, 'circleci_api_get', fake_get)

    with pytest.raises(api.CircleCiNotFound) as bad:
        api.circleci_api_latest_jobs(_SLUG, branch='master')

    assert bad.value.pipeline['id'] == 'pipe-686'


def test_get_404_raises_not_found_which_stays_runtime_error(monkeypatch):
    """404 is distinguishable by code and url (the workflow race), yet for old `except RuntimeError` it is the same RuntimeError."""
    def fake_open(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 404, 'Not Found', {},
                                     io.BytesIO(b'{"message":"Pipeline run not found"}'))

    monkeypatch.setattr(api.urllib.request, 'urlopen', fake_open)
    monkeypatch.setattr(api, 'circleci_api_token', lambda: 'tok')

    with pytest.raises(api.CircleCiNotFound) as bad:
        api.circleci_api_get('pipeline/p-1/workflow')

    assert isinstance(bad.value, RuntimeError)
    assert bad.value.code == 404 and bad.value.url.endswith('/pipeline/p-1/workflow')
    assert 'Pipeline run not found' in str(bad.value)


def test_get_500_raises_plain_circleci_error(monkeypatch):
    def fake_open(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 500, 'Server Error', {},
                                     io.BytesIO(b'boom'))

    monkeypatch.setattr(api.urllib.request, 'urlopen', fake_open)
    monkeypatch.setattr(api, 'circleci_api_token', lambda: 'tok')

    with pytest.raises(api.CircleCiError) as bad:
        api.circleci_api_get('pipelines')
    assert not isinstance(bad.value, api.CircleCiNotFound)


def test_cli_underscore_variant_of_command_is_accepted(monkeypatch, capsys):
    """`job_log` instead of `job-log` — accepted as the `_`≡`-` variant, the same job."""
    monkeypatch.setattr(api, 'circleci_api_slug', lambda path=None: 'gh/o/r')
    seen = {}

    def _log(slug, job, step='', all_steps=False):
        seen.update(slug=slug, job=job)
        return 'step output'

    monkeypatch.setattr(api, 'circleci_api_job_log', _log)

    api._cli(['job_log', '--job', '3'])

    assert seen == {'slug': 'gh/o/r', 'job': 3}
    out_err = capsys.readouterr()
    assert 'step output' in out_err.out and 'job_log → job-log' in out_err.err


def test_cli_wrong_command_says_did_you_mean(capsys):
    """`job_logs` — the usual refusal (code 2) plus `did you mean: job-log`."""
    with pytest.raises(SystemExit) as gone:
        api._cli(['job_logs'])

    assert gone.value.code == 2
    err = capsys.readouterr().err
    assert 'invalid choice' in err and 'did you mean: job-log' in err


class _Get:
    """`circleci_api_get` from an answer queue by path: calls are logged, past the end — empty."""

    def __init__(self, **responses):
        self.responses = {path: list(items) for path, items in responses.items()}
        self.calls = []

    def __call__(self, path, params=None, **over):
        self.calls.append({**(params or {}), '_path': path})
        queue = self.responses.get(path, [])
        return queue.pop(0) if queue else {'items': []}

    def branches(self) -> list:
        """Which `branch` values went into pipeline-list requests — in order."""
        return [c.get('branch') for c in self.calls if c['_path'] == _PIPE_URL]
