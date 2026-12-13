"""Real residential addresses near a point — from OpenStreetMap.

The question this module answers: "give me home addresses within five hundred
meters from here." It comes up wherever a person's address must look
**plausible next to a known point** — a carrier branch, an office, a warehouse.

## ⚠⚠ Why a real address when a made-up one is possible

A made-up one gives itself away at once and in different ways: the street does
not exist in this city; the street exists but no such house number; the house
exists but it is a school. One glance at a map checks it — and the one checking
is usually not on our side. An OSM address needs no plausibility: it is true.

## ⚠⚠ Living means an enumeration, not `building=yes`

`building=yes` sits on half of OSM buildings, including shops, schools and
garages, and taking it you get "вул. Шкільна, 7" — a school. We take the
listed living types (`GEO_OSM_ADDRESS_LIVING`); they are few, but each is a home.

## ⚠ The street is put into the form people write in orders

OSM stores "Теремська вулиця" and "вулиця Кармелюка" — the map's native order.
In orders people write "вул. Теремська" and "вул. Кармелюка": abbreviation
first. `geo_osm_address_street` does exactly this; otherwise the address looks
like a database extract, not a line a human typed.

## ⚠ Overpass is someone else's free service, and it remembers

It rejects requests with an empty `User-Agent` with **406**, and queues or
drops frequent ones. Hence the mandatory header, a gentle timeout and a second
server in reserve (`GEO_OSM_ADDRESS_SERVERS`). Walking here in a loop per
order is not done: addresses are collected in advance and kept at home.
"""

import math
import re

import httpx

# Where to ask. ⚠ In order: the first one silent — go to the second.
#
# ⚠⚠ There are FIVE mirrors, not two, and this is not paranoia. Measured live:
# of four asked at once exactly ONE worked — the main `overpass-api.de` did
# not answer at all, `kumi` and `private.coffee` gave 500, and `osm.ch`
# answered in a second. Which one is alive is unknown in advance and changes
# through the day, so the walk goes on until the first one that answers.
GEO_OSM_ADDRESS_SERVERS = (
    'https://overpass-api.de/api/interpreter',
    'https://overpass.osm.ch/api/interpreter',
    'https://overpass.kumi.systems/api/interpreter',
    'https://overpass.private.coffee/api/interpreter',
    'https://overpass.osm.jp/api/interpreter',
)

# ⚠⚠ Without it Overpass answers 406 and explains nothing. Caught live.
GEO_OSM_ADDRESS_AGENT = 'geo_osm_address/1.0 (+Clacoto)'

# Living building types. See the header — the list is closed on purpose.
GEO_OSM_ADDRESS_LIVING = (
    'apartments', 'residential', 'house', 'detached', 'semidetached_house',
    'terrace', 'dormitory', 'bungalow',
)

# How long to wait, seconds: connect and answer separately.
#
# ⚠⚠ The answer is awaited LONG, the connection briefly, and this is no
# contradiction. Measured: the only mirror with a real database
# (`overpass-api.de`) gave its answer in **33.7 seconds** — it computes in a
# shared queue. A 30 s timeout cut it off exactly at the finish line, and the
# caller got "the map is silent" where the map was answering.
#
# ⚠ A dead mirror must still fall off fast — otherwise five of them would eat
# a quarter of an hour. The short CONNECT timeout cuts it off: a live server
# answers the handshake at once, even when the query itself takes a minute.
GEO_OSM_ADDRESS_TIMEOUT = 90
GEO_OSM_ADDRESS_CONNECT = 7

# How many meters in a degree of latitude. ⚠ Constant for the whole Earth —
# latitude circles are equal; longitude is different (see `geo_osm_address_box`).
GEO_OSM_ADDRESS_LAT_DEGREE = 111320.0

# The floor of the cosine of latitude. ⚠ At the pole it tends to zero, and the
# longitude correction would fly to infinity along with dividing by it.
GEO_OSM_ADDRESS_COS_MIN = 0.2

# How far from the point to search when the radius is not set.
GEO_OSM_ADDRESS_RADIUS = 800

# How many addresses to take at once. ⚠ Not "all": a city block yields
# thousands, and a few hundred is enough to pick one at random.
GEO_OSM_ADDRESS_LIMIT = 300

