"""Jobs through the protected API: register, list, update, delete, run, ownership and events.

Search: jobs API tests, POST api jobs, run job through API, job events, job failure once,
job works again, two clients at once jobs, meta jobs runs.
"""
import http.client
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from clacoto.api_.api_server import api_server_open
from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.job_.job_stats import job_stats_collect
from clacoto.token_.token_filter import TOKEN_FILTER_RATE
from clacoto.token_.token_issue import token_issue_add
from clacoto.tool_.tool_stats import tool_stats_model


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    TOKEN_FILTER_RATE.clear()
    journal = tmp_path / 'journal' / 'events.jsonl'
    server = api_server_open(0, journal_path=str(journal))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                              daemon=True)
    thread.start()
    yield {'server': server, 'port': int(server.server_address[1]),
           'journal': journal, 'tmp': tmp_path}
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_registering_a_job_again_keeps_its_next_run_until_the_schedule_changes(tmp_path):
    """A release registers the same jobs again: that must not put their next run off."""
    from types import SimpleNamespace

    from clacoto.api_.api_handlers import api_handlers_jobs_create
    script = tmp_path / 'watch.sh'
    script.write_text('#!/bin/sh\n', encoding='utf-8')
    script.chmod(0o700)
    service = SimpleNamespace(jobs=SimpleNamespace(store_path=str(tmp_path / 'jobs.json')))

    def register(schedule, now):
        body = {'name': 'watch', 'title': 'Watch', 'command': [str(script)], 'timeout': 5}
        status, answer = api_handlers_jobs_create(SimpleNamespace(
            service=service, owner='alice', now=now, json={**body, 'schedule': schedule}))
        assert status in (200, 201), answer
        return answer['job']['next_due']

    first = register('every 1 h', 1000.0)
    assert register('every 1 h', 2000.0) == first == 4600.0
    assert register('every 2 h', 2000.0) == 9200.0


def test_register_list_update_delete_owner_isolation_and_refusals(api):
    """Checks register list update delete owner isolation and refusals."""
    port, tmp = api['port'], api['tmp']
    script = _script(tmp)
    alice = _token(name='alice')
    bob = _token(name='bob')
    events_only = _token(rights='events', name='reader')
    status, data = _request(port, 'POST', '/api/jobs', _job_body(script), alice)
    assert status == 201 and data['created'] and data['job']['title'] == 'Nightly'
    assert alice not in json.dumps(data)
    status, data = _request(port, 'GET', '/api/jobs', token=alice)
    assert status == 200 and [one['name'] for one in data['jobs']] == ['nightly']
    assert data['jobs'][0]['command'] == [script, 'arg']
    status, data = _request(port, 'GET', '/api/jobs', token=bob)
    assert status == 200 and data['jobs'] == []
    # The same job name belongs to another owner without touching Alice's job.
    status, data = _request(port, 'POST', '/api/jobs', _job_body(script), bob)
    assert status == 201 and data['created']
    status, data = _request(port, 'POST', '/api/jobs', {'name': 'nightly', 'title': 'New'},
                            alice)
    assert status == 200 and data['created'] is False
    assert data['job']['title'] == 'New' and data['job']['command'] == [script, 'arg']
    assert data['job']['schedule'] == 'every 5 min'
    for body, needle in (
        (_job_body(script, command=['relative']), 'command'),
        (_job_body(script, timeout=0), 'timeout'),
        (_job_body(script, timeout=3601), 'timeout'),
        (_job_body(script, schedule='weekly 1'), 'schedule'),
        (_job_body(script, extra=1), 'extra'),
        (_job_body(script, name='bad/name'), 'name'),
    ):
        status, data = _request(port, 'POST', '/api/jobs', body, alice)
        assert status == 400 and needle in data['error'], (status, data)
    assert _request(port, 'POST', '/api/jobs', _job_body(script))[0] == 401
    assert _request(port, 'POST', '/api/jobs', _job_body(script), events_only)[0] == 403
    assert _request(port, 'GET', '/api/jobs')[0] == 401
    assert _request(port, 'DELETE', '/api/jobs/nightly', token=alice)[0] == 200
    status, data = _request(port, 'GET', '/api/jobs', token=alice)
    assert status == 200 and data['jobs'] == []
    assert _request(port, 'DELETE', '/api/jobs/nightly', token=alice)[0] == 404
    status, data = _request(port, 'GET', '/api/jobs', token=bob)
    assert status == 200 and len(data['jobs']) == 1


