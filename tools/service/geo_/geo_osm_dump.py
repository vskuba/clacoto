"""Whole-country addresses from an OpenStreetMap dump — without the Overpass queue.

Overpass answers "what is around this point" and charges seconds for it: the
measurement showed 35-50 s per query at the single live mirror. Fifty
thousand points at that price are a month of work. The dump answers another
question — "all addresses of the country at once" — and pays once: the
Ukraine file weighs 880 MB and parses in minutes.

```python
from geo_.geo_osm_dump import geo_osm_dump_fetch, geo_osm_dump_addresses

path = await geo_osm_dump_fetch('europe/ukraine')
for row in geo_osm_dump_addresses(path):
    ...  # {'street', 'house', 'city', 'postcode', 'lat', 'lon', 'kind'}
```

## ⚠⚠ The address kind matters more than it seems

The dump holds three different things with the same `addr:housenumber`:

| `kind` | What it is | Fits an order |
|--------|---------|-----------------|
| `live` | a building of a living type (`apartments`, `house`, …) | yes |
| `point` | an address point without a building — homes are mapped this way | yes |
| `other` | `building=yes`, a shop, a school, a garage | **no** |

The split happens HERE, because the tags show it, while a finished line
"вул. Шкільна, 7" no longer does. The taker decides which kinds it needs;
mixing them into one list sends a parcel to a school one day.

## ⚠ The street is put into the form people write in orders

The same `geo_osm_address_street` as with Overpass: "Теремська вулиця" →
"вул. Теремська". Two sources must give identical lines, or one and the same
house lands in the database twice.

## ⚠⚠ The parsing is streaming, and memory does not grow

`FileProcessor` reads the file as a stream, and the function is a generator:
the whole country never sits in memory. Collecting it with `list(...)` is
possible but means millions of dicts; better write in batches from the walk.

⚠ `with_locations()` is mandatory: without it a building outline has no
node coordinates and the center cannot be computed. The price is memory for
the node index — half a gigabyte for Ukraine.

## ⚠ Freshness

Geofabrik refreshes dumps daily. `geo_osm_dump_fetch` downloads the file
again only if the local one is older than `fresh_days` — re-downloading 880
MB for a day's difference is pointless.
"""

import time
from pathlib import Path

import httpx

from geo_.geo_osm_address import GEO_OSM_ADDRESS_LIVING, geo_osm_address_street

# Where dumps come from. ⚠ Geofabrik, not planet.osm: that weighs 80 GB, and
# cutting a country out of it takes longer than downloading a ready one.
GEO_OSM_DUMP_BASE = 'https://download.geofabrik.de'

# How many days a dump counts as fresh. ⚠ A week, not a day: house addresses
# change slowly, and 880 MB daily is wasted traffic on someone else's bill.
GEO_OSM_DUMP_FRESH_DAYS = 7

# How long to wait for the download, seconds. ⚠ Generously: 880 MB on a slow
# link take a quarter of an hour, and a break at minute twelve means starting
GEO_OSM_DUMP_TIMEOUT = 3600

# over. The download chunk size. A megabyte is a compromise between disk
# write count and memory held by the buffer.
GEO_OSM_DUMP_CHUNK = 1024 * 1024


async def geo_osm_dump_fetch(region: str, to: str = '',
                             fresh_days: int = 0) -> str:
    """Download a region dump from Geofabrik; return the file path.

    Args:
        region: the region path at Geofabrik without extension — `europe/ukraine`,
            `europe/poland`, `europe/andorra`.
        to: where to put it; empty — alongside, named by the region.
        fresh_days: days a local file counts as fresh; `0` —
            `GEO_OSM_DUMP_FRESH_DAYS`.

    Returns:
        The path to the `.osm.pbf` file.

    Raises:
        RuntimeError: the source answered non-200 or broke the transfer.

    ⚠⚠ A fresh local file is NOT re-downloaded. The dump weighs hundreds of
    megabytes, and downloading it again for a day's address difference is
    someone else's traffic, paid by whoever serves the map for free.

    ⚠ The file is written to a temporary and renamed at the end: otherwise a
    broken download leaves a stub that next run looks finished and is
    parsed with an error in the middle of the country.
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

        raise RuntimeError(f'the dump download failed: {fault}') from fault

    draft.replace(path)

    return str(path)


def geo_osm_dump_addresses(path: str, kinds: tuple = ()):
    """Addresses from the dump — as a generator; the country is not loaded in.

    Args:
        path: the `.osm.pbf` file.
        kinds: which kinds to yield (`live`, `point`, `other`); empty — all.

    Yields:
        `{'street', 'house', 'city', 'postcode', 'lat', 'lon', 'kind'}`.

    Raises:
        RuntimeError: `osmium` is not installed or the file cannot be read.

    ⚠⚠ The kinds are split on purpose (see the header): `other` is
    `building=yes`, shops and schools, and the address "вул. Шкільна, 7"
    from them cannot be told from a home one while the tags are near.

    ⚠ `osmium` is imported LAZILY: the package weighs megabytes and only this
    function needs it, while the neighbouring module (`geo_osm_address`) does without.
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
    """What it is: a home, an address point, or other. See the header table."""
    if building in GEO_OSM_ADDRESS_LIVING:
        return 'live'

    return 'point' if not building else 'other'


def _dump_spot(obj):
    """Object coordinates: a point's own, an outline's mean over its nodes.

    ⚠ Exactly the mean over nodes, not the first node: on a long house the
    first corner sits fifty meters off the middle, and the distance to the
    branch would be measured by the corner.

    ⚠ A node without coordinates is skipped: in a cropped dump (the region
    cut along the border) some outline nodes lie past the edge and their
    `nd.location` is invalid. An outline with no usable node yields `None`.
    """
    if obj.is_node():
        return (obj.location.lat, obj.location.lon)

    points = [(nd.lat, nd.lon) for nd in obj.nodes if nd.location.valid()]
    if not points:
        return None

    return (sum(one[0] for one in points) / len(points),
            sum(one[1] for one in points) / len(points))
