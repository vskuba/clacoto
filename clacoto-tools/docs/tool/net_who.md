# net_who — who hosts: DNS records, authoritative answer, IP owner, and dates

> Ask who runs a host: NS servers and AS reveal hosting, registry dates reveal the name's age, and the authoritative answer shows where the zone points without middlemen.

Search: who hosts this domain, dns records and ip owner, authoritative nameserver answer, domain registration dates, batch host lookup

## 1. What it is for

After "what engine is it", the next question is "who runs it". NS servers and AS reveal hosting,
registry dates reveal the name's age, and the authoritative answer reveals where the zone points
without a recursive resolver's cache. All without API keys: DNS-over-HTTPS, `rdap.org`, whois-43,
and `dig`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_who dns example.com
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_who aa example.com
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_who ip 198.51.100.93
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_who sweep example.com example.org example.net
```

`dns` prints A, AAAA, NS, MX, and TXT. `aa` asks the zone's own name servers. `ip` reads the AS
and organisation. `reg` reads registry dates. `sweep` prints one line per name — created date, NS,
first MX, A, and error; the returned rows also carry SPF, expiry and registrar.

## 3. Records and owner

```python
from clacoto_tools.net_.net_who import net_who_dns, net_who_ip, net_who_reg, net_who_aa, net_who_sweep

await net_who_dns('example.com')          # A/AAAA/NS/MX/TXT via DoH
await net_who_ip('198.51.100.93')         # {'asn': '200000', 'org': '...', 'country': 'UA'}
await net_who_reg('example.com')          # created/expiry/registrar (RDAP, whois-43 fallback)
```

The DoH answer is returned as raw `data` strings grouped by record type. Parsing is left to the
caller.

## 4. The authoritative answer (`net_who_aa`) — where the zone points without middlemen

A recursive resolver answers what everyone sees; the zone's NS servers answer what sits in the
zone. The discrepancy catches migrations, stale NS, and zones under brand protection.

```python
r = await net_who_aa('example.com')
r['servers']['udns1.example.net.']['A']      # ['198.51.100.93'] - the NS itself
r['servers']['udns1.example.net.']['soa']    # the zone serial; staleness is visible
r['diff']                                    # whether A diverged from the recursive answer
```

`diff` is a surface, not a verdict: NS servers may answer differently by design (split-horizon,
geo-serving). The value is the fact itself.

## 5. In a batch

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_who sweep example.com example.org example.net
```

The sweep runs the layers for each target and prints one line per domain. Use it to compare
several domains without repeating the same commands.

## 6. Worked example

Start with the records and the IP owner, then ask the zone itself:

```python
from clacoto_tools.net_.net_who import net_who_aa, net_who_dns, net_who_ip

records = await net_who_dns('example.com')
owner = await net_who_ip('198.51.100.93')
authoritative = await net_who_aa('example.com')
print(records, owner, authoritative['diff'])
```

The recursive answer and the authoritative answer may differ. That difference is the fact to
investigate, not an automatic error.

## 7. Pitfalls

- The DoH answer is parsed as-is: raw `data` strings by type.
- `diff` can reflect split-horizon or geo-serving, not only a stale zone.
- `aa` calls the system `dig`. Without it in `PATH`, the answer is a worded `error`, not a crash.
- Registry data can lag a recent transfer. The date is a signal, not proof of ownership.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ed4830f5
net_who       347f1f48
-->
