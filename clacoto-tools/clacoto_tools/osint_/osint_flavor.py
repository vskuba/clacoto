"""Census of names by response flavor: who is live, who an empty slot, who's whose.

Search: which domains are live and which are empty slots, response flavor of a host, parked domain or a real shop
Documentation: osint_traces

Hundreds of names from the CT census (`osint_ct`) are a suspect list, not
evidence: most are empty generator slots that pulled a certificate and fell
asleep. Viewing each in a browser is costly, curl without path guesses is cheap:
a root describes itself without moving. A "site created" congratulations card is
an abandoned landing conveyor; "domain not configured" is someone's stub box;
a form with utm cookies is a homegrown landing farm; a catalog with checkout is
a storefront. By hand it is one marker loop every time; here — a batch,
parallelism, and a class table.

## What is here

* `osint_flavor_probe` — one host: DNS, a root GET without guesses, class by
  markers + which Set-Cookie it sent (with a `?utm_source=probe` probe);
* `osint_flavor_sweep` — a batch of names in parallel, TSV--ready rows.

⚠ A flavor class is a shallow guess: a landing farm may answer 404 and a
storefront — a stub. The class is a reason to dig, not a conclusion.
⚠ No answer ≠ a dead name: TLS without SNI and a port closed yesterday both
look like down.
"""
from concurrent.futures import ThreadPoolExecutor

import httpx

GHOST = ('не настроен', 'not configured', 'домен не привязан', 'parking',
         'domain is parked', 'not found by server')
CONGRAT = ('поздравляем', 'сайт создан', 'лендинг', 'ваш сайт уже')
SHOP = ('okaycms', 'oct_', 'opencart', 'yml_catalog', 'корзина')
LAND = ('<form', 'utm_source', 'política de privacidad', 'privacidad')

_FLAVOR_UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 probe'


def osint_flavor_probe(name: str, *, utm: bool = True, timeout: float = 10.0) -> dict:
    """One host: what it answers from the root and which cookies it hands out.

    Search: what one host answers from the root, cookies and redirect of a name, is this site live or a parking slot

    Args:
        name: the host name (`auebox.shop`, `cooker.midorile.shop`).
        utm: True — add `?utm_source=probe&utm_medium=probe` and record which
            utm cookies the host set (the conveyor's fingerprint).
        timeout: seconds per GET (DNS counts within the same client).

    Returns:
        {'ok': bool, 'name': …, 'ip': '…'|'', 'code': int|0, 'size': int,
         'class': 'nx|dns|down|ghost|congrat|land|shop|page', 'cookies': […],
         'error': in words (empty on success)}
    """
    url = f'http://{name}/' if ':' not in name else name
    try:
        r = httpx.get(url, params=({'utm_source': 'probe', 'utm_medium': 'probe'}
                                   if utm else None), timeout=timeout,
                      follow_redirects=True, headers={'User-Agent': _FLAVOR_UA})
    except httpx.HTTPError as e:
        why = str(e).lower()
        # a closed port is not a DNS problem: the host is alive and answers, this is `down`
        cls = 'nx' if 'nodename' in why or 'nameresolution' in why else 'dns' \
            if 'connect' in why and 'refused' not in why else 'down'
        return {'ok': False, 'name': name, 'ip': '', 'code': 0, 'size': 0,
                'class': cls, 'cookies': [], 'error': f'{type(e).__name__}'}
    body = r.text.lower()
    cookies = [c.name for c in r.cookies]
    cls = 'page'
    if any(m in body for m in GHOST):
        cls = 'ghost'
    elif any(m in body for m in CONGRAT):
        cls = 'congrat'
    elif any(m in body for m in SHOP) and r.status_code == 200:
        cls = 'shop'
    elif any(m in body for m in LAND) and r.status_code == 200:
        cls = 'land'
    elif r.status_code == 404:
        cls = 'ghost' if not body.strip() else cls
    return {'ok': True, 'name': name, 'ip': str(r.url), 'code': r.status_code,
            'size': len(body), 'class': cls, 'cookies': cookies, 'error': ''}


def osint_flavor_sweep(names, *, workers: int = 12, utm: bool = True,
                       timeout: float = 10.0) -> list:
    """A batch of names in parallel; rows in names order, TSV-ready.

    Search: batch probe of names in parallel, flavor rows for a ct name list, tsv sweep over candidate domains

    Args:
        names: a list of names (CT census, a list from logs).
        workers: parallel probes (do not speed up — hosts have rate limits).
        utm: the utm cookie probe on every live host.
        timeout: seconds per host.

    Returns:
        a list of `osint_flavor_probe` dicts in names order.
    """
    if isinstance(names, str):
        names = [names]
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(lambda n: osint_flavor_probe(n, utm=utm,
                                                         timeout=timeout), names))


if __name__ == '__main__':
    import argparse
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('names', nargs='*', help='names or a file with a list')
    _P.add_argument('--workers', type=int, default=12)
    _P.add_argument('--no-utm', action='store_true', help='skip the utm probe')
    _a = _P.parse_args()
    src = []
    for n in _a.names:
        try:
            src += [x.strip() for x in open(n) if x.strip() and not x.startswith('#')]
        except OSError:
            src.append(n)
    for row in osint_flavor_sweep(src, workers=_a.workers, utm=not _a.no_utm):
        print(f"{row['name']}\t{row['code']}\t{row['size']}\t{row['class']}"
              f"\t{' '.join(row['cookies'])}\t{row['error']}")
