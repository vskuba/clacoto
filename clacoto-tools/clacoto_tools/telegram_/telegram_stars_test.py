"""Tests for `telegram_stars`: invoice body, update parsing, journal and error texts — offline, network replaced.

`httpx.AsyncClient` and `_call` are fakes: the Bot API is not touched at all,
and we check what the layer decides itself — invoice validation before going
to the network, update coercion, paging clamps, and that the token does not
leak into the error text.
"""
import asyncio
import sys

import httpx
import pytest

import clacoto_tools.telegram_.telegram_stars as m
from clacoto_tools.http_.http_mock import http_mock_guard


# ————— updates: what the user decided and what the money decided —————

def test_checkout_parses_query_with_coercions():
    """`pre_checkout_query` in flat form: id as string, numbers as numbers, the rest — empty."""
    update = {'update_id': 1, 'pre_checkout_query': {
        'id': 55, 'from': {'id': '77'}, 'total_amount': '150',
        'currency': 'XTR', 'invoice_payload': 'order-9'}}

    assert m.telegram_stars_checkout(update) == {
        'query_id': '55', 'user_id': 77, 'amount': 150,
        'currency': 'XTR', 'payload': 'order-9'}


def test_checkout_ignores_everything_else():
    """Not `pre_checkout_query` — `None`, including an update with a payment and garbage inside."""
    assert m.telegram_stars_checkout({}) is None
    assert m.telegram_stars_checkout(None) is None
    assert m.telegram_stars_checkout({'message': {'text': 'hi'}}) is None
    assert m.telegram_stars_checkout({'pre_checkout_query': 'not a dict'}) is None


def test_checkout_missing_fields_come_zeroed_not_guessed():
    """No `from`/amount — zeros and empty strings: the caller decides, not the parser."""
    got = m.telegram_stars_checkout({'pre_checkout_query': {'id': 'q1'}})

    assert got == {'query_id': 'q1', 'user_id': 0, 'amount': 0, 'currency': '', 'payload': ''}


def test_payment_reads_both_update_and_bare_message():
    """`successful_payment` — from an update with `message` and from a bare message; fields flat."""
    message = {'successful_payment': {'telegram_payment_charge_id': 'tb1#abc',
                                       'total_amount': 100, 'currency': 'XTR',
                                       'invoice_payload': 'p7'},
               'from': {'id': 7}, 'chat': {'id': -100123}}

    assert m.telegram_stars_payment({'message': message}) == \
        m.telegram_stars_payment(message) == {
        'charge_id': 'tb1#abc', 'user_id': 7, 'chat_id': -100123,
        'amount': 100, 'currency': 'XTR', 'payload': 'p7'}


def test_payment_without_payment_is_none():
    """No money confirmation — `None`: nothing to credit from such an update."""
    assert m.telegram_stars_payment({'message': {'text': 'just text'}}) is None
    assert m.telegram_stars_payment({'message': None}) is None
    assert m.telegram_stars_payment({'message': 'not a dict'}) is None
    assert m.telegram_stars_payment({}) is None


# ————— invoice body: validation before going to the network —————

def test_invoice_body_is_single_xtr_price_line(monkeypatch):
    """One price line, `XTR`, no `provider_token` at all; empty `label` is `title`."""
    calls = _patch_call(monkeypatch, {'ok': True, 'result': {'message_id': 7}, 'error': ''})

    res = asyncio.run(m.telegram_stars_invoice_send('tok', 111, 'Pack', 'desc', 'order-9', 100))

    assert res == {'ok': True, 'message_id': 7, 'error': ''}
    params = calls[0]['params']
    assert params['currency'] == 'XTR' and params['chat_id'] == 111
    assert params['prices'] == [{'label': 'Pack', 'amount': 100}]
    assert 'provider_token' not in params and 'photo_url' not in params


def test_invoice_label_and_photo_reach_the_body(monkeypatch):
    """Price label and product picture — in the body when given."""
    calls = _patch_call(monkeypatch)

    asyncio.run(m.telegram_stars_invoice_send('tok', 1, 'T', 'D', 'p', 5,
                                              label='Stars each',
                                              photo_url='https://x/y.png'))

    params = calls[0]['params']
    assert params['prices'] == [{'label': 'Stars each', 'amount': 5}]
    assert params['photo_url'] == 'https://x/y.png'


