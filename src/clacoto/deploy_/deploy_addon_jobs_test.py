"""Release add-on jobs: real API registration, updates, removals, hand jobs and visible failures.

Search: add-on jobs release tests, declared jobs through API, job failure visible on release,
another add-on token never used.
"""
import http.client
import json
import socket
import threading
from pathlib import Path

import pytest

from clacoto.api_.api_server import api_server_open
from clacoto.deploy_ import deploy_addon_jobs as jobs
from clacoto.job_.job_runner import job_runner_apply_result
from clacoto.job_.job_store import (job_store_subject, job_store_trouble_is_open,
                                    job_store_update)
from clacoto.token_.token_filter import TOKEN_FILTER_RATE
from clacoto.token_.token_issue import token_issue_addon_issue, token_issue_addon_path


@pytest.fixture
def api(tmp_path, monkeypatch):
    """A real API server on a system-assigned free port, with a temporary HOME."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    TOKEN_FILTER_RATE.clear()
    journal = tmp_path / 'journal' / 'events.jsonl'
    server = api_server_open(0, journal_path=str(journal))
    port = int(server.server_address[1])
    monkeypatch.setenv('CLACOTO_API_PORT', str(port))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                              daemon=True)
    thread.start()
    yield {'port': port, 'journal': journal, 'tmp': tmp_path}
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_register_update_remove_declared_and_keep_hand_made(api, tmp_path):
    """A record registers, a changed schedule updates, undeclared release jobs go, hand jobs stay."""
    port, home = api['port'], api['tmp']
    owner = 'addon-a'
    state_home = home / 'state'
    token = _owner(state_home, owner)
    runtime = _runtime(tmp_path)
    record = _record('nightly', schedule='every 5 min')
    answer = jobs.deploy_addon_jobs_apply(
        {owner: [record]}, data_dir=str(runtime), state_home=str(state_home),
        api_port=port, health_wait=0)
    assert answer['ok'], answer
    rows = _jobs(port, token)
    assert [row['name'] for row in rows] == ['nightly']
    assert rows[0]['declared'] is True
    assert rows[0]['command'] == [
        str(runtime / 'venvs' / 'current' / 'bin' / 'nightly-check'), '--all']
    assert rows[0]['schedule'] == 'every 5 min'
    # A hand-made job under the same token is not declared and is never removed by the release.
    script = str(runtime / 'venvs' / 'current' / 'bin' / 'nightly-check')
    status, made = _request(port, 'POST', '/api/jobs', {
        'name': 'hand', 'title': 'Hand job', 'command': [script],
        'schedule': 'every 5 min', 'timeout': 10}, token)
    assert status == 201 and made['job']['declared'] is False
    # The changed schedule updates the same job, and a job the add-on dropped is deleted.
    record = _record('nightly', schedule='every 10 min')
    answer = jobs.deploy_addon_jobs_apply(
        {owner: [record]}, data_dir=str(runtime), state_home=str(state_home),
        api_port=port, health_wait=0)
    assert answer['ok'], answer
    rows = {row['name']: row for row in _jobs(port, token)}
    assert set(rows) == {'nightly', 'hand'}
    assert rows['nightly']['schedule'] == 'every 10 min'
    assert rows['nightly']['declared'] is True and rows['hand']['declared'] is False
    # Removing the last declared record still lists the owner's jobs, so the release job goes.
    answer = jobs.deploy_addon_jobs_apply(
        {owner: []}, data_dir=str(runtime), state_home=str(state_home),
        api_port=port, health_wait=0)
    assert answer['ok'], answer
    rows = {row['name']: row for row in _jobs(port, token)}
    assert set(rows) == {'hand'}
    assert answer['removed'] == [f'{owner}/nightly']


def test_refused_registration_remembers_trouble_until_the_job_runs_again(tmp_path, monkeypatch):
    """A refused registration opens the job's subject; the first good run closes it once."""
    from clacoto.clacoto.clacoto_journal import clacoto_journal_load
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    state_home = home / '.local' / 'state'
    notes = []

    def note(*args, **kwargs):
        notes.append((args, kwargs))
        return {'ok': True, 'error': ''}

    monkeypatch.setattr(jobs, 'event_note', note)
    jobs.deploy_addon_jobs_failure(
        'acme-addon', 'nightly', 'POST /api/jobs refused: service starting',
        state_home=str(state_home))
    assert len(notes) == 1
    assert notes[0][0][:2] == ('Jobs', 'bad')
    assert notes[0][1]['subject'] == job_store_subject('acme-addon', 'nightly')
    assert job_store_trouble_is_open('acme-addon', 'nightly')

    def add_job(records):
        records.setdefault('acme-addon', {})['nightly'] = {
            'title': 'Nightly check', 'command': ['/bin/true'], 'schedule': '',
            'timeout': 60, 'created': 1.0, 'updated': 1.0, 'next_due': None, 'runs': [],
            'failing': False, 'last_failure': '', 'last_start': None, 'last_status': '',
            'owner': 'acme-addon', 'name': 'nightly', 'declared': True}
        return True, True

    job_store_update(add_job)
    journal = tmp_path / 'events.jsonl'
    good = {'start': 200.0, 'seconds': 0.1, 'status': 'ok', 'summary': 'fine'}
    result = job_runner_apply_result('acme-addon', 'nightly', good,
                                     journal_path=str(journal), now=200.0)
    assert result['recovered'] and result['event_ids']
    rows = clacoto_journal_load(str(journal), kind='event.note')
    assert len(rows) == 1
    close = rows[0]['payload']
    assert close['subject'] == job_store_subject('acme-addon', 'nightly')
    assert close['closes'] is True
    assert close['level'] == 'info' and 'works again' in close['title']
    assert job_store_trouble_is_open('acme-addon', 'nightly') is False
    # A later good run has nothing open, so no second closing event appears.
    again = job_runner_apply_result('acme-addon', 'nightly',
                                    dict(good, start=201.0),
                                    journal_path=str(journal), now=201.0)
    assert again['event_ids'] == [] and not again['recovered']
    assert len(clacoto_journal_load(str(journal), kind='event.note')) == 1


