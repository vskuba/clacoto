"""Tests for `geo_osm_address`: street form, box around a point, distance, mirror walk — offline.

Overpass is replaced with an `httpx` fake: query assembly, mirror order, the empty
fake database and the failure message are checked. No network in any test.
"""
import asyncio
import math
import types

import httpx
import pytest

import clacoto_tools.geo_.geo_osm_address as mod
from clacoto_tools.geo_.geo_osm_address import (
    GEO_OSM_ADDRESS_AGENT, GEO_OSM_ADDRESS_LIVING, geo_osm_address_around,
    geo_osm_address_box, geo_osm_address_metre, geo_osm_address_street,
)


# ————— street form (pure logic) —————

def test_street_type_moves_forward_and_shortens():
    """The map order («Теремська вулиця») becomes the order form («вул. Теремська»)."""
    assert geo_osm_address_street('Теремська вулиця') == 'вул. Теремська'
    assert geo_osm_address_street('вулиця Карпа Валовня') == 'вул. Карпа Валовня'
    assert geo_osm_address_street('Політехнічна вулиця') == 'вул. Політехнічна'
    assert geo_osm_address_street('Бессарабська площа') == 'пл. Бессарабська'
    assert geo_osm_address_street('Малий провулок') == 'пров. Малий'


def test_street_keeps_original_capitalization():
    """A slice of the ORIGINAL string comes back: name capitals are not lost."""
    assert geo_osm_address_street('Головна Вулиця') == 'вул. Головна'
    assert geo_osm_address_street('  Проспект   Перемоги  ') == 'просп. Перемоги'
    assert geo_osm_address_street('Проспект Перемоги') == 'просп. Перемоги'


def test_street_tail_kinds_stay_in_place():
    """«узвіз», «алея», «дорога» stand after the name — moving them ruins them."""
    for name in ('Андріївський узвіз', 'Паркова алея', 'Кільцева дорога'):
        assert geo_osm_address_street(name) == name, name
    # шосе is an exception: in an order it goes first (see the module docstring)
    assert geo_osm_address_street('Одеське шосе') == 'шосе Одеське'


def test_street_already_clean_or_bare_passes_through():
    """An already-short form, a bare type word and emptiness — unchanged."""
    assert geo_osm_address_street('вул. Теремська') == 'вул. Теремська'
    assert geo_osm_address_street('просп. Перемоги') == 'просп. Перемоги'
    assert geo_osm_address_street('вулиця') == 'вулиця'
    assert geo_osm_address_street('тупик') == 'тупик'
    assert geo_osm_address_street('Садова') == 'Садова'
    assert geo_osm_address_street('') == '' and geo_osm_address_street(None) == ''


def test_street_collapses_repeated_spaces():
    """Junk spaces from the database collapse, commas at the ends are cleaned off."""
    assert geo_osm_address_street('Теремська    вулиця') == 'вул. Теремська'
    assert geo_osm_address_street('вулиця, Кармелюка,') == 'вул. Кармелюка'


def test_street_word_containing_kind_is_not_a_type():
    """«Проспектна» is a proper name, not the type «проспект»: the line must stay as is."""
    assert geo_osm_address_street('Проспектна') == 'Проспектна'


# ————— geometry (pure math) —————

def test_metre_same_point_is_zero_and_symmetric():
    """Coincident points — zero; the distance does not depend on point order."""
    assert round(geo_osm_address_metre(50.4501, 30.5234, 50.4501, 30.5234)) == 0
    far = geo_osm_address_metre(50.4501, 30.5234, 50.4581, 30.5234)
    back = geo_osm_address_metre(50.4581, 30.5234, 50.4501, 30.5234)
    assert abs(far - back) < 1e-6
    assert 880 < far < 900  # 0.008° of latitude ≈ 890 m


def test_metre_longitude_shrinks_with_latitude():
    """A longitude degree at latitude 60° is twice shorter — the haversine must account for it."""
    low = geo_osm_address_metre(50.0, 30.0, 50.0, 30.01)
    high = geo_osm_address_metre(60.0, 30.0, 60.0, 30.01)
    assert abs(high / low - math.cos(math.radians(60)) / math.cos(math.radians(50))) < 0.01


