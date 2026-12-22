# Subdomain probe: a live host versus the wildcard-DNS phantom — probe common words and tell a host by its address

> Probe common subdomain words and tell a live host by its address, not by the existence of a DNS record.

Search: subdomain enumeration wildcard dns, find live subdomain by ip, wildcard dns phantom names, common subdomain words probe, compare subdomain with apex address

## 1. What it is for

Cycling through `dev`, `shop`, `stage`, and similar names reports "staging!" on every name when
the zone is wildcarded: a record exists for every invented name. A live host is recognized by its
address, not by the record's existence. `net_sub_probe` resolves a default word map, detects a
wildcard by whether probes collapse to the apex address, and reports live hosts and phantoms.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_sub example.net --words shop,test,demo
```

`--words` replaces the default word list. Without it, the default covers `dev`, `test`, `stage`,
`staging`, `shop`, `m`, `cdn`, `old`, `admin`, `api`, `new`, `demo`, `beta`, and `www`.
The CLI exits 0 only when at least one live subdomain was found (`ok` in the result).

## 3. How

```python
from clacoto_tools.net_.net_sub import net_sub_probe

r = net_sub_probe(['example.net', 'example.org'])
for row in r['rows']:
    row['wildcard']    # True: probes collapse to the apex address
    row['phantom']     # names matching the apex - phantoms
    row['live']        # [{'sub': 'shop.example.net', 'a': ['198.51.100.7']}]
```

Wildcard means most probes matched the apex: the threshold is two thirds of the words, at least
two. With the default list, two or three matches such as `www` and `cdn` on the same front do not
make a wildcard zone.

## 4. Worked example

Probe one domain with a custom list:

```python
from clacoto_tools.net_.net_sub import net_sub_probe

result = net_sub_probe(['example.net'], words=['shop', 'test', 'demo'])
print(result['rows'][0]['live'])
```

A live subdomain can sit on top of a wildcard zone on someone else's machine. The comparison
with the apex address catches that: a name whose address differs from the apex is live even when
the zone is wildcarded.

## 5. Pitfalls

- A resolvable name is not a host. Judge by the IP, not by the record.
- In a wildcard zone, a live subdomain can sit on top. Do not discard every name just because
  the zone is wildcarded.
- The default word list is short. Pass a project's own words for a focused check.
- A DNS failure is not proof that a name is unused; try again or use a different resolver.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          dac302f9
net_sub       3837ccab
-->
