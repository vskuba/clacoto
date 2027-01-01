"""
Running a web page with its head on: execute JS on a loaded page and read what came out —
state, storage, console; with a picture, not only a snapshot.

Search: execute js on a loaded page and read the result, state storage console of a live page, drive chrome headless with a script
Documentation: web_drive

`web_shot` draws a page but answers only "how does it look". It is fundamentally unfit for
the question "what does the handler do": you cannot feed a file input with a snapshot, a
`FileReader` will not finish reading on a snapshot, and `localStorage` after events from a
screenshot does not read. Here is the same headless Chrome, but with
`--remote-debugging-port` and CDP: the page lives, a `Runtime.evaluate` with
`awaitPromise` goes in, a value comes back, and `console.*` and the page's falls are
collected by events along the way.

Why CDP, and not the `--dump-dom` trick with an embedded script: a DOM dump fires the
timer on virtual time, and real asynchrony (`FileReader`, loading an image for
`naturalWidth`) does not fit into the budget — the callback never lands, the result is
empty, and half an hour goes to hunting a bug where there is none (checked on the QR
upload handler: a bare dump showed emptiness, CDP — a full report).

The page's directory is served by `web_shot_serve`, not `file://`: root links
(`/public/...`) do not live on `file://`, and the storage's local origin must match the
one under which the application will open the page.

The WebSocket transport — `adb_.adb_ws`: an RFC6455 frame without knowledge of Android;
writing a second one hand-in-hand with it is the sin `tool_rules` (§1) forbids.
"""
import argparse
import base64
import json
import os
import socket
import subprocess
import time

from clacoto_tools.adb_.adb_ws import adb_ws_open, adb_ws_send, adb_ws_recv
from clacoto_tools.web_.web_headless import web_headless_chrome
from clacoto_tools.web_.web_shot import web_shot_serve, web_shot_argv, web_shot_browser

# The ceiling of waiting for one CDP call's answer without its own await, seconds.
WEB_DRIVE_TIMEOUT = 15.0

# How many times and with what step to wait for the DevTools port after starting Chrome.
WEB_DRIVE_PORT_TRIES = 80
WEB_DRIVE_PORT_STEP = 0.25

# How long to wait for the requested page to become the tab's current document.
#
# ⚠ **Waiting is mandatory, and here is why.** Chrome opens a tab at `about:blank` and only
# then goes to the address. `/json/list` meanwhile already shows the **target** URL — the
# target is found, the socket opens, — but `Runtime.evaluate` lands in the `about:blank`
# context still. It has no base address, a relative `fetch('/auth/login')` falls with
# "Failed to parse URL", and `location.href` answers `about:blank`. On a local file this is
# invisible: serving from the same machine makes it in time within milliseconds, a live
# site with a redirect does not.
WEB_DRIVE_LOAD_SEC = 20.0
WEB_DRIVE_LOAD_STEP = 0.2

# The wrapper of the user's JS: the code is the body of an async function; the result is a
# return or a call done(value). The tokens are substituted by replace: JS holds both % and
# {}, string formatting here is unsafe.
_WEB_DRIVE_WRAPPER = """
new Promise((resolve) => {
  let settled = false;
  const done = v => { if (!settled) { settled = true; clearTimeout(timer); resolve(v); } };
  const timer = setTimeout(() => {
    if (!settled) { settled = true; resolve({__drv_error: 'done() was not called, no return within __WAIT__ ms'}); }
  }, __WAIT__);
  (async () => { __USER__ })().then(v => { if (v !== undefined) done(v); })
    .catch(e => done({__drv_error: String((e && e.stack) || e)}));
})
"""


