"""Tests of `web_rpc`: RPC answer parsing, the raw scan of secrets and the path to stores — offline.

The network, profiles and sqlite are substituted; what is checked is the request assembly
(query/body/headers), the scan's findings shape and the "where the storage lies" decisions.
"""
import io
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import pytest

import clacoto_tools.media_.web_.web_rpc as rpc
from clacoto_tools.media_.web_.web_rpc import (web_rpc_call, web_rpc_extract_cookies, web_rpc_extract_localstorage,
                          web_rpc_extract_secret)

TOKEN = 'xoxc-1234567890-abcdef-SECRET'


def test_get_puts_token_first_in_query(monkeypatch):
    """GET: the token and the parameters — in the query string, no body; the token first ("params in query string")."""
    seen = _net(monkeypatch)
    rows, err = web_rpc_call('https://api.slack.test/x', token=TOKEN,
                             params={'channel': 'C1', 'latest': True}, method='GET')
    assert err is None and rows == {'ok': True}
    query = urllib.parse.parse_qs(urllib.parse.urlparse(seen['request'].full_url).query)
    assert query['token'] == [TOKEN] and query['channel'] == ['C1'] and query['latest'] == ['True']
    assert list(urllib.parse.parse_qsl(urllib.parse.urlparse(seen['request'].full_url).query))[0][0] == 'token'
    assert seen['request'].data is None


def test_post_body_has_params_token_and_charset(monkeypatch):
    """POST: a JSON body (parameters + the token by key + cookies), the Content-Type must carry a charset."""
    seen = _net(monkeypatch)
    web_rpc_call('https://api.slack.test/x', token=TOKEN, cookies={'d': 'D', 'b': ''},
                 params={'channel': 'C1'}, method='POST')
    req = seen['request']
    body = json.loads(req.data)
    assert body == {'channel': 'C1', 'token': TOKEN, 'd': 'D'}   # an empty cookie value — past it
    assert req.get_header('Content-type') == 'application/json;charset=utf-8'
    assert req.get_header('Cookie') == 'd=D'
    assert req.get_header('Authorization') is None               # the token is already in the body
    assert req.get_header('Origin') == 'https://app.slack.com'
    q = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
    assert q['channel'] == ['C1'] and 'token' not in q


def test_post_with_explicit_body_sends_it_as_is_plus_secrets(monkeypatch):
    """`json_body` given — parameters are not stirred into it, but the token and cookies are appended."""
    seen = _net(monkeypatch)
    web_rpc_call('https://api.slack.test/x', token=TOKEN, cookies={'d': 'D'},
                 params={'channel': 'C1'}, method='POST', json_body={'ts': '1.2'})
    assert json.loads(seen['request'].data) == {'ts': '1.2', 'token': TOKEN, 'd': 'D'}


def test_empty_body_key_moves_token_to_bearer(monkeypatch):
    """`token_in_body_key=''` — no token in the body, there is `Authorization: Bearer`."""
    seen = _net(monkeypatch)
    web_rpc_call('https://api.slack.test/x', token=TOKEN, method='POST', token_in_body_key='')
    assert 'token' not in json.loads(seen['request'].data)
    assert seen['request'].get_header('Authorization') == f'Bearer {TOKEN}'


def test_ok_false_returns_payload_and_error_words(monkeypatch):
    """`ok: false` — not success: both the parsed answer and the reason in words."""
    _net(monkeypatch, payload=b'{"ok": false, "error": "invalid_arguments"}')
    parsed, err = web_rpc_call('https://api.slack.test/x', method='POST')
    assert parsed == {'ok': False, 'error': 'invalid_arguments'}
    assert 'invalid_arguments' in err


