"""Checks for the pure event HTTP contract: every status, its order and its edges."""
import json

import pytest

from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.event_.event_request import EVENT_REQUEST_MAX_BYTES, event_request
from clacoto.token_.token_check import TOKEN_CHECK_RATE
from clacoto.token_.token_issue import token_issue_add, token_issue_drop


def test_event_request_success_writes_one_note_and_never_reveals_the_token(tmp_path, monkeypatch):
    """201 `{ok: true}`; the journal gets event.note with the token's name as source and no token."""
    token = _token(tmp_path, monkeypatch)
    response = event_request('POST', _headers(token), _body(**_valid(
        detail='<b>one</b>', project='clacoto')))
    assert response['status'] == 201
    assert json.loads(response['body']) == {'ok': True}
    _assert_quiet(response, token)
    rows = clacoto_journal_load(str(tmp_path / 'journal.jsonl'))
    assert len(rows) == 1 and rows[0]['kind'] == 'event.note'
    assert rows[0]['payload']['source'] == 'api'
    assert rows[0]['payload']['title'] == 'disk almost full'
    assert rows[0]['payload']['detail'] == '<b>one</b>'
    assert token not in (tmp_path / 'journal.jsonl').read_text(encoding='utf-8')


def test_event_request_checks_method_length_token_type_json_fields_rate_in_order(
        tmp_path, monkeypatch):
    """Each refusal comes before the next check: method, length, token, type, JSON, fields, rate."""
    token = _token(tmp_path, monkeypatch)
    bad_headers = {'Authorization': 'Bearer wrong-token'}
    # method first, even with a huge body and no token
    assert event_request('GET', {}, b'x' * (EVENT_REQUEST_MAX_BYTES + 1))['status'] == 405
    # length before token: exactly 16 KiB passes length and reaches the token check
    assert event_request('POST', {}, b'x' * (EVENT_REQUEST_MAX_BYTES + 1))['status'] == 413
    assert event_request('POST', {}, b'x' * EVENT_REQUEST_MAX_BYTES)['status'] == 401
    # missing, malformed and wrong tokens answer identically and name no token
    missing = event_request('POST', {}, b'{}')
    wrong = event_request('POST', bad_headers, b'{}')
    malformed = event_request('POST', {'Authorization': f'Token {token}'}, b'{}')
    assert missing['status'] == wrong['status'] == malformed['status'] == 401
    assert missing['body'] == wrong['body'] == malformed['body']
    assert 'wrong-token' not in wrong['body']
    # token before type and JSON
    assert event_request('POST', {'Authorization': f'Bearer {token}'}, b'{')['status'] == 415
    assert event_request('POST', {'Authorization': f'Bearer {token}',
                                  'Content-Type': 'text/plain'}, b'{')['status'] == 415
    assert event_request('POST', _headers(token), b'{')['status'] == 400
    assert event_request('POST', _headers(token), b'[]')['status'] == 400
    # fields before rate
    assert event_request('POST', _headers(token), _body(**_valid(level='nope')),
                         now=1_700_000_000.0)['status'] == 400


def test_event_request_accepts_json_with_charset_and_list_headers(tmp_path, monkeypatch):
    """The content type media type is enough and headers may be a list with any key case."""
    token = _token(tmp_path, monkeypatch)
    headers = [('authorization', f'Bearer {token}'),
               ('content-type', 'application/json; charset=utf-8')]
    response = event_request('POST', headers, _body(**_valid()))
    assert response['status'] == 201 and json.loads(response['body']) == {'ok': True}


def test_event_request_bad_fields_answer_400_and_name_the_field(tmp_path, monkeypatch):
    """Area, level, title, detail, t, missing values and unknown fields each fail with a name."""
    token = _token(tmp_path, monkeypatch)
    now = 1_700_000_000.0
    cases = [
        (_valid(level='nope'), 'level'),
        (_valid(area='a' * 41), 'area'),
        (_valid(title='t' * 201), 'title'),
        (_valid(detail='d' * 2001), 'detail'),
        (_valid(t=now + 301), 't'),
        ({'area': 'Files', 'level': 'info'}, 'title'),
        (_valid(source='spoof'), 'source'),
        (_valid(nope=1), 'nope'),
    ]
    for fields, named in cases:
        response = event_request('POST', _headers(token), _body(**fields), now=now)
        assert response['status'] == 400, fields
        assert named in json.loads(response['body'])['error']
        _assert_quiet(response, token)
    # t exactly five minutes ahead is allowed
    assert event_request('POST', _headers(token), _body(**_valid(t=now + 300)),
                         now=now)['status'] == 201