def web_drive_eval(src, script, wait_ms=5000, storage=(), shot='',
                   size=(1080, 2400), chrome='') -> dict:
    """
    Execute JS on a loaded page of headless Chrome; return the value, the storage keys,
    and everything the page said into the console.

    Search: run js on the page and get the value, execute script in headless chrome, storage keys and console from the page, drive a page in the browser with clicks and keys and check the page state, click and type in headless chrome and read the result, check a static page in real chrome with a script, run a script against a static page in headless chrome, interact with a live page and check the state after the interaction, exercise a local html page in chrome with javascript

    Args:
        src: the path to a local HTML (its directory is served over HTTP by itself, as in
            a WebView) or an http(s) URL.
        script: JS — the body of an async function. The result: `return <value>` or a call
            `done(<value>)`; the value must serialize into JSON. You can feed a file input
            like this:
            `const dt = new DataTransfer(); dt.items.add(new File([blob], 'x.png', {type: 'image/png'})); input.files = dt.files; input.dispatchEvent(new Event('change', {bubbles: true}));`.
        wait_ms: the ceiling of waiting for done(); returning the value finishes earlier.
        storage: the `localStorage` keys to return after the run (a string or a list of
            names).
        shot: where to put the page's PNG after the run; empty — do not shoot.
        size: the viewport (width, height).
        chrome: the path to the browser binary; empty — the search is as in `web_shot`.

    Returns:
        {'value': the script's result, 'console': [{'level','text'}], a falling page also
        gets 'where' ('url:line') and 'chunk' (that line; a broken module has an empty
        stack, and the address with a piece is the only trace), 'storage': {key: string or
        None}, 'shot': the path or ''}.

    Raises:
        FileNotFoundError: the page does not exist, there is no browser in PATH.
        RuntimeError: Chrome did not bring up DevTools, the page was not found, or a
            DevTools call did not fit into its ceilings.
    """
    browser = chrome or web_shot_browser()
    is_url = src.startswith(('http://', 'https://'))
    if not is_url and not os.path.isfile(src):
        raise FileNotFoundError(f'the page was not found: {src}')

    if is_url:
        return _drive(browser, src, script, wait_ms, storage, shot, size)
    real = os.path.realpath(src)
    with web_shot_serve(os.path.dirname(real) or '.') as root:
        url = f"{root}/{os.path.basename(real)}"
        return _drive(browser, url, script, wait_ms, storage, shot, size)


def _drive(browser, url, script, wait_ms, storage, shot, size) -> dict:
    """One live run: Chrome with DevTools, evaluate, reading the state."""
    argv = web_shot_argv(browser, size) + [
        '--remote-debugging-port=0', url]
    with web_headless_chrome(argv, stderr=subprocess.DEVNULL) as chrome:
        port = _wait_port(chrome.profile)
        sock = adb_ws_open(_page_target(port, url))
        # A page which may run longer may also load longer: a busy machine answers late everywhere.
        patience = max(WEB_DRIVE_TIMEOUT, wait_ms / 1000 + 5)
        try:
            console: list = []
            _cdp(sock, 1, 'Runtime.enable', {}, console, timeout=patience)
            _cdp(sock, 2, 'Log.enable', {}, console, timeout=patience)
            _wait_document(sock, url, console, patience)
            js = _WEB_DRIVE_WRAPPER.replace('__USER__', script)
            js = js.replace('__WAIT__', str(int(wait_ms)))
            answer = _cdp(sock, 3, 'Runtime.evaluate',
                          {'expression': js, 'awaitPromise': True,
                           'returnByValue': True}, console,
                          timeout=wait_ms / 1000 + 5)
            details = answer.get('exceptionDetails')
            if details:
                raise RuntimeError('the JS wrapper threw an exception: '
                                   + (details.get('exception', {}).get('description')
                                      or details.get('text', '')))
            storage_map = {}
            for key in ([storage] if isinstance(storage, str) else list(storage)):
                got = _cdp(sock, 4, 'Runtime.evaluate',
                           {'expression': f'localStorage.getItem({json.dumps(key)})',
                            'returnByValue': True}, console, timeout=patience)
                storage_map[key] = got.get('result', {}).get('value')
            if shot:
                page = _cdp(sock, 5, 'Page.captureScreenshot', {'format': 'png'}, console, timeout=patience)
                with open(shot, 'wb') as fh:
                    fh.write(base64.b64decode(page['data']))
        finally:
            sock.close()
        return {'value': answer.get('result', {}).get('value'),
                'console': console, 'storage': storage_map, 'shot': shot}


