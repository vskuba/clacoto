# OSINT traces — CT log, answer flavor, archive, keys, storefronts, twins, Wikipedia

> Recon of someone else's infrastructure without keys: which names ever showed up
> at the roots (CT), which of them are alive and at what craft (the answer's
> flavor), what the now-dead site used to show (Wayback), which foreign services
> the site uses (keys), what is inside it (the storefront's sitemap), which of the
> list are one template under different signs (twins) and who stands behind a name
> (Wikipedia). All in a batch, with pauses: the free unlimited APIs ban silently.

Search: certificate transparency names for a domain, what a dead site showed, api keys in page scripts, shop assortment via sitemap, find twin sites, wikipedia brand witness

## 1. Purpose

Collect OSINT traces: CT names, response flavor, archive, service keys, storefronts, twins and Wikipedia.

## 2. Commands

```bash
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_ct roots.txt          # TSV root→name
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_flavor names.txt      # TSV name→class
```

## 3. How it works

### 3.1 How

```python
from clacoto_tools.osint_.osint_ct import osint_ct_names
from clacoto_tools.osint_.osint_flavor import osint_flavor_sweep
from clacoto_tools.osint_.osint_arch import osint_arch_snapshots, osint_arch_fetch

names = osint_ct_names(['auebox.shop', 'trend-house.shop'])  # {'names': […]}
rows = osint_flavor_sweep(names['names'])      # class + cookies of each host
arch = osint_arch_snapshots('studio.example')  # {'first','last','rows'}
copy = osint_arch_fetch('studio.example', arch['first']['ts'])  # the raw copy is in copy['body']
```

The `osint_flavor` classes: `nx` (no DNS) / `dns` / `down` / `ghost` (the hoster's
placeholder or an empty 404) / `congrat` (an abandoned pipeline greeting page) /
`land` (a landing with a form) / `shop` (a store: cart, yml, engine) / `page`.
The identification markers — the constants `GHOST/CONGRAT/SHOP/LAND` at the top of
the module, they are tuned for a new farm. The utm probe (`?utm_source=probe`) gives
the stamp of home-grown code: a host that sets `utm_*` by cookies is one programmer
with one already found.

```bash
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_ct roots.txt          # TSV root→name
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_flavor names.txt      # TSV name→class
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_arch site.com --all   # snapshots; --get TS --out f
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_keys https://site.ua/ # keys from the page; --deep
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_shop https://site.ua/ # platform, sitemap, models
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_twin sites.txt         # layer hashes + clusters; --deep
PYTHONPATH=. python3 -m clacoto_tools.osint_.osint_wiki it "Ariete_(azienda)"   # the wiki extract; --full
```

### 3.2 Keys and counters from the page (`osint_keys`)

A storefront is almost never self-standing: it has a card key, an analytics pixel, a
tag container, a payment merchant. This is a registry of foreign identifiers, and by
them the farm lights up at the neighbors (the same GTM on two sites — the same hand).

```python
from clacoto_tools.osint_.osint_keys import osint_keys_harvest, osint_keys_sweep

k = osint_keys_harvest('https://example.com/')          # {'ok', 'found': {type: [values]}}
k = osint_keys_harvest('https://example.com/', deep=True)  # climb into <script src> too
```

The type registry (`OSINT_KEYS`) — from recaptcha and cards to GTM/GA, the fb/tiktok/
hotjar/clarity pixels, analytics, sentry, and payment gateways (pay.pay.ua, fondy,
wayforpay…); the merchant and card key are the signature of whoever takes the money.

⚠⚠ A find is not a publication: a key, GTM, phone, and pixel in a fingerprint are
published only by the owner's decision; the tool finds them and puts them into
`keys`, the human decides what to show outward.

### 3.3 The storefront map without keys (`osint_shop`)

`/products.json` at Shopify is closed, but the sitemap is open: from there the
product count, titles, and collection. The platform — by markers in the markup
(`OSINT_SHOP_PLATFORM`: shopify/opencart/woocommerce/prestashop/okaycms/tilda).

```python
from clacoto_tools.osint_.osint_shop import osint_shop_map, osint_shop_models

m = osint_shop_map('https://example.org')   # {'platform','products','titles','collections'}
osint_shop_models(m['titles'])              # frequent article numbers: 14960-051, 4179
```

The homonym guess: "Ariete" at the farm is goggles, not De'Longhi coffee makers; the
storefront map tells them apart by the titles, not by the domain name.

### 3.4 Twins: which sites from the list are one hand (`osint_twin`)

A farm hides behind different domains, but the template is one: robots.txt, favicon,
the 404 page, and the footer signature match byte for byte, and the hosting is one /24.
`osint_twin_probe` takes five layers from a host (the IP via DoH and its /24, three
shas, and the set of signatures from the markup), `osint_twin_group` glues the hosts
by union-find across any shared layer and shows which exact layer each cluster was
glued by.

```python
from clacoto_tools.osint_.osint_twin import osint_twin_probe, osint_twin_group

p = osint_twin_probe('megasvit.shop', deep=True)   # {'net','robots','favicon',
                                                   #  'notfound','footer','marks'}
g = osint_twin_group(open('sites.txt').read().split(), deep=True)
g['clusters']    # [{'members': […], 'via': {'net': '198.51.100.0/24', …}}]
```

`deep=True` appends the same host's scripts to the markup: at SPA stores the footer
lives in the bundle and is not in the bare HTML — without `deep` the `footer` layer
stays silent for such sites, not "clean".

### 3.5 Wikipedia as a reference about a name (`osint_wiki`)

"What brand is this Ariete?" — a bare wiki `fetch` gives 403, REST/action API with a
contact UA — 200.

```python
from clacoto_tools.osint_.osint_wiki import osint_wiki_summary, osint_wiki_text

osint_wiki_summary('it', 'Ariete_(azienda)')   # the brief extract + URL
osint_wiki_text('ru', 'Ариете', intro=False)   # the whole article; intro=True gives the intro
```

⚠ It resolves redirects (`redirects=1` on the action API; the REST summary follows them too): the article about a brand homonym may turn
out to be the article about the parent company — read the `title` in the response,
not the one you asked for.

## 4. Known problems

1. **crt.sh bans silently** — the answer comes as an HTML error or empty JSON after N
   requests; the module presses exponential backoff, but the roots are still worth
   running in batches up to about 60 a day.
2. **A name in CT ≠ a live site**: most are empty slots of certificate generators;
   liveness is the `osint_flavor` step, not the CT step.
3. **CDX lies "Temporarily Offline" for days** — an empty answer here is not "no
   snapshots" but "later"; retry is inside, but trust the "0 snapshots" output only
   after the full number of attempts (`error` empty).
4. **A snapshot is the age ceiling, not the launch date**: weeks pass between a site's
   appearance and the crawler's first visit.
5. **A shared layer ≠ kinship**: the engine's stock favicon and robots glue a whole
   engine cluster, and a CDN substitutes the IP and its own 404; look at the layer's
   occupancy in the result's `shares` and the cluster's `via` — a silent layer is more honest than
   a lie.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          17f1d1a3
osint_arch    ea16ef88
osint_ct      6bee130c
osint_flavor  98d74742
osint_keys    bf788efd
osint_shop    cd7288ed
osint_twin    20bfdcf3
osint_wiki    20738b3f
-->
