"""
DevTools inside WebView: read and move the content of the application page.

Search: devtools inside an android webview, drive the app page over cdp, inspect webview content on the phone
Documentation: adb_cdp

The third channel to the device when the other two are not enough. `uiautomator` sees
WebView as one node — the page text and buttons are not in it; vision
(`adb_screen_describe`) can describe such a screen but can neither compute nor
tap, and the second time gives a different answer. CDP gives an exact DOM, `eval` with
a returned value and navigation — reproducible, without a model.

Conditions: the application build must be debuggable (a debug APK or
`setWebContentsDebuggingEnabled`) — otherwise the `webview_devtools_remote_<pid>`
socket does not come up. Asset pages open with the `https://localhost/<page>` scheme:
on `file://` the scheme handler does not react, and WebView
blocks `chrome://` transitions.

The transport is `adb_ws` (WebSocket on stdlib), the protocol — bare CDP calls without
the DevTools package scaffolding: of the whole protocol these users need exactly
`Runtime.evaluate` and `Page.navigate`. The forward lives until the application restarts,
so `adb_cdp_connect` rehangs it on the fresh pid every time: a dangling
forward on the old pid is the typical trap after an APK reinstall.
"""
import argparse
import base64
import json
import re
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from clacoto_tools.adb_.adb_ import adb_run, adb_run_bytes, adb_screen_size
from clacoto_tools.adb_.adb_app import adb_app_start, adb_app_stop, adb_app_wait
from clacoto_tools.adb_.adb_ui import adb_ui_nodes
from clacoto_tools.adb_.adb_ws import adb_ws_open, adb_ws_recv, adb_ws_send

# The port the DevTools unix socket hangs on. The adb rule: the local port —
# ours, the remote — the address of the application socket; a conflict with another tool —
# is cured by another port, not another socket.
ADB_CDP_PORT = 9222

# Waiting for the answer to one CDP call, seconds. eval on an open page —
# fractions of a second; seconds means the page hung or the wrong socket was taken.
ADB_CDP_TIMEOUT = 10.0

# Waiting for the navigation to finish, seconds. An asset page loads instantly;
# more — the network inside the page itself drags the load, that is no longer our case.
ADB_CDP_NAV_TIMEOUT = 15.0

# The pause between address polls while waiting for the navigation, seconds.
ADB_CDP_POLL = 0.4

# The default wait for a JS condition, seconds, and the poll step. The page
# reports its state (animation, render, load) in fractions of a second;
# a fixed sleep in scripts either waits too much or does not wait enough —
# hence a poll with a condition instead of pauses.
ADB_CDP_WAIT_TIMEOUT = 10.0
ADB_CDP_WAIT_POLL = 0.3

# The pause after the page loads before the shot, seconds: the address is already right,
# but the fonts and background images are still being drawn for a moment.
ADB_CDP_SETTLE = 0.7

# Waiting for a live DevTools after a restart, seconds, and the poll step. The socket
# comes alive with the new pid, and the first /json/list on a young process often
# refuses the connection — hence the connect retries instead of a single long
# wait. The step in a second: the socket either is or is not, more often is needless.
ADB_CDP_RESTART_TIMEOUT = 30.0
ADB_CDP_RESTART_POLL = 1.0


def adb_cdp_connect(package: str, serial: str = '', port: int = ADB_CDP_PORT) -> dict:
    """
    Connect the DevTools of a running application: pid → forward → page list.

    Search: connect devtools of a running app, forward to the webview page list, attach cdp to the app

    Args:
        package: the package of the application with the WebView (a debuggable build).
        serial: the device; empty — the only connected one.
        port: the local port the DevTools socket hangs on.

    Returns:
        {'pid': ..., 'port': ..., 'pages': [{'title','url','ws'}]}.

    Raises:
        RuntimeError: the application is not running, the WebView debugging is not on
            or the DevTools socket does not answer.
    """
    out = adb_run('shell', 'pidof', package, serial=serial).strip()
    if not out:
        raise RuntimeError(f'the application {package} is not running (pidof empty) — adb_app_start first')
    pid = int(out.split()[0])
    adb_run('forward', f'tcp:{port}', f'localabstract:webview_devtools_remote_{pid}', serial=serial)
    try:
        pages = adb_cdp_pages(port)
    except RuntimeError as err:
        raise RuntimeError(
            f'DevTools {package} (pid {pid}) does not answer: the WebView debugging exists only '
            f'in a debuggable build; {err}') from err
    return {'pid': pid, 'port': port, 'pages': pages}