def test_event_request_rate_limit_is_sixty_a_minute_per_token_with_the_oldest_expiring(
        tmp_path, monkeypatch):
    """60 valid requests pass, the 61st is 429, and the oldest expires at the 60 s edge."""
    token = _token(tmp_path, monkeypatch, name='rate')
    other = _token(tmp_path, monkeypatch, name='other')
    base = 1_700_000_000.0
    for index in range(60):
        response = event_request('POST', _headers(token), _body(**_valid()), now=base + index * 0.1)
        assert response['status'] == 201
        _assert_quiet(response, token)
    refused = event_request('POST', _headers(token), _body(**_valid()), now=base + 6.0)
    assert refused['status'] == 429
    _assert_quiet(refused, token)
    assert len(clacoto_journal_load(str(tmp_path / 'journal.jsonl'))) == 60
    # another token has its own window
    assert event_request('POST', _headers(other), _body(**_valid()), now=base + 6.0)['status'] == 201
    # every request with a known token counts, also one refused for a bad field
    invalid = event_request('POST', _headers(token), _body(**_valid(level='nope')), now=base + 6.0)
    assert invalid['status'] == 429
    # at exactly 60 s the oldest timestamp (base) is out of the window: one slot returns
    assert event_request('POST', _headers(token), _body(**_valid()), now=base + 60.0)['status'] == 201
    assert event_request('POST', _headers(token), _body(**_valid()), now=base + 60.0)['status'] == 429


def test_event_request_dropped_token_is_refused_at_once(tmp_path, monkeypatch):
    """After `drop` the same request is 401 and the token is not in the answer."""
    token = _token(tmp_path, monkeypatch)
    assert event_request('POST', _headers(token), _body(**_valid()))['status'] == 201
    assert token_issue_drop('api')['ok'] is True
    response = event_request('POST', _headers(token), _body(**_valid()))
    assert response['status'] == 401
    _assert_quiet(response, token)


def test_event_request_never_throws_and_returns_generic_500_without_leaking(tmp_path, monkeypatch):
    """A broken body type or a throwing store still yields a quiet answer."""
    token = _token(tmp_path, monkeypatch)

    def boom(headers, wanted):
        raise RuntimeError(token)

    import clacoto.event_.event_request as module
    monkeypatch.setattr(module, '_event_request_header', boom)
    response = event_request('POST', _headers(token), _body(**_valid()))
    assert response['status'] == 500
    _assert_quiet(response, token)
    assert token not in response['body']


@pytest.fixture(autouse=True)
def _clean_rate():
    TOKEN_CHECK_RATE.clear()
    yield
    TOKEN_CHECK_RATE.clear()


def _token(tmp_path, monkeypatch, name='api', now=1_700_000_000.0):
    """A temp home and one named token; the journal is a temp file too."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'journal.jsonl'))
    got = token_issue_add(name, rights='events', now=now)
    assert got['ok'] is True
    return got['token']


def _headers(token, content_type='application/json'):
    return {'Authorization': f'Bearer {token}', 'Content-Type': content_type}


def _body(**fields):
    return json.dumps(fields).encode('utf-8')


def _valid(**changes):
    fields = {'area': 'Files', 'level': 'warn', 'title': 'disk almost full'}
    fields.update(changes)
    return fields


def _assert_quiet(response, token=''):
    """No CORS header ever and the token never appears in the answer."""
    lowered = {str(key).lower() for key in response['headers']}
    assert not any(key.startswith('access-control') for key in lowered)
    assert not token or token not in str(response['headers'])
    assert not token or token not in str(response['body'])
