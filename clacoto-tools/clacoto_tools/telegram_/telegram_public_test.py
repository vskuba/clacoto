"""Tests for `telegram_public`: parsing the `t.me/s/<channel>` preview — offline, network replaced.

`httpx.get` is replaced with a recorder: the address, pagination and
header/feed parsing stay unit-level — regexes, HTML cleanup, UTC clock and
failure branches. The test never touches live `t.me` at all.
"""
import pytest

import clacoto_tools.telegram_.telegram_public as m
from clacoto_tools.http_.http_mock import http_mock_guard


_INFO_PAGE = '''
<meta property="og:title" content="Durov">
<meta property="og:description" content="Posts &amp; links">
<span class="counter_value">12\u2009345</span><span class="counter_type">subscribers</span>
<div class="tgme_widget_message_service_text">May 1, 2019</div>
'''

_POST = '''<div class="tgme_widget_message" data-post="durov/{n}" dir="auto">
<div class="tgme_widget_message_meta"><time datetime="{ts}">12:00</time></div>
<div class="tgme_widget_message_text js-message_text" dir="auto">Hello<br>world
<a href="https://t.me/durov">t.me/durov</a> <a href="https://x.io/a">read</a> @durov
</div></div>'''

_FEED = ('<div>' + _POST.format(n=101, ts='2024-05-01T12:00:00+00:00') + '</div>'
         '<div>' + _POST.format(n=102, ts='2024-05-02T15:30:00+03:00') + '</div>'
         '<a href="/s/durov?before=101">Next</a>')


# ————— channel header —————

def test_info_reads_title_description_and_counter(monkeypatch):
    """Description from og-meta, counter as a number: thin and non-breaking spaces don't break the count."""
    monkeypatch.setattr(m.httpx, 'get', _Get([_INFO_PAGE]))

    info = m.telegram_public_info('durov')

    assert info['ok'] is True and info['error'] == '' and info['channel'] == 'durov'
    assert info['title'] == 'Durov' and info['description'] == 'Posts & links'
    assert info['subscribers'] == 12345


def test_info_plaque_keeps_whole_month_name(monkeypatch):
    """The creation date from the service plaque must arrive whole."""
    page = ('<div class="tgme_channel_info">x</div>'
            '<div class="tgme_widget_message_service_text">May 1, 2019</div>')
    monkeypatch.setattr(m.httpx, 'get', _Get([page]))

    assert m.telegram_public_info('x')['created'] == 'May 1, 2019'


def test_info_counter_with_plain_space_and_members_word(monkeypatch):
    """`member(s)` instead of `subscriber(s)` and a plain space — same counter."""
    page = ('<div class="tgme_channel_info">x</div>'
            '<span class="counter_value">9 000</span>'
            '<span class="counter_type">members</span>')
    monkeypatch.setattr(m.httpx, 'get', _Get([page]))

    assert m.telegram_public_info('x')['subscribers'] == 9000


def test_info_without_counter_or_plaque_is_still_ok(monkeypatch):
    """Neither counter nor plaque — `ok`, fields empty: not a failure, the page is just like that."""
    monkeypatch.setattr(m.httpx, 'get', _Get(['<div class="tgme_channel_info">x</div>']))

    info = m.telegram_public_info('x')

    assert info['ok'] is True and info['subscribers'] is None and info['created'] == ''


def test_info_counter_with_comma_separator(monkeypatch):
    """The counter regex allows a comma — so `12,345` must become a number, not fail."""
    page = ('<span class="counter_value">12,345</span>'
            '<span class="counter_type">subscribers</span>')
    monkeypatch.setattr(m.httpx, 'get', _Get([page]))

    assert m.telegram_public_info('x')['subscribers'] == 12345


def test_info_sends_name_only_and_no_params(monkeypatch):
    """A full link and `@name` collapse to the channel name; `before=0` does not go into the request."""
    got = _Get([_INFO_PAGE])
    monkeypatch.setattr(m.httpx, 'get', got)

    m.telegram_public_info('https://t.me/s/durov/')
    m.telegram_public_info('@durov')

    assert [c['url'] for c in got.calls] == [m.TG_S + 'durov'] * 2
    assert all(set(c) == {'url'} for c in got.calls)


def test_info_http_status_becomes_error_not_exception(monkeypatch):
    """Not 200 — a response with `ok=False` and the status inside, no exception outside."""
    monkeypatch.setattr(m.httpx, 'get', _Get([_Response('', 404)]))

    info = m.telegram_public_info('ghost')

    assert info['ok'] is False and info['title'] == ''
    assert '404' in info['error'] and info['channel'] == 'ghost'


def test_info_private_page_recognized_without_marker(monkeypatch):
    """200, but neither posts nor header — this is a private-channel stub, not an empty public one."""
    monkeypatch.setattr(m.httpx, 'get', _Get(['<div>tgme page preview</div>']))

    info = m.telegram_public_info('private')

    assert info['ok'] is False and 'private' in info['error']


def test_info_network_error_reports_type_only(monkeypatch):
    """Network dropped — the error carries the exception type, no address with token/query."""
    monkeypatch.setattr(m.httpx, 'get', _Get(error=m.httpx.ConnectTimeout('boom')))

    assert m.telegram_public_info('durov')['error'] == 'ConnectTimeout'


