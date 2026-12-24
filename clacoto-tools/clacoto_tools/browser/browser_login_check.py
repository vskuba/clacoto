"""Login check on third-party sites in a live Chrome: login cookie expiry and "does the page let you in".

Search: log in to a site and check the login holds, login check on third party sites in live chrome, cookie expiry and does the page let you in, verify a saved login on a site
Documentation: browser_login

A person logged in by hand in an ordinary Chrome with a separate profile and a debug port
(`google-chrome --user-data-dir=… --remote-debugging-port=9223`). Two things need to be known,
and both are here:

* **when the login will die** — by the cookies that hold it (`li_at`, `master_access_token`), not
  by the earliest of all: `browser_cookie_expiry` takes the minimum over the whole state, and
  an analytics cookie for a day shouts "logging out soon" where the login lives a year;
* **whether it is alive right now** — one new tab to a closed page and a look at the final address:
  a login form — logged out, a captcha or a `checkpoint` — the site got suspicious, otherwise — it lets you in.

⚠ **This is a check, not a hold.** The cookie expiry is only an upper bound: the site may
revoke the session earlier (a password change, a login from another device, suspicion), and
the cookies do not show it — only a visit shows it. A visit also extends a sliding session on the way,
there is no separate "renewal", and no timer ping is needed.

⚠ **Rarely.** Upwork and LinkedIn watch for even regularity of requests and forbid
automation in their terms. So: one visit per site, a human pause between sites, and
a lock on frequency: more often than `BROWSER_LOGIN_CHECK_MIN_SEC` (an hour) it will not let you through without `force`.
Cookie values never go out — only names and expiries.

**Without a browser** — `browser_login_check_profile`: cookie names and expiries lie in the profile's
`Cookies` file in plain text (the values are encrypted with a keychain key — and are not
needed). An expiry can be learned this way, "whether the login is alive on the server" cannot: for that you need a visit.
Session cookies (Upwork) have no expiry; whether they stay in the file after Chrome closes is not
guaranteed — an empty answer then means "not in the file", not "logged out".

⚠ **Session cookies survived a restart — measured (Upwork, Chrome 155).** An ordinary
launch throws them away, and the login flies off at every browser close. With the
`--restore-last-session` flag Chrome returned them, but under three conditions: closed properly (SIGTERM, not
`kill -9` and not a crash), a site tab open at the moment of closing, the launch — with the same
`--user-data-dir`. Without a tab or after a killed process the login must be done anew.

Sites — the `BROWSER_LOGIN_CHECK_SITES` dict; your own site is added by the `sites` parameter.

```bash
PYTHONPATH=. python -m clacoto_tools.browser.browser_login_check --profile ~/.app-chrome  # without a browser
PYTHONPATH=. python -m clacoto_tools.browser.browser_login_check                 # all known sites
PYTHONPATH=. python -m clacoto_tools.browser.browser_login_check upwork --force  # one of them, past the lock
```
"""
import argparse
import json
import os
import random
import sqlite3
import sys
import time

from clacoto_tools.browser.browser_cdp_unstick import browser_cdp_unstick
from clacoto_tools.browser.browser_profile import browser_profile_cookies_db, browser_profile_readonly_copy
from clacoto_tools.config_.config_ import config_get

BROWSER_LOGIN_CHECK_CDP = config_get('BROWSER_LOGIN_CHECK_CDP', 'http://127.0.0.1:9223')
BROWSER_LOGIN_CHECK_MIN_SEC = int(config_get('BROWSER_LOGIN_CHECK_MIN_SEC', '3600'))
BROWSER_LOGIN_CHECK_STATE = config_get(
    'BROWSER_LOGIN_CHECK_STATE', os.path.expanduser('~/.cache/browser_login_check.json'))

# Pause between sites, seconds: not even, so visits do not stack into a metronome.
BROWSER_LOGIN_CHECK_PAUSE = (4.0, 9.0)
BROWSER_LOGIN_CHECK_SOON_DAYS = 3

# cookies — those that hold the login; goto — a closed page; logged_out / challenge — pieces
# of the final address. Upwork holds the login with session cookies (no expiry), LinkedIn — `li_at`.
BROWSER_LOGIN_CHECK_SITES = {
    'upwork': {
        'cookies': ['master_access_token', 'master_refresh_token', 'auth_session'],
        'goto': 'https://www.upwork.com/nx/find-work/best-matches',
        'logged_out': ['/ab/account-security/login', '/login'],
        'challenge': ['/challenge', 'captcha', 'cloudflare'],
    },
    'linkedin': {
        'cookies': ['li_at', 'JSESSIONID'],
        'goto': 'https://www.linkedin.com/feed/',
        'logged_out': ['/login', '/authwall', '/uas/login'],
        'challenge': ['/checkpoint', 'captcha'],
    },
}


