"""Addresses of a whole country from an OpenStreetMap dump — without the Overpass queue.

Search: addresses of a country from an osm dump, fifty thousand addresses without the overpass queue, geofabrik dump to address list
Documentation: geo_osm_dump

Overpass answers "what is around this point" and charges seconds for it: a measurement
showed 35–50 s per query on the only live mirror. Fifty thousand points at that price —
a month of work. The dump answers a different question — "all addresses of a country at
once" — and is paid for once: the Ukraine file weighs 880 MB and parses in minutes.

```python
from geo_.geo_osm_dump import geo_osm_dump_fetch, geo_osm_dump_addresses

path = await geo_osm_dump_fetch('europe/ukraine')
for row in geo_osm_dump_addresses(path):
    ...  # {'street', 'house', 'city', 'postcode', 'lat', 'lon', 'kind'}
```

## ⚠⚠ The address form matters more than it looks

The dump holds three different things with the same `addr:housenumber`:

| `kind` | What it is | Fits an order |
|--------|------------|---------------|
| `live` | a building of a residential type (`apartments`, `house`, …) | yes |
| `point` | an address point without a building — this is how houses get tagged | yes |
| `other` | `building=yes`, a shop, a school, a garage | **no** |

The split is done HERE, because the tags show it while a finished line
"вул. Шкільна, 7" no longer does. The taker decides which kinds it needs; mixing
them into one list, it will one day ship a parcel to a school.

## ⚠ The street is brought to the form people write in an order

The same `geo_osm_address_street` as with Overpass: "Теремська вулиця" →
"вул. Теремська". Two sources must give identical lines, or the very same house
lands in the database twice.

## ⚠⚠ The parsing is streaming, and memory does not grow

`FileProcessor` reads the file as a stream and the function is a generator: the whole
country never sits in memory. Collecting it into a `list(...)` is possible, but that
is millions of dicts; better write them in batches straight from the walk.

⚠ `with_locations()` is mandatory: without it a building outline has no node
coordinates and there is nothing to compute the center with. The price is memory for
the node index — half a gigabyte for Ukraine.

## ⚠ Freshness

Geofabrik refreshes the dumps daily. `geo_osm_dump_fetch` re-downloads a file only
if the local one is older than `fresh_days` — re-pulling 880 MB for a one-day
difference is pointless.
"""

import time
from pathlib import Path

import httpx

from clacoto_tools.geo_.geo_osm_address import GEO_OSM_ADDRESS_LIVING, geo_osm_address_street

# Where the dumps come from. ⚠ Geofabrik, not planet.osm: the latter weighs 80 GB,
# and cutting a country out of it takes longer than downloading a ready one.
GEO_OSM_DUMP_BASE = 'https://download.geofabrik.de'

# How many days a dump counts as fresh. ⚠ A week, not a day: house addresses change
# slowly, and 880 MB every day is other people's traffic wasted.
GEO_OSM_DUMP_FRESH_DAYS = 7

# How long to wait for the download, seconds. ⚠ Generously: 880 MB over a slow link
# takes a quarter of an hour, and a break at the twelfth minute means starting over.
GEO_OSM_DUMP_TIMEOUT = 3600

# Chunk size while downloading. A megabyte — the compromise between the number of
# disk writes and the buffer memory.
GEO_OSM_DUMP_CHUNK = 1024 * 1024


