"""
TikTok without login: whether a handle exists, the profile card, people search.

Search: TikTok without login, does a handle exist oembed, profile card followers, people search on TikTok.
Documentation: tiktok_profile

TikTok gives an anonymous exactly three things, and this module does all three:

* **does the handle exist** — the oembed endpoint: `200` with `author_name` — the
  profile is alive, `400` — there is no such handle. No browser, no captcha, one
  request per check, so a batch of twenty guesses (`liudmyla_aqua`,
  `aqua_tech_ch`, …) runs in ten seconds;
* **the profile card** — the `/@handle` page through the container browser: name,
  bio, counters (followers/following/videos). Direct visits to `/@…` sometimes
  get redirected by TikTok into a slider captcha — only someone who arrived from
  search survives it, so `tiktok_profile` takes the detour: first
  `search/user?q=handle` (search never catches the captcha), and only after its
  results does the profile itself open;
* **search by name/city** — `search/user?q=`: `/@handle` links from the page,
  names and counters there too. This answers "find a person by name and city"
  without login; the results rank by something other than exactness, so the
  full list is candidates, not a verdict.

The container session starts for each call and dies at the end; `proxy` is for
when TikTok already recognizes your host's address by sight.

Related: `insta_` (the same for Instagram), `browser_http` (the transport).
"""

import argparse
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from clacoto_tools.browser.browser_http import (browser_http_close, browser_http_goto,
                                   browser_http_open, browser_http_wait)
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

TIKTOK_URL = 'https://www.tiktok.com'
TIKTOK_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
             '(KHTML, like Gecko) Chrome/124 Safari/537.36')
# Search renders live: 'Followers' appears once the list is complete.
TIKTOK_WAIT = 'Followers'

# A candidate row in the page text: an avatar with alt, name, handle, counters.
# The card gives no href links (the click hangs on a handler) — read the text.
TIKTOK_ROW = re.compile(
    r'!\[Avatar for ([^\]]+)\]\n([^\n]*)\n([^\n]*)\n([\d.,KM]+)\nFollowers'
    r'(?:\s*·\s*\n([\d.,KM]+)\nLikes)?')


def tiktok_exists(handles: list) -> dict:
    """Whether the handles are alive: `{handle: True/False}` via oembed, one request each.

    Search: are these tiktok handles alive, does this tiktok account exist, handle check via oembed

    400 means the handle does not exist; any other answer (461, timeout) is not
    "no" but "not asked": such handles are absent from the dict, telling
    absence from unknown.
    """
    out = {}
    for h in handles:
        req = urllib.request.Request(
            f'{TIKTOK_URL}/oembed?url=' + urllib.parse.quote(f'{TIKTOK_URL}/@{h}', safe=''),
            headers={'User-Agent': TIKTOK_UA})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                out[h] = bool(json.loads(r.read()).get('author_name'))
        except urllib.error.HTTPError as e:
            if e.code == 400:
                out[h] = False
        except Exception:
            pass

    return out


def tiktok_search(query: str, proxy: str = '', browser: str = '') -> list:
    """Candidates by name/city: `[{handle, text}]` from the `search/user` page.

    Search: tiktok accounts by name and city, find a tiktok handle by name, search user candidates

    The card row is read from the text (the page gives no href links):
    `{handle, name, followers, likes}`. The result feed is noisy: names close
    in letters surface above the exact match — the full list is candidates,
    not a verdict.
    """
    sid = browser_http_open('tiktok-search', proxy, browser)
    try:
        browser_http_goto(sid, f'{TIKTOK_URL}/search/user?q='
                          + urllib.parse.quote(query), 'load', 60000)
        out, seen = [], set()
        for m in TIKTOK_ROW.finditer(browser_http_wait(sid, TIKTOK_WAIT, tries=8).get('text') or ''):
            h = m[1].strip()
            if h.lower() not in seen:
                seen.add(h.lower())
                out.append({'handle': h, 'name': m[2].strip(),
                            'followers': _num(m[4]), 'likes': _num(m[5] or '')})

        return out
    finally:
        browser_http_close(sid)