@pytest.mark.parametrize('amount', [0, -3, '100', 12.5, True, None])
def test_invoice_rejects_bad_amount_without_network(monkeypatch, amount):
    """Price is an integer ≥ 1; fraction, string and even `True` are repelled before the Bot API, network clean."""
    calls = _patch_call(monkeypatch)

    res = asyncio.run(m.telegram_stars_invoice_send('tok', 1, 'T', 'D', 'p', amount))

    assert res['ok'] is False and res['message_id'] == 0 and 'price' in res['error']
    assert calls == []


def test_invoice_payload_is_counted_in_bytes_not_chars(monkeypatch):
    """`payload` is measured in UTF-8 bytes: 128 Latin characters — ok, 128 Cyrillic ones — already a refusal."""
    calls = _patch_call(monkeypatch)

    assert asyncio.run(m.telegram_stars_invoice_send('tok', 1, 'T', 'D', 'x' * 128, 1))['ok']
    assert len(calls) == 1

    # 'я' is a two-byte UTF-8 character: 65 of them make 130 bytes — intentional Cyrillic data  # cyrillic-key: two-byte UTF-8 length data (ya = 2 bytes)
    res = asyncio.run(m.telegram_stars_invoice_send('tok', 1, 'T', 'D', 'я' * 65, 1))  # cyrillic-key: two-byte UTF-8 length data (ya = 2 bytes)

    assert res['ok'] is False and '130' in res['error']
    assert len(calls) == 1                       # did not go to the network a second time


@pytest.mark.parametrize('payload', ['', 'x' * 129])
def test_invoice_payload_out_of_1_to_128_rejected(monkeypatch, payload):
    """Empty payload and longer than 128 bytes — refusal with the size inside."""
    calls = _patch_call(monkeypatch)

    res = asyncio.run(m.telegram_stars_invoice_send('tok', 1, 'T', 'D', payload, 1))

    assert res['ok'] is False and 'payload' in res['error'] and calls == []


def test_invoice_needs_title_and_description(monkeypatch):
    """Empty `title` or `description` — Telegram would reject the invoice; the layer speaks up front."""
    calls = _patch_call(monkeypatch)

    res = asyncio.run(m.telegram_stars_invoice_send('tok', 1, '', 'D', 'p', 1))

    assert res['ok'] is False and 'title' in res['error'] and calls == []


def test_invoice_message_id_survives_odd_result(monkeypatch):
    """`result` not a message (True) — ok as is, `message_id` 0, not a traceback."""
    _patch_call(monkeypatch, {'ok': True, 'result': True, 'error': ''})

    res = asyncio.run(m.telegram_stars_invoice_send('tok', 1, 'T', 'D', 'p', 1))

    assert res == {'ok': True, 'message_id': 0, 'error': ''}


def test_invoice_link_hands_the_url_only_on_ok(monkeypatch):
    """Link — when ok; on refusal an empty string, not `str(None)`."""
    _patch_call(monkeypatch, {'ok': True, 'result': 'https://t.me/$secret', 'error': ''})
    assert asyncio.run(m.telegram_stars_invoice_link('tok', 'T', 'D', 'p', 1)) == \
        {'ok': True, 'link': 'https://t.me/$secret', 'error': ''}

    _patch_call(monkeypatch, {'ok': False, 'result': True, 'error': 'PGP_URL_INVALID'})
    assert asyncio.run(m.telegram_stars_invoice_link('tok', 'T', 'D', 'p', 1)) == \
        {'ok': False, 'link': '', 'error': 'PGP_URL_INVALID'}


# ————— answering pre_checkout_query —————

def test_checkout_refusal_without_text_never_reaches_api(monkeypatch):
    """A refusal must come with words: empty `error` — the answer does not go out, refusal on the spot."""
    calls = _patch_call(monkeypatch)

    res = asyncio.run(m.telegram_stars_checkout_answer('tok', 'q1', ok=False, error=''))

    assert res['ok'] is False and 'error_message' in res['error'] and calls == []


