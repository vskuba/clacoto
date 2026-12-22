"""Tests for slack_ (RPC client, token store, profile reading) — offline.

The network is replaced at the build_opener level; browser profiles — directories and sqlite in tmp_path.
"""
import gzip
import http.client
import io
import json
import os
import sqlite3
import stat
import urllib.error
import urllib.parse
import urllib.request
import zlib

import pytest

import clacoto_tools.slack_.slack_ as slack
import clacoto_tools.sqlite3_.sqlite3_ as sqlite3_mod
from clacoto_tools.slack_.slack_ import (
    _slack_decode_body,
    _slack_ls_db_path,
    _slack_parse_payload,
    _slack_scan_blob,
    slack_api_call,
    slack_extract_cookie,
    slack_extract_tokens,
    slack_token_load,
    slack_token_prefix,
    slack_token_save,
)

XOX = 'xoxc-2527843389306-3567131571341-abcdef0123456789abcdef01'


# ————— secret prefix —————

def test_token_prefix_caps_and_tolerates_junk():
    assert slack_token_prefix('xoxc-1234567890abcdef') == 'xoxc-12345'
    assert slack_token_prefix('short') == 'short'
    assert slack_token_prefix('xoxc-1234567890', length=4) == 'xoxc'
    assert slack_token_prefix(None) == ''
    assert slack_token_prefix(12345) == ''


# ————— token file (0600) —————

def test_token_save_writes_sorted_pairs_and_locks_modes(tmp_path):
    path, err = slack_token_save({'xoxc': XOX, 'd': 'DVAL'}, str(tmp_path / 'box'))
    assert err is None and path == str(tmp_path / 'box' / 'tokens')
    assert open(path).read() == f'd=DVAL\nxoxc={XOX}\n'
    assert stat.S_IMODE(os.stat(path).st_mode) & 0o077 == 0, 'file is not 0600'
    assert stat.S_IMODE(os.stat(tmp_path / 'box').st_mode) & 0o077 == 0, 'directory is not 0700'


def test_token_save_rejects_empty_or_non_string_values(tmp_path):
    assert slack_token_save({}, str(tmp_path / 'box')) == (None, 'empty token set')
    _path, err = slack_token_save({'b': 5, 'xoxc': '', 'd': 'ok'}, str(tmp_path / 'box'))
    assert 'b, xoxc' in err and 'x' not in str(_path)


def test_token_save_does_not_clobber_without_force(tmp_path):
    box = str(tmp_path / 'box')
    assert slack_token_save({'d': '1'}, box)[1] is None
    path, err = slack_token_save({'d': '2'}, box)
    assert path is None and 'force' in err
    assert slack_token_save({'d': '2'}, box, force=True)[1] is None
    assert slack_token_load(box)[0] == {'d': '2'}


def test_token_save_then_load_roundtrip(tmp_path):
    tokens = {'xoxc': XOX, 'd': 'd=1577-abc', 'ss': 'ss-1.2.3'}
    assert slack_token_save(tokens, str(tmp_path / 'box'))[1] is None
    assert slack_token_load(str(tmp_path / 'box')) == (tokens, None)


def test_token_load_keeps_values_and_drops_strangers(tmp_path):
    box = tmp_path / 'box'
    box.mkdir()
    (box / 'tokens').write_text('d=1584=5\njunk line\nother=zzz\nxoxc=xoxc-abc\n')
    assert slack_token_load(str(box)) == ({'d': '1584=5', 'xoxc': 'xoxc-abc'}, None)


def test_token_load_missing_file_and_empty_file(tmp_path):
    assert 'no token file' in slack_token_load(str(tmp_path / 'none'))[1]
    box = tmp_path / 'box'
    box.mkdir()
    (box / 'tokens').write_text('just text\n')
    assert 'no "<key>=<value>"' in slack_token_load(str(box))[1]