# How OSM writes the street type and what to replace it with in orders.
GEO_OSM_ADDRESS_KINDS = (
    ('вулиця', 'вул.'), ('улица', 'вул.'), ('проспект', 'просп.'),
    ('провулок', 'пров.'), ('переулок', 'пров.'), ('бульвар', 'бульв.'),
    ('площа', 'пл.'), ('площадь', 'пл.'), ('набережна', 'наб.'),
    ('шосе', 'шосе'), ('узвіз', 'узвіз'), ('тупик', 'туп.'),
    ('дорога', 'дорога'), ('алея', 'алея'),
)


async def geo_osm_address_around(lat: float, lon: float, radius: int = 0,
                                 limit: int = 0) -> list:
    """Residential addresses around a point, nearest first.

    Args:
        lat: the point's latitude.
        lon: longitude.
        radius: search radius in meters; `0` — `GEO_OSM_ADDRESS_RADIUS`.
        limit: how many addresses to return; `0` — `GEO_OSM_ADDRESS_LIMIT`.

    Returns:
        A list of `{'street', 'house', 'postcode', 'city', 'lat', 'lon',
        'metre', 'line'}` sorted by distance. Empty — there is no mapped
        housing around the point (a village, an industrial zone, a blank map).

    Raises:
        RuntimeError: no server answered.

    ⚠ The distance is computed HERE, not taken from Overpass: it does not
    return it at all, and it must be known — an address nine hundred meters
    from the branch is plausible, nine kilometers away it is not.

    ⚠⚠ A house without a number is skipped silently. OSM has such (a building
    outline without an address), and "вул. Садова, None" is worse than none.
    """
    radius = int(radius or GEO_OSM_ADDRESS_RADIUS)
    limit = int(limit or GEO_OSM_ADDRESS_LIMIT)

    kinds = '|'.join(GEO_OSM_ADDRESS_LIVING)
    query = (
        '[out:json][timeout:45];('
        f'way["building"~"^({kinds})$"]["addr:housenumber"]["addr:street"]'
        f'(around:{radius},{lat},{lon});'
        f'node["building"~"^({kinds})$"]["addr:housenumber"]["addr:street"]'
        f'(around:{radius},{lat},{lon});'
        f');out center {limit};')

    found = []
    for row in await _osm_ask(query):
        tags = row.get('tags') or {}
        house = str(tags.get('addr:housenumber') or '').strip()
        street = geo_osm_address_street(tags.get('addr:street') or '')
        if not house or not street:
            continue

        spot = row.get('center') or row
        at_lat, at_lon = spot.get('lat'), spot.get('lon')
        if at_lat is None or at_lon is None:
            continue

        found.append({
            'street': street, 'house': house,
            'postcode': str(tags.get('addr:postcode') or '').strip(),
            'city': str(tags.get('addr:city') or '').strip(),
            'lat': float(at_lat), 'lon': float(at_lon),
            'metre': round(geo_osm_address_metre(lat, lon, at_lat, at_lon)),
            'line': f'{street}, {house}',
        })

    found.sort(key=lambda one: one['metre'])

    return found


def geo_osm_address_street(name: str) -> str:
    """The street in the form people write in orders: "вул. Теремська".

    ⚠ The type is moved FORWARD, not dropped: "Теремська" without "вул."
    reads as a surname in an address line, and for a square or a lane of the
    same name they are outright different places.

    >>> geo_osm_address_street('Теремська вулиця')
    'вул. Теремська'
    >>> geo_osm_address_street('вулиця Карпа Валовня')
    'вул. Карпа Валовня'
    >>> geo_osm_address_street('Одеське шосе')
    'шосе Одеське'
    >>> geo_osm_address_street('Андріївський узвіз')
    'Андріївський узвіз'
    """
    whole = re.sub(r'\s+', ' ', str(name or '')).strip()
    if not whole:
        return ''

    low = whole.lower()
    for long, short in GEO_OSM_ADDRESS_KINDS:
        # ⚠ A street type is recognized only as a SEPARATE word: "проспект"
        # inside "Проспектна" is not a type but part of a proper name; as a
        # substring it matched, `\b` cut nothing, and the abbreviation stuck
        # to a line where there was nothing to cut.
        if not re.search(rf'\b{long}\b', low):
            continue

        # ⚠ "Узвіз" and "алея" in Ukrainian stand AFTER the name
        # ("Андріївський узвіз"), and moving them ruins them. The rest — in front.
        if short in ('узвіз', 'алея', 'дорога'):
            return whole

        rest = re.sub(rf'\b{long}\b', '', low)
        rest = re.sub(r'\s+', ' ', rest).strip(' ,')
        if not rest:
            return whole

        # Return a slice of the ORIGINAL line, not the lowercased one:
        # proper names lose their capitals for good.
        at = low.find(rest)
        rest = whole[at:at + len(rest)] if at >= 0 else rest

        return f'{short} {rest}'

    return whole


