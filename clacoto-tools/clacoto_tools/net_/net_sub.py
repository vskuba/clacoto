"""Subdomain probing: where the live host is, and where wildcard-DNS paints phantoms.

Search: subdomain probing with wildcard detection, does the domain have dev or shop, live hosts behind wildcard dns
Documentation: net_sub

In network reconnaissance the question "does the domain have dev/test/stage/shop" comes
up constantly, and the answer is almost always the same trick: a zone with a wildcard
(`*.domain`) hands out a record for **every** invented name, and a naive sweep reports
"staging!" on eight names out of eight. A live host is recognized not by the fact of a
record but by the address: it looks **not** at the domain's own IP. Here this pair of
steps is one call: take the apex A, walk word × domain, split into "wildcard" and
"real".

## What is here

* `net_sub_probe` — a batch of domains × probe words; per domain a `wildcard` verdict
  and the list of live subdomains (the ones looking at a foreign IP).

⚠ A resolving name is not a host: compare IPs, not records. ⚠ A wildcard domain can
also hold a live subdomain on top (`shop.example` on a foreign machine in a wild zone) —
the comparison with the apex catches this, "compare with yesterday's self" does not.
"""
from concurrent.futures import ThreadPoolExecutor

import httpx

DOH = 'https://dns.google/resolve'
SUB_WORDS = ('dev', 'test', 'stage', 'staging', 'shop', 'm', 'cdn', 'old',
             'admin', 'api', 'new', 'demo', 'beta', 'www')


def net_sub_probe(domains, *, words=SUB_WORDS, timeout: float = 8.0,
                  workers: int = 24) -> dict:
    """Domains × probe words: where the wildcard is, where the live host on a foreign IP is.

    Search: probe subdomains of a domain, wildcard dns caught in probing, which subdomains actually live

    Args:
        domains: a list of domains.
        words: the probe subdomains (a common map by default).
        timeout: seconds for a DoH answer.
        workers: parallel requests.

    Returns:
        {'ok': found anywhere, 'rows': [{'domain',
         'apex': [apex IPs], 'wildcard': bool,   # all probes = the apex address
         'phantom': [names matching the apex],
         'live': [{'sub','a'}]                  # probes with a foreign address
         }]}
    """
    names = [d for d in domains] + [f'{w}.{d}' for d in domains for w in words]
    with ThreadPoolExecutor(workers) as pool:
        got = list(pool.map(lambda n: _net_sub_a(n, timeout), names))
    a_by_name = dict(zip(names, got))
    rows = []
    for d in domains:
        apex = set(a_by_name.get(d, []))
        phantom, live = [], []
        for w in words:
            sub = f'{w}.{d}'
            a = a_by_name.get(sub, [])
            if not a:
                continue
            if apex and set(a) <= apex:
                phantom.append(sub)
            else:
                live.append({'sub': sub, 'a': a})
        wildcard = len(phantom) >= max(2, len(words) * 2 // 3)
        rows.append({'domain': d, 'apex': sorted(apex), 'wildcard': wildcard,
                     'phantom': phantom, 'live': live})
    return {'ok': any(r['live'] for r in rows), 'rows': rows}


def _net_sub_a(name: str, timeout: float) -> list:
    """The name's A records via DoH; a CNAME is unfolded to addresses."""
    try:
        r = httpx.get(DOH, params={'name': name, 'type': 'A'}, timeout=timeout)
        js = r.json()
        return [a['data'] for a in js.get('Answer', [])
                if a.get('type') == 1 and a.get('data')]
    except (httpx.HTTPError, ValueError):
        return []


if __name__ == '__main__':
    import argparse

    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('domains', nargs='+')
    _P.add_argument('--words', default=','.join(SUB_WORDS))
    _C = _P.parse_args()
    _res = net_sub_probe(_C.domains, words=_C.words.split(','))
    for _r in _res['rows']:
        print(f"{_r['domain']:<26} apex={','.join(_r['apex']) or '-':<16} "
              f"wildcard={'yes' if _r['wildcard'] else 'no':<3} "
              f"phantoms={len(_r['phantom'])}")
        for _l in _r['live']:
            print(f"    LIVE {_l['sub']:<34} -> {','.join(_l['a'])}")
    raise SystemExit(0 if _res.get('ok') else 1)
