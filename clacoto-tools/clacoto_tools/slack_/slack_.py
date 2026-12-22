"""
Slack web client (api.slack.com/api/*) for a managed browser's session: token extraction, RPC replay.

Search: slack web api without the browser, replay slack rpc with the session token, slack cookies from a managed profile
Documentation: slack_session

"The login happened in the managed Firefox, but the agent visits the site with its own HTTP
client: a fetch from the browser console is useless (CSP makes `fetch` in console-eval never
resolve, and from Python it is 403 cf-mit — Cloudflare)" — the way in: pull the session tokens
out of the profile off the disk and replay the RPC with the same client. Tokens and session
cookies are secrets: no more than 10 characters of a value in prints and dumps, full values
only in 0600 files and in call arguments.

Firefox stores (`data` BLOBs in `storage/default/https+++app.slack.com/ls/data.sqlite`,
cookies in `cookies.sqlite`) are read from read-only copies (see `sqlite3_/sqlite3_.py`);
the BLOB "data" is a JSON envelope `{key, value, ms, db, dbf, pk}` (type 2), value sits as
raw bytes and `typeof(value)` lies "text", so value is sliced out by regex over the raw bytes
of the read-only copy.
"""
import gzip
import http.client
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import zlib

from clacoto_tools.browser.browser_profile import browser_profile_cookies_db
from clacoto_tools.sqlite3_.sqlite3_ import sqlite3_connect_readonly, sqlite3_readonly_copy

# ── constants ──

SLACK_API_BASE = 'https://api.slack.com/api'  # api.slack.com/api/<method>, NOT slack.com
SLACK_WEB_BASE = 'https://slack.com'  # Origin/Referer of the managed browser
SLACK_TOKEN_DIR = '/tmp/.clacoto-slack'  # token box directory; directory 0700, files 0600
SLACK_TOKEN_DIR_MODE = 0o700
SLACK_TOKEN_FILE = 'tokens'  # token file name inside the directory
SLACK_TOKEN_MODE = 0o600
SLACK_TOKEN_PREFIX_LEN = 10  # "truncate a value to <=10 characters"
SLACK_TMP_DIR = '/tmp/.clacoto-slack-profile'  # read-only copies of the stores
SLACK_TOKEN_KEYS = ('xoxc', 'xoxb', 'xoxp', 'xoxa', 'xoxe', 'xoxd', 'd', 'b', 'x', 'ss')
SLACK_LS_DB_PATH = 'storage/default/https+++app.slack.com/ls/data.sqlite'
SLACK_COOKIE_NAMES = ('d', 'b', 'x', 'ss')  # session cookie names in cookies.sqlite
SLACK_SECRET_VALUE_RE = re.compile(
    r'(?P<secret>\b(?:xox[a-z]-[A-Za-z0-9\-]{16,}|(?:dc|hc|ct|ssda|ss)-[A-Za-z0-9.\-_]{16,}'
    r'|[dbxs]{1,2}=\d{10,}-[A-Za-z0-9]{8,}))')

# ── public API of the module ──


def slack_token_prefix(token: str, length: int = SLACK_TOKEN_PREFIX_LEN) -> str:
    """Secret prefix for prints/dumps: at most the first `length` characters.

    Search: secret prefix for prints and dumps, at most the first characters of a token, show a token without showing it
    """
    if not isinstance(token, str):
        return ''
    return token[:length]


