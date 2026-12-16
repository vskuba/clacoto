"""A fingerprint of someone else's site: which engine, which version, where the entry points are, what leaks.

Search: fingerprint someone else site, which engine and version runs it, entry points and leaks of a site

`web_peek` hands over the raw answer, `web_peek_markers` looks for ready-made substrings.
Here is the next question: **what this resembles**. A cookie name, a route path, a theme's
trace tell about the engine and version more than any honest header; and the "marker→engine"
map is the same for OpenCart as for WordPress — knowing it once is cheaper than gathering
it bit by bit by hand twice.

## What is here

* `web_fingerprint` — a set of probes (the main page, /admin/, path hints) and a map of
  markers → stack, version, entry points, signs of leaks; all with proof.

⚠ A version by markers is a **likeness**, not a fact: the map gets mended as new rakes
arrive, and is mended here, not in the project where it was first gathered.
"""
import asyncio

import httpx

# what to look for in the body/cookies → which stack it belongs to
FP_MARKERS = {
    'OCSESSID': ('OpenCart', 'OpenCart session cookie'),
    'catalog/view/theme': ('OpenCart', 'OpenCart theme path'),
    'index.php?route=': ('OpenCart', 'OpenCart core route'),
    'wp-content': ('WordPress', 'WP plugins/theme path'),
    'wp-json': ('WordPress', 'WP REST root'),
    'JSESSIONID': ('Java', 'servlet session cookie'),
    'laravel': ('Laravel', 'laravel trace'),
    'X-Powered-By': ('stack', 'engine header'),
}

# the OpenCart version: there is a /system/storage/ (2.3+/3) or there is not (2.0–2.2)
FP_VERSION_TELL = ('/system/storage/',)


async def web_fingerprint(url: str, probes=('/', '/admin/', '/robots.txt'),
                          timeout: float = 12) -> dict:
    """Take a site's fingerprint: engine and version, entry points, signs of leaks.

    Search: fingerprint a website engine and version, what cms does this site run, site tech recon in one call

    Args:
        url: the site's base (no trailing slash).
        probes: relative probe paths; by each we cross-check the status and the markers.
        timeout: seconds per request.

    Returns:
        {'engine': a name or '?', 'version': a version likeness or '',
         'entries': {path: code}, 'stack': [label…], 'leaks': [path…],
         'evidence': [{'probe','marker','why'}] — where the verdict came from}
    """
    url = url.rstrip('/')
    async with httpx.AsyncClient(follow_redirects=False, timeout=timeout) as c:
        answers = await asyncio.gather(
            *(c.get(url + p, headers={'User-Agent': 'Mozilla/5.0'}) for p in probes),
            return_exceptions=True)
    evidence, entries, stack, leaks = [], {}, [], []
    for path, a in zip(probes, answers):
        if isinstance(a, Exception):
            entries[path] = f'failure: {type(a).__name__}'
            continue
        head = {k.lower(): v for k, v in a.headers.items()}
        body = a.text if len(a.text) < 400_000 else ''
        blob = body + ' '.join(f'{k}={v}' for k, v in head.items())
        entries[path] = a.status_code
        for mk, (engine, why) in FP_MARKERS.items():
            if mk.lower() in blob.lower():
                evidence.append({'probe': path, 'marker': mk, 'why': why})
                if engine not in stack and engine != 'stack':
                    stack.append(engine)
    engine = stack[0] if stack else '?'
    version = ''
    if 'OpenCart' in stack:
        hit = next((e for e in evidence if e['marker'] == 'index.php?route='), None)
        version = '2.x–3.x'
        storage = any(e['probe'] in FP_VERSION_TELL and e['marker']
                      for e in evidence)
        version = '2.3+/3' if storage else '2.0–2.2 (storage not visible)'
    for path, code in entries.items():
        if code not in (200, 301, 302) and not isinstance(code, str):
            continue
    leaks = [p for p, c in entries.items() if c == 200 and p != '/']
    return {'engine': engine, 'version': version, 'entries': entries,
            'stack': stack, 'leaks': leaks, 'evidence': evidence}
