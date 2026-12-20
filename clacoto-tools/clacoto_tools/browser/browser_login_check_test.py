"""Login-check tests — offline: the verdict by address and the cookie expiry, no browser."""
from clacoto_tools.browser.browser_login_check import (
    _chrome_cookie,
    browser_login_check_cookies,
    browser_login_check_verdict,
)

NOW = 1_000_000.0
DAY = 86400


def test_verdict_login_form_means_logged_out():
    url = 'https://www.linkedin.com/login?session_redirect=x'
    assert browser_login_check_verdict(url, ['/login'], ['/checkpoint']) == 'logged_out'


def test_verdict_closed_page_means_alive():
    url = 'https://www.linkedin.com/feed/'
    assert browser_login_check_verdict(url, ['/login'], ['/checkpoint']) == 'alive'


def test_verdict_challenge_beats_login_form():
    url = 'https://www.linkedin.com/checkpoint/challenge?next=/login'
    assert browser_login_check_verdict(url, ['/login'], ['/checkpoint']) == 'challenge'


def test_cookie_only_needed_names_taken_without_values():
    cookies = [
        {'name': 'li_at', 'value': 'SECRET', 'expires': NOW + 365 * DAY},
        {'name': 'lidc', 'value': 'x', 'expires': NOW + DAY},
    ]
    rows = browser_login_check_cookies(cookies, ['li_at'], now=NOW)
    assert rows == [{'name': 'li_at', 'session_only': False, 'in_days': 365.0}]
    assert 'SECRET' not in str(rows)


def test_cookie_session_only_has_no_expiry():
    rows = browser_login_check_cookies(
        [{'name': 'auth_session', 'expires': -1}], ['auth_session'], now=NOW)
    assert rows == [{'name': 'auth_session', 'session_only': True, 'in_days': None}]


def test_cookie_same_name_two_domains_earliest_taken():
    cookies = [{'name': 'li_at', 'expires': NOW + 100 * DAY},
               {'name': 'li_at', 'expires': NOW + 5 * DAY}]
    rows = browser_login_check_cookies(cookies, ['li_at'], now=NOW)
    assert [row['in_days'] for row in rows] == [5.0]


def test_cookie_absent_from_profile_empty_list():
    assert browser_login_check_cookies([{'name': 'x', 'expires': NOW}], ['li_at'], now=NOW) == []


def test_chrome_time_from_1601_microseconds_to_unix_seconds():
    # 2027-01-01 00:00:00 UTC in Chrome's epoch
    chrome = (1798761600 + 11644473600) * 1_000_000
    assert _chrome_cookie(('.x.com', 'li_at', chrome, 1)) == {'name': 'li_at', 'expires': 1798761600.0}


def test_chrome_session_only_cookie_has_no_expiry():
    assert _chrome_cookie(('.x.com', 'auth', 0, 0))['expires'] == -1
    assert _chrome_cookie(('.x.com', 'auth', 123, 0))['expires'] == -1
