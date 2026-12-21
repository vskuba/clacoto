"""Tests for `geo_osm_dump`: dump parsing and downloading — offline, with osmium and httpx fakes.

`osmium` may be absent in the environment — it is swapped through `sys.modules` in both
directions: when parsing is needed, and when a polite refusal must be checked.
Geofabrik is a fake streaming client; files only in `tmp_path`.
"""
import asyncio
import os
import sys
import time
import types

import httpx
import pytest

import clacoto_tools.geo_.geo_osm_dump as mod
from clacoto_tools.geo_.geo_osm_address import GEO_OSM_ADDRESS_LIVING
from clacoto_tools.geo_.geo_osm_dump import geo_osm_dump_addresses, geo_osm_dump_fetch


# ————— address parsing —————

def test_dump_rows_split_kinds_and_normalize_street(monkeypatch):
    """`live`/`point`/`other` are tellable by tags, the street — in order form as with Overpass."""
    rows, _ = _run_addresses(monkeypatch, _objects())
    assert [one['kind'] for one in rows] == ['live', 'point', 'other'], rows
    assert rows[0]['street'] == 'вул. Теремська' and rows[0]['house'] == '12'
    assert rows[0]['city'] == 'Київ' and rows[0]['postcode'] == '01001'
    assert rows[1]['street'] == 'вул. Кармелюка'
    assert rows[2]['street'] == 'вул. Шкільна', 'the school is marked other, not lost'


def test_dump_requires_locations_and_housenumber_filter(monkeypatch):
    """`with_locations` is mandatory for outline centers, the filter — by house number."""
    _, box = _run_addresses(monkeypatch, _objects())
    assert box[0][:2] == ('path', '/tmp/fake.osm.pbf')
    assert box[0][2] == 3, 'NODE|WAY declared — without nodes an outline cannot be computed'
    assert ('locations',) in box, 'without with_locations an outline has no node coordinates'
    assert ('filter', ('keyfilter', 'addr:housenumber')) in box


def test_dump_skips_rows_without_street_or_house_or_spot(monkeypatch):
    """No number, no street, no usable nodes — the object is not in the output."""
    rows, _ = _run_addresses(monkeypatch, _objects())
    assert len(rows) == 3
    assert all(one['house'] and one['street'] for one in rows)


def test_dump_way_center_is_nodes_average(monkeypatch):
    """The outline center — the node average, not the first corner: a long house will not shift."""
    rows, _ = _run_addresses(monkeypatch, _objects())
    other = [one for one in rows if one['kind'] == 'other'][0]
    assert other['lat'] == pytest.approx(50.0005)
    assert other['lon'] == pytest.approx(30.0005)


def test_dump_kind_filter_selects_family(monkeypatch):
    """kinds=('live',) — housing only: the \"other\" school and a point without a building cannot be mixed in."""
    rows, _ = _run_addresses(monkeypatch, _objects(), kinds=('live',))
    assert [one['kind'] for one in rows] == ['live']
    rows, _ = _run_addresses(monkeypatch, _objects(), kinds=('live', 'point'))
    assert [one['kind'] for one in rows] == ['live', 'point']


def test_dump_every_living_type_counts_as_live(monkeypatch):
    """Every type from the residential list — `live`; next to it `building=yes` — not."""
    objects = [_Obj({'addr:street': 'вулиця Х', 'addr:housenumber': '1',
                     'building': kind}, node=_Loc(50.0, 30.0))
               for kind in GEO_OSM_ADDRESS_LIVING]
    rows, _ = _run_addresses(monkeypatch, objects)
    assert all(one['kind'] == 'live' for one in rows) and len(rows) == len(GEO_OSM_ADDRESS_LIVING)


def test_dump_says_which_package_is_missing(monkeypatch):
    """Without `osmium` — not an ImportError outward but "pip install osmium" in words."""
    monkeypatch.setitem(sys.modules, 'osmium', None)   # import osmium → ImportError
    with pytest.raises(RuntimeError, match='osmium'):
        list(geo_osm_dump_addresses('/tmp/any.osm.pbf'))


