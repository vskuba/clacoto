"""Byte-for-byte twins: which sites are one hand, even under different signboards.

Search: sites that are one hand under different signboards, byte-for-byte site twins, which shops are owned by the same people

`osint_flavor` answers "what kind of host", `web_fingerprint` — "what engine".
Here is the third question — "whose": a network hides behind a dozen domains,
but robots.txt, the favicon, the 404 page and the footer signature are generated
by one template, and they match byte for byte. Inspecting N sites by hand means
curl + md5 per layer every time, a half-screen table and the risk of comparing
the wrong things; here — one pass: five layers per host and clustering hosts
into byte-twin groups (union-find through any shared layer).

## What is here

* `osint_twin_probe` — one site: the A record and /24 (via DoH — local DNS
  lies and stays silent), sha of robots.txt, sha of favicon, sha of the 404
  page, signatures from markup ("Створено", "Created by", "© …"); with
  `deep=True` it also peeks into same-host scripts — SPA templates keep the
  footer exactly there;
* `osint_twin_group` — a batch: probes in parallel, a "layer -> hash -> hosts"
  map, and clusters — connected twin groups with the gluing layer named.

⚠ A stock engine favicon or robots (the OpenCart, Tilda default) will glue
unrelated sites into a cluster — check layer population in `shares`: thirty
hosts on one favicon is a shared engine, not kinship.
⚠ A CDN (Cloudflare) fronts both the IP and its own 404 page — those layers
stay silent or lie; robots and the footer usually stay native.
"""
import asyncio
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import httpx

from clacoto.net_.net_who import net_who_dns

OSINT_TWIN_UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/120'}
OSINT_TWIN_404 = '/osint-twin-404-7c3f'  # a knowingly dead path: the answer is the 404 page's print
OSINT_TWIN_SIGN = re.compile(
    r'(?:створено|створен[оіу]?|створен[оіу]?\s+сайти?|created\s+(?:by|with)|made\s+(?:by|with)'
    r'|powered\s+by|розробка|разработка|design(?:ed|s)?\s+by|©)'
    r'[^<]{0,50}', re.I)


OSINT_TWIN_SCRIPT = re.compile(r'<script[^>]+src=["\']([^"\']+)["\']', re.I)


def osint_twin_probe(target: str, *, timeout: float = 12.0, deep: bool = False) -> dict:
    """One site: the network layer and four byte-for-byte fingerprints.

    Search: fingerprints of one site, byte fingerprints and network layer, is this site a twin of that one

    Args:
        target: a domain or URL (the scheme does not matter, the host is taken).
        timeout: seconds per layer.
        deep: also climb into same-host scripts — an SPA keeps its footer there.

    Returns:
        {'ok', 'target', 'ip', 'net': 'a.b.c.0/24', 'robots', 'favicon',
         'notfound', 'footer': sha over the signature set, 'marks': [signatures],
         'error'} — a hash is empty wherever a layer did not answer.
    """
    host = re.sub(r'^https?://', '', target).split('/')[0]
    out = {'ok': False, 'target': host, 'ip': '', 'net': '', 'robots': '',
           'favicon': '', 'notfound': '', 'footer': '', 'marks': [], 'error': ''}
    try:
        dns = asyncio.run(net_who_dns(host, types=('A',)))
        ips = dns['records'].get('A', [])
        out['ip'] = ips[0] if ips else ''
        if out['ip']:
            out['net'] = '.'.join(out['ip'].split('.')[:3]) + '.0/24'
    except Exception as exc:  # DoH unavailable — the network layer stays silent, we move on
        out['error'] = f'dns: {exc}' if not out['error'] else out['error']
    base = f'https://{host}'
    with httpx.Client(headers=OSINT_TWIN_UA, timeout=timeout,
                      follow_redirects=True) as client:
        code, body = _get(client, base + '/robots.txt')
        out['robots'] = _sha(body) if code == 200 and body.strip() else ''
        code, body = _get(client, base + '/favicon.ico')
        out['favicon'] = _sha(body) if code == 200 and body else ''
        code, body = _get(client, base + OSINT_TWIN_404)
        out['notfound'] = _sha(body) if body else ''
        code, home = _get(client, base + '/')
        text = home.decode('utf-8', 'replace')
        if deep:
            for url in _scripts(home, base):
                code, chunk = _get(client, url)
                text += '\n' + chunk.decode('utf-8', 'replace')
        text = re.sub(r'<[^>]+>', ' ', text)
        marks = sorted({re.sub(r'\s+', ' ', m).strip().lower()
                        for m in OSINT_TWIN_SIGN.findall(text) if len(m.strip()) > 2})
        out['marks'] = marks[:8]
        out['footer'] = _sha('|'.join(marks).encode('utf-8')) if marks else ''
    out['ok'] = any(out[k] for k in ('ip', 'robots', 'favicon', 'notfound', 'footer'))
    return out


