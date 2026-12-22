"""
Container browser from the shell: the same HTTP-API, but without asyncio and without fastapi.

Search: container browser from the shell without asyncio, http api from synchronous code, drive the browser over http
Documentation: browser_control

Adjacent to `browser_upstream`: the addresses, the token, and the answer-code pass-through are shared
constants of that module, the difference is only in transport. `browser_upstream` is
the panel's asynchronous entry point, where httpx and HTTPException are at hand; this one is for
one-off runs from the shell and suites, where pulling in fastapi for a single POST
is unreasonable, and `asyncio.run` for a single request is noise.

The call order is ordinary: `browser_http_open` (a session, optionally with its own
proxy) → `browser_http_goto` → `browser_http_wait` until the page says so with the
sign we are looking for → `browser_http_read` in full. `browser_http_wait` is
not a guess-the-pause: a page with JS rendering (TikTok, image search) arrives
empty, and its answer appears seconds later; waiting for a sign longer than the goto
timeout is pointless — it is the same page, just not finished drawing.

Gotcha: sessions live on the container, not here. A session you started — kill it
(`browser_http_close`), otherwise the container piles up dangling tabs; there is nothing to
ask foreign sessions, ask your own name.
"""

import base64
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from clacoto_tools.config_.config_ import config_get

# The same keys as `browser_upstream` has — not an import of its constants: that module
# pulls in httpx and fastapi, which must not be here. The value's source is one
# (`.env`), a divergence is possible only if someone introduces a third key.
BROWSER_HTTP_URL = config_get('BROWSER_URL', 'http://browser:8000')
BROWSER_HTTP_TOKEN = config_get('BROWSER_API_TOKEN', '')

BROWSER_HTTP_TIMEOUT = 60.0

# The address a session was started on: `goto`/`read`/`close` must go there too,
# where `open` went — otherwise an address override is forgotten after the first step.
BROWSER_HTTP_BASES: dict = {}


def browser_http_call(method: str, path: str, payload: dict | None = None,
                      timeout: float = BROWSER_HTTP_TIMEOUT,
                      base: str = BROWSER_HTTP_URL) -> dict:
    """One request to the container; the body is a dict, a foreign answer code — an exception.

    Search: one request to the browser container, call the container api, http call with dict body

    A code >= 400 arrives as `BrowserHttpError` with the container's `detail`: "no such
    session" must stay "no such session", not silently return an
    empty dict.
    """
    req = urllib.request.Request(base + path,
                                 data=json.dumps(payload).encode() if payload is not None else None,
                                 headers={'Content-Type': 'application/json',
                                          **({'X-Browser-Token': BROWSER_HTTP_TOKEN} if BROWSER_HTTP_TOKEN else {})},
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read() or b'{}').get('detail', '')
        except (ValueError, UnicodeDecodeError):
            detail = ''
        raise BrowserHttpError(e.code, detail or e.reason) from None
    except urllib.error.URLError as e:
        raise BrowserHttpError(0, f'browser container unreachable: {e.reason}') from None

    return json.loads(body) if body else {}


class BrowserHttpError(RuntimeError):
    """The container answered with an error code (code=0 — couldn't reach it)."""

    def __init__(self, code: int, detail: str):
        super().__init__(f'[{code}] {detail}')
        self.code = code
        self.detail = detail


def browser_http_open(name: str = 'cli', proxy: str = '', base: str = '') -> str:
    """Start a session and return its id; `proxy` is `http://host:port` or `socks5://…`.

    Search: start a session and return its id, open a browser session with proxy, create a session over http

    `base` — the container's address when `.env` was not found (from under docker you see
    `http://browser:8000`, from the host — a forwarded port).
    """
    payload = {'name': name} | ({'proxy': proxy} if proxy else {})
    url = base or BROWSER_HTTP_URL
    sid = browser_http_call('POST', '/browser/session', payload, base=url)['session']['session_id']
    BROWSER_HTTP_BASES[sid] = url

    return sid


def browser_http_close(sid: str) -> None:
    """Kill a session; don't count a missing one as an error — it may have expired on its own.

    Search: kill a session tolerating a missing one, close a browser session, end the session over http
    """
    try:
        browser_http_call('DELETE', f'/browser/session/{sid}', base=_base(sid))
    except BrowserHttpError as e:
        if e.code != 404:
            raise
    finally:
        BROWSER_HTTP_BASES.pop(sid, None)


def browser_http_goto(sid: str, url: str, wait_until: str = 'load',
                      timeout_ms: int = 60000) -> dict:
    """Open a page by URL in the HTTP service's browser; `wait_until` — `domcontentloaded` for slow ones.

    Search: open a page by url in the container, navigate over http, goto a url in the browser

    For pages with heavy JS `load` may never come (counters,
    analytics hold the connection) — then `domcontentloaded` and a sign in `wait`.
    """
    return browser_http_call('POST', f'/browser/session/{sid}/goto',
                             {'url': url, 'wait_until': wait_until, 'timeout_ms': timeout_ms},
                             timeout=timeout_ms / 1000 + 30, base=_base(sid))


def browser_http_read(sid: str, selector: str = '') -> dict:
    """Read the page: `text`, `links` (`[{href, text}]`), `url`.

    Search: read page text links and url, read the page over http, page text and links
    """
    payload = {'selector': selector} if selector else {}
    return browser_http_call('POST', f'/browser/session/{sid}/read', payload, base=_base(sid))


def browser_http_wait(sid: str, contains: str, tries: int = 10,
                      delay: float = 2.0) -> dict:
    """Read until `contains` appears in the text; exhausted — the last snapshot.

    Search: read until text appears, wait for content over http, poll the page for a substring

    Returns like `browser_http_read`; no sign — the same dict, it's just that
    `contains` is absent from its `text`: the checker decides whether the page is empty
    or just hasn't finished drawing.
    """
    page = {}
    for _ in range(tries):
        page = browser_http_read(sid)
        if contains in (page.get('text') or ''):
            return page
        time.sleep(delay)

    return page


def browser_http_capture(sid: str, out: str) -> str:
    """A window frame into a file (the base64 from the container lands on disk as is).

    Search: window frame into a file, screenshot over http to disk, capture the page to a file
    """
    shot = browser_http_call('POST', f'/browser/session/{sid}/capture', {},
                            timeout=90, base=_base(sid))
    Path(out).write_bytes(base64.b64decode(shot['image'].split(',', 1)[-1]))
    return out


def _base(sid: str) -> str:
    return BROWSER_HTTP_BASES.get(sid, BROWSER_HTTP_URL)
