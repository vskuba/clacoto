"""Human decisions through the protected API: add, list, answer, ownership, refusals.

Search: human decisions API tests, POST api human-decisions, answer human decision API
"""
import http.client
import json
import threading

import pytest

from clacoto.api_.api_server import api_server_open
from clacoto.token_.token_issue import token_issue_add


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    server = api_server_open(0, journal_path=str(tmp_path / 'journal' / 'events.jsonl'))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                              daemon=True)
    thread.start()
    yield {'server': server, 'port': int(server.server_address[1]), 'tmp': tmp_path}
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_add_list_answer_and_duplicate(api):
    """Add, list open and answered, answer yes, and the duplicate keeps its id."""
    port = api['port']
    alice = _token('alice')
    status, data = _request(port, 'POST', '/api/human-decisions', _body(), alice)
    assert status == 201 and data['ok'] and data['id'] and not data['duplicate']
    assert data['question']['source'] == 'alice' and data['question']['status'] == 'open'
    status, dup = _request(port, 'POST', '/api/human-decisions', _body(), alice)
    assert status == 200 and dup['id'] == data['id'] and dup['duplicate']
    status, listed = _request(port, 'GET', '/api/human-decisions?status=open', token=alice)
    assert status == 200 and [one['id'] for one in listed['questions']] == [data['id']]
    status, answered = _request(port, 'POST', f"/api/human-decisions/{data['id']}/answer",
                                {'answer': 'yes'}, alice)
    assert status == 200 and answered['question']['answer'] == 'yes'
    assert answered['question']['status'] == 'answered'
    status, listed = _request(port, 'GET', '/api/human-decisions?status=open', token=alice)
    assert listed['questions'] == []
    status, listed = _request(port, 'GET', '/api/human-decisions?status=answered', token=alice)
    assert [one['id'] for one in listed['questions']] == [data['id']]


def test_add_requires_why_and_recommendation(api):
    """Blank why or recommendation answers 400 naming the field."""
    port = api['port']
    alice = _token('alice')
    status, data = _request(port, 'POST', '/api/human-decisions', _body(why='  '), alice)
    assert status == 400 and 'why' in data['error']
    status, data = _request(port, 'POST', '/api/human-decisions', _body(recommendation=''), alice)
    assert status == 400 and 'recommendation' in data['error']


def test_answer_unknown_and_already_answered(api):
    """An unknown id answers 404; an answered question answers 409 and keeps its answer."""
    port = api['port']
    alice = _token('alice')
    status, data = _request(port, 'POST', '/api/human-decisions', _body(), alice)
    question_id = data['id']
    status, data = _request(port, 'POST', '/api/human-decisions/nope/answer', {'answer': 'yes'}, alice)
    assert status == 404
    status, data = _request(port, 'POST', f'/api/human-decisions/{question_id}/answer',
                            {'answer': 'no'}, alice)
    assert status == 200 and data['question']['answer'] == 'no'
    status, data = _request(port, 'POST', f'/api/human-decisions/{question_id}/answer',
                            {'answer': 'yes'}, alice)
    assert status == 409 and data['question']['answer'] == 'no'


def test_right_is_required_and_source_is_the_token_owner(api):
    """A token without the human right is refused; the source is the token owner, not a field."""
    port = api['port']
    reader = _token('reader', rights='events')
    status, _data = _request(port, 'GET', '/api/human-decisions', token=reader)
    assert status in (401, 403)
    alice = _token('alice')
    status, data = _request(port, 'POST', '/api/human-decisions', _body(source='mallory'), alice)
    assert status == 201 and data['question']['source'] == 'alice'


def _token(name, rights='human'):
    return token_issue_add(name, rights=rights)['token']


def _request(port, method, path, body=None, token=''):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    connection.request(method, path, body=json.dumps(body) if body is not None else None,
                       headers=headers)
    response = connection.getresponse()
    data = json.loads(response.read().decode('utf-8'))
    connection.close()
    return response.status, data


def _body(what='Deploy?', **overrides):
    body = {'what': what, 'why': 'A person must choose', 'recommendation': 'Ask first'}
    body.update(overrides)
    return body


