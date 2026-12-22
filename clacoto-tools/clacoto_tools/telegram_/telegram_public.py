"""Public Telegram previews: channels and their feed without a token or account.

Search: public telegram channel without a token, telegram feed over plain http, t.me slash channel previews without an account
Documentation: telegram_public

A public channel serves its feed over plain HTTP — the `t.me/s/<channel>` page:
posts with exact dates, links, mentions, a subscriber counter and the service
plaque "Channel created" with the creation date. For reconnaissance this is
enough: no bot token, the account is not exposed, and a competitor's or
contractor's channel reads like an ordinary website. The page weaves ~20 posts
with `?before=` pagination; parsing it by hand had to be done more than once —
here the same parsing is a single call.

## What is here

* `telegram_public_info` — channel header: title, description, subscribers,
  creation date (if the plaque is on the page);
* `telegram_public_posts` — the feed: posts with date, text, links and
  mentions; pagination into the past (`?before=`).

⚠ Private channels give no preview; `t.me/xxx` returns a stub for them.
⚠ The "Channel created" plaque is not on every channel — empty does not mean
the channel is undated, the page just does not show it.
"""
import html as _html
import re
from datetime import datetime, timezone

import httpx

TG_S = 'https://t.me/s/'
_UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'


def telegram_public_info(channel: str, *, timeout: float = 20.0) -> dict:
    """Header of a public channel from its own preview page.

    Search: header of a public telegram channel, channel title and counters from the preview, what is this channel about

    Args:
        channel: channel name (`durov`) or a full link.
        timeout: seconds per request.

    Returns:
        {'ok': bool, 'channel': …, 'title': '…', 'description': '…',
         'subscribers': int|None, 'created': 'YYYY-MM-DD'|'', 'error': …}
    """
    page, err = _telegram_public_page(channel, timeout=timeout)
    if page is None:
        return {'ok': False, 'channel': channel, 'title': '', 'description': '',
                'subscribers': None, 'created': '', 'error': err}
    title = _telegram_public_meta(page, 'og:title')
    desc = _telegram_public_meta(page, 'og:description')
    subs = re.search(r'counter_value">([\d\s\u2009,]+)</span>\s*'
                     r'<span class="counter_type">[^<]*(subscriber|member)',
                     page, re.S | re.I)
    # `[^<]*` is lazy: a greedy one crawled to the end of the month and returned "y 1, 2019" instead of "May 1, 2019".
    born = re.search(r'class="tgme_widget_message_service_text[^>]*>[^<]*?'
                     r'(\w+ \d{1,2}, \d{4}|Created|создан)', page, re.I)
    return {'ok': True, 'channel': channel, 'title': _telegram_public_clean(title),
            'description': _telegram_public_clean(desc),
            # the counter has separators (spaces, thin space, commas) — digits stay digits
            'subscribers': int(re.sub(r'\D', '', subs.group(1))) if subs else None,
            'created': born.group(1) if born else '', 'error': ''}


def telegram_public_posts(channel: str, *, pages: int = 1, before: int = 0,
                          timeout: float = 20.0) -> dict:
    """Feed of a public channel: posts into the past, from fresh to old.

    Search: posts of a public channel into the past, telegram channel feed without login, read a public telegram channel history

    Args:
        channel: channel name or link.
        pages: how many pages of ~20 posts to walk (carefully, though — it is their server).
        before: id to page from (take 'next' from the previous response).
        timeout: seconds per page.

    Returns:
        {'ok': bool, 'channel': …, 'posts': [{'post','ts','text','links',
         'mentions'}, …], 'next': int|None, 'error': …}
    """
    posts, next_id, err = [], None, ''
    cur, page = before, None
    for n in range(pages):
        page, err = _telegram_public_page(channel, before=cur, timeout=timeout)
        if page is None:
            break
        for m in re.finditer(r'data-post="([^"]+)"[^>]*>.*?'
                             r'datetime="([^"]+)".*?'
                             r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)'
                             r'</div>', page, re.S):
            raw = m.group(3)
            links = re.findall(r'href="(https?://[^"]+)', raw)
            text = _telegram_public_clean(raw)
            posts.append({'post': m.group(1),
                          'ts': _telegram_public_ts(m.group(2)),
                          'text': text, 'links': links,
                          'mentions': re.findall(r'@[\w_]{4,}', text)})
        older = re.search(r'\?before=(\d+)', page)
        if not older or int(older.group(1)) == cur:
            next_id = None
            break
        cur = int(older.group(1))
        next_id = cur
    return {'ok': bool(posts), 'channel': channel, 'posts': posts,
            'next': next_id, 'error': err if not posts else ''}


def _telegram_public_page(channel: str, *, before: int = 0,
                         timeout: float = 20.0):
    """One preview page; (html|None, error)."""
    name = channel.rstrip('/').split('/')[-1].lstrip('@')
    try:
        r = httpx.get(f'{TG_S}{name}', params={'before': before} if before else None,
                      timeout=timeout, follow_redirects=True,
                      headers={'User-Agent': _UA})
    except httpx.HTTPError as e:
        return None, f'{type(e).__name__}'
    # signs of a public page: feed, channel header or subscriber counter —
    # a page with subscriber numbers is never a private-channel stub
    marks = ('tgme_widget_message', 'tgme_channel_info', 'counter_value')
    if r.status_code != 200 or not any(mark in r.text for mark in marks):
        return None, f'HTTP {r.status_code} or private'
    return r.text, ''


def _telegram_public_meta(page: str, prop: str) -> str:
    m = re.search(rf'property="{prop}"[^>]*content="([^"]*)"', page)
    return m.group(1) if m else ''


def _telegram_public_ts(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso)
        return dt.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S') + 'Z'
    except ValueError:
        return iso


def _telegram_public_clean(raw: str) -> str:
    """HTML → text: links inline, `<br>` line breaks, entities expanded."""
    raw = re.sub(r'<br\s*/?>', '\n', raw)
    raw = re.sub(r'<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>',
                 lambda m: m.group(2).strip() if m.group(2).strip() in m.group(1) else f'{m.group(2).strip()} {m.group(1)}',
                 raw, flags=re.S)
    text = _html.unescape(re.sub(r'<[^>]+>', '', raw))
    return re.sub(r'[ \t\u00a0]+', ' ', text).strip()


if __name__ == '__main__':
    import argparse
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('channel')
    _P.add_argument('--pages', type=int, default=1)
    _a = _P.parse_args()
    info = telegram_public_info(_a.channel)
    print('channel:', info['title'], '| subscribers:', info['subscribers'],
          '| created:', info['created'], info['error'])
    feed = telegram_public_posts(_a.channel, pages=_a.pages)
    for p in feed['posts']:
        print(f"\n[{p['ts']}] {p['post']}\n{p['text'][:400]}")
        for u in p['links']:
            print('  →', u)