def slack_extract_tokens(profile_dir: str, host: str = 'app.slack.com',
                         cookie_names: 'tuple | list' = SLACK_COOKIE_NAMES,
                         tmp_dir: str = SLACK_TMP_DIR) -> tuple:
    """Extract the managed browser's session tokens from a persistent profile.

    Search: extract slack session tokens from a browser profile, get slack cookies from the managed firefox, token extraction from a logged in profile

    "Logins are not written to bookmarks and `auth-cookie` is not in bookmarks either, and
    `xoxc-…` is a BLOB «data» (type 2) in `storage/default/https+++app.slack.com/ls/data.sqlite`,
    keys in a JSON envelope {key,value,ms,db,dbf,pk}; typeof(value) lies 'text'" — so value is
    sliced out by regex over the raw bytes of the read-only copy.

    Args:
        profile_dir: persistent-profile directory (`launchPersistentContext(USER_FIREFOX, ...)`).
        host: site host in the `storage/default/https+++<host>` path.
        cookie_names: cookie names (`d`,`b`,`x`,`ss`) or () — BLOB scan only.
        tmp_dir: read-only copies directory.

    Returns:
        ({'xoxc'|'xoxd'|'xoxa'|'xoxb'|'xoxe'|'d'|'b'|'x'|'ss': 'full token'}, None)
        — full tokens in the returned dict; into a print/dump — only
        slack_token_prefix(); or ({}, 'error text').
    """
    if not os.path.isdir(profile_dir):
        return {}, f'no profile: {profile_dir}'
    if not os.path.isdir(tmp_dir):
        try:
            os.makedirs(tmp_dir, mode=SLACK_TOKEN_DIR_MODE, exist_ok=True)
        except OSError as err:
            return {}, f'directory {tmp_dir} not created: {err}'
    tokens = {}
    misses = []
    ls_db, err = _slack_ls_db_path(profile_dir, host)
    if ls_db is None:
        return {}, err
    tmp, err = sqlite3_readonly_copy(ls_db, tmp_dir)
    if tmp is None:
        return {}, f'localStorage store cannot be copied read-only ({ls_db}): {err}'
    rows, err = _slack_scan_blob(tmp)
    if rows is None:
        return {}, err
    for kind, value in rows:
        tokens[kind] = value
    for name in cookie_names:
        found, err = slack_extract_cookie(profile_dir, name, host, tmp_dir)
        if found is None:
            return {}, err
        if found:
            tokens[name] = found
        else:
            misses.append(f"cookie {name!r} not found")
    if not tokens:
        return {}, '; '.join(misses) if misses else f'no tokens in the profile: {ls_db}'
    return tokens, None


def slack_extract_cookie(profile_dir: str, name: str, host: str = 'app.slack.com',
                         tmp_dir: str = SLACK_TMP_DIR) -> tuple:
    """Read a session cookie `d`/`b`/`x`/`ss` (value as raw bytes in moz_cookies/cookies).

    Search: read one slack cookie value, d b x ss cookie from moz cookies, raw session cookie of the browser profile

    Args:
        profile_dir: persistent-profile directory.
        name: cookie name (`d`, `b`, `x`, `ss`).
        host: site host.
        tmp_dir: read-only copy directory.

    Returns:
        (cookie value, None) or (None, 'error text'); ('', None) — no such cookie.
    """
    if not os.path.isdir(profile_dir):
        return None, f'no profile: {profile_dir}'
    db = browser_profile_cookies_db(profile_dir)
    if not db:
        return None, (f'profile {profile_dir} has no cookies '
                      f'(neither cookies.sqlite nor Network/Cookies)')
    conn, err = sqlite3_connect_readonly(db, tmp_dir)
    if conn is None:
        return None, f'cookie store cannot be read ({db}): {err}'
    try:
        cur = conn.cursor()
        if os.path.basename(db) == 'cookies.sqlite':  # Firefox: moz_cookies(host)
            table, host_col = 'moz_cookies', 'host'
        else:  # Chromium: cookies(host_key)
            table, host_col = 'cookies', 'host_key'
        cur.execute(f'SELECT value FROM "{table}" WHERE "{host_col}"=? AND name=?',
                    (host, name))
        row = cur.fetchone()
        if not row:
            return '', None
        return (row[0].decode('latin-1') if isinstance(row[0], bytes)
                else str(row[0] or '')), None
    except Exception as err:
        return None, f'cookie store cannot be read ({db}): {err}'
    finally:
        conn.close()


