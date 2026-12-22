# geo_osm_dump — a whole country's addresses from an OpenStreetMap dump

> Overpass answers the question "what is around this point" and charges seconds for it:
> measurement showed **35–50 s** per query at the only live mirror. Fifty
> thousand points at that price — a month of work. The dump answers a different question —
> "all of a country's addresses at once" — and is paid for once.

Search: addresses from an osm dump, geofabrik country dump to address list, parse osm dump streaming, all addresses of a country

<!-- pattern_lint: allow cyrillic — Ukrainian address examples are the tool's data -->

| Step | Price (Ukraine) |
|-----|----------------|
| download `europe/ukraine` | 880 MB, **2 minutes** |
| parse | **34 seconds**, 1,234,950 addresses |
| of those order-worthy | 749,534 (`live` + `point`) |

```python
from geo_.geo_osm_dump import geo_osm_dump_fetch, geo_osm_dump_addresses

path = await geo_osm_dump_fetch('europe/ukraine')
for row in geo_osm_dump_addresses(path, ('live', 'point')):
    ...  # {'street', 'house', 'city', 'postcode', 'lat', 'lon', 'kind'}
```

## 1. Purpose

Answer address queries for a whole country from an OpenStreetMap dump instead of Overpass.

## 2. Commands

```python
from geo_.geo_osm_dump import geo_osm_dump_fetch, geo_osm_dump_addresses
```

## 3. How it works

| Step | Price (Ukraine) |
|-----|----------------|
| download `europe/ukraine` | 880 MB, **2 minutes** |
| parse | **34 seconds**, 1,234,950 addresses |
| of those order-worthy | 749,534 (`live` + `point`) |
```python
from geo_.geo_osm_dump import geo_osm_dump_fetch, geo_osm_dump_addresses
path = await geo_osm_dump_fetch('europe/ukraine')
for row in geo_osm_dump_addresses(path, ('live', 'point')):
    ...  # {'street', 'house', 'city', 'postcode', 'lat', 'lon', 'kind'}
```

### 3.1 ⚠⚠ The address kind matters more than it seems

The dump holds three different things with the same `addr:housenumber`:

| `kind` | What it is | How many in Ukraine | Order-worthy |
|--------|---------|-------------------|-----------------|
| `live` | a residential-type building | 653,116 | yes |
| `point` | an address point without a building | 96,418 | yes |
| `other` | `building=yes`, a shop, a school | 485,416 | **no** |

The split is made here because by tags it is visible, while by a finished line
"вул. Шкільна, 7" — no longer. Mixing kinds, one day you will send a parcel to a school.

### 3.2 ⚠ The street — by the same rule as Overpass's

`geo_osm_address_street`: «Теремська вулиця» → «вул. Теремська». Two sources
must give identical lines, otherwise the same house lands in the database twice.

### 3.3 ⚠⚠ Parsing is streaming, memory does not grow

`FileProcessor` reads the file as a stream, and the function is a generator: the whole country
is never in memory. You can collect it into a list, but that is millions
of dicts; better to write in batches right from the walk.

⚠ `with_locations()` is mandatory: without it a building's way has no node coordinates
and there is nothing to compute the center with. It is paid for with memory for the node index.

⚠ The way's center — the **average over nodes**, not the first node: of a long house
the first corner sits fifty meters off the middle.

### 3.4 ⚠⚠ `osmium` needs a system expat

The wheel (1.8 MB) is built in advance but links against `libexpat.so.1`. In
`python:3.11-slim` there is none, and the import falls — **in the container only**, because
on a development machine expat is always installed. `libexpat1` goes into the image.

### 3.5 ⚠ Freshness

Geofabrik updates the dumps daily. `geo_osm_dump_fetch` re-downloads
only if the local file is older than `fresh_days` (a week by default):
re-downloading 880 MB for a daily difference in addresses — someone else's traffic.

⚠ The file is written to a temporary one and renamed at the end: an interrupted download
would otherwise leave a remnant that looks finished and parses with an error
in the middle of the country.

## 4. Known problems

1. **No `libexpat1` in the image** — `import osmium` raises `ImportError`, and only
   in the container; `geo_osm_dump_addresses` catches it and raises `RuntimeError`
   with the install hint
2. **`building=yes` taken for housing** — schools and shops in order addresses
3. **The first node instead of the center** — a house "slides" fifty meters
4. **`list(geo_osm_dump_addresses(...))`** — a million dicts in memory

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4dfac729
geo_osm_dump  c84e2b67
-->
