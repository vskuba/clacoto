"""
Sites' private APIs under a managed browser's session: extracting secrets from stores, replaying RPC.

Search: site private api replay from a browser session, tokens out of browser stores, call the rpc bypassing the browser
Documentation: media_web_rpc

"Logged in in the browser, but the agent cannot: a fetch from the browser's console is
useless — CSP, and from Python — 403 (cf-mit, Cloudflare)" — the entry: a raw scan of
leveldb .log and profile stores, and the same secret into one's own HTTP client. Logins in
bookmarks are not written to LocalStorage/IndexedDB, and "the token in a BLOB's value lies
as raw bytes, typeof(value) lies 'text'" — JSON parsing does not read such Blob's, because a
Blob is not JSON; which is why the scan is bytewise.

"A fetch() in a page from a Python script is useless — CORS" and "I need to call someone
else's RPC from my own HTTP client" — web_rpc_call: the other side's RPC parameters go into
the query string ("parameters in the query string + the token in the JSON body", otherwise
`missing required field: channel`), and the token — into the query, the body, and the
`Authorization: Bearer` header — as the method dictates.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from clacoto_tools.browser.browser_profile import browser_profile_cookies_db, browser_profile_extract, browser_profile_cookies_read
from clacoto_tools.sqlite3_.sqlite3_ import sqlite3_readonly_copy, sqlite3_localstorage_read

# ── constants ──

# the slack token classes: without `c` (xoxc-, the sessional one from the web client) the
# scan did not catch the token its own docstring calls for in web_rpc_call
WEB_RPC_SECRET_PATTERNS = (rb'xox[abprdec]-[A-Za-z0-9\-]{16,}',
                           rb'(?:dc-|hc-|ct-|ssda-|ss-)[A-Za-z0-9.\-_]{16,}',
                           rb'[?&"](?:d|b|x|ss)=\d{10,}-[A-Za-z0-9]{8,}',
                           rb'[Bb]earer\s+[A-Za-z0-9._\-]{16,}')  # "the token lies in the value as raw bytes"
WEB_RPC_LEVELDB_FILES = ('LOG', 'LOG-OLD', 'MANIFEST-000003')  # .log/.ldb of foreign stores
WEB_RPC_TMP_DIR = '/tmp/.clacoto-web-rpc'  # the directory of read-only store copies

# ── the module's public API ──


def web_rpc_extract_secret(path: str, patterns: tuple = WEB_RPC_SECRET_PATTERNS,
                           value_prefix_len: int = 10, tmp_dir: str = WEB_RPC_TMP_DIR) -> tuple:
    """A raw scan of browser stores: find sessional tokens as raw bytes, without CSP/CORS.

    Search: find session tokens in browser stores, raw scan for login cookies and tokens, where does the browser keep the session

    "The token in a BLOB's value lies as raw bytes, typeof() lies 'text' — JSON parsing
    does not read a Blob" — which is why the scan is bytewise, not JSON-y; path — a file
    (.log, data.sqlite), a leveldb directory or a persistent profile's root.

    Args:
        path: a store's file, a leveldb directory or a profile's directory.
        patterns: the secrets' regexes (bytes); an empty tuple — do not scan.
        value_prefix_len: how many value characters to return (do not breed secrets).
        tmp_dir: the directory for read-only copies.

    Returns:
        ([{'file', 'key', 'offset', 'length', 'value_prefix'}], None) — full tokens are
        not laid outside; or (None, 'error text').
    """
    if not os.path.exists(path):
        return None, f'no path: {path}'
    found = []
    for target in _web_rpc_secret_targets(path):
        is_store = os.path.basename(target) in ('data.sqlite', 'idb', 'data-v3.sqlite',
                                                'cookies.sqlite', 'Cookies', 'Cookies-journal')
        if is_store:
            rows, err = _web_rpc_scan_store(target, patterns, value_prefix_len, tmp_dir)
        else:
            rows, err = _web_rpc_scan_raw(target, patterns, value_prefix_len)
        if rows is None:
            return None, err
        for row in rows:
            row['file'] = target
            found.append(row)
    return found, None


def web_rpc_extract_localstorage(profile_dir: str, origin: str = '', key_prefix: str = '',
                                  tmp_dir: str = WEB_RPC_TMP_DIR) -> tuple:
    """Pull kv out of a profile's localStorage (a raw scan of BLOB's; the data — in sqlite3_).

    Search: pull kv out of localstorage, browser localstorage dump for the site, saved app state from the profile

    Args:
        profile_dir: the persistent profile's directory.
        origin: the site's host in the storage/default/https+++<host> path; '' — the first origin.
        key_prefix: keep only the keys starting with it ('xoxc-', 'ct-'); empty — all.
        tmp_dir: the directory for read-only copies.

    Returns:
        ({key: value}, None) or (None, 'error text').
    """
    if origin:
        origin_dir = origin
        if '://' in origin:
            origin_dir = origin.replace('://', '+++')
        elif '+++' not in origin:
            origin_dir = 'https+++' + origin
        ls_db = os.path.join(profile_dir, 'storage', 'default',
                             origin_dir, 'ls', 'data.sqlite')
        if not os.path.isfile(ls_db):
            return None, f'origin {origin!r} has no storage at {ls_db}'
    else:
        ls_db, err = _web_rpc_first_localstorage(profile_dir)
        if ls_db is None:
            return None, err
    kv, err = sqlite3_localstorage_read(ls_db)
    if err:
        return None, err
    if key_prefix:
        kv = {k: v for k, v in kv.items() if k.startswith(key_prefix)}
    return kv, None


def web_rpc_extract_cookies(profile_dir: str, names: tuple = ('d', 'b', 'x', 'ss'),
                            tmp_dir: str = WEB_RPC_TMP_DIR) -> tuple:
    """Pull the profile's cookies (moz_cookies for Firefox, host_key for Chromium).

    Search: pull cookies out of the browser profile, cookies of a logged in firefox or chrome, cookie dump for replay

    Args:
        profile_dir: the persistent profile's directory.
        names: the cookie names; empty — all.
        tmp_dir: the directory for read-only copies.

    Returns:
        ([{'name', 'host', 'value_prefix'}], None) or (None, 'error text').
    """
    db = _web_rpc_cookies_db(profile_dir)
    if not db:
        return None, f'the profile has no cookies (cookies.sqlite/Cookies): {profile_dir}'
    return browser_profile_cookies_read(db, names, tmp_dir)


def web_rpc_call(url: str, token: str = '', cookies: dict = None, params: dict = None,
                 method: str = 'POST', json_body: dict = None, token_in_body_key: str = 'token',
                 origin: str = 'https://app.slack.com', referer: str = 'https://app.slack.com/',
                 timeout: int = 30) -> tuple:
    """Call someone else's RPC from one's own HTTP client, bypassing the browser: query+body+cookies.

    Search: replay the site rpc from an http client, call the api with browser cookies, fetch from console as a python call

    "The other side's RPC parameters go into the query string + the token in the JSON body
    (otherwise `missing required field: channel`); a Content-Type without `charset=utf-8`
    gives `invalid_json`; `latest=true` without `oldest` — `invalid_ts_latest`" — all
    accounted for. `token_in_body_key=''` — the token goes into the `Authorization: Bearer`
    header.

    Args:
        url: the method's base URL (…/api/conversations.history).
        token: the sessional token (xoxc-…); into the body/header by token_in_body_key.
        cookies: {'d': …, 'b': …} — go into the Cookie header and into the body by names.
        params: the method's parameters — go into the query string; POST repeats them in the body.
        method: 'POST' or 'GET'.
        json_body: the JSON body; None — assemble from params+cookies+token.
        token_in_body_key: the token key's name in the body ('' — do not lay it, lay it in Bearer).
        origin, referer: the Origin/Referer headers (the web client demands them).
        timeout: the connect timeout, sec.

    Returns:
        (parsed, None) — parsed dict|str; or (None, 'error text with the answer body').
    """
    query = {k: str(v) for k, v in (params or {}).items()}
    if method.upper() == 'GET' and token:
        query = {'token': token, **query}
    url_full = url + ('?' + urllib.parse.urlencode(query) if query else '')
    body = dict(json_body or {})
    if method.upper() == 'POST':
        body = body or dict(params or {})
        if token_in_body_key and token:
            body[token_in_body_key] = token
        for name, value in (cookies or {}).items():
            if value:
                body[name] = value
    headers = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20231130 Firefox/121.0',
               'Accept': '*/*', 'Accept-Language': 'en-US,en;q=0.5',
               'Accept-Encoding': 'gzip, deflate', 'DNT': '1',
               'Origin': origin, 'Referer': referer or origin}
    if not token_in_body_key and token:
        headers['Authorization'] = f'Bearer {token}'
    if cookies:
        headers['Cookie'] = '; '.join(f'{k}={v}' for k, v in cookies.items() if v)
    raw = None
    if method.upper() == 'POST':
        raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json;charset=utf-8'  # without charset — invalid_json
    request = urllib.request.Request(url_full, data=raw, method=method.upper(), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode('utf-8', 'ignore')
    except urllib.error.HTTPError as err:
        return None, f'{method} {url_full.split("?")[0]} -> HTTP {err.code}: ' \
                     f'{err.read().decode("utf-8", "ignore")[:240]}'
    except urllib.error.URLError as err:
        return None, f'{method} {url_full.split("?")[0]} -> unreachable: {err.reason}'
    except OSError as err:
        return None, f'{method} {url_full.split("?")[0]} -> connection break: {err}'
    try:
        parsed = json.loads(payload)
        if isinstance(parsed, dict) and parsed.get('ok') is False:
            return parsed, f'the site answered ok=false: {str(parsed.get("error"))[:160]}'
        return parsed, None
    except ValueError:
        return payload, None



# ── implementation details ──


def _web_rpc_secret_targets(path: str) -> list:
    """Collect the raw scan's target files: leveldb/.log/data.sqlite next to path or from the profile."""
    if os.path.isfile(path):
        return [path]
    targets = []
    for walk_root, dirs, files in os.walk(path):
        for name in sorted(files):
            if name.startswith('LOG') or name.startswith('MANIFEST-') or name.endswith('.ldb') \
                    or name in WEB_RPC_LEVELDB_FILES or name in ('data.sqlite', 'idb', 'data-v3.sqlite') \
                    or name in ('cookies.sqlite', 'Cookies') or name.endswith('cookies.sqlite'):
                targets.append(os.path.join(walk_root, name))
    return list(dict.fromkeys(targets))


