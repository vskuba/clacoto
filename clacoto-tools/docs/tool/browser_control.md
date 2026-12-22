# Browser Control — a browser as a separate long-lived service

> One Chromium per process, a session is an isolated context, the registry is in memory. The service
> is started separately from the application, because pages must live for weeks, while the
> application is restarted on every code edit. The service has no database and never will.

The module is `browser` (`clacoto_tools/browser`). The project keeps only the entry point: start
Chromium in lifespan and enable one router (section 4). Scenarios — `tool/browser_scenario.md`,
questions about an open page — `tool/browser_page.md`.

⚠️ **First check whether you need the service at all.** Two neighbors live nearby, and they are cheaper:

| Task | Who |
|--------|------|
| take a frame of a page by URL, ask it for numbers, run its inline script | `tool/web_shot.md` — headless Chrome with flags, no sessions and pool |
| keep an **already obtained** session alive with timer-driven requests | `tool/http_heartbeat.md` — a shared client, cookie per request, ~5 KB per session |
| log in, walk a site for weeks, watch a page, run scenarios | this file |

The one sign for "here": **the page must outlive the request**. Everything else goes to the neighbors.

## 1. Why a separate process

The application and the browser have incompatible life rhythms. The application is restarted on
every `.py` edit — that is the norm of development. A page waiting for a message in someone else's
chat will not survive someone else's restart: the session breaks, the authorization drops, the DOM observer
dies silently.

Hence the consequence that is forgotten: **an edit in `browser_` requires a restart of the
browser service and kills all its sessions.** An edit in the rest of the code does not touch it.

A separate **language** is not needed here, although DOM observers and selectors are
JavaScript. JS runs inside the page, Playwright only delivers it there.
Node next to Python would give a second access layer to the database, configuration and LLM — and nothing more.

## 2. A session is a context, not a browser

| What | Cost | What it isolates |
|-----|------|---------------|
| Chromium process | ~150 MB | everything |
| `BrowserContext` (session) | a few MB | cookies, localStorage, cache |
| open page | 15–150 MB | nothing |

You pay not for sessions but for **open pages**, so the limit sits on them
(`BROWSER_POOL_SESSION_LIMIT`, the `BROWSER_SESSION_LIMIT` variable). Measure with the
sessions list handle: it also returns memory (`browser_memory`), counting two different numbers:

- **container memory** (cgroup) — this is the one that hits the limit and kills the process by OOM;
- **PSS of the Chromium processes** — with a fair share of shared memory. RSS lies by half here:
  renderers share one code and data, while RSS counts them whole for each.

The limit works both ways. A session nobody has touched for a long time
(`BROWSER_SESSION_IDLE_MIN`, 60 minutes by default, 0 — never close) is closed by the pool itself
by a sweep living next to `browser_pool_start`; when hitting the limit — it evicts the one that
has been idle the longest without touches, and a refusal remains only when everything is busy with work or
listeners. A needed session is not at risk: a navigation, a run step, a live window and any request
to the session count as touches and restart the clock. Without the rule, tabs that survived
runs stand at double price: they keep a form "online" on a site as long as you like
and, spreading over the pool, hang all scenarios with the phrase "session limit
exhausted" — until manual cleanup.

**The session registry lives in the process memory, not in a database.** The service fell — the sessions are no
longer there, and a row in the database would lie until the first cleanup. Hence the conclusion about login: to
survive a restart, it is saved as a file (`tool/browser_page.md`, the section about login).

⚠ **A session record is a shared notebook.** Besides the page and the context, an
action record, the inspector, the DOM observer and the console journal put their
state into it. This way the state goes out with the session on its own and does not start a second registry that would have to be
synchronized. The neighbors must not take keys at random — the names are listed in
the pool's docstring.

## 2.1 ⚠⚠ The browser by default declares itself a robot

Headless Chromium sets `navigator.webdriver = true` and tells nobody about it.
A site's defense reads one property — and then neither the fingerprint nor the proxy
matters anymore. The price is named in the layer itself (`x11_fingerprint_eval`): "a dumb
captcha refusal without an error". Measured on a live installation: thirty orders went through,
the thirty-first got a captcha.

It is cured by a **launch** flag — `--disable-blink-features=AutomationControlled` in
`BROWSER_POOL_LAUNCH_ARGS`.

⚠⚠ A launch flag, not a context flag: it applies to the whole browser, and for
it to take effect **the container must be restarted**. Opening a new session
is not enough, and it looks as if the edit did not work.

### What else gives away automation — and what has been done about it

The rest is fitted by a context script (`_pool_mask`), which is installed before
the first page:

| Trait | Was | Now |
|---|---|---|
| `navigator.webdriver` | `true` | `false` (by the launch flag) |
| `window.chrome` | absent | present |
| `navigator.plugins` | empty | five entries |
| `navigator.platform` | `Linux x86_64` with an "Android" UA | derived from the UA |