def test_fetch_uses_fresh_local_file_without_network(tmp_path, monkeypatch):
    """A fresh dump sits nearby — 880 MB is not re-pulled, no connect happens."""
    path = tmp_path / 'ukraine-latest.osm.pbf'
    path.write_bytes(b'x' * 10)
    _patch_fetch(monkeypatch, [], forbid=True)
    got = asyncio.run(geo_osm_dump_fetch('europe/ukraine', to=str(path)))
    assert got == str(path) and path.read_bytes() == b'x' * 10


def test_fetch_redownloads_stale_file_and_builds_url(tmp_path, monkeypatch):
    """A file older than `fresh_days` — download again, the region name in the URL and the path."""
    path = tmp_path / 'ukraine-latest.osm.pbf'
    path.write_bytes(b'old')
    week_ago = time.time() - (mod.GEO_OSM_DUMP_FRESH_DAYS + 1) * 86400
    os.utime(path, (week_ago, week_ago))

    calls = _patch_fetch(monkeypatch, [_Answer(200, [b'new-', b'body'])])
    got = asyncio.run(geo_osm_dump_fetch('europe/ukraine', to=str(path)))
    assert got == str(path) and path.read_bytes() == b'new-body'
    assert ('GET', f'{mod.GEO_OSM_DUMP_BASE}/europe/ukraine-latest.osm.pbf') in calls
    assert calls[0][1]['follow_redirects'] is True        # Geofabrik throws a 301
    assert not path.with_suffix(path.suffix + '.part').exists(), 'the .part stub is removed'


def test_fetch_default_path_follows_region_name(tmp_path, monkeypatch):
    """Without `to` — the name of the region's last segment next to cwd; slashes do not matter."""
    monkeypatch.chdir(tmp_path)
    _patch_fetch(monkeypatch, [_Answer(200, [b'data'])])
    got = asyncio.run(geo_osm_dump_fetch('europe/andorra/'))
    assert got == 'andorra-latest.osm.pbf'
    assert (tmp_path / 'andorra-latest.osm.pbf').read_bytes() == b'data'


def test_fetch_zero_size_file_is_not_fresh(tmp_path, monkeypatch):
    """A break of a past download leaves a zero-size file — it is not "fresh", download again."""
    path = tmp_path / 'poland-latest.osm.pbf'
    path.write_bytes(b'')
    _patch_fetch(monkeypatch, [_Answer(200, [b'full'])])
    asyncio.run(geo_osm_dump_fetch('europe/poland', to=str(path), fresh_days=7))
    assert path.read_bytes() == b'full'


def test_fetch_names_source_answer_on_wrong_code(tmp_path, monkeypatch):
    """Non-200 from Geofabrik — a RuntimeError with the code, and no file is left."""
    path = tmp_path / 'nowhere-latest.osm.pbf'
    _patch_fetch(monkeypatch, [_Answer(404)])
    with pytest.raises(RuntimeError, match='404'):
        asyncio.run(geo_osm_dump_fetch('europe/nowhere', to=str(path)))
    assert not path.exists()
    assert not path.with_suffix(path.suffix + '.part').exists()


def test_fetch_broken_stream_leaves_no_half_file(tmp_path, monkeypatch):
    """A break before the first chunk: neither a .pt stub nor a finished file — no decoy."""
    path = tmp_path / 'ua-latest.osm.pbf'
    dead = httpx.ReadError('cut', request=httpx.Request('GET', 'http://x/'))
    _patch_fetch(monkeypatch, [dead])
    with pytest.raises(RuntimeError, match='did not download'):
        asyncio.run(geo_osm_dump_fetch('europe/ukraine', to=str(path)))
    assert not path.exists()
    assert not path.with_suffix(path.suffix + '.part').exists()


def test_fetch_cut_mid_stream_removes_written_draft(tmp_path, monkeypatch):
    """A break mid-body: half a country on disk is more dangerous than emptiness — the draft is erased."""
    path = tmp_path / 'ua-latest.osm.pbf'
    cut = httpx.ReadError('mid', request=httpx.Request('GET', 'http://x/'))
    _patch_fetch(monkeypatch, [_Answer(200, [b'half of the country'], fault=cut)])
    with pytest.raises(RuntimeError, match='did not download'):
        asyncio.run(geo_osm_dump_fetch('europe/ukraine', to=str(path)))
    assert not path.exists() and not path.with_suffix(path.suffix + '.part').exists()


# ————— osmium parsing fakes —————

