"""Archive snapshots: what the site showed before, now that it is dead.

Search: what the site showed before it died, wayback snapshot of a url, old version of a page in the archive
Documentation: osint_traces

Wayback is the one witness that neither argues nor switches off: a domain whose
origin died behind a CDN (SSL 525 on every path), a storefront taken down by a
conveyor, a landing that lived a week — all of them have a copy in the archive,
with a date. By hand it is the same fuss every time: CDX sits "Temporarily
Offline" for hours and days, JSON has to be told apart from an HTML stub, and a
raw copy must be called with `id_` or the archive mixes in its own chrome. Here —
a snapshot census with retry and loading exactly the version you named.

## What is here

* `osint_arch_snapshots` — a URL's snapshot census: first, last, year by year
  (or all), 200s only by default;
* `osint_arch_fetch` — the raw copy of a version (without archive chrome).

⚠ The archive catches what the crawler indexed: dark landing pages may be
missing entirely — which does not mean "the page never existed".
⚠ The first snapshot is a ceiling on the storefront's age, not its launch date:
between appearing and the crawler's first visit lie weeks.
"""
import time

import httpx

CDX_URL = 'https://web.archive.org/cdx/search/cdx'
ARCH_BASE = 'https://web.archive.org/web/'


def osint_arch_snapshots(url: str, *, from_: str = '', to: str = '',
                         everything: bool = False, attempts: int = 5,
                         retries_wait: float = 10.0,
                         timeout: float = 30.0) -> dict:
    """Snapshot census of a URL; "Temporarily Offline" is waited out with backoff.

    Search: snapshot census of a url, when was this page archived, wayback availability list of a site

    Args:
        url: the address (also understood without a scheme).
        from_, to: bounds, `YYYY` or `YYYYMMDD`.
        everything: True — all versions; False — one snapshot per year (collapse).
        attempts: tries (CDX goes offline — that is a pause, not an error).
        retries_wait: the backoff base between tries, seconds.
        timeout: seconds per request.

    Returns:
        {'ok': bool, 'url': …, 'count': int,
         'first': {'ts','status','url'}|None, 'last': …|None,
         'rows': […], 'error': in words (empty on success)}
    """
    rows, err = [], ''
    for n in range(attempts):
        if n:
            time.sleep(retries_wait * n)
        try:
            r = httpx.get(CDX_URL, params={
                'url': url, 'output': 'json', 'filter': 'statuscode:200',
                'fl': 'timestamp,original,statuscode',
                **({} if everything else {'collapse': 'timestamp:6'}),
                **({'from': from_} if from_ else {}),
                **({'to': to} if to else {}),
                **({} if everything else {'limit': '-1000'})},
                timeout=timeout, follow_redirects=True)
            js = r.json() if 'json' in r.headers.get('content-type', '') else None
        except (httpx.HTTPError, ValueError):
            js = None
        if isinstance(js, list):
            # CDX always returns the header line "timestamp original…" first
            rows = [x for x in js if isinstance(x, list)
                    and not (x and x[0] == 'timestamp')]
            err = ''
            break
        err = 'CDX: offline or garbage'
    slim = [{'ts': x[0], 'url': x[1], 'status': x[2]} for x in rows]
    return {'ok': bool(slim), 'url': url, 'count': len(slim),
            'first': slim[0] if slim else None,
            'last': slim[-1] if slim else None, 'rows': slim, 'error': err}


def osint_arch_fetch(url: str, ts: str = '', *, timeout: float = 45.0) -> dict:
    """The raw copy of a version (`ts` — from `osint_arch_snapshots`); no archive chrome.

    Search: raw copy of an archived version, wayback page without archive chrome, fetch a snapshot by timestamp

    Args:
        url: the address.
        ts: the snapshot, `YYYYMMDDHHMMSS`; empty — nearest to our time.
        timeout: seconds per download.

    Returns:
        {'ok': bool, 'url': …, 'ts': …, 'body': '…', 'error': in words}
    """
    full = f'{ARCH_BASE}{ts or "2026"}id_/{url}'
    try:
        r = httpx.get(full, timeout=timeout, follow_redirects=True)
    except httpx.HTTPError as e:
        return {'ok': False, 'url': url, 'ts': ts, 'body': '',
                'error': f'{type(e).__name__}'}
    return {'ok': r.status_code == 200, 'url': url, 'ts': ts,
            'body': r.text, 'error': '' if r.status_code == 200 else f'HTTP {r.status_code}'}


if __name__ == '__main__':
    import argparse
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('url')
    _P.add_argument('--from', dest='from_', default='')
    _P.add_argument('--to', default='')
    _P.add_argument('--all', dest='everything', action='store_true')
    _P.add_argument('--get', default='', help='snapshot for the raw copy')
    _P.add_argument('--out', default='', help='file for the copy')
    _a = _P.parse_args()
    if _a.get:
        res = osint_arch_fetch(_a.url, _a.get)
        if res['ok']:
            if _a.out:
                with open(_a.out, 'w', encoding='utf-8') as fh:
                    fh.write(res['body'])
            else:
                import sys
                sys.stdout.write(res['body'])
        else:
            print('failed:', res['error'])
    else:
        res = osint_arch_snapshots(_a.url, from_=_a.from_, to=_a.to,
                                   everything=_a.everything)
        print('snapshots:', res['count'], res['error'])
        for x in res['rows']:
            print(x['ts'], x['status'], x['url'])
