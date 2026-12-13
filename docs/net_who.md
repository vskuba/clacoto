# net_who — who hosts: DNS records, the authoritative answer, the IP owner and dates

> The third question after "what engine" — "who runs it": the NS servers and the AS give
> the hosting, the registry's dates — the name's age, the authoritative answer — where the zone
> points without intermediaries. All without keys: DoH, rdap.org, whois-43, dig.

## 1. Records and owner

```python
from net_.net_who import net_who_dns, net_who_ip, net_who_reg, net_who_aa, net_who_sweep

await net_who_dns('example.com')          # A/AAAA/NS/MX/TXT through DoH
await net_who_ip('198.51.100.93')       # {'asn': '200000', 'org': '…', 'country': 'UA'}
await net_who_reg('example.com')          # created/expiry/registrar (RDAP, fallback whois-43)
```

## 2. The authoritative answer (`net_who_aa`) — where the zone points without intermediaries

A recursive resolver answers what everyone sees; the zone's NS — what lies in
the zone. A divergence catches moves, outdated NS and zones under brand protection
(CSC): `aa: true` at a foreign hoster on a stolen name — delegation under
the brand owner's signature, not stealth squatting.

```python
r = await net_who_aa('example.com')
r['servers']['udns1.cscdns.net.']['A']      # ['198.51.100.93'] — the NS itself, authoritatively
r['servers']['udns1.cscdns.net.']['soa']    # the zone's serial (freezing is visible by it)
r['diff']                                   # whether the A diverged from the recursive one
```

## 3. In a batch

```bash
PYTHONPATH=. python3 -m net_.net_who dns example.com
PYTHONPATH=. python3 -m net_.net_who aa example.com
PYTHONPATH=. python3 -m net_.net_who sweep example.com example.org example.net   # a table of layers
```

⚠ The DoH answer is parsed as is — raw `name/value` by type, the parsing is on
the caller.
⚠ `diff` is a surface: NSs have the right to answer differently (split-horizon,
geo-delivery); the use — the fact itself of where the zone points without intermediaries.
⚠ `aa` calls the system `dig`; without it in PATH — an `error` in words, not a fall.