"""Browser fingerprint generator: a full header set that never repeats twice.

Search: browser fingerprint generator, header set that never repeats twice, fifty distinct guests from one generator
Documentation: useragent_profiles

Seven profiles for a whole installation means seven identical guests. A store
getting fifty orders a day from one of seven strings sees them as seven people
placing ten orders each. The generator gives **its own set to each card**:
browser version, device model, language order, window size — all within the
ranges where real people actually differ.

## ⚠⚠ Not everything varies, and that is the whole job

A random set produces an impossible guest: Chrome on an iPhone, Safari with
`Sec-CH-UA`, a mobile `User-Agent` with a 1920×1080 window. Such a fingerprint
is unique — and instantly recognized as forged, i.e. worse than a repeating one.

So the generator varies **only what varies among people**:

| Varies | Never varies |
|--------|--------------|
| browser major version | the "platform ↔ string ↔ hints" link |
| OS version, device model | presence of `Sec-CH-UA` on non-Chromium |
| language order and weights | mobility with a desktop window |
| window size (from real ones) | the minor part of the Chrome version (frozen) |

## ⚠⚠ The version is tied to the real engine

`USERAGENT_MAKE_CHROME` is a version window around the Chromium inside the
browser image. Claiming 155 when the engine is 151 means lying about yourself to
anyone who checks the string against behavior: the supported-feature set differs
between versions, and checking it from a page costs nothing.

⚠ When editing the browser image, edit this window too. The mismatch breaks
nothing visible — it just makes the fingerprint stand out.

## ⚠ The fingerprint is computed over the set, not the string

`fingerprint` — a hash of the whole set: string, language, window, timezone. Two
cards with the same string but different windows are different guests; with
everything identical — one guest, and there is no reason to start a second.
"""

import hashlib
import json
import random

from clacoto_tools.useragent_.useragent_ import USERAGENT_COMMON_HEADERS

# Chrome major versions we claim, with their shares. ⚠⚠ A window around the
# Chromium in the browser image (see the header): people update, but not
# instantly, and don't lag a year behind. The newest version — for most, the
# previous ones — for the tail.
USERAGENT_MAKE_CHROME = ((155, 55), (154, 25), (153, 12), (152, 8))

# The same for Firefox: it updates on its own schedule and trails Chrome in numbering.
USERAGENT_MAKE_FIREFOX = ((147, 55), (146, 28), (145, 17))

# Safari and iOS versions — as pairs: Safari on iPhone is never newer than the system.
USERAGENT_MAKE_IOS = (
    ('18_6', '18.6', 40), ('18_5', '18.5', 22), ('18_1', '18.1', 14),
    ('17_7', '17.6', 14), ('26_0', '26.0', 10),
)

# Android models common in Ukraine. ⚠ Paired with the system version: Android 15
# on a three-year-old model happens, Android 10 on a new one — never.
USERAGENT_MAKE_ANDROID = (
    ('SM-S928B', '15', 8), ('SM-S918B', '14', 10), ('SM-A556E', '15', 9),
    ('SM-A546E', '14', 8), ('SM-A356E', '14', 7), ('SM-A146P', '14', 6),
    ('Pixel 9', '15', 5), ('Pixel 8', '15', 5), ('Pixel 7', '14', 4),
    ('2201116SG', '13', 5), ('23021RAA2Y', '14', 5), ('2311DRK48G', '14', 5),
    ('CPH2451', '14', 4), ('CPH2565', '15', 4), ('RMX3771', '14', 4),
    ('V2339', '14', 3), ('M2101K6G', '13', 3), ('SM-A245F', '14', 5),
)

# Windows versions in the string. ⚠ `NT 10.0` on both Windows 10 and 11:
# Microsoft did not change the number, so the string cannot tell them apart.
# One variant only.
USERAGENT_MAKE_WINDOWS = 'Windows NT 10.0; Win64; x64'

# macOS versions in the Chrome string. ⚠ `10_15_7` is frozen by Apple and Google:
# new systems send the same, and a "truthful" 14_6 would expose the forgery.
USERAGENT_MAKE_MAC = '10_15_7'

