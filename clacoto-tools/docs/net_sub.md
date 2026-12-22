# Subdomain probe: a live host versus the wildcard-DNS phantom

> Cycling through `dev/shop/stage…` reports "staging!" on eight names out of
> eight when the zone is wildcarded: a record exists for every invented name.
> A live host is recognized not by the record's existence but by the address —
> it looks at the **IP**, not at the domain's name.

## How

```python
from net_.net_sub import net_sub_probe

r = net_sub_probe(['example.net', 'example.org'])
for row in r['rows']:
    row['wildcard']    # True: probes collapse to the apex address (wildcard zone)
    row['phantom']     # names matching the apex — phantoms
    row['live']        # [{'sub': 'shop.example…', 'a': ['198.51.100…']}]
```

Probe words are a default map (`dev,test,stage,shop,m,cdn,old,admin,api,
new,demo,beta,www`); pass your own `words`. Wildcard — most probes matched the
apex; two or three matches (www+cdn on the same front) do not count as a zone.

```bash
PYTHONPATH=. python3 -m clacoto_tools.net_.net_sub example.net --words shop,test,demo
```

⚠ A resolvable name is not a host: judge by the IP, not by the record. ⚠ In a
wildcard zone a live subdomain can sit on top (shop on someone else's machine)
— the comparison with the apex catches that.
