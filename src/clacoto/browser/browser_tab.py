"""An already open tab of live Chrome: find by address, read the text, take a frame — without touching it.

Search: already open tab of live chrome, find by address read text take a frame, work with an existing chrome tab

The case the module exists for: a person **logged in themselves** to a site (bank, Payoneer, mail —
where login with a password, SMS and secret questions is not trusted to an agent) in Chrome
started with `--remote-debugging-port`, and asks "have a look". The other tools
of the layer open the page anew (`page.goto`): for such a site that is an extra navigation,
sometimes — a repeated login check, and the form a person filled in disappears.
Here — only reading what is already on screen.

Why bare CDP over one tab's websocket, not Playwright: `connect_over_cdp`
polls **all** tabs, and one hung tab freezes the connection whole (in detail —
`browser_cdp_unstick`). Here the connection goes to the one needed tab, the others are
not touched at all.

The text — by the same parsing as `browser_read_page` (`BROWSER_READ_JS`): the visible, with
structure, without hidden templates.

Besides reading, the tab can live its own life: `browser_tab_open` opens an address,
reads up to stable text and closes the tab (the same "opened — read
— closed" loop that used to be written anew for every site); `browser_tab_chrome` brings up
Chrome itself so that it survives the end of the agent's session (the login is not lost); forms are
in `browser_tab_form` (read `form`, fill `fill`): one tab at a time, without
Playwright and without pressing "Submit".

```bash
PYTHONPATH=.clacoto/core python -m browser_.browser_tab list
PYTHONPATH=.clacoto/core python -m browser_.browser_tab read payoneer --shot /tmp/p.png
PYTHONPATH=.clacoto/core python -m browser_.browser_tab chrome
PYTHONPATH=.clacoto/core python -m browser_.browser_tab form upwork
PYTHONPATH=.clacoto/core python -m browser_.browser_tab fill upwork "Hourly rate=25"
PYTHONPATH=.clacoto/core python -m browser_.browser_tab open https://www.upwork.com
```

⚠ Reading does not change the tab; `fill` changes fields but presses no buttons. ⚠ The text
of such pages is personal data: do not send it to memory or external services.
"""
import argparse
import base64
import glob
import json
import os
import socket
import subprocess
import time
import urllib.request
from urllib.parse import quote, urlsplit

from clacoto.adb_.adb_ws import adb_ws_open, adb_ws_recv, adb_ws_send
from clacoto.browser.browser_read import (BROWSER_READ_JS, BROWSER_READ_LINK_LIMIT,
                                   BROWSER_READ_LINK_TEXT_LIMIT, BROWSER_READ_TEXT_LIMIT,
                                   browser_read_squeeze)
from clacoto.config_.config_local import config_local_get

BROWSER_TAB_CDP = 'http://127.0.0.1:9223'
BROWSER_TAB_TIMEOUT = 20.0

# The profile where the person keeps live logins; starting without it is a clean Chrome
# without cookies, and the whole point of the module is lost. A machine names its own
# profile through the `BROWSER_TAB_CHROME_PROFILE` variable (real env or the project
# file `.clacoto/.env`); without it the machine's own profile is the home directory named
# `.*-chrome` (the most recently used), else `~/.chrome`.
BROWSER_TAB_CHROME_PROFILE = os.environ.get('BROWSER_TAB_CHROME_PROFILE', '')
BROWSER_TAB_CHROME_DIR = '~/.chrome'
BROWSER_TAB_CHROME_BIN = 'google-chrome'
BROWSER_TAB_CHROME_WAIT = 20.0    # seconds we wait for Chrome to bring up DevTools
BROWSER_TAB_OPEN_TIMEOUT = 30.0   # seconds for document.readyState == 'complete'
BROWSER_TAB_STABLE = 1.5          # characters the text does not grow — the page finished loading

# Load state in one call: address, readiness, and how many characters are visible — by them
# one sees that the SPA finished drawing without reading the whole page every time.
BROWSER_TAB_PROGRESS_JS = r"""
([selector]) => {
  const el = document.querySelector(selector) || document.body;
  return {ready: document.readyState, href: location.href, title: document.title,
          chars: el ? String(el.innerText || '').length : 0};
}
"""


