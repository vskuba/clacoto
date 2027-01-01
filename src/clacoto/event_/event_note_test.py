"""Checks for event_note: the contract fields, the API client, the outbox and the CLI."""
import json
import os
import socket
import stat
import threading
import time
from pathlib import Path

import pytest

from clacoto.api_.api_server import api_server_open
from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.event_.event_note import (EVENT_NOTE_TIMEOUT_S, _main, event_note,
                                       event_note_check)
from clacoto.event_.event_outbox import (event_outbox_dir, event_outbox_pending)
from clacoto.token_.token_filter import TOKEN_FILTER_RATE
from clacoto.token_.token_issue import token_issue_add


def test_event_note_sends_one_note_through_the_api_with_id_and_token_name(tmp_path, monkeypatch):
    """A valid note lands one event.note row with the token's name as source and the event id."""
    server, thread, _port, journal = _serve(tmp_path, monkeypatch)
    try:
        token_file, token = _token_file(tmp_path)
        stamp = time.time() - 10
        got = event_note('Files', 'warn', 'disk <full>', detail='line one\nline two',
                         project='clacoto', t=stamp, token_file=str(token_file))
        assert got == {'ok': True, 'error': ''}
        rows = clacoto_journal_load(str(journal))
        assert len(rows) == 1 and rows[0]['kind'] == 'event.note'
        assert rows[0]['t'] == pytest.approx(stamp)
        assert rows[0]['check'] == 'ok'
        payload = rows[0]['payload']
        assert payload['t'] == pytest.approx(stamp)
        assert {key: value for key, value in payload.items() if key not in ('t', 'id')} == {
            'area': 'Files', 'level': 'warn', 'title': 'disk <full>',
            'detail': 'line one line two', 'project': 'clacoto', 'source': 'caller'}
        assert isinstance(payload['id'], str) and payload['id']
        text = journal.read_text(encoding='utf-8')
        assert token not in text and token not in json.dumps(got)
        assert not event_outbox_pending()
    finally:
        _stop(server, thread)


def test_event_note_subject_and_closes_are_validated_and_stored_once(tmp_path, monkeypatch):
    """An event may name a stable subject and close it; an old event without them is unchanged."""
    server, thread, _port, journal = _serve(tmp_path, monkeypatch)
    try:
        token_file, _token = _token_file(tmp_path)
        stamp = time.time() - 10
        got = event_note('Jobs', 'info', 'job nightly works again', subject='job:acme-addon/nightly',
                         closes=True, answered=True, t=stamp, token_file=str(token_file))
        assert got == {'ok': True, 'error': ''}
        row = clacoto_journal_load(str(journal), kind='event.note')[0]['payload']
        assert row['subject'] == 'job:acme-addon/nightly' and row['closes'] is True
        assert row['answered'] is True
        # An old sender carries neither field: the stored payload stays exactly the old shape.
        got = event_note('Files', 'warn', 'old sender', t=stamp, token_file=str(token_file))
        assert got == {'ok': True, 'error': ''}
        old = [one['payload'] for one in clacoto_journal_load(str(journal), kind='event.note')][-1]
        assert 'subject' not in old and 'closes' not in old and 'answered' not in old
        for kwargs, needle in (
            ({'subject': 5}, 'subject'),
            ({'subject': 'x' * 161}, 'subject'),
            ({'closes': 'yes'}, 'closes'),
            ({'answered': 'yes'}, 'answered'),
        ):
            bad = event_note('Jobs', 'info', 'bad shape', token_file=str(token_file), **kwargs)
            assert bad['ok'] is False and needle in bad['error'], bad
    finally:
        _stop(server, thread)