⚠⚠ The mask is installed **only together with `user_agent`**. A session without the substitution
presents itself honestly — Chromium on Linux, `platform` answers for it, and
there is no contradiction. Assign it "Win32" — a contradiction appears where there was none,
and the mask works against itself.

⚠ `platform` is derived from the UA, not set by an argument: two independent sources
of one fact diverge, it is a matter of time, and the price of divergence here is exactly
the one we are curing.

### ⚠⚠ Fingerprint headers are not the whole set, but its universal half

The browser profile (`useragent_headers`) is taken from the **navigation**, and half
of the set makes sense only for it: `Accept: text/html,…`, `Sec-Fetch-Dest:
document`, `Sec-Fetch-Mode: navigate`, `Upgrade-Insecure-Requests`. But
Playwright's `extra_http_headers` hangs on the **context** — meaning on every
page request: styles, scripts, images, XHR.

`Sec-Fetch-*` breaks this, and breaks it **inside the browser**, not on the server:
Chromium counts them as its own and does not send a subrequest with manually set ones at all.
Measured on a local server, one header at a time (a page with a style and a
script):

| In `extra_http_headers` | What reached the server |
|---|---|
| `Sec-Fetch-Dest: document` | only the page; the style and script — `net::ERR_INVALID_ARGUMENT` |
| `Sec-Fetch-Mode: navigate` | the same |
| `Accept: text/html,…` | everything |
| `Upgrade-Insecure-Requests: 1` | everything |

⚠⚠ **This is invisible in the server log** — the request was never on the network. From outside
it looks like this: the page opened, the markup is in place, elements are found, clicks
go through — and do nothing, because the handlers are not bound. Measured on a
live store: 4 requests (only images) and an empty cart against 18 requests
and `POST checkout/cart/add 200`. The scenario failed honestly at the form step, and
the mobile layout looked guilty.

Cured by a filter at the pool's entrance (`_pool_headers`): `Sec-Fetch-*`,
`Accept`, `Upgrade-Insecure-Requests` and `User-Agent` are dropped (it has its own argument
of the context). `Accept-Language` and `Sec-CH-UA*` remain — in them the whole meaning
of the substitution, and they make sense on any request.

⚠ No loss: `Sec-Fetch-*` is set by Chromium itself, and correctly —
`document`/`navigate` on the page, `style`/`no-cors` on a style. The full set
is still needed by whoever walks **without a browser** (`http_`, `web_peek`): there
every request is a navigation.

### ⚠ What this does NOT close

Canvas, WebGL (`--disable-gpu` gives `SwiftShader`), the font set,
`hardwareConcurrency`, `deviceMemory` — all of these are properties of the **process**, and
the Chromium process is one for all sessions. Substituting context properties does not
share them: you need either a separate process per fingerprint, or a real GPU.

⚠ You must check with **a probe on your own page**, not the container handle: it has no
`eval`, and a page reporting about itself with an image load is the cheapest honest
way (`x11_fingerprint_eval` gives a ready expression).

## 3. The service has no database

The scenario arrives in the request body, the trace leaves as the response; the application
stores and journals them, and the pool already has the application's database. A second database consumer would give the browser
coherence where it deliberately has none: **a fallen database must not drop live
pages.**

From the same follows whose code goes where: the steps schema lies in the common layer and is read by both
sides (one schema for two, not two copies), while tables, permissions and journal — in the project.

## 4. What the project connects

```python
from browser_.browser_pool import browser_pool_start, browser_pool_stop
from browser_.browser_router import router as browser_router
```

One router for the whole service. The set of handles is the common layer's business: a new ability added
there appears in all projects without editing their entry points. The flip side —
**adding a handle, you add it to everyone**, including those who do not know about it.

Exactly three project things remain at the entry point: the service name, journal initialization and
raising Chromium for the lifetime of the process.

## 5. Access and response codes

The port is published on the loopback address and only for debugging: the service talks to the application over
the internal network. The token (`BROWSER_API_TOKEN`) enables header checking on all
routes, **except the liveness check** — the container's healthcheck looks at it, and
there is nowhere to slip headers to it.

| Code | When |
|-----|-------|
| `404` | no such session |
| `409` | the session limit is exhausted or the session's page is closed |
| `422` | the input schema did not pass |
| `502` | the page did not open: timeout, dead host, break |
| `200` + `error` | a **content** failure: the snapshot did not shoot, the text did not read |

The last line is a rule, not an exception: a snapshot and text are asked exactly when
something is wrong with the page, and a 500 would take away the only way to look at it.

**The address is accepted only with a scheme** (`http://`, `https://`). The address bar of a live
window, on the contrary, forgives it: there a human types the address, and in REST a program sends it, and
a guessed `https://` would hide its typo.

## 6. The live window

