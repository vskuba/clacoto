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
from browser_.browser_ws import BrowserWsCapture, browser_ws_capture_post

answer = asyncio.run(browser_ws_capture_post(BrowserWsCapture(
    url='https://chat.example/',
    warmup_url='',
    click_selector='',
    wait_sec=30,
)))
```

`url` is the page where the socket comes up; `warmup_url` is opened first when a direct navigation does not start the chat; `click_selector` clicks a button instead of navigating; `session_id` reuses a ready session; `storage_state` supplies a login for the temporary session; `wait_sec` bounds the wait (1–120).

## 3. How it works

The handler opens a session if `session_id` is empty, installs a listener for `websocket` events, optionally opens the warmup page and navigates or clicks, waits until the requested number of sockets appears or the wait expires, and returns up to ten addresses. The listener captures the URL; the page is not held open. The handler never closes a caller-supplied session.

## 4. Known problems

- **The socket may appear after the page looks ready.** A chat module connects later; the default wait is thirty seconds and `warmup_url` exists for pages that need a warm path.
- **Some sites open the chat only by click.** Use `click_selector`; a direct URL may show a static page without a socket.
- **The URL can contain a session token.** Treat the answer as a secret; do not paste it into a report or a public page.
- **A login may be needed.** Pass `storage_state` from a saved login (`browser_cookie_state_save`); a temporary session without it sees the logged-out page.
- **A caller-supplied session is not closed.** The caller owns it; close it when the work is done.
- **The result is a list, not one address.** Analytics and chat can both open sockets; choose by URL and purpose.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          96824b74
browser_ws    dc1fd8b6  unverified
-->
