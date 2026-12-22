# adb_cdp — DevTools inside an Android WebView

> A WebView is one node in the UI dump; CDP sees its DOM, evaluates JavaScript and navigates the embedded page. `adb_cdp` exposes that channel and carries its own stdlib WebSocket transport (`adb_ws`).

Search: inspect android webview over cdp, evaluate javascript inside an app webview, drive the app page without vision, adb websocket transport

## 1. Purpose

`adb_cdp` is the third channel to a device. `uiautomator` sees a WebView as a single node, and vision can describe it but cannot compute or click reliably. CDP gives an exact DOM, a returned JavaScript value and navigation.

It works only for a debuggable application build (`setWebContentsDebuggingEnabled` or a debug APK). Asset pages open under `https://localhost/<page>`; `file://` does not reach the WebView scheme handler and `chrome://` is blocked.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_cdp connect com.example.app
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_cdp pages
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_cdp eval 'location.href'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_cdp navigate https://localhost/menu.html --waitfor 'document.title'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_cdp capture com.example.app shots/ https://localhost/a.html https://localhost/b.html
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_cdp element-shot .card-cover shots/cover.png
```

`--url-part` picks the target page, `--port` sets the local DevTools port, `--timeout` sets the wait, and `--settle` pauses before a capture. `restart` restarts the application and waits for a live DevTools socket.

## 3. How it works

`adb_cdp_connect` finds the application pid, forwards the WebView DevTools port to the machine and lists the pages. The forward lives until the application restarts, so the next connection rehangs it on the fresh pid. `adb_cdp_restart` does the whole ritual — stop, start, wait, connect with retries — and is needed after an APK reinstall or `pm clear`, when a young process refuses the first `/json/list`. `adb_cdp_eval` sends `Runtime.evaluate` with `returnByValue`; a DOM object cannot be returned that way, only data. `adb_cdp_navigate` sends `Page.navigate` and waits for a condition; navigation is asynchronous, so `Page.navigate` answering does not mean the page has switched. The final address is checked after redirects: a needle from the source page never matches a redirect to another page, while an exact `href == url` counts as success even when the page returned to itself. When the address changes before the layout is ready, pass `waitfor='document.readyState === "complete"'` or use `adb_cdp_waitfor`; a blind sleep is either too short or too long.

A target is chosen by address, not by order. A second, offscreen WebView can live in the app after a printing loop (for example `bank_pdf.html`), and the first page in the list is not necessarily the visible one. Navigating the wrong target runs into `chrome-error://chromewebdata/` and does not heal with retries; pass `--url-part` in a multi-target app, and use an empty qualifier only when the page list honestly has one page. A cold start is a race too: the start page moves to the main one after a couple of seconds, and navigation at that moment collides with it.

`adb_cdp_element_rect` returns screen pixels for each match. The WebView starts below the status bar, and the DOM does not know that height: the module reads the system window list (`dumpsys`; on Android 16 the `ty=STATUS_BAR` line) and keeps the raw offset in `origin`. On the example emulator it is 66 px, on the phone 91 px; a full-screen app that draws under the status bar breaks the correction, and there only `css` is trustworthy. `adb_cdp_viewport` takes the WebView rectangle from the uiautomator dump instead of deriving it from `screen_h − dpr·css_h`, because the leftover height is split between the status and navigation panels. `adb_cdp_element_shot` clips `Page.captureScreenshot` to the element and multiplies by the device pixel ratio through `captureBeyondViewport`; Chrome rounds whole pixels down, so `rect` describes the recorded PNG, not the theoretical `css × dpr`.

`adb_cdp_pages` returns the open pages as `{title, url, ws}`; `adb_cdp_target_pick('substr', port=9222)` selects one by part of the address and, when it finds none or several, raises an error listing the available pages or the matching addresses. `adb_cdp_capture_all('package', urls, 'out')` is the batch: open each address, wait for the draw and save a screen PNG into the directory, with the name taken from the address; one failing address does not sink the batch. `adb_cdp_element_at(x, y)` returns the element under screenshot coordinates as `{tag, id, cls, text, href, rect, chain}` and divides by `devicePixelRatio` internally. `adb_cdp_element_rect` returns `{count, dpr, origin, items: [{tag, cls, text, css, screen}]}`, and `adb_cdp_element_shot` returns `{file, rect}`; an `out` ending with `/` takes the name from the selector. `adb_cdp_viewport` returns `{x0, y0, dpr, css_w, css_h, screen_w, screen_h}`. The CLI also has `target`, `element`, `element-rect`, `viewport`, `tap` and `storage KEY=VALUE --reload`; `--json` prints `true`/`null` for scripts instead of Python reprs.

`adb_cdp_storage` writes values as `JSON.stringify` strings and reads them back raw, returning `{seeded, values}`; the app parses them with `JSON.parse` (the bus contract). A string that already looks like JSON (`{` or `[`) would be encoded twice and the app would silently fall back to its defaults, so the function raises `ValueError` before calling the page; pass an object or a parsed value. Values are read raw before any reload, because `reload` is asynchronous; after a reload the page needs time to draw. `adb_cdp_waitfor` polls until truthy and raises `TimeoutError` with the last value. `adb_cdp_tap` sends `Input.dispatchTouchEvent` into the renderer, not a system `input tap`: SurfaceFlinger can hold a system touch for 3–5 seconds on a cold or loaded WebView, and a tap that arrived late looks like a dead listener.

`adb_ws` is the transport: a minimal RFC 6455 client on the standard library (masked client frames, fragmented replies, pong on ping). It knows nothing about CDP.

## 4. Known problems

- **The build must be debuggable.** Without the debug flag the `webview_devtools_remote_<pid>` socket never appears; no amount of retrying fixes it.
- **The forward is tied to the pid.** After an application restart or an APK reinstall the old forward is dangling; call `connect` or `restart` again.
- **`file://` does not work.** Use the `https://localhost/` scheme for asset pages.
- **The page list can contain more than one target.** `--url-part` selects the page; without a match the call refuses instead of picking the first one.
- **A tap by selector still uses screen coordinates.** The element rect is computed in CSS pixels and converted with the WebView density; a page zoom or scroll changes the answer.
- **The DevTools socket is born after the activity.** `adb_app_wait` can return while `webview_devtools_remote_<pid>` is silent or drops a connection for a second or two; retry `connect`, do not treat it as a dead build.
- **A leftover documentsui picker holds the screen.** After a cancelled save it covers the WebView, breaks the page's loading and stops `adb_app_start` from bringing the app forward; stop `com.google.android.documentsui` before the scenario.
- **A dimmed emulator screen hides the failure.** Without stay-awake the display goes dark within a minute, the WebView sinks into `chrome-error`, and later checks lie; `svc power stayon true` once on the emulator prevents it.
- **A missing asset page opens a system error dialog.** The wrapper shows “Application Error” over a page that exists on the site but not in the app's assets; the dialog intercepts touches while navigation behind it appears to work.
- **`install -r` keeps the WebView HTTP cache.** A reinstalled APK can still serve the old image; clear the app (`adb_app_clear`, emulator only) and restart CDP. On a user's phone, never erase the data.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e5ac8958
adb_cdp       e34aa896
adb_ws        f48b769a
-->
