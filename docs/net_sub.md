# A subdomain probe: a live host against a wildcard-DNS phantom

> Iterating `dev/shop/stage…` reports "staging!" on eight names out of eight
> if the zone has a wildcard: there is a record for every invented name. A live host
> is recognized not by the fact of a record but by the address — it looks **not**
> at the domain's IP.

## How

```python
from net_.net_sub import net_sub_probe

r = net_sub_probe(['example.net', 'example.org'])
for row in r['rows']:
    row['wildcard']    # True: the probes crumble into the apex address (a wild zone)
    row['phantom']     # names matching the apex — phantoms
    row['live']        # [{'sub': 'shop.example…', 'a': ['198.51.100…']}]
```

The probe words — a default map (`dev,test,stage,shop,m,cdn,old,admin,api,
new,demo,beta,www`), pass your own `words`. A wildcard — most probes
matched the apex; two-three matches (www+cdn on the same front) are not counted as a zone.

```bash
PYTHONPATH=. python3 -m net_.net_sub example.net --words shop,test,demo
```

⚠ A resolving name is not a host: judge by IP, not by a record. ⚠ In a wild zone
a live subdomain is possible on top (shop on someone else's machine) — the comparison with the apex
catches this.