def test_http_error_explains_with_body_snippet(monkeypatch):
    """403 with a body — an error line with the code and a piece of the body, the address without query."""
    boom = urllib.error.HTTPError('https://api.slack.test/x?token=T', 403, 'Forbidden',
                                  {}, io.BytesIO(b'cf-mitigated: challenge page'))
    seen = _net(monkeypatch, raises=boom)
    parsed, err = web_rpc_call('https://api.slack.test/x', token='T', method='GET')
    assert parsed is None and 'HTTP 403' in err and 'challenge page' in err
    assert 'token=T' not in err                                  # the secret is not shown in the log


def test_url_error_and_plain_text_answer(monkeypatch):
    """Unreachable — in words about the reason; non-JSON — the raw text as is, without an error."""
    _net(monkeypatch, raises=urllib.error.URLError('refused'))
    assert web_rpc_call('https://x.test', method='GET')[0] is None
    assert 'refused' in web_rpc_call('https://x.test', method='GET')[1]

    _net(monkeypatch, payload=b'<!doctype html>login')
    parsed, err = web_rpc_call('https://x.test', method='GET')
    assert parsed == '<!doctype html>login' and err is None


# ————— the raw scan of secrets —————

XOXB = 'xoxb-1234567890-abcdef'


def test_secret_found_with_offset_and_truncated_value(tmp_path):
    """A token found in raw bytes: the offset, the length — full, the value — only a prefix."""
    blob = b'leveldb noise \x00\x00' + XOXB.encode() + b' tail'
    f = tmp_path / 'LOG'
    f.write_bytes(blob)

    rows, err = web_rpc_extract_secret(str(f))
    assert err is None and len(rows) == 1
    row = rows[0]
    assert row['offset'] == blob.index(XOXB.encode()) and row['length'] == len(XOXB)
    assert row['value_prefix'] == XOXB[:10] and XOXB[10:] not in row['value_prefix']
    assert row['file'] == str(f)


def test_client_token_xoxc_is_found(tmp_path):
    """`web_rpc_call` expects an `xoxc-…` token, the scan cannot find it: there is no pattern for it."""
    f = tmp_path / 'LOG'
    f.write_bytes(TOKEN.encode())
    rows, err = web_rpc_extract_secret(str(f))
    assert err is None and len(rows) == 1


def test_secret_scan_picks_store_files_from_profile(tmp_path):
    """The directory walk scans LOG/.ldb, and does not read trash like README."""
    (tmp_path / 'LOG').write_bytes(b'ct-abcdefghijklmnopqrst uv')
    (tmp_path / '000012.ldb').write_bytes(b'xoxb-abcdefghijklmnopqrst')
    (tmp_path / 'README.txt').write_bytes(b'xoxb-abcdefghijklmnopqrst')

    rows, err = web_rpc_extract_secret(str(tmp_path))
    assert err is None
    names = sorted(os.path.basename(r['file']) for r in rows)
    assert names == ['000012.ldb', 'LOG']


def test_store_goes_through_readonly_copy(tmp_path, monkeypatch):
    """A sqlite store is scanned over a copy; the find is signed with the original file."""
    db = tmp_path / 'data.sqlite'
    db.write_bytes(b'blob ct-abcdefghijklmnopqrst blob')
    seen = {}

    def fake_copy(path, tmp_dir):
        seen['path'] = path
        return path, None
    monkeypatch.setattr(rpc, 'sqlite3_readonly_copy', fake_copy)

    rows, err = web_rpc_extract_secret(str(db), tmp_dir=str(tmp_path / 'copies'))
    assert err is None and seen['path'] == str(db)
    assert rows[0]['file'] == str(db) and rows[0]['key'] == ''


def test_copy_failure_is_error_not_empty(tmp_path, monkeypatch):
    """The copy did not come off — (None, error), not "there are no secrets"."""
    monkeypatch.setattr(rpc, 'sqlite3_readonly_copy', lambda p, t: (None, 'disk full'))
    (tmp_path / 'data.sqlite').write_bytes(b'xoxb-abcdefghijklmnopqrst')
    assert web_rpc_extract_secret(str(tmp_path / 'data.sqlite')) == (None, 'disk full')