def _wait_document(sock, url: str, console: list, timeout: float = WEB_DRIVE_TIMEOUT) -> None:
    """Waits until the requested page becomes the tab's current document.

    Chrome opens a tab at `about:blank`, and before the transition a script runs there:
    relative addresses do not resolve, `localStorage` belongs to a foreign origin, and a
    shot would come out white. We check the **document**, not the target list: `/json/list`
    shows the target URL before it has become the current one.

    If we did not wait it out — we do not fall: the page could really have stayed empty
    (the site answered 204, the file was not found). Let the script itself say so — its
    error will explain the reason better than a timeout from here.
    """
    deadline = time.monotonic() + WEB_DRIVE_LOAD_SEC
    while time.monotonic() < deadline:
        got = _cdp(sock, 90, 'Runtime.evaluate',
                   {'expression': 'location.href + "|" + document.readyState',
                    'returnByValue': True}, console, timeout=timeout)
        where, _, state = str(got.get('result', {}).get('value') or '').rpartition('|')
        # ⚠ We compare by the address's tail, not in full: the server is entitled to lead
        # away with a redirect (`/admin` → `/login?next=…`), and that is a legitimate load.
        if where and not where.startswith('about:') and state in ('interactive', 'complete'):
            return

        time.sleep(WEB_DRIVE_LOAD_STEP)


def _wait_port(profile: str) -> int:
    """The DevTools port from the `DevToolsActivePort` file in the Chrome profile."""
    path = os.path.join(profile, 'DevToolsActivePort')
    for _ in range(WEB_DRIVE_PORT_TRIES):
        try:
            with open(path, encoding='utf-8') as fh:
                return int(fh.readline().strip())
        except (FileNotFoundError, ValueError):
            time.sleep(WEB_DRIVE_PORT_STEP)
    raise RuntimeError('Chrome did not bring up the DevTools port — the profile is not '
                       'being written, something is wrong with the browser launch')


def _page_target(port: int, url: str) -> str:
    """The ws address of our URL's page; among extra about:blank ones we take it."""
    import urllib.request
    deadline = time.monotonic() + 20
    last_err = 'DevTools is silent'
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list', timeout=2) as r:
                pages = json.loads(r.read().decode('utf-8'))
            hits = [p for p in pages if p.get('webSocketDebuggerUrl')
                    and p.get('type') == 'page'
                    and url.split('://')[-1] in p.get('url', '')]
            if hits:
                return hits[0]['webSocketDebuggerUrl']
            last_err = f'the page {url!r} is not among the {len(pages)} targets'
        except OSError as err:
            last_err = str(err)
        time.sleep(0.25)
    raise RuntimeError(f'the DevTools target was not found: {last_err}')


def _cdp(sock, msg_id: int, method: str, params: dict, console: list,
         timeout: float = WEB_DRIVE_TIMEOUT) -> dict:
    """One CDP call; the events along the way are stacked into `console`.

    It differs from `adb_cdp`'s private `_cdp_call` in that it does not throw the event
    stream away: `Runtime.consoleAPICalled`, `Log.entryAdded` and the page's falls arrive
    between requests and we need them exactly from there.
    """
    adb_ws_send(sock, json.dumps({'id': msg_id, 'method': method, 'params': params}))
    deadline = time.monotonic() + timeout
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise RuntimeError(f'{method}: DevTools did not answer within {timeout:g} s')
        sock.settimeout(min(left, 0.25))
        try:
            answer = json.loads(adb_ws_recv(sock))
        except (TimeoutError, socket.timeout):
            continue
        if answer.get('id') == msg_id:
            if 'error' in answer:
                raise RuntimeError(f"{method}: {answer['error'].get('message', answer['error'])}")
            _drain(sock, console)
            return answer.get('result', {})
        _record(answer, console)


