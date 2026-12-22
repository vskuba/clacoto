# web_drive — run JavaScript on a live page and read the result

> A screenshot cannot feed a file input or wait for `FileReader`; `web_drive` keeps the page alive over CDP, evaluates an async script, returns the value, storage and console, and can take a frame.

Search: execute javascript on a loaded page with cdp, read page storage and console after a script, drive headless chrome with a script, run a script on a logged-in page

## 1. Purpose

`web_drive` is the live-page script runner. `web_drive_eval` loads a URL or a local page, runs a JavaScript body over CDP, returns the value, selected `localStorage` keys, console output and an optional frame. `web_drive_page` wraps the boilerplate for a project page: it logs in from `.env`, imports the embedded module, initializes it and waits with a baseline.

Use it when the handler does real asynchronous work (`FileReader`, image load, fetch) that a DOM dump cannot wait for. For a quick geometry probe use `web_probe`; for a still frame use `web_shot`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_drive ./index.html \
  --js 'const el = document.querySelector("#out"); el.textContent = "done"; return el.textContent;'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_drive ./index.html \
  --js-file /tmp/probe.js --storage 'token,theme' --shot /tmp/after.png --json
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_drive_page https://panel.example/app \
  -e 'const row = await wait(() => document.querySelector(".row"), 5000, baseline); return row?.textContent;'
```

`--js` is the body of an async function (use `return` or `done(...)`); `--js-file` reads it from a file; `--wait` sets the `done()` ceiling (5000 ms by default); `--storage` lists keys; `--shot` writes a frame; `--json` prints one JSON. The default viewport is `1080x2400` (a phone) — pass `--size` for anything else. `web_drive_page` takes `-e/--js`, `--wait-ms` (default 20000) and `--init`.

## 3. How it works

`web_drive_eval` serves a local page's directory through `web_shot_serve` (so root links and the origin match the application), launches headless Chrome with `--remote-debugging-port=0` and uses CDP `Runtime.evaluate` with `awaitPromise` and `returnByValue`. A local page's port is waited for through `DevToolsActivePort` of the Chrome profile. The answer is `{value, console, storage, shot}`. A script that returns or calls `done()`
finishes at once; a body that does neither — or returns `undefined` — waits the whole ceiling
and answers `{"__drv_error": "done() was not called, no return within N ms"}`; a thrown error
answers `{"__drv_error": <stack>}`. Console entries come from `Runtime.consoleAPICalled`, `Runtime.exceptionThrown` and `Log.entryAdded`; a page failure carries a `where` (`url:line`) and a `chunk` with the source line, because a non-parsing module has no stack and the address plus a piece is the only trace. The WebSocket transport is the stdlib RFC 6455 client in `adb_ws`.

`web_drive_page` reads the login from the project `.env` at call time, finds the page's embedded module (or takes `--init "file|name|argument"`), initializes it, and gives the script a `wait(fn, ms, base)` that waits for a change from the baseline. Without `--init`, auto-search takes the first import whose name is called with a string argument; a template often imports a common `api.js` before its own module, so a page with two modules can be initialized in the wrong place. `--init` names the module directly. A target page that redirects to a login leaves the DevTools target list without the expected URL; `web_drive_page` opens the target inside a shell through a fetch, so the target keeps its own URL.

## 4. Known problems

- **The page must be reachable at the time of the call.** A local page is served; a live page needs its login and network.
- **A real async callback may outlast the script.** Increase `--wait` and await the promise inside the body; CDP does not compress time like the virtual-time budget.
- **The login comes from `.env`.** A missing or stale credential is a page answer, not a script error; check the page response before blaming the JS.
- **The init module may be ambiguous.** Pass `--init` explicitly on a page with several embedded modules; a template's first import is often a shared `api.js`, not the page's module.
- **A target URL can leave the DevTools target list after a redirect to login.** `web_drive_page` seats the browser on the login handler and opens the target inside a shell; a bare target lookup by URL misses.
- **The baseline is the point.** `wait(fn, ms, base)` waits for a change from the current DOM; without a baseline it can accept the previous render.
- **A page error is not thrown at you.** Read the console list and the returned error; a failed script may still return `undefined`.
- **The browser is temporary.** A login or a live tab from `browser_control` is not visible here.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          eb9991c1
web_drive     f26d939e
web_drive_page 19243e6c
-->