def test_missing_path_and_empty_patterns(tmp_path):
    assert web_rpc_extract_secret('/no/such/LOG')[0] is None
    f = tmp_path / 'LOG'
    f.write_bytes(TOKEN.encode())
    assert web_rpc_extract_secret(str(f), patterns=()) == ([], None)


def test_localstorage_origin_path_and_prefix_filter(tmp_path, monkeypatch):
    """An origin unfolds into the path storage/default/https+++host; key_prefix cuts the extra."""
    _profile(tmp_path, 'https+++app.slack.test')
    seen = {}

    def fake_read(db):
        seen['db'] = db
        return {TOKEN: 'v', 'plain': 'w'}, None
    monkeypatch.setattr(rpc, 'sqlite3_localstorage_read', fake_read)

    kv, err = web_rpc_extract_localstorage(str(tmp_path), origin='https://app.slack.test',
                                           key_prefix='xoxc-')
    assert err is None and kv == {TOKEN: 'v'}
    assert seen['db'].endswith(os.path.join('https+++app.slack.test', 'ls', 'data.sqlite'))


def test_localstorage_first_origin_and_absent_origin(tmp_path, monkeypatch):
    """Without an origin — the first by sorting; a named origin without storage — an error in words."""
    _profile(tmp_path, 'https+++b.site', 'https+++a.site')
    monkeypatch.setattr(rpc, 'sqlite3_localstorage_read', lambda db: ({'db': db}, None))
    kv, _ = web_rpc_extract_localstorage(str(tmp_path))
    assert 'https+++a.site' in kv['db']

    gone, err = web_rpc_extract_localstorage(str(tmp_path), origin='https://c.site')
    assert gone is None and 'has no storage' in err


def test_localstorage_bare_host_uses_https_storage_path(tmp_path, monkeypatch):
    """A bare host from --origin is the https site's storage, not a relative directory."""
    _profile(tmp_path, 'https+++app.slack.test')
    seen = {}

    def fake_read(db):
        seen['db'] = db
        return {TOKEN: 'v'}, None

    monkeypatch.setattr(rpc, 'sqlite3_localstorage_read', fake_read)
    kv, err = web_rpc_extract_localstorage(str(tmp_path), origin='app.slack.test')
    assert err is None and kv == {TOKEN: 'v'}
    assert seen['db'].endswith(os.path.join('https+++app.slack.test', 'ls', 'data.sqlite'))


def test_cookies_db_search_delegates(tmp_path, monkeypatch):
    """No cookies file — in words; there is one — the parsing is handed to `browser_profile_cookies_read`."""
    monkeypatch.setattr(rpc, 'browser_profile_cookies_db', lambda p: '')
    assert web_rpc_extract_cookies(str(tmp_path))[0] is None

    monkeypatch.setattr(rpc, 'browser_profile_cookies_db', lambda p: '/p/Cookies')
    monkeypatch.setattr(rpc, 'browser_profile_cookies_read',
                        lambda db, names, tmp: ([{'name': 'd', 'host': '.site',
                                                  'value_prefix': 'AB'}], None))
    rows, err = web_rpc_extract_cookies(str(tmp_path))
    assert err is None and rows[0]['name'] == 'd'


# ————— the RPC replay (the network — a request recorder) —————

class _Answer:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _net(monkeypatch, payload=b'{"ok": true}', raises=None):
    """An `urlopen` fake: returns the payload (or raises) and shows the assembled request."""
    seen = {}

    def fake(request, timeout=None):
        seen['request'] = request
        seen['timeout'] = timeout
        if raises:
            raise raises
        return _Answer(payload)
    monkeypatch.setattr(rpc.urllib.request, 'urlopen', fake)
    return seen


# ————— localStorage and the profile's cookies (the path — real, the reader — substituted) —————

def _profile(tmp_path, *origins):
    for o in origins:
        ls = tmp_path / 'storage' / 'default' / o / 'ls'
        ls.mkdir(parents=True)
        (ls / 'data.sqlite').write_bytes(b'')
    return str(tmp_path)