def _web_rpc_scan_raw(target: str, patterns: tuple, value_prefix_len: int) -> tuple:
    """The raw scan of one file: regexes over raw bytes, finds with a trimmed value."""
    try:
        blob = open(target, 'rb').read()
    except OSError as err:
        return None, f'the store is unreadable ({target}): {err}'
    found = []
    for pattern in patterns:
        for match in re.finditer(pattern, blob):
            found.append({'file': target, 'key': '', 'offset': match.start(),
                          'length': len(match.group(0)),
                          'value_prefix': match.group(0)[:value_prefix_len].decode('utf-8', 'ignore')})
    return found, None


def _web_rpc_scan_store(db_path: str, patterns: tuple, value_prefix_len: int,
                        tmp_dir: str) -> tuple:
    """The raw scan of a sqlite store: a copy into tmp, regexes over raw bytes (see sqlite3_)."""
    tmp_path, err = sqlite3_readonly_copy(db_path, tmp_dir)
    if tmp_path is None:
        return None, err
    found, err = _web_rpc_scan_raw(tmp_path, patterns, value_prefix_len)
    if found is None:
        return None, err
    for row in found:
        row['key'] = ''  # a BLOB's key is at the Blob's start — see sqlite3_blob_scan
        row['file'] = db_path
    return found, None


