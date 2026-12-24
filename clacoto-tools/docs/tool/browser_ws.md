# browser_ws — catch the websocket address a page opens

> A live chat address is assembled by JavaScript, not present in the markup. `browser_ws` opens the page in a temporary browser, records the websocket URLs and closes the tab.

Search: capture websocket url from a page, find which websocket a chat opens, record ws connection address, websocket capture with a temporary browser

## 1. Purpose

`browser_ws` answers “which websocket does this page open”. It opens a temporary session, navigates to the page (or clicks a button that opens the chat), listens for websocket creation and returns the addresses. The temporary session is killed in `finally`; a session supplied by the caller is never closed.

Use it once to learn the address, then keep the socket with a small Python client. A Chromium tab costs far more than a websocket client.

## 2. Commands

The service exposes `POST /browser/ws/capture`; the request model is `BrowserWsCapture`:

```python
import asyncio
from clacoto_tools.browser.browser_ws import BrowserWsCapture, browser_ws_capture_post

answer = asyncio.run(browser_ws_capture_post(BrowserWsCapture(
    url='https://chat.example/',
    warmup_url='',
    click_selector='',
    wait_sec=30,
)))
```

`url` is the page where the socket comes up; `warmup_url` is the address to step away to when the browser is already standing on `url` (the code's own 8 s pause after it is the warmup); `click_selector` clicks a button instead of navigating; `session_id` reuses a ready session; `storage_state` supplies a login for the temporary session; `wait_sec` bounds the wait (1–120, default 30).

## 3. How it works

The handler opens a session named `ws-capture` if `session_id` is empty, installs a listener for `websocket` events, navigates (60 s for `domcontentloaded`) or clicks `click_selector` (20 s; a failed click is logged, not reported), and polls every half second until the first socket appears — then waits two more seconds so the neighbouring sockets come up too. It returns up to ten addresses as `{sockets, session_id}`; for a temporary session `session_id` comes back empty. The listener captures the URL; the page is not held open. The handler never closes a caller-supplied session; an unknown one answers 404, a full pool 409, a page that did not open 502.

When the browser already stands on the target address — the hash and a trailing slash not counted — the handler first leaves to `warmup_url` or `about:blank`, waits 8 s and comes back: the same address is not reloaded, and a socket that is already up does not announce itself a second time.

## 4. Known problems

- **The socket may appear after the page looks ready.** A chat module connects later; the default wait is thirty seconds.
- **Stepping away can cost the login.** A single-page application keeps its session in the page's memory: entering the main page — `about:blank` above all — remounts it, and the chat does not open after that. The departure happens only when the browser is already on the target address, and it is the reason a capture that comes back empty is often a warm-page problem, not a wrong address.
- **Some sites open the chat only by click.** Use `click_selector`; a direct URL may show a static page without a socket.
- **The URL can contain a session token.** Treat the answer as a secret; do not paste it into a report or a public page.
- **A login may be needed.** Pass `storage_state` from a saved login (`browser_cookie_state_save`); a temporary session without it sees the logged-out page.
- **A caller-supplied session is not closed.** The caller owns it; close it when the work is done.
- **The result is a list, not one address.** Analytics and chat can both open sockets; choose by URL and purpose.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e961d2c2
browser_ws    dc1fd8b6
-->
