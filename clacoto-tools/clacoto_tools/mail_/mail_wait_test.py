"""Tests for `mail_wait`: waiting for the letter and following the link — offline: mail and HTTP are stand-ins.

`mail_box_letters` and `_wait_raw` are replaced by a script over poll pages,
`http_pool_client` by a fake client; `mail_wait_follow` verdicts are computed by
the real `web_wall_scan` over a stand-in response body. No test reaches out.
"""
import asyncio

import clacoto_tools.mail_.mail_wait as mail_wait
from clacoto_tools.mail_.mail_wait import mail_wait_follow, mail_wait_letter
from clacoto_tools.web_.web_wall import WEB_WALL_UA

BOX = {'login': 'agent-aa@bx.test', 'token': 'T-1'}


# ————— waiting for the letter —————

def test_letter_merges_links_from_intro_and_full_body(monkeypatch):
    """Links from introText and the full body glue without duplicates; the body is read by letter id."""
    page = _page(_msg('1', links=['https://a.test/1']))
    raw = _raw('body says https://b.test/2 and again https://a.test/1', '')
    monkeypatch.setattr(mail_wait, 'mail_box_letters', _polls(page))
    monkeypatch.setattr(mail_wait, '_wait_raw', raw)
    got = asyncio.run(mail_wait_letter(BOX, timeout=5, every=0))

    assert got['ok'] is True and got['found'] is True and got['id'] == '1'
    assert got['links'] == ['https://a.test/1', 'https://b.test/2']
    assert got['seen'] == ['1'] and got['error'] == ''
    assert raw.got == ['1']


def test_letter_keeps_polling_until_letter_arrives(monkeypatch):
    """Empty passes are fine: polling repeats until the letter arrives."""
    polls = _polls(_page(), _page(), _page(_msg('2')))
    monkeypatch.setattr(mail_wait, 'mail_box_letters', polls)
    monkeypatch.setattr(mail_wait, '_wait_raw', _raw(''))
    got = asyncio.run(mail_wait_letter(BOX, timeout=5, every=0))

    assert got['found'] is True and got['id'] == '2'
    assert len(polls.calls) == 3                # two empty passes, the third with the letter


def test_letter_contains_skips_foreign_but_marks_it_seen(monkeypatch):
    """A foreign letter passes and goes into `seen` so the next round does not chew it again."""
    foreign = _msg('1', frm='ads@other.test', subject='Sale')
    right = _msg('2', frm='no-reply@site.test')
    monkeypatch.setattr(mail_wait, 'mail_box_letters', _polls(_page(foreign), _page(right)))
    raw = _raw('go https://site.test/ok')
    monkeypatch.setattr(mail_wait, '_wait_raw', raw)
    got = asyncio.run(mail_wait_letter(BOX, contains='site.test', timeout=5, every=0))

    assert got['found'] is True and got['id'] == '2'
    assert got['seen'] == ['1', '2']
    assert raw.got == ['2']                     # the foreign body was not read


def test_letter_contains_matches_case_insensitively(monkeypatch):
    """The platform domain in `contains` in any case — the letter is ours."""
    monkeypatch.setattr(mail_wait, 'mail_box_letters', _polls(_page(_msg('1'))))
    monkeypatch.setattr(mail_wait, '_wait_raw', _raw(''))
    got = asyncio.run(mail_wait_letter(BOX, contains='SITE.TEST', timeout=5, every=0))

    assert got['found'] is True and got['id'] == '1'


def test_letter_seed_seen_comes_back_sorted(monkeypatch):
    """Yesterday's ids from `seen` come back in the output — the next pass continues the list."""
    monkeypatch.setattr(mail_wait, 'mail_box_letters', _polls(_page(_msg('1'))))
    monkeypatch.setattr(mail_wait, '_wait_raw', _raw(''))
    got = asyncio.run(mail_wait_letter(BOX, seen=['9', '7'], timeout=5, every=0))

    assert got['found'] is True and got['seen'] == ['1', '7', '9']


def test_letter_api_failure_carries_error_and_seen(monkeypatch):
    """The box did not answer — a named trouble and the saved read-list, no waiting."""
    polls = _polls({'ok': False, 'letters': [], 'new': [], 'error': 'ConnectError'})
    monkeypatch.setattr(mail_wait, 'mail_box_letters', polls)
    got = asyncio.run(mail_wait_letter(BOX, seen=['9', '7'], timeout=5, every=0))

    assert got['ok'] is False and got['found'] is False
    assert got['error'] == 'ConnectError' and got['links'] == []
    assert got['seen'] == ['7', '9']
    assert len(polls.calls) == 1                # it does not pound a dead box


def test_letter_timeout_admits_no_letter_in_window(monkeypatch):
    """The window expired on an empty box — ok=True, found=False, the window named in the error."""
    monkeypatch.setattr(mail_wait, 'mail_box_letters',
                        _polls(repeat={'ok': True, 'letters': [], 'new': [], 'error': ''}))
    got = asyncio.run(mail_wait_letter(BOX, timeout=0.05, every=0))

    assert got['ok'] is True and got['found'] is False and got['id'] == ''
    assert 'no letter' in got['error'] and '0 s' in got['error']