def test_checkout_answer_carries_query_and_refusal_text(monkeypatch):
    """Acceptance — `ok: true` without `error_message`; refusal — with text for the user."""
    calls = _patch_call(monkeypatch)

    asyncio.run(m.telegram_stars_checkout_answer('tok', 'q1'))
    assert calls[-1]['method'] == 'answerPreCheckoutQuery'
    assert calls[-1]['params'] == {'pre_checkout_query_id': 'q1', 'ok': True}

    asyncio.run(m.telegram_stars_checkout_answer('tok', 'q2', ok=False, error='out of stock'))
    assert calls[-1]['params'] == {'pre_checkout_query_id': 'q2', 'ok': False,
                                   'error_message': 'out of stock'}


# ————— reconciliation: balance, journal, refund —————

def test_balance_reads_whole_stars_and_shrugs_at_odd_result(monkeypatch):
    """Balance — whole stars; `amount` as a string is also a number, empty result — 0."""
    _patch_call(monkeypatch, {'ok': True, 'result': {'amount': '500'}, 'error': ''})
    assert asyncio.run(m.telegram_stars_balance('tok')) == \
        {'ok': True, 'amount': 500, 'error': ''}

    _patch_call(monkeypatch, {'ok': True, 'result': None, 'error': ''})
    assert asyncio.run(m.telegram_stars_balance('tok')) == \
        {'ok': True, 'amount': 0, 'error': ''}


def test_transactions_clamps_paging_before_calling(monkeypatch):
    """Negative offset and limit outside 1–100 are fixed here, not angry at the Bot API."""
    calls = _patch_call(monkeypatch)

    asyncio.run(m.telegram_stars_transactions('tok', -5, 500))
    assert calls[-1]['params'] == {'offset': 0, 'limit': 100}

    asyncio.run(m.telegram_stars_transactions('tok', 0, 0))
    assert calls[-1]['params'] == {'offset': 0, 'limit': 1}


def test_transactions_flattens_in_and_out(monkeypatch):
    """Journal flat: receipt — `in` with source, refund — `out` with receiver, id as string."""
    rows = [{'id': 12, 'amount': 100, 'date': 1700000000, 'source': {'user': {'id': 7}}},
            {'id': 'o1', 'amount': -100, 'date': 1700000100, 'receiver': {'user': {'id': 7}}},
            {'id': 'x', 'amount': 1, 'date': 1}]
    _patch_call(monkeypatch, {'ok': True, 'result': {'transactions': rows}, 'error': ''})

    res = asyncio.run(m.telegram_stars_transactions('tok'))

    assert [t['kind'] for t in res['transactions']] == ['in', 'out', 'out']
    assert res['transactions'][0] == {'id': '12', 'amount': 100, 'date': 1700000000,
                                      'user_id': 7, 'kind': 'in'}
    assert res['transactions'][2]['user_id'] == 0


def test_refund_sends_charge_id_and_numeric_user(monkeypatch):
    """Refund: `user_id` as a number, `charge_id` — the same `telegram_payment_charge_id`."""
    calls = _patch_call(monkeypatch)

    asyncio.run(m.telegram_stars_refund('tok', '77', 'tb1#abc'))

    assert calls[0]['method'] == 'refundStarPayment'
    assert calls[0]['params'] == {'user_id': 77, 'telegram_payment_charge_id': 'tb1#abc'}


# ————— _call: errors without the token —————

def test_call_without_token_stays_off_the_network(monkeypatch):
    """Empty token — refusal on the spot, not a single connection."""
    sink = _patch_http(monkeypatch)

    res = asyncio.run(m._call('', 'getMe', {}, 20))

    assert res == {'ok': False, 'result': None, 'error': 'no bot token'}
    assert sink == []


def test_call_posts_to_bot_url_and_keeps_token_out_of_errors(monkeypatch):
    """Address `/bot<token>/method` — in the request URL; the token does not enter the error text."""
    sink = _patch_http(monkeypatch, exc=httpx.ConnectError(
        'connection to https://api.telegram.org/botSEKRIT/getMe refused'))

    res = asyncio.run(m._call('SEKRIT', 'getMe', {}, 20))

    assert sink[0]['url'] == f'{m.TELEGRAM_STARS_API}/botSEKRIT/getMe'
    assert sink[0]['json'] == {}
    assert res['error'] == 'getMe: ConnectError' and 'SEKRIT' not in res['error']


