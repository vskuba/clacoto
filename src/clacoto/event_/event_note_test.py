"""Checks for event_note: the contract fields, the cleaned text and the one journal row."""
import json
import time

import pytest

from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.event_.event_note import event_note, event_note_check, _main


def test_event_note_writes_one_event_note_with_all_contract_fields(tmp_path, monkeypatch):
    """A valid note lands one event.note row with area, level, title, detail, project, t and source."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    stamp = time.time() - 10
    got = event_note('Files', 'warn', 'disk <full>', detail='line one\nline two',
                    project='clacoto', t=stamp, source='test')
    assert got == {'ok': True, 'error': ''}
    rows = clacoto_journal_load(str(journal))
    assert len(rows) == 1 and rows[0]['kind'] == 'event.note'
    assert rows[0]['t'] == pytest.approx(stamp)
    assert rows[0]['check'] == 'ok'
    payload = rows[0]['payload']
    assert payload['t'] == pytest.approx(stamp)
    assert {key: value for key, value in payload.items() if key not in ('t', 'id')} == {
        'area': 'Files', 'level': 'warn', 'title': 'disk <full>',
        'detail': 'line one line two', 'project': 'clacoto', 'source': 'test'}
    assert isinstance(payload['id'], str) and payload['id']


def test_event_note_keeps_html_as_plain_text_and_folds_title_and_area_to_one_line(tmp_path, monkeypatch):
    """HTML stays literal; newlines and control characters leave title and area as one line."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    got = event_note('File\ns\x1b', 'info', 'first\n<b>second</b>\x00', detail='a\r\nb\x07')
    assert got['ok'] is True
    row = clacoto_journal_load(str(journal))[0]['payload']
    assert row['area'] == 'File s'
    assert row['title'] == 'first <b>second</b>'
    assert row['detail'] == 'a b'
    assert '<b>' in row['title']


def test_event_note_accepts_each_limit_at_its_edge_and_refuses_one_more(tmp_path, monkeypatch):
    """Area 40, title 200 and detail 2000 pass; 41, 201 and 2001 name the field in the reason."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    assert event_note('a' * 40, 'info', 't' * 200, detail='d' * 2000)['ok'] is True
    assert 'area' in event_note('a' * 41, 'info', 't')['error']
    assert 'title' in event_note('a', 'info', 't' * 201)['error']
    assert 'detail' in event_note('a', 'info', 't', detail='d' * 2001)['error']
    stored = clacoto_journal_load(str(journal))[0]['payload']
    assert len(stored['area']) == 40 and len(stored['title']) == 200
    assert len(stored['detail']) == 2000


def test_event_note_refuses_bad_level_missing_fields_wrong_types_and_future_time(tmp_path, monkeypatch):
    """The reason names the bad field; empty text and more than five minutes ahead are refused."""
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    assert 'level' in event_note('Files', 'nope', 'title')['error']
    assert 'title' in event_note('Files', 'info', '  ')['error']
    assert 'area' in event_note('  ', 'info', 'title')['error']
    assert 'title' in event_note('Files', 'info', None)['error']
    assert 'detail' in event_note('Files', 'info', 'title', detail=None)['error']
    assert 'project' in event_note('Files', 'info', 'title', project=None)['error']
    assert 't' in event_note('Files', 'info', 'title', t=True)['error']
    assert 't' in event_note('Files', 'info', 'title', t='now')['error']
    assert event_note('Files', 'info', 'title', t=time.time() + 301)['ok'] is False
    assert event_note('Files', 'info', 'title', t=time.time() + 299)['ok'] is True


def test_event_note_scrubs_secrets_by_the_journal_and_never_returns_them(tmp_path, monkeypatch):
    """The journal's own redaction covers a note; a refused event never throws."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    got = event_note('Files', 'warn', '{"api_password": "hunter2"}',
                    detail='Authorization: Bearer abc123')
    assert got == {'ok': True, 'error': ''}
    text = journal.read_text(encoding='utf-8')
    assert 'hunter2' not in text and 'abc123' not in text


def test_event_note_never_throws_and_returns_a_reason_when_the_journal_refuses(tmp_path, monkeypatch):
    """A throwing journal writer is caught; the answer is ok false with one stable reason."""
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    import clacoto.clacoto.clacoto_journal as journal

    def boom(*args, **kwargs):
        raise RuntimeError('secret-token-value')

    monkeypatch.setattr(journal, 'clacoto_journal_append', boom)
    got = event_note('Files', 'info', 'title')
    assert got == {'ok': False, 'error': 'event was not written'}
    assert 'secret-token-value' not in json.dumps(got)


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


def test_event_note_cli_uses_the_same_function_and_writes_the_note(tmp_path, monkeypatch, capsys):
    """The terminal entry adds one note and reports the JSON result; a refusal exits non-zero."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    assert _main(['--area', 'Files', '--level', 'info', '--title', 'from cli',
                  '--source', 'terminal']) == 0
    assert json.loads(capsys.readouterr().out) == {'ok': True, 'error': ''}
    row = clacoto_journal_load(str(journal))[0]['payload']
    assert row['area'] == 'Files' and row['title'] == 'from cli' and row['source'] == 'terminal'
    assert _main(['--area', 'Files', '--level', 'bad-level', '--title', 'x']) == 1
    assert 'level' in capsys.readouterr().err
