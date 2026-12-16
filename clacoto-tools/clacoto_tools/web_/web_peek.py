"""
The raw answer of a live page without a browser: status, headers, body, markers.

Search: raw answer of a live page without a browser, status headers body as served, what the server really sends

When the fact "what the server really serves" is needed, and not what Chrome drew:
whether the template arrived, in what shape the JSON goes out, under which header the
cookie stands, whether its piece is in the page. The headless-Chrome probes
(`web_probe`) are too heavy for this: they count geometry where a single `grep` over the
answer is what is needed.

The body comes back as is and, if it is JSON, parsed as well — because the panel doors
answer with JSON, and checking a field of the field is cheaper than hunting for it with a
substring. The markers are sought line by line and name the line number: "the template's
pieces are visible on such-and-such lines of the answer" — the same grep a person would do
by hand.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ onto the path itself

import httpx

from clacoto.http_.http_pool import http_pool_client


async def web_peek(url: str, method: str = 'GET', content: str = '',
                   headers: dict | None = None, timeout: float = 15,
                   follow_redirects: bool = False, proxy: str = '') -> dict:
    """One request without a browser — the whole answer as is.

    Search: load a page; http get without a browser; the server's raw answer;
    what the site really serves.

    Args:
        url: the address (full; a relative one — take a look into `uvicorn_panel_base`).
        method: GET/POST/PUT/DELETE.
        content: the body as is (the server will read a JSON string by the content-type).
        headers: the request's headers (your own Content-Type — in here).
        timeout: seconds.
        follow_redirects: walk the 30x to the final page. ⚠ The default —
            **do not walk**: this function's meaning is what the server really
            sent, and a swallowed redirect would hide both the code and the
            `Location` header, which are what gets checked most. It is turned on
            when the final page is needed, not the answer at this address: the
            shops' URL trees answer `301` to a nested path all over the place, and
            without the walk an empty body arrives while the section is alive.

        proxy: which exit to go through — `http://user:pass@host:port` or
            `host:port`. Empty — from the machine's address.

            ⚠⚠ Not a convenience: a request to someone else's site leaves our address
            there. A panel that walks for the catalog directly but sends orders through
            an exit **ties them together for the platform itself** — a measurement
            showed two different addresses for one job.

    Returns:
        {'status': the code, 'headers': the headers as a dict, 'length': bytes,
         'text': the body as text, 'json': the object if this is JSON, else None,
         'url': the final address — it differs from the requested one if they
         walked by redirects}
    """
    # ⚠ The exit is part of the transport's key: the pool has its own transport per
    # address, so a request through a proxy does not land in the direct connection and
    # the other way around (`http_pool.py`). There is no longer its own client under a
    # proxy here: it would close itself each time, and with it the connections.
    async with http_pool_client(timeout=timeout, follow_redirects=follow_redirects,
                                proxy=_proxy_url(proxy) if proxy else '') as c:
        r = await c.request(method, url, content=content or None,
                            headers=headers)
    try:
        parsed = r.json()
    except ValueError:
        parsed = None
    return {'status': r.status_code, 'headers': dict(r.headers),
            'length': len(r.content), 'text': r.text, 'json': parsed,
            'url': str(r.url)}


async def web_peek_markers(url: str, markers: list, **kw) -> dict:
    """Are the markers in the answer and on which line (in the spirit of grep, one call).

    Search: are the markers in the answer and where, grep the page answer in one call, find lines of the served body

    Args:
        url, kw: see `web_peek`.
        markers: the substrings we seek line by line in the answer's body.

    Returns:
        {marker: the line number or None}; the answer's status — under the 'status' key.
    """
    page = await web_peek(url, **kw)
    lines = (page['text'] or '').splitlines()
    found = {m: next((i + 1 for i, line in enumerate(lines) if m in line), None)
             for m in markers}
    return {'status': page['status'], **found}


# ── implementation details ──

def _proxy_url(proxy: str) -> str:
    """The exit's address in the shape httpx expects.

    ⚠ `ip:port` without a scheme comes in all over the place (that is how proxy
    registries store it), and httpx falls on such a string with "Unsupported URL
    protocol". We append `http://`; a string with a scheme and with a login we do not touch.
    """
    clean = str(proxy or '').strip()

    return clean if '://' in clean else f'http://{clean}'


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='The raw answer of a live page: status, body, markers.')
    ap.add_argument('url', help='the full address')
    ap.add_argument('--markers', default='', help='the substrings comma-separated')
    ap.add_argument('--method', default='GET', help='the request method')
    ap.add_argument('--body', default='', help='the body as is')
    ap.add_argument('--show', action='store_true', help='and the whole body too')
    ap.add_argument('--header', action='append', default=[], metavar='NAME=value',
                    help='a request header, repeatable (an API key, a Cookie, your own Content-Type)')
    ap.add_argument('--timeout', type=float, default=15, help='seconds per request')
    ns = ap.parse_args()
    head = dict(h.split('=', 1) for h in ns.header) or None
    try:
        if ns.markers:
            out = asyncio.run(web_peek_markers(
                ns.url, ns.markers.split(','), method=ns.method, content=ns.body,
                headers=head, timeout=ns.timeout))
        else:
            out = asyncio.run(web_peek(ns.url, ns.method, content=ns.body,
                                       headers=head, timeout=ns.timeout))
            if not ns.show:
                out['text'] = out['text'][:500] + ('…' if len(out['text']) > 500
                                                   else '')
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str)[:8000])
    except (httpx.HTTPError, ValueError) as err:
        raise SystemExit(f'error: {err}')