def adb_cdp_restart(package: str, serial: str = '', activity: str = '',
                    port: int = ADB_CDP_PORT,
                    timeout: float = ADB_CDP_RESTART_TIMEOUT) -> dict:
    """
    Restart the application and wait for a live DevTools — the whole ritual at once.

    Search: restart the app and wait for live devtools, relaunch until cdp is up, the restart ritual

    Needed after an APK reinstall or `pm clear`: the WebView HTTP cache `install -r`
    does not reset (the old webp survives the update, and the tone measurements compare
    the wrong bytes), and `pm clear` kills the application and raises the socket with a new
    pid. A single `adb_cdp_connect` at this moment usually refuses —
    the process is young, and «DevTools does not answer» on the first try means nothing.
    Hence: stop → start → wait for the foreground → connect with retries until the
    socket answers; the forward is rehung on every try (a dangling forward
    on the old pid is the typical trap).

    Args:
        package: the package of the application.
        serial: the device; empty — the only connected one.
        activity: the activity to start; empty — the system default.
        port: the local DevTools port.
        timeout: how many seconds after the start to wait for the socket answer.

    Returns:
        Like `adb_cdp_connect`: {'pid', 'port', 'pages'} of an already live process.

    Raises:
        RuntimeError: the application did not come up or the DevTools did not answer within
            `timeout`. TimeoutError: the foreground was not waited for (`adb_app_wait`).
    """
    adb_app_stop(package, serial=serial)
    adb_app_start(package, serial=serial, activity=activity)
    adb_app_wait(package, serial=serial)
    deadline = time.monotonic() + timeout
    while True:
        try:
            return adb_cdp_connect(package, serial=serial, port=port)
        except RuntimeError as err:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f'DevTools {package} did not answer within {timeout} s after the restart: '
                    f'{err} — check the debuggable build; if a pm clear just happened, '
                    f'the pages come up slower than usual') from err
            time.sleep(ADB_CDP_RESTART_POLL)


def adb_cdp_pages(port: int = ADB_CDP_PORT) -> list[dict]:
    """
    The pages (`type == 'page'`) of the current DevTools list.

    Search: list devtools pages of the app, which webview pages are open, cdp page targets

    Args:
        port: the local port connected by `adb_cdp_connect`.

    Returns:
        A list of {'title': title, 'url': address, 'ws': the target debug address}.

    Raises:
        RuntimeError: the DevTools on the port does not answer (not connected or the application is dead).
    """
    targets = _http_json(port, '/json')
    return [{'title': t.get('title', ''), 'url': t.get('url', ''),
             'ws': t.get('webSocketDebuggerUrl', '')}
            for t in targets if t.get('type') == 'page']


def adb_cdp_eval(expr: str, port: int = ADB_CDP_PORT, url_part: str = '',
                 timeout: float = ADB_CDP_TIMEOUT):
    """
    Compute JS in the page and return the value.

    Search: run javascript in the webview page, evaluate js in the app page, compute a value in the page

    Args:
        expr: the expression; the result must serialize to JSON — that is what
            `returnByValue` lives on (DOM objects cannot be returned this way, only data).
        port: the local port connected by `adb_cdp_connect`.
        url_part: the address part of the target page; empty — the first page.
        timeout: seconds to wait for the answer.

    Returns:
        The value serialized by the page (dict, list, str, number...).

    Raises:
        RuntimeError: the page with such an address was not found or the JS threw an exception.
        TimeoutError: the page did not answer within timeout.
    """
    sock = adb_ws_open(_socket_target(port, url_part))
    try:
        result = _cdp_call(sock, 1, 'Runtime.evaluate',
                           {'expression': expr, 'returnByValue': True,
                            'awaitPromise': True}, timeout)
    finally:
        sock.close()
    return _eval_value(result)


def adb_cdp_storage(items: dict, url_part: str = '', reload: bool = False,
                    port: int = ADB_CDP_PORT) -> dict:
    """
    Pour `items` into the localStorage of the target page and read back.

    Search: pour items into page localstorage, set and read webview storage, seed the page localstorage

    The verification scenarios start with the bus: the persona in `diaData`, the modes, the flags.
    Configuring them step by step through the secret editor is longer and less
    reproducible than writing into the same place where the application reads.
    The values are placed as `JSON.stringify` (the bus contract: they read
    `JSON.parse`), so a number returns a number, and a string with quotes
    does not break. `reload` reloads the page — the application reads the bus
    at the start; the read-back is done before the reload, after it a race.

    Args:
        items: {key: value} — serializable to JSON. A string that looks like
            ready JSON (starts with `{` or `[`) — an error: this function serializes,
            such a string would be encoded twice.
        url_part: the address part of the target page; empty — the first page.
        reload: reload the page after the write (with a settle pause).
        port: the local port connected by `adb_cdp_connect`.

    Returns:
        {'seeded': [keys], 'values': {key: string from the storage}} —
        the read-back values are raw, the caller unpacks them.

    Raises:
        ValueError: the value is a JSON-looking string; the application would read
            a string instead of an object and silently live on the bus defaults.
    """
    # The check before the first call to the page: double encoding
    # is sticky — an error is finer than an empty screen, and guessing on a live application
    # «why diaData is a string» costs more than refusing the call at the threshold.
    for key, value in items.items():
        if isinstance(value, str) and value.lstrip()[:1] in ('{', '['):
            raise ValueError(
                f'key {key!r}: a string looks like ready JSON — storage '
                'serializes itself, pass an object or a parsed '
                'value (json.loads)')
    adb_cdp_eval(_storage_js(items), port=port, url_part=url_part)
    keys = [str(k) for k in items]
    got = adb_cdp_eval(
        'JSON.stringify(Object.fromEntries(' + json.dumps(keys, ensure_ascii=False) +
        '.map(k => [k, localStorage.getItem(k)])))', port=port, url_part=url_part)
    values = json.loads(got) if isinstance(got, str) else dict(got)
    if reload:
        # reload is asynchronous: the expression returns before the document unloads,
        # we let it settle with a settle pause so the next call does not catch the unload
        adb_cdp_eval('location.reload()', port=port, url_part=url_part)
        time.sleep(ADB_CDP_SETTLE)
    return {'seeded': keys, 'values': values}