def browser_tab_list(cdp: str = BROWSER_TAB_CDP) -> list:
    """
    The open tabs of live Chrome: `[{id, url, title}]`.

    Search: which tabs are open in chrome; the browser's tab list over cdp;
    find an open tab by address.
    """
    with urllib.request.urlopen(f"{cdp.rstrip('/')}/json", timeout=5) as answer:
        targets = json.load(answer)
    return [{'id': t['id'], 'url': t.get('url', ''), 'title': t.get('title', ''),
             'ws': t.get('webSocketDebuggerUrl', '')}
            for t in targets if t.get('type') == 'page']


def browser_tab_find(match: str, cdp: str = BROWSER_TAB_CDP) -> dict:
    """
    The tab whose address or title contains `match` (case-insensitive).

    Search: tab whose address or title contains match, find an open chrome tab, locate a tab by url or title

    Several fitting — the first in Chrome's list is taken, that is the **last
    active** one. None found — a `LookupError` with a list of what is open.
    """
    tabs = browser_tab_list(cdp)
    needle = match.lower()
    for tab in tabs:
        if needle in tab['url'].lower() or needle in tab['title'].lower():
            return tab
    raise LookupError(f'there is no tab with "{match}"; open: '
                      + '; '.join(t['url'][:80] for t in tabs))


def browser_tab_read(match: str, cdp: str = BROWSER_TAB_CDP, selector: str = 'body',
                     shot: str = '', full: bool = True,
                     limit: int = BROWSER_READ_TEXT_LIMIT) -> dict:
    """
    Read an already open tab: the visible text with structure and, if wished, a frame.

    Search: read an open chrome tab; look at the page where
    a person is already logged in; the current tab's text without navigating; a screenshot of an open
    tab via cdp; look at chrome, I logged in.

    Args:
        match: a piece of the tab's address or title (`payoneer`, `mail.google`).
        cdp: the address of Chrome's debug port.
        selector: the reading root (`main` — without menus and footer).
        shot: a PNG path for the frame; empty — no frame.
        full: a frame of the whole page, not only the visible part.
        limit: a cap on the text's characters.

    Returns:
        dict: `url`, `title`, `text`, `chars`, `truncated`, `shot`.
    """
    tab = browser_tab_find(match, cdp)
    sock = adb_ws_open(tab['ws'], timeout=BROWSER_TAB_TIMEOUT)
    try:
        value = _call(sock, 1, 'Runtime.evaluate', {
            'expression': _read_expr(selector, limit),
            'returnByValue': True})
        result = (value.get('result') or {}).get('value') or {}
        if shot:
            params = {'format': 'png'}
            if full:
                params['captureBeyondViewport'] = True
                size = _call(sock, 2, 'Page.getLayoutMetrics', {})
                content = size.get('cssContentSize') or size.get('contentSize') or {}
                if content.get('width') and content.get('height'):
                    params['clip'] = {'x': 0, 'y': 0, 'width': content['width'],
                                      'height': content['height'], 'scale': 1}
            data = _call(sock, 3, 'Page.captureScreenshot', params).get('data', '')
            with open(shot, 'wb') as fh:
                fh.write(base64.b64decode(data))
    finally:
        sock.close()

    text = browser_read_squeeze(str(result.get('text') or ''))[:limit]
    return {'url': tab['url'], 'title': tab['title'], 'text': text, 'chars': len(text),
            'truncated': bool(result.get('truncated')) or len(text) >= limit, 'shot': shot}