def test_cli_extract_saves_tokens_and_prints_prefixes(tmp_path, monkeypatch, capsys):
    """`extract` writes the token file and still prints only prefixes."""
    tokens = {'xoxc': XOX, 'd': 'DVAL_abcdefghij'}
    monkeypatch.setattr(slack, 'slack_extract_tokens',
                        lambda profile, host='', tmp_dir='': (tokens, None))
    box = tmp_path / 'box'
    assert slack._slack_cli(['extract', '--profile', str(tmp_path / 'profile'),
                             '--dir', str(box)]) == 0
    assert slack.slack_token_load(str(box)) == (tokens, None)
    out = capsys.readouterr().out
    assert XOX not in out and tokens['d'] not in out and 'xoxc' in out


def test_cli_extract_replaces_older_token_file(tmp_path, monkeypatch):
    """An expired session can be extracted again: the older token file is replaced."""
    box = tmp_path / 'box'
    assert slack.slack_token_save({'d': 'old'}, str(box))[1] is None
    monkeypatch.setattr(slack, 'slack_extract_tokens',
                        lambda profile, host='', tmp_dir='': ({'d': 'new'}, None))
    assert slack._slack_cli(['extract', '--profile', str(tmp_path / 'profile'),
                             '--dir', str(box)]) == 0
    assert slack.slack_token_load(str(box)) == ({'d': 'new'}, None)


def test_api_call_rejects_url_or_empty_method(monkeypatch):
    seen = _stub_transport(monkeypatch)
    for bad in ('', 'https://api.slack.com/api/auth.test'):
        parsed, err = slack_api_call(bad)
        assert parsed is None and 'not a URL' in err
    assert seen == [], 'the name must be validated before the transport is touched'


def test_api_call_without_token_and_params_is_bare_get(monkeypatch):
    seen = _stub_transport(monkeypatch)
    parsed, err = slack_api_call('auth.test')
    assert (parsed, err) == ({'ok': True}, None)
    request, timeout = seen[0]
    assert request.full_url == 'https://api.slack.com/api/auth.test'
    assert request.get_method() == 'GET' and request.data is None
    assert timeout == 30


def test_api_call_posts_params_and_token_in_body(monkeypatch):
    seen = _stub_transport(monkeypatch)
    slack_api_call('conversations.history', token='xoxc-1', base='https://api.slack.com/api',
                   params={'channel': 'C0123456789', 'limit': 200},
                   d_cookie='DVAL', b_cookie='BVAL', timeout=7)
    request, timeout = seen[0]
    assert request.get_method() == 'POST' and timeout == 7
    assert json.loads(request.data) == {'channel': 'C0123456789', 'limit': '200', 'token': 'xoxc-1'}
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
    assert query == {'channel': ['C0123456789'], 'limit': ['200']}, 'token in the body, not in the query'
    assert request.get_header('Authorization') == 'Bearer xoxc-1'
    # Content-Type must carry `;charset=utf-8` — without it Slack answers invalid_json.
    assert request.get_header('Content-type') == 'application/json;charset=utf-8'
    assert request.get_header('Cookie') == 'd=DVAL; b=BVAL'
    assert request.get_header('Origin') == 'https://slack.com'


def test_api_call_token_in_query_when_body_disabled(monkeypatch):
    seen = _stub_transport(monkeypatch)
    slack_api_call('auth.test', token='xoxc-9', token_in_body='')
    request, _ = seen[0]
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query) == {'token': ['xoxc-9']}
    assert request.data == b'{}'
    assert request.get_header('Authorization') is None


def test_api_call_joins_base_and_method_over_slashes(monkeypatch):
    seen = _stub_transport(monkeypatch)
    slack_api_call('/conversations.list/', base='https://slack.example.invalid/api/')
    assert seen[0][0].full_url == 'https://slack.example.invalid/api/conversations.list'


def test_api_call_gunzips_response_body(monkeypatch):
    _stub_transport(monkeypatch, payload=gzip.compress(b'{"ok": true, "messages": []}'),
                    headers={'Content-Encoding': 'gzip'})
    parsed, err = slack_api_call('conversations.history')
    assert (parsed, err) == ({'ok': True, 'messages': []}, None)


