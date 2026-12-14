"""Tests for `logging_secret`: cutting secrets out of log text — clean regexes, offline.

All the secret signs from the module header are checked: a JSON key from the list, a password in a
connection string, and a secret header value (with a scheme word and without). Plus the
agreements: the mark `•••`, the value is cut and not the line, a non-string is
returned as is.
"""
import json
import sys
from pathlib import Path

# pytest slips this file's directory into sys.path, and `import logging_` trips
# over the neighbouring `logging_.py`; we unfold the paths the way the layer's own modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path by itself

import pytest

from clacoto.logging_.logging_secret import (
    LOGGING_SECRET_MARK,
    LOGGING_SECRET_KEYS,
    logging_secret_clean,
)


def test_mark_is_three_dots_not_stars():
    """The mark is three dots: asterisks appear in the values themselves and would be read as data."""
    assert LOGGING_SECRET_MARK == '•••'
    assert '*' not in LOGGING_SECRET_MARK


def test_json_pairs_masked_for_every_secret_key():
    """Every key from the list is masked; the structure and the field name stay visible."""
    for key in LOGGING_SECRET_KEYS:
        text = f'{{"{key}": "s3cret"}}'
        assert logging_secret_clean(text) == f'{{"{key}": "•••"}}', key


def test_secret_key_matched_as_substring_case_insensitive():
    """Substring matching without regard to case: `companion_password` and `access_token` fit."""
    assert logging_secret_clean('{"companion_PASSWORD": "x"}') == '{"companion_PASSWORD": "•••"}'
    assert logging_secret_clean('{"access_token": "abc"}') == '{"access_token": "•••"}'


def test_non_secret_fields_untouched():
    """Fields outside the list — as they lay: the log keeps its structure and context."""
    text = '{"user": "vasya", "id": 42, "host": "example.com"}'
    assert logging_secret_clean(text) == text


def test_plain_key_value_is_not_a_secret_sign():
    """There are three signs (JSON pair, connection string, header); `password=123` is neither a
    header name nor a JSON pair — not struck."""
    assert logging_secret_clean('password=123') == 'password=123'


def test_json_value_with_special_chars_masked_whole():
    """Colons, slashes, and spaces inside the value — still one secret value."""
    assert logging_secret_clean('{"token": "ab:cd/ef gh"}') == '{"token": "•••"}'


def test_url_password_masked_user_and_host_kept():
    """`scheme://user:pass@host` — only the password is cut, the host and the user stay visible."""
    assert logging_secret_clean('socks5://user:pass@host:1080') == 'socks5://user:•••@host:1080'


def test_url_inside_json_value_masked_by_url_rule():
    """A connection string as a JSON field's value: the key is not secret, but the password in the address is cut."""
    assert logging_secret_clean('{"db": "mysql://u:p#1@h:3306/db"}') == '{"db": "mysql://u:•••@h:3306/db"}'


def test_url_without_password_untouched():
    """Where there is no password there is nothing to strike: the address stays readable whole."""
    assert logging_secret_clean('https://example.com/a/b') == 'https://example.com/a/b'
    assert logging_secret_clean('{"url": "http://host/path"}') == '{"url": "http://host/path"}'


def test_escaped_json_inside_json_masked():
    """JSON as a string inside another JSON: escaped quotes of the key and the value do not confuse the rule."""
    text = json.dumps({'inner': '{"api_key": "abc"}'})
    assert logging_secret_clean(text) == text.replace('abc', '•••')


def test_several_secrets_in_one_text_all_masked():
    """Several secrets by different rules in one line — all cleaned."""
    text = '{"token": "t1"} and socks5://u:p@h, also {"api_key":"k2"}'
    assert logging_secret_clean(text) == '{"token": "•••"} and socks5://u:•••@h, also {"api_key":"•••"}'


def test_non_string_returned_as_is():
    """Calling on a number, `None`, or bytes is legal: the value comes back untouched."""
    for value in (None, 42, {'a': 1}, b'x{"token":"z"}'):
        assert logging_secret_clean(value) is value


def test_empty_string_returned_empty():
    assert logging_secret_clean('') == ''


def test_json_value_with_escaped_quote_masked_whole():
    """The value `a\\"b` (inside a JSON string) must disappear whole, not only the head `a`."""
    cleaned = logging_secret_clean('{"password": "a\\"b"}')
    assert cleaned == '{"password": "•••"}'


def test_header_value_masked_scheme_kept():
    """A header value is cut together with the scheme word: `Authorization: Bearer abc` → `Authorization: Bearer •••`."""
    assert logging_secret_clean('Authorization: Bearer abc123') == 'Authorization: Bearer •••'
    assert logging_secret_clean('{"Authorization": "Bearer abc123"}') == '{"Authorization": "Bearer •••"}'


def test_header_names_masked_case_insensitive():
    """All the header names of the rule, in any case, both in a JSON pair and in a line."""
    for name in ('proxy-authorization', 'authorization', 'proxy', 'set-cookie',
                 'cookie', 'x-api-key', 'api-key', 'x-auth-token'):
        assert logging_secret_clean(f'{name}: secret-value') == f'{name}: •••', name
        assert logging_secret_clean(f'{{"{name}": "secret-value"}}') == f'{{"{name}": "•••"}}', name
    assert logging_secret_clean('AUTHORIZATION: Bearer abc') == 'AUTHORIZATION: Bearer •••'


def test_header_url_value_masked_whole():
    """A URL with a password in a Proxy header value — the whole value is one secret, no scheme needed."""
    assert logging_secret_clean('Proxy: http://user:pass@host:8080') == 'Proxy: •••'


def test_header_in_escaped_json_masked():
    """A header inside a JSON string (escaped quotes) is cut with its own scheme."""
    text = json.dumps({'headers': '{"Authorization": "Bearer xyz789"}'})
    assert logging_secret_clean(text) == text.replace('xyz789', '•••')


def test_header_array_value_masked_json_stays_valid():
    """Symfony writes headers as an array: the first element is cut, the JSON stays valid."""
    import json
    out = logging_secret_clean('{"authorization":["Bearer abc123"],"cookie": ["a=b"],"x":1}')
    assert 'abc123' not in out and 'a=b' not in out
    assert json.loads(out)['authorization'] == ['Bearer •••']
    esc = logging_secret_clean(json.dumps({'msg': json.dumps({'authorization': ['Bearer zz']})}))
    assert 'zz' not in esc and json.loads(json.loads(esc)['msg'])['authorization'] == ['Bearer •••']