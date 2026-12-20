"""Tests of the `http_shot` mask — offline: only `http_shot_mask` / `http_shot_leaks`, playwright is not needed."""
from clacoto_tools.http_.http_shot import (HTTP_SHOT_MASK, HTTP_SHOT_PII, http_shot_leaks,
                             http_shot_mask)


def test_camel_case_key_from_caller_masks_camel_case_data():
    """`keys={'merchantId'}` masks both `merchantId` and `MerchantID`: the case matters neither in the set nor in the data.

    Earlier the comparison cut to lowercase only the data key — a camelCase one from the
    caller matched nothing and silently masked nothing.
    """
    masked = http_shot_mask({'merchantId': 'M-777', 'MerchantID': 'M-778',
                             'amount': 500}, {'merchantId'})
    assert masked['merchantId'] == '••••••'
    assert masked['MerchantID'] == '••••••'
    assert masked['amount'] == 500


def test_camel_case_key_collapses_case_insensitively():
    """`collapse={'merchantDetails'}` collapses both `merchantDetails` and `MerchantDetails`."""
    masked = http_shot_mask({'merchantDetails': {'a': 1}, 'MerchantDetails': [1, 2],
                             'other': {'b': 2}}, collapse={'merchantDetails'})
    assert masked['merchantDetails'] == '{…}'
    assert masked['MerchantDetails'] == '[…]'
    assert masked['other'] == {'b': 2}


def test_pii_preset_masks_nested_recipient_phone():
    """`keys=HTTP_SHOT_MASK | HTTP_SHOT_PII` covers the client's phone deep in the response."""
    response = {'id': 'pay_1',
                'recipientDetails': {'firstName': 'Ada', 'phoneNumber': '+380670001122',
                                     'bankAccount': 'UA12345'}}
    masked = http_shot_mask(response, HTTP_SHOT_MASK | HTTP_SHOT_PII)
    assert masked['recipientDetails']['phoneNumber'] == '••••••'
    assert masked['recipientDetails']['firstName'] == '••••••'
    assert masked['recipientDetails']['bankAccount'] == 'UA12345'
    assert masked['id'] == 'pay_1'


def test_pii_preset_keys_are_case_insensitive_too():
    """The preset by a backend key in another case (`Phone_Number` is not there, `PHONENUMBER` is)."""
    masked = http_shot_mask({'PHONENUMBER': '+380670001122'}, HTTP_SHOT_PII)
    assert masked['PHONENUMBER'] == '••••••'


def test_leaks_guard_reports_surviving_values():
    """Insurance after the mask: the masked thing — empty, a secret under a foreign name — in the list."""
    ok = http_shot_mask({'password': 'hunter22', 'amount': 1}, HTTP_SHOT_MASK)
    assert http_shot_leaks(ok, ['hunter22']) == []

    bad = {'user': {'login': 'hunter22', 'amount': 1}}  # the secret left under a name off the list
    assert http_shot_leaks(http_shot_mask(bad, HTTP_SHOT_MASK), ['hunter22']) == ['hunter22']


def test_leaks_guard_ignores_empty_needles():
    assert http_shot_leaks({'a': 1}, ['', None]) == []


def test_redirect_card_highlights_params_and_masks_signature():
    """Redirect: the final link's parameters as a table, the needed ones lit up, the signature masked even in the earlier hops."""
    from clacoto_tools.http_.http_shot import http_shot_redirect_html
    page = http_shot_redirect_html(
        'Back to the brand', 'https://brand.test/result?status=FAILED&repeatable=true&signature=abc123sig',
        highlight=['repeatable'],
        hops=[{'url': 'https://psp.test/payment-result/x?signature=hopsecret9&status=FAILED',
               'label': 'Provider → Acme', 'status': 302}])
    assert 'abc123sig' not in page and 'hopsecret9' not in page
    assert 'signature=••••••&amp;status=FAILED' in page          # the mask in the hop address — not %E2%80%A2
    assert '<tr class="hit"><td>repeatable</td><td>true</td></tr>' in page
    assert '<tr class=""><td>status</td><td>FAILED</td></tr>' in page
    assert 'https://brand.test/result<' in page and 'Provider → Acme' in page and '▼ 302' in page
    assert 'Authorization' not in page