# Language sets a Ukrainian shopper runs into. ⚠⚠ Not a random permutation: a
# browser's order and weights are strictly descending, and the set reflects a
# real person's choice in settings.
USERAGENT_MAKE_LANGUAGES = (
    ('uk-UA,uk;q=0.9,ru;q=0.8,en-US;q=0.7,en;q=0.6', 30),
    ('uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7', 22),
    ('uk,ru;q=0.9,en-US;q=0.8,en;q=0.7', 14),
    ('ru-UA,ru;q=0.9,uk;q=0.8,en-US;q=0.7,en;q=0.6', 12),
    ('uk-UA,uk;q=0.8,ru;q=0.6,en-US;q=0.4,en;q=0.2', 10),
    ('ru,uk;q=0.9,en;q=0.8', 7),
    ('en-US,en;q=0.9,uk;q=0.8', 5),
)

# Desktop browser window sizes — from real resolutions minus panels.
USERAGENT_MAKE_DESKTOP_VIEW = (
    ((1536, 730), 18), ((1920, 955), 16), ((1366, 625), 14), ((1440, 790), 10),
    ((1280, 585), 9), ((1600, 820), 8), ((2560, 1300), 7), ((1680, 870), 6),
    ((1920, 915), 6), ((1512, 790), 6),
)

# The same for phones: width in CSS pixels, not matrix dots.
USERAGENT_MAKE_MOBILE_VIEW = (
    ((360, 800), 22), ((393, 852), 16), ((412, 915), 14), ((390, 844), 12),
    ((414, 896), 9), ((375, 812), 8), ((430, 932), 7), ((360, 780), 6),
    ((428, 926), 6),
)

# Timezones. ⚠ Kyiv almost always: a Ukrainian store's shopper sits in Ukraine,
# and a timezone not matching the exit country is a mismatch, not variety.
USERAGENT_MAKE_TIMEZONES = (('Europe/Kyiv', 92), ('Europe/Warsaw', 5),
                            ('Europe/Berlin', 3))

# Browser families and their shares of live traffic.
USERAGENT_MAKE_FAMILIES = (
    ('chrome-win', 32), ('chrome-android', 26), ('safari-iphone', 16),
    ('chrome-mac', 8), ('edge-win', 7), ('safari-mac', 5), ('firefox-win', 4),
    ('opera-win', 2),
)


def useragent_make(family: str = '', rand: random.Random = None) -> dict:
    """Build a browser fingerprint: string, headers, window, language, timezone.

    Search: build a browser fingerprint, string headers window language timezone, fresh unique browser persona

    Args:
        family: which family to build (`chrome-win`, `safari-iphone`, …). Empty —
            picked by live-traffic shares.
        rand: randomness source; tests need their own.

    Returns:
        `{'family', 'title', 'user_agent', 'platform', 'mobile', 'language',
          'viewport': {'width', 'height'}, 'timezone', 'headers',
          'fingerprint'}`.

    ⚠⚠ A **consistent** set is returned, not a random one. Chrome on an iPhone,
    Safari with `Sec-CH-UA`, a mobile string at a 1920 window — unique and
    instantly recognized as forged (see the module header).
    """
    rand = rand or random
    family = family or _pick(USERAGENT_MAKE_FAMILIES, rand)
    build = _BUILDERS.get(family)
    if not build:
        return {}

    shape = build(rand)
    shape['family'] = family
    shape['language'] = _pick(USERAGENT_MAKE_LANGUAGES, rand)
    shape['timezone'] = _pick(USERAGENT_MAKE_TIMEZONES, rand)
    width, height = _pick(
        USERAGENT_MAKE_MOBILE_VIEW if shape['mobile']
        else USERAGENT_MAKE_DESKTOP_VIEW, rand)
    shape['viewport'] = {'width': width, 'height': height}
    shape['headers'] = useragent_make_headers(shape)
    shape['fingerprint'] = useragent_make_fingerprint(shape)

    return shape