def osint_twin_group(targets, *, workers: int = 8, timeout: float = 12.0,
                     deep: bool = False) -> dict:
    """A batch of probes and byte-twin clusters.

    Search: cluster sites into byte twins, group a batch of sites by fingerprints, twins among many sites in one run

    Args:
        targets: a list of domains/URLs (or one string).
        workers: parallel probes (hosters dislike a race).
        timeout: seconds per layer inside a probe.
        deep: probes that also read scripts (slower, but the SPA footer speaks).

    Returns:
        {'ok', 'probes': [dicts from `osint_twin_probe`],
         'shares': {layer: {hash: [targets]}},      # only hashes with 2+ targets
         'clusters': [{'members': […], 'via': {layer: hash}}]}  # union-find, size ≥ 2
    """
    if isinstance(targets, str):
        targets = [targets]
    with ThreadPoolExecutor(workers) as pool:
        probes = list(pool.map(lambda t: osint_twin_probe(t, timeout=timeout,
                                                         deep=deep), targets))
    layers = ('net', 'robots', 'favicon', 'notfound', 'footer')
    shares = {}
    for layer in layers:
        by = {}
        for p in probes:
            h = p[layer]
            if h:
                by.setdefault(h, []).append(p['target'])
        shares[layer] = {h: v for h, v in by.items() if len(v) > 1}
    parent = {p['target']: p['target'] for p in probes if p['ok']}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for hashed in shares.values():
        for names in hashed.values():
            for n in names[1:]:
                a, b = find(names[0]), find(n)
                if a != b:
                    parent[b] = a
    groups = {}
    for t in parent:
        groups.setdefault(find(t), []).append(t)
    clusters = []
    for members in groups.values():
        if len(members) > 1:
            layer_of = {}
            for layer, hashed in shares.items():
                for h, names in hashed.items():
                    if len(set(names) & set(members)) > 1:
                        layer_of[layer] = h
            clusters.append({'members': sorted(members), 'via': layer_of})
    return {'ok': True, 'probes': probes, 'shares': shares,
            'clusters': sorted(clusters, key=lambda c: -len(c['members']))}


def _sha(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:12] if data else ''


def _get(client: httpx.Client, url: str) -> tuple:
    """GET falling back to http://; returns (status, bytes) or (None, b'')."""
    for candidate in (url, url.replace('https://', 'http://', 1)):
        try:
            r = client.get(candidate, follow_redirects=True)
            return r.status_code, r.content
        except httpx.HTTPError:
            continue
    return None, b''


def _scripts(html: bytes, base: str, limit: int = 6) -> list:
    """Same-host scripts from the markup: external CDNs are not the author's signature."""
    found, seen = [], set()
    for src in OSINT_TWIN_SCRIPT.findall(html.decode('utf-8', 'replace')):
        url = urljoin(base + '/', src)
        if urlparse(url).netloc == urlparse(base).netloc and url not in seen:
            seen.add(url)
            found.append(url)
    return found[:limit]


if __name__ == '__main__':
    import argparse
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('targets', nargs='*', help='domains or a file with a list')
    _P.add_argument('--workers', type=int, default=8)
    _P.add_argument('--timeout', type=float, default=12.0)
    _P.add_argument('--deep', action='store_true', help='hunt the footer in host scripts too')
    _a = _P.parse_args()
    src = []
    for n in _a.targets:
        try:
            src += [x.strip() for x in open(n) if x.strip() and not x.startswith('#')]
        except OSError:
            src.append(n)
    got = osint_twin_group(src, workers=_a.workers, timeout=_a.timeout, deep=_a.deep)
    print('target\tip\tnet\trobots\tfavicon\tnotfound\tfooter\tmarks')
    for p in got['probes']:
        print(f"{p['target']}\t{p['ip']}\t{p['net']}\t{p['robots']}\t{p['favicon']}"
              f"\t{p['notfound']}\t{p['footer']}\t{'; '.join(p['marks'][:3])}")
    for c in got['clusters']:
        print(f"\ncluster ×{len(c['members'])}: {', '.join(c['members'])}")
        for layer, h in c['via'].items():
            print(f"  {layer} = {h}")