def adb_cdp_waitfor(expr: str, port: int = ADB_CDP_PORT, url_part: str = '',
                    timeout: float = ADB_CDP_WAIT_TIMEOUT, poll: float = ADB_CDP_WAIT_POLL):
    """
    Poll `expr` until the value becomes truthy and return it.

    Search: poll a js expression until truthy, wait for a page value, wait until the expression holds

    A replacement for the blind pause-then-check: the condition — any JS expression,
    the truthiness — by the JS rules (`''`, `0`, `null`, `undefined` are falsy),
    the waited-for value is returned so the result can be verified
    right away with the same call. For the time of the navigation the page disappears for a moment —
    the «page not found» error the wait rides over, it does not count it as a failure.

    Args:
        expr: the expression; like `adb_cdp_eval`, the value must serialize.
        port: the local port connected by `adb_cdp_connect`.
        url_part: the address part of the target page; empty — the first page.
        timeout: seconds to wait for the condition.
        poll: the poll step, seconds.

    Returns:
        The first truthy value of the expression.

    Raises:
        TimeoutError: within timeout the condition did not become truthy; in the message
            the last value (or the last eval diagnosis).
        RuntimeError: the socket is not up (nobody connected to `port`).
    """
    deadline = time.monotonic() + timeout
    last = None
    while True:
        try:
            last = adb_cdp_eval(expr, port=port, url_part=url_part)
            if last:
                return last
        except RuntimeError as err:
            last = f'eval error: {err}'
        if time.monotonic() > deadline:
            raise TimeoutError(f'waitfor {expr!r}: did not wait within {timeout} s, '
                               f'the last value is {last!r}')
        time.sleep(poll)


def adb_cdp_navigate(url: str, port: int = ADB_CDP_PORT, url_part: str = '',
                     timeout: float = ADB_CDP_NAV_TIMEOUT, waitfor: str = '') -> str:
    """
    Open the address in the page and wait for it to load.

    Search: open a url in the webview page, navigate the app page and wait, load an address in the page

    The navigation is asynchronous: `Page.navigate` answers right away, before the page
    has changed. Without waiting the next step would go into the old page and take it
    for the new one.

    The finish is recognized by the needle — the substring of the FINAL address (after
    the redirects), not the requested one: the login page may settle on
    `bank.html`, and the needle `auth` here would never fire. At the same time an exact
    match of the href with the requested address counts always, whatever
    needle is asked for: a return to the current page is a success, not a failure
    (false 15-second pauses at this place — the measured price of the old
    rule).

    Args:
        url: the address; asset pages — `https://localhost/<page>`, not `file://`.
        port: the local port connected by `adb_cdp_connect`.
        url_part: the finish needle — part of the final href; by default the path from url.
        timeout: seconds to wait.
        waitfor: the JS condition to wait for after the address change (empty — do not
            wait). The address by itself is not yet readiness: the page
            lays out the data after the href change.

    Returns:
        The final page address.

    Raises:
        RuntimeError: the page was not found.
        TimeoutError: within timeout the address did not become the expected one (or waitfor is not truthy).
    """
    needle = url_part or urlsplit(url).path
    sock = adb_ws_open(_socket_target(port))
    try:
        _cdp_call(sock, 1, 'Page.enable', {}, timeout)
        _cdp_call(sock, 2, 'Page.navigate', {'url': url}, timeout)
        deadline = time.monotonic() + timeout
        msg_id = 3
        while True:
            href = _eval_value(_cdp_call(sock, msg_id, 'Runtime.evaluate',
                                         {'expression': 'window.location.href',
                                          'returnByValue': True}, ADB_CDP_TIMEOUT))
            if href == url or (needle and needle in (href or '')):
                if waitfor:
                    # We wait at the FINAL address: the pre-navigation draw and the needle
                    # describe the past page — after the redirect the substring
                    # 'auth' on the new page will never be met.
                    adb_cdp_waitfor(waitfor, port=port, url_part=href or needle or url_part)
                return href
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f'navigation to {url}: the href stayed {href!r} after {timeout} s — '
                    f'the needle {needle!r} is compared with the FINAL page address '
                    f'(after the redirects), check where the page actually settled')
            msg_id += 1
            time.sleep(ADB_CDP_POLL)
    finally:
        sock.close()


def adb_cdp_capture_all(package: str, urls: list, out_dir: str, serial: str = '',
                        port: int = ADB_CDP_PORT, settle: float = ADB_CDP_SETTLE) -> list:
    """
    Open each address in turn and take a screen shot; put the frames into a directory.

    Search: open each address in turn and save its frame, walk a list of urls into a directory, batch visit of pages

    A batch of «how each page looks» in one call: navigation, waiting
    for the drawing, the shot and the file name without a manual per-page loop. The shot —
    a bare PNG without JPEG normalization: the frames are taken for measurements, and the compression
    must not move the brightness. A failure of one address does not drive the batch — the rest
    are still shot, the error lies in the result line.

    Args:
        package: the package of the running application (a debuggable build) — the forward
            is rehung on its fresh pid.
        urls: the addresses; asset pages — `https://localhost/<page>`.
            A nonexistent page the wrapper opens with an error dialog, and it
            will poison the following shots — the address list is checked beforehand.
        out_dir: the shot directory; the file name — from the address (`menu.html` →
            `menu.png`), on a collision a counter is appended, the old batch
            is not overwritten.
        serial: the device; empty — the only connected one.
        port: the local DevTools port.
        settle: the pause after the load before the frame, seconds.

    Returns:
        One record per url: {'url', 'file'} or {'url', 'error'}.
    """
    adb_cdp_connect(package, serial=serial, port=port)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    results = []
    for url in urls:
        try:
            adb_cdp_navigate(url, port=port)
            time.sleep(settle)
            target = _shot_path(Path(out_dir), url)
            target.write_bytes(_screencap_png_raw(serial))
            results.append({'url': url, 'file': str(target)})
        except (RuntimeError, TimeoutError, OSError) as err:
            results.append({'url': url, 'error': str(err)})
    return results


