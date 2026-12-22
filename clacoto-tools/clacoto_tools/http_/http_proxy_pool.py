"""A proxy pool: download a batch, check a batch, hand out a clean IP for every attempt.

Search: proxy pool fetch check rotate, clean ip for every attempt, free public proxies from list apis
Documentation: http_proxy

`http_proxy.py` can parse a provider's line and check one address. Here — the next
step: when proxies are taken from **free lists** (there are dozens of them, fewer than
half are alive) and when every request must leave from its own address, because the
site counts attempts by IP.

## What is here

* `http_proxy_pool_fetch` — pull an `ip:port` list out of public list-apis;
* `http_proxy_pool_alive` — warm a list up to a needed target in parallel and keep the
  ones alive exactly for it (not "a proxy in general", but "up to this site"; a list
  degrades within minutes);
* `http_proxy_pool_rotate` — an attempt counter: the next call gives a live proxy, marks
  a burnt one (lock, timeouts) and skips around it.

⚠ **A live foreign proxy = a foreign transport.** The rotation hands the address out as
a string, and the caller calls `http_pool_transport(proxy)`: the transport is each
exit's own, and mixing exits in one connection is forbidden (`http_pool.py`).
"""
import asyncio
import re
import urllib.parse

import httpx

HTTP_PROXY_POOL_SOURCES = (
    # list-apis without a key: geonode/openproxylist give JSON, proxyscrape — strings;
    # about 5% are alive in the lists, which is why there are several pages, not one
    'https://proxylist.geonode.com/api/proxy-list?limit=250&page=1'
    '&sort_by=lastChecked&sort_type=desc&protocols=http%2Chttps&anonymity=high%2Celite',
    'https://proxylist.geonode.com/api/proxy-list?limit=250&page=2'
    '&sort_by=lastChecked&sort_type=desc&protocols=http%2Chttps&anonymity=high%2Celite',
    'https://proxylist.openproxylist.org/api/v2/proxy/list'
    '/proxy_types%5B%5D=http&format=json&limit=300',
    'https://www.proxyscrape.com/v2/?request=displayproxies&protocol=http'
    '&timeout=6000&country=all&ssl=all&anonymity=elite',
    # github lists: thousands of lines, updated every minute, the format is a line per proxy
    'https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt',
    'https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt',
)

# Lists with a country filter. ⚠⚠ Kept separately because they answer a DIFFERENT
# question: a general list gives "a live proxy from anywhere", and here an exit from the
# needed country is required. A Ukrainian store sees an order from Ecuador right away,
# and no browser fingerprint will cover that up.
#
# ⚠ `{country}` is substituted in lowercase or uppercase in place: proxyscrape's country
# code is lowercase, geonode's and proxifly's — uppercase. That is no fussiness but a
# condition of the answer: the wrong case — an empty list without explanations.
HTTP_PROXY_POOL_COUNTRY_SOURCES = (
    'https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies'
    '&protocol=http&country={lower}&proxy_format=ipport&format=text',
    'https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http'
    '&timeout=10000&country={upper}',
    'https://proxylist.geonode.com/api/proxy-list?limit=500&page=1'
    '&sort_by=lastChecked&sort_type=desc&country={upper}&protocols=http%2Chttps',
    'https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/'
    'countries/{upper}/data.txt',
)


def http_proxy_pool_country_sources(country: str) -> tuple:
    """The list-apis that give proxies of **this** country.

    Search: list apis of proxies for a country, where to fetch proxies of a country, free proxy list urls by country

    Args:
        country: the ISO-3166 alpha-2 code ("UA").

    Returns:
        a tuple of URLs ready for `http_proxy_pool_fetch`.

    ⚠⚠ A declared country is not a verified one. The lists mark addresses by their own
    geolocation database, and it lies: out of a hundred addresses declared Ukrainian, 78
    turned out to be such, the rest — Germany, Spain, Turkey, India. That is why after
    collecting, the country is confirmed by the address itself (`http_proxy_country`),
    and the source is not taken at its word.
    """
    code = str(country or '').strip()[:2]

    return tuple(one.format(lower=code.lower(), upper=code.upper())
                 for one in HTTP_PROXY_POOL_COUNTRY_SOURCES)


