"""Browser profiles: `User-Agent` and the headers consistent with it.

Search: browser profiles with consistent headers, user agent plus its header set, random user agent alone is little
Documentation: useragent_profiles

Substituting a random `User-Agent` string is little — and that is the main thing
to know about it. A site looks not at the string but at the **set**: Chrome 131
on Windows shows up, yet `Sec-CH-UA-Platform` says "Linux", `Accept-Language` is
empty, and there are no `Sec-Fetch-*` at all — that is not a human. Such a guest
stands out more than no substitution at all: plain `python-httpx/0.27` is at
least honest.

So this is not a list of strings but **profiles**: each has its own string, its
own platform, its own client hints, and its own language. A profile is taken
whole.

## ⚠⚠ Versions age, and that is not a bug in the list

Chrome ships once a month. A profile from two years ago looks like a person who
has not updated their browser for two years — there are few such, and they stand
out. The list is edited together with code edits; the date of the last update is
in `USERAGENT_UPDATED_AT`, and it shows whether it is due.

## ⚠ Weights, not equal shares

Chrome on Windows is two thirds of live traffic, Safari on iPhone a noticeable
part, Firefox on Linux a rarity. Equal shares per profile produce a set where
every tenth guest sits on Linux, and that is visible in any analytics.

## What is not here

Canvas, font and WebGL fingerprint spoofing. That is the browser's business, not
the headers': the `User-Agent` string says who the guest claimed to be, the
fingerprint — who they turned out to be. This module owns the former.
"""

import random

# When the list was last edited. ⚠ Not decoration: it shows that versions have
# aged (see the header). Edit the list — edit the date too.
USERAGENT_UPDATED_AT = '2026-10-15'

# Live browser profiles: string, platform, client hints, language and weight.
#
# ⚠⚠ `sec_ch_ua` must match the version in the string. Chrome sends both, and a
# site comparing them sees the forgery instantly — and everyone who cares does
# compare them.
#
# ⚠ Safari and Firefox have NO client hints at all, and the empty value here is
# not unfinished work: only the Chromium family sends them. Attaching them to
# Safari gives you away with the very thing you tried to cover with.
USERAGENT_PROFILES = (
    {
        'code': 'chrome-win',
        'title': 'Chrome 141 · Windows 11',
        'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      'Chrome/141.0.0.0 Safari/537.36',
        'platform': 'Windows',
        'sec_ch_ua': '"Chromium";v="141", "Not=A?Brand";v="24", '
                     '"Google Chrome";v="141"',
        'mobile': False,
        'language': 'uk-UA,uk;q=0.9,ru;q=0.8,en-US;q=0.7,en;q=0.6',
        'weight': 34,
    },
    {
        'code': 'chrome-android',
        'title': 'Chrome 141 · Android 14',
        'user_agent': 'Mozilla/5.0 (Linux; Android 14; SM-S918B) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      'Chrome/141.0.0.0 Mobile Safari/537.36',
        'platform': 'Android',
        'sec_ch_ua': '"Chromium";v="141", "Not=A?Brand";v="24", '
                     '"Google Chrome";v="141"',
        'mobile': True,
        'language': 'uk-UA,uk;q=0.9,ru;q=0.8,en-US;q=0.7,en;q=0.6',
        'weight': 26,
    },
    {
        'code': 'safari-iphone',
        'title': 'Safari 18 · iPhone (iOS 18)',
        'user_agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) '
                      'AppleWebKit/605.1.15 (KHTML, like Gecko) '
                      'Version/18.1 Mobile/15E148 Safari/604.1',
        'platform': '',
        'sec_ch_ua': '',
        'mobile': True,
        'language': 'uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7',
        'weight': 16,
    },
    {
        'code': 'chrome-mac',
        'title': 'Chrome 141 · macOS',
        'user_agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      'Chrome/141.0.0.0 Safari/537.36',
        'platform': 'macOS',
        'sec_ch_ua': '"Chromium";v="141", "Not=A?Brand";v="24", '
                     '"Google Chrome";v="141"',
        'mobile': False,
        'language': 'uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7',
        'weight': 8,
    },
    {
        'code': 'edge-win',
        'title': 'Edge 141 · Windows 11',
        'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      'Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0',
        'platform': 'Windows',
        'sec_ch_ua': '"Chromium";v="141", "Not=A?Brand";v="24", '
                     '"Microsoft Edge";v="141"',
        'mobile': False,
        'language': 'uk-UA,uk;q=0.9,ru;q=0.8,en-US;q=0.7,en;q=0.6',
        'weight': 7,
    },
    {
        'code': 'safari-mac',
        'title': 'Safari 18 · macOS',
        'user_agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                      'AppleWebKit/605.1.15 (KHTML, like Gecko) '
                      'Version/18.1 Safari/605.1.15',
        'platform': '',
        'sec_ch_ua': '',
        'mobile': False,
        'language': 'uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7',
        'weight': 5,
    },
    {
        'code': 'firefox-win',
        'title': 'Firefox 133 · Windows 11',
        'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) '
                      'Gecko/20100101 Firefox/133.0',
        'platform': '',
        'sec_ch_ua': '',
        'mobile': False,
        'language': 'uk-UA,uk;q=0.8,ru;q=0.6,en-US;q=0.4,en;q=0.2',
        'weight': 4,
    },
)