def test_api_call_http_error_keeps_code_and_body_hides_token(monkeypatch):
    exc = urllib.error.HTTPError('https://api.slack.com/api/auth.test', 401, 'Unauthorized', {},
                                 io.BytesIO(b'{"ok": false, "error": "invalid_auth"}'))
    _stub_transport(monkeypatch, exc=exc)
    parsed, err = slack_api_call('auth.test', token='xoxc-1234567890abcdef')
    assert parsed is None and 'HTTP 401' in err and 'invalid_auth' in err
    assert 'xoxc-1234567890abcdef' not in err, 'a secret must not leak into the error print'


def test_api_call_network_errors_report_without_query(monkeypatch):
    for exc, needle in ((urllib.error.URLError('no route'), 'cannot reach'),
                        (http.client.RemoteDisconnected('closed'), 'connection dropped')):
        _stub_transport(monkeypatch, exc=exc)
        parsed, err = slack_api_call('auth.test', token='xoxc-1234567890abcdef', token_in_body='')
        assert parsed is None and needle in err
        assert '?' not in err and 'xoxc-1234567890abcdef' not in err, 'the query with the token is not printed'


def test_api_call_ok_false_is_answer_not_error(monkeypatch):
    _stub_transport(monkeypatch, payload=b'{"ok": false, "error": "ratelimited"}')
    parsed, err = slack_api_call('auth.test')
    assert err is None and parsed == {'ok': False, 'error': 'ratelimited'}


# ————— response parsing —————

def test_parse_payload_json_html_and_raw():
    assert _slack_parse_payload('[1, 2]', 'm') == [1, 2]
    assert _slack_parse_payload('{bad json', 'm') == {'raw': '{bad json'}
    parsed = _slack_parse_payload('<html><head>cf</head></html>', 'auth.test')
    assert parsed['ok'] is False and 'html instead of JSON for auth.test' in parsed['error']
    assert _slack_parse_payload('plain', 'm') == {'raw': 'plain'}


def test_decode_body_deflate_and_passthrough():
    assert _slack_decode_body(zlib.compress(b'{"ok": true}'), 'deflate') == '{"ok": true}'
    assert _slack_decode_body(b'{"ok": true}', 'identity') == '{"ok": true}'


def test_ls_db_path_finds_dir_when_host_named_with_scheme(tmp_path):
    prof, db = _profile_with_ls(tmp_path)
    path, err = _slack_ls_db_path(prof, 'https://app.slack.com')
    assert err is None and path == db


def test_ls_db_path_default_host_finds_real_firefox_dir(tmp_path):
    """The default host `app.slack.com` must build the directory `https+++app.slack.com` —
    as written in SLACK_LS_DB_PATH and in the docstring (`storage/default/https+++<host>`)."""
    prof, db = _profile_with_ls(tmp_path)
    path, err = _slack_ls_db_path(prof, 'app.slack.com')
    assert path == db, err


def test_ls_db_path_reports_missing_storage(tmp_path):
    path, err = _slack_ls_db_path(str(tmp_path), 'app.slack.com')
    assert path is None and 'no localStorage store' in err


def test_scan_blob_reports_missing_data_table(tmp_path, monkeypatch):
    _readonly_in_tmp(monkeypatch, tmp_path)
    _prof, db = _profile_with_ls(tmp_path, with_table=False)
    rows, err = _slack_scan_blob(db)
    assert rows == [] and "has no 'data' table" in err


def test_scan_blob_extracts_tokens_from_json_envelopes(tmp_path, monkeypatch):
    """A BLOB {key,value} with `xoxc-…` inside — the pair ('xoxc', full token); duplicates — once."""
    _readonly_in_tmp(monkeypatch, tmp_path)
    envelope = json.dumps({'key': 'slack-session', 'value': XOX, 'ms': 0}).encode()
    _prof, db = _profile_with_ls(tmp_path, value=envelope)
    rows, err = _slack_scan_blob(db)
    assert err is None
    assert dict(rows) == {'xoxc': XOX}


def test_extract_cookie_firefox_moz_cookies_bytes_decoded(tmp_path, monkeypatch):
    prof = tmp_path / 'profile'
    prof.mkdir()
    calls, conn = _fake_conn(monkeypatch, '/x/cookies.sqlite', row=(b'DVAL\xe9',))
    value, err = slack_extract_cookie(str(prof), 'd', host='app.slack.com')
    assert (value, err) == ('DVALé', None)
    assert calls == [('SELECT value FROM "moz_cookies" WHERE "host"=? AND name=?',
                      ('app.slack.com', 'd'))]
    assert conn.closed, 'the connection must close'