def slack_token_save(tokens: dict, directory: str = SLACK_TOKEN_DIR,
                     force: bool = False) -> tuple:
    """Save tokens as a 0600 file (directory 0700) — "passwords/API keys do not go into a dump".

    Search: save slack tokens to a private file, tokens with owner only permissions, keep session tokens off the dump

    Args:
        tokens: {'xoxc': 'xoxc-…', 'd': '…'} — full values (secrets).
        directory: token box directory.
        force: overwrite an existing file.

    Returns:
        (path, None) or (None, 'error text').
    """
    if not tokens:
        return None, 'empty token set'
    bad = [key for key, value in tokens.items() if not value or not isinstance(value, str)]
    if bad:
        return None, f'empty or non-string values for keys: {", ".join(sorted(bad))}'
    try:
        os.makedirs(directory, mode=SLACK_TOKEN_DIR_MODE, exist_ok=True)
    except OSError as err:
        return None, f'directory {directory} not created: {err}'
    path = os.path.join(directory, SLACK_TOKEN_FILE)
    if os.path.exists(path) and not force:
        return None, f'{path} already exists: force=True or another directory'
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, SLACK_TOKEN_MODE)
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(''.join(f'{key}={value}\n' for key, value in sorted(tokens.items())))
    except OSError as err:
        return None, f'token file not written ({path}): {err}'
    return path, None


def slack_token_load(directory: str = SLACK_TOKEN_DIR) -> tuple:
    """Read the saved tokens (0600 file): {prefix key: full token}.

    Search: read saved slack tokens, token file to a dictionary, load the stored session tokens

    Returns full values: into a print/dump — only slack_token_prefix().

    Args:
        directory: token box directory.

    Returns:
        (tokens, None) or (None, 'error text').
    """
    path = os.path.join(directory, SLACK_TOKEN_FILE)
    if not os.path.isfile(path):
        return None, f'no token file: {path} (run slack_token_save or --extract first)'
    try:
        tokens = {}
        for line in open(path, 'r', encoding='utf-8').read().splitlines():
            if '=' in line and line.split('=', 1)[0].strip() in SLACK_TOKEN_KEYS:
                key, value = line.split('=', 1)
                tokens[key.strip()] = value
        if not tokens:
            return None, f'{path} has no "<key>=<value>" lines'
        return tokens, None
    except OSError as err:
        return None, f'token file cannot be read ({path}): {err}'