def adb_cdp_target_pick(url_part: str, port: int = ADB_CDP_PORT) -> dict:
    """
    Pick the DevTools target by the address part — the one and exactly the named one.

    Search: pick the devtools target by url part, choose the exact named page, select a cdp target

    `adb_cdp_pages` with several open pages gives a list, and
    «the first page» with a live offscreen WebView (its own `report.html` plus
    the visible `bank.html`) is a lottery: the eval goes to the wrong place and is silent
    with the right answer to the wrong question.

    Args:
        url_part: the address substring of the target (`bank`, `report`).
        port: the local port connected by `adb_cdp_connect`.

    Returns:
        The page line `{'title','url','ws'}`.

    Raises:
        RuntimeError: no page matched or several matched —
            the available addresses are listed in the message.
    """
    return _pick_target(adb_cdp_pages(port), url_part)


def adb_cdp_viewport(url_part: str = '', serial: str = '',
                     port: int = ADB_CDP_PORT) -> dict:
    """
    The page geometry through the eyes of the WebView itself: dpr, CSS size and the frame shifts.

    Search: page geometry from the webview, dpr css size and frame shifts, viewport of the app page

    The application page does not see the whole screen frame: the status bar eats the top,
    the navigation panel the bottom, and both bands must be counted. The CSS pixels
    of the page are translated to the screen ones by multiplying on `dpr` and the shift `(x0, y0)`;
    the `dpr` and the CSS size are named by the page itself, and the shift — by uiautomator over the WebView
    window: the WebView itself does not know its position (`screenTop` = 0).

    Args:
        url_part: the address part of the target page; empty — the first page.
        serial: the device; empty — the only connected one.
        port: the local port connected by `adb_cdp_connect`.

    Returns:
        `{'dpr', 'css_w', 'css_h', 'screen_w', 'screen_h', 'x0', 'y0'}`;
        `x0`/`y0` — the top left corner of the page in the screen pixels.
    """
    view = adb_cdp_eval(_VIEWPORT_JS, port=port, url_part=url_part)
    if not view:
        raise RuntimeError('the page did not give the geometry (documentElement dead?)')
    screen_w, screen_h = adb_screen_size(serial=serial)
    x0, y0 = _webview_origin(serial)
    dpr, css_w, css_h = float(view['dpr']), float(view['w']), float(view['h'])
    return {'dpr': dpr, 'css_w': css_w, 'css_h': css_h,
            'screen_w': screen_w, 'screen_h': screen_h, 'x0': x0, 'y0': y0}


def adb_cdp_tap(selector: str, url_part: str = '', serial: str = '',
                port: int = ADB_CDP_PORT) -> tuple:
    """
    Tap an element of the page — the coordinates are counted by the WebView itself.

    Search: tap a page element by its own coordinates, click inside the webview, tap computed by the page

    `uiautomator` does not see the nodes of the WebView, and a tap at a guessed
    screen point misses on the status bar and the scale. Here the centre of the element is taken from
    `getBoundingClientRect` of the target page and translated into the screen pixels
    by the calibration from `adb_cdp_viewport`.

    The event is delivered straight into the page through the CDP Input, not the system
    `input tap`: that one goes through SurfaceFlinger and reaches the window only after
    the drawn frame — on a cold, loading WebView the click lives until
    the handler for 3–5 s, and any check «tapped — opened» turns into
    a lottery. Delivery to the same renderer where the rectangle was read goes
    as fast as eval.

    Args:
        selector: the CSS selector, passed to `querySelector` as is.
        url_part: the address part of the target page; empty — the first page.
        serial: the device; needed for the calibration of the returned coordinates.
        port: the local port connected by `adb_cdp_connect`.

    Returns:
        `(x, y)` — the screen pixels where the tap landed (for checking against the shot).

    Raises:
        RuntimeError: the element was not found or is invisible (a zero rectangle).
    """
    js = _TAP_JS % json.dumps(selector, ensure_ascii=False)
    rect = adb_cdp_eval(js, port=port, url_part=url_part)
    if not rect:
        raise RuntimeError(f'the element {selector!r} was not found on the page')
    if rect['w'] <= 0 or rect['h'] <= 0:
        raise RuntimeError(f'the element {selector!r} is invisible (a zero rectangle)')
    vp = adb_cdp_viewport(url_part=url_part, serial=serial, port=port)
    _cdp_touch(port, url_part, rect['x'], rect['y'])
    return int(round(vp['x0'] + rect['x'] * vp['dpr'])), int(round(vp['y0'] + rect['y'] * vp['dpr']))