def browser_login_check_verdict(final_url: str, logged_out: list, challenge: list) -> str:
    """
    What the page said, by its final address.

    Search: what the page said by its final address, login verdict from the redirect, did the login hold

    Returns:
        str: `challenge` — the site asks you to prove you are a human (checked first: a captcha
        page often lies under a login address); `logged_out` — sent you to a login form;
        `alive` — let you in.
    """
    url = (final_url or '').lower()
    if any(mark in url for mark in challenge):
        return 'challenge'
    if any(mark in url for mark in logged_out):
        return 'logged_out'
    return 'alive'


def browser_login_check_cookies(cookies: list, names: list, now: float = None) -> list:
    """
    Login cookie lifetimes by name — without values.

    Search: login cookie lifetimes by name without values, cookie expiry check, how long do login cookies live

    Args:
        cookies: the cookie list as Playwright returns it (`name`, `expires`, `domain`).
        names: the names that hold the login.
        now: "now" for tests.

    Returns:
        list: for each name found `{name, session_only, in_days}` (`in_days` is None for
        a session one: it has no expiry, it lives while the browser is open and the server has not revoked it).
        A name absent from the profile does not make it into the answer — an empty list will say of that.
    """
    now = time.time() if now is None else now
    found = {}
    for cookie in cookies:
        name = cookie.get('name')
        if name not in names:
            continue
        expires = float(cookie.get('expires') or -1)
        row = {'name': name, 'session_only': expires <= 0,
               'in_days': None if expires <= 0 else round((expires - now) / 86400, 1)}
        # One name on two domains: take the one that will die first — it is what tears the login.
        old = found.get(name)
        if old is None or (row['in_days'] is not None
                           and (old['in_days'] is None or row['in_days'] < old['in_days'])):
            found[name] = row
    return list(found.values())


def browser_login_check(names: list = None, *, force: bool = False, sites: dict = None,
                        cdp: str = BROWSER_LOGIN_CHECK_CDP) -> list:
    """
    Check the logins on sites: cookie expiry and the outcome of visiting a closed page.

    Search: log in to a site; stay logged in to a site; log in to the sites; check login
    on linkedin and upwork; did the login fly off on the sites; check login pages;
    login cookie lifetime; does the login hold on a site; verify a saved login on a site.

    Args:
        names: which sites from the dict; empty — all of them.
        force: go past the frequency lock.
        sites: your own sites dict instead of `BROWSER_LOGIN_CHECK_SITES`.
        cdp: the address of a live Chrome's debug port.

    Returns:
        list: per site `{site, status, url, cookies, soon, note}`; `status` is `alive`,
        `logged_out`, `challenge` or `skipped` (the frequency lock). `soon` — the earliest
        login cookie dies within `BROWSER_LOGIN_CHECK_SOON_DAYS`.

    Raises:
        RuntimeError: cannot connect to the debug port — Chrome was not started with it.
    """
    from playwright.sync_api import sync_playwright

    table = sites or BROWSER_LOGIN_CHECK_SITES
    wanted = names or list(table)
    state = _state_load()
    report = []

    with sync_playwright() as playwright:
        # A tab with hung JS hangs connect_over_cdp entirely (browser_cdp_unstick.py).
        for dead in browser_cdp_unstick(cdp):
            print(f"browser_login_check: closed a stuck tab {dead['url'][:80]}", file=sys.stderr)
        try:
            browser = playwright.chromium.connect_over_cdp(cdp)
        except Exception as exc:
            raise RuntimeError(f'no Chrome at {cdp}: start it with --remote-debugging-port') from exc
        context = browser.contexts[0]

        for index, name in enumerate(wanted):
            site = table[name]
            waited = time.time() - float(state.get(name) or 0)
            if not force and waited < BROWSER_LOGIN_CHECK_MIN_SEC:
                report.append({'site': name, 'status': 'skipped', 'url': '', 'cookies': [],
                               'soon': False,
                               'note': f'visited {round(waited / 60)} min ago, the lock is '
                                       f'{BROWSER_LOGIN_CHECK_MIN_SEC // 60} min (force — past it)'})
                continue
            if index:
                time.sleep(random.uniform(*BROWSER_LOGIN_CHECK_PAUSE))
            report.append(_check_site(context, name, site))
            state[name] = time.time()

    _state_save(state)
    return report


