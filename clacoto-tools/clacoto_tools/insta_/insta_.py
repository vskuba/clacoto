"""An Instagram profile as a travel subject: study first, download only what hooked you.

Search: instagram profile without login, study an instagram profile first download later, who is this account on instagram
Documentation: insta_profile

Travel without a browser and without login: since 2024 Instagram gives an anonymous
crawler only the polaris dump of the **profile page** under a search-engine UA — the
card (name, bio, follower/following counters, is_private) and media with post captions. The dump parser and downloading
live in `web_insta` (media, posts, the `posts.json` register); here is only
the card that was missing there, and the whole "look": view the profile →
decide by bio and counters → `insta_pull` takes frames: interesting — download,
not — move on along the URL list.

What is behind the wall — and we do not wait:

* follower and following lists are not given to an anonymous crawler (401
  require_login, checked by a direct request) — only the **numbers** show:
  `insta_followers` and `insta_following` honestly return the counter, not names;
* tag and post pages for a crawler are a login stub without media (checked):
  travel by a list of profile links, not by a link graph;
* the dump is served only to a crawler UA (see web_insta): a plain UA is a wall.
"""
import argparse
import asyncio
import json
import re

from clacoto_tools.web_.web_insta import WEB_INSTA_UA, web_insta_download, web_insta_posts


async def insta_profile(url: str, proxy: str = '') -> dict:
    """The profile card from the page dump: name, bio, counters, whether private.

    Search: instagram profile card name and bio, is the profile private, counters of an instagram account

    Returns:
        dict: {username, full_name, biography, follower_count, following_count,
        is_private, pk} — the fields one uses to decide "is it interesting";
        what the dump lacks is empty/0, never invented.
    """
    html = await _page(url, proxy)
    # profile fields lie next to follower_count; the window around them keeps
    # from grabbing the full_name of the first post in the same dump
    i = html.find('"follower_count"')
    w = html[max(0, i - 3000):i + 3000] if i >= 0 else html

    def field(pattern: str, cast=str):
        m = re.search(pattern, w)
        if not m:
            return cast() if cast is not str else ''
        return cast(m.group(1)) if cast is not bool else m.group(1) == 'true'

    def text(raw: str) -> str:
        return json.loads(f'"{raw}"') if raw else ''

    return {
        'username': field(r'"username":"((?:[^"\\]|\\.)+)"'),
        'full_name': text(field(r'"full_name":"((?:[^"\\]|\\.)+)"')),
        'biography': text(field(r'"biography":"((?:[^"\\]|\\.)*)"')),
        'follower_count': field(r'"follower_count":(\d+)', int),
        'following_count': field(r'"following_count":(\d+)', int),
        'is_private': field(r'"is_private":(true|false)', bool),
        'pk': field(r'"pk":"(\d{5,})"'),
    }


async def insta_followers(url: str, proxy: str = '') -> dict:
    """How many followers the profile has; the name list is not given (the wall).

    Search: how many followers does the profile have, instagram followers count without the names, subscriber count of an account behind the wall
    """
    card = await insta_profile(url, proxy)
    return {'username': card['username'], 'count': card['follower_count'],
            'users': [], 'wall': True}


async def insta_following(url: str, proxy: str = '') -> dict:
    """How many profiles it follows; the following names are behind the wall too.

    Search: how many profiles it follows, instagram following count, subscriptions count of an account
    """
    card = await insta_profile(url, proxy)
    return {'username': card['username'], 'count': card['following_count'],
            'users': [], 'wall': True}


async def insta_look(url: str, proxy: str = '', limit: int = 0) -> dict:
    """A one-move profile look: the card plus what it posts.

    Search: one move look at an instagram profile, profile card plus its posts, what does this account post

    limit — the first N media to taste (0 — all). Carry media by import from
    `web_insta`, do not re-parse here: a second dump parser would diverge
    from the first one at the first edit.
    """
    card = await insta_profile(url, proxy)
    media = await web_insta_posts(url, proxy=proxy)
    return {'profile': card, 'media_total': len(media),
            'media': media[:limit or None]}


async def insta_pull(url: str, out: str, proxy: str = '', limit: int = 0) -> list[dict]:
    """What hooked you — take it: the profile media into the out directory (as web_insta).

    Search: download instagram profile media, pull the photos that hooked you, save an account's media to a directory
    """
    media = await web_insta_posts(url, proxy=proxy)
    return await web_insta_download(media[:limit or None], out, proxy=proxy)


async def _page(url: str, proxy: str) -> str:
    """The profile page through crawler eyes: a search-engine UA, proxy if wanted."""
    import httpx
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, proxy=proxy or None,
                                 headers={'User-Agent': WEB_INSTA_UA}) as c:
        r = await c.get(url if url.startswith('http') else
                        f'https://www.instagram.com/{url.strip("/")}/')
    r.raise_for_status()
    return r.text


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='Instagram profile: look (card, counters, media) and download.')
    p.add_argument('url', help='the Instagram profile (link or @name)')
    p.add_argument('--out', default='', help='where to download; empty — look only')
    p.add_argument('--limit', type=int, default=0, help='the first N media (0 — all)')
    p.add_argument('--proxy', default='', help='socks5://… if the direct route hits the limit')
    p.add_argument('--what', default='look',
                   choices=['look', 'profile', 'followers', 'following'],
                   help='look — card and media (default); profile — the card '
                        'only, without fetching media; followers/following — the counter')
    ns = p.parse_args()
    if ns.out:
        rows = asyncio.run(insta_pull(ns.url, ns.out, ns.proxy, ns.limit))
        print(f'downloaded: {len([r for r in rows if "err" not in r])}, '
              f'errors: {len([r for r in rows if "err" in r])}')
    else:
        # Three of the five public functions were import-only. `profile` sits
        # apart from `look` not for completeness: `look` always also fetches
        # media, while "who is this and how many followers" is one page request.
        ask = {'look': lambda: insta_look(ns.url, ns.proxy, ns.limit),
               'profile': lambda: insta_profile(ns.url, ns.proxy),
               'followers': lambda: insta_followers(ns.url, ns.proxy),
               'following': lambda: insta_following(ns.url, ns.proxy)}[ns.what]
        print(json.dumps(asyncio.run(ask()), ensure_ascii=False, indent=1))