def browser_tab_open(url: str, cdp: str = BROWSER_TAB_CDP, read: bool = True,
                     close: bool = True, wait: float = 8.0,
                     selector: str = 'body') -> dict:
    """
    Open an address in a temporary tab, wait for loading, read, and close the tab.

    Search: open a link and read the page without touching your own tabs; open
    close a chrome tab over cdp; quick page text without playwright; open a url
    wait until it finishes drawing and return the text.

    The "opened — waited — read — closed" loop instead of `page.goto`: your own tabs and
    logins are not touched at all. We wait on two layers: `document.readyState == 'complete'`, and
    inside it — until the visible text stops growing (an SPA keeps drawing after
    readyState too); it stopped growing for `BROWSER_TAB_STABLE` seconds — enough.

    Args:
        url: the page's address.
        cdp: the address of Chrome's debug port.
        read: read the page (`False` — just open, say to warm up a login).
        close: close the tab after reading; `False` — leave it open.
        wait: at most how many seconds we wait for content to finish drawing after readyState.
        selector: the reading root.

    Returns:
        dict: the same as `browser_tab_read`, plus the tab's `id`.
    """
    target = _http_json('PUT', f"{cdp.rstrip('/')}/json/new?{quote(url, safe='')}")
    page = {'id': target.get('id', ''), 'url': target.get('url', '') or url,
            'title': target.get('title', ''), 'text': '', 'chars': 0,
            'truncated': False, 'shot': ''}
    try:
        sock = adb_ws_open(target['webSocketDebuggerUrl'], timeout=BROWSER_TAB_TIMEOUT)
        try:
            cid = 0
            deadline = time.monotonic() + BROWSER_TAB_OPEN_TIMEOUT
            prog = {}
            while time.monotonic() < deadline:
                cid += 1
                prog = _js_eval(sock, cid, BROWSER_TAB_PROGRESS_JS, [selector])
                if prog.get('ready') == 'complete':
                    break
                time.sleep(0.3)
            # Content: we wait until the character counter freezes; "zero characters" we do not count
            # as freezing — the page's empty text may still be on its way.
            stop, last, steady = time.monotonic() + max(wait, 0.0), -1, time.monotonic()
            while time.monotonic() < stop:
                time.sleep(0.3)
                cid += 1
                prog = _js_eval(sock, cid, BROWSER_TAB_PROGRESS_JS, [selector])
                chars = int(prog.get('chars') or 0)
                if chars != last:
                    last, steady = chars, time.monotonic()
                elif chars > 0 and time.monotonic() - steady >= BROWSER_TAB_STABLE:
                    break
            if read:
                cid += 1
                value = _call(sock, cid, 'Runtime.evaluate', {
                    'expression': _read_expr(selector, BROWSER_READ_TEXT_LIMIT),
                    'returnByValue': True})
                result = (value.get('result') or {}).get('value') or {}
                text = browser_read_squeeze(str(result.get('text') or ''))[:BROWSER_READ_TEXT_LIMIT]
                page['text'] = text
                page['chars'] = len(text)
                page['truncated'] = bool(result.get('truncated')) or len(text) >= BROWSER_READ_TEXT_LIMIT
        finally:
            sock.close()
    finally:
        if close and page['id']:
            _http_json('PUT', f"{cdp.rstrip('/')}/json/close/{page['id']}", quiet=True)

    page['url'] = prog.get('href') or page['url']
    page['title'] = prog.get('title') or page['title']
    return page


def browser_tab_open_many(urls: list, cdp: str = BROWSER_TAB_CDP, read: bool = True,
                          close: bool = True, wait: float = 8.0,
                          selector: str = 'body') -> list:
    """
    Open and read several addresses in a row, one tab at a time.

    Search: open a list of links and read each one; walk a batch of urls in turn
    without playwright.

    Sequentially, no parallelism: Chrome on one machine takes a page
    slowly, and ten tabs also get in each other's way loading.
    """
    return [browser_tab_open(url, cdp, read, close, wait, selector) for url in urls]


def browser_tab_chrome_profile() -> str:
    """The chrome profile: the variable (env or `.clacoto/.env`) → the home `.*-chrome` → `~/.chrome`.

    Search: chrome profile from env or home, which chrome profile to use, resolve the chrome profile path
    """
    named = BROWSER_TAB_CHROME_PROFILE or config_local_get('BROWSER_TAB_CHROME_PROFILE')
    if named:
        return os.path.expanduser(named)
    hits = [p for p in glob.glob(f'{os.path.expanduser("~")}/.*-chrome') if os.path.isdir(p)]
    return max(hits, key=os.path.getmtime) if hits else os.path.expanduser(BROWSER_TAB_CHROME_DIR)