def _drain(sock, console: list) -> None:
    """Pick the events that have already arrived from the socket, and stop."""
    sock.settimeout(0.05)
    while True:
        try:
            _record(json.loads(adb_ws_recv(sock)), console)
        except (TimeoutError, socket.timeout):
            return


def _record(answer: dict, console: list) -> None:
    """A DevTools event → a console line; foreign ones — past.

    A page's fall and the log's errors also get a `where`/`chunk`: an unparsed module has
    an empty stack (the module never executed at all), and without url+line and a piece of
    the source the breakage is hunted blindly across the whole page.
    """
    method = answer.get('method', '')
    p = answer.get('params', {})
    if method == 'Runtime.consoleAPICalled':
        parts = [a.get('value', a.get('description', '')) for a in p.get('args', [])]
        console.append({'level': p.get('type', 'log'),
                        'text': ' '.join(str(x) for x in parts).strip()})
    elif method == 'Runtime.exceptionThrown':
        d = p.get('exceptionDetails', {})
        frames = (d.get('stackTrace') or {}).get('callFrames') or [{}]
        where, line = d.get('url') or frames[0].get('url', ''), \
            (d.get('lineNumber') if d.get('lineNumber') is not None
             else frames[0].get('lineNumber', 0)) or 0
        console.append({'level': 'page-error',
                        'text': (d.get('exception', {}).get('description')
                                 or d.get('text', '')),
                        'where': f'{where}:{line + 1}' if where else '',
                        'chunk': _snippet(where, line)})
    elif method == 'Log.entryAdded':
        e = p.get('entry', {})
        if e.get('level') in ('error', 'warning'):
            console.append({'level': e['level'], 'text': e.get('text', ''),
                            'where': (f"{e['url']}:{e.get('lineNumber', 0) + 1}"
                                    if e.get('url') else '')})


def _snippet(url: str, line: int) -> str:
    """The source line under the (0-based) number from CDP; the network did not reach — empty."""
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.read().decode('utf-8', 'replace').splitlines()[line].strip()
    except (OSError, ValueError, IndexError):
        return ''


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='A JS run of a web page in headless Chrome: the value, storage, '
                    'console (local HTML is served by itself).')
    ap.add_argument('src', help='a URL or a path to HTML')
    ap.add_argument('--js', default='', help='JS as a body: return ... or done(...)')
    ap.add_argument('--js-file', default='', help='the same, from a file')
    ap.add_argument('--wait', type=int, default=5000, help='the done() ceiling, ms')
    ap.add_argument('--storage', default='', help='localStorage keys, comma separated')
    ap.add_argument('--shot', default='', help='the page PNG after the run — where')
    ap.add_argument('--size', default='1080,2400', help='the viewport width,height')
    ap.add_argument('--json', action='store_true', help='answer with a single JSON')
    ns = ap.parse_args()
    script = ns.js or (open(ns.js_file, encoding='utf-8').read() if ns.js_file else '')
    if not script:
        raise SystemExit('either --js or --js-file is required')
    try:
        res = web_drive_eval(ns.src, script, wait_ms=ns.wait,
                             storage=[k for k in ns.storage.split(',') if k],
                             shot=ns.shot,
                             size=tuple(int(v) for v in ns.size.split(',')))
    except (RuntimeError, FileNotFoundError, ValueError) as err:
        raise SystemExit(f'error: {err}')
    if ns.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print('value:', json.dumps(res['value'], ensure_ascii=False))
        for k, v in res['storage'].items():
            print(f'{k}: {v}')
        for line in res['console']:
            print(f"[{line['level']}] {line['text']}"
                  + (f"\n    {line.get('where', '')}: {line.get('chunk', '')[:160]}"
                     if line.get('chunk') else ''))
