"""`useragent_make` generator tests: set consistency, weights, uniqueness — offline.

No network or browser needed: the build is a pure function of the randomness
source, so the pair `random.Random(seed)` is everywhere. The core checks are
consistency: version in the string ↔ `Sec-CH-UA`, mobility ↔ window, absence of
hints on non-Chromium.
"""
import hashlib
import json
import random
import re

import clacoto_tools.useragent_.useragent_make as make_mod
from clacoto_tools.useragent_.useragent_ import USERAGENT_COMMON_HEADERS
from clacoto_tools.useragent_.useragent_make import (
    _BUILDERS, _pick,
    USERAGENT_MAKE_DESKTOP_VIEW, USERAGENT_MAKE_FAMILIES, USERAGENT_MAKE_IOS,
    USERAGENT_MAKE_LANGUAGES, USERAGENT_MAKE_MOBILE_VIEW, USERAGENT_MAKE_TIMEZONES,
    useragent_make, useragent_make_fingerprint, useragent_make_headers,
    useragent_make_many,
)

FAMILIES = {code for code, _ in USERAGENT_MAKE_FAMILIES}
MOBILE_FAMILIES = {'chrome-android', 'safari-iphone'}
DESKTOP_VIEWS = {tuple(view) for view, _ in USERAGENT_MAKE_DESKTOP_VIEW}
MOBILE_VIEWS = {tuple(view) for view, _ in USERAGENT_MAKE_MOBILE_VIEW}
SHAPE_KEYS = {'family', 'title', 'user_agent', 'platform', 'mobile', 'sec_ch_ua',
              'language', 'timezone', 'viewport', 'headers', 'fingerprint'}


# ————— build by family —————

def test_unknown_family_gives_empty_not_crash():
    """The family set is part of the contract: an unknown name gives an empty answer."""
    assert useragent_make('firefox-mac', rand=random.Random(0)) == {}
    assert useragent_make('', random.Random(0)) != {}  # empty — so any live one


def test_every_family_builds_a_complete_shape():
    """Any family returns all contract fields; language and timezone come from the live tables."""
    for seed, family in enumerate(sorted(_BUILDERS)):
        shape = useragent_make(family, rand=random.Random(seed))
        assert set(shape) == SHAPE_KEYS, family
        assert shape['family'] == family and shape['title'], family
        assert shape['language'] in {row[0] for row in USERAGENT_MAKE_LANGUAGES}
        assert shape['timezone'] in {row[0] for row in USERAGENT_MAKE_TIMEZONES}
        assert re.fullmatch(r'[0-9a-f]{64}', shape['fingerprint']), family


def test_family_without_arg_follows_traffic_shares():
    """Without a family a live one is taken: the set is the same families, common Chromium — more often than rare Opera."""
    drawn = [useragent_make(rand=random.Random(100 + i))['family'] for i in range(2000)]
    assert set(drawn) <= FAMILIES
    assert drawn.count('chrome-win') > drawn.count('opera-win')


def test_same_seed_rebuilds_the_same_fingerprint():
    """The seed pins the whole set: repeat the seed — repeat the fingerprint."""
    a = useragent_make('chrome-win', rand=random.Random(5))
    b = useragent_make('chrome-win', rand=random.Random(5))
    assert a == b


# ————— consistency: the generator's main thing —————

def test_chrome_versions_match_between_ua_and_client_hints():
    """`Chrome/N` in the string must equal `v=` in the hints — otherwise the forgery shows."""
    for seed, family in enumerate(('chrome-win', 'chrome-mac', 'chrome-android'), start=1):
        shape = useragent_make(family, rand=random.Random(seed))
        ua_major = int(re.search(r'Chrome/(\d+)', shape['user_agent']).group(1))
        assert int(re.search(r'"Chromium";v="(\d+)"', shape['sec_ch_ua']).group(1)) == ua_major
        assert f'"Google Chrome";v="{ua_major}"' in shape['headers']['Sec-CH-UA'], family