def browser_tab_chrome(cdp: str = BROWSER_TAB_CDP, profile: str = "",
                       url: str = '') -> dict:
    """
    Live Chrome with a debug port: if not up — raise it detached, so it survives
    the end of the agent's session.

    Search: bring up chrome with a profile and a debug port; start google-chrome so it
    does not die with the agent's session; chrome with remote-debugging-port and a profile;
    restart chrome without losing logins.

    The profile is the same one where the person keeps logins (`BROWSER_TAB_CHROME_PROFILE`), so
    cookies and sessions persist between runs. `start_new_session=True` — the process
    leaves the launching group: the end of the session (or terminal) does not kill it, and logins
    are not lost. If Chrome already answers on `cdp` — we launch nothing.

    Args:
        cdp: the debug port's address; the port from it goes into Chrome's arguments.
        profile: the user-data-dir, `~` is expanded; empty — `browser_tab_chrome_profile()`.
        url: the first tab's address; empty — an ordinary new tab.

    Returns:
        dict: `started` (whether we launched), `browser` (version string), `ws`, on launch — `pid`.
    """
    version = _chrome_version(cdp)
    if version:
        return {'started': False, **version}
    profile = os.path.expanduser(profile) if profile else browser_tab_chrome_profile()

    port = urlsplit(cdp).port or 9223
    argv = [BROWSER_TAB_CHROME_BIN, f'--user-data-dir={profile}',
            f'--remote-debugging-port={port}', '--no-first-run'] + ([url] if url else [])
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)

    version, deadline = {}, time.monotonic() + BROWSER_TAB_CHROME_WAIT
    while not version and time.monotonic() < deadline:
        time.sleep(0.5)
        version = _chrome_version(cdp)
    if not version:
        version = {'browser': '', 'ws': '',
                   'error': f'chrome came up (pid {proc.pid}), but DevTools does not answer'}
    return {'started': True, 'pid': proc.pid, 'argv': argv, **version}


def _call(sock: socket.socket, call_id: int, method: str, params: dict) -> dict:
    """One CDP call: we wait for the answer with our own `id`, events on the way are skipped."""
    adb_ws_send(sock, json.dumps({'id': call_id, 'method': method, 'params': params}))
    while True:
        message = json.loads(adb_ws_recv(sock))
        if message.get('id') != call_id:
            continue
        if 'error' in message:
            raise RuntimeError(f"{method}: {message['error'].get('message')}")
        return message.get('result') or {}


def _read_expr(selector: str, limit: int) -> str:
    """The page-reading expression — shared by `browser_tab_read` and `browser_tab_open`."""
    return (f'({BROWSER_READ_JS})('
            f'{json.dumps([selector or "body", int(limit), False, BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT])})')


def _js_eval(sock: socket.socket, call_id: int, js: str, args: list) -> dict:
    """Call a JS function in the page and return its value whole."""
    value = _call(sock, call_id, 'Runtime.evaluate', {
        'expression': f'({js})({json.dumps(args)})', 'returnByValue': True})
    return (value.get('result') or {}).get('value') or {}


def _http_json(method: str, url: str, quiet: bool = False):
    """One HTTP request to DevTools (list, new, close) and parsed JSON.

    `quiet` — the failure does not matter: closing a tab must not drop an already ready answer.
    """
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=10) as answer:
            return json.load(answer)
    except Exception:
        if quiet:
            return {}
        raise


def _chrome_version(cdp: str) -> dict:
    """Chrome's version from the debug port; empty — nobody is on the port."""
    try:
        with urllib.request.urlopen(f"{cdp.rstrip('/')}/json/version", timeout=2) as answer:
            data = json.load(answer)
        return {'browser': data.get('Browser', ''),
                'ws': data.get('webSocketDebuggerUrl', '')}
    except Exception:
        return {}


