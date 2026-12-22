# browser_page — ask a live page for text, a frame, changes and errors

> A live session answers five different questions: what is written here, how it looks, what changed, why a step failed, and what login the page holds. None of them replaces the others.

Search: read visible text from a live page, capture a page element as image, watch dom changes on a page, collect page console errors

## 1. Purpose

`browser_page` covers the handles over an already living session: `browser_read` (visible text with structure), `browser_snapshot` (accessibility tree with selectors), `browser_capture` (frame or PDF as a data string), `browser_watch` (DOM observer) and `browser_console` (page journal).

Use it after a session exists and is logged in. A one-off page by URL belongs to `web_shot` or `web_probe`; a page in a person's Chrome belongs to `browser_tab`.

## 2. Commands

The modules are plain Python and are called from a scenario, a script or an HTTP handle:

```python
from browser_.browser_read import browser_read_page
from browser_.browser_capture import browser_capture_shot, browser_capture_pdf
from browser_.browser_watch import browser_watch_start, browser_watch_take, browser_watch_stop
from browser_.browser_console import browser_console_session_start, browser_console_rows, browser_console_session_stop

text = await browser_read_page(page, selector='main', links=True, limit=8000)
frame = await browser_capture_shot(page, selector='.card', full_page=False)
pdf = await browser_capture_pdf(page, landscape=True)
watch = await browser_watch_start(entry, selector='.chat-list', attributes=False)
new_rows = browser_watch_take(entry, clear=True)
watch_stop = await browser_watch_stop(entry)
journal = browser_console_session_start(entry, text_filter='', limit=500)
errors = browser_console_rows(journal, text_filter='', kinds='error,pageerror')
browser_console_session_stop(journal)
```

The HTTP handles live in `browser_api_page`; their request codes are about the request, while a page failure returns 200 with an `error` field.

## 3. How it works

`browser_read` walks the page inside the browser and keeps headings as `##`, list items as `- ` and field values; hidden templates, menus and password values are dropped. The walk is manual, not `innerText`, because the latter gives a flat sheet where a heading is indistinguishable from a paragraph. Narrow the root (`main`, `.chat`) instead of trimming by character count. `browser_snapshot` is the accessibility tree, which answers “what to click here”, not “what is written here”; the HTML route is hundreds of kilobytes of markup and is not the text for a model.

`browser_snapshot` returns the accessibility tree with `ref` links and computed selectors. `browser_capture` returns a `data:` string: a pool thumbnail of the whole window (cached, downscaled), a selector crop at natural size, a full-page shot with scrolling, or a PDF whose text stays text. Every snapshot costs a full render; the thumbnail is cached and never shot on its own, while per-task snapshots are not cached. PDF works only in headless mode; a regular window returns a refusal in the error field.

`browser_watch` installs a `MutationObserver` in the page and flushes changes in batches — one click can birth dozens of mutations and a live chat hundreds per minute. A batch is sent every `BROWSER_WATCH_FLUSH_MS` (300 ms by default), not one message per mutation. Records accumulate on the Python side so they survive a navigation, and taken records are erased by default: a poll asks “what is new”, not “what was there in total”. Attributes are not counted by default (mouse movement changes `class`), empty insertions are not recorded, and a record carries a place mark (a tag with a pair of classes) rather than a unique selector. The observation root must exist before the observer starts, and a narrow root (`.chat-list`, not `body`) keeps animation and tooltips out. `browser_console` records `console` (what the page printed), `pageerror` (an uncaught exception — the most valuable row) and `requestfailed` (the request did not happen, unlike a 500); the run journal and the session journal are separate, and a session journal covers all pages and windows opened later. Text and kind filters run over what was collected.

## 4. Known problems

- **A live page is not the same as a fresh URL.** These calls need a session; they do not navigate and do not create one.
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
page          e02af970
browser_capture c553230a  unverified
browser_console db126338  unverified
browser_read  0d0eeca1  unverified
browser_snapshot 13f11b48  unverified
browser_watch d0fa2fb1  unverified
-->
