"""
Forensics of the on-disk Playwright/Firefox browser persistent profile: sessions, cookies, localStorage.

Search: forensics of an on disk browser profile, sessions cookies localstorage from disk, read a persistent browser profile

"A human logged in in the managed browser → the agent pulls the session out of
the profile and keeps visiting the site as an API client" — this entry is not covered by
`browser/browser_api.py` (that one goes into the Playwright API, while here the profile
is read from disk when the context is already closed or raised outside the pool via
`launchPersistentContext`).

Firefox cookies ("cookies.sqlite", moz_cookies) and Chromium ones ("Cookies",
host_key) lie in one profile but as different files; Firefox localStorage —
in the "data" BLOBs of `storage/default/<origin>/ls/data.sqlite`.
"""
import os
import sqlite3

from clacoto.sqlite3_.sqlite3_ import sqlite3_connect_readonly, sqlite3_localstorage_read, \
    sqlite3_readonly_copy, sqlite3_blob_scan

# ── constants ──

BROWSER_PROFILE_TMP_DIR = '/tmp/.clacoto-browser-profile'  # directory of read-only profile copies
BROWSER_PROFILE_COOKIE_TABLES = (('moz_cookies', 'host'), ('cookies', 'host_key'))
BROWSER_PROFILE_SECRET_PREFIXES = ('xoxc-', 'xoxb-', 'xoxp-', 'xoxa-', 'xoxd-', 'xoxe-',
                                   'xoxs-', 'xoxr-', 'dc-', 'hc-', 'ct-', 'ss-', 'ssda-',
                                   'd=', 'b=', 'x=', 'ss=')  # session-token prefixes

# ── module public API ──


def browser_profile_cookies_db(profile_dir: str) -> str:
    """Find the cookie file in the profile (Firefox storage/.../cookies.sqlite, else Default/Cookies).

    Search: find the cookie file in the profile, locate cookies sqlite, where are the profile cookies

    Public: session cookies (`d`/`b`/`x`/`ss`) are looked for by both media_/web_/web_rpc.py chats and
    slack_/slack_.py — one locator, so as not to breed a duplicate across namespaces.
    """
    for rel in ('storage/default/cookies.sqlite', 'cookies.sqlite', 'Default/Cookies',
                'Default/Network/Cookies', 'Network/Cookies'):
        candidate = os.path.join(profile_dir, rel)
        if os.path.isfile(candidate):
            return candidate
    return ''


def browser_profile_origins(profile_dir: str) -> tuple:
    """List the profile's storages: origins with localStorage and the cookie file.

    Search: list profile storages origins and cookie file, profile storage origins, what origins does the profile hold

    Args:
        profile_dir: the persistent-profile directory (what launchPersistentContext was passed).

    Returns:
        ([{'origin': str, 'localstorage': str|None, 'cookies': str|None}], None)
        or (None, 'error text').
    """
    if not os.path.isdir(profile_dir):
        return None, f'no profile directory: {profile_dir}'
    cookies_db = browser_profile_cookies_db(profile_dir)
    rows = []
    for walk_root, dirs, files in os.walk(os.path.join(profile_dir, 'storage')):
        if 'data.sqlite' in files and os.path.basename(walk_root) == 'ls':
            rows.append({'origin': os.path.basename(os.path.dirname(walk_root)),
                         'localstorage': os.path.join(walk_root, 'data.sqlite'),
                         'cookies': cookies_db or None})
    if not rows:
        rows = [{'origin': '', 'localstorage': None, 'cookies': cookies_db or None}]
    if not any(r['localstorage'] or r['cookies'] for r in rows):
        return None, f'the profile has neither storage/default/*/ls/data.sqlite nor cookies: {profile_dir}'
    return rows, None


def browser_profile_localstorage_read(ls_db_path: str, key_prefix: str = '') -> tuple:
    """Read the localStorage kv map from `ls/data.sqlite` (v10-BLOB or JSON map).

    Search: read localstorage kv from the profile, localstorage from disk, profile localstorage map

    Args:
        ls_db_path: path to `data.sqlite`.
        key_prefix: keep only keys starting with this ('xoxc-', 'ct-'); empty — all.

    Returns:
        ({key: value}, None) or (None, 'error text').
    """
    kv, err = sqlite3_localstorage_read(ls_db_path)
    if err:
        return None, err
    if key_prefix:
        kv = {k: v for k, v in kv.items() if k.startswith(key_prefix)}
    return kv, None