def _main() -> int:
    parser = argparse.ArgumentParser(description='Open tab of live Chrome: list, reading, forms.')
    parser.add_argument('--cdp', default=BROWSER_TAB_CDP)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list', help='the open tabs')
    read = sub.add_parser('read', help='the text (and frame) of a tab by a piece of address')
    read.add_argument('match')
    read.add_argument('--selector', default='body')
    read.add_argument('--shot', default='')
    read.add_argument('--viewport', action='store_true', help='frame of the visible part only')
    form = sub.add_parser('form', help='form fields of the tab: labels, values, radio groups')
    form.add_argument('match')
    form.add_argument('--root', default='body')
    fill = sub.add_parser('fill', help='fill the fields; never presses "Submit"')
    fill.add_argument('match')
    fill.add_argument('pairs', nargs='*', help='"label=value"')
    fill.add_argument('--json', dest='values_json', default='', help='JSON values for complex fields')
    open_ = sub.add_parser('open', help='open an address, read it, close the tab')
    open_.add_argument('urls', nargs='+')
    open_.add_argument('--keep', action='store_true', help='do not close the tab')
    open_.add_argument('--wait', type=float, default=8.0)
    open_.add_argument('--selector', default='body')
    chrome = sub.add_parser('chrome', help='raise Chrome with the profile, if not up')
    chrome.add_argument('--url', default='')
    args = parser.parse_args()

    if args.cmd == 'list':
        for tab in browser_tab_list(args.cdp):
            print(f"{tab['id'][:8]}  {tab['url'][:100]}  | {tab['title'][:60]}")
        return 0

    if args.cmd == 'chrome':
        state = browser_tab_chrome(args.cdp, url=args.url)
        if state['started']:
            print(f"chrome launched: pid {state.get('pid')} {state.get('browser', '')}")
        else:
            print(f"chrome already alive: {state.get('browser', '')}")
        return 0 if not state.get('error') else 1

    if args.cmd == 'open':
        for page in browser_tab_open_many(args.urls, args.cdp, close=not args.keep,
                                          wait=args.wait, selector=args.selector):
            print(f"URL {page['url']}\nTITLE {page['title']}\n")
            print(page['text'])
            print(f"\ntab {page['id'][:8]} " + ('left open' if args.keep else 'closed') + '\n')
        return 0

    if args.cmd == 'form':
        from clacoto.browser.browser_tab_form import browser_tab_form
        report = browser_tab_form(args.match, args.cdp, args.root)
        return _print_form(report)

    if args.cmd == 'fill':
        from clacoto.browser.browser_tab_form import browser_tab_fill
        values = _fill_values(args.pairs, args.values_json)
        results = browser_tab_fill(args.match, values, args.cdp)
        for res in results:
            mark = 'OK  ' if res['ok'] else 'FAIL'
            line = f"{mark} {res.get('key')}: wanted \"{res['wanted']}\", got \"{res['got']}\" ({res['method']})"
            print(line + (f" — {res['error']}" if res.get('error') else ''))
            if res.get('candidates'):
                print('      fields on the page: ' + '; '.join(res['candidates']))
        return 0 if all(r['ok'] for r in results) else 1

    page = browser_tab_read(args.match, args.cdp, args.selector, args.shot, not args.viewport)
    print(f"URL {page['url']}\nTITLE {page['title']}\n")
    print(page['text'])
    if page['shot']:
        print(f"\nframe: {page['shot']}")
    return 0


def _fill_values(pairs: list, values_json: str) -> dict:
    """The "label=value" pairs from the command line plus `--json` for complex values."""
    values = {p.split('=', 1)[0]: p.split('=', 1)[1] for p in pairs if '=' in p}
    if values_json:
        values.update(json.loads(values_json))
    if not values:
        raise SystemExit('name the fields: fill <tab> "Label=value" or --json \'{"Field": "..."}\'')
    return values


def _print_form(report: dict) -> int:
    """The form's table for the terminal: fields, radio groups, buttons, and money fields."""
    print(f"URL {report['url']}\nTITLE {report['title']}\n")
    print('FIELDS')
    for fld in report['fields']:
        kind = fld['type'] + (' combo' if fld.get('combo') else '')
        if kind == 'radio-group':
            marks = '  '.join(f"({'•' if c['checked'] else ' '}) {c['label']}"
                              for c in fld.get('choices', []))
            print(f"{fld['index']:>3}  {kind:<14} {fld['label']}: {marks}")
            continue
        value = fld.get('value') if not isinstance(fld.get('value'), bool) else ('yes' if fld['value'] else 'no')
        if fld['type'] in ('checkbox', 'radio'):
            value = '[x]' if fld.get('checked') else '[ ]'   # a checkbox's value is "on", the sense is in checked
        extra = ' (required)' if fld.get('required') else ''
        options = '  options: ' + ', '.join(o['text'] for o in fld['options'][:12]) if fld.get('options') else ''
        error = f"  ⚠ {fld['error']}" if fld.get('error') else ''
        print(f"{fld['index']:>3}  {kind:<14} {fld['label']:<38} = {value}{extra}{options}{error}")
    print('\nBUTTONS: ' + ' · '.join(b['text'] for b in report['buttons'][:30]))
    if report['money_fields']:
        print('\n⚠ MONEY FIELDS (check them before submitting!):')
        for fld in report['money_fields']:
            print(f"   {fld['label']} = {fld['value']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
