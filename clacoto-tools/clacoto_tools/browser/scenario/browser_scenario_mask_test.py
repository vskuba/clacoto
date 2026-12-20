"""Secret masking tests — offline: neither browser nor database, only strings and dicts.

What gets checked is not "the function was called" but the result in the text: a run's journal and a
Playwright error body go through this module, and if any piece of a
value stayed in them, a password would get into the database. Hence the pickiness about the mask's boundaries.
"""
import pytest

from clacoto_tools.browser.scenario.browser_scenario_mask import (BROWSER_SCENARIO_MASK,
                                                    browser_scenario_mask,
                                                    browser_scenario_mask_data)

SECRETS = {'login': 'ivan@example.com', 'password': 'hunter2-pass'}


# ————— a string —————

def test_every_secret_value_is_hidden_in_text():
    """Playwright quotes what was typed in its own messages — `fill("hunter2-pass")`
    in a timeout's text would have left into the database as is."""
    line = browser_scenario_mask('timeout: fill("#pw") with "hunter2-pass" for ivan@example.com',
                                SECRETS)

    assert 'hunter2-pass' not in line and 'ivan@example.com' not in line
    assert BROWSER_SCENARIO_MASK in line


def test_text_without_secrets_comes_back_unchanged():
    """The mask must not chew through where there is nothing to hide: the journal reads letter by letter."""
    line = browser_scenario_mask('selector .btn.buy not found within 10000 ms', SECRETS)
    assert line == 'selector .btn.buy not found within 10000 ms'


@pytest.mark.parametrize('text', ['', None])
def test_empty_text_returned_as_is(text):
    assert browser_scenario_mask(text, SECRETS) == text


def test_secret_shorter_than_limit_is_not_masked():
    """Overwriting every "12" is more harmful than leaving it: such a mask makes the journal
    unreadable. The threshold — `BROWSER_SCENARIO_MASK_MIN_LEN`."""
    assert browser_scenario_mask('code 123 in otp field', {'otp': '123'}) \
        == 'code 123 in otp field'
    # Exactly the threshold — already a secret, the boundary is inclusive.
    assert '4321' not in browser_scenario_mask('code 4321', {'otp': '4321'})


def test_non_string_secret_value_is_still_masked():
    """A value from `.env` comes as a number too — casting to string here is no decoration."""
    assert '90817263' not in browser_scenario_mask('pin=90817263', {'pin': 90817263})


def test_each_occurrence_is_masked():
    """The value occurs in the text not once (a field, an echo in an error, a form repeat)."""
    line = browser_scenario_mask('hunter2-pass hunter2-pass', {'password': 'hunter2-pass'})
    assert line == f'{BROWSER_SCENARIO_MASK} {BROWSER_SCENARIO_MASK}'


def test_no_secrets_leaves_text_alone():
    assert browser_scenario_mask('something happened', {}) == 'something happened'


def test_secret_containing_another_is_fully_hidden():
    """A login "ivan" and a password "ivan2024" — an ordinary set; a password tail in the journal —
    an unmasked secret. It is cured by overwriting in decreasing length."""
    line = browser_scenario_mask('fill("ivan2024")', {'login': 'ivan', 'password': 'ivan2024'})

    assert '2024' not in line, line


# ————— the tree of collected records —————

def test_mask_data_walks_lists_and_dicts_to_the_leaves():
    """Data arrives not as a string: in the login request's body lies a password, in a console record —
    what the page printed about it. A flat masking would have missed this."""
    data = [{'user': 'ivan@example.com',
             'form': {'login': 'ivan@example.com', 'note': ['empty', 'password hunter2-pass']}}]

    masked = browser_scenario_mask_data(data, SECRETS)

    assert 'hunter2-pass' not in str(masked) and 'ivan@example.com' not in str(masked)
    assert masked[0]['form']['note'][0] == 'empty', "the tree's structure did not slide"
    assert masked[0]['user'].startswith(BROWSER_SCENARIO_MASK)


def test_mask_data_on_plain_string_is_the_same_mask():
    assert browser_scenario_mask_data('password hunter2-pass', SECRETS) \
        == browser_scenario_mask('password hunter2-pass', SECRETS)


def test_mask_data_keeps_non_text_values_and_empty_tree():
    """Numbers, `None` and emptiness the mask does not turn into strings: `extract` puts non-text too."""
    assert browser_scenario_mask_data([None, 7, True, {'a': []}], SECRETS) \
        == [None, 7, True, {'a': []}]
    assert browser_scenario_mask_data([], SECRETS) == []
    assert browser_scenario_mask_data(None, SECRETS) is None


def test_mask_data_of_net_rows_hides_body_but_keeps_the_row_shape():
    """A capture record (`net_dump`) — a row with a `body`: the row's shape must survive
    the mask, otherwise the parsing of "what the page posts" stops making sense."""
    rows = [{'method': 'POST', 'url': 'https://site/login', 'status': 200,
             'body': 'user=ivan@example.com&password=hunter2-pass'}]

    [row] = browser_scenario_mask_data(rows, SECRETS)

    assert row['method'] == 'POST' and row['url'] == 'https://site/login' and row['status'] == 200
    assert row['body'] == f'user={BROWSER_SCENARIO_MASK}&password={BROWSER_SCENARIO_MASK}'