def test_box_symmetric_and_lon_wider_than_lat():
    """The rectangle is centered; wider along longitude because the degree narrows toward the pole."""
    lat_min, lat_max, lon_min, lon_max = geo_osm_address_box(50.45, 30.52, 800)
    assert round(lat_min + lat_max, 6) == round(2 * 50.45, 6)
    assert round(lon_min + lon_max, 6) == round(2 * 30.52, 6)
    assert round(lat_max - lat_min, 4) == 0.0144   # 2*800/111320
    assert (lon_max - lon_min) > (lat_max - lat_min)


def test_box_pole_guard_stays_finite():
    """At the pole the cosine zeroes out — the longitude correction stays finite (COS_MIN)."""
    for lat in (89.0, -90.0):
        lat_min, lat_max, lon_min, lon_max = geo_osm_address_box(lat, 0.0, 800)
        assert math.isfinite(lon_min) and math.isfinite(lon_max)
        assert (lon_max - lon_min) == pytest.approx(5 * (lat_max - lat_min))  # 1/0.2


def test_around_builds_overpass_query_with_living_types(monkeypatch):
    """The query: residential types listed, around with radius and point, limit in out."""
    sink = []
    monkeypatch.setattr(mod, '_osm_ask', _ask_with([], sink))
    asyncio.run(geo_osm_address_around(50.45, 30.52))
    [query] = sink
    assert '|'.join(GEO_OSM_ADDRESS_LIVING) in query
    assert '(around:800,50.45,30.52)' in query      # default radius
    assert 'out center 300' in query                # default limit
    assert query.count('addr:housenumber') == 2     # the way and node branches


def test_around_custom_radius_limit_and_clean_rows(monkeypatch):
    """Usable rows — with a normalized street, metres and `line`; junk is skipped silently."""
    sink = []
    monkeypatch.setattr(mod, '_osm_ask', _ask_with(_rows(), sink))
    found = asyncio.run(geo_osm_address_around(50.4501, 30.5234, radius=150, limit=10))
    assert '(around:150,50.4501,30.5234)' in sink[0] and 'out center 10' in sink[0]

    assert [one['house'] for one in found] == ['7', '5'], 'nearest first'
    assert found[0]['street'] == 'вул. Кармелюка' and found[0]['line'] == 'вул. Кармелюка, 7'
    assert found[0]['metre'] == pytest.approx(44.5, abs=1)
    assert found[1]['postcode'] == '01001' and found[1]['city'] == 'Київ'
    assert found[1]['metre'] > found[0]['metre']
    assert len(found) == 2, 'rows without house/street/coords do not poison the list'


def test_around_numberless_house_row_skipped(monkeypatch):
    """A house with no number — not «вул. Садова, None» but a missing line."""
    rows = [{'type': 'node', 'lat': 50.45, 'lon': 30.52,
             'tags': {'addr:housenumber': '  ', 'addr:street': 'вулиця Садова'}}]
    monkeypatch.setattr(mod, '_osm_ask', _ask_with(rows, []))
    assert asyncio.run(geo_osm_address_around(50.45, 30.52)) == []


def test_osm_ask_tries_next_mirror_on_bad_code(monkeypatch):
    """A 500 on the first mirror is not a refusal: ask the second; header and body in place."""
    calls, inits = _patch_http(monkeypatch,
                               [_Answer(500), _Answer(200, _loaded([{'id': 7}]))])
    found = asyncio.run(mod._osm_ask('Q'))
    assert found == [{'id': 7}]
    assert [url for url, _ in calls] == list(mod.GEO_OSM_ADDRESS_SERVERS[:2])
    assert calls[0][1] == {'data': 'Q'}
    assert inits[0]['headers']['User-Agent'] == GEO_OSM_ADDRESS_AGENT   # without it, 406
    assert inits[0]['timeout'].connect == mod.GEO_OSM_ADDRESS_CONNECT   # a dead one drops out fast