Frames come from a CDP screencast, not a screenshot loop: Chromium sends the JPEG itself and only
when the picture changed. Hence the main property of the stream: **a still page gives
exactly one frame and goes silent** — forever, until nothing happens on it. A check
of the "wait for three frames" kind on a static page will hang, and this is correct behavior.

Input comes back as real mouse and keyboard events, not `element.click()`:
the page must not tell the observer from a human. This is how hover, focus,
dragging and handlers that look at `isTrusted` work.

**Coordinates are fractions (0..1), not pixels.** The client draws the picture at an arbitrary size
and does not know what Chromium squeezed it to under its limit; the reverse recalculation is done by the metadata
of the last frame.

**A foreign Chromium has its own clipboard, and it is empty.** `Control+v`, passed by the key,
will paste nothing there: what a human copied locally never reached that browser.
Therefore the exchange goes as text over the socket in both directions.

## 7. A selector is computed by one algorithm for all

A selector for a step is needed by three: the page snapshot for the model, the record of actions done by a human, and
the live window's inspector. The algorithm is therefore one (`browser_selector`), as a JavaScript
string, and runs **inside the page**: the "how many elements matched" check — this is
`querySelectorAll`, and each candidate would cost a separate trip to the browser.

The preference order — from long-lived to fragile: `id`, `data-testid`, `name`,
`aria-label`, `placeholder`, other `data-*`, a class without digits and without state classes, and
only at the end the tag.

❌ `div:nth-child(3)` — never emitted: it breaks from any insertion higher up the tree, and a
scenario on it silently starts clicking the wrong place.
✅ an empty string if nothing unambiguous is there — the author will see that the element is not
addressed, and will take a parent.

Showing a human one selector while writing another into the scenario — a sure way to fix the
scenario blindly.

## 8. Scripts are installed into the page once per session

The action record, the inspector and the DOM observer work the same way: the binding
(`expose_binding`) and the init script (`add_init_script`) are installed **once**, because
Playwright cannot remove them. "On or not" is decided by a flag on the Python side.

Two things follow from this, on which people trip:

1. **Already opened pages did not get the init script** — they are armed by a separate
   `evaluate`, otherwise the mode would work only from the next navigation on.
2. **A session has more than one page.** The site opens child windows, the live window itself
   switches to a popped-up one, and the human is already looking at it. Therefore the mode is enabled on
   all pages of the context, and a subscription to page appearance catches those that popped up
   later. Relying on `sessionStorage` here is not allowed: a window of a foreign origin has its own
   storage, it inherits nothing from the parent.

## 9. A one-off action — by command, not by service

The module has a CLI (`python3 -m clacoto_tools.browser.browser`): open a page and get from it
text, a tree with selectors, a snapshot, a PDF, or run a scenario from a file. The session there is
temporary and its own — its own Chromium is raised and shut down at the end; a running service
the command does not touch and its sessions it does not see.

Creating a session over HTTP for the question "what is written on this page" costs more than the
question itself.

## Login from the project side

Two entrances into one HTTP-API, by transport:

* `browser_upstream_request` — asynchronous, for the panel: `httpx`, token from
  `.env`, a foreign response code is carried over by `HTTPException` as-is;
* `browser_http` (`call`/`open`/`goto`/`read`/`wait`/`capture`/`close`) —
  synchronous on stdlib, for shell and suites: no asyncio, no fastapi; the address
  with which a session was created is remembered after it (`base` on `open` — when
  `.env` is not yours, for example from a host it is a forwarded port, not a docker name).

`browser_http_wait` waits for a sign in the text, not a guess pause: pages with
JS rendering arrive empty, the answer is drawn in over seconds. A session created
for a task is shut down in `finally` — hanging tabs here are the same
eaten pool places as in the pitfalls below.

## Pitfalls

1. **An edit in `browser_` without a service restart** — the code is old, sessions are live, the behavior
   cannot be explained
2. **A session left after a failed navigation** — the place in the pool is eaten until
   restart; the pool shuts such a one down itself and answers 502 (it was: 500 and an unclosed tab)
3. **The session registry in a database** — a row lives longer than the session and lies until the first cleanup
4. **Waiting for frames from a still page** — there will be none; the check hangs until timeout
5. **A listener left on a reusable session** — the next owner gets
   foreign records, and the list grows without bound
6. **Init script only on the first page** — in a popped-up window the mode does not work, and
   the pass is often shown exactly in it
7. **`element.click()` instead of real input** — hover, focus and
   `isTrusted` checks do not fire
8. **Pixels instead of fractions in coordinates** — the click slides by the amount of the frame's compression
9. **Navigation headers on the context** — `Sec-Fetch-*` in `extra_http_headers`
   kill styles and scripts inside the browser (`net::ERR_INVALID_ARGUMENT`), the server log is
   empty, and it looks like a broken layout (§2.1)