def test_edge_carries_edg_version_equal_to_chromium():
    """Edge: both `Edg/N` in the string and the brand in the hints — the same major version."""
    shape = useragent_make('edge-win', rand=random.Random(3))
    ua_major = int(re.search(r'Chrome/(\d+)', shape['user_agent']).group(1))
    assert f'Edg/{ua_major}.0.0.0' in shape['user_agent']
    assert f'"Microsoft Edge";v="{ua_major}"' in shape['headers']['Sec-CH-UA']


def test_opera_numbering_lags_chromium_by_forty():
    """Opera has its own numbering: `OPR/(N-40)` with `Chrome/N` — otherwise a mismatch."""
    shape = useragent_make('opera-win', rand=random.Random(4))
    ua_major = int(re.search(r'Chrome/(\d+)', shape['user_agent']).group(1))
    assert f'OPR/{ua_major - 40}.0.0.0' in shape['user_agent']
    assert f'"Opera";v="{ua_major}"' in shape['headers']['Sec-CH-UA']


def test_firefox_ua_holds_rv_and_matches_itself():
    """Firefox: `rv:` and `Firefox/` — one version, AppleWebKit is not its due."""
    shape = useragent_make('firefox-win', rand=random.Random(6))
    match = re.search(r'rv:(\d+)\.0\).*Firefox/\1\.0$', shape['user_agent'])
    assert match, shape['user_agent']
    assert 'AppleWebKit' not in shape['user_agent']


def test_safari_iphone_pairs_ios_and_safari_versions():
    """The `(iOS, Safari)` pair comes from the table: Safari on iPhone is never newer than the system."""
    for seed in range(5):
        shape = useragent_make('safari-iphone', rand=random.Random(seed))
        ios = re.search(r'CPU iPhone OS (\d+_\d+)', shape['user_agent']).group(1)
        safari = re.search(r'Version/([\d.]+)', shape['user_agent']).group(1)
        assert (ios, safari) in {(a, b) for a, b, _ in USERAGENT_MAKE_IOS}, seed


def test_viewport_and_mobile_flag_agree_with_family():
    """A mobile string at a 1920 window is a forgery: the window comes from the device class."""
    for seed, family in enumerate(sorted(_BUILDERS), start=10):
        shape = useragent_make(family, rand=random.Random(seed))
        view = (shape['viewport']['width'], shape['viewport']['height'])
        if family in MOBILE_FAMILIES:
            assert view in MOBILE_VIEWS and shape['mobile'] is True, family
        else:
            assert view in DESKTOP_VIEWS and shape['mobile'] is False, family
        if shape['sec_ch_ua']:
            flag = shape['headers']['Sec-CH-UA-Mobile']
            assert flag == ('?1' if shape['mobile'] else '?0'), family


def test_headers_include_common_set_without_exceptions():
    """The navigation set reaches every fingerprint whole (except `Accept-Encoding`)."""
    shape = useragent_make('chrome-win', rand=random.Random(0))
    for key, value in USERAGENT_COMMON_HEADERS.items():
        assert shape['headers'][key] == value, key
    assert 'Accept-Encoding' not in shape['headers']


# ————— headers from the shape —————

def test_headers_build_from_shape_by_the_same_rules():
    """Direct call: hints — only with `sec_ch_ua`, platform — only if given."""
    headers = useragent_make_headers({
        'user_agent': 'Mozilla/5.0 (Test)', 'language': 'uk,ru;q=0.9',
        'sec_ch_ua': '"Chromium";v="99"', 'mobile': False, 'platform': ''})
    assert headers['User-Agent'] == 'Mozilla/5.0 (Test)'
    assert headers['Accept-Language'] == 'uk,ru;q=0.9'
    assert headers['Sec-CH-UA'] == '"Chromium";v="99"'
    assert headers['Sec-CH-UA-Mobile'] == '?0'
    assert 'Sec-CH-UA-Platform' not in headers

    plain = useragent_make_headers({'user_agent': 'M', 'language': 'l',
                                    'sec_ch_ua': '', 'mobile': True, 'platform': 'Win'})
    assert not [k for k in plain if k.startswith('Sec-CH-UA')]


# ————— fingerprint —————