def geo_osm_address_box(lat: float, lon: float, radius: int) -> tuple:
    """A rectangle around the point: `(lat_min, lat_max, lon_min, lon_max)`.

    Args:
        lat: the center latitude.
        lon: the center longitude.
        radius: how many meters to each side.

    ⚠⚠ A rectangle, not a circle, and that is its main merit. A circle demands
    the distance to every row — that is, a full table scan; the rectangle is
    selected by the `(lat, lon)` index, and the circle is cut in memory
    (`geo_osm_address_metre`).

    ⚠ A degree of longitude narrows toward the pole: at Kyiv latitude it is
    a quarter the length of a latitude degree. Without the correction the
    rectangle at this latitude would stretch twice as far along longitude —
    and "eight hundred meters" would include a kilometer-wide strip.

    ⚠ At the pole the cosine tends to zero and the correction would fly off;
    `GEO_OSM_ADDRESS_COS_MIN` keeps it finite. There is no housing there, but
    the division by zero would happen before that was known.

    >>> box = geo_osm_address_box(50.45, 30.52, 800)
    >>> round(box[1] - box[0], 4)
    0.0144
    >>> round(box[3] - box[2], 4) > round(box[1] - box[0], 4)
    True
    """
    far_lat = radius / GEO_OSM_ADDRESS_LAT_DEGREE
    far_lon = far_lat / max(GEO_OSM_ADDRESS_COS_MIN,
                            abs(math.cos(math.radians(lat))))

    return (lat - far_lat, lat + far_lat, lon - far_lon, lon + far_lon)


def geo_osm_address_metre(lat1: float, lon1: float,
                          lat2: float, lon2: float) -> float:
    """The distance between two points in meters (the haversine formula).

    ⚠ Not "along roads" but straight-line. For "is this the next block or
    the other end of town" this is enough, and routing would cost another
    foreign service.

    >>> round(geo_osm_address_metre(50.4501, 30.5234, 50.4501, 30.5234))
    0
    >>> 880 < geo_osm_address_metre(50.4501, 30.5234, 50.4581, 30.5234) < 900
    True
    """
    radius = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)

    a = (math.sin(dphi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2)

    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


# ── implementation details ──────────────────────────────────────────────────────

async def _osm_ask(query: str) -> list:
    """Ask Overpass walking the mirrors; return `elements`.

    ⚠ One server refusing is not the source refusing: mirrors live
    differently, and what is "too many requests" on the first is a plain
    queue on the second. Only all silent is a failure, and we say so in words.
    """
    trouble = []
    for where in GEO_OSM_ADDRESS_SERVERS:
        try:
            async with httpx.AsyncClient(
                    timeout=httpx.Timeout(GEO_OSM_ADDRESS_TIMEOUT,
                                          connect=GEO_OSM_ADDRESS_CONNECT),
                    headers={'User-Agent': GEO_OSM_ADDRESS_AGENT}) as client:
                answer = await client.post(where, data={'data': query})

            if answer.status_code != 200:
                trouble.append(f'{where}: {answer.status_code}')
                continue

            body = answer.json()
            if not _osm_loaded(body):
                trouble.append(f'{where}: database empty')
                continue

            return body.get('elements') or []
        except (httpx.HTTPError, ValueError) as fault:
            trouble.append(f'{where}: {str(fault)[:60]}')

    raise RuntimeError('OpenStreetMap did not answer — ' + '; '.join(trouble))


def _osm_loaded(body: dict) -> bool:
    """Whether this mirror has a real map database.

    ⚠⚠ A mirror can be alive and empty AT THE SAME TIME. `overpass.osm.ch`
    answered code 200 in a quarter of a second — with an empty list to a
    query over central Kyiv, where there are thousands of houses. Only here
    can this be told from an honest "no housing around the point": a filled
    database has `osm3s.timestamp_osm_base` as a date, an empty one a counter.

    The cost of skipping was measured: such a mirror silently replaced real
    addresses with emptiness, and the caller took the spare path, sure of none.
    """
    stamp = str((body.get('osm3s') or {}).get('timestamp_osm_base') or '')

    return stamp.startswith('20') and '-' in stamp
