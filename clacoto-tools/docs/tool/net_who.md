# net_who — who hosts: DNS records, authoritative answer, IP owner, and dates

> The third question after "what engine is it" is "who runs it": NS servers and
> AS reveal the hosting, registry dates reveal the name's age, and the
> authoritative answer reveals where the zone points without middlemen. All
> without API keys: DoH, rdap.org, whois-43, dig.

## 1. Records and owner

```python
from net_.net_who import net_who_dns, net_who_ip, net_who_reg, net_who_aa, net_who_sweep

await net_who_dns('example.com')          # A/AAAA/NS/MX/TXT via DoH
await net_who_ip('198.51.100.93')       # {'asn': '200000', 'org': '…', 'country': 'UA'}
await net_who_reg('example.com')          # created/expiry/registrar (RDAP, whois-43 as fallback)
```

## 2. The authoritative answer (`net_who_aa`) — where the zone points without middlemen

A recursive resolver answers what everyone sees; the zone's NS servers answer
what actually sits in the zone. The discrepancy catches migrations, stale NS,
and zones under brand protection (CSC): `aa: true` on a foreign hoster for a
stolen name — delegation signed by the brand owner, not stealth squatting.

```python
r = await net_who_aa('example.com')
r['servers']['udns1.cscdns.net.']['A']      # ['198.51.100.93'] — the NS itself, authoritatively
r['servers']['udns1.cscdns.net.']['soa']    # the zone serial (staleness is visible through it)
r['diff']                                   # whether A diverged from the recursive answer
```

## 3. In a batch

```bash
PYTHONPATH=. python3 -m clacoto_tools.net_.net_who dns example.com
PYTHONPATH=. python3 -m clacoto_tools.net_.net_who aa example.com
PYTHONPATH=. python3 -m clacoto_tools.net_.net_who sweep example.com example.org example.net   # a table of layers
```

⚠ The DoH answer is parsed as-is — raw `name/value` by type, parsing left to
the caller.
⚠ `diff` is a surface: NS servers may answer differently (split-horizon,
geo-serving); the value is the fact itself — where the zone points without
middlemen.
⚠ `aa` calls the system `dig`; without it in PATH — a worded `error`, not a
crash.
