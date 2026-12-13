# The PTR census: a block's reverse zone as a map of a hoster's machines

> We know how to look at a domain (`net_who`); the reverse look — "who is signed onto
> this address" — was by hand every time the same thirty lines with `dig` and
> ThreadPoolExecutor. Here it is one call: DoH (dns.google), without dig and seeds.

## 1. One address

```python
from net_.net_ptr import net_ptr_get

net_ptr_get('157.90.95.176')      # 'h54.default-host.net' — the pool's front
net_ptr_get('203.0.113.9')         # '' — no reverse (fresh allocation ≠ dead)
```

## 2. By a block

```python
from net_.net_ptr import net_ptr_sweep

r = net_ptr_sweep(['2001:db8:0:2d00::/120', '198.51.100.0/24'])
r['probed']; r['named']            # how many were poked, how many with a reverse
r['by_name']['business-141.default-host.net']   # name → all its addresses
```

A CIDR unfolds into addresses; `cap` (4096 by default) will not let a finger
wreck the resolver in a /8.

```bash
PYTHONPATH=. python3 -m net_.net_ptr get 157.90.95.176
PYTHONPATH=. python3 -m net_.net_ptr sweep 198.51.100.0/24
```

⚠ Neighborhood in a block proves nothing: business-N and someone else's clients
lie mixed together, the pool is shared. This is an enumeration surface, not a conclusion
about the owner.