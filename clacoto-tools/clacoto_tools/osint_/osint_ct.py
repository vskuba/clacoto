"""The CT census: which names were ever issued for domain roots.

Search: certificate transparency census, which names were ever issued for a domain, hidden subdomains from ct logs
Documentation: osint_traces

The CT log lies neither about resilience nor about silence: a name that ever
had a certificate is either a live name or an empty generator slot — there is no
cemetery. A `%.<root>` census over a root list is an index of every name ever
issued, cheaper and fuller than any private list. By hand it is the same loop
every time: crt.sh answers with an HTML error or an empty JSON, and when pushed
bans a root for a day — here a pause between roots, backoff on errors, and name
dedup (www, multi-SAN, wildcard garbage).

## What is here

* `osint_ct_names` — a batch of roots → unique names per root and all of them
  together; a root ban shows as an error, the rest stay untouched.

⚠ A CT name is not a "live site" but a fact "a certificate was once requested":
telling live from an empty slot needs an http probe (`osint_flavor`).
⚠ crt.sh counts uniqueness per certificate: one name in twenty certificates —
twenty rows; hence the dedup on output.
"""
import time

import httpx

CT_URL = 'https://crt.sh/'


def osint_ct_names(roots, *, workers_hint: float = 1.5, attempts: int = 4,
                   timeout: float = 30.0, retries_wait: float = 6.0,
                   keep_www: bool = False) -> dict:
    """A CT-name census over a batch of roots; a ban on one root does not break the batch.

    Search: ct name census over a batch of roots, all certificates ever issued for a domain, subdomains from transparency logs

    Args:
        roots: a string or a list of roots (`auebox.shop`, `trend-house.shop`).
        workers_hint: pause between roots, seconds (crt.sh dislikes speed).
        attempts: tries per root; exponential backoff between them.
        timeout: seconds per crt.sh request.
        retries_wait: the backoff base between tries, seconds.
        keep_www: False — `www.x` collapses into `x` (same site, other name).

    Returns:
        {'ok': bool, 'roots': {root: {'names': […], 'error': ''|'…'}},
         'names': [unique names over all roots, sorted]}
    """
    if isinstance(roots, str):
        roots = [roots]
    out, allnames = {}, set()
    for i, root in enumerate([r.strip().lower().lstrip('%.') for r in roots if r.strip()]):
        names, err = [], ''
        for n in range(attempts):
            if n:
                time.sleep(retries_wait * (2 ** (n - 1)))
            try:
                r = httpx.get(CT_URL, params={'q': f'%.{root}', 'output': 'json'},
                              timeout=timeout, follow_redirects=True)
                rows = r.json() if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                rows = []
            if isinstance(rows, list) and rows:
                for row in rows:
                    for nm in str(row.get('name_value', '')).split('\n'):
                        nm = nm.strip().lower().lstrip('.')
                        # wildcards are cut before the `*.` strip: otherwise `*.deep.root`,
                        # losing its star, enters the census as `deep.root`
                        if nm and '*' not in nm and nm.endswith(f'.{root}'):
                            names.append(nm)
                break
            err = 'crt.sh: empty, HTML error or a root ban'
        if not keep_www:
            names = sorted({n[4:] if n.startswith('www.') else n for n in names})
        else:
            names = sorted(set(names))
        out[root] = {'names': names, 'error': err if not names else ''}
        allnames.update(names)
        if i < len(roots) - 1:
            time.sleep(workers_hint)
    return {'ok': any(v['names'] for v in out.values()), 'roots': out,
            'names': sorted(allnames)}


if __name__ == '__main__':
    import argparse
    import sys
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('roots', nargs='*', help='roots or a file with a list (one per line)')
    _P.add_argument('--www', action='store_true', help='do not collapse www.')
    _a = _P.parse_args()
    src = []
    for r in _a.roots:
        try:
            src += [x.strip() for x in open(r) if x.strip() and not x.startswith('#')]
        except OSError:
            src.append(r)
    res = osint_ct_names(src, keep_www=_a.www)
    for root, v in res['roots'].items():
        for nm in v['names']:
            print(f'{root}\t{nm}')
        if v['error']:
            print(f'{root}\tERROR: {v["error"]}', file=sys.stderr)
    print(f'unique total: {len(res["names"])}', file=sys.stderr)