async def geo_osm_dump_fetch(region: str, to: str = '',
                             fresh_days: int = 0) -> str:
    """Download a region's dump from Geofabrik; return the file path.

    Search: download a region dump from geofabrik, get the osm extract file, fetch the country pbf

    Args:
        region: the region path at Geofabrik without extension — `europe/ukraine`,
            `europe/poland`, `europe/andorra`.
        to: where to put it; empty — alongside, under the region name.
        fresh_days: how many days a local file counts as fresh; `0` —
            `GEO_OSM_DUMP_FRESH_DAYS`.

    Returns:
        The path to the `.osm.pbf` file.

    Raises:
        RuntimeError: the source answered non-200 or dropped the transfer.

    ⚠⚠ A fresh local file is NOT re-downloaded. A dump weighs hundreds of megabytes,
    and re-downloading for a one-day address difference is other people's traffic paid
    by whoever serves the map for free.

    ⚠ The file is written to a temporary one and renamed at the end: otherwise a cut
    download leaves a stub that looks complete on the next run and parses with an
    error in the middle of the country.
    """
    name = region.strip('/').split('/')[-1]
    path = Path(to) if to else Path(f'{name}-latest.osm.pbf')
    fresh_days = int(fresh_days or GEO_OSM_DUMP_FRESH_DAYS)

    if path.exists() and path.stat().st_size > 0:
        age = (time.time() - path.stat().st_mtime) / 86400
        if age < fresh_days:
            return str(path)

    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(path.suffix + '.part')
    url = f'{GEO_OSM_DUMP_BASE}/{region.strip("/")}-latest.osm.pbf'

    try:
        async with httpx.AsyncClient(
                timeout=GEO_OSM_DUMP_TIMEOUT, follow_redirects=True) as client:
            async with client.stream('GET', url) as answer:
                if answer.status_code != 200:
                    raise RuntimeError(
                        f'Geofabrik answered {answer.status_code} for {url}')

                with draft.open('wb') as file:
                    async for chunk in answer.aiter_bytes(GEO_OSM_DUMP_CHUNK):
                        file.write(chunk)
    except httpx.HTTPError as fault:
        draft.unlink(missing_ok=True)

        raise RuntimeError(f'the dump did not download: {fault}') from fault

    draft.replace(path)

    return str(path)


def geo_osm_dump_addresses(path: str, kinds: tuple = ()):
    """Addresses from the dump — as a generator; the country is not loaded into memory.

    Search: addresses from the dump as generator, country addresses streaming without loading memory, all street addresses in the extract

    Args:
        path: the `.osm.pbf` file.
        kinds: which kinds to yield (`live`, `point`, `other`); empty — all.

    Yields:
        `{'street', 'house', 'city', 'postcode', 'lat', 'lon', 'kind'}`.

    Raises:
        RuntimeError: `osmium` is not installed or the file cannot be read.

    ⚠⚠ The kinds are split on purpose (see the header): `other` is `building=yes`,
    shops and schools, and the address "вул. Шкільна, 7" from them is
    indistinguishable from a residential one while the tags are nearby. Filter here,
    not later.

    ⚠ `osmium` is imported LAZILY: the package weighs megabytes and only this one
    function needs it, while the module next door (`geo_osm_address`) works without it.
    """
    try:
        import osmium
    except ImportError as fault:
        raise RuntimeError(
            'parsing the dump needs osmium: pip install osmium') from fault

    want = set(kinds or ())
    flow = osmium.FileProcessor(path, osmium.osm.NODE | osmium.osm.WAY) \
        .with_locations() \
        .with_filter(osmium.filter.KeyFilter('addr:housenumber'))

    for obj in flow:
        tags = obj.tags
        street = geo_osm_address_street(tags.get('addr:street') or '')
        house = str(tags.get('addr:housenumber') or '').strip()
        if not street or not house:
            continue

        spot = _dump_spot(obj)
        if spot is None:
            continue

        kind = _dump_kind(tags.get('building') or '')
        if want and kind not in want:
            continue

        yield {'street': street, 'house': house,
               'city': str(tags.get('addr:city') or '').strip(),
               'postcode': str(tags.get('addr:postcode') or '').strip(),
               'lat': spot[0], 'lon': spot[1], 'kind': kind}


# ── implementation details ──────────────────────────────────────────────────────

def _dump_kind(building: str) -> str:
    """What this is: housing, an address point, or other. See the table in the header."""
    if building in GEO_OSM_ADDRESS_LIVING:
        return 'live'

    return 'point' if not building else 'other'


def _dump_spot(obj):
    """Object coordinates: a point has its own, an outline — the node average.

    ⚠ Exactly the node average, not the first node: on a long house the first corner
    sits fifty metres from the middle, and the distance to the branch would be
    measured to the corner.

    ⚠ A node without coordinates is skipped: in a regional extract (the region cut
    along a border) part of the outline's nodes lie beyond its edge, and their
    `nd.location` is invalid. An outline with no single usable node returns `None`.
    """
    if obj.is_node():
        return (obj.location.lat, obj.location.lon)

    points = [(nd.lat, nd.lon) for nd in obj.nodes if nd.location.valid()]
    if not points:
        return None

    return (sum(one[0] for one in points) / len(points),
            sum(one[1] for one in points) / len(points))
