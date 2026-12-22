"""Redirect chains in bulk: the build's canonical seam is visible as a matrix.

Search: redirect chains of domains, where does this url really lead after redirects, canonical hops as a matrix
Documentation: http_hops

The question "where does the domain actually lead" is solved by hand with `curl -IL` per
URL — and every batch of domains is assembled anew, with the output glued from http_code
and url_effective. Here is the same — a walk without `follow_redirects`, hop after hop,
until we hit a body or the ceiling; a batch — in parallel. The matrix of final addresses
answers exactly what reconnaissance searches for the longest: whether the build
normalizes apex/www (and in which direction), whether anyone walks between domains,
whether http is alive without HSTS.

## What is here

* `http_hops_trace` — one URL's chain (on the bare scheme, without guesses);
* `http_hops_matrix` — a batch of URLs, plus a summary: where it normalizes, where the cross is.

⚠ Many answer HEAD with 405 where GET is alive: on an empty chain try `method='GET'`.
⚠ A 200 without a redirect on http is usually not "it works as is" but the absence of
HSTS; draw the canonical conclusion by the http+https pair.
"""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import httpx

UA = {'user-agent': 'Mozilla/5.0 (X11; Linux x86_64) hops-probe/1.0'}


def http_hops_trace(url: str, *, method: str = 'GET', max_hops: int = 6,
                    timeout: float = 12.0) -> dict:
    """One URL's redirect chain, stopped honestly.

    Search: trace one urls redirect chain, follow the redirects honestly, hops of a single url

    Args:
        url: the starting address.
        method: GET is more reliable than HEAD (405 on live pages).
        max_hops: the ceiling on transitions — a loop will not go round in circles.
        timeout: seconds per transition.

    Returns:
        {'ok': bool, 'start': url, 'final': url, 'code': int,
         'hops': [{'url','code','location'}], 'cross': the start's domain
         differs from the final one ('' if not), 'error': in words}
    """
    hops, cur, code, err = [], url, 0, ''
    try:
        with httpx.Client(follow_redirects=False, timeout=timeout,
                          headers=UA) as c:
            for _ in range(max_hops + 1):
                r = c.request(method, cur)
                code = r.status_code
                loc = r.headers.get('location', '')
                hops.append({'url': str(cur), 'code': code, 'location': loc})
                if code not in (301, 302, 303, 307, 308) or not loc:
                    break
                cur = str(httpx.URL(str(cur)).join(loc))
            else:
                err = f'more than {max_hops} hops'
    except httpx.HTTPError as e:
        err = f'{type(e).__name__}'
    final = hops[-1]['url'] if hops else url
    cross = _hops_cross(url, final)
    return {'ok': not err and bool(hops), 'start': url, 'final': str(final),
            'code': code, 'hops': hops, 'cross': cross, 'error': err}


def http_hops_matrix(urls, *, method: str = 'GET', workers: int = 12,
                     timeout: float = 12.0) -> dict:
    """A batch of URLs — a redirect matrix and a summary of canonical behavior.

    Search: redirect matrix of a batch of urls, canonical behaviour summary of domains, where a hundred domains lead

    Args:
        urls: a list of addresses.
        method: GET/HEAD.
        workers: parallel walks.

    Returns:
        {'ok': bool, 'rows': [the same as `http_hops_trace`, in order],
         'summary': {'to_apex': n, 'to_www': n, 'same_form': n,
                     'cross_domain': n, 'dead': n}}
    """
    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(lambda u: http_hops_trace(u, method=method,
                                                      timeout=timeout), urls))
    s = {'to_apex': 0, 'to_www': 0, 'same_form': 0, 'cross_domain': 0,
         'dead': 0}
    for r in rows:
        if not r['ok'] or r['code'] >= 400:
            s['dead'] += 1
            continue
        if r['cross'] == 'domain':
            s['cross_domain'] += 1
        s[_hops_form(r['start'], r['final'])] += 1
    return {'ok': any(r['ok'] for r in rows), 'rows': rows, 'summary': s}


def _hops_form(start: str, final: str) -> str:
    """How the name's form changed: to apex, to www, or the same."""
    h0 = urlparse(start).hostname or ''
    h1 = urlparse(final).hostname or ''
    if h1.lower().startswith('www.') and not h0.lower().startswith('www.'):
        return 'to_www'
    if h0.lower().startswith('www.') and not h1.lower().startswith('www.'):
        return 'to_apex'
    return 'same_form'


def _hops_cross(start: str, final: str) -> str:
    """A cross-domain or a cross-scheme; '' if the form is the same."""
    h0 = (urlparse(start).hostname or '').lower().removeprefix('www.')
    h1 = (urlparse(final).hostname or '').lower().removeprefix('www.')
    s0 = (urlparse(start).scheme, urlparse(final).scheme)
    if h0 != h1:
        return 'domain'
    if s0[0] != s0[1]:
        return 'scheme'
    return ''


if __name__ == '__main__':
    import argparse

    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('urls', nargs='+')
    _P.add_argument('--method', default='GET')
    _C = _P.parse_args()
    _res = http_hops_matrix(_C.urls, method=_C.method)
    for _r in _res['rows']:
        _via = ' -> '.join(f"{h['url']} [{h['code']}]" for h in _r['hops'])
        print(_via + (f"  ERR={_r['error']}" if _r['error'] else ''))
    print('summary:', _res['summary'])
    raise SystemExit(0 if _res.get('ok') else 1)