def adb_cdp_element_at(x: float, y: float, port: int = ADB_CDP_PORT,
                       url_part: str = '', device_px: bool = True) -> dict:
    """
    Say what element is under the screen coordinates — the answer to «what is here».

    Search: what element is under these screen coordinates, hit test the webview, what is at this point

    The coordinates come from the screen shot (the device pixels): the difference between
    them and the CSS pixels of the page is divided here, on the devicePixelRatio.
    Without it the element is searched at (x/3, y/3) from the place being looked at.

    Args:
        x, y: the coordinates; by default — the pixels of the shot.
        port: the local DevTools port.
        url_part: the address part of the target page; empty — the first page.
        device_px: False — the coordinates are already CSS pixels, no need to divide.

    Returns:
        {'tag', 'id', 'cls', 'text' (the first 80 characters), 'href',
         'rect': {'x','y','w','h'} in CSS pixels, 'chain' — the tags from
        the element upward} or None if there is nothing under the coordinates.
    """
    js = _ELEMENT_AT_JS % (float(x), float(y), 'true' if device_px else 'false')
    return adb_cdp_eval(js, port=port, url_part=url_part)


def adb_cdp_element_rect(selector: str, port: int = ADB_CDP_PORT,
                         url_part: str = '', serial: str = '') -> dict:
    """
    The rectangles of the elements by a CSS selector — both in CSS pixels and in the screen
    shot pixels. The reverse move of `adb_cdp_element_at`: that one searches the element
    under a screen pixel, this one says where the element lies in the shot.

    Search: element rects by css selector, bounding boxes in css and screen pixels, where is this element

    Needed to check the picture by address: «measure the background under this text cover»
    without the manual vw→px arithmetic and without guessing where the cover settled
    after the layout turn. The screen coordinates are counted on the devicePixelRatio
    with a correction for the WebView start on the screen — the status bar shift is taken
    from the system windows (`_status_bar_height`), the DOM does not know it. The status bar
    on the emulator (Android 16) gives 66 px, on the phone — 91 px; one miss
    on this height and the profile measures not there.

    Args:
        selector: the CSS selector; the match searches `querySelectorAll` —
            it returns all the elements, not only the first.
        port: the local DevTools port.
        url_part: the address part of the target page; empty — the first page.
        serial: the device for reading the status bar; empty — the only one.

    Returns:
        {'selector', 'count', 'dpr', 'origin': {'x','y'} — the WebView shift
         on the screen, 'items': [{'tag','cls','text' (the first 40 characters),
         'css': {'x','y','w','h'}, 'screen': {'x','y','w','h'}}]};
         items is empty if the selector found nothing.
    """
    js = _ELEMENT_RECT_JS % json.dumps(selector)
    result = adb_cdp_eval(js, port=port, url_part=url_part) or {}
    origin_y = _status_bar_height(serial)
    dpr = result.get('dpr', 1) or 1
    for item in result.get('items', []):
        css = item['css']
        item['screen'] = {'x': round(css['x'] * dpr), 'y': round((css['y'] + origin_y / dpr) * dpr),
                          'w': round(css['w'] * dpr), 'h': round(css['h'] * dpr)}
    result['selector'] = selector
    result['origin'] = {'x': 0, 'y': origin_y}
    return result


def adb_cdp_element_shot(selector: str, out: str, port: int = ADB_CDP_PORT,
                         url_part: str = '', serial: str = '') -> dict:
    """
    Shot an element by the selector into a separate png — a frame exactly along the element bounds.

    Search: screenshot one element by selector, crop a png along element bounds, shot of a single element

    It is a pattern for `image_seam`/`image_rect_seams`/`image_audit`: in the full
    shot every time you must not spoil the subtraction of the status bar, and here
    the coordinates are taken by `adb_cdp_element_rect`, and the crop asks the page in its
    CSS pixels with the devicePixelRatio scale — on the exit the physical pixels,
    the very ones the tools measure with. A separate frame is also handy because
    `image_diff_zones` folds it with the reference without a manual crop.

    Args:
        selector: the CSS selector; the first match is taken.
        out: the file to write; if it ends with `/` (or is an existing
            directory) — the name is derived from the selector (non-alphanumerics to dashes).
        port: the local DevTools port.
        url_part: the address part of the target page; empty — the first page.
        serial: the device; empty — the only connected one.

    Returns:
        {'file': the written path, 'rect': the screen rectangle
         {'x','y','w','h'}} of the element.

    Raises:
        RuntimeError: the selector found nothing or the page gave no frame.
        TimeoutError: the page did not answer within timeout.
    """
    rect = adb_cdp_element_rect(selector, port=port, url_part=url_part, serial=serial)
    if not rect['items']:
        raise RuntimeError(f'the selector {selector!r} found nothing — check the address and the layout')
    css, screen = rect['items'][0]['css'], rect['items'][0]['screen']
    target = Path(out)
    if out.endswith('/') or target.is_dir():
        name = re.sub(r'[^0-9A-Za-z]+', '-', selector).strip('-').lower() or 'element'
        target.parent.mkdir(parents=True, exist_ok=True)
        target = target / f'{name}.png'
    sock = adb_ws_open(_socket_target(port, url_part))
    try:
        # captureBeyondViewport (true by default) already multiplies the frame on the
        # devicePixelRatio: scale: dpr would double the power and the pattern would come out
        # of the wrong size. We keep scale=1 and explicitly ask beyond the viewport bounds —
        # so it comes out exactly css×dpr, i.e. the screen rectangle of the element.
        shot = _cdp_call(sock, 1, 'Page.captureScreenshot',
                         {'format': 'png', 'captureBeyondViewport': True,
                          'clip': {'x': css['x'], 'y': css['y'],
                                   'width': css['w'], 'height': css['h'],
                                   'scale': 1.0}}, ADB_CDP_TIMEOUT)
    finally:
        sock.close()
    if not shot.get('data'):
        raise RuntimeError('Page.captureScreenshot returned an empty frame')
    png = base64.b64decode(shot['data'])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(png)
    # Chrome takes whole pixels with rounding down, and the frame comes out 1–2 px
    # shorter than the theoretical css×dpr. The rectangle in the answer describes the written
    # frame (the width and height of the PNG lie in the IHDR, big-endian from offset 16 —
    # Pillow for two numbers is not needed here), so that the seam does not measure past its edge.
    w_px, h_px = int.from_bytes(png[16:20], 'big'), int.from_bytes(png[20:24], 'big')
    return {'file': str(target),
            'rect': {'x': screen['x'], 'y': screen['y'], 'w': w_px, 'h': h_px}}