def test_run_job_through_api_emits_events_failure_once_and_works_again(api):
    """Checks run job through api emits events failure once and works again."""
    port, tmp = api['port'], api['tmp']
    script = _script(tmp)
    token = _token(name='alice')
    status, data = _request(port, 'POST', '/api/jobs', _job_body(script), token)
    assert status == 201
    status, data = _request(port, 'POST', '/api/jobs/nightly/run', token=token)
    assert status == 202 and data['ok']
    row = _wait_runs(port, token, 'nightly', 1)
    assert row['runs'][0]['status'] == 'ok'
    assert clacoto_journal_load(str(api['journal']), kind='event.note') == []
    mode = tmp / 'mode'
    # Run the job with its own environment file: the job's clean environment has no custom
    # variable, so the script cannot read JOB_MODE_FILE; use a fixed file beside the script.
    script_path = Path(script)
    script_path.write_text(
        script_path.read_text(encoding='utf-8').replace(
            'os.environ.get("JOB_MODE_FILE", "")', repr(str(mode))),
        encoding='utf-8')
    mode.write_text('fail', encoding='utf-8')
    assert _request(port, 'POST', '/api/jobs/nightly/run', token=token)[0] == 202
    row = _wait_runs(port, token, 'nightly', 2)
    assert row['runs'][-1]['status'] == 'failed'
    rows = clacoto_journal_load(str(api['journal']), kind='event.note')
    assert len(rows) == 1 and rows[0]['payload']['area'] == 'Jobs'
    assert 'failed' in rows[0]['payload']['title']
    assert rows[0]['payload']['source'] == 'alice'
    assert _request(port, 'POST', '/api/jobs/nightly/run', token=token)[0] == 202
    _wait_runs(port, token, 'nightly', 3)
    assert len(clacoto_journal_load(str(api['journal']), kind='event.note')) == 1
    mode.write_text('emit', encoding='utf-8')
    assert _request(port, 'POST', '/api/jobs/nightly/run', token=token)[0] == 202
    row = _wait_runs(port, token, 'nightly', 4)
    assert row['runs'][-1]['status'] == 'ok' and row['runs'][-1]['summary'] == 'emitted'
    rows = clacoto_journal_load(str(api['journal']), kind='event.note')
    assert len(rows) == 3
    titles = [one['payload']['title'] for one in rows]
    assert any('works again' in title for title in titles)
    assert any(title == 'job emitted' for title in titles)
    assert all(one['payload']['source'] == 'alice' for one in rows)
    assert len(row['runs']) == 4
    assert row['last_status'] == 'ok' and row['failing'] is False


def test_two_clients_register_at_once_and_meta_jobs_carries_runs(api):
    """Checks two clients register at once and meta jobs carries runs."""
    port, tmp = api['port'], api['tmp']
    script = _script(tmp)
    alice = _token(name='alice')
    bob = _token(name='bob')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda who: _request(port, 'POST', '/api/jobs', _job_body(script), who),
            [alice, bob]))
    assert [status for status, _ in results] == [201, 201]
    assert _request(port, 'GET', '/api/jobs', token=alice)[1]['jobs'][0]['owner'] == 'alice'
    assert _request(port, 'POST', '/api/jobs/nightly/run', token=alice)[0] == 202
    _wait_runs(port, alice, 'nightly', 1)
    stats = job_stats_collect()
    assert 'alice/nightly' in stats
    assert stats['alice/nightly']['runs'][-1]['status'] == 'ok'
    model = tool_stats_model(
        days=1, root=str(tmp / 'proj'), catalog=[], usage_path=str(tmp / 'u.jsonl'),
        recipes_path=str(tmp / 'r.jsonl'), missing_path=str(tmp / 'm.jsonl'),
        journal_path=str(api['journal']), tokens_cache_path=str(tmp / 't.json'),
        now=time.time())
    assert 'alice/nightly' in model['meta']['jobs']
    assert model['meta']['jobs']['alice/nightly']['runs'][-1]['status'] == 'ok'
    assert [row['name'] for row in model['meta']['tokens']] == ['alice', 'bob']
    assert all(set(row) == {'name', 'rights', 'created', 'last_used'}
               for row in model['meta']['tokens'])


def _request(port, method, path, body=None, token=''):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        conn.request(method, path, body=json.dumps(body) if body is not None else None,
                     headers=headers)
        response = conn.getresponse()
        raw = response.read()
        data = json.loads(raw.decode('utf-8')) if raw else None
        return response.status, data
    finally:
        conn.close()


def _token(rights='events,jobs', name='alice'):
    answer = token_issue_add(name, rights=rights)
    assert answer.get('ok'), answer
    return answer['token']


def _script(tmp_path, name='job.py'):
    path = tmp_path / name
    path.write_text(
        '#!/usr/bin/env python3\n'
        'import json, os, sys\n'
        'mode_file = os.environ.get("JOB_MODE_FILE", "")\n'
        'mode = open(mode_file).read().strip() if mode_file and os.path.exists(mode_file) else "ok"\n'
        'if mode == "fail":\n'
        '    sys.exit(1)\n'
        'if mode == "emit":\n'
        '    print(json.dumps({"status": "ok", "summary": "emitted", "events": [\n'
        '        {"area": "Files", "level": "info", "title": "job emitted", "project": ""}]}))\n'
        'else:\n'
        '    print(json.dumps({"status": "ok", "summary": "good", "events": []}))\n',
        encoding='utf-8')
    path.chmod(0o700)
    return str(path)


def _wait_runs(port, token, name, count, timeout=6.0):
    limit = time.time() + timeout
    while time.time() < limit:
        status, data = _request(port, 'GET', '/api/jobs', token=token)
        assert status == 200
        row = next((one for one in data['jobs'] if one['name'] == name), None)
        if row and len(row['runs']) >= count:
            return row
        time.sleep(0.02)
    raise AssertionError(f'job {name} did not reach {count} runs')


def _job_body(path, **over):
    body = {'name': 'nightly', 'title': 'Nightly', 'command': [path, 'arg'],
            'schedule': 'every 5 min', 'timeout': 10}
    body.update(over)
    return body
