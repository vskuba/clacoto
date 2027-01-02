"""Checks for token_filter: 401/403/429, right check, constant time and the rate windows."""
import pytest

from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.token_.token_filter import (TOKEN_FILTER_RATE, TOKEN_FILTER_UNKNOWN_MAX,
                                        token_filter_bearer, token_filter_check, token_filter_owner)
from clacoto.token_.token_issue import token_issue_add, token_issue_drop
from clacoto.token_.token_store import token_store_read


def test_token_filter_answers_owner_for_a_right_and_the_same_401_for_missing_or_unknown(tmp_path):
    """The matching token with the right gives the owner; missing and unknown answer identically."""
    target = tmp_path / 'state' / 'tokens.json'
    token = token_issue_add('owner', rights='events,jobs', path=str(target), now=1.0)['token']
    good = token_filter_check(token, 'events', path=str(target), now=2.0)
    assert good == {'ok': True, 'status': 200, 'owner': 'owner', 'error': '',
                    'rights': ['events', 'jobs']}
    missing = token_filter_check('', 'events', path=str(target), now=3.0)
    unknown = token_filter_check('not-a-known-token', 'events', path=str(target), now=4.0)
    assert missing['status'] == unknown['status'] == 401
    assert missing['error'] == unknown['error']
    assert 'not-a-known-token' not in missing['error'] and token not in unknown['error']


def test_token_filter_refuses_a_token_without_the_right(tmp_path):
    """A known token without the route's right answers 403 and names the owner nowhere."""
    target = tmp_path / 'state' / 'tokens.json'
    token = token_issue_add('events-only', rights='events', path=str(target))['token']
    refused = token_filter_check(token, 'jobs', path=str(target), now=5.0)
    assert refused['status'] == 403 and refused['ok'] is False and refused['owner'] == ''
    assert token_filter_check(token, 'events', path=str(target), now=6.0)['ok'] is True


def test_token_filter_compares_every_stored_hash_in_constant_time(tmp_path, monkeypatch):
    """The check hashes the token and calls compare_digest against every record, not stopping early."""
    import clacoto.token_.token_filter as module
    target = tmp_path / 'state' / 'tokens.json'
    first = token_issue_add('one', rights='events', path=str(target))['token']
    token_issue_add('two', rights='events', path=str(target))
    calls = []
    real = module.hmac.compare_digest

    def counted(left, right):
        calls.append((left, right))
        return real(left, right)

    monkeypatch.setattr(module.hmac, 'compare_digest', counted)
    assert token_filter_check(first, 'events', path=str(target), now=1.0)['owner'] == 'one'
    assert len(calls) == 2
    calls.clear()
    assert token_filter_check('unknown', 'events', path=str(target), now=2.0)['status'] == 401
    assert len(calls) == 2


def test_token_filter_counts_every_request_with_a_known_token_and_limits_unknowns_small(tmp_path):
    """60 known requests pass and the 61st is 429, also for a wrong right; unknown tokens get a small limit."""
    target = tmp_path / 'state' / 'tokens.json'
    token = token_issue_add('rate', rights='events', path=str(target))['token']
    other = token_issue_add('other', rights='events', path=str(target))['token']
    base = 1_700_000_000.0
    for index in range(60):
        # Requests without the right also spend a slot of the known token's window.
        answer = token_filter_check(token, 'jobs', path=str(target), now=base + index * 0.1)
        assert answer['status'] == 403
    refused = token_filter_check(token, 'events', path=str(target), now=base + 6.0)
    assert refused['status'] == 429
    assert len(TOKEN_FILTER_RATE) == 1
    # Another token has its own window.
    assert token_filter_check(other, 'events', path=str(target), now=base + 6.0)['ok'] is True
    # At exactly 60 s the oldest stamp leaves the window.
    assert token_filter_check(token, 'events', path=str(target), now=base + 60.0)['ok'] is True
    assert token_filter_check(token, 'events', path=str(target), now=base + 60.0)['status'] == 429
    # Unknown tokens share one small window: ten attempts, the eleventh is 429.
    for index in range(TOKEN_FILTER_UNKNOWN_MAX):
        assert token_filter_check(f'unknown-{index}', 'events', path=str(target),
                           now=base + 100.0 + index) ['status'] == 401
    assert token_filter_check('unknown-more', 'events', path=str(target),
                       now=base + 120.0)['status'] == 429
    assert token_filter_check('', 'events', path=str(target), now=base + 120.0)['status'] == 429