def useragent_make_headers(shape: dict) -> dict:
    """The set's headers — the same rules as for the ready-made profiles.

    Search: headers of a generated set, same header rules as ready profiles, matching headers for a made fingerprint

    ⚠ Client hints go only to the Chromium family: Safari and Firefox have none
    at all, and attaching them gives you away with the very thing you covered
    with (`clacoto-tools/docs/tool/useragent_profiles.md`).
    """
    headers = dict(USERAGENT_COMMON_HEADERS)
    headers['User-Agent'] = shape['user_agent']
    headers['Accept-Language'] = shape['language']

    if shape.get('sec_ch_ua'):
        headers['Sec-CH-UA'] = shape['sec_ch_ua']
        headers['Sec-CH-UA-Mobile'] = '?1' if shape['mobile'] else '?0'
        if shape.get('platform'):
            headers['Sec-CH-UA-Platform'] = f'"{shape["platform"]}"'

    return headers


def useragent_make_fingerprint(shape: dict) -> str:
    """The set's fingerprint — how one card differs from another.

    Search: how one card differs from another, fingerprint of the generated set, uniqueness signature of a persona

    ⚠ Computed over the **set**, not the string: two cards with one string but
    different windows and languages are different guests. The hash exists so the
    database checks uniqueness with one key, not a field-by-field scan.
    """
    parts = [shape.get('user_agent', ''), shape.get('language', ''),
             shape.get('timezone', ''),
             str(shape.get('viewport', {}).get('width', '')),
             str(shape.get('viewport', {}).get('height', ''))]

    return hashlib.sha256('|'.join(parts).encode('utf-8')).hexdigest()


def useragent_make_many(count: int, taken=(), tries: int = 8,
                        rand: random.Random = None) -> list:
    """A batch of sets with no repeats; `taken` — fingerprints that already exist.

    Search: batch of fingerprints with no repeats, many sets avoiding taken ones, generate a hundred personas

    ⚠ A repeat is not an error but exhaustion: combinations are finite, and at
    hundreds of sets they start colliding. So a try repeats `tries` times, then
    the set is simply skipped — fewer come back than asked, and the caller sees
    it in the list length.
    """
    rand = rand or random
    busy = set(taken or ())
    made = []

    for _ in range(max(0, int(count))):
        for _ in range(max(1, int(tries))):
            shape = useragent_make(rand=rand)
            if shape and shape['fingerprint'] not in busy:
                busy.add(shape['fingerprint'])
                made.append(shape)
                break

    return made


# ── implementation details ─────────────────────────────────────────────────

def _pick(weighted, rand: random.Random):
    """A value from "what, share" pairs; triples — the first two fields are the value."""
    rows = list(weighted)
    weights = [row[-1] for row in rows]
    got = rand.choices(rows, weights=weights, k=1)[0]

    return got[0] if len(got) == 2 else tuple(got[:-1])


def _chrome_hints(major: int, brand: str = 'Google Chrome') -> str:
    """`Sec-CH-UA` for a version. ⚠ Chrome's brand order is its own and constant."""
    return (f'"Chromium";v="{major}", "Not=A?Brand";v="24", '
            f'"{brand}";v="{major}"')


def _build_chrome_win(rand) -> dict:
    major = _pick(USERAGENT_MAKE_CHROME, rand)

    return {
        'title': f'Chrome {major} · Windows',
        'user_agent': f'Mozilla/5.0 ({USERAGENT_MAKE_WINDOWS}) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      f'Chrome/{major}.0.0.0 Safari/537.36',
        'platform': 'Windows', 'mobile': False,
        'sec_ch_ua': _chrome_hints(major),
    }


def _build_chrome_mac(rand) -> dict:
    major = _pick(USERAGENT_MAKE_CHROME, rand)

    return {
        'title': f'Chrome {major} · macOS',
        'user_agent': f'Mozilla/5.0 (Macintosh; Intel Mac OS X {USERAGENT_MAKE_MAC}) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      f'Chrome/{major}.0.0.0 Safari/537.36',
        'platform': 'macOS', 'mobile': False,
        'sec_ch_ua': _chrome_hints(major),
    }


def _build_chrome_android(rand) -> dict:
    major = _pick(USERAGENT_MAKE_CHROME, rand)
    model, android = _pick(USERAGENT_MAKE_ANDROID, rand)

    return {
        'title': f'Chrome {major} · Android {android} ({model})',
        'user_agent': f'Mozilla/5.0 (Linux; Android {android}; {model}) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      f'Chrome/{major}.0.0.0 Mobile Safari/537.36',
        'platform': 'Android', 'mobile': True,
        'sec_ch_ua': _chrome_hints(major),
    }


