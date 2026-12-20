"""Tests of `sentry_api` — offline: the transport is replaced, HTTP is untouched.

We check what looks like breakage in the live API but is a trap: the organization
region (in a foreign region the list is empty), repeating `field=` in Discover,
the 403 of a read-only token on resolve, an empty issue search by short id.
"""
import io

import urllib.error

import pytest

import clacoto_tools.sentry_.sentry_api as api

_ORG = 'acme-corp'
_REGION = 'https://us.sentry.io/api/0'
_REGIONS_BODY = [{'slug': _ORG, 'id': '1', 'links': {'regionUrl': 'https://us.sentry.io'}}]


def test_region_resolved_from_links_and_cached_per_process(monkeypatch):
    """The region comes from `links.regionUrl` and is asked once per process: in a
    foreign region the organization is not visible, which reads like a token refusal."""
    req = _Req(**{'organizations/': [_REGIONS_BODY]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    assert api.sentry_api_region(_ORG) == _REGION
    assert api.sentry_api_region(_ORG) == _REGION
    assert len(req.calls) == 1


def test_region_without_region_url_falls_back_to_default_base(monkeypatch):
    """Single-region installs have an empty `regionUrl` — the base address stays."""
    body = [{'slug': _ORG, 'links': {'regionUrl': None}}]
    monkeypatch.setattr(api, 'sentry_api_request', _Req(**{'organizations/': [body]}))

    assert api.sentry_api_region(_ORG) == api.BASE


def test_region_unknown_org_raises_with_hint(monkeypatch):
    """The organization is not among the visible ones — the refusal names it, not emptiness."""
    monkeypatch.setattr(api, 'sentry_api_request', _Req(**{'organizations/': [[]]}))

    with pytest.raises(RuntimeError, match='not visible'):
        api.sentry_api_region('ghost-org')


def test_projects_goes_to_region_base(monkeypatch):
    """An org-scoped call without `base` resolves the region itself and uses its address."""
    req = _Req(**{'organizations/': [_REGIONS_BODY],
                  'organizations/acme-corp/projects/': [[{'slug': 'api', 'id': 5}]]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    assert api.sentry_api_projects(_ORG) == [{'slug': 'api', 'id': 5}]
    assert req.one('organizations/acme-corp/projects/')['base'] == _REGION


def test_request_sends_bearer_and_repeated_field_params(monkeypatch):
    """Only a list of pairs carries repeating `field=`: a dict cannot."""
    seen = _fake_open(monkeypatch, result=b'{"data": []}')
    monkeypatch.setattr(api, 'sentry_api_token', lambda env_var='': 'tok')

    api.sentry_api_request('GET', 'organizations/acme-corp/events/',
                           [('field', 'release'), ('field', 'issue'), ('field', 'count()')])

    assert seen['auth'] == 'Bearer tok'
    assert seen['url'].endswith('field=release&field=issue&field=count%28%29')


def test_request_drops_empty_params_and_keeps_zero_like(monkeypatch):
    """Empty dict-param values are dropped, `-1` (all projects) stays."""
    seen = _fake_open(monkeypatch, result=b'{}')
    monkeypatch.setattr(api, 'sentry_api_token', lambda env_var='': 'tok')

    api.sentry_api_request('GET', 'x/', {'query': 'a:b', 'cursor': '', 'project': -1})

    assert 'query=a%3Ab' in seen['url'] and 'project=-1' in seen['url'] and 'cursor' not in seen['url']


def test_request_empty_body_returns_empty_dict(monkeypatch):
    """PUT without a body (a 204-like answer) — an empty dict, not json.loads('')."""
    _fake_open(monkeypatch, result=b'')
    monkeypatch.setattr(api, 'sentry_api_token', lambda env_var='': 'tok')

    assert api.sentry_api_request('PUT', 'x/') == {}


def test_request_403_raises_forbidden_explaining_scope(monkeypatch):
    """A read-only token on a write gives 403 "You do not have permission…" — under
    that text it is almost always the scope, and the message must name event:write."""
    _fake_open(monkeypatch, error=(403, b'{"detail":"You do not have permission to perform this action."}'))
    monkeypatch.setattr(api, 'sentry_api_token', lambda env_var='': 'tok')

    with pytest.raises(api.SentryForbidden) as bad:
        api.sentry_api_request('PUT', f'{_REGION}/organizations/{_ORG}/issues/123/',
                               body={'status': 'resolved'})

    assert isinstance(bad.value, RuntimeError) and isinstance(bad.value, api.SentryError)
    assert bad.value.code == 403
    assert 'event:write' in str(bad.value)
    assert 'do not have permission' in bad.value.body


def test_request_404_raises_not_found_stays_runtime_error(monkeypatch):
    """404 — `SentryNotFound`, yet also a RuntimeError descendant: old `except RuntimeError` survive."""
    _fake_open(monkeypatch, error=(404, b'{"detail":"Not found"}'))
    monkeypatch.setattr(api, 'sentry_api_token', lambda env_var='': 'tok')

    with pytest.raises(api.SentryNotFound) as bad:
        api.sentry_api_request('GET', 'organizations/ghost-org/projects/')

    assert isinstance(bad.value, RuntimeError)
    assert bad.value.code == 404 and bad.value.url.endswith('/organizations/ghost-org/projects/')


def test_issue_by_short_id_searches_whole_org(monkeypatch):
    """A short id is searched with `shortIdLookup=1&project=-1` across all projects, not inside one."""
    req = _Req(**{'organizations/': [_REGIONS_BODY],
                  'organizations/acme-corp/issues/': [
                      [{'id': '123', 'shortId': 'APP-1', 'title': 'boom'}]]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    card = api.sentry_api_issue(_ORG, 'APP-1')

    assert card['id'] == '123'
    assert req.one('organizations/acme-corp/issues/')['params'] == {
        'query': 'APP-1', 'shortIdLookup': 1, 'project': -1}


def test_issue_not_found_raises_with_short_id(monkeypatch):
    """An empty search list — a RuntimeError naming the id, not an IndexError on an empty list."""
    req = _Req(**{'organizations/': [_REGIONS_BODY],
                  'organizations/acme-corp/issues/': [[]]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    with pytest.raises(RuntimeError, match='APP-9'):
        api.sentry_api_issue(_ORG, 'APP-9')


def test_issues_top_params(monkeypatch):
    """Top means `sort=freq` and `statsPeriod`, not the default Sort=date last seen."""
    req = _Req(**{'organizations/': [_REGIONS_BODY], 'organizations/acme-corp/issues/': [[]]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    api.sentry_api_issues_top(_ORG, project=5, period='72h', limit=10)

    assert req.one('organizations/acme-corp/issues/')['params'] == {
        'query': 'is:unresolved', 'statsPeriod': '72h', 'sort': 'freq',
        'limit': 10, 'project': 5}


def test_issue_tags_maps_top_values_and_filters_keys(monkeypatch):
    payload = [{'key': 'release', 'topValues': [{'value': 'v1.2', 'count': '9'},
                                                {'value': 'v1.1', 'count': 2}]},
               {'key': 'browser', 'topValues': [{'value': 'Chrome', 'count': 4}]}]
    req = _Req(**{'organizations/': [_REGIONS_BODY],
                  'organizations/acme-corp/issues/123/tags/': [payload, payload]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    assert api.sentry_api_issue_tags(_ORG, 123)['release'] == [('v1.2', 9), ('v1.1', 2)]
    assert list(api.sentry_api_issue_tags(_ORG, 123, keys=('browser',))) == ['browser']


def test_issue_latest_picks_exception_frames_and_tags(monkeypatch):
    event = {'title': 'ZeroDivisionError: division by zero',
             'tags': [{'key': 'release', 'value': 'v1.2'},
                      {'key': 'environment', 'value': 'prod'}],
             'entries': [{'type': 'exception', 'data': {'values': [{
                 'type': 'ZeroDivisionError', 'value': 'division by zero',
                 'stacktrace': {'frames': [{'filename': f'f{i}.py', 'lineNo': i,
                                            'function': 'run'} for i in range(15)]}}]}}]}
    req = _Req(**{'organizations/': [_REGIONS_BODY],
                  'organizations/acme-corp/issues/123/events/latest/': [event]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    last = api.sentry_api_issue_latest(_ORG, 123)

    assert last['tags'] == {'release': 'v1.2', 'environment': 'prod'}
    assert last['message'] == '' and last['title'].startswith('ZeroDivision')
    frames = last['exception'][0]['frames']
    assert len(frames) == 12 and frames[0] == ('f3.py', 3, 'run') and frames[-1] == ('f14.py', 14, 'run')


def test_event_counts_maps_count_parens_and_repeats_fields(monkeypatch):
    """Discover: `field=` goes out as a list of pairs, the answer's `count()` becomes the `count` key."""
    req = _Req(**{'organizations/': [_REGIONS_BODY], 'organizations/acme-corp/events/': [
        {'data': [{'release': 'v1.2', 'issue': 'APP-1', 'issue.id': 7, 'count()': 42},
                  {'release': 'v1.1', 'issue': 'APP-2', 'issue.id': 8, 'count()': 3}]}]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    rows = api.sentry_api_event_counts(_ORG, 5, '2026-12-01T00:00:00', '2026-12-08T00:00:00')

    assert rows == [{'release': 'v1.2', 'issue': 'APP-1', 'count': 42},
                    {'release': 'v1.1', 'issue': 'APP-2', 'count': 3}]
    sent = req.one('organizations/acme-corp/events/')['params']
    assert ('field', 'count()') in sent and ('field', 'issue') in sent
    assert ('project', 5) in sent and ('end', '2026-12-08T00:00:00') in sent
    assert req.one('organizations/acme-corp/events/')['base'] == _REGION


def test_event_counts_empty_window_returns_empty_list(monkeypatch):
    req = _Req(**{'organizations/': [_REGIONS_BODY], 'organizations/acme-corp/events/': [{'data': []}]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    assert api.sentry_api_event_counts(_ORG, 5, '2026-12-01T00:00:00', '2026-12-01T01:00:00') == []


def test_resolve_body_without_and_with_in_release(monkeypatch):
    req = _Req(**{'organizations/': [_REGIONS_BODY]})
    monkeypatch.setattr(api, 'sentry_api_request', req)

    api.sentry_api_issue_resolve(_ORG, 123)
    api.sentry_api_issue_resolve(_ORG, 123, in_release='v1.2')

    calls = [c for c in req.calls if c['path'] == 'organizations/acme-corp/issues/123/']
    assert [c['method'] for c in calls] == ['PUT', 'PUT']
    assert calls[0]['body'] == {'status': 'resolved'}
    assert calls[1]['body'] == {'status': 'resolved', 'statusDetails': {'inRelease': 'v1.2'}}


def test_format_issues_one_line_per_issue():
    rows = [{'count': '1204', 'userCount': 7, 'firstSeen': '2026-12-08T09:15:00Z',
             'lastSeen': '2026-12-10T23:59:59Z', 'shortId': 'APP-1',
             'culprit': 'app/views/pay in charge', 'title': 'ZeroDivisionError: division by zero',
             'project': {'slug': 'api'}},
            {'count': '3', 'shortId': 'APP-2', 'title': 'x' * 120, 'project': 'web'}]
    lines = api.sentry_api_format_issues(rows).splitlines()

    assert len(lines) == 2
    assert '1204' in lines[0] and '7' in lines[0]
    assert '2026-12-08T09:15' in lines[0] and '2026-12-10T23:59' in lines[0]
    assert '00Z' not in lines[0]  # seconds are cut off (firstSeen[:16])
    assert 'api APP-1 | app/views/pay in charge | ZeroDivisionError: division by zero' in lines[0]
    assert lines[1].endswith('x' * 110) and 'x' * 111 not in lines[1]


def test_token_env_var_file_then_error(tmp_path, monkeypatch):
    monkeypatch.setenv('SENTRY_API_TOKEN', '  tok  ')
    assert api.sentry_api_token() == 'tok'
    monkeypatch.delenv('SENTRY_API_TOKEN')
    monkeypatch.setenv('OTHER_TOKEN', 'from-var')
    assert api.sentry_api_token('OTHER_TOKEN') == 'from-var'
    monkeypatch.delenv('OTHER_TOKEN')
    monkeypatch.setenv('HOME', str(tmp_path))  # expanduser reads HOME
    (tmp_path / '.config').mkdir()
    (tmp_path / '.config' / 'sentry_token').write_text('from-file\n')
    assert api.sentry_api_token() == 'from-file'
    (tmp_path / '.config' / 'sentry_token').unlink()
    with pytest.raises(RuntimeError, match='SENTRY_API_TOKEN'):
        api.sentry_api_token()


def test_cli_top_prints_formatted_rows(monkeypatch, capsys):
    seen = {}
    monkeypatch.setattr(api, 'sentry_api_token', lambda env_var='': 'tok')
    monkeypatch.setattr(api, 'sentry_api_region', lambda org, token=None: _REGION)

    def top(org, project=-1, period='24h', query='is:unresolved', limit=15,
            token=None, base=None):
        seen.update(org=org, project=project, period=period, limit=limit, base=base)
        return [{'count': '1', 'userCount': 0, 'shortId': 'APP-1'}]

    monkeypatch.setattr(api, 'sentry_api_issues_top', top)

    api._cli(['top', '--org', _ORG, '--project', '5', '--period', '72h'])

    assert seen == {'org': _ORG, 'project': 5, 'period': '72h', 'limit': 15, 'base': _REGION}
    assert 'APP-1' in capsys.readouterr().out


def test_cli_without_org_refuses(monkeypatch, capsys):
    monkeypatch.setattr(api, 'sentry_api_token', lambda env_var='': 'tok')

    with pytest.raises(SystemExit):
        api._cli(['top'])

    assert '--org' in capsys.readouterr().err


# ── implementation details ──

@pytest.fixture(autouse=True)
def _fresh_process():
    """The region cache is per process; we zero it between tests or they infect each other."""
    saved = dict(api._ORG_REGIONS)
    api._ORG_REGIONS.clear()
    yield
    api._ORG_REGIONS.clear()
    api._ORG_REGIONS.update(saved)


class _Req:
    """`sentry_api_request` from an answer queue by path; the calls are logged in order."""

    def __init__(self, **responses):
        self.responses = {path: list(items) for path, items in responses.items()}
        self.calls = []

    def __call__(self, method, path, params=None, body=None, token=None, base=None, **over):
        self.calls.append({'method': method, 'path': path, 'params': params,
                           'body': body, 'base': base})
        queue = self.responses.get(path, [])
        return queue.pop(0) if queue else []

    def one(self, path: str, nth: int = 0) -> dict:
        return [c for c in self.calls if c['path'] == path][nth]


def _fake_open(monkeypatch, result: bytes = b'{}', error: tuple = ()):
    """Transport at the `urlopen` level: requests are logged to `seen`; `error=(code, body)` — an HTTPError for every request."""
    seen = {}

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_open(req, timeout=0):
        seen.update(url=req.full_url, auth=req.get_header('Authorization'), body=req.data)
        if error:
            raise urllib.error.HTTPError(req.full_url, error[0], 'Err', {}, io.BytesIO(error[1]))
        return _Resp(result)

    monkeypatch.setattr(api.urllib.request, 'urlopen', fake_open)
    return seen