def browser_profile_cookies_read(db_path: str, names: tuple = ('d', 'b', 'x', 'ss'),
                                 tmp_dir: str = BROWSER_PROFILE_TMP_DIR) -> tuple:
    """Pull cookies out of `cookies.sqlite` (moz_cookies) or Chromium's "Cookies".

    Search: pull cookies out of the profile db, read cookies from sqlite, profile cookie values

    Args:
        db_path: path to the sqlite file holding cookies.
        names: cookie names; empty — all.
        tmp_dir: directory for the read-only copies.

    Returns:
        ([{'name', 'host', 'value_prefix'}], None) — `value_prefix` cut to
        10 characters; or (None, 'error text').
    """
    conn, err = sqlite3_connect_readonly(db_path, tmp_dir)
    if err:
        return None, err
    try:
        table, col_host = _browser_profile_cookie_schema(conn)
        sql = f'SELECT name, {col_host}, value FROM {table}'
        params = []
        if names:
            sql += f' WHERE name IN ({", ".join("?" for _ in names)})'
            params = list(names)
        rows = [{'name': r[0], 'host': r[1], 'value_prefix': (r[2] or '')[:10]}
                for r in conn.execute(sql, params).fetchall()]
        return rows, None
    except sqlite3.Error as err:
        return None, f'cookies did not read ({db_path}): {err}'
    finally:
        conn.close()


def browser_profile_extract(profile_dir: str, host: str = 'app.slack.com',
                            prefixes: tuple = BROWSER_PROFILE_SECRET_PREFIXES,
                            value_prefix_len: int = 10) -> tuple:
    """Raw byte scan of the profile storages: find session tokens by their prefixes.

    Search: raw byte scan for session tokens by prefix, find tokens in the profile, extract session tokens from disk

    "The Key lies in the Blob as raw bytes at the Blob's start, typeof(value) lies 'text'
    (the data is in the Blob after all)" — JSON parsing does not read such files, because
    a Blob is not JSON; here it is a raw scan with the find cut down to the prefix.

    Args:
        profile_dir: the persistent-profile directory.
        host: the site host in the storage/default/https+++<host> path; '' — all origins.
        prefixes: the value prefixes to look for ('xoxc-', 'd='...).
        value_prefix_len: how many value bytes to show in the report.

    Returns:
        ([{'file', 'table', 'key', 'offset', 'length', 'value_prefix'}], None) —
        full tokens are never put out; or (None, 'error text').
    """
    origins, err = browser_profile_origins(profile_dir)
    if err:
        return None, err
    targets = [r['localstorage'] for r in origins if r['localstorage']
               and (not host or host.replace('://', '+++') in (r['origin'] or ''))]
    targets += [r['cookies'] for r in origins if r['cookies']]
    found, seen = [], set()
    for path in dict.fromkeys(targets):
        if not path or path in seen:
            continue
        seen.add(path)
        for prefix in prefixes:
            rows, serr = sqlite3_blob_scan(path, prefix.encode('utf-8'), tmp_dir=BROWSER_PROFILE_TMP_DIR)
            if serr:
                return None, serr
            for row in rows:
                row['file'] = path
                row['value_prefix'] = row['value_prefix'][:value_prefix_len]
                found.append(row)
    return found, None


def browser_profile_readonly_copy(db_path: str, tmp_dir: str = BROWSER_PROFILE_TMP_DIR) -> tuple:
    """Assemble a read-only copy of a foreign app's DB (threads tmp through; a bridge to sqlite3_).

    Search: read only copy of a foreign app db, copy the profile db safely, readonly bridge to the profile database

    Args:
        db_path: path to the original (possibly locked) file.
        tmp_dir: directory for the copies.

    Returns:
        (copy path, None) or (None, 'error text').
    """
    return sqlite3_readonly_copy(db_path, tmp_dir)


# Deprecated aliases of the former names — the action stood before the object
# (docs/naming_rules.md); the old ones keep answering (registry: clacoto/clacoto_alias.py).
browser_profile_read_localstorage = browser_profile_localstorage_read
browser_profile_read_cookies = browser_profile_cookies_read
browser_profile_copy_readonly = browser_profile_readonly_copy


# ── implementation details ──


def _browser_profile_cookie_schema(conn: sqlite3.Connection) -> tuple:
    """Guess the cookie schema: moz_cookies(host) for Firefox, cookies(host_key) for Chromium."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for table, col_host in BROWSER_PROFILE_COOKIE_TABLES:
        if table in tables:
            return table, col_host
    return 'moz_cookies', 'host'


if __name__ == '__main__':
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('--profile', required=True, help='the persistent-profile directory')
    _P.add_argument('--host', default='app.slack.com', help='the site host in storage (empty — all)')
    _P.add_argument('--extract', action='store_true', help='raw token scan instead of the listing')
    _C = _P.parse_args()
    if _C.extract:
        _rows, _err = browser_profile_extract(_C.profile, _C.host)
        if _err:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        for _r in _rows:
            print(f"{os.path.relpath(_r['file'], _C.profile)} [{_r['key'][:48]}] "
                  f"offset={_r['offset']} len={_r['length']} value={_r['value_prefix']!r}")
    else:
        _rows, _err = browser_profile_origins(_C.profile)
        if _err:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        for _r in _rows:
            print(f"{_r['origin']:<40} ls={_r['localstorage'] or '-'} cookies={_r['cookies'] or '-'}")
    raise SystemExit(0)