def _build_edge_win(rand) -> dict:
    major = _pick(USERAGENT_MAKE_CHROME, rand)

    return {
        'title': f'Edge {major} · Windows',
        'user_agent': f'Mozilla/5.0 ({USERAGENT_MAKE_WINDOWS}) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      f'Chrome/{major}.0.0.0 Safari/537.36 Edg/{major}.0.0.0',
        'platform': 'Windows', 'mobile': False,
        'sec_ch_ua': _chrome_hints(major, 'Microsoft Edge'),
    }


def _build_opera_win(rand) -> dict:
    major = _pick(USERAGENT_MAKE_CHROME, rand)
    # ⚠ Its own numbering: Opera trails Chromium by roughly forty versions.
    opera = major - 40

    return {
        'title': f'Opera {opera} · Windows',
        'user_agent': f'Mozilla/5.0 ({USERAGENT_MAKE_WINDOWS}) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      f'Chrome/{major}.0.0.0 Safari/537.36 OPR/{opera}.0.0.0',
        'platform': 'Windows', 'mobile': False,
        'sec_ch_ua': _chrome_hints(major, 'Opera'),
    }


def _build_safari_iphone(rand) -> dict:
    ios, safari = _pick(USERAGENT_MAKE_IOS, rand)

    return {
        'title': f'Safari {safari} · iPhone (iOS {ios.replace("_", ".")})',
        'user_agent': f'Mozilla/5.0 (iPhone; CPU iPhone OS {ios} like Mac OS X) '
                      'AppleWebKit/605.1.15 (KHTML, like Gecko) '
                      f'Version/{safari} Mobile/15E148 Safari/604.1',
        # ⚠ No platform or hints: Safari never sends them.
        'platform': '', 'mobile': True, 'sec_ch_ua': '',
    }


def _build_safari_mac(rand) -> dict:
    _, safari = _pick(USERAGENT_MAKE_IOS, rand)

    return {
        'title': f'Safari {safari} · macOS',
        'user_agent': f'Mozilla/5.0 (Macintosh; Intel Mac OS X {USERAGENT_MAKE_MAC}) '
                      'AppleWebKit/605.1.15 (KHTML, like Gecko) '
                      f'Version/{safari} Safari/605.1.15',
        'platform': '', 'mobile': False, 'sec_ch_ua': '',
    }


def _build_firefox_win(rand) -> dict:
    major = _pick(USERAGENT_MAKE_FIREFOX, rand)

    return {
        'title': f'Firefox {major} · Windows',
        'user_agent': f'Mozilla/5.0 ({USERAGENT_MAKE_WINDOWS}; rv:{major}.0) '
                      f'Gecko/20100101 Firefox/{major}.0',
        'platform': '', 'mobile': False, 'sec_ch_ua': '',
    }


# Family → how to build it. ⚠ An explicit dict, not a function lookup by name:
# the family set is part of the contract, and an unknown name must return an
# empty answer, not crash somewhere inside.
_BUILDERS = {
    'chrome-win': _build_chrome_win,
    'chrome-mac': _build_chrome_mac,
    'chrome-android': _build_chrome_android,
    'edge-win': _build_edge_win,
    'opera-win': _build_opera_win,
    'safari-iphone': _build_safari_iphone,
    'safari-mac': _build_safari_mac,
    'firefox-win': _build_firefox_win,
}


def _main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog='python -m useragent_.useragent_make',
        description='Browser fingerprints: string, headers, window, language, timezone.')
    parser.add_argument('count', nargs='?', type=int, default=5)
    parser.add_argument('--family', default='', help='this family only')
    parser.add_argument('--seed', type=int, default=0, help='repeatable set')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    rand = random.Random(args.seed) if args.seed else None
    rows = ([useragent_make(args.family, rand) for _ in range(args.count)]
            if args.family else useragent_make_many(args.count, rand=rand))

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            view = row['viewport']
            print(f'{row["title"]:44} {view["width"]}×{view["height"]:<5} '
                  f'{row["timezone"]:14} {row["fingerprint"][:8]}')
            print(f'   {row["user_agent"]}')

    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