def tiktok_profile(handle: str, proxy: str = '', browser: str = '') -> dict:
    """The profile card: `{handle, found, name, bio, followers, following, videos}`.

    Search: tiktok profile card with followers, bio and counters of a tiktok account, read someone's tiktok page

    Goes straight to `/@handle`; if that trips the slider captcha (it happens on
    an address TikTok already knows), the second attempt runs through
    `search/user?q=` — search never hands out the captcha. `following` — who it
    follows: for OSINT this field is often worth more than followers (a
    person's local graph).
    """
    sid = browser_http_open('tiktok-profile', proxy, browser)
    try:
        browser_http_goto(sid, f'{TIKTOK_URL}/@{handle}', 'domcontentloaded', 60000)
        text = browser_http_wait(sid, 'Followers', tries=8).get('text') or ''
        if 'Followers' not in text:
            if not _search_hit(sid, handle):
                return {'handle': handle, 'found': False}
            # the page opened only on the second attempt — read the fresh snapshot,
            # the old one (captcha) is unparseable
            text = browser_http_wait(sid, 'Followers', tries=8).get('text') or ''

        return {'handle': handle, 'found': True, **_profile_fields(text)}
    finally:
        browser_http_close(sid)


def tiktok_main(argv: list[str] | None = None) -> int:
    """CLI: python3 -m clacoto_tools.tiktok.tiktok exists|search|profile — handles and pages without login.

    Search: tiktok from the command line, check tiktok handles as cli, read a tiktok profile from the shell
    """
    parser = ToolArgumentParser(description='tiktok without login')
    sub = parser.add_subparsers(dest='command', required=True)

    ex = sub.add_parser('exists', help='whether the handles are alive (oembed, no browser)')
    ex.add_argument('handles', nargs='+')

    se = sub.add_parser('search', help='candidates by name/city')
    se.add_argument('query')
    se.add_argument('--proxy', default='')
    se.add_argument('--browser', default='', help='the container address, if not from .env')

    pr = sub.add_parser('profile', help='the profile card')
    pr.add_argument('handle')
    pr.add_argument('--proxy', default='')
    pr.add_argument('--browser', default='')

    args = parser.parse_args(argv)
    if args.command == 'exists':
        for h, ok in tiktok_exists(args.handles).items():
            print(f'{h:30} {"alive" if ok else "missing"}')
    elif args.command == 'search':
        for r in tiktok_search(args.query, args.proxy, args.browser):
            print(f"@{r['handle']:25} {r['name']:28} {r['followers']:>8} followers")
    else:
        print(json.dumps(tiktok_profile(args.handle, args.proxy, args.browser),
                         ensure_ascii=False, indent=1))

    return 0


def _search_hit(sid: str, handle: str) -> bool:
    """The same address but from search: the captcha admits those from `search/user`."""
    browser_http_goto(sid, f'{TIKTOK_URL}/search/user?q=' + urllib.parse.quote(handle),
                      'load', 60000)
    browser_http_wait(sid, TIKTOK_WAIT, tries=8)
    browser_http_goto(sid, f'{TIKTOK_URL}/@{handle}', 'domcontentloaded', 60000)

    return 'Followers' in (browser_http_wait(sid, 'Followers', tries=8).get('text') or '')


def _profile_fields(text: str) -> dict:
    """Fields from the profile page: names in `##` headings, counters fused with numbers."""
    heads = [l[3:].strip() for l in text.splitlines() if l.startswith('## ')]

    return {'name': heads[0] if heads else '', 'bio': heads[1] if len(heads) > 1 else '',
            'followers': _num(text, r'([\d.,KM]+)\s*Followers'),
            'following': _num(text, r'([\d.,KM]+)\s*Following'),
            'videos': 0 if 'not published' in text.lower() else _num(text, r'([\d.,KM]+)\s*videos')}


def _num(text: str, pattern: str = '') -> int:
    """A number from "24.5K" or from a line by pattern; TikTok writes K and M.

    The suffix is read before dropping the dot: "24.5K" is twenty-four and a
    half thousand, not two hundred forty-five. No pattern match means the
    page carries no counter — that is zero, not a broken page.
    """
    if pattern:
        m = re.search(pattern, text, re.I)
        if not m:
            return 0
        text = m[1]
    raw = text.replace(',', '').strip().upper()
    if not raw:
        return 0
    for suf, mult in (('M', 1_000_000), ('K', 1_000)):
        if raw.endswith(suf):
            return int(float(raw[:-1]) * mult)

    return int(raw.replace('.', ''))


if __name__ == '__main__':
    raise SystemExit(tiktok_main())
