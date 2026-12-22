"""
Handler response keys against the keys the JS reads: dead fields and unfetched ones.

Search: response keys the page reads, dead fields and unfetched keys, router answer versus js expectations
Documentation: page_contract

Between the router and the page lives a contract of string keys: the server puts
something into `result`, the page reads something from `result`. Divergence rots
silently: a field stays in the response and nobody reads it (a dead contract), or
the JS reads a key that is not in the response (a quiet `undefined` in the markup).
A third case — the key moved and only one side of the edit was noticed.

The tool compares literals: which keys the router puts into response dicts and
which keys its JS reads. The check is over text, not types: this is about the
literals both layers are written with.
"""
import argparse
import re
from pathlib import Path

# a dict key: `'key':` or `['key'] =` — both put a value into the response.
_PAGE_CONTRACT_EMIT = re.compile(r'''['"]([\wа-яёА-ЯЁ]+)['"]\s*(?::|\]\s*=)''')
# access in JS: r['key'], got["key"] — what the page actually reads.
_PAGE_CONTRACT_READ = re.compile(r'''\[\s*['"]([\wа-яёА-ЯЁ]+)['"]\s*\]''')


def page_contract(router, js) -> dict:
    """What the router returns and what its JS reads: dead fields and unfetched keys.

    Search: compare router response keys with the js, which fields the page never reads, which keys the page awaits but the router omits

    Args:
        router: the router file (or list) — keys are put into response dicts.
        js: the page file (or list) — reads `r['...']`.

    Returns:
        {'only_server': {key: [file:line]}, 'only_js': {...}, 'both': N}:
        `only_server` — returned and read by nobody (a dead contract, fix or
        delete), `only_js` — read but absent from the response (either the key
        moved, or the JS is looking at a different router).
    """
    emitted, read, both = _page_contract_sides(router, js)
    return {'only_server': {k: v for k, v in emitted.items() if k not in both},
            'only_js': {k: v for k, v in read.items() if k not in both},
            'both': len(both)}


def _page_contract_sides(router, js):
    def keys(pattern, sources):
        out = {}
        files = sources if isinstance(sources, (list, tuple)) else [sources]
        for f in files:
            for number, line in enumerate(Path(f).read_text(encoding='utf-8')
                                          .splitlines(), 1):
                for key in pattern.findall(line):
                    out.setdefault(key, []).append(f'{Path(f).name}:{number}')
        return out

    emitted = keys(_PAGE_CONTRACT_EMIT, router if isinstance(router, (list, tuple))
                  else [router])
    read = keys(_PAGE_CONTRACT_READ, js if isinstance(js, (list, tuple)) else [js])
    both = {k for k in emitted} & {k for k in read}
    return emitted, read, both


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Handler response keys against the JS keys: dead fields, '
                    'unfetched keys.')
    ap.add_argument('--router', nargs='+', required=True, help='router files')
    ap.add_argument('--js', nargs='+', required=True, help='page files')
    ap.add_argument('--both', action='store_true', help='show matches too')
    ns = ap.parse_args()
    emitted, read, both = _page_contract_sides(ns.router, ns.js)
    if ns.both:
        for key in sorted(both):
            print(f'  {key!r} — matched: {", ".join(emitted[key][:3])} '
                  f'<> {", ".join(read[key][:3])}')
    r = page_contract(ns.router, ns.js)
    for name, title in (('only_server', 'returned and never read (dead contract)'),
                        ('only_js', 'read but never returned')):
        for key, where in sorted(r[name].items()):
            print(f'  {key!r} — {title}: {", ".join(where[:3])}')
    gap = len(r['only_server']) + len(r['only_js'])
    print(f'keys matched: {r["both"]}' + (f', diverged: {gap}'))
    raise SystemExit(min(gap, 125))   # the return code lives in a byte, see file_check