# Headers every live browser sends when following a link.
#
# ⚠⚠ `Sec-Fetch-*` — not a trifle. The browser itself sends them, spoofers
# forget to, and a request without them under a modern `User-Agent` looks
# exactly like what it is.
#
# ⚠⚠ The set was taken from NAVIGATION and does not suit a live browser whole:
# there these headers attach to the context, i.e. to styles and scripts too, and
# Chromium will not send a subrequest with a hand-set `Sec-Fetch-*` at all. The
# browser pool filters the set itself (`browser_pool._pool_headers`) — calling
# it the same way as before stays correct; the breakdown is in
# `clacoto-tools/docs/tool/browser_control.md`, §2.1.
#
# ⚠⚠ `Accept-Encoding` is deliberately NOT here, and it is not forgetfulness.
# The client sets it itself — with what it can actually decompress. If we
# declared `br` while the library has no brotli, the server would send a
# compressed body that never unpacks: the page arrives as binary garbage, the
# parse finds zero products, and it looks like "the store emptied out". Caught
# exactly that way: after the headers were substituted, a search that used to
# find fifteen products started finding zero.
USERAGENT_COMMON_HEADERS = {
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,'
              'image/avif,image/webp,image/apng,*/*;q=0.8,'
              'application/signed-exchange;v=b3;q=0.7',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Sec-Fetch-User': '?1',
    'Upgrade-Insecure-Requests': '1',
}


def useragent_list() -> list:
    """All directory profiles — as they are.

    Search: all browser profiles in the directory, list user agent presets, which browser faces do we have

    ⚠ Copies, not the dicts themselves: the caller stores them in a database and
    edits them, and the edit must not change the directory for the whole process.
    """
    return [dict(row) for row in USERAGENT_PROFILES]


def useragent_find(code: str) -> dict:
    """A profile by code; no such code — an empty dict.

    Search: profile by its code, look up one user agent profile, get the chrome profile by code

    An empty dict, not a refusal: the code comes from a database where a row may
    have survived from a profile removed from the directory. That is "we do not
    know who to introduce ourselves as", not a reason to drop the order.
    """
    for row in USERAGENT_PROFILES:
        if row['code'] == str(code or ''):
            return dict(row)

    return {}


def useragent_pick(codes=(), rand: random.Random = None) -> dict:
    """A profile by weights; `codes` narrows the choice to the ones listed.

    Search: profile picked by weights, random browser profile with narrow codes, choose a user agent by weight

    Args:
        codes: the codes to choose from. Empty — from all of them.
        rand: the randomness source; tests need their own.

    ⚠ Weights, not equal shares: Chrome on Windows is two thirds of live traffic,
    Firefox on Linux a rarity. An even pick yields a set where every tenth guest
    sits on a rarity, and that is visible in any analytics.
    """
    rand = rand or random
    pool = [row for row in USERAGENT_PROFILES
            if not codes or row['code'] in set(codes)]
    if not pool:
        return {}

    return dict(rand.choices(pool, weights=[row['weight'] for row in pool],
                             k=1)[0])


def useragent_headers(profile: dict, referer: str = '') -> dict:
    """Request headers consistent with the profile.

    Search: headers consistent with the profile, user agent with matching sec ch ua, request headers matching the browser

    Args:
        profile: a profile dict (`useragent_pick`, `useragent_find`).
        referer: where we "came from". Empty — a direct visit, and `Sec-Fetch-Site`
            stays `none`; given — a browser would send `same-origin`.

    ⚠⚠ Client hints are set **only** for those who send them. Safari and Firefox
    have none at all, and attaching them gives you away with the very thing you
    tried to cover with.

    ⚠ An empty profile — empty headers, not a default: "we do not know who to
    introduce ourselves as" is more honest than guessing an introduction.
    """
    if not profile or not profile.get('user_agent'):
        return {}

    headers = dict(USERAGENT_COMMON_HEADERS)
    headers['User-Agent'] = profile['user_agent']
    headers['Accept-Language'] = profile.get('language', 'en-US,en;q=0.9')

    if profile.get('sec_ch_ua'):
        headers['Sec-CH-UA'] = profile['sec_ch_ua']
        headers['Sec-CH-UA-Mobile'] = '?1' if profile.get('mobile') else '?0'
        if profile.get('platform'):
            headers['Sec-CH-UA-Platform'] = f'"{profile["platform"]}"'

    if referer:
        headers['Referer'] = referer
        # Navigating within the site is not a direct visit, and the browser says so.
        headers['Sec-Fetch-Site'] = 'same-origin'

    return headers