def browser_login_check_profile(profile_dir: str, names: list = None, *,
                                sites: dict = None) -> list:
    """
    Login cookie expiry from the profile file on disk — no browser needed, the site untouched.

    Search: when will login cookies expire; cookie expiry from the chrome profile without
    starting a browser.

    A **copy** of `Cookies` is read (Chrome holds the original); values are not decrypted and
    never go out.

    Args:
        profile_dir: the `--user-data-dir` Chrome directory.
        names: which sites; empty — all of them.
        sites: your own sites dict.

    Returns:
        list: per site `{site, cookies, soon, note}`, like `browser_login_check`'s but without
        `status`: whether the login is alive on the server, a file does not know.

    Raises:
        RuntimeError: the `Cookies` file was not found or cannot be copied.
    """
    table = sites or BROWSER_LOGIN_CHECK_SITES
    path = browser_profile_cookies_db(profile_dir)
    copy, error = browser_profile_readonly_copy(path) if path else (None, 'no Cookies file')
    if error:
        raise RuntimeError(f'profile {profile_dir}: {error}')

    connection = sqlite3.connect(copy)
    try:
        rows = connection.execute(
            'select host_key, name, expires_utc, is_persistent from cookies').fetchall()
    finally:
        connection.close()

    report = []
    for name in names or list(table):
        site = table[name]
        host = site['goto'].split('/')[2].split('.', 1)[-1]  # www.x.com -> x.com
        cookies = [_chrome_cookie(row) for row in rows if row[0].lstrip('.').endswith(host)]
        found = browser_login_check_cookies(cookies, site['cookies'])
        dated = [row['in_days'] for row in found if row['in_days'] is not None]
        report.append({'site': name, 'cookies': found,
                       'soon': bool(dated) and min(dated) <= BROWSER_LOGIN_CHECK_SOON_DAYS,
                       'note': '' if found else 'login cookies not found in the profile file'})
    return report


def _chrome_cookie(row: tuple) -> dict:
    """A Chrome table row → Playwright's format (`expires` in Unix seconds, -1 — session)."""
    _, name, expires_utc, persistent = row
    # Chrome counts microseconds from 1601-01-01; a session cookie — is_persistent=0 or expiry 0.
    expires = (expires_utc / 1e6) - 11644473600 if persistent and expires_utc else -1
    return {'name': name, 'expires': expires}


def _check_site(context, name: str, site: dict) -> dict:
    cookies = browser_login_check_cookies(context.cookies(), site['cookies'])
    page = context.new_page()
    try:
        page.goto(site['goto'], wait_until='domcontentloaded', timeout=45000)
        time.sleep(random.uniform(2.0, 4.0))  # let the redirect fire
        url = page.url
    finally:
        page.close()

    status = browser_login_check_verdict(url, site.get('logged_out', []), site.get('challenge', []))
    dated = [row['in_days'] for row in cookies if row['in_days'] is not None]
    soon = bool(dated) and min(dated) <= BROWSER_LOGIN_CHECK_SOON_DAYS
    note = '' if cookies else 'login cookies not found in the profile'
    return {'site': name, 'status': status, 'url': url.split('?')[0], 'cookies': cookies,
            'soon': soon, 'note': note}


def _state_load() -> dict:
    try:
        with open(BROWSER_LOGIN_CHECK_STATE, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _state_save(state: dict) -> None:
    os.makedirs(os.path.dirname(BROWSER_LOGIN_CHECK_STATE), exist_ok=True)
    with open(BROWSER_LOGIN_CHECK_STATE, 'w', encoding='utf-8') as handle:
        json.dump(state, handle)


def _main() -> int:
    parser = argparse.ArgumentParser(description='Login check on sites in a live Chrome')
    parser.add_argument('sites', nargs='*', help='site names; empty — all')
    parser.add_argument('--force', action='store_true', help='past the frequency lock')
    parser.add_argument('--cdp', default=BROWSER_LOGIN_CHECK_CDP)
    parser.add_argument('--profile', help='Chrome profile directory: expiries only, no browser')
    args = parser.parse_args()

    if args.profile:
        for row in browser_login_check_profile(os.path.expanduser(args.profile), args.sites or None):
            print(f"{row['site']:10} (by the profile file, whether the login lives — we do not know)")
            for cookie in row['cookies']:
                life = 'session' if cookie['session_only'] else f"{cookie['in_days']} d"
                print(f"           {cookie['name']:24} {life}")
            print('           ⚠ the login expires in the coming days' if row['soon'] else '', end='')
            print(f"           {row['note']}" if row['note'] else '')
        return 0

    bad = 0
    for row in browser_login_check(args.sites or None, force=args.force, cdp=args.cdp):
        mark = {'alive': 'ALIVE', 'logged_out': 'OUT', 'challenge': 'CHECK', 'skipped': '—'}
        print(f"{row['site']:10} {mark[row['status']]:9} {row['url']}")
        for cookie in row['cookies']:
            life = 'session' if cookie['session_only'] else f"{cookie['in_days']} d"
            print(f"           {cookie['name']:24} {life}")
        if row['soon']:
            print('           ⚠ the login expires in the coming days')
        if row['note']:
            print(f"           {row['note']}")
        bad += row['status'] in ('logged_out', 'challenge')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(_main())