def test_event_note_keeps_html_as_plain_text_and_folds_title_and_area_to_one_line(tmp_path, monkeypatch):
    """HTML stays literal; newlines and control characters leave title and area as one line."""
    server, thread, _port, journal = _serve(tmp_path, monkeypatch)
    try:
        token_file, _token = _token_file(tmp_path)
        got = event_note('File\ns\x1b', 'info', 'first\n<b>second</b>\x00', detail='a\r\nb\x07',
                         token_file=str(token_file))
        assert got['ok'] is True
        row = clacoto_journal_load(str(journal))[0]['payload']
        assert row['area'] == 'File s'
        assert row['title'] == 'first <b>second</b>'
        assert row['detail'] == 'a b'
        assert '<b>' in row['title']
    finally:
        _stop(server, thread)


def test_event_note_refuses_bad_fields_and_wrong_token_without_writing_or_queueing(tmp_path, monkeypatch):
    """The reason names the bad field; an unknown token is refused and nothing is queued."""
    server, thread, _port, journal = _serve(tmp_path, monkeypatch)
    try:
        token_file, token = _token_file(tmp_path)
        assert 'level' in event_note('Files', 'nope', 'title', token_file=str(token_file))['error']
        assert 'title' in event_note('Files', 'info', '  ', token_file=str(token_file))['error']
        assert 'area' in event_note('  ', 'info', 'title', token_file=str(token_file))['error']
        assert 'title' in event_note('Files', 'info', None, token_file=str(token_file))['error']
        assert 'detail' in event_note('Files', 'info', 'title', detail=None,
                                      token_file=str(token_file))['error']
        assert 'project' in event_note('Files', 'info', 'title', project=None,
                                       token_file=str(token_file))['error']
        assert 't' in event_note('Files', 'info', 'title', t=True,
                                 token_file=str(token_file))['error']
        assert 't' in event_note('Files', 'info', 'title', t='now',
                                 token_file=str(token_file))['error']
        assert event_note('Files', 'info', 'title', t=time.time() + 301,
                          token_file=str(token_file))['ok'] is False
        assert event_note('Files', 'info', 'title', t=time.time() + 299,
                          token_file=str(token_file))['ok'] is True
        refused = event_note('Files', 'info', 'title', token='not-a-token')
        assert refused == {'ok': False, 'error': 'a valid token is required'}
        assert 'not-a-token' not in json.dumps(refused)
        assert not event_outbox_pending() and len(
            clacoto_journal_load(str(journal), kind='event.note')) == 1
    finally:
        _stop(server, thread)


def test_event_note_dedupes_the_same_id_through_the_api(tmp_path, monkeypatch):
    """Sending the same event id twice lands one row; the same time stays the event time."""
    server, thread, _port, journal = _serve(tmp_path, monkeypatch)
    try:
        token_file, _token = _token_file(tmp_path)
        first = event_note('Files', 'info', 'same', id='same-id', t=1_700_000_000.0,
                           token_file=str(token_file))
        second = event_note('Files', 'info', 'same', id='same-id', t=1_700_000_000.0,
                            token_file=str(token_file))
        assert first == {'ok': True, 'error': ''} and second == {'ok': True, 'error': ''}
        rows = clacoto_journal_load(str(journal), kind='event.note')
        assert len(rows) == 1 and rows[0]['payload']['id'] == 'same-id'
    finally:
        _stop(server, thread)


def test_event_note_scrubs_secrets_by_the_journal_and_never_returns_them(tmp_path, monkeypatch):
    """The journal's own redaction covers a note; the client answer never carries the token."""
    server, thread, _port, journal = _serve(tmp_path, monkeypatch)
    try:
        token_file, token = _token_file(tmp_path)
        got = event_note('Files', 'warn', '{"api_password": "hunter2"}',
                         detail='Authorization: Bearer abc123', token_file=str(token_file))
        assert got == {'ok': True, 'error': ''}
        text = journal.read_text(encoding='utf-8')
        assert 'hunter2' not in text and 'abc123' not in text and token not in text
    finally:
        _stop(server, thread)