# The docstring for eval: the rectangle is counted by the page — the dpr and the scroll
# are taken from it too. The selector is substituted through json.dumps: the quotes and
# brackets of the selector do not break the expression.
_ELEMENT_RECT_JS = """
((sel) => {
  const els = document.querySelectorAll(sel);
  const d = window.devicePixelRatio || 1;
  const items = [];
  for (const el of els) {
    const r = el.getBoundingClientRect();
    items.push({tag: el.tagName.toLowerCase(),
                cls: typeof el.className === 'string' ? el.className : '',
                text: (el.textContent || '').trim().slice(0, 40),
                css: {x: +(r.x + window.scrollX).toFixed(1),
                      y: +(r.y + window.scrollY).toFixed(1),
                      w: +r.width.toFixed(1), h: +r.height.toFixed(1)}});
  }
  return {count: items.length, dpr: d, items: items};
})(%s)
"""


# The status bar window in the dumpsys output: a line like
# `mAttrs={(0,0)(fillx66) gr=TOP ... ty=STATUS_BAR` — 66 is the bar height
# in physical pixels, that much the WebView starts below the top of the shot.
# The DOM does not know this shift; on the emulator (Android 16) the bar is 66 px, on the phone —
# 91 px, and a miss on this height means «the profile measures not there».
_STATUS_BAR_RE = re.compile(r'\((\d+),(\d+)\)\((\S+)x(\d+)\).*ty=STATUS_BAR')


def _status_bar_height(serial: str) -> int:
    """The status bar height in physical pixels by the window list; 0 — if none was found."""
    out = adb_run('shell', 'dumpsys window windows | grep -m1 ty=STATUS_BAR', serial=serial)
    match = _STATUS_BAR_RE.search(out)
    return int(match.group(4)) if match else 0


def _screencap_png_raw(serial: str) -> bytes:
    """The bare PNG from the screen shot; the JPEG normalization is not needed — the frames are for measurements."""
    png = adb_run_bytes('exec-out', 'screencap', '-p', serial=serial)
    if not png.startswith(b'\x89PNG'):
        raise RuntimeError('screencap: the output does not look like a PNG (is the device asleep?)')
    return png


def _shot_path(out_dir: Path, url: str) -> Path:
    """The shot file name from the address; an existing name gets a counter."""
    name = urlsplit(url).path.rsplit('/', 1)[-1].rsplit('.', 1)[0] or 'page'
    name = re.sub(r'[^0-9A-Za-z._-]', '-', name)
    target = out_dir / f'{name}.png'
    n = 1
    while target.exists():
        target = out_dir / f'{name}-{n}.png'
        n += 1
    return target


# The docstring for eval: one page counts the element itself — only this way
# the devicePixelRatio is taken from it, not a guess from the host. The templates substitute
# the numbers before the insertion into the expression; there is no % in JS, the formatting is safe.
_ELEMENT_AT_JS = """
((x, y, dev) => {
  const d = dev ? (window.devicePixelRatio || 1) : 1;
  const el = document.elementFromPoint(x / d, y / d);
  if (!el) return null;
  const chain = [];
  for (let e = el; e && chain.length < 6; e = e.parentElement)
    chain.push(e.tagName.toLowerCase());
  const r = el.getBoundingClientRect();
  return {tag: el.tagName.toLowerCase(), id: el.id || '',
          cls: typeof el.className === 'string' ? el.className : '',
          text: (el.textContent || '').trim().slice(0, 80),
          href: el.getAttribute('href') || '',
          rect: {x: Math.round(r.x), y: Math.round(r.y),
                 w: Math.round(r.width), h: Math.round(r.height)},
          chain: chain};
})(%s, %s, %s)
"""

# The page geometry — through its own eyes: the dpr of the WebView differs from
# the system `wm density`, and the CSS size is known only to the document itself.
_VIEWPORT_JS = "({dpr: window.devicePixelRatio || 1, w: innerWidth, h: innerHeight})"

# The centre of the element in the page CSS pixels; null — the selector found nobody.
_TAP_JS = """
(() => {
  const el = document.querySelector(%s);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return {x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height};
})()
"""