def test_extract_cookie_chromium_uses_host_key(tmp_path, monkeypatch):
    prof = tmp_path / 'profile'
    prof.mkdir()
    calls, _conn = _fake_conn(monkeypatch, str(tmp_path / 'Network' / 'Cookies'), row=('XVAL',))
    value, err = slack_extract_cookie(str(prof), 'x')
    assert (value, err) == ('XVAL', None)
    assert calls[0][0] == 'SELECT value FROM "cookies" WHERE "host_key"=? AND name=?'


def test_extract_cookie_absent_is_empty_string_not_error(tmp_path, monkeypatch):
    prof = tmp_path / 'profile'
    prof.mkdir()
    _calls, conn = _fake_conn(monkeypatch, '/x/cookies.sqlite', row=None)
    assert slack_extract_cookie(str(prof), 'ss') == ('', None)
    assert conn.closed


def test_extract_cookie_errors_are_named(tmp_path, monkeypatch):
    assert slack_extract_cookie(str(tmp_path / 'nope'), 'd')[1].startswith('no profile')
    prof = tmp_path / 'profile'
    prof.mkdir()
    monkeypatch.setattr(slack, 'browser_profile_cookies_db', lambda p: '')
    assert 'has no cookies' in slack_extract_cookie(str(prof), 'd')[1]
    _calls, conn = _fake_conn(monkeypatch, '/x/cookies.sqlite', fail=sqlite3.Error('locked'))
    parsed, err = slack_extract_cookie(str(prof), 'd')
    assert parsed is None and 'cannot be read' in err and 'locked' in err
    assert conn.closed


def test_extract_tokens_needs_existing_profile(tmp_path, monkeypatch):
    _no_network_storage(monkeypatch, ([], None))
    assert slack_extract_tokens(str(tmp_path / 'nope'), tmp_dir=str(tmp_path / 'ro')) == \
        ({}, f"no profile: {tmp_path / 'nope'}")


def test_extract_tokens_no_storage_in_profile(tmp_path, monkeypatch):
    _no_network_storage(monkeypatch, ([], None))
    (tmp_path / 'profile').mkdir()
    tokens, err = slack_extract_tokens(str(tmp_path / 'profile'), cookie_names=(),
                                       tmp_dir=str(tmp_path / 'ro'))
    assert tokens == {} and 'no localStorage store' in err


def test_extract_tokens_merges_blob_and_cookie_values(tmp_path, monkeypatch):
    _profile_with_ls(tmp_path)
    _no_network_storage(monkeypatch, ([('xoxc', XOX)], None))
    monkeypatch.setattr(slack, 'slack_extract_cookie',
                        lambda prof, name, host, tmp: ({'d': 'DVAL'}.get(name, ''), None))
    tokens, err = slack_extract_tokens(str(tmp_path / 'profile'), host='https://app.slack.com',
                                       cookie_names=('d', 'b'), tmp_dir=str(tmp_path / 'ro'))
    assert err is None and tokens == {'xoxc': XOX, 'd': 'DVAL'}


def test_extract_tokens_cookie_overrides_blob_value(tmp_path, monkeypatch):
    _profile_with_ls(tmp_path)
    _no_network_storage(monkeypatch, ([('d', 'from-blob')], None))
    monkeypatch.setattr(slack, 'slack_extract_cookie', lambda *a: ('from-cookie', None))
    tokens, err = slack_extract_tokens(str(tmp_path / 'profile'), host='https://app.slack.com',
                                       cookie_names=('d',), tmp_dir=str(tmp_path / 'ro'))
    assert err is None and tokens == {'d': 'from-cookie'}


def test_extract_tokens_lists_all_misses(tmp_path, monkeypatch):
    _profile_with_ls(tmp_path)
    _no_network_storage(monkeypatch, ([], None))
    monkeypatch.setattr(slack, 'slack_extract_cookie', lambda *a: ('', None))
    tokens, err = slack_extract_tokens(str(tmp_path / 'profile'), host='https://app.slack.com',
                                       cookie_names=('d', 'b'), tmp_dir=str(tmp_path / 'ro'))
    assert tokens == {}
    assert "cookie 'd' not found" in err and "cookie 'b' not found" in err


