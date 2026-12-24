# browser_page — ask a live page for text, a frame, changes and errors

> A live session answers five different questions: what is written here, how it looks, what changed, why a step failed, and what login the page holds. None of them replaces the others.

Search: read visible text from a live page, capture a page element as image, watch dom changes on a page, collect page console errors

## 1. Purpose

`browser_page` covers the handles over an already living session: `browser_read` (visible text with structure), `browser_snapshot` (accessibility tree with selectors), `browser_capture` (frame or PDF as a data string), `browser_watch` (DOM observer) and `browser_console` (page journal).

Use it after a session exists and is logged in. A one-off page by URL belongs to `web_shot` or `web_probe`; a page in a person's Chrome belongs to `browser_tab`.

## 2. Commands

The modules are plain Python and are called from a scenario, a script or an HTTP handle:

```python
from clacoto_tools.browser.browser_read import browser_read_page
from clacoto_tools.browser.browser_capture import browser_capture_shot, browser_capture_pdf
from clacoto_tools.browser.browser_snapshot import browser_snapshot_take
from clacoto_tools.browser.browser_watch import browser_watch_start, browser_watch_take, browser_watch_stop
from clacoto_tools.browser.browser_console import browser_console_session_start, browser_console_rows, browser_console_session_stop

text = await browser_read_page(page, selector='main', links=True, limit=8000)
frame = await browser_capture_shot(page, selector='.card', full_page=False)
pdf = await browser_capture_pdf(page, landscape=True)
tree = await browser_snapshot_take(url='https://example.com', selector='body')
watch = await browser_watch_start(entry, selector='.chat-list', attributes=False)
new_rows = browser_watch_take(entry, clear=True)
watch_stop = await browser_watch_stop(entry)
journal = browser_console_session_start(entry, text_filter='', limit=500)
errors = browser_console_rows(journal, text_filter='', kinds='error,pageerror')
browser_console_session_stop(entry)
```

The HTTP handles live in `browser_api_page` (`/browser/session/{id}/read`, `/capture`, `/pdf`, `/watch/*`, `/console/*`); the snapshot handle is its own, `POST /browser/snapshot`. Their codes are about the request — 404 a session is gone, 422 the request, 409 the page is closed, 502 the page did not open — while a page failure inside a call returns 200 with an `error` field. The session journal lives in the session record, so it is stopped by the **entry**, not by the state the start returned.

## 3. How it works

`browser_read` walks the page inside the browser and keeps headings as `##`, list items as `- ` and field values; hidden templates, menus and password values are dropped — a password field comes out as `[label: ***]`. The walk is manual, not `innerText`, because the latter gives a flat sheet where a heading is indistinguishable from a paragraph. Narrow the root (`main`, `.chat`) instead of trimming by character count, and note that a root which matches nothing silently reads the whole page. A page that navigated mid-walk gives empty text and a reason in `error`, not an exception. `browser_snapshot` is the accessibility tree, which answers “what to click here”, not “what is written here”; the HTML route is hundreds of kilobytes of markup and is not the text for a model.

`browser_snapshot` returns the accessibility tree with `ref` links and computed selectors: selectors are computed for the 60 first interactive elements, and where an element has no usable attribute the fallback is `role=…[name="…"]`, erased when it matches anything but one element. A `ref` is valid until the next navigation — into a saved scenario only the selector goes. The tree is cut at 20 000 characters, top first. `browser_capture` returns a `data:` string: a selector crop at natural size, a full-page shot with scrolling, or a PDF whose text stays text; frames are JPEG (quality 70), because a PNG of the same shot weighs five times more and fits a vision-model request five times worse. A crop and `full_page` do not combine, a frame that never came is an empty image plus `error`, and a full-page shot is capped at 8000 px of height, keeping the top. Every snapshot costs a full render and is not cached; the pool's thumbnail — the cached, downscaled picture of the whole window — belongs to `browser_thumb`, not here. PDF works only in headless mode; a regular window returns a refusal in the error field. Before a full-page frame, sticky elements are made static and floating ones hidden — Playwright stitches such a shot out of scrolled pieces, and a sticky header would otherwise be pasted into the middle of the page. A floating block is left alone when it is large (over a third of the window's height and a quarter of its width) or says `role=dialog`/`aria-modal`: that is a modal window, and hiding it would hand over a frame of the page underneath. The styles are given back even when the frame failed.

`browser_watch` installs a `MutationObserver` in the page and flushes changes in batches — one click can birth dozens of mutations and a live chat hundreds per minute. A batch is sent every `BROWSER_WATCH_FLUSH_MS` (300 ms by default), not one message per mutation, and carries at most 50 changes, so a redraw of a whole list arrives as one batch. Records accumulate on the Python side so they survive a navigation; the setting itself lies in `sessionStorage`, so a page reached by a link switches the watching on again by itself, and a window that popped up is armed by the session. Starting again means watching anew: the old watcher is removed and the records are zeroed. A poll keeps 500 records and drops the oldest into `dropped`. Taken records are erased by default: a poll asks “what is new”, not “what was there in total”. Attributes are not counted by default (mouse movement changes `class`), empty insertions are not recorded, and a record carries a place mark (a tag with a pair of classes) rather than a unique selector. The observation root must exist before the observer starts, and a narrow root (`.chat-list`, not `body`) keeps animation and tooltips out. `browser_console` records `console` (what the page printed), `pageerror` (an uncaught exception — the most valuable row) and `requestfailed` (the request did not happen, unlike a 500); the run journal and the session journal are separate, and a session journal covers all pages and windows opened later. A journal holds 300 records, drops the oldest into `dropped`, cuts a message at 1000 characters and never takes the `debug` and `trace` types, which print in a loop. Text and kind filters run over what was collected.

## 4. Known problems

- **A live page is not the same as a fresh URL.** These calls need a session; they do not navigate and do not create one. The exception is `browser_snapshot`: without a session it opens a temporary one and closes it after, and with a session it **navigates** that session's page to the `url` it was given — so pass a `url` only when you meant to move someone's window.
- **PDF works only in headless mode.** A regular window returns a refusal in the error field.
- **A hidden element is not in the text.** That is intentional; if the model must know about a template, the page is the wrong source.
- **A password is never shown.** `browser_read` drops the value of a password field before it reaches a model or a journal.
- **The watcher root must be narrow.** Watching `body` catches every animation and mouse-over class; leave attributes off unless they carry meaning.
- **Taken records are erased by default.** `browser_watch_take(clear=True)` returns what is new; ask with `clear=False` when the same batch will be read twice.
- **A page error is the most valuable console row.** A scenario that clicks through a broken page usually fails at the next step; collect `pageerror` before blaming the selector.
- **A message usually has no stable selector.** Dozens of rows share a class; the observer marks the place with a tag and classes instead of a unique selector.
- **An observer started before the markup is parsed has nowhere to hang.** Wait for the root, or the observation silently does not survive a reload.
- **A run journal and a session journal must not share records.** A shared registry would let the run carry away the records the person was watching.
- **An expired cookie gives “you are not logged in”.** Check `browser_cookie_expiry` and the earliest cookie before blaming the page.
- **A still page does not stream frames.** The live window (`browser_view`) sends one frame and waits for a change; do not wait for a fixed frame count.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          44f6a6ee
browser_capture c553230a
browser_console db126338
browser_read  0d0eeca1
browser_snapshot 13f11b48
browser_watch d0fa2fb1
-->
