# PTR census: the neighborhood's reverse zone as the hoster's machine map — look up an address owner or sweep a CIDR block over DNS-over-HTTPS

> Look up who is signed up for an address, or sweep a CIDR block for reverse names through DNS-over-HTTPS.

Search: reverse dns lookup for ip, ptr sweep cidr block, who owns this address reverse name, hoster machine map, ptr name to addresses

## 1. What it is for

Looking at a domain is easy (`net_who`); the reverse glance asks who is signed up for an address.
Doing it by hand means the same thirty `dig` lines plus a thread pool every time. `net_ptr` uses
DNS-over-HTTPS through `dns.google`, with no `dig` and no seed list. One call returns the name
for an address; a sweep expands a CIDR and groups addresses by reverse name.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_ptr get 203.0.113.10
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_ptr sweep 198.51.100.0/24
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_ptr sweep 2001:db8:0:2d00::/120 --workers 16
```

`get` accepts exactly one address (extra arguments are rejected). `sweep` accepts addresses
or CIDR blocks; `--workers` sets the parallel lookups.

## 3. A single address

```python
from clacoto_tools.net_.net_ptr import net_ptr_get

net_ptr_get('203.0.113.10')   # 'h10.example-hoster.net' - the pool's front
net_ptr_get('203.0.113.9')    # '' - no reverse (fresh allocation, not dead)
```

An empty string means no PTR record, not that the address is unused.

## 4. A whole neighborhood

```python
from clacoto_tools.net_.net_ptr import net_ptr_sweep

r = net_ptr_sweep(['2001:db8:0:2d00::/120', '198.51.100.0/24'])
r['probed']   # how many addresses were probed
r['named']    # how many had a reverse
r['by_name']['pool-141.example-hoster.net']   # name to all of its addresses
```

Each CIDR expands to addresses, with `cap` applied per CIDR (default 4096), so a stray `/8` does
not hammer the resolver. Addresses without a reverse are counted in `probed` but not in `named`.
`r['ok']` is true only if at least one address got a name; the CLI exits 1 otherwise.

## 5. Worked example

Look up one address, then see its block:

```python
from clacoto_tools.net_.net_ptr import net_ptr_get, net_ptr_sweep

print(net_ptr_get('203.0.113.10'))
result = net_ptr_sweep(['203.0.113.0/24'])
print(result['by_name'])
```

A name with many addresses points at a pool or shared front. Use it as an enumeration surface,
not as a conclusion about the owner.

## 6. Pitfalls

- Neighborhood membership proves nothing. Business machines and other customers' sites lie
  intermixed, and the pool is shared.
- An empty PTR does not mean the address is dead; a fresh allocation has no reverse yet.
- A large CIDR is capped. Pass a narrower block or raise `cap` deliberately.
- The resolver is external. An outage or rate limit gives missing names, not proof that none
  exist.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b56eb9d8
net_ptr       64e25b54
-->