def slack_api_call(method: str, token: str = '', params: dict = None,
                    d_cookie: str = '', b_cookie: str = '', x_cookie: str = '',
                    ss_cookie: str = '', base: str = SLACK_API_BASE, token_in_body: str = 'token',
                    timeout: int = 30) -> tuple:
    """Call a Slack RPC with our own HTTP client (the browser is useless: CSP fetch + Cloudflare 403).

    Search: call a slack rpc with our own http client, slack method with token and cookies, slack api without the browser fetch

    "Slack parameters in the query string + the token in the JSON body (otherwise
    `missing required field: channel`); Content-Type without `;charset=utf-8` gives
    `invalid_json`" — plus `Authorization: Bearer`, `token` in the body and the
    `d=`/`b=` cookies in a single call; `latest=true`+`inclusive=true` and `oldest` in params.

    Args:
        method: method name (`conversations.history`) — goes into the URL.
        token: session token (`xoxc-…`); empty — request without a token.
        params: {'oldest': '1754640000.000000', 'latest': 'true', 'inclusive': 'true',
            'channel': 'C0123456789', 'limit': '200'} — go into the query string.
        d_cookie, b_cookie, x_cookie, ss_cookie: session cookie values.
        base: base URL; '' — SLACK_API_BASE.
        token_in_body: token key name in the JSON body; '' — token only in the header.
        timeout: connect timeout, seconds.

    Returns:
        (parsed, None) — parsed dict|str (ok:false is also in parsed, err None);
        or (None, 'error text with the response body').
    """
    if not method or method.startswith('http'):
        return None, f'method must be a name (conversations.history), not a URL: {method!r}'
    base = base or SLACK_API_BASE
    url = f'{base.rstrip("/")}/{method.strip("/")}'
    query = {key: str(value) for key, value in (params or {}).items()}
    if token and not token_in_body:
        query['token'] = token  # token only in the query: same "missing required field" pattern
    url_full = url + ('?' + urllib.parse.urlencode(query) if query else '')
    body = {key: str(value) for key, value in (params or {}).items()}
    if token and token_in_body:
        body[token_in_body] = token
    headers = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20231130 '
                             'Firefox/121.0', 'Accept': 'application/json, text/plain, */*',
               'Accept-Language': 'en-US,en;q=0.5', 'Accept-Encoding': 'gzip, deflate',
               'DNT': '1', 'Sec-DNT': ':1', 'Origin': SLACK_WEB_BASE,
               'Referer': f'{SLACK_WEB_BASE}/', 'Sec-Fetch-Dest': 'empty',
               'Sec-Fetch-Mode': 'cors', 'Sec-Fetch-SameSite': 'none',
               'Sec-Fetch-Store': 'network', 'Priority': 'u=0',
               'Accept-Domain': SLACK_WEB_BASE[8:], 'Connection': 'keep-alive',
               'Content-Type': 'application/json;charset=utf-8'}
    if token and token_in_body:
        headers['Authorization'] = f'Bearer {token}'
    pairs = [f'{name}={value}' for name, value in (('d', d_cookie), ('b', b_cookie),
                                                   ('x', x_cookie), ('ss', ss_cookie)) if value]
    if pairs:
        headers['Cookie'] = '; '.join(pairs)
    request = urllib.request.Request(url_full, data=(json.dumps(body).encode('utf-8')
                                                   if (body or token) else None),
                                     method='POST' if (body or token) else 'GET',
                                     headers=headers)
    try:
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler,
                                             urllib.request.HTTPHandler)
        with opener.open(request, timeout=timeout) as response:
            payload = _slack_decode_body(response.read(),
                                         response.headers.get('Content-Encoding', ''))
    except urllib.error.HTTPError as err:
        try:
            detail = err.read().decode('utf-8', 'ignore')[:240]
        except OSError:
            detail = str(err)[:240]
        return None, (f'{method} -> HTTP {err.code}: {detail} (common cause: the token/cookies '
                      f'are neither in the body nor in the query — see the docstring)')
    except urllib.error.URLError as err:
        return None, (f'{method} -> cannot reach {url_full.split("?")[0]}: '
                      f'{getattr(err, "reason", err)}')
    except (http.client.HTTPException, OSError) as err:
        return None, f'{method} -> connection dropped at {url_full.split("?")[0]}: {err}'
    return _slack_parse_payload(payload, method), None


# ── implementation details ──


def _slack_ls_db_path(profile_dir: str, host: str) -> tuple:
    """Find the host's `ls/data.sqlite` in the profile (storage/default, permanent, temporary).

    The directory is named by scheme: Firefox stores the scheme-less host (`app.slack.com`)
    as `https+++app.slack.com` — Slack localStorage only exists over https.
    """
    host_dir = host.replace('://', '+++') if '://' in host else f'https+++{host}'
    for root in ('storage/default', 'storage/permanent', 'storage/temporary'):
        path = os.path.join(profile_dir, root, host_dir, 'ls', 'data.sqlite')
        if os.path.isfile(path):
            return path, None
    return None, (f'profile {profile_dir} has no localStorage store '
                  f'({SLACK_LS_DB_PATH} was expected)')


def _slack_scan_blob(tmp_db: str) -> tuple:
    """Raw scan of the read-only localStorage copy: [(name, full token), …] without duplicates.

    The key name is the token prefix (`xoxc-`, `d=`…); full tokens reach the outside only
    through slack_extract_tokens(); into a print — slack_token_prefix().
    """
    conn, err = sqlite3_connect_readonly(tmp_db)
    if conn is None:
        return None, f'read-only localStorage copy cannot be read ({tmp_db}): {err}'
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND lower(name)='data'")
        if not cur.fetchone():
            return [], f"{tmp_db} has no 'data' table (the localStorage store)"
        cur.execute('SELECT key, value FROM data')
        found = {}
        for _key, value in cur.fetchall():
            # the regex is a string one: localStorage BLOBs arrive as bytes — decode them
            text = value.decode('latin-1', 'ignore') if isinstance(value, (bytes, bytearray)) \
                else str(value or '')
            for match in SLACK_SECRET_VALUE_RE.finditer(text):
                secret = match.group('secret')
                head = secret.partition('=')[0] if '=' in secret[:3] else secret[:4]
                found.setdefault(head, secret)
        return list(found.items()), None
    except Exception as err:
        return None, f'read-only localStorage copy cannot be read ({tmp_db}): {err}'
    finally:
        conn.close()


