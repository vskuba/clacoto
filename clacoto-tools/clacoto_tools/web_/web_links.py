"""Live links: not a single fact without an open link — and a check that it is open.

Search: check every external link is alive, dead links in the recon docs, batch link health
Documentation: web_links

Every fact in the recon docs carries a link, but links die silently: an article is taken
down, a registry changes its address, an archive loses a snapshot. After the tenth pass
"all live" already means nothing — the links are remembered, not checked. Here is the
recheck: all external links of `.md` and `.html` files are visited with a batch of GETs,
in parallel, with an honest UA: the same one that walks into wikipedia (a browser UA it
rebuffs, it trusts a contact one).

## What is here

* `web_links_check` — a census of links over the files: the status, live/dead, and a
  separate stack "confirm by hand".

⚠ 401/403/429 and all of 5xx are not death: wikis and registries vet the caller, crt.sh is
overloaded; they go into `ask`, a person decides the liveliness (or another UA).
⚠ A link behind a login will not open with anything — the same `ask` stack, that is not a bug
of the check.
"""
import argparse
import html
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

WEB_LINKS_URL = re.compile(r'https?://[^\s<>"\'\\)`…]+')
WEB_LINKS_TRIM = '.,;:!?'
# A real host: there is a dot between `://` and the first `/` — cut off "https://www"
# from a phrase fragment and bare internal names.
WEB_LINKS_HOST = re.compile(r'https?://[^/]*\.', re.I)
# An honest UA with a contact: funds and registries ask to walk like this; they count a
# browser UA as a bot and give 403 — the check would report live links as dead.
WEB_LINKS_UA = 'research-script/1.0 (contact: intel@example.com)'


def web_links_check(paths: list, *, workers: int = 8,
                     timeout: float = 20.0) -> dict:
    """Every external link in the files — a live status; in a batch and in parallel.

    Search: check links in files in parallel, live status of every external link, which links died in the document

    Args:
        paths: `.md`/`.html` files (directories are not walked — pass a list).
        workers: simultaneous requests.
        timeout: seconds per request (redirects included).

    Returns:
        {'ok': there are no dead ones, 'checked': how many unique links,
         'rows': [{'url', 'status', 'kind': ok|ask|dead, 'note', 'where'}],
         'dead': […], 'ask': […]} — `where` is the first three file:line addresses.

    ⚠ One link is checked once, wherever it occurs; `where` — all the places, up to three.
    """
    seen: dict[str, list] = {}
    for p in paths:
        try:
            text = open(p, encoding='utf-8').read()
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for m in WEB_LINKS_URL.finditer(line):
                # in an HTML map's href the `&` lives as `&amp;` — we take the entities off,
                # else the request would ride off with junk in the query.
                url = html.unescape(m.group()).rstrip(WEB_LINKS_TRIM)
                # `)` is not in the class (in prose it is more often the phrase's end), but
                # the Wikipedia headline lives in parentheses: "Ariete_(azienda)" — we return
                # the bracket if its pair is open inside the match.
                if url.count('(') > url.count(')'):
                    url += ')'
                # "https://www" from a phrase fragment is not an address: a real host
                # always has a dot.
                if WEB_LINKS_HOST.search(url):
                    seen.setdefault(url, []).append(f'{p}:{n}')
    urls = sorted(seen)
    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(lambda u: _web_links_get(u, timeout), urls))
    for r in rows:
        r['where'] = ','.join(seen[r['url']][:3])
    return {'ok': not any(r['kind'] == 'dead' for r in rows),
            'checked': len(rows), 'rows': rows,
            'dead': [r for r in rows if r['kind'] == 'dead'],
            'ask': [r for r in rows if r['kind'] == 'ask']}


def _web_links_get(url: str, timeout: float, retries: int = 4) -> dict:
    """One link: a GET to the final answer; a connect error we repeat.

    The web archive and many storefronts cut simultaneous connections from one address: a
    ConnectError in a parallel run is more often throttling than death (a web.archive.org
    snapshot answers both in 2 s and with a refusal in a row). Before the "dead" verdict we
    give `retries` passes with a growing pause. An HTTP code (404) is not cured by repeating
    — it is real.
    """
    for n in range(retries):
        if n:
            time.sleep(min(1.5 * 2 ** (n - 1), 8.0))
        try:
            r = httpx.get(url, headers={'User-Agent': WEB_LINKS_UA},
                          follow_redirects=True, timeout=timeout)
            status = r.status_code
            note = '' if status < 400 or status in (401, 403, 405, 429) \
                else f'HTTP {status}'
            break
        except httpx.TimeoutException as e:
            status, note = 0, type(e).__name__
        except httpx.HTTPError as e:
            status, note = 0, type(e).__name__
    # 4xx (except "I won't let you in") — the page is certainly gone: that is death. 5xx —
    # the server exists but is glitching now (crt.sh, storefronts under load): not a verdict.
    kind = ('dead' if status == 0 else
            'ok' if status < 400 else
            'ask' if status in (401, 403, 405, 429) or status >= 500 else 'dead')
    return {'url': url, 'status': status, 'kind': kind, 'note': note}


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('files', nargs='+')
    _P.add_argument('--workers', type=int, default=8)
    _a = _P.parse_args()
    _res = web_links_check(_a.files, workers=_a.workers)
    for _r in _res['rows']:
        if _r['kind'] != 'ok':
            print(f"{_r['kind']:<4} {_r['status'] or '-':<4} {_r['url']} "
                  f"[{_r['note']}] in {_r['where']}")
    print(f"checked: {_res['checked']}, dead: {len(_res['dead'])}, "
          f"confirm by hand: {len(_res['ask'])}")
    raise SystemExit(0 if _res['ok'] else 1)
