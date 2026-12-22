"""
A copy of the panel's page as a full-fledged origin: the body — from the proxy, everything else — to the panel.

Search: copy of the panel page as a full origin, body from the proxy everything else to the panel, browser page that behaves like the real one
Documentation: uvicorn_mirror

`uvicorn_page_capture` rewrites root links to the panel's address — fine for measuring the
geometry of saved HTML, but the page on the copy lives incompletely: its own `fetch`
(`${base}/api/...`) go off to a foreign temp origin and stall without the panel's cookies.
This module turns the copy into a real origin: the copied body is served by THE SAME path
under which the page lives on the panel, and everything else (`/static/...`, `/api/...`,
any method) is proxied to the panel by a logged-in client — the same cookie as
`uvicorn_panel_client` has.

Since then "look at the page with your own eyes" is one line:

    with uvicorn_mirror('/admin/photo/girls') as url:
        web_probe(url, ...)              # or web_shot_capture(url, out=...)

without `static` symlinks, sed-ing the pathname and tears about CORS: the page's requests
are same-origin by construction, and `{{ base }}` and relative links inside the copy keep
pointing where they pointed.

Rakes that keep this from being `web_shot_serve` + hope:
* the panel answers with its page only to someone logged in: a request without a cookie
  would see a login wall instead of data — which is why the proxy carries the panel's
  cookie instead of inventing a login;
* it proxies ALL methods: a page does more than read — uploading materials goes by a POST,
  and a page without that lies. ⚠⚠ Together with the body goes the `content-type`: without
  it the panel receives bytes with no type, does not undertake to parse JSON and answers
  **422 to a perfectly working handler**. This breaks only for writing requests — a read
  carries no type — which is why the copy looks perfectly working at that;
* the copy's body lives in memory and is taken fresh at each entry into the context
  manager: a copy from /tmp that outlived a template edit lies unnoticed.
"""
import argparse
import json
import asyncio
import concurrent.futures
import contextlib
import http.server
import socketserver
import threading

import httpx


def uvicorn_mirror(page: str, base: str = '', user: str = '',
                   password: str = '') -> contextlib.AbstractContextManager:
    """The panel's page as a full-fledged origin; a contextmanager yielding the copy's URL.

    Search: serve the panel page as its own origin, mirrored page url for browser tests, full copy of a panel page

    The page's body is taken fresh and served by its own path; `/static/`, `/api/` and
    everything else is proxied to the panel by a logged-in client.

    Args:
        page: the page's path on the panel ('/admin/photo/girls').
        base: the panel's address; empty — `uvicorn_panel_base()`.
        user, password: whom to log in as; empty — `ADMIN_USERNAME`/`ADMIN_PASSWORD` from `.env`.

    Yields:
        str: "http://127.0.0.1:<port><page>" — this URL is shoved into `web_probe`,
        `web_shot_capture` and `web_drive_eval` as an ordinary page.

    ⚠ Credentials as an argument, not only from `.env`: `ADMIN_USERNAME` is the identity of
    the **bootstrap administrator** (`panel_/panel_user.py` creates it when the table is
    empty), and it must not be substituted with the automation's service account. For one
    who comes here as their own person, that argument is what is needed.
    """
    return _mirror(page, base, user, password)


async def _body_and_origin(page: str, base: str, user: str = '',
                           password: str = '') -> tuple[str, str, httpx.Cookies]:
    """A fresh copy of the page and the panel's address with the login cookie — in one go."""
    from clacoto_tools.uvicorn_.uvicorn_panel import uvicorn_panel_client
    client = await uvicorn_panel_client(base=base, user=user, password=password)
    origin = str(client.base_url).rstrip('/')
    body = (await client.request('GET', page)).text
    cookies = client.cookies
    await client.aclose()
    return body, origin, cookies