def test_a_queued_event_that_cannot_be_stored_is_reported_and_kept(tmp_path, monkeypatch):
    """A broken outbox file stays, and the service names its outbox as failed until it is gone."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    folder = event_outbox_dir()
    folder.mkdir(parents=True)
    broken = folder / 'broken.json'
    broken.write_text('{"area": "Releases"}', encoding='utf-8')
    server = api_server_open(port=_free_port(), journal_path=str(tmp_path / 'journal.jsonl'))
    context = server.api_context
    try:
        _wait_for(lambda: 'outbox' in context.failed)
        assert broken.is_file()
        broken.unlink()
        _wait_for(lambda: 'outbox' not in context.failed)
    finally:
        context.stop()
        server.server_close()


def test_event_note_queues_in_the_outbox_when_the_service_is_down_and_drains_once(tmp_path, monkeypatch):
    """No service: a 0600 file lands in the 0700 outbox with the event time; the service takes it once."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('CLACOTO_API_PORT', str(_free_port()))
    token_file, token = _token_file(tmp_path)
    event_note('Files', 'warn', 'queued one', t=1_700_000_100.0, id='queued-1',
               subject='job:acme-addon/nightly', closes=True, token_file=str(token_file))
    event_note('Files', 'warn', 'queued one', t=1_700_000_100.0, id='queued-1',
               subject='job:acme-addon/nightly', closes=True, token_file=str(token_file))
    event_note('Files', 'info', 'queued two', t=1_700_000_200.0, id='queued-2',
               token_file=str(token_file))
    folder = event_outbox_dir()
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    files = event_outbox_pending()
    assert len(files) == 2
    for path in files:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert token not in path.read_text(encoding='utf-8')
    assert 'queued one' in {json.loads(path.read_text(encoding='utf-8'))['title'] for path in files}
    journal = tmp_path / 'journal' / 'events.jsonl'
    server, thread, _port, _journal = _serve(tmp_path, monkeypatch, journal=journal)
    try:
        deadline = time.time() + 5
        rows = []
        while time.time() < deadline:
            rows = clacoto_journal_load(str(journal), kind='event.note')
            if len(rows) == 2 and not event_outbox_pending():
                break
            time.sleep(0.05)
        assert len(rows) == 2
        by_id = {row['payload']['id']: row for row in rows}
        assert by_id['queued-1']['t'] == pytest.approx(1_700_000_100.0)
        assert by_id['queued-1']['payload']['source'] == 'caller'
        assert by_id['queued-1']['payload']['subject'] == 'job:acme-addon/nightly'
        assert by_id['queued-1']['payload']['closes'] is True
        assert by_id['queued-2']['t'] == pytest.approx(1_700_000_200.0)
        assert not event_outbox_pending()
    finally:
        _stop(server, thread)
    # A second service start over the same journal writes nothing new.
    server, thread, _port, _journal = _serve(tmp_path, monkeypatch, journal=journal)
    try:
        time.sleep(0.2)
        assert len(clacoto_journal_load(str(journal), kind='event.note')) == 2
    finally:
        _stop(server, thread)


def test_event_note_times_out_at_0_3_s_and_queues_with_the_original_time(tmp_path, monkeypatch):
    """A listener that never answers makes the client queue; the default timeout is 0.3 s."""
    assert EVENT_NOTE_TIMEOUT_S == 0.3
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    accepted = []

    def stall():
        try:
            connection, _address = listener.accept()
            accepted.append(connection)
            time.sleep(1.5)
            connection.close()
        except OSError:
            pass

    thread = threading.Thread(target=stall, daemon=True)
    thread.start()
    monkeypatch.setenv('CLACOTO_API_PORT', str(port))
    token_file, _token = _token_file(tmp_path)
    try:
        got = event_note('Files', 'warn', 'slow service', t=1_700_000_300.0, id='slow-1',
                         token_file=str(token_file))
        assert got == {'ok': True, 'error': ''}
        files = event_outbox_pending()
        assert len(files) == 1
        queued = json.loads(files[0].read_text(encoding='utf-8'))
        assert queued['t'] == pytest.approx(1_700_000_300.0) and queued['id'] == 'slow-1'
    finally:
        listener.close()
        for connection in accepted:
            connection.close()