def _web_rpc_first_localstorage(profile_dir: str) -> tuple:
    """The profile's first data.sqlite (when the origin is not named): a walk of storage/default/*."""
    default = os.path.join(profile_dir, 'storage', 'default')
    try:
        for origin_dir in sorted(os.scandir(default), key=lambda e: e.path):
            if origin_dir.is_dir() and os.path.isfile(os.path.join(origin_dir.path, 'ls', 'data.sqlite')):
                return os.path.join(origin_dir.path, 'ls', 'data.sqlite'), None
    except OSError as err:
        return None, f'storage/default is unreadable ({default}): {err}'
    return None, f'{default} has no ls/data.sqlite'


def _web_rpc_cookies_db(profile_dir: str) -> str:
    """Find the cookies file in the profile (a pass-through to browser_profile_; the names — there too)."""
    return browser_profile_cookies_db(profile_dir)


if __name__ == '__main__':
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('scan', 'localstorage', 'cookies'), help='what to show')
    _P.add_argument('--path', required=True, help='a profile/leveldb/data.sqlite')
    _P.add_argument('--origin', default='', help='the site host in storage, e.g. app.slack.com')
    _C = _P.parse_args()
    if _C.cmd == 'scan':
        _rows, _err = web_rpc_extract_secret(_C.path)
        if _rows is None:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        for _r in _rows:
            print(f"{_r['file']} [{_r['key'][:48]}] offset={_r['offset']} len={_r['length']} "
                  f"value={_r['value_prefix']!r}…")
    elif _C.cmd == 'localstorage':
        _kv, _err = web_rpc_extract_localstorage(_C.path, _C.origin)
        if _kv is None:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        for _k, _v in sorted(_kv.items()):
            print(f'{_k[:64]:<64} = {_v[:10]}… ({len(_v)}b)')
    else:
        _rows, _err = web_rpc_extract_cookies(_C.path)
        if _rows is None:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        for _r in _rows:
            print(f"{_r['name']:<24} {_r['host']:<28} {_r['value_prefix']!r}…")
    raise SystemExit(0)