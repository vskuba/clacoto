"""PTR sweep of address blocks: a hoster's reverse zone as a map of machines.

Search: reverse dns of an address, names over a pool of addresses, ptr records as pools
Documentation: net_ptr

`net_who_dns` looks at a domain; here — the other way round, at an address: who is
signed on it. A hoster's reverse zone (default-host.net, contaboserver.net, etc.)
gives out its machine nomenclature cheaper than a CT log: sweep the block
`2001:db8:0:2d00::/120` or `198.51.100.0/24` — and it is visible which names live
next to the shopfronts, how many addresses each front holds, where the hosting
stubs are. By hand it is the same thirty lines with a ThreadPoolExecutor and dig
every time; here — one call through DoH (dns.google, as in `net_who`, without dig
and seeds).

## What is here

* `net_ptr_get` — the PTR of one address (v4/v6);
* `net_ptr_sweep` — a batch of addresses/CIDRs, in parallel, with names grouped
  into pools: name → all addresses carrying this PTR.

⚠ The neighborhood of addresses in a block proves nothing: business-N and other
people's clients lie mixed in with the machines simply because the pool is
shared. The sweep is a surface of enumeration, not a conclusion about an owner.
⚠ An empty PTR on a fresh allocation is not a "dead address", just not signed yet.
"""
import ipaddress
from concurrent.futures import ThreadPoolExecutor

import httpx

DOH = 'https://dns.google/resolve'


def net_ptr_get(ip: str, *, timeout: float = 8.0) -> str:
    """The name by the reverse of one address; '' if there is no reverse.

    Search: reverse dns of one address, the name behind an ip, ptr record for an address

    Args:
        ip: IPv4 or IPv6.
        timeout: seconds per request.
    """
    return _net_ptr_answer(_net_ptr_arpa(ip), timeout)


def net_ptr_sweep(targets, *, workers: int = 24, timeout: float = 8.0,
                  cap: int = 4096) -> dict:
    """A sweep of reverses over a batch of addresses/CIDRs; names grouped into pools.

    Search: reverse dns sweep over addresses, ptr names grouped into pools, which names live on this subnet

    Args:
        targets: a string or a list; an element is an address or a CIDR
            (`198.51.100.0/24`, `2001:db8:0:2d00::/120`).
        workers: parallel requests.
        timeout: seconds per DoH answer.
        cap: the ceiling of addresses from one CIDR — protection from a slip of
            the finger into a /8.

    Returns:
        {'ok': bool, 'probed': int, 'named': int,
         'by_name': {PTR name: [addresses…]},   # '' = without a reverse
         'map': {address: name|''}}           # order = the order of targets
    """
    ips = _net_ptr_expand(targets, cap)
    with ThreadPoolExecutor(workers) as pool:
        names = list(pool.map(lambda ip: _net_ptr_answer(_net_ptr_arpa(ip),
                                                        timeout), ips))
    mapping = dict(zip(ips, names))
    by_name: dict = {}
    for ip, name in mapping.items():
        by_name.setdefault(name, []).append(ip)
    return {'ok': any(mapping.values()), 'probed': len(ips),
            'named': sum(1 for n in mapping.values() if n),
            'by_name': dict(sorted(by_name.items(), key=lambda kv: -len(kv[1]))),
            'map': mapping}


def _net_ptr_expand(targets, cap: int) -> list:
    """Addresses and CIDRs into one flat list without repeats."""
    if isinstance(targets, str):
        targets = [targets]
    out, seen = [], set()
    for t in targets:
        t = t.strip()
        if not t:
            continue
        if '/' in t:
            net = ipaddress.ip_network(t, strict=False)
            hosts = [str(h) for h in net.hosts()] or [str(net.network_address)]
            for ip in hosts[:cap]:
                if ip not in seen:
                    seen.add(ip)
                    out.append(ip)
        elif t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _net_ptr_arpa(ip: str) -> str:
    """The arpa name for the reverse: v4 — octets backward, v6 — nibbles backward."""
    addr = ipaddress.ip_address(ip)
    if addr.version == 4:
        return '.'.join(str(addr).split('.')[::-1]) + '.in-addr.arpa'
    hexed = addr.exploded.replace(':', '')
    return '.'.join(hexed[::-1]) + '.ip6.arpa'


def _net_ptr_answer(name: str, timeout: float) -> str:
    """One PTR via DoH; an empty string — no reverse, or the request failed."""
    try:
        r = httpx.get(DOH, params={'name': name, 'type': 'PTR'}, timeout=timeout)
        answers = r.json().get('Answer') or []
    except (httpx.HTTPError, ValueError):
        return ''
    for a in answers:
        data = (a.get('data') or '').rstrip('.').strip()
        if data:
            return data
    return ''


if __name__ == '__main__':
    import argparse
    import json

    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('cmd', choices=('get', 'sweep'))
    _P.add_argument('targets', nargs='+', help='an IP or a CIDR')
    _P.add_argument('--workers', type=int, default=24)
    _C = _P.parse_args()
    if _C.cmd == 'get' and len(_C.targets) != 1:
        _P.error('get takes exactly one address')
    if _C.cmd == 'get':
        _res = {'ok': True, 'name': net_ptr_get(_C.targets[0])}
        print(json.dumps(_res, ensure_ascii=False))
    else:
        _res = net_ptr_sweep(_C.targets, workers=_C.workers)
        print(f'probed={_res["probed"]} named={_res["named"]}')
        for _n, _ips in _res['by_name'].items():
            if not _n:
                continue
            print(f'{_n:<45} ×{len(_ips):<4} {_ips[0]}'
                  + (f' … (+{len(_ips) - 1})' if len(_ips) > 1 else ''))
    raise SystemExit(0 if _res.get('ok') else 1)