def test_extract_tokens_blob_error_propagates(tmp_path, monkeypatch):
    _profile_with_ls(tmp_path)
    _no_network_storage(monkeypatch, (None, 'copy not made'))
    assert slack_extract_tokens(str(tmp_path / 'profile'), host='https://app.slack.com',
                                cookie_names=(), tmp_dir=str(tmp_path / 'ro')) == \
        ({}, 'copy not made')


# ————— transport: no parsing — builds the request and smells of error —————

class _Headers:
    def __init__(self, d):
        self._d = d

    def get(self, key, default=''):
        return self._d.get(key, default)


class _Response:
    """Response of the urllib stub: body as on the wire, headers as in curl -v."""

    def __init__(self, payload, hdrs):
        self._payload = payload
        self.headers = _Headers(hdrs)

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class _Opener:
    """opener.open sends nothing: the Request and timeout are written to seen, exc — when set."""

    def __init__(self, seen, payload, hdrs, exc):
        self._seen, self._payload, self._hdrs, self._exc = seen, payload, hdrs, exc

    def open(self, request, timeout=None):
        self._seen.append((request, timeout))
        if self._exc:
            raise self._exc
        return _Response(self._payload, self._hdrs)


def _stub_transport(monkeypatch, payload=b'{"ok": true}', headers=None, exc=None):
    seen = []
    monkeypatch.setattr(urllib.request, 'build_opener',
                        lambda *a, **k: _Opener(seen, payload, dict(headers or {}), exc))
    return seen


# ————— browser profile: localStorage and cookies —————

def _profile_with_ls(tmp_path, host_dir='https+++app.slack.com', with_table=True, value=None):
    """Fake profile: storage/default/<host_dir>/ls/data.sqlite (a real sqlite)."""
    ls_dir = tmp_path / 'profile' / 'storage' / 'default' / host_dir / 'ls'
    ls_dir.mkdir(parents=True)
    db = ls_dir / 'data.sqlite'
    conn = sqlite3.connect(db)
    if with_table:
        conn.execute('CREATE TABLE data (key TEXT PRIMARY KEY, value BLOB)')
        if value is not None:
            conn.execute('INSERT INTO data VALUES (?, ?)', ('slack-session', sqlite3.Binary(value)))
    else:
        conn.execute('CREATE TABLE other (key TEXT)')
    conn.commit()
    conn.close()
    return str(tmp_path / 'profile'), str(db)


def _readonly_in_tmp(monkeypatch, tmp_path):
    """sqlite3_ read-only copies — in tmp_path: the default /tmp/.clacoto-sqlite must not be written."""
    monkeypatch.setattr(slack, 'sqlite3_connect_readonly',
                        lambda db, tmp_dir=None: sqlite3_mod.sqlite3_connect_readonly(
                            db, str(tmp_path / 'ro')))


def _fake_conn(monkeypatch, db_returned, row=None, fail=None):
    """sqlite3_connect_readonly -> (conn, None) with a stub cursor; returns the SQL log."""
    calls = []
    conn = _FakeConn(_Cursor(calls, row, fail))
    monkeypatch.setattr(slack, 'sqlite3_connect_readonly', lambda db, tmp=None: (conn, None))
    monkeypatch.setattr(slack, 'browser_profile_cookies_db', lambda prof: db_returned)
    return calls, conn


class _Cursor:
    def __init__(self, calls, row, fail):
        self._calls, self._row, self._fail = calls, row, fail

    def execute(self, sql, params=()):
        self._calls.append((sql, params))
        if self._fail:
            raise self._fail

    def fetchone(self):
        return self._row


class _FakeConn:
    closed = False

    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def close(self):
        self.closed = True


# ————— slack_extract_tokens: the whole flow, stores are stubs —————

def _no_network_storage(monkeypatch, scan_rows):
    monkeypatch.setattr(slack, '_slack_scan_blob', lambda tmp: scan_rows)
