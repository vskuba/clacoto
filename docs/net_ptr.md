# PTR census: the neighborhood's reverse zone as the hoster's machine map

> Looking at a domain is easy (`net_who`); the reverse glance — "who is signed
> up for this address" — means hand-writing the same thirty `dig` lines plus a
> ThreadPoolExecutor every time. Here it is one call: DoH (dns.google), no dig,
> no seeds.

## 1. A single address

```python
from net_.net_ptr import net_ptr_get

net_ptr_get('203.0.113.10')      # 'h10.example-hoster.net' — the pool's front
net_ptr_get('203.0.113.9')         # '' — no reverse (fresh allocation ≠ dead)
```

## 2. A whole neighborhood

```python
from net_.net_ptr import net_ptr_sweep

r = net_ptr_sweep(['2001:db8:0:2d00::/120', '198.51.100.0/24'])
r['probed']; r['named']            # how many probed, how many with a reverse
r['by_name']['pool-141.example-hoster.net']   # name → all of its addresses
```

The CIDR expands to addresses; `cap` (default 4096) keeps a stray /8 from
hammering the resolver.

```bash
PYTHONPATH=. python3 -m clacoto_tools.net_.net_ptr get 203.0.113.10
PYTHONPATH=. python3 -m clacoto_tools.net_.net_ptr sweep 198.51.100.0/24
```

⚠ Neighborhood membership proves nothing: business-N boxes and other customers'
sites lie intermixed, the pool is shared. This is an enumeration surface, not a
conclusion about the owner.
