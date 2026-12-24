# browser_view — stream a live session and take input back

> A session can be watched and driven by a person: frames go out over a websocket, mouse and keyboard events come back, and an inspector or recorder can attach to the same page.

Search: live browser session window frames, stream a page and send input, live view websocket, record human browser actions, inspect a page element for a selector

## 1. Purpose

`browser_view` is the live window: `browser_view` streams frames and receives input, `browser_view_input` turns client messages into real page events, `browser_thumb` serves a cached thumbnail, `browser_inspect` queues elements picked in the window and `browser_record` records a person's actions as scenario steps.

Use it when a person must see and touch the page, or when a walkthrough is easier to demonstrate than to describe.

## 2. Commands

The window is a service websocket; the handles are Python/ASGI:

```python
from clacoto_tools.browser.browser_view import browser_view_socket
from clacoto_tools.browser.browser_view_input import browser_view_input_apply, browser_view_input_url
from clacoto_tools.browser.browser_thumb import browser_thumb_get
from clacoto_tools.browser.browser_inspect import browser_inspect_set, browser_inspect_queue
from clacoto_tools.browser.browser_record import browser_record_start_post, browser_record_get

await browser_view_socket(websocket, session_id, token)
thumb = await browser_thumb_get(session_id, fresh=True)
await browser_inspect_set(entry, True)
queue = browser_inspect_queue(entry)
await browser_record_start_post(session_id, data)
state = await browser_record_get(session_id)
```

The window is the websocket `/browser/view/{session_id}`; the token goes in the `X-Browser-Token` header or the `?token=` parameter (a browser's `new WebSocket()` cannot set headers), and a wrong token or a lost session closes the socket with 4401 or 4404 rather than silently. Out go `frame`, `tabs`, `clipboard`, `inspect` and `error` messages; in come `mouse`, `wheel`, `key`, `text`, `paste`, `goto`, `back`, `forward`, `reload`, `tab`, `tab_close`, `copy` and `inspect`. `browser_view_input_url` normalizes an address typed into the window bar: a missing scheme becomes `https://`, where the REST handlers reject such a request outright — a program's typo must not be guessed away, a person's “example.com” is deliberate.

## 3. How it works

Frames come from a CDP screencast (`Page.startScreencast`): Chromium sends a JPEG — quality 60, at most 1280×800 — when the page changes and stays silent while it is still. Every frame, dropped or not, is acknowledged: Chromium keeps one frame in flight and without the acknowledgment falls silent forever. The out queue holds two frames, so a slow client loses the middle of the tape and shows the current picture. Input goes through `page.mouse` and `page.keyboard`, not through `element.click()`, so hover, focus, drag and `isTrusted` handlers work like a person's. A click arrives as fractions of the width and height (0..1) and is scaled by the last frame's `deviceWidth`/`deviceHeight`; until the first frame the window's own 1280×800 is used. A paste is inserted with one input event, capped at 100 000 characters, because a page's clipboard is its own and empty — the text comes with the message. A navigation typed into the bar waits 30 s for `domcontentloaded`. The window looks at one page at a time; a session can have child pages, and the current tab can switch — the tab list carries addresses only, never titles, because `page.title()` is a call into the page and a busy site would hold the window waiting. A failed action answers with one `error` line, cut to 200 characters, and does not close the window: closing the first tab is refused, since it is the session itself.

`browser_thumb` takes one frame of the whole window, downscaled (0.4) rather than cropped — a 520×325 corner of a 1280×800 page is unrecognizable — at JPEG quality 45, and holds it 30 s per session; the shot waits 5 s at most and comes back as a `data:` string, because proxies in front of the container carry JSON and the status code as is. A failed shot is not an error for the caller: the previous frame is handed back with `error` filled, a closed page answers `page is closed`, and only an unknown session raises `KeyError`. `browser_thumb_forget` drops it when a session is killed.

`browser_inspect` sets a mode on all session pages — the flag also lives in Python, because a foreign-origin popup has its own `sessionStorage` — and puts picked elements into a queue of eight that drops the oldest. In this mode a click is intercepted, not pressed: picking a link must not carry the page away before the person read its selector. Along with the stable selector the page offers up to six variants (text of its own, an edge of a list, a path through ancestors), each with how many elements it matches: 1 is fit for a step, 0 means it matches nothing, -1 that the browser cannot parse it; the markup is cut to 2000 characters.

`browser_record` installs listeners once per session (`add_init_script` plus `expose_binding`) and a Python flag decides whether events become steps; the selector comes from `browser_selector`, the same algorithm as the snapshot. The preference order is `#id`, `data-testid` (also `data-test`, `data-qa`), `name`, `aria-label`, `placeholder`, `input[type]`, other `data-*`, a class without digits or state classes, and only at the end the bare tag; an index selector such as `div:nth-child(3)` is never issued, because an insertion higher in the tree would make it click the wrong place. When nothing unambiguous exists, the selector is empty and the author takes a parent instead of receiving a false address. A recording collects `click`, `fill`, `select`, `press` (Enter and Escape) and `goto`; a password field is recorded as `{{password}}`, a step whose value came out empty is thrown out whole so one erased field cannot fail the schema check, consecutive typing into one field keeps only the last value, and a submit-by-Enter keeps the button click instead of the key. The start address is prepended as a `goto` when the first step is not one, and the recording stops growing at the scenario's step cap with `limit_hit` set.

## 4. Known problems

- **A still page sends one frame and then nothing.** Waiting for three frames on a static page hangs; that is the screencast working as designed.
- **Only the current tab streams.** A child window is not shown until it becomes the active tab.
- **A recording listener cannot be removed.** Playwright cannot remove an init script or a binding; the module installs them once and drops extra events in Python.
- **A recorded step is a draft.** The selector matches the snapshot algorithm, but the person's click may be a mistake; review the steps before saving.
- **An open session must be closed.** The live window does not make an abandoned session safe; close it after use.
- **The inspector queue is per session.** It dies with the session and is not persisted.
- **A recording answers 409 twice** — starting while one runs, stopping when none — 502 when the listeners did not install, and a step cap reached shows `limit_hit` rather than an error. Stopping without steps is not an error: the person may have navigated only.
- **A typed address is recorded as typed.** The recorder notes the address the person entered, not the final one after redirects — where it throws on a run is the site's business.
- **A thumbnail costs a full page render.** That is why it is never taken on the session-list refresh: only when a card is shown, and anew by the card's button (`fresh=True`).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          218d8cf5
browser_inspect ee4d7f57
browser_record cf779282
browser_thumb 63d35b04
browser_view  73210dac
browser_view_input 5a803429
-->