def test_fingerprint_is_sha256_of_the_shape_fields():
    """The fingerprint formula is pinned: `ua|language|timezone|width|height`, a sha256 hash."""
    shape = {'user_agent': 'UA', 'language': 'uk', 'timezone': 'Europe/Kyiv',
             'viewport': {'width': 1366, 'height': 625}, 'title': 'not in hash'}
    expected = hashlib.sha256('UA|uk|Europe/Kyiv|1366|625'.encode()).hexdigest()
    assert useragent_make_fingerprint(shape) == expected


def test_fingerprint_sees_window_language_timezone_but_not_title():
    """One string, different window/language/timezone — different guests; only the title — the same guest."""
    base = useragent_make('chrome-win', rand=random.Random(7))

    other = dict(base, viewport={'width': base['viewport']['width'],
                                 'height': base['viewport']['height'] - 10})
    assert useragent_make_fingerprint(other) != base['fingerprint']

    langs = [row[0] for row in USERAGENT_MAKE_LANGUAGES if row[0] != base['language']]
    assert useragent_make_fingerprint(dict(base, language=langs[0])) != base['fingerprint']

    zones = [row[0] for row in USERAGENT_MAKE_TIMEZONES if row[0] != base['timezone']]
    assert useragent_make_fingerprint(dict(base, timezone=zones[0])) != base['fingerprint']

    assert useragent_make_fingerprint(dict(base, title='renamed')) == base['fingerprint']


# ————— batch without repeats —————

def test_many_returns_requested_count_of_unique_fingerprints():
    """Batch: as many asked, that many fingerprints, and all distinct."""
    rows = useragent_make_many(30, rand=random.Random(1))
    assert len(rows) == 30
    assert len({row['fingerprint'] for row in rows}) == 30


def test_many_skips_fingerprints_already_taken():
    """`taken` — fingerprints already in the database: new ones must not repeat them even at the same seed."""
    old = {row['fingerprint'] for row in useragent_make_many(5, rand=random.Random(11))}
    fresh = useragent_make_many(5, taken=old, rand=random.Random(11))
    assert len(fresh) == 5
    assert len({row['fingerprint'] for row in fresh}) == 5
    assert not old & {row['fingerprint'] for row in fresh}


def test_many_gives_fewer_when_variants_run_out(monkeypatch):
    """Exhaustion is not an error: tries ran out, fewer came back than asked."""
    cycle = [{'fingerprint': f'fp-{i}', 'user_agent': f'ua-{i}'} for i in range(2)]
    calls = iter(cycle * 10)
    monkeypatch.setattr(make_mod, 'useragent_make', lambda **_: next(calls))
    rows = useragent_make_many(6, tries=1, rand=random.Random(0))
    assert [row['fingerprint'] for row in rows] == ['fp-0', 'fp-1']


def test_many_zero_or_negative_wants_nothing():
    """Zero and a negative number — an empty batch, not a crash."""
    assert useragent_make_many(0, rand=random.Random(0)) == []
    assert useragent_make_many(-5, rand=random.Random(0)) == []


# ————— weight breakdown —————

def test_pick_pair_gives_value_triple_gives_tuple_without_weight():
    """A "what, share" pair returns the value; a triple — all values except the share."""
    assert _pick((('only', 7),), random.Random(0)) == 'only'
    assert _pick((('model', 'os', 5),), random.Random(0)) == ('model', 'os')


def test_pick_follows_weights_over_many_draws():
    """90/10 means 90/10, not "equal after shuffling"."""
    drawn = [_pick((('a', 90), ('b', 10)), random.Random(seed)) for seed in range(3000)]
    assert 0.8 < drawn.count('a') / len(drawn) < 0.95


# ————— cli —————

def test_main_json_mode_prints_the_batch(monkeypatch, capsys):
    """`--json` prints the batch as valid json; the return code is zero."""
    monkeypatch.setattr('sys.argv', ['prog', '3', '--seed', '7', '--json'])
    assert make_mod._main() == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 3
    assert all(set(row) == SHAPE_KEYS for row in rows)


def test_main_family_mode_builds_only_that_family(monkeypatch, capsys):
    """`--family` does not stray: three sets — three Safaris on iPhone."""
    monkeypatch.setattr('sys.argv', ['prog', '3', '--family', 'safari-iphone',
                                     '--seed', '2', '--json'])
    assert make_mod._main() == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row['family'] for row in rows] == ['safari-iphone'] * 3
