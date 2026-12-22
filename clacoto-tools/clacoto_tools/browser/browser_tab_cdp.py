"""CDP plumbing of a live Chrome tab: the endpoint, the tab list, locating, one CDP call.

Search: chrome devtools endpoint tab list, cdp websocket call plumbing, locate an open chrome tab
Documentation: browser_tab

A leaf of the browser package. `browser_tab` reads and opens tabs, `browser_tab_form` reads and
fills forms — both stand on these primitives and import this module; the CLI of `browser_tab`
pulls the form module late, in the `form`/`fill` branch only, and the seam is one-way. The
historical `browser_tab_list` / `browser_tab_find` addresses stay alive through the re-export
in `browser_tab`, so consumers do not change their imports.

Why bare CDP over one tab's websocket, not Playwright: `connect_over_cdp` polls **all** tabs,
and one hung tab freezes the connection whole (in detail — `browser_cdp_unstick`). Here the
connection goes to the one needed tab, the others are not touched at all.
"""
import json
import socket
import urllib.request

from clacoto_tools.adb_.adb_ws import adb_ws_recv, adb_ws_send

BROWSER_TAB_CDP = 'http://127.0.0.1:9223'
BROWSER_TAB_TIMEOUT = 20.0


def browser_tab_cdp_list(cdp: str = BROWSER_TAB_CDP) -> list:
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


def browser_tab_cdp_find(match: str, cdp: str = BROWSER_TAB_CDP) -> dict:
    """
    The tab whose address or title contains `match` (case-insensitive).

    Search: tab whose address or title contains match, find an open chrome tab, locate a tab by url or title

    Several fitting — the first in Chrome's list is taken, that is the **last
    active** one. None found — a `LookupError` with a list of what is open.
    """
    tabs = browser_tab_cdp_list(cdp)
    needle = match.lower()
    for tab in tabs:
        if needle in tab['url'].lower() or needle in tab['title'].lower():
            return tab
    raise LookupError(f'there is no tab with "{match}"; open: '
                      + '; '.join(t['url'][:80] for t in tabs))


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