def _slack_decode_body(raw: bytes, encoding: str) -> str:
    """Response body to text: the headers ask for gzip/deflate — urllib does not unpack itself."""
    encoding = (encoding or '').lower()
    if encoding == 'gzip' or raw[:2] == b'\x1f\x8b':
        raw = gzip.decompress(raw)
    elif encoding == 'deflate':
        raw = zlib.decompress(raw)
    return raw.decode('utf-8', 'ignore')


def _slack_parse_payload(payload: str, method: str) -> object:
    """Parse the response: JSON (ok:false — also data, err None) or an html stub."""
    if payload[:1] in ('{', '['):
        try:
            return json.loads(payload)
        except ValueError:
            pass
    if '<html' in payload[:200].lower():
        return {'ok': False, 'error': f'html instead of JSON for {method}: {payload[:200]}'}
    return {'raw': payload}


def _slack_cli(argv=None) -> int:
    """CLI entry: `extract` saves the token box, `extract`/`token` print only prefixes."""
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('extract', 'token', 'call'), help='what to show')
    _P.add_argument('--profile', default=os.path.join(SLACK_TOKEN_DIR, 'profile'),
                    help=f'persistent profile (by default {SLACK_TOKEN_DIR}/profile)')
    _P.add_argument('--host', default='app.slack.com', help='host in the store paths')
    _P.add_argument('--dir', default=SLACK_TOKEN_DIR,
                    help=f'token box directory (file {SLACK_TOKEN_FILE}, 0600)')
    _P.add_argument('--method', default='', help='RPC method for call')
    _P.add_argument('--params', nargs='*', default=None, metavar='KEY=VALUE',
                    help='parameters into the query string')
    _C = _P.parse_args(argv)
    if _C.cmd in ('extract', 'token'):
        if _C.cmd == 'extract':
            _tokens, _err = slack_extract_tokens(_C.profile, host=_C.host, tmp_dir=_C.dir)
            if _tokens and not _err:
                _saved, _save_err = slack_token_save(_tokens, _C.dir, force=True)
                if _saved is None:
                    print(f'error: {_save_err}', file=sys.stderr)
                    return 1
        else:
            _tokens, _err = slack_token_load(_C.dir)
        if not _tokens and _err:
            print(f'error: {_err}', file=sys.stderr)
            return 1
        for _name in sorted(_tokens or {}):
            print(f'{_name:<6} = {_tokens[_name][:SLACK_TOKEN_PREFIX_LEN]!r}… '
                  f'({len(_tokens[_name])} chars)')
    else:
        if not _C.method:
            print('error: call needs --method', file=sys.stderr)
            return 1
        _tokens, _err = slack_token_load(_C.dir)
        if _tokens is None:
            print(f'error: {_err}', file=sys.stderr)
            return 1
        _params = dict(p.split('=', 1) for p in (_C.params or []))
        _body, _err = slack_api_call(_C.method, token=_tokens.get('xoxc', ''), params=_params,
                                     d_cookie=_tokens.get('d', ''), b_cookie=_tokens.get('b', ''),
                                     x_cookie=_tokens.get('x', ''), ss_cookie=_tokens.get('ss', ''),
                                     timeout=30)
        if _body is None or (isinstance(_body, dict) and _body.get('ok') is False):
            print(f'error: {_err or _body}', file=sys.stderr)
            return 1
        print(json.dumps(_body, ensure_ascii=False)[:4000])
    return 0


if __name__ == '__main__':
    raise SystemExit(_slack_cli())
