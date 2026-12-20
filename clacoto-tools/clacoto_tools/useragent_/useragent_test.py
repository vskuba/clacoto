"""`useragent_` directory tests: profiles, weights, consistent headers — offline.

The module is pure data and functions without I/O: nothing is mocked, everything
is checked directly. A few tests hold the directory invariants (hint version ↔
version in the string, weights, the `Accept-Encoding` ban) — they must collapse
if the list is edited only halfway.
"""
import random
import re

from clacoto_tools.useragent_.useragent_ import (
    USERAGENT_COMMON_HEADERS, USERAGENT_PROFILES,
    useragent_find, useragent_headers, useragent_list, useragent_pick,
)

FIELDS = {'code', 'title', 'user_agent', 'platform', 'sec_ch_ua', 'mobile',
          'language', 'weight'}


# ————— profile delivery —————

def test_list_returns_copies_not_the_reference():
    """The caller edits the delivery for itself — the directory does not change for the whole process."""
    rows = useragent_list()
    assert len(rows) == len(USERAGENT_PROFILES)

    rows[0]['user_agent'] = 'forgery'
    assert USERAGENT_PROFILES[0]['user_agent'] != 'forgery'


def test_find_returns_copy_of_the_profile():
    """`find` returns a copy: editing the answer will not leak into the directory."""
    got = useragent_find('chrome-win')
    assert got['user_agent']
    got['weight'] = -1
    assert useragent_find('chrome-win')['weight'] > 0


def test_find_unknown_code_or_none_gives_empty():
    """A code from the database may have survived a removed profile — that is an empty dict, not a refusal."""
    assert useragent_find('ie-6-on-winxp') == {}
    assert useragent_find(None) == {}
    assert useragent_find('') == {}


# ————— weighted pick —————

def test_pick_restricted_to_given_codes():
    """`codes` narrows the pool: the pick never steps outside the listed ones, at any seed."""
    allowed = {'safari-iphone', 'safari-mac'}
    for seed in range(30):
        got = useragent_pick(codes=allowed, rand=random.Random(seed))
        assert got['code'] in allowed, seed


def test_pick_with_unknown_codes_only_gives_empty():
    """No code recognized — the pool is empty, the answer is empty, not a crash."""
    assert useragent_pick(codes=('ghost',)) == {}


def test_pick_same_seed_gives_same_profile():
    """The seed decides everything: repeat the seed, repeat the pick."""
    assert useragent_pick(rand=random.Random(9)) == useragent_pick(rand=random.Random(9))


def test_pick_distribution_follows_weights():
    """Weights, not equal shares: a common profile is picked visibly more often than a rare one, but the rare one never disappears."""
    rand = random.Random(42)  # one generator for the whole sample, not a new seed per iteration
    picks = [useragent_pick(rand=rand)['code'] for _ in range(30000)]

    def share(code):
        return picks.count(code) / len(picks)

    assert share('chrome-win') > 0.25        # weight 34
    assert share('chrome-android') > 0.18    # weight 26
    assert 0 < share('firefox-win') < 0.08   # weight 4: a rarity, but it exists


# ————— headers —————

def test_headers_chrome_gets_full_consistent_set():
    """Chromium: common headers + string + language + all three client hints."""
    headers = useragent_headers(useragent_find('chrome-win'))

    assert set(USERAGENT_COMMON_HEADERS) <= set(headers)
    assert headers['User-Agent'] == useragent_find('chrome-win')['user_agent']
    assert headers['Accept-Language'].startswith('uk-UA')
    assert headers['Sec-CH-UA'] == useragent_find('chrome-win')['sec_ch_ua']
    assert headers['Sec-CH-UA-Mobile'] == '?0'
    assert headers['Sec-CH-UA-Platform'] == '"Windows"'