# ————— feed —————

def test_posts_parses_ids_dates_and_text(monkeypatch):
    """Post: id, date in UTC with `Z`, line break from `<br>`, entities expanded."""
    monkeypatch.setattr(m.httpx, 'get', _Get([_FEED]))

    feed = m.telegram_public_posts('durov')

    assert [p['post'] for p in feed['posts']] == ['durov/101', 'durov/102']
    assert [p['ts'] for p in feed['posts']] == ['2024-05-01 12:00:00Z',
                                                '2024-05-02 12:30:00Z']
    assert feed['posts'][0]['text'].startswith('Hello\nworld')
    assert feed['ok'] is True and feed['error'] == ''


def test_posts_keeps_visible_link_and_collects_urls(monkeypatch):
    """A link repeating the address stays the address; separate text — text with the address."""
    monkeypatch.setattr(m.httpx, 'get', _Get([_FEED]))

    post = m.telegram_public_posts('durov')['posts'][0]

    assert post['links'] == ['https://t.me/durov', 'https://x.io/a']
    assert 't.me/durov' in post['text'] and 'read https://x.io/a' in post['text']


def test_posts_mentions_shorter_than_four_letters_skipped(monkeypatch):
    """A mention is `@` and four characters or more: `@ab` mentions nobody in the post text."""
    page = ('<div class="tgme_widget_message" data-post="c/1"><time datetime="'
            '2024-05-01T12:00:00+00:00"></time><div class="tgme_widget_message_text">'
            'see @ab and @longname</div></div>')
    monkeypatch.setattr(m.httpx, 'get', _Get([page]))

    assert m.telegram_public_posts('c')['posts'][0]['mentions'] == ['@longname']


def test_posts_walks_pages_and_reports_next(monkeypatch):
    """`pages=2`: the second page requested with `before` from the first; `next` is the paging cursor."""
    got = _Get([_FEED, _POST.format(n=90, ts='2024-04-01T00:00:00+00:00')
                + '<a href="/s/durov?before=90">Next</a>'])
    monkeypatch.setattr(m.httpx, 'get', got)

    feed = m.telegram_public_posts('durov', pages=2)

    assert [c.get('before') for c in got.calls] == [None, 101]
    assert feed['next'] == 90
    assert [p['post'] for p in feed['posts']] == ['durov/101', 'durov/102', 'durov/90']


def test_posts_last_page_without_pager_ends_paging(monkeypatch):
    """Last page taken, no older link on it — paging is over, `next=None`."""
    got = _Get([_FEED, _POST.format(n=90, ts='2024-04-01T00:00:00+00:00')])
    monkeypatch.setattr(m.httpx, 'get', got)

    feed = m.telegram_public_posts('durov', pages=3)

    assert len(got.calls) == 2 and feed['next'] is None
    assert [p['post'] for p in feed['posts']] == ['durov/101', 'durov/102', 'durov/90']


def test_posts_stops_when_pager_repeats_current_cursor(monkeypatch):
    """`?before=` points at an already visited page — paging breaks off instead of looping."""
    loop = _POST.format(n=90, ts='2024-04-01T00:00:00+00:00') + '<a href="?before=101">'
    got = _Get([_FEED, loop])
    monkeypatch.setattr(m.httpx, 'get', got)

    feed = m.telegram_public_posts('durov', pages=5)

    assert feed['next'] is None and len(got.calls) == 2


def test_posts_without_posts_carries_the_reason(monkeypatch):
    """Not a single post and the page not fetched — `ok=False` and the same reason in `error`."""
    got = _Get([_Response('', 429)])
    monkeypatch.setattr(m.httpx, 'get', got)

    feed = m.telegram_public_posts('durov', pages=2)

    assert feed['ok'] is False and feed['posts'] == [] and '429' in feed['error']


def test_posts_bad_datetime_stays_as_is(monkeypatch):
    """Broken date in the markup — the post is not lost, `ts` returned as read."""
    page = ('<div class="tgme_widget_message" data-post="c/1"><time datetime="not-a-date">'
            '</time><div class="tgme_widget_message_text">text</div></div>')
    monkeypatch.setattr(m.httpx, 'get', _Get([page]))

    assert m.telegram_public_posts('c')['posts'][0]['ts'] == 'not-a-date'


@pytest.fixture(autouse=True)
def _no_outside_http():
    """Outside guard for the whole test: a forgotten `httpx.get` replacement — red test."""
    with http_mock_guard():
        yield


class _Response:
    def __init__(self, text='', status_code=200):
        self.text = text
        self.status_code = status_code


class _Get:
    """`httpx.get` from a queue of pages; addresses and params recorded in order."""

    def __init__(self, pages=(), error=None):
        self.pages = list(pages)
        self.error = error
        self.calls = []

    def __call__(self, url, params=None, **over):
        self.calls.append({'url': url, **(params or {})})
        if self.error:
            raise self.error
        page = self.pages.pop(0) if self.pages else ''
        return page if isinstance(page, _Response) else _Response(page)