def _webview_origin(serial: str) -> tuple:
    """
    The top left corner of the WebView window — uiautomator knows it, not the page.

    The WebView itself is silent about its shift (`screenTop` = 0, `screen.height` already
    divides on the dpr), and the `screen_h − dpr·css_h` arithmetic assumes that
    all the uneaten space is on top; on the real device there is the status bar on top,
    the navigation panel below, and the rest is split between them in half. The window
    is taken from the dump: among the WebView nodes the largest one (the small ones are foreign insets).
    """
    views = [n for n in adb_ui_nodes(serial=serial)
             if n['class'] == 'android.webkit.WebView' and n['bounds']]
    if not views:
        raise RuntimeError('there is no WebView window on the screen (uiautomator) — is the application open?')
    bounds = max(views, key=lambda n: (n['bounds'][2] - n['bounds'][0])
                 * (n['bounds'][3] - n['bounds'][1]))['bounds']
    return bounds[0], bounds[1]


def _cdp_call(sock, msg_id: int, method: str, params: dict, timeout: float) -> dict:
    """One CDP call: the events on the way are skipped, error — an exception."""
    sock.settimeout(timeout)
    adb_ws_send(sock, json.dumps({'id': msg_id, 'method': method, 'params': params}))
    while True:
        try:
            answer = json.loads(adb_ws_recv(sock))
        except TimeoutError as err:
            raise TimeoutError(f'{method}: the DevTools did not answer within {timeout} s') from err
        if answer.get('id') == msg_id:
            if 'error' in answer:
                raise RuntimeError(f"{method}: {answer['error'].get('message', answer['error'])}")
            return answer.get('result', {})


def _cdp_touch(port: int, url_part: str, x: float, y: float) -> None:
    """
    A page touch through the CDP Input: touchStart + touchEnd in css-pixels.

    The system `input tap` SurfaceFlinger hands to the window only after the frame
    it has drawn, and a cold WebView keeps the click in the queue for seconds; here the event
    goes straight into the renderer — the same page, the same queue as eval.
    """
    sock = adb_ws_open(_socket_target(port, url_part))
    try:
        _cdp_call(sock, 1, 'Input.dispatchTouchEvent',
                  {'type': 'touchStart', 'touchPoints': [{'x': x, 'y': y}]}, ADB_CDP_TIMEOUT)
        _cdp_call(sock, 2, 'Input.dispatchTouchEvent',
                  {'type': 'touchEnd', 'touchPoints': []}, ADB_CDP_TIMEOUT)
    finally:
        sock.close()


def _http_json(port: int, path: str) -> list:
    """A GET to the DevTools endpoint with a JSON answer."""
    request = urllib.request.Request(f'http://127.0.0.1:{port}{path}')
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read().decode('utf-8'))
    except OSError as err:
        raise RuntimeError(f'the DevTools on port {port} does not answer (adb_cdp_connect is needed): {err}') from err


def _socket_target(port: int, url_part: str = '') -> str:
    """The debug address of the target page; empty in url_part — of the first page."""
    if url_part:
        return adb_cdp_target_pick(url_part, port)['ws']
    pages = [p for p in adb_cdp_pages(port) if p['ws']]
    if not pages:
        raise RuntimeError('not one page with ws in the DevTools — is the application dead?')
    return pages[0]['ws']


def _pick_target(pages: list, url_part: str) -> dict:
    """
    Exactly one page from the list by the address substring; the candidates — into the error.

    To silently take the first of two that matched is the same sin as «the first
    page» with a live offscreen WebView: the answer comes, but not from that target.
    """
    hits = [p for p in pages if p.get('ws') and url_part in p['url']]
    if not hits:
        seen = ', '.join(p['url'] for p in pages if p.get('ws')) or 'not one page'
        raise RuntimeError(f'the page {url_part!r} was not found; available: {seen}')
    if len(hits) > 1:
        raise RuntimeError(f'the target pick {url_part!r} is ambiguous: '
                           + ', '.join(p['url'] for p in hits)
                           + ' — refine the substring')
    return hits[0]


def _storage_js(items: dict) -> str:
    """
    The JS that writes items into localStorage.

    A double json.dumps: the outer one turns the JSON value into a JS string
    literal — exactly what JSON.stringify in the page itself would return
    is placed into the storage (the Cyrillic stays readable).
    """
    return ';'.join(
        f'localStorage.setItem({json.dumps(str(k))}, '
        f'{json.dumps(json.dumps(v, ensure_ascii=False), ensure_ascii=False)})'
        for k, v in items.items())


def _eval_value(result: dict):
    """The value from the Runtime.evaluate answer; the page exception — our exception."""
    details = result.get('exceptionDetails')
    if details:
        raised = details.get('exception', {}).get('description') or details.get('text', '')
        raise RuntimeError(f'the JS threw an exception: {raised}')
    return result.get('result', {}).get('value')


