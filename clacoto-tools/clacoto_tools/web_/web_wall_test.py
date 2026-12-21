"""Tests of `web_wall`: the verdict "a wall or an answer" — offline, all the logic is in the parsing.

`web_wall_scan` is pure: what is checked is the order of the rules (the limit before the text,
the challenge before the captcha), the pair-conditions (the phone — only with a word) and the
evidence. `web_wall_probe` — the network is substituted.
"""
import asyncio

import clacoto_tools.web_.web_wall as wall_mod
from clacoto_tools.web_.web_wall import web_wall_probe, web_wall_scan


# ————— the pure parsing —————

def test_clean_page_is_not_a_wall():
    """An ordinary page is not a wall: an empty verdict, action none."""
    assert web_wall_scan('<form><input name="email"></form>') == {
        'wall': '', 'action': 'none', 'wait': None, 'evidence': []}


def test_rate_limit_by_status_and_header():
    """429 + Retry-After: wait as much as the site said, evidence for both findings."""
    v = web_wall_scan(' plug with a captcha g-recaptcha ', status=429,
                      headers={'Retry-After': '120'})
    assert v['wall'] == 'limit' and v['action'] == 'wait' and v['wait'] == 120
    assert v['evidence'] == ['status 429', 'Retry-After=120']


def test_rate_limit_words_win_over_captcha_html():
    """The limit's plug-page is full of words about a captcha — first the limit, not the captcha."""
    v = web_wall_scan('too many requests, g-recaptcha', status='200')
    assert v['wall'] == 'limit' and v['evidence'] == ['rate-limit in words']
    assert v['wait'] is None                          # the site appointed no window


def test_cf_challenge_by_header_without_html():
    """Cloudflare knows how to fly in without a challenge page — the header decides."""
    v = web_wall_scan('', headers={'CF-Mitigated': 'Challenge'})
    assert v['wall'] == 'challenge' and v['action'] == 'human'


def test_kinds_and_their_actions():
    """Each wall is named by its own marker; the antibrute-force lock — by changing the exit.
    The identity sample stays Ukrainian: it is data, the Ukrainian branch of the marker."""
    assert web_wall_scan('Just a moment...')['wall'] == 'challenge'
    assert web_wall_scan('<div class="g-recaptcha"></div>')['wall'] == 'captcha'
    assert web_wall_scan('верифікація особи: РНОКПП')['wall'] == 'identity'
    assert web_wall_scan('Access denied by company policy')['wall'] == 'blocked'
    lock = web_wall_scan('too many failed attempts')
    assert lock['wall'] == 'lock' and lock['action'] == 'change_exit'


def test_challenge_outranks_captcha_inside_it():
    """The form drowns inside a challenge page with a widget: the verdict is challenge."""
    v = web_wall_scan('challenges.cloudflare.com ... <div class="g-recaptcha">')
    assert v['wall'] == 'challenge'


def test_phone_needs_both_field_and_the_ask():
    """The phone — only the pair: `type="tel"` in a shop's delivery is not a wall.
    The first sample stays Russian: it is data, the Russian branch of the confirmation word."""
    assert web_wall_scan('<input type="tel"> введите код подтверждения')['wall'] == 'phone'
    assert web_wall_scan('<input type="tel"> delivery address')['wall'] == ''


def test_blocked_statuses():
    """451 blocks without words; 403 — only with blocking text; 403 "empty" is not a block.
    The blocking sample stays Russian: it is data, the Russian branch of the marker."""
    assert web_wall_scan('', status=451)['wall'] == 'blocked'
    assert web_wall_scan('аккаунт заблокирован', status=403)['wall'] == 'blocked'
    assert web_wall_scan('just access closed', status=403)['wall'] == ''


def test_status_is_a_string_too():
    """The codes arrive as a string too — the verdict must not drift because of it."""
    assert web_wall_scan('', status='429')['wall'] == 'limit'
    assert web_wall_scan('too many requests', status='429')['evidence'] == ['status 429']


# ————— the downloader (substituted) —————

def test_probe_adds_status_and_final_url(monkeypatch):
    """`web_wall_probe` — the scan's verdict plus the actual code and address of the answer."""
    class _Resp:
        status_code, url = 403, 'https://site.test/challenge.html'
        text = 'Just a moment'
        headers = {}

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url):
            return _Resp()

    monkeypatch.setattr(wall_mod, 'http_pool_client', lambda **kw: _Client())
    v = asyncio.run(web_wall_probe('https://site.test/'))
    assert v['wall'] == 'challenge' and v['status'] == 403
    assert v['url'] == 'https://site.test/challenge.html'
