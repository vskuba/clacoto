# OSINT censuses: the CT log, the answer flavor, the archive, keys, storefronts, twins, Wikipedia

> Recon of someone else's infrastructure without keys: which names ever lit up
> on the roots (CT), which of them are live and by what trade (the answer's flavor), what
> a now-dead site showed (Wayback), what foreign services the site uses (keys), what is inside
> it (the storefront's sitemap), which of the list are
> one template under different signs (twins), and who stands behind a name
> (Wikipedia). All in batches, with pauses: free unlimited APIs
> ban silently.

## How

```python
from osint_.osint_ct import osint_ct_names
from osint_.osint_flavor import osint_flavor_sweep
from osint_.osint_arch import osint_arch_snapshots, osint_arch_fetch

names = osint_ct_names(['auebox.shop', 'trend-house.shop'])  # {'names': […]}
rows = osint_flavor_sweep(names['names'])      # the class + the cookies of each host
arch = osint_arch_snapshots('studio.example')  # {'first','last','rows'}
body = osint_arch_fetch('studio.example', arch['first']['ts'])  # a raw copy
```

`osint_flavor` classes: `nx` (no DNS) / `dns` / `down` / `ghost` (a hoster's
stub or an empty 404) / `congrat` (a conveyor's abandoned greeting page) /
`land` (a landing with a form) / `shop` (a store: a cart, yml, an engine) / `page`.
The recognition markers — the `GHOST/CONGRAT/SHOP/LAND` constants in the module's
header, they are edited for a new network. The utm probe (`?utm_source=probe`) gives away
the printing of homemade code: a host setting `utm_*` by cookies is
one programmer with what has already been found.

```bash
PYTHONPATH=. python3 -m osint_.osint_ct roots.txt          # TSV root→name
PYTHONPATH=. python3 -m osint_.osint_flavor names.txt      # TSV name→class
PYTHONPATH=. python3 -m osint_.osint_arch site.com --all   # snapshots; --get TS --out f
PYTHONPATH=. python3 -m osint_.osint_keys https://site.ua/ # keys off the page; --deep
PYTHONPATH=. python3 -m osint_.osint_shop https://site.ua/ # platform, sitemap, models
PYTHONPATH=. python3 -m osint_.osint_twin sites.txt         # hash layers + clusters; --deep
PYTHONPATH=. python3 -m osint_.osint_wiki it "Ariete_(azienda)"   # a wiki digest; --full
```

## Keys and counters off the page (`osint_keys`)

A storefront is almost never self-standing: it has a map key, an analytics pixel,
a tag container, a payment merchant. That is a registry of someone else's identifiers, and by them
a farm lights up at the neighbors (the same GTM on two sites — the same hand).

```python
from osint_.osint_keys import osint_keys_harvest, osint_keys_sweep

k = osint_keys_harvest('https://example.com/')          # {'ok', 'found': {type: [vals.]}}
k = osint_keys_harvest('https://example.com/', deep=True)  # climb into <script src> too
```

The registry of types (`OSINT_KEYS`) — from recaptcha and maps to GTM/GA, fb/tiktok/
hotjar/clarity pixels, metrica, sentry and payment gateways (pay.pay.ua, fondy, wayforpay
…); the merchant and the map key — the signature of who takes the money.

⚠⚠ A find is not a publication: a key, a GTM, a phone and a pixel in the fingerprint
are published only by the Owner's decision; the tool finds them and stacks them into
`keys`, a person decides what to light up outside.

## A storefront's map without keys (`osint_shop`)

`/products.json` at Shopify is closed, but the sitemap is open: from there a product
counter, names and a collection. The platform — by markers in the markup (`OSINT_SHOP_PLATFORM`:
shopify/opencart/woocommerce/prestashop/okaycms/tilda).

```python
from osint_.osint_shop import osint_shop_map, osint_shop_models

m = osint_shop_map('https://example.org')   # {'platform','products','titles','collections'}
osint_shop_models(m['titles'])              # frequent SKUs: 14960-…, 8K…
```

A homonym guess: the farm's "Ariete" is goggles, not De'Longhi coffee makers;
the storefront's map tells these apart by names, not by the domain's name.

## Twins: which sites of the list are one hand (`osint_twin`)

A network hides behind different domains, but the template is one: robots.txt, favicon,
the 404 page and the footer signature match byte by byte, and the hosting — by one /24.
`osint_twin_probe` takes five layers off a host (the IP through DoH and its /24, three
shas and the set of signatures from the markup), `osint_twin_group` glues hosts
with union-find through any shared layer and shows by exactly which layer
each cluster was glued.

```python
from osint_.osint_twin import osint_twin_probe, osint_twin_group

p = osint_twin_probe('megasvit.shop', deep=True)   # {'net','robots','favicon',
                                                   #  'notfound','footer','marks'}
g = osint_twin_group(open('sites.txt').read().split(), deep=True)
g['clusters']    # [{'members': […], 'via': {'net': '198.51.100.0/24', …}}]
```

`deep=True` appends the same host's scripts to the markup: at SPA stores
the footer lives in the bundle and is absent in bare HTML — without `deep` the `footer`
layer at such sites is silent, not "clean".

## Wikipedia as a reference about a name (`osint_wiki`)

"What brand is this Ariete?" — a bare wiki `fetch` gives 403, the REST/action API with
a contact UA — 200.

```python
from osint_.osint_wiki import osint_wiki_summary, osint_wiki_text

osint_wiki_summary('it', 'Ariete_(azienda)')   # a brief digest + URL
osint_wiki_text('ru', 'Ариете', intro=False)   # the full intro (or the whole article)
```

⚠ It allows redirects (`redirects=1`): an article about a brand-homonym can turn out
an article about the parent company — read the `title` in the answer, not the one you asked for.

## Rakes

1. **crt.sh bans silently** — it answers with an HTML error or an empty JSON after N
   requests; the module presses exponential backoff, but the roots are still worth
   running in batches of up to ~60 a day.
2. **A name in CT ≠ a live site**: most are empty slots of certificate
   generators; for liveness — the `osint_flavor` step, not the CT step.
3. **CDX lies "Temporarily Offline" for days** — an empty answer here is not "no
   snapshots" but "later"; retry inside, but trust the "0 snapshots" output only
   after the full number of attempts (`error` empty).
4. **A snapshot is the age's ceiling, not the launch date**: between the site's appearance and
   the crawler's first visit weeks pass.
5. **A shared layer ≠ kinship**: the engine's standard favicon and robots glue the
   whole engine into a cluster, and a CDN — substitutes the IP and its own 404; look at
   the layer's population in the cluster's `shares` and `via`: a silent layer is more honest
   than a lie.