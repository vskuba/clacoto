# browser_control — the long-lived browser container and its sessions

> One Chromium per container, one isolated browser context per session. A session outlives the application process, so the browser service is started separately and holds the pages for weeks.

Search: long-lived browser container sessions, open and close browser sessions over http, browser session pool memory, browser container http api

## 1. Purpose

`browser_control` covers the service itself: the session pool (`browser_pool`), the HTTP API over sessions (`browser_api`, `browser_api_page`), the router bundle (`browser_router`), the upstream client (`browser_upstream`), the synchronous HTTP client (`browser_http`), the session frame helper (`browser_session`) and memory measurement (`browser_memory`).

Use the service when a page must outlive the request: a login kept for weeks, a watched page, a scenario that reuses an open session. For a one-off frame or numbers, `web_shot` and `web_probe` are cheaper; for a page that is already open in a person's Chrome, `browser_tab` is the right handle.

## 2. Commands

The container entry point starts Chromium and includes one router:

```python
from clacoto_tools.browser.browser_pool import browser_pool_start, browser_pool_stop
from clacoto_tools.browser.browser_router import router

await browser_pool_start()   # called once from the container lifespan
app.include_router(router)
```

From a shell or a synchronous script, the client is `browser_http`:

```python
from clacoto_tools.browser.browser_http import (
    browser_http_open, browser_http_goto, browser_http_wait,
    browser_http_read, browser_http_capture, browser_http_close,
)

sid = browser_http_open('job', proxy='')
browser_http_goto(sid, 'https://example.com/', wait_until='domcontentloaded', timeout_ms=30000)
browser_http_wait(sid, 'Example', tries=30, delay=0.5)
page = browser_http_read(sid, selector='main')
browser_http_capture(sid, '/tmp/page.jpg')
browser_http_close(sid)
```

`browser_http_open` takes a name and an optional proxy; `browser_http_goto` takes `wait_until` and `timeout_ms`; `browser_http_wait` polls for a substring; `browser_http_read` returns `text`, `links` and `url`; `browser_http_capture` writes a frame; `browser_http_close` kills the session.

## 3. How it works

The pool opens a session as a `BrowserContext` with one page. A Chromium process costs about 150 MB, a context a few MB and an open page 15–150 MB; the limit sits on open pages, because pages are what you pay for. The registry is in process memory: a service restart removes every session. The limit counts live sessions, one context and one page each: `BROWSER_POOL_SESSION_LIMIT`, read from `BROWSER_SESSION_LIMIT`, defaults to 25. When the pool is full it evicts the session untouched longest, except one touched in the last minute; only if every session is busy does the call raise `RuntimeError`, and the victim's context closes after the new session has opened. An idle sweep closes sessions untouched for `BROWSER_SESSION_IDLE_MIN` minutes (default 60, 0 disables it), once a minute over the registry; a navigation, a scenario step, a live window or a session read refreshes `used_at`, and sessions with a live listener are not evicted. `browser_memory_stat` reports `container_mb` (the cgroup number that triggers OOM) and `chromium_pss_mb` (shared memory split fairly), next to `container_limit_mb`, `chromium_rss_mb` and `chromium_processes`; RSS overstates Chromium memory.

The application and the browser have different rhythms: the application restarts on every edit, while a page waiting for a message must live for weeks. Editing `clacoto_tools.browser` therefore requires a restart of the browser service and kills its sessions; an edit elsewhere does not touch it. The service has no database and never will: the scenario arrives in the request body and the trace leaves as the response, so a fallen database cannot drop live pages. The steps schema is shared by both sides, while tables, permissions and the journal live in the project. The port is published on loopback only for debugging; the service talks to the application over the internal network. One router serves the whole service, so adding a handle adds it to every project that includes the router; the project's entry point keeps exactly the service name, journal initialization and Chromium lifetime.

The session record is a shared notebook: the action record, inspector, DOM observer and console journal keep their state there, and the pool docstring lists the keys. They do not start a second registry that would have to be synchronized.

The HTTP API returns codes about the request: 404 for a missing session, 409 for a closed page or a full pool, 422 for an input schema failure, 502 when the page did not open; a content failure in a read or snapshot returns 200 with an `error` field. Opening a session answers 201; `wait_until` accepts only `commit`, `domcontentloaded`, `load` and `networkidle`, and `timeout_ms` must lie between 1 s and 180 s — anything else is a 422. `BROWSER_API_TOKEN` enables the header check on every route except the liveness check, and a wrong token there answers 401; without the variable the service trusts the internal network. A session address must carry `http://` or `https://`; the address bar of the live window accepts a human-typed address without a scheme, but a REST caller gets a refusal.

`BROWSER_POOL_LAUNCH_ARGS` contains `--disable-blink-features=AutomationControlled`, which removes `navigator.webdriver`. It is a launch flag for the whole browser, so it takes effect only after the container restarts, not after a new session. The rest of the mask (`_pool_mask`) is installed before the first page and only when the session has a `user_agent`: `window.chrome`, five `navigator.plugins` entries and a `navigator.platform` derived from the user agent, so an Android user agent does not leave `Linux x86_64` behind. An empty user agent gets no mask, because inventing a platform under an honest user agent creates the contradiction the mask is meant to remove. Canvas, WebGL under `--disable-gpu` (`SwiftShader`), the font set, `hardwareConcurrency` and `deviceMemory` are process-wide and stay uncovered; probe the page itself, not the container handle, to see what it reports.

`_pool_headers` drops `Sec-Fetch-*`, `Accept`, `Upgrade-Insecure-Requests` and `User-Agent` from `extra_http_headers`; `Accept-Language` and `Sec-CH-UA*` remain. A manual `Sec-Fetch-*` on the context is treated by Chromium as its own and the subrequest is never sent, so styles and scripts fail with `net::ERR_INVALID_ARGUMENT` while the markup, selectors and clicks still look fine. On a live store that was four image requests and an empty cart instead of eighteen requests and a successful add-to-cart. Nothing is lost: Chromium sets `Sec-Fetch-*` correctly on each real request — `document`/`navigate` on the page, `style`/`no-cors` on a style. The full navigation set (`Accept: text/html,…`, `Sec-Fetch-Dest: document`, `Sec-Fetch-Mode: navigate`, `Upgrade-Insecure-Requests`) is still needed by a walk without a browser (`http_`, `web_peek`).

The synchronous `browser_http` client takes an optional `base` address when `.env` is not yours, for example a forwarded port on a host; `browser_http_goto` defaults to `wait_until='load'` and 60 s, where the pool's own `goto` defaults to `domcontentloaded` and 30 s. `browser_http_wait` waits for a sign in the text, not a guessed pause — 10 reads with a 2 s pause by default — and answers nothing when the sign never appears: it returns the last read and the caller decides whether the page is empty or slow; a task closes its session in `finally`. A container failure arrives as `BrowserHttpError` carrying the container's code, `0` when the container was not reachable at all. The asynchronous `browser_upstream_request` uses `httpx` and the token from `.env` and carries a foreign response code as `HTTPException`; it makes a 502 of its own when the container does not answer. A one-off command with its own temporary Chromium is `browser_once`; it does not touch the container.

## 4. Known problems

- **An edit in `clacoto_tools.browser` requires a service restart and kills every session.** The container is a separate process; the application restart does not touch it.
- **An abandoned session is a Chromium tab.** Always pair `keep_session=True` with `browser_session_close`; otherwise the pool fills and new sessions fail with a limit error.
- **The session registry is not durable.** Saving a login is a file (`browser_cookie_state_save`), not a database row; a restart loses the live context.
- **A user agent without matching headers is worse than none.** Pass the whole profile (`useragent_headers`) with the user agent; a contradiction is visible to the site.
- **Memory numbers differ by definition.** Use `container_mb` for the OOM limit and `chromium_pss_mb` for the browser cost; RSS is not the container number.
- **The default hostname is `browser`.** `BROWSER_URL` changes it; the default is `http://browser:8000`.
- **A failed navigation closes its session in the pool and answers 502.** It does not leave an unclosed tab that eats a pool place.
- **A listener left on a reusable session passes records to the next owner.** The journal grows without bound; stop the observer or journal when the work is done.
- **An init script reaches only pages that exist at install time.** An already-open page is armed by a separate evaluate; a later child window needs the subscription to page creation. `sessionStorage` does not carry a flag to a foreign-origin window.
- **`element.click()` and pixel coordinates are not human input.** Use the live window's real mouse and keyboard and its 0..1 fractions; a foreign Chromium's clipboard is empty, so text travels over the socket.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          49716182
browser_api   0bbd475e
browser_api_page 74c28f36
browser_http  8d4343cd
browser_memory 7aeffb8f
browser_pool  6df1c75f
browser_router 9ab829ac
browser_session fc26a991
browser_upstream ac68acbf
-->