def test_headers_mobile_flag_tracks_the_profile():
    """`Sec-CH-UA-Mobile` — about the profile's mobility, not the string's."""
    assert useragent_headers(useragent_find('chrome-android'))['Sec-CH-UA-Mobile'] == '?1'
    assert useragent_headers(useragent_find('edge-win'))['Sec-CH-UA-Mobile'] == '?0'


def test_headers_safari_and_firefox_never_get_client_hints():
    """Only Chromium sends hints: attaching them to Safari gives you away."""
    for code in ('safari-iphone', 'safari-mac', 'firefox-win'):
        headers = useragent_headers(useragent_find(code))
        assert not [k for k in headers if k.startswith('Sec-CH-UA')], code
        assert headers['User-Agent'], code


def test_headers_empty_profile_gives_empty_headers():
    """"We don't know who to introduce ourselves as" is more honest than a guessed introduction."""
    assert useragent_headers({}) == {}
    assert useragent_headers({'code': 'broken', 'user_agent': ''}) == {}


def test_headers_profile_without_language_falls_back_to_en():
    """No language in the profile — the browser default, not a key with an empty value."""
    headers = useragent_headers({'user_agent': 'Mozilla/5.0 (Test)'})
    assert headers['Accept-Language'] == 'en-US,en;q=0.9'


def test_headers_with_referer_marks_same_origin():
    """Following a link is not a direct visit: `Referer` exists, `Sec-Fetch-Site` is no longer `none`."""
    plain = useragent_headers(useragent_find('chrome-win'))
    assert plain['Sec-Fetch-Site'] == 'none'
    assert 'Referer' not in plain

    ref = useragent_headers(useragent_find('chrome-win'), referer='https://shop.example/cart')
    assert ref['Referer'] == 'https://shop.example/cart'
    assert ref['Sec-Fetch-Site'] == 'same-origin'


def test_headers_never_advertise_accept_encoding():
    """`Accept-Encoding` is absent on purpose: the server would send a body the client cannot unpack."""
    for row in useragent_list():
        headers = useragent_headers(row)
        assert 'Accept-Encoding' not in headers, row['code']


def test_headers_caller_edits_do_not_touch_common_set():
    """The delivery is a copy: editing one order's headers does not spoil the set for neighboring orders."""
    headers = useragent_headers(useragent_find('chrome-win'))
    headers['Accept'] = 'text/plain'
    assert USERAGENT_COMMON_HEADERS['Accept'].startswith('text/html')


# ————— directory integrity —————

def test_profiles_have_unique_codes_and_all_fields():
    """Directory composition: codes do not repeat, fields are in place, weights are alive."""
    codes = [row['code'] for row in USERAGENT_PROFILES]
    assert len(codes) == len(set(codes))
    for row in USERAGENT_PROFILES:
        assert set(row) == FIELDS, row['code']
        assert isinstance(row['mobile'], bool) and row['weight'] > 0, row['code']


def test_profiles_client_hints_version_matches_ua_version():
    """Header invariant: `Sec-CH-UA` must match the Chrome version in the string.

    Chrome sends both; a mismatch an anti-bot site sees instantly, so a
    half-finished list edit (the string's version updated, hints forgotten) must
    drop this test.
    """
    for row in USERAGENT_PROFILES:
        found = re.search(r'Chrome/(\d+)', row['user_agent'])
        if not found:
            # Safari and Firefox: no `Chrome/` in the string — so no hints at all.
            assert not row['sec_ch_ua'], row['code']
            continue
        ua_major = int(found.group(1))
        hint_major = int(re.search(r'"Chromium";v="(\d+)"', row['sec_ch_ua']).group(1))
        assert hint_major == ua_major, row['code']

        brand = 'Microsoft Edge' if row['code'] == 'edge-win' else 'Google Chrome'
        assert f'"{brand}";v="{ua_major}"' in row['sec_ch_ua'], row['code']
        if row['code'] == 'edge-win':
            assert f'Edg/{ua_major}.0.0.0' in row['user_agent']