async def http_proxy_pool_fetch(sources: tuple = HTTP_PROXY_POOL_SOURCES,
                                limit: int = 0) -> dict:
    """Collect `ip:port` from public list-apis (JSON arrays and text lists).

    Search: collect free proxies from list apis, ip and port pairs from public lists, gather a proxy batch

    Args:
        sources: the list-apis' addresses; both a JSON with an ip/port field and plain
            text with a line per proxy are parsed.
        limit: how many lines to take at most (0 — as many as they gave).

    Returns:
        {'ok': something arrived, 'count': how many, 'proxies': ['ip:port', …],
         'errors': where reading failed}
    """
    async with httpx.AsyncClient(follow_redirects=True, timeout=20) as c:
        answers = await asyncio.gather(*(c.get(u) for u in sources),
                                       return_exceptions=True)
    proxies, errors = [], []
    for src, a in zip(sources, answers):
        try:
            raw = a.json()
            raw = [f"{p['ip']}:{p['port']}" for p in
                   (raw.get('data') or raw.get('hydra:member')
                    or raw.get('member') or [])]
        except (ValueError, AttributeError, KeyError, TypeError):
            try:
                # text lists come as 'ip:port', 'ip:port:country' and with a header comment
                raw = re.findall(r'\d{1,3}(?:\.\d{1,3}){3}:\d{2,5}', a.text)
            except AttributeError:
                errors.append(urllib.parse.urlsplit(str(src)).netloc)
                continue
        proxies += raw
        if not raw:
            errors.append(urllib.parse.urlsplit(str(src)).netloc)
    proxies = list(dict.fromkeys(proxies))  # the sources overlap, we cut the duplicates
    return {'ok': bool(proxies), 'count': len(proxies),
            'proxies': proxies[:limit or None], 'errors': errors}


async def http_proxy_pool_alive(proxies: list, probe: str, workers: int = 40,
                               timeout: float = 6.0) -> dict:
    """Keep the proxies that are alive **up to a concrete target** (GET probe, its own client).

    Search: keep proxies alive to a target, probe the proxy pool against one host, which proxies still work

    Args:
        proxies: a list of `ip:port`.
        probe: where we go (usually the target's main page; a GET — POST-login counters
            are not touched).
        workers: how many warmups go at once.
        timeout: seconds per proxy; we do not wait for a silent one longer.

    Returns:
        {'alive': ['ip:port', …], 'dead': [{'proxy':…, 'error':…}], 'checked': how many}

    ⚠ The warmup connection is opened anew: the question is "does it work now", not "did
    it work in the pool" — hence its own client, not the shared pool (`http_proxy_check`).
    """
    sem = asyncio.Semaphore(workers)

    async def one(p):
        async with sem:
            try:
                async with httpx.AsyncClient(proxy=f'http://{p}', timeout=timeout,
                                             follow_redirects=True) as c:
                    r = await c.get(probe, headers={'User-Agent': 'Mozilla/5.0'})
                if r.status_code == 200 and len(r.text) > 1000:
                    return p, ''
                # the address stays in the first position and in the refusal: without it
                # the list of the dead cannot be cleaned up — unclear which address to drop
                return p, f'http={r.status_code} len={len(r.text)}'
            except Exception as e:
                return p, f'{type(e).__name__}'

    results = await asyncio.gather(*(one(p) for p in proxies))
    return {'alive': [p for p, e in results if not e],
            'dead': [{'proxy': p, 'error': e} for p, e in results if e],
            'checked': len(results)}


def http_proxy_pool_rotate(proxies: list, per_ip: int = 2) -> dict:
    """An attempt counter: `next()` gives the next live proxy, `burn()` burns a burnt one.

    Search: rotate a live proxy per attempt, next proxy and burn a dead one, attempt counter over the pool

    Returns {'next': call -> 'http://ip:port' or '' (all burnt),
    'burn': call with an address — the proxy is struck out, 'left': how many are alive}.
    A round-robin walk: each proxy `per_ip` handouts, then the queue goes around (the
    anti-bruteforce window on a site is usually wider — no more than a couple-three
    attempts per IP).
    """
    pool = {p if '://' in p else f'http://{p}': per_ip for p in proxies}

    def pick() -> str:
        for p in list(pool):
            if pool[p] > 0:
                pool[p] -= 1
                return p
        return ''

    def burn(proxy: str) -> None:
        pool[proxy] = 0

    return {'next': pick, 'burn': burn, 'left': lambda: sum(pool.values())}