# ————— following the link —————

def test_follow_plain_page_counts_done(monkeypatch):
    """200 without walls or buttons — confirmation passed, verdict `done`."""
    log = []
    monkeypatch.setattr(mail_wait, 'http_pool_client', _pool(_Resp('Thank you, your address is active.'), log))
    got = asyncio.run(mail_wait_follow('https://site.test/confirm/123'))

    assert got['ok'] is True and got['verdict'] == 'done' and got['error'] == ''
    assert got['status'] == 200 and got['url'] == 'https://site.test/final'
    assert got['wall']['wall'] == ''


def test_follow_goes_out_through_given_proxy_with_browser_ua(monkeypatch):
    """Tokens bind to IP: the registration exit must reach the transport, redirects stay live."""
    log = []
    monkeypatch.setattr(mail_wait, 'http_pool_client', _pool(_Resp('ok'), log))
    asyncio.run(mail_wait_follow('https://site.test/x', proxy='http://exit:8080'))

    assert log[0]['proxy'] == 'http://exit:8080'
    assert log[0]['follow_redirects'] is True
    assert log[0]['headers'] == {'User-Agent': WEB_WALL_UA}


def test_follow_denied_names_status_and_asks_reissue(monkeypatch):
    """4xx on the link — verdict `denied` with the code: the link is burned, reissue needed."""
    monkeypatch.setattr(mail_wait, 'http_pool_client',
                        _pool(_Resp('This confirmation link was already used.', status=410), []))
    got = asyncio.run(mail_wait_follow('https://site.test/confirm/old'))

    assert got['ok'] is False and got['verdict'] == 'denied'
    assert 'status 410' in got['error']


def test_follow_wall_beats_status_code(monkeypatch):
    """A wall at 403 — verdict `wall`, not `denied`: pounding is pointless, a human is needed."""
    monkeypatch.setattr(mail_wait, 'http_pool_client',
                        _pool(_Resp('Sorry. Just a moment...', status=403), []))
    got = asyncio.run(mail_wait_follow('https://site.test/confirm/1'))

    assert got['ok'] is False and got['verdict'] == 'wall'
    assert got['wall']['wall'] == 'challenge' and 'wall' in got['error']


def test_follow_rate_limit_is_wall_not_denied(monkeypatch):
    """429 — a rate-limit window, not a link refusal: verdict `wall`, retry later, do not burn the link."""
    monkeypatch.setattr(mail_wait, 'http_pool_client',
                        _pool(_Resp('Too Many Requests', status=429), []))
    got = asyncio.run(mail_wait_follow('https://site.test/confirm/2'))

    assert got['verdict'] == 'wall' and got['wall']['wall'] == 'limit'


def test_follow_button_page_wants_real_click(monkeypatch):
    """A "Confirm" button on the page — a link will not take it, verdict `button`."""
    monkeypatch.setattr(mail_wait, 'http_pool_client',
                        _pool(_Resp('<form><button type="submit">Confirm your email</button></form>'), []))
    got = asyncio.run(mail_wait_follow('https://site.test/confirm/3'))

    assert got['ok'] is False and got['verdict'] == 'button'
    assert got['status'] == 200 and 'click' in got['error']


def test_follow_button_without_ask_word_is_done(monkeypatch):
    """A button without a confirmation word — a plain page, not scanner defense."""
    monkeypatch.setattr(mail_wait, 'http_pool_client',
                        _pool(_Resp('<button>Continue to site</button>'), []))
    got = asyncio.run(mail_wait_follow('https://site.test/after'))

    assert got['ok'] is True and got['verdict'] == 'done'


# ————— stand-ins —————

class _Resp:
    """The fake client's answer: body, status, final address, headers."""

    def __init__(self, text='', status=200, url='https://site.test/final', headers=None):
        self.text, self.status_code, self.url = text, status, url
        self.headers = headers or {}


def _pool(resp, log):
    """An `http_pool_client` replacement: remembers the client build, hands back one and the same answer."""
    def factory(*, timeout=10, proxy='', **kw):
        log.append({'timeout': timeout, 'proxy': proxy, **kw})

        class _Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def get(self, url, **kw):
                return resp
        return _Client()
    return factory


def _polls(*pages, repeat=None):
    """A `mail_box_letters` replacement: poll pages in turn, `repeat` — after the list ends."""
    seq, calls = list(pages), []

    async def fake(box, seen=()):
        calls.append(sorted(seen))
        return seq.pop(0) if seq else repeat
    fake.calls = calls
    return fake


def _raw(*parts):
    """A `_wait_raw` replacement: remembers which ids were read, hands back body parts."""
    got = []

    async def fake(box, msg_id):
        got.append(msg_id)
        return list(parts)
    fake.got = got
    return fake


def _page(*letters):
    return {'ok': True, 'letters': list(letters), 'new': [l['id'] for l in letters],
            'error': ''}


def _msg(id, frm='hi@site.test', subject='Confirm', links=None):
    return {'id': id, 'from': frm, 'subject': subject, 'intro': '',
            'links': links or [f'https://{frm.split("@")[-1]}/one']}
