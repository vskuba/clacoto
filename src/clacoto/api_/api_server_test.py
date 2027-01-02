"""Checks for the protected API server: route table, Host, auth, limits, health and concurrency."""
import http.client
import json
import socket
import stat
import threading
import time
from pathlib import Path

import pytest

from clacoto.api_ import api_server
from clacoto.api_.api_routes import api_routes_validate
from clacoto.api_.api_server import (API_BODY_MAX_BYTES, ApiContext, api_server_open,
                                     api_server_host_valid)
from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.token_.token_filter import TOKEN_FILTER_RATE
from clacoto.token_.token_issue import token_issue_add


@pytest.fixture
def api(tmp_path, monkeypatch):
    """A server on a system-assigned port, a temp HOME and a temp journal."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    TOKEN_FILTER_RATE.clear()
    journal = tmp_path / 'journal' / 'events.jsonl'
    server = api_server_open(0, journal_path=str(journal))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                              daemon=True)
    thread.start()
    port = int(server.server_address[1])
    yield {'server': server, 'port': port, 'journal': journal, 'home': tmp_path / 'home'}
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_route_table_requires_a_declared_right_and_refuses_a_row_without_one():
    """A row without a right (or an unknown right) stops the start before a listener exists."""
    api_routes_validate()
    good = {'method': 'POST', 'path': '/api/events', 'right': 'events', 'function': lambda r: (200, {})}
    api_routes_validate([good])
    for bad in ({'method': 'POST', 'path': '/api/x', 'function': lambda r: (200, {})},
                {'method': 'POST', 'path': '/api/x', 'right': '', 'function': lambda r: (200, {})},
                {'method': 'POST', 'path': '/api/x', 'right': 'unknown',
                 'function': lambda r: (200, {})},
                {'method': 'POST', 'path': '/api/x', 'right': 'events'},
                {'method': 'POST', 'path': '/api/x', 'right': 'events', 'function': 3}):
        with pytest.raises(ValueError):
            api_routes_validate([bad])
    with pytest.raises(ValueError):
        api_routes_validate([good, dict(good, method='POST', path='/api/events')])
    with pytest.raises(ValueError):
        api_server_open(0, routes=[{'method': 'GET', 'path': '/api/x',
                                    'function': lambda r: (200, {})}])


def test_health_is_unauthenticated_json_and_never_carries_cors(api):
    """GET /health answers service and version without a token and no CORS header anywhere."""
    status, headers, data = _request(api['port'], 'GET', '/health')
    assert status == 200 and data['service'] == 'clacoto-api' and data['version']
    assert not any(key.lower().startswith('access-control-') for key in headers)
    status, headers, data = _request(api['port'], 'POST', '/api/events',
                                     body=json.dumps(_note()).encode(),
                                     headers=_headers(_token()))
    assert status == 201
    assert not any(key.lower().startswith('access-control-') for key in headers)


def test_host_header_must_name_loopback_with_the_listening_port(api):
    """Only 127.0.0.1:port and localhost:port are accepted; other hosts and ports answer 400."""
    port = api['port']
    token = _token()
    for host in (f'127.0.0.1:{port}', f'localhost:{port}', f'LOCALHOST:{port}'):
        assert api_server_host_valid(host, port) is True
        status, _, data = _request(port, 'POST', '/api/events', body=json.dumps(_note()).encode(),
                                   headers=_headers(token), host=host)
        assert status == 201, data
    for host in (f'evil.example:{port}', f'127.0.0.1:{port + 1}', '127.0.0.1', '', 'localhost',
                 f'127.0.0.1:{port}.evil'):
        assert api_server_host_valid(host, port) is False
        status, _, _ = _request(port, 'GET', '/health', host=host)
        assert status == 400


def test_events_post_needs_token_right_and_writes_one_note_with_id_and_source(api):
    """401 missing/unknown, 403 without the right, 201 writes one event.note with source and id."""
    port = api['port']
    body = json.dumps(_note(id='event-1')).encode()
    missing, _, missing_data = _request(port, 'POST', '/api/events', body=body,
                                        headers=_headers())
    unknown, _, unknown_data = _request(port, 'POST', '/api/events', body=body,
                                        headers=_headers('not-a-token'))
    assert missing == unknown == 401 and missing_data == unknown_data
    assert 'not-a-token' not in json.dumps(unknown_data)
    jobs_only = _token('jobs', 'jobs-api')
    refused, _, _ = _request(port, 'POST', '/api/events', body=body,
                             headers=_headers(jobs_only))
    assert refused == 403
    token = _token('events')
    status, _, data = _request(port, 'POST', '/api/events', body=body, headers=_headers(token))
    assert status == 201 and data == {'ok': True, 'id': 'event-1'}
    rows = clacoto_journal_load(str(api['journal']), kind='event.note')
    assert len(rows) == 1
    payload = rows[0]['payload']
    assert payload['source'] == 'api' and payload['title'] == 'disk almost full'
    assert payload['id'] == 'event-1'
    text = api['journal'].read_text(encoding='utf-8')
    assert token not in text and token not in json.dumps(data)
    # The same id lands once; no dedupe by a second write.
    again, _, _ = _request(port, 'POST', '/api/events', body=body, headers=_headers(token))
    assert again == 201
    assert len(clacoto_journal_load(str(api['journal']), kind='event.note')) == 1


def test_events_post_refuses_bad_fields_json_type_length_method_and_unknown_path(api):
    """400 names a bad field, 415 non-JSON, 413 over 16 KiB, 405 method, 404 unknown path."""
    port = api['port']
    token = _token('events')
    bad, _, data = _request(port, 'POST', '/api/events',
                            body=json.dumps(_note(level='nope')).encode(),
                            headers=_headers(token))
    assert bad == 400 and 'level' in data['error']
    spoof, _, data = _request(port, 'POST', '/api/events',
                              body=json.dumps(_note(source='spoof')).encode(),
                              headers=_headers(token))
    assert spoof == 400 and 'source' in data['error']
    not_json, _, _ = _request(port, 'POST', '/api/events', body=json.dumps(_note()).encode(),
                              headers=_headers(token, 'text/plain'))
    assert not_json == 415
    broken, _, _ = _request(port, 'POST', '/api/events', body=b'not json',
                            headers=_headers(token))
    assert broken == 400
    array, _, _ = _request(port, 'POST', '/api/events', body=b'[]', headers=_headers(token))
    assert array == 400
    huge = b'{"area":"' + b'a' * (API_BODY_MAX_BYTES + 10) + b'"}'
    over, _, _ = _request(port, 'POST', '/api/events', body=huge, headers=_headers(token))
    assert over == 413
    method, _, _ = _request(port, 'GET', '/api/events', headers=_headers(token))
    assert method == 405
    missing, _, _ = _request(port, 'POST', '/api/nope', body=b'{}', headers=_headers(token))
    assert missing == 404


def test_event_post_counts_every_request_with_a_known_token_and_limits_it(api):
    """60 requests with a known token count (also a refused field request); the 61st is 429."""
    port = api['port']
    token = _token('events')
    bad = json.dumps(_note(level='nope')).encode()
    for _index in range(60):
        status, _, _ = _request(port, 'POST', '/api/events', body=bad, headers=_headers(token))
        assert status == 400
    refused, _, data = _request(port, 'POST', '/api/events', body=bad, headers=_headers(token))
    assert refused == 429 and 'error' in data
    # An unknown token has a separate small limit (its 401s become 429 after ten).
    for index in range(10):
        status, _, _ = _request(port, 'POST', '/api/events', body=bad,
                                headers=_headers(f'unknown-{index}'))
        assert status == 401
    limited, _, _ = _request(port, 'POST', '/api/events', body=bad,
                             headers=_headers('unknown-more'))
    assert limited == 429


def test_two_clients_post_at_once_and_both_notes_land(api):
    """Two concurrent clients on separate connections both get 201 and both notes land once."""
    port = api['port']
    token = _token('events')
    results = []

    def post(index):
        status, _, data = _request(port, 'POST', '/api/events',
                                   body=json.dumps(_note(id=f'concurrent-{index}')).encode(),
                                   headers=_headers(token))
        results.append((status, data))

    threads = [threading.Thread(target=post, args=(index,)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert sorted(status for status, _ in results) == [201, 201]
    rows = clacoto_journal_load(str(api['journal']), kind='event.note')
    assert len(rows) == 2 and {row['payload']['id'] for row in rows} == {
        'concurrent-0', 'concurrent-1'}


def test_slow_client_is_closed_at_the_read_time_limit(tmp_path, monkeypatch):
    """A client that sends only part of its headers is closed by the read time limit."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setattr(api_server, 'API_READ_TIME_LIMIT_S', 0.35)
    server = api_server_open(0, journal_path=str(tmp_path / 'events.jsonl'))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                              daemon=True)
    thread.start()
    try:
        port = int(server.server_address[1])
        sock = socket.create_connection(('127.0.0.1', port), timeout=3)
        try:
            sock.sendall(b'GET /health HTTP/1.1\r\nHost: 127.0.0.1:' + str(port).encode())
            sock.settimeout(3)
            data = sock.recv(1024)
        finally:
            sock.close()
        assert data == b''
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_failed_service_part_is_reported_once_and_health_names_it(tmp_path, monkeypatch, capsys):
    """A failed part is named by /health with one stderr line and one bad event per trouble."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    journal = tmp_path / 'journal' / 'events.jsonl'

    class BrokenJobs:
        def start(self):
            raise RuntimeError('jobs will not start')

    server = api_server_open(0, journal_path=str(journal), jobs=BrokenJobs())
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
    thread.start()
    try:
        status, _, data = _request(int(server.server_address[1]), 'GET', '/health')
        assert status == 200 and data['ok'] is False
        assert 'jobs' in data['failed'] and 'jobs' in data['errors']
        lines = [line for line in capsys.readouterr().err.splitlines() if line]
        assert len(lines) == 1 and 'jobs' in lines[0]
        rows = clacoto_journal_load(str(journal), kind='event.note')
        assert len(rows) == 1 and rows[0]['payload']['level'] == 'bad'
        assert 'jobs' in rows[0]['payload']['title']
        context = server.api_context
        context.part_failed('jobs', RuntimeError('still broken'))
        assert not capsys.readouterr().err.strip()
        assert len(clacoto_journal_load(str(journal), kind='event.note')) == 1
        context.part_ok('jobs')
        status, _, data = _request(int(server.server_address[1]), 'GET', '/health')
        assert data['ok'] is True
        context.part_failed('outbox', RuntimeError('outbox broke'))
        status, _, data = _request(int(server.server_address[1]), 'GET', '/health')
        assert data['ok'] is False and data['failed'] == ['outbox']
        assert len(capsys.readouterr().err.splitlines()) == 1
        assert len(clacoto_journal_load(str(journal), kind='event.note')) == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_jobs_loop_failure_is_reported_once_and_clears_after_recovery(tmp_path, monkeypatch, capsys):
    """A raising scheduler loop reports one trouble, /health clears on success, and reports again."""
    from clacoto.job_.job_scheduler import JobScheduler
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    journal = tmp_path / 'journal' / 'events.jsonl'
    scheduler = JobScheduler(poll_s=0.01, store_path=str(tmp_path / 'jobs.json'),
                             journal_path=str(journal), now=lambda: 100.0)
    mode = {'raise': True}

    def tick():
        if mode['raise']:
            raise RuntimeError('tick boom')
        return []

    monkeypatch.setattr(scheduler, 'tick', tick)
    server = api_server_open(0, journal_path=str(journal), jobs=scheduler)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
    thread.start()
    try:
        _wait_part(server.api_context, 'jobs', True)
        _wait_notes(journal, 1)
        time.sleep(0.04)
        assert len([line for line in capsys.readouterr().err.splitlines() if line]) == 1
        assert len(clacoto_journal_load(str(journal), kind='event.note')) == 1
        status, _, data = _request(int(server.server_address[1]), 'GET', '/health')
        assert data['ok'] is False and 'jobs' in data['failed']
        mode['raise'] = False
        _wait_part(server.api_context, 'jobs', False)
        status, _, data = _request(int(server.server_address[1]), 'GET', '/health')
        assert data['ok'] is True
        mode['raise'] = True
        _wait_part(server.api_context, 'jobs', True)
        _wait_notes(journal, 2)
        assert len([line for line in capsys.readouterr().err.splitlines() if line]) == 1
        assert len(clacoto_journal_load(str(journal), kind='event.note')) == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_context_can_be_constructed_without_starting_a_listener():
    """The context validates its table and answers the clock; port 0 does not bind here."""
    context = ApiContext(port=0, now=lambda: 123.0)
    assert context.clock() == 123.0
    context.start()
    context.stop()


def _headers(token='', content_type='application/json'):
    """Bearer and JSON headers for a request; no Host (http.client fills it)."""
    headers = {'Content-Type': content_type}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    return headers


def _request(port, method, path, body=None, headers=None, host=None):
    """One HTTP request on a fresh connection; returns (status, headers, parsed JSON or text)."""
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        if host is not None:
            headers = dict(headers or {})
            headers['Host'] = host
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        raw = response.read()
        try:
            data = json.loads(raw.decode('utf-8')) if raw else None
        except ValueError:
            data = raw.decode('utf-8', 'replace')
        return response.status, dict(response.getheaders()), data
    finally:
        conn.close()


def _token(rights='events,jobs', name='api'):
    """Issue a token into the temp HOME's store."""
    answer = token_issue_add(name, rights=rights)
    assert answer.get('ok'), answer
    return answer['token']


def _wait_notes(journal, count):
    """Wait until the journal has the notes: the loop marks its trouble first and writes the note after."""
    for _ in range(1000):
        if len(clacoto_journal_load(str(journal), kind='event.note')) >= count:
            return
        time.sleep(0.01)
    raise AssertionError(f'the journal never had {count} notes')


def _wait_part(context, part, failed, timeout=3.0):
    """Wait until one context part has the requested failure state."""
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        if (part in context.failed) is failed:
            return
        time.sleep(0.005)
    raise AssertionError((part, failed, dict(context.failed)))


def _note(**changes):
    """A valid event note body."""
    body = {'area': 'Files', 'level': 'warn', 'title': 'disk almost full', 'project': 'clacoto'}
    body.update(changes)
    return body
