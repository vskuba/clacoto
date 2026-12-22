"""
The panel's live page — in full, for measurements and comparing what is served.

Search: panel live page in full for measurements, complete html of a served page, page that the trimming log hides
Documentation: uvicorn_mirror

`uvicorn_panel` goes to the panel under credentials but prints the answer trimmed by the
log: a 30+ KB page barely reaches part of the way out of the console, and a probe with an
incomplete body "under-writes" itself. Hence two functions:

* `uvicorn_page_capture` — the full HTML of a live page into a file; root links
  (`href="/..."`, `src="/..."`, `url(/...)`) rewritten to the panel's address, otherwise a
  local run (`web_probe`, `web_shot`) loses its assets and dead markup lies about
  geometry; a probe is put into the output as into its own page;
* `uvicorn_page_serves` — "did the edit reach what is served": a marker is looked for in
  what the panel serves (a page or a static), the answer — a line number and the line
  itself; instead of a grep over a saved copy.

Rakes that keep this from being one `client.get`:
* a local run's root links resolve to the wrong place: the saved HTML is served from its
  own directory, and `/static/...` goes off to the temp root — which is why addresses are
  rewritten to the panel's address;
* the answer is printed with trimming — nobody looks at full HTML in stdout, they put it
  into a file (that is what capture does).
"""
import argparse
import asyncio
import os
import re
import tempfile

from clacoto_tools.uvicorn_.uvicorn_panel import uvicorn_panel_client

# ⚠ A `//host/path` link is not root but another host (the protocol is taken from the
# page): `(?!/)` does not let origin be substituted in front of it — otherwise the resource
# goes off to the panel and is missing.
_ATTR_LINK = re.compile(r'\b(href|src|action)="(/(?!/)[^"]*)"')
_URL_LINK = re.compile(r'url\((["\']?)/(?!["\']|/)')


async def uvicorn_page_capture(path, out='', method='GET', body=None,
                               base='') -> str:
    """The full HTML of a live page — into a file; root links rewritten to the panel.

    Search: full html of a live page into a file, capture a panel page with links rewritten, save the served page for geometry checks

    Args:
        path: the page's/resource's path on the panel ('/admin/photo/search').
        out: where to put the file; empty — a temp directory, the name — path's own.
        method, body: the request (body — dict → JSON).
        base: the panel's address; empty — `uvicorn_panel_base()`.

    Returns:
        the path to the file — you can shove it into `web_probe`/`web_shot` as a page.
    """
    client = await uvicorn_panel_client(base=base)
    try:
        resp = await client.request(method, path,
                                    json=body if isinstance(body, (dict, list))
                                    else None)
        resp.raise_for_status()
        origin = str(client.base_url).rstrip('/')
    finally:
        await client.aclose()
    html = _ATTR_LINK.sub(lambda m: f'{m.group(1)}="{origin}{m.group(2)}"',
                         resp.text)
    html = _URL_LINK.sub(lambda m: f'url({m.group(1)}{origin}/', html)
    if not out:
        name = os.path.basename(path.rstrip('/')).split('?')[0] or 'index'
        out = os.path.join(tempfile.mkdtemp(prefix='uvicorn_page_'),
                           f'{name}.html')
    with open(out, 'w', encoding='utf-8') as fh:
        fh.write(html)
    return out


async def uvicorn_page_serves(marker, path='/', base='') -> dict:
    """Whether the edit reached what is served: the marker is looked for in the panel's answer by path.

    Search: did the edit reach what is served, marker looked for in the panel answer, does the served page contain the change

    Args:
        marker: what we look for (a class, a template line — whatever was edited).
        path: the page or static on the panel where the edit is obliged to be visible.
        base: the panel's address; empty — by itself.

    Returns:
        {'found': bool, 'path': ..., 'line': a line number or None,
         'text': the served line with the marker (a slice, not the whole answer)}.
    """
    client = await uvicorn_panel_client(base=base)
    try:
        resp = await client.request('GET', path)
        resp.raise_for_status()
        text = resp.text
    finally:
        await client.aclose()
    for no, line in enumerate(text.splitlines(), 1):
        if marker in line:
            return {'found': True, 'path': path, 'line': no,
                    'text': line.strip()[:160]}
    return {'found': False, 'path': path, 'line': None, 'text': ''}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description="The panel's live page: capture — the full HTML into a file for "
                    'a probe; serves — whether the marker reached what is served.')
    ap.add_argument('mode', choices=['capture', 'serves'])
    ap.add_argument('arg', help='capture: the page path; serves: a marker')
    ap.add_argument('--path', default='', help='serves: where to look for the marker')
    ap.add_argument('--out', default='', help='capture: where to put the file')
    ap.add_argument('--base', default='', help="the panel's address; empty — by itself")
    ns = ap.parse_args()

    async def _go():
        if ns.mode == 'capture':
            print('file:', await uvicorn_page_capture(ns.arg, ns.out,
                                                      base=ns.base))
        else:
            print(await uvicorn_page_serves(ns.arg, ns.path, base=ns.base))
    try:
        asyncio.run(_go())
    except (RuntimeError, ValueError) as err:
        raise SystemExit(f'error: {err}')