def test_no_api_service_is_visible_in_output_and_one_bad_event_and_never_raises(
        tmp_path, monkeypatch, capsys):
    """No service answer prints one line and writes one bad event naming add-on, job and reason."""
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    state_home = home / 'state'
    _owner(state_home, 'addon-a')
    runtime = _runtime(tmp_path)
    dead = _dead_port()
    notes = []

    def note(*args, **kwargs):
        notes.append((args, kwargs))
        return {'ok': True, 'error': ''}

    monkeypatch.setattr(jobs, 'event_note', note)
    monkeypatch.setattr(jobs, 'deploy_addon_jobs_discover',
                        lambda *args, **kwargs: {'ok': True, 'error': '', 'errors': [],
                                                 'owners': {'addon-a': [
                                                     _record('nightly')]}})
    answer = jobs.deploy_addon_jobs_sync(
        str(tmp_path / 'runtime' / 'venvs' / 'current' / 'bin' / 'python'),
        data_dir=str(runtime), state_home=str(state_home), api_port=dead, health_wait=0)
    assert answer['ok'] is False
    assert answer['failed'][0]['addon'] == 'addon-a'
    assert answer['failed'][0]['job'] == 'nightly'
    assert '/health' in answer['failed'][0]['reason']
    assert len(notes) == 1
    args, kwargs = notes[0]
    assert args[:2] == ('Jobs', 'bad')
    assert 'addon-a' in args[2] and 'nightly' in args[2] and '/health' in args[2]
    assert 'addon-a' in kwargs['detail'] and 'nightly' in kwargs['detail']
    out = capsys.readouterr().out
    assert 'addon-a' in out and 'nightly' in out and '/health' in out


