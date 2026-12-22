"""Live Chrome over CDP: find tabs that don't answer and close them before they hang the client.

Search: close unresponsive chrome tabs over cdp, unstick a hung cdp client, find and kill dead tabs
Documentation: browser_tab

The symptom this module exists for: `playwright.connect_over_cdp` prints "ws connected" and
**silently hangs** — until its own timeout or until the script is killed. The cause was measured by experience: on
connect Playwright polls **every** tab (`Runtime.enable` and onward), and a tab
with looped JS (the Upwork form with a calendar, a `while(true)` in a handler) does not answer —
the client waits for it forever. One stuck tab out of ten is enough for the connection to
fail for everyone. `alert` dialogs and a killed client (SIGKILL) are **not** the cause: experience says
they don't block the connection.

The cure is closing the stuck tab from outside: `/json/close/<id>` works on the
browser side and doesn't depend on the renderer. Checking a tab is one `Runtime.evaluate`
question with its own timeout; any answer at all means "alive", silence means "stuck".

⚠ **Closing loses whatever the tab had unsaved**: a typed form, a draft. But a
stuck tab is unavailable anyway, and without closing the whole browser is unavailable. That is why
`browser_cdp_unresponsive` only looks, and a separate `browser_cdp_unstick` closes.

Prevention on the script side: short action timeouts
(`page.set_default_timeout(10000)`), an outer `timeout` with margin above the sum of timeouts, and
`browser.close()` in `finally`. A script that hangs and gets killed is precisely
the way to end up with a stuck tab.
"""
import json
import socket
import urllib.request

from clacoto_tools.adb_.adb_ws import adb_ws_open, adb_ws_recv, adb_ws_send

BROWSER_CDP_UNSTICK_TIMEOUT = 3.0


def browser_cdp_unresponsive(cdp: str, timeout: float = BROWSER_CDP_UNSTICK_TIMEOUT) -> list:
    """
    The tabs that did not answer `Runtime.evaluate` within `timeout` seconds.

    Search: find stuck chrome tabs; which tabs are not responding;
    connect to chrome over cdp and check the tabs; checking the connection to
    chrome over the debug port.

    Args:
        cdp: the debug port address, `http://127.0.0.1:9223`.
        timeout: how long to wait for each tab's answer.

    Returns:
        list: the stuck tabs `[{id, url}]`; empty — all are alive. Service targets (workers,
        iframes, the browser's own UI) are not checked: it is pages that hang the client.

    Raises:
        OSError: the debug port does not answer — Chrome was not started with it.
    """
    stuck = []
    for target in _pages(cdp):
        if not _alive(target['webSocketDebuggerUrl'], timeout):
            stuck.append({'id': target['id'], 'url': target.get('url', '')})
    return stuck


def browser_cdp_unstick(cdp: str, timeout: float = BROWSER_CDP_UNSTICK_TIMEOUT) -> list:
    """
    Close the tabs that don't answer — so `connect_over_cdp` won't hang.

    Search: close a stuck browser tab; close tabs that are not
    responding; connect to chrome over cdp and close the stuck ones; a script
    connecting to chrome over the debug port.

    Returns:
        list: what was closed, `[{id, url}]`. Anything unsaved in those tabs is lost.
    """
    stuck = browser_cdp_unresponsive(cdp, timeout)
    for target in stuck:
        urllib.request.urlopen(f"{cdp.rstrip('/')}/json/close/{target['id']}", timeout=5).read()
    return stuck


def _pages(cdp: str) -> list:
    with urllib.request.urlopen(f"{cdp.rstrip('/')}/json", timeout=5) as answer:
        targets = json.load(answer)
    return [t for t in targets if t.get('type') == 'page' and t.get('webSocketDebuggerUrl')]


def _alive(ws_url: str, timeout: float) -> bool:
    try:
        sock = adb_ws_open(ws_url, timeout=timeout)
    except OSError:
        return False
    try:
        adb_ws_send(sock, json.dumps({'id': 1, 'method': 'Runtime.evaluate',
                                      'params': {'expression': '1'}}))
        adb_ws_recv(sock)
        return True
    except (OSError, socket.timeout):
        return False
    finally:
        sock.close()