def test_event_note_check_returns_a_clean_payload_without_writing(tmp_path, monkeypatch):
    """The shared field check is pure: it cleans and returns the payload, touching no journal."""
    journal = tmp_path / 'events.jsonl'
    payload, error = event_note_check(' Files ', 'bad', 'Title\nline', 'x\x01y',
                                      project='repo', source='me')
    assert error == '' and not journal.exists()
    assert payload == {'area': 'Files', 'level': 'bad', 'title': 'Title line',
                       'detail': 'xy', 'project': 'repo',
                       't': payload['t'], 'source': 'me', 'id': payload['id']}
    assert isinstance(payload['id'], str) and payload['id']


def test_event_note_check_keeps_optional_subject_and_closes_only_when_given():
    """The pure check cleans the subject and rejects a non-boolean closes flag."""
    payload, error = event_note_check('Jobs', 'bad', 'job failed', subject='  job:acme-addon/nightly ',
                                      closes=True)
    assert error == '' and payload['subject'] == 'job:acme-addon/nightly'
    assert payload['closes'] is True
    payload, error = event_note_check('Jobs', 'bad', 'job failed')
    assert error == '' and 'subject' not in payload and 'closes' not in payload
    payload, error = event_note_check('Jobs', 'bad', 'job failed', closes='yes')
    assert not payload and 'closes' in error


def test_event_note_cli_uses_the_same_function_and_reads_the_token_file(tmp_path, monkeypatch, capsys):
    """The terminal entry adds one note with --token-file; a refusal exits non-zero."""
    server, thread, _port, journal = _serve(tmp_path, monkeypatch)
    try:
        token_file, _token = _token_file(tmp_path)
        assert _main(['--area', 'Files', '--level', 'info', '--title', 'from cli',
                      '--token-file', str(token_file)]) == 0
        assert json.loads(capsys.readouterr().out) == {'ok': True, 'error': ''}
        row = clacoto_journal_load(str(journal))[0]['payload']
        assert row['area'] == 'Files' and row['title'] == 'from cli'
        assert row['source'] == 'caller'
        assert _main(['--area', 'Files', '--level', 'bad-level', '--title', 'x',
                      '--token-file', str(token_file)]) == 1
        assert 'level' in capsys.readouterr().err
    finally:
        _stop(server, thread)


def _serve(tmp_path, monkeypatch, journal=None):
    """A temp HOME, a system-port API and its journal; returns (server, thread, port, journal)."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    TOKEN_FILTER_RATE.clear()
    journal = Path(journal if journal is not None else tmp_path / 'journal' / 'events.jsonl')
    server = api_server_open(0, journal_path=str(journal))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                              daemon=True)
    thread.start()
    port = int(server.server_address[1])
    monkeypatch.setenv('CLACOTO_API_PORT', str(port))
    return server, thread, port, journal


def _stop(server, thread):
    """Stop a test server and join its thread."""
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _token_file(tmp_path, rights='events', name='caller'):
    """Issue a token in the temp HOME and write its plaintext to a 0600 file; returns (path, token)."""
    answer = token_issue_add(name, rights=rights)
    assert answer['ok'], answer
    path = tmp_path / 'token'
    path.write_text(answer['token'] + '\n', encoding='utf-8')
    path.chmod(0o600)
    return path, answer['token']


def _free_port():
    """A loopback port that was just free (service is down for the outbox tests)."""
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _wait_for(check, timeout=5.0):
    """Wait until the service's own thread has made the condition true."""
    limit = time.time() + timeout
    while time.time() < limit:
        if check():
            return
        time.sleep(0.01)
    raise AssertionError('the condition did not come true')