def _cli_out(value, as_json: bool) -> str:
    """
    The output format of the value: without the flag — like print, with `--json` — JSON.

    A bare print gives a Python repr: `True`, `None`, single quotes at
    the strings — `jq` and shell scripts do not eat this, and everyone wrote their own
    postprocessing. `--json` gives `true`/`false`/`null` and double quotes;
    `ensure_ascii=False` — so that the Cyrillic stays readable.
    """
    return json.dumps(value, ensure_ascii=False) if as_json else str(value)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='DevTools inside WebView: read and move the pages of the application.',
        epilog="connect com.example.app | restart com.example.app | pages | eval 'location.href' | "
               "waitfor 'window.ready' | "
               "navigate https://localhost/menu.html --waitfor 'document.title' | "
               "capture com.example.app shots/ https://localhost/a.html https://localhost/b.html | "
               "element 540 300 | element-rect .card-cover | element-shot .card-cover shots/cover.png | "
               "target bank | viewport | tap '#download' | "
               "storage diaData='{\"name\":\"SCUBA\"}' --reload")
    parser.add_argument('command', choices=['connect', 'restart', 'pages', 'target', 'eval',
                                            'navigate',
                                            'waitfor', 'capture', 'element', 'element-rect',
                                            'element-shot', 'viewport', 'tap', 'storage'])
    parser.add_argument('args', nargs='*', help='package / JS / address / shots / coordinates')
    parser.add_argument('--serial', default='', help='the device for connect and the shots')
    parser.add_argument('--activity', default='', help='the activity for restart')
    parser.add_argument('--port', type=int, default=ADB_CDP_PORT, help='the local DevTools port')
    parser.add_argument('--url-part', default='', help='the address part of the target page')
    parser.add_argument('--settle', type=float, default=ADB_CDP_SETTLE,
                        help='the pause after the load before the frame, capture')
    parser.add_argument('--timeout', type=float, default=0.0,
                        help='the wait seconds (navigate, waitfor, restart); '
                             '0 — the default of the command')
    parser.add_argument('--waitfor', default='',
                        help='for navigate: the JS condition to wait for after the address change')
    parser.add_argument('--json', action='store_true',
                        help='print the value as JSON: true/false/null instead of True/False/None')
    parser.add_argument('--reload', action='store_true',
                        help='for storage: reload the page after the write')
    ns = parser.parse_args()

    try:
        if ns.command == 'connect':
            print(adb_cdp_connect(ns.args[0], serial=ns.serial, port=ns.port))
        elif ns.command == 'restart':
            print(adb_cdp_restart(ns.args[0], serial=ns.serial, activity=ns.activity,
                                  port=ns.port,
                                  timeout=ns.timeout or ADB_CDP_RESTART_TIMEOUT))
        elif ns.command == 'pages':
            for page in adb_cdp_pages(port=ns.port):
                print(page['url'], '—', page['title'])
        elif ns.command == 'target':
            print(adb_cdp_target_pick(ns.args[0], port=ns.port))
        elif ns.command == 'viewport':
            print(adb_cdp_viewport(url_part=ns.url_part, serial=ns.serial, port=ns.port))
        elif ns.command == 'tap':
            print(adb_cdp_tap(ns.args[0], url_part=ns.url_part, serial=ns.serial, port=ns.port))
        elif ns.command == 'eval':
            print(_cli_out(adb_cdp_eval(ns.args[0], port=ns.port, url_part=ns.url_part), ns.json))
        elif ns.command == 'storage':
            items = {}
            for pair in ns.args:
                key, sep, raw = pair.partition('=')
                if not sep or not key:
                    raise SystemExit(f'storage: we expect KEY=VALUE-in-JSON, got {pair!r}')
                items[key] = json.loads(raw)
            out = adb_cdp_storage(items, url_part=ns.url_part, reload=ns.reload,
                                  port=ns.port)
            print('written:', ', '.join(out['seeded']),
                  '— the page is reloaded' if ns.reload else '')
        elif ns.command == 'waitfor':
            value = adb_cdp_waitfor(ns.args[0], port=ns.port, url_part=ns.url_part,
                                    timeout=ns.timeout or ADB_CDP_WAIT_TIMEOUT)
            print(_cli_out(value, ns.json))
        elif ns.command == 'capture':
            for row in adb_cdp_capture_all(ns.args[0], ns.args[2:], ns.args[1],
                                           serial=ns.serial, port=ns.port, settle=ns.settle):
                print(row.get('file') or f"{row['url']}: ERROR {row['error']}")
        elif ns.command == 'element':
            print(adb_cdp_element_at(float(ns.args[0]), float(ns.args[1]),
                                     port=ns.port, url_part=ns.url_part))
        elif ns.command == 'element-rect':
            r = adb_cdp_element_rect(ns.args[0], port=ns.port,
                                     url_part=ns.url_part, serial=ns.serial)
            print(f"{r['selector']}: {r['count']} matches, dpr={r.get('dpr')}, "
                  f"origin y={r['origin']['y']}")
            for item in r['items']:
                css, scr = item['css'], item['screen']
                print(f"  <{item['tag']} .{item['cls']}> «{item['text']}» "
                      f"css=({css['x']},{css['y']} {css['w']}×{css['h']}) "
                      f"screen=({scr['x']},{scr['y']} {scr['w']}×{scr['h']})")
        elif ns.command == 'element-shot':
            shot = adb_cdp_element_shot(ns.args[0], ns.args[1], port=ns.port,
                                        url_part=ns.url_part, serial=ns.serial)
            r = shot['rect']
            print(f"{shot['file']}: screen=({r['x']},{r['y']} {r['w']}×{r['h']})")
        elif ns.command == 'navigate':
            print(adb_cdp_navigate(ns.args[0], port=ns.port, url_part=ns.url_part,
                                   timeout=ns.timeout or ADB_CDP_NAV_TIMEOUT,
                                   waitfor=ns.waitfor))
    except (IndexError, ValueError) as err:
        raise SystemExit(f'error in the arguments: {err}')
    except (RuntimeError, TimeoutError) as err:
        raise SystemExit(f'error: {err}')
