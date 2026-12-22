# browser_view — stream a live session and take input back

> A session can be watched and driven by a person: frames go out over a websocket, mouse and keyboard events come back, and an inspector or recorder can attach to the same page.

Search: live browser session window frames, stream a page and send input, live view websocket, record human browser actions, inspect a page element for a selector

## 1. Purpose

`browser_view` is the live window: `browser_view` streams frames and receives input, `browser_view_input` turns client messages into real page events, `browser_thumb` serves a cached thumbnail, `browser_inspect` queues elements picked in the window and `browser_record` records a person's actions as scenario steps.

Use it when a person must see and touch the page, or when a walkthrough is easier to demonstrate than to describe.

## 2. Commands

The window is a service websocket; the handles are Python/ASGI:

```python
from browser_.browser_view import browser_view_socket
from browser_.browser_view_input import browser_view_input_apply, browser_view_input_url
from browser_.browser_thumb import browser_thumb_get
from browser_.browser_inspect import browser_inspect_set, browser_inspect_queue
from browser_.browser_record import browser_record_start_post, browser_record_get

await browser_view_socket(websocket, session_id, token)
thumb = await browser_thumb_get(session_id, fresh=True)
await browser_inspect_set(entry, True)
queue = browser_inspect_queue(entry)
await browser_record_start_post(session_id, data)
state = await browser_record_get(session_id)
```

The websocket carries frames from the container and input events into it. `browser_view_input_url` normalizes an address typed into the window bar.

## 3. How it works

Frames come from a CDP screencast (`Page.startScreencast`): Chromium sends a JPEG when the page changes and stays silent while it is still. Input goes through `page.mouse` and `page.keyboard`, not through `element.click()`, so hover, focus, drag and `isTrusted` handlers work like a person's. The window looks at one page at a time; a session can have child pages, and the current tab can switch.

`browser_thumb` caches the session thumbnail; `browser_thumb_forget` drops it when a session is killed. `browser_inspect` sets a mode on all session pages and puts picked elements into a queue. `browser_record` installs listeners once per session (`add_init_script` plus `expose_binding`) and a Python flag decides whether events become steps; the selector comes from `browser_selector`, the same algorithm as the snapshot. The selector preference order is `id`, `data-testid`, `name`, `aria-label`, `placeholder`, other `data-*`, a class without digits or state classes, and only at the end the tag; `div:nth-child(3)` is never emitted because an insertion higher in the tree would make it click the wrong place. When nothing unambiguous exists, the selector is empty and the author takes a parent instead of receiving a false address.

## 4. Known problems

- **A still page sends one frame and then nothing.** Waiting for three frames on a static page hangs; that is the screencast working as designed.
- **Only the current tab streams.** A child window is not shown until it becomes the active tab.
- **A recording listener cannot be removed.** Playwright cannot remove an init script or a binding; the module installs them once and drops extra events in Python.
- **A recorded step is a draft.** The selector matches the snapshot algorithm, but the person's click may be a mistake; review the steps before saving.
- **An open session must be closed.** The live window does not make an abandoned session safe; close it after use.
- **The inspector queue is per session.** It dies with the session and is not persisted.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ecd93f60
browser_inspect ee4d7f57  unverified
browser_record cf779282  unverified
browser_thumb 63d35b04  unverified
browser_view  73210dac  unverified
browser_view_input 5a803429  unverified
-->