class _Loc:
    def __init__(self, lat=None, lon=None, valid=True):
        self.lat, self.lon, self._valid = lat, lon, valid

    def valid(self):
        return self._valid


class _Nd:
    """A link to an outline node (osmium `NodeRef`): usability — `nd.location.valid()`,
    coordinates — `nd.lat`/`nd.lon` (checked against the pyosmium 4.0 source)."""

    def __init__(self, lat=None, lon=None, valid=True):
        self.location = _Loc(lat, lon, valid)

    @property
    def lat(self):
        return self.location.lat if self.location.valid() else None

    @property
    def lon(self):
        return self.location.lon if self.location.valid() else None


class _Obj:
    """A dump object: a node (`is_node`) or a house outline with a node list."""

    def __init__(self, tags, node=None, nodes=None):
        self.tags, self._node, self.nodes = tags, node, nodes or []

    def is_node(self):
        return self._node is not None

    @property
    def location(self):
        return self._node


class _Processor:
    """A fake stream: records calls — without `with_locations` outlines are left without centers."""

    def __init__(self, objects, box):
        self._objects, self.box = objects, box

    def __call__(self, path, options):
        self.box.append(('path', path, options))
        return self

    def with_locations(self):
        self.box.append(('locations',))
        return self

    def with_filter(self, flt):
        self.box.append(('filter', flt))
        return self

    def __iter__(self):
        return iter(self._objects)


def _fake_osmium(objects, box):
    """The minimum of the package: a FileProcessor chain, osm flags, KeyFilter."""
    return types.SimpleNamespace(
        osm=types.SimpleNamespace(NODE=1, WAY=2),
        filter=types.SimpleNamespace(KeyFilter=lambda key: ('keyfilter', key)),
        FileProcessor=_Processor(objects, box))


def _objects():
    """A node-house, an address point, an "other" outline, and three broken objects."""
    return [
        _Obj({'addr:street': 'Теремська вулиця', 'addr:housenumber': '12',
              'addr:city': 'Київ', 'addr:postcode': '01001',
              'building': 'residential'}, node=_Loc(50.45, 30.52)),
        _Obj({'addr:street': 'вулиця Кармелюка', 'addr:housenumber': '7'},
             node=_Loc(50.46, 30.53)),                                  # no building — point
        _Obj({'addr:street': 'Шкільна вулиця', 'addr:housenumber': '7',
              'building': 'yes'}, nodes=[_Nd(50.0, 30.0), _Nd(50.0010, 30.0010)]),
        _Obj({'addr:street': 'вулиця БезНомера'}, node=_Loc(50.4, 30.5)),
        _Obj({'addr:housenumber': '9'}, node=_Loc(50.4, 30.5)),
        _Obj({'addr:street': 'вулиця Садова', 'addr:housenumber': '3'},
             nodes=[_Nd(valid=False)]),                                # an outline without usable nodes
    ]


def _run_addresses(monkeypatch, objects, kinds=()):
    box = []
    monkeypatch.setitem(sys.modules, 'osmium', _fake_osmium(objects, box))
    rows = list(geo_osm_dump_addresses('/tmp/fake.osm.pbf', kinds))
    return rows, box


# ————— downloading from Geofabrik (httpx faked) —————

class _Answer:
    """A stream answer: code, chunks; `fault` cuts the transfer after the chunks."""

    def __init__(self, status=200, chunks=(), fault=None):
        self.status_code, self._chunks, self._fault = status, list(chunks), fault

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def aiter_bytes(self, size):
        for chunk in self._chunks:
            yield chunk
        if self._fault:
            raise self._fault


def _fake_http(replies, calls, forbid=False):
    left = list(replies)

    class _Client:
        def __init__(self, *args, **kwargs):
            if forbid:
                raise AssertionError('a fresh file must not be downloaded')
            calls.append(('init', kwargs))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def stream(self, method, url):
            calls.append((method, url))
            reply = left.pop(0)
            if isinstance(reply, BaseException):
                raise reply
            return reply

    return _Client


def _patch_fetch(monkeypatch, replies, forbid=False):
    calls = []
    monkeypatch.setattr(mod, 'httpx', types.SimpleNamespace(
        AsyncClient=_fake_http(replies, calls, forbid), HTTPError=httpx.HTTPError))
    return calls