def test_another_addons_token_is_never_used_when_an_owner_token_is_missing(api, tmp_path):
    """Without addon-a's own token file its job is reported, never posted with addon-b's token."""
    port, home = api['port'], api['tmp']
    state_home = home / 'state'
    token_a = _owner(state_home, 'addon-a')
    token_b = _owner(state_home, 'addon-b')
    runtime = _runtime(tmp_path)
    # addon-b has its own hand-made job; it must remain exactly as it was.
    script = str(runtime / 'venvs' / 'current' / 'bin' / 'nightly-check')
    status, _made = _request(port, 'POST', '/api/jobs', {
        'name': 'b-hand', 'title': 'B hand', 'command': [script],
        'schedule': '', 'timeout': 10}, token_b)
    assert status == 201
    before_b = _jobs(port, token_b)
    token_a_file = token_issue_addon_path('addon-a', str(state_home))
    token_a_file.unlink()
    answer = jobs.deploy_addon_jobs_apply(
        {'addon-a': [_record('nightly')]}, data_dir=str(runtime),
        state_home=str(state_home), api_port=port, health_wait=0)
    assert answer['ok'] is False
    assert answer['failed'][0]['addon'] == 'addon-a'
    assert 'token file' in answer['failed'][0]['reason']
    assert _jobs(port, token_a) == []
    assert _jobs(port, token_b) == before_b


def test_discover_runs_the_environment_and_parses_owners(tmp_path):
    """Discovery is one child of the given interpreter and reads its JSON answer."""
    fake = tmp_path / 'bin' / 'python'
    fake.parent.mkdir(parents=True)
    fake.write_text('#!/bin/sh\nprintf \'%s\\n\' \'{"owners": {"addon-a": '
                    '[{"name": "nightly", "title": "Nightly", "command": "nightly-check", '
                    '"args": ["--all"], "schedule": "", "timeout": 60}]}, "errors": []}\'\n',
                    encoding='utf-8')
    fake.chmod(0o755)
    answer = jobs.deploy_addon_jobs_discover(str(fake), timeout=5)
    assert answer['ok'], answer
    assert answer['owners']['addon-a'][0]['command'] == 'nightly-check'
    assert answer['owners']['addon-a'][0]['args'] == ['--all']


def test_restart_helper_keeps_a_job_failure_soft_and_visible(tmp_path, monkeypatch):
    """A broken jobs step is reported and does not raise into the release restart step."""
    from clacoto.pipeline_ import pipeline_step_restart as restart

    class Run:
        data_dir = str(tmp_path)
        log = None
        addon_tokens = {'ok': True}

    notes = []
    def broken(*args, **kwargs):
        raise RuntimeError('job step boom')
    def report(*args, **kwargs):
        notes.append((args, kwargs))
        return {'addon': args[0], 'job': args[1], 'reason': args[2]}

    monkeypatch.setattr(restart, 'deploy_addon_jobs_sync', broken)
    monkeypatch.setattr(restart, 'deploy_addon_jobs_failure', report)
    answer = restart._ship_addon_jobs_sync(Run())
    assert answer['ok'] is False and 'job step boom' in answer['error']
    assert notes and notes[0][0][0] == '<environment>'


def _owner(state_home, name):
    answer = token_issue_addon_issue(name, state_home=str(state_home))
    assert answer.get('ok'), answer
    return token_issue_addon_path(name, str(state_home)).read_text(encoding='utf-8').strip()


def _runtime(tmp_path):
    runtime = tmp_path / 'runtime'
    stamp = runtime / 'venvs' / 'v1'
    script = stamp / 'bin' / 'nightly-check'
    script.parent.mkdir(parents=True)
    script.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    script.chmod(0o755)
    current = runtime / 'venvs' / 'current'
    if not current.is_symlink():
        current.symlink_to(stamp.name, target_is_directory=True)
    return runtime


def _record(name='nightly', schedule=''):
    return {'name': name, 'title': 'Nightly check', 'command': 'nightly-check',
            'args': ['--all'], 'schedule': schedule, 'timeout': 60}


def _dead_port():
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _request(port, method, path, body=None, token=''):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        conn.request(method, path,
                     body=json.dumps(body) if body is not None else None, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        return response.status, json.loads(raw.decode('utf-8')) if raw else None
    finally:
        conn.close()


def _jobs(port, token):
    status, data = _request(port, 'GET', '/api/jobs', token=token)
    assert status == 200, data
    return data['jobs']