def test_osm_ask_skips_alive_but_empty_mirror(monkeypatch):
    """A mirror alive (200) and empty (timestamp — a counter) is not an answer but a fake."""
    empty = {'osm3s': {'timestamp_osm_base': '117758'}, 'elements': []}
    calls, _ = _patch_http(monkeypatch, [_Answer(200, empty), _Answer(200, _loaded())])
    assert asyncio.run(mod._osm_ask('Q')) == [{'id': 1}]
    assert len(calls) == 2


def test_osm_ask_survives_dead_and_broken_mirrors(monkeypatch):
    """Silence, non-200 and broken json do not raise outward: move to the next mirror."""
    dead = httpx.ConnectError('dead', request=httpx.Request('POST', 'http://x/'))
    replies = [dead, _Answer(502), _Answer(200, json_fault=ValueError('no json')),
               _Answer(200, _loaded([{'id': 3}]))]
    _patch_http(monkeypatch, replies)
    assert asyncio.run(mod._osm_ask('Q')) == [{'id': 3}]


def test_osm_ask_says_so_when_all_mirrors_are_silent(monkeypatch):
    """All mirrors silent — a RuntimeError with the list of reasons, not an empty list."""
    _patch_http(monkeypatch, [_Answer(504)] * len(mod.GEO_OSM_ADDRESS_SERVERS))
    with pytest.raises(RuntimeError) as bad:
        asyncio.run(mod._osm_ask('Q'))
    assert 'did not answer' in str(bad.value) and '504' in str(bad.value)


# ————— the query and the Around walk (network faked) —————

def _rows():
    """Two usable houses (a way with center and a node), three broken OSM rows."""
    return [
        {'type': 'way', 'center': {'lat': 50.4561, 'lon': 30.5234},
         'tags': {'addr:housenumber': '5', 'addr:street': 'Теремська вулиця',
                  'addr:postcode': '01001', 'addr:city': 'Київ'}},
        {'type': 'node', 'lat': 50.4505, 'lon': 30.5234,
         'tags': {'addr:housenumber': 7, 'addr:street': 'вулиця Кармелюка'}},
        {'type': 'node', 'lat': 50.4501, 'lon': 30.5234,
         'tags': {'addr:street': 'вулиця БезНомера'}},          # no house — skipped
        {'type': 'node', 'lat': 50.4501, 'lon': 30.5234,
         'tags': {'addr:housenumber': '9'}},                    # no street — skipped
        {'type': 'way', 'center': {'lat': None},
         'tags': {'addr:housenumber': '3', 'addr:street': 'вулиця Садова'}},  # no coords
    ]


def _ask_with(rows, sink):
    async def fake_ask(query):
        sink.append(query)
        return rows
    return fake_ask


# ————— the Overpass mirror walk (httpx faked) —————

class _Answer:
    """A mirror answer: code and body, or a fault when json() parses."""

    def __init__(self, status=200, body=None, json_fault=None):
        self.status_code, self._body, self._json_fault = status, body, json_fault

    def json(self):
        if self._json_fault:
            raise self._json_fault
        return self._body


def _loaded(elements=None):
    """Body of a filled database: `timestamp_osm_base` looks like a date, not a counter."""
    return {'osm3s': {'timestamp_osm_base': '2026-10-15T12:00:00Z'},
            'elements': elements if elements is not None else [{'id': 1}]}


def _fake_http(replies, calls, inits):
    """A fake client: each post takes the next element of `replies` (an answer or an exception)."""
    left = list(replies)

    class _Client:
        def __init__(self, *args, **kwargs):
            inits.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, data=None):
            calls.append((url, data))
            reply = left.pop(0)
            if isinstance(reply, BaseException):
                raise reply
            return reply

    return _Client


def _patch_http(monkeypatch, replies):
    calls, inits = [], []
    monkeypatch.setattr(mod, 'httpx', types.SimpleNamespace(
        AsyncClient=_fake_http(replies, calls, inits), Timeout=httpx.Timeout,
        HTTPError=httpx.HTTPError))
    return calls, inits