def _run_sync(coro):
    """Await a coroutine from synchronous code — and when a loop is already spinning.

    ⚠ A bare `asyncio.run` here dies with "cannot be called from a running event loop":
    the copy is called not only from a script but from async code too — a cron job, a
    panel handler. The loop is foreign, and you cannot nest into it; which is why with a
    living loop the coroutine goes off to a separate thread with its own loop. Without
    this, the caller would have to wrap `uvicorn_mirror` in `to_thread` themselves, and it
    is a contextmanager — wrapping it that way does not work at all.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


@contextlib.contextmanager
def _mirror(page: str, base: str, user: str = '', password: str = ''):
    body, origin, cookies = _run_sync(_body_and_origin(page, base, user, password))
    api = httpx.Client(base_url=origin, cookies=cookies, timeout=15,
                      follow_redirects=True)

    class Handler(http.server.BaseHTTPRequestHandler):
        """The copy's path — the copied body; any other request — to the panel as is."""

        def _handle(self):
            if self.path.split('?')[0] == page.split('?')[0]:
                code, data = 200, body.encode()
                kind = 'text/html; charset=utf-8'
            else:
                try:
                    n = int(self.headers.get('content-length', 0) or 0)
                    # ⚠⚠ `content-type` is obliged to reach the panel. Without it the body
                    # leaves as bytes with no type, FastAPI does not undertake to parse it
                    # and answers 422 — to a perfectly working handler. This broke silently
                    # and only for writing requests: a read (GET) carries no type, and the
                    # copy looked working.
                    kind = self.headers.get('content-type')
                    res = api.request(self.command, self.path,
                                      content=self.rfile.read(n) if n else None,
                                      headers={'content-type': kind} if kind else None)
                except Exception as err:        # the panel is dead — an honest 502
                    # ⚠ The reason's text (the second argument) goes into the status line,
                    # and that is encoded in latin-1 strictly: Cyrillic there raises
                    # UnicodeEncodeError in the handler thread, and the client catches a
                    # connection break instead of a 502. The explanation goes into
                    # `explain`: the answer's body is encoded UTF-8.
                    self.send_error(502, explain=f'the panel is unavailable: {type(err).__name__}')
                    return
                code, data = res.status_code, res.content
                kind = res.headers.get('content-type', 'application/json')
            self.send_response(code)
            self.send_header('content-type', kind)
            self.send_header('content-length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_DELETE = _handle

        def log_message(self, *a):              # noise in the project's log is not needed
            pass

    srv = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
    srv.daemon_threads = True
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        # ⚠⚠ The address is yielded WITH the query. The copy's body is requested from the
        # panel together with it (`_body_and_origin`), but the browser used to get a path
        # without it — and a page reading its own address (`?workflow_id=5`, `?tab=errors`)
        # opened not the one asked for. There is no error in this at all: the copy is
        # alive, it just shows the default state.
        #
        # ⚠ It can be yielded safely: the copy's path is compared trimmed
        # (`_handle` above), so the query does not affect the "body or panel" choice.
        yield f'http://127.0.0.1:{srv.server_address[1]}{page}'
    finally:
        srv.shutdown()
        srv.server_close()
        api.close()


def _script(body: str, settle: int) -> str:
    """The JS body to run: a hold before it and a sentinel-return after.

    ⚠ Without a `return` inside, the `web_drive` wrapper waits for its own ceiling
    silently: the code is executed, but the promise is not closed — an extra wait_ms on
    every blind run. A body that does not promise a value gets `return 1` added, and the
    run finishes right upon execution.
    """
    head = (f'await new Promise(r => setTimeout(r, {int(settle)}));\n'
            if settle > 0 else '')
    tail = '' if ('return' in body or 'done(' in body) else '\nreturn 1;'
    return head + (body or 'return 1;') + tail


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description="A copy of the panel's page with a proxied /api: a URL for "
                    'web_probe/web_shot/web_drive, as if you were on the panel itself.')
    ap.add_argument('page', help='the page path on the panel, e.g. /admin/photo/girls')
    ap.add_argument('--probe', default='', help='an async probe body with a return; '
                    'empty — print the copy URL and wait for Enter')
    ap.add_argument('--base', default='', help="the panel's address; empty — by itself")
    # ⚠ The script starts on the load event, and the panel's JS finishes drawing the
    # content after its own fetch: without a hold `querySelectorAll` returns emptiness, a
    # click on [2] throws a TypeError — and instead of an action you get the `web_drive`
    # wrapper's timeout. `--settle` gives the page a fraction of a second to finish.
    ap.add_argument('--settle', type=int, default=1000,
                    help='ms the page finishes talking before the script; 0 — right away')
    # ⚠⚠ Otherwise the page's frame after login cannot be taken with one command:
    # `web_shot` at the panel's address will get a login wall, and a Python script hides
    # the work itself — by its command you cannot see whether a frame was taken or not.
    # Both a human and the layout gate (`claude_hook_gate_design_review_live`) need a
    # command in which this is written out.
    ap.add_argument('--shot', default='', help='take the page frame into a file')
    ap.add_argument('--size', default='1700x900', help='the frame viewport, WxH')
    # ⚠ The page opens on the tab from `localStorage`, and a fresh Chrome's one is empty:
    # the frame comes from the default tab, not the one you edited. This JS runs before
    # the shot — with it you switch.
    ap.add_argument('--js', default='', help='an async function body before the frame')
    ns = ap.parse_args()
    with uvicorn_mirror(ns.page, ns.base) as url:
        if ns.shot:
            from clacoto_tools.web_.web_drive import web_drive_eval

            width, _, height = ns.size.partition('x')
            got = web_drive_eval(url, _script(ns.js, ns.settle), shot=ns.shot,
                                 size=(int(width), int(height or 900)),
                                 wait_ms=15000)
            bad = [one for one in got.get('console') or []
                   if one['level'] == 'error']
            print(ns.shot)
            # ⚠⚠ The `--js` answer is printed too: its `return` — those are the numbers
            # from the DOM, for which the probe was written at all. Without this you have
            # to take the frame twice — once for the picture, once for the numbers.
            if got.get('value') is not None:
                print(json.dumps(got['value'], ensure_ascii=False))
            # ⚠ The page's errors print next to the frame: the frame shows what the human
            # saw, and the console — what broke silently along with it.
            for one in bad:
                print('console:', one['text'][:160])
        elif ns.probe:
            from clacoto_tools.web_.web_drive import web_drive_eval
            print(json.dumps(web_drive_eval(url, _script(ns.probe, ns.settle),
                                            wait_ms=10000)['value'],
                             ensure_ascii=False))
        else:
            print(url)
            input('Enter — close ')
