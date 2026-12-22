# geo_osm_address — real residential addresses near a point

> The question the module answers: "give me residential addresses within five hundred meters
> from here". It arises wherever a person's address must be plausible
> near a known point — a carrier's branch, an office, a warehouse.

Search: residential addresses near a point, openstreetmap address lookup, addresses within a radius, overpass address query

<!-- pattern_lint: allow cyrillic — Ukrainian street-type words and address examples are the tool's data -->

```python
from geo_.geo_osm_address import geo_osm_address_around

rows = await geo_osm_address_around(50.34784, 30.4217112, radius=800)
# [{'street': 'вул. Карпа Валовня', 'house': '18/1', 'postcode': '',
#   'city': '', 'lat': …, 'lon': …, 'metre': 101,
#   'line': 'вул. Карпа Валовня, 18/1'}, …]
```

The near ones come first. An empty list is not a refusal but an answer: around the point there is
no mapped housing (a village, an industrial zone, a map blank).

## 1. Purpose

Find real residential addresses near a point.

## 2. Commands

```python
from geo_.geo_osm_address import geo_osm_address_around
```

## 3. How it works

```python
from geo_.geo_osm_address import geo_osm_address_around
rows = await geo_osm_address_around(50.34784, 30.4217112, radius=800)
# [{'street': 'вул. Карпа Валовня', 'house': '18/1', 'postcode': '',
#   'city': '', 'lat': …, 'lon': …, 'metre': 101,
#   'line': 'вул. Карпа Валовня, 18/1'}, …]
```
The near ones come first. An empty list is not a refusal but an answer: around the point there is
no mapped housing (a village, an industrial zone, a map blank).

### 3.1 ⚠⚠ Why a real address, if one could be invented

An invented one gives itself away at once and in different ways: the street does not exist in this city; the street
exists, but there is no house with such a number; the house exists, but it is a school. This is checked
with one glance at the map — and the one checking is usually not our side.

The Ukrainian-street generator in `person_` existed and was removed for this reason. Only
`person_ua_postcode` remained of it — the index of a city the map almost never
gives (`addr:postcode` is set on one house in thirty).

### 3.2 ⚠⚠ Residential is a list, not `building=yes`

`building=yes` stands on half of OSM's buildings, including shops, schools and garages, and
taking it you get "вул. Шкільна, 7" — a school. We take the enumerated residential types
(`GEO_OSM_ADDRESS_LIVING`): `apartments`, `residential`, `house`, `detached`,
`semidetached_house`, `terrace`, `dormitory`, `bungalow`. There are few of them, but each
— housing.

### 3.3 ⚠ The street is brought to the form people write in an order

OSM stores the map's native word order: «Теремська вулиця», «вулиця Кармелюка».
In an order they write the abbreviation first: «вул. Теремська», «вул. Кармелюка». This is
exactly what `geo_osm_address_street` does — otherwise the address looks like a database extract, not
a line a person typed.

⚠ «Узвіз», «алея» and «дорога» in Ukrainian stand AFTER the name («Андріївський
узвіз»), and permuting them spoils them. These three stay as they are.

### 3.4 ⚠⚠ Overpass is someone else's free service, and it remembers

| What | How it answers |
|-----|--------------|
| empty `User-Agent` | **406 Not Acceptable**, without explanation |
| frequent queries | a queue, then a connection drop |
| a heavy query | `timeout` inside Overpass itself |
| a mirror without a database | **200 and an empty list** — looks like "no housing" |

#### 3.4.1 ⚠⚠ A mirror can be live and empty at once

Measurement over five mirrors with one query (center of Kyiv, where there are thousands of houses):

| Mirror | Code | Time | Database | Houses |
|---|---|---|---|---|
| `overpass-api.de` | 200 | **33.7 s** | real | 5 |
| `overpass.osm.ch` | 200 | 0.24 s | **empty** | 0 |
| `kumi.systems` | 500 | — | — | 0 |
| `private.coffee` | 500 | — | — | 0 |
| `osm.jp` | no connection | — | — | 0 |

`osm.ch` answered fastest of all and with **emptiness**. This can be told from an honest "around
the point there is no housing" only by `osm3s.timestamp_osm_base`: a filled database
has a date there (`2026-10-15T22:09:50Z`), an empty one — a counter (`117758`). The check
sits in `_osm_loaded`; without it a mirror silently replaced real addresses
with emptiness.

#### 3.4.2 ⚠⚠ The answer is waited for long, the connection — briefly

The only mirror with a real database gave the answer in **33.7 seconds**: it
computes in a shared queue. A 30 s timeout cut it exactly at the finish line, and
the caller got "the map is silent" where the map was answering. Therefore
`GEO_OSM_ADDRESS_TIMEOUT` is 90 s.

A dead mirror falls off fast meanwhile: it is cut by a short CONNECTION
wait (`GEO_OSM_ADDRESS_CONNECT`, 7 s). A live server answers the
handshake at once, even when it itself computes the query for a minute.

Hence in the module: a mandatory header (`GEO_OSM_ADDRESS_AGENT`), a short
connection wait, and **five mirrors** (`GEO_OSM_ADDRESS_SERVERS`). One's refusal
is not the source's refusal; all silent — that is a refusal, and it is said in words.

⚠⚠ Five mirrors not out of thriftiness. Measurement on a live visit: of four
queried at once, **one** worked — the main `overpass-api.de` did not answer
at all, `kumi` and `private.coffee` gave 500, `osm.ch` answered in a second. Which
is alive is unknown in advance and changes during the day.

⚠ The timeout is therefore short (`GEO_OSM_ADDRESS_CONNECT` — 7 s per connection):
a generous one on each of the five turns one question to the map into five minutes of waiting.
A dead mirror must fall off fast so the queue reaches the live one.

⚠⚠ **Walking here in a loop per work unit is forbidden.** Addresses are collected
in advance and kept locally: a query takes seconds, and a ban comes silently and not
for a minute.

### 3.5 The rectangle and the distance

`geo_osm_address_box(lat, lon, radius)` — the `(lat_min, lat_max, lon_min,
lon_max)` bounds for a selection by index.

⚠⚠ A rectangle, not a circle, and this is its main thing. A circle requires the distance to
each row — that is, a scan of the whole table; a rectangle is selected
by index on `(lat, lon)`, and the circle is cut out of the selection in memory
already.

⚠ A degree of longitude narrows toward the pole: at Kyiv's latitude it is four times shorter
than a degree of latitude. Without a correction "eight hundred meters" would stretch along the
longitude into one and a half kilometers.

### 3.6 Distance

`geo_osm_address_metre(lat1, lon1, lat2, lon2)` — haversine, straight-line meters.
Not "along roads": for the question "is it the next block or the other end of the city"
that is enough, and routing would cost another someone-else's service.

It is computed with us, not taken from Overpass: Overpass does not return it at all, and it must
be known — an address nine hundred meters from the branch is plausible, at nine
kilometers it is not.

## 4. Known problems

1. **No `User-Agent`** — 406, and not a word about the reason
2. **`building=yes`** — schools and shops mixed with housing
3. **A house without a number** — OSM has building ways without an address; such rows
   pass silently, "вул. Садова, None" is worse than absence
4. **A query per order** — someone else's service does not forgive that
5. **An empty answer taken for "no housing"** — a mirror without a database answers 200 and
   an empty list fastest of all (§"live and empty at once")
6. **A short response timeout** — a live mirror computes longer than 30 s, and the cut
   arrives a second before the answer

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d2847c88
geo_osm_address d5d907e9  unverified
-->