def test_token_filter_records_last_used_at_most_once_a_minute(tmp_path):
    """A successful check touches last_used; a second check inside the minute does not rewrite it."""
    target = tmp_path / 'state' / 'tokens.json'
    token = token_issue_add('used', rights='events', path=str(target), now=10.0)['token']
    assert token_filter_check(token, 'events', path=str(target), now=100.0)['ok'] is True
    assert token_store_read(target)['used']['last_used'] == 100.0
    assert token_filter_check(token, 'events', path=str(target), now=120.0)['ok'] is True
    assert token_store_read(target)['used']['last_used'] == 100.0
    assert token_filter_check(token, 'events', path=str(target), now=161.0)['ok'] is True
    assert token_store_read(target)['used']['last_used'] == 161.0


def test_token_filter_refuses_a_dropped_token_at_once(tmp_path):
    """After drop the same token is 401 and its value never appears in the answer."""
    target = tmp_path / 'state' / 'tokens.json'
    token = token_issue_add('drop-me', rights='events', path=str(target))['token']
    assert token_filter_check(token, 'events', path=str(target), now=1.0)['ok'] is True
    assert token_issue_drop('drop-me', path=str(target))['ok'] is True
    answer = token_filter_check(token, 'events', path=str(target), now=2.0)
    assert answer['status'] == 401 and token not in str(answer)


def test_unreadable_store_stays_closed_and_reports_once_per_trouble(tmp_path, capsys):
    """An unreadable token store still refuses everybody but leaves one line and one bad event."""
    target = tmp_path / 'state' / 'tokens.json'
    journal = tmp_path / 'events.jsonl'
    token = token_issue_add('owner', rights='events', path=str(target))['token']
    target.write_text('broken', encoding='utf-8')
    assert token_filter_check(token, 'events', path=str(target), now=1.0,
                       journal_path=str(journal))['status'] == 401
    assert token_filter_check(token, 'events', path=str(target), now=2.0,
                       journal_path=str(journal))['status'] == 401
    lines = [line for line in capsys.readouterr().err.splitlines() if line]
    assert len(lines) == 1 and 'token store' in lines[0]
    rows = clacoto_journal_load(str(journal), kind='event.note')
    assert len(rows) == 1 and rows[0]['payload']['level'] == 'bad'
    assert 'token store' in rows[0]['payload']['title']
    assert 'broken' not in str(rows[0]['payload']) and token not in str(rows[0]['payload'])
    # A readable store (even one without this token) clears the trouble; a new break reports again.
    target.unlink()
    assert token_filter_check(token, 'events', path=str(target), now=3.0,
                       journal_path=str(journal))['status'] == 401
    target.write_text('broken', encoding='utf-8')
    assert token_filter_check(token, 'events', path=str(target), now=4.0,
                       journal_path=str(journal))['status'] == 401
    assert len([line for line in capsys.readouterr().err.splitlines() if line]) == 1
    assert len(clacoto_journal_load(str(journal), kind='event.note')) == 2

def test_a_client_that_cannot_read_the_store_reports_nothing(tmp_path, monkeypatch, capsys):
    """Only the service speaks of its store: the local owner lookup answers '' and stays silent."""
    store = tmp_path / 'tokens.json'
    store.write_text('{not json', encoding='utf-8')
    said = []
    monkeypatch.setattr('clacoto.token_.token_filter.event_store_add',
                        lambda *args, **kwargs: said.append(args))
    assert token_filter_owner('any-token', path=str(store)) == ''
    assert not said and capsys.readouterr().err == ''
    assert token_filter_check('any-token', 'events', path=str(store))['status'] == 401
    assert len(said) == 1


def test_token_filter_bearer_parses_only_bearer_headers():
    """`Authorization: Bearer TOKEN` gives the token; other forms give ''."""
    assert token_filter_bearer({'Authorization': 'Bearer abc'}) == 'abc'
    assert token_filter_bearer([('authorization', 'bearer  abc ')]) == 'abc'
    assert token_filter_bearer({'Authorization': 'Token abc'}) == ''
    assert token_filter_bearer({'Authorization': 'Bearer'}) == ''
    assert token_filter_bearer({}) == ''


@pytest.fixture(autouse=True)
def _clean_rate():
    TOKEN_FILTER_RATE.clear()
    yield
    TOKEN_FILTER_RATE.clear()