def test_call_timeout_names_seconds_not_address(monkeypatch):
    """Timeout — its own line with the duration; no address with the token in it."""
    _patch_http(monkeypatch, exc=httpx.ConnectTimeout(''))

    res = asyncio.run(m._call('tok', 'sendInvoice', {}, 7))

    assert res['error'] == 'sendInvoice: no response within 7 s' and 'tok' not in res['error']


def test_call_non_json_body_is_named(monkeypatch):
    """HTML instead of JSON (502 from a proxy) — named, not a `ValueError` outside."""
    _patch_http(monkeypatch, resp=_Resp(status=502, bad=True))

    res = asyncio.run(m._call('tok', 'getMe', {}, 20))

    assert res['ok'] is False and res['error'] == 'getMe: response is not JSON (HTTP 502)'


def test_call_api_failure_prefers_description(monkeypatch):
    """ok=false from the Bot API — `description`; without it — the status code."""
    _patch_http(monkeypatch, resp=_Resp({'ok': False, 'description': 'CHAT_NOT_FOUND'}))
    assert asyncio.run(m._call('tok', 'x', {}, 20))['error'] == 'x: CHAT_NOT_FOUND'

    _patch_http(monkeypatch, resp=_Resp({'ok': False}, status=429))
    assert asyncio.run(m._call('tok', 'x', {}, 20))['error'] == 'x: 429'


def test_call_success_passes_result_through(monkeypatch):
    """ok=true — result as is, error empty."""
    _patch_http(monkeypatch, resp=_Resp({'ok': True, 'result': {'amount': 3}}))

    assert asyncio.run(m._call('tok', 'getMyStarBalance', {}, 20)) == \
        {'ok': True, 'result': {'amount': 3}, 'error': ''}


# ————— CLI —————

def test_cli_without_token_exits_naming_the_variable(monkeypatch, capsys):
    """No token — SystemExit with the variable name, not a traceback and not an empty answer."""
    monkeypatch.setattr(m, 'config_get', lambda key, default='': default)
    monkeypatch.setattr(sys, 'argv', ['telegram_stars', 'balance'])

    with pytest.raises(SystemExit) as caught:
        m.main()

    assert m.TELEGRAM_STARS_TOKEN_ENV in str(caught.value)


def test_cli_balance_prints_result_and_transactions_paging_reaches_api(monkeypatch, capsys):
    """`balance` prints the account; `transactions --offset --limit` reaches the API clamped."""
    monkeypatch.setattr(m, 'config_get', lambda key, default='': 'tok')
    calls = _patch_call(monkeypatch, {'ok': True, 'result': {'amount': 333}, 'error': ''})
    monkeypatch.setattr(sys, 'argv', ['telegram_stars', 'balance'])
    m.main()

    assert '"amount": 333' in capsys.readouterr().out

    monkeypatch.setattr(sys, 'argv', ['telegram_stars', 'transactions',
                                      '--offset', '7', '--limit', '500'])
    m.main()

    assert calls[-1]['method'] == 'getStarTransactions'
    assert calls[-1]['params'] == {'offset': 7, 'limit': 100}


@pytest.fixture(autouse=True)
def _no_outside_http():
    """Outside guard for the whole test: a forgotten client replacement — red test."""
    with http_mock_guard():
        yield


# ————— fakes —————


def _Resp(body=None, status=200, bad=False):
    """Fake Bot API response: JSON from `body`; `bad` — the body is not JSON at all."""
    class _R:
        status_code = status

        def json(self_inner):
            if bad:
                raise ValueError('not json')
            return body if body is not None else {'ok': True, 'result': None}

    return _R()


def _patch_http(monkeypatch, resp=None, exc=None):
    """`httpx.AsyncClient` for the test duration: posts into `sink`, behavior — `resp`/`exc`."""
    sink = []

    class _Async:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None):
            sink.append({'url': url, 'json': json})
            if exc:
                raise exc
            return resp

    monkeypatch.setattr(m.httpx, 'AsyncClient', _Async)
    return sink


def _patch_call(monkeypatch, answer=None):
    """`_call` for the test duration: every call into a list, answer — `answer` (default ok-empty)."""
    calls = []

    async def fake(token, method, params, timeout):
        calls.append({'token': token, 'method': method, 'params': params})
        return answer if answer is not None else {'ok': True, 'result': None, 'error': ''}

    monkeypatch.setattr(m, '_call', fake)
    return calls
