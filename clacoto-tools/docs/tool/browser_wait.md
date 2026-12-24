# browser_wait — wait for a sign, not for the clock

> A fixed pause is always wrong: wasted on a fast page, too short on a slow one. `browser_wait` waits for the DOM to stop changing, the network to go quiet, or a text to appear.

Search: wait for dom to stop changing, wait for network idle, wait for text on a page, condition based browser wait

## 1. Purpose

`browser_wait` gives three end signs: `browser_wait_dom_stable` (the DOM stopped changing), `browser_wait_network_idle` (the page stopped asking the server) and `browser_wait_text` (a text appeared, optionally inside a selector). Each waits for a window of silence rather than an event; the load event can fire while the list is still empty.

Use it instead of `wait_ms` in a scenario or a script, and before a capture when the page renders after load.

## 2. Commands

```python
from clacoto_tools.browser.browser_wait import (
    browser_wait_dom_stable, browser_wait_network_idle, browser_wait_text,
)

stable = await browser_wait_dom_stable(page, quiet_ms=500, timeout_ms=10000)
network = await browser_wait_network_idle(page, quiet_ms=500, timeout_ms=10000)
seen = await browser_wait_text(page, 'Saved', selector='main', timeout_ms=8000)
```

`browser_wait_dom_stable` returns `{waited_ms, mutations, calm}`, `browser_wait_network_idle` returns `{waited_ms, requests, idle}`, `browser_wait_text` returns `True` or raises. The quiet window is 500 ms and the cap 10 s by default; both are arguments.

## 3. How it works

The DOM wait installs a `MutationObserver` in the page — counting changes from Python would push every DOM change across the bridge — and resolves after `quiet_ms` without a mutation or after `timeout_ms`, checked every 50 ms. Python puts its own cap over the page's (`timeout_ms` plus one quiet window): a promise inside a page stuck on its own JavaScript never resolves, and such a wait answers `mutations: 0` with `calm: False`. The network wait counts requests in flight on `request`/`requestfinished`/`requestfailed` — not "zero requests for half a second", as `wait_for_load_state('networkidle')` does, which is tied to navigation and returns at once after a click that does not move the page. A site that polls the server once a second therefore does become idle between the polls. The listeners are removed in a `finally`: sessions are reused. The text wait compares the awaited string against `innerText`, the visible text, inside `selector` when one is given — and a selector that matches nothing never matches, whatever the page shows — so a hidden template in the markup is not a match; the text goes to the page as an argument, never substituted into code, and is not put through `:has-text()` for the same reason. A timeout is a result for the two dict waits — `calm` or `idle` comes back `False` — but the text wait raises `TimeoutError` naming the text and the milliseconds, and an empty text raises `ValueError` at once.

The same pattern is used on the phone (`adb_state_settle`): wait for a window of silence, not for an event that may lie.

## 4. Known problems

- **An animation never calms.** A page with a running animation or a timer can fail the DOM wait; use the network wait or a specific text.
- **Long polling keeps the network busy.** A chat page may never be network-idle; wait for the specific message text instead.
- **A text wait is a substring.** Waiting for `total` also matches `subtotal`; use a full phrase or a number that appears once.
- **The two dict waits do not raise on a timeout, the text wait does.** Check `calm` or `idle` before assuming the page is ready; catch `TimeoutError` around `browser_wait_text`, and give it a non-empty text — an empty one is a `ValueError` on the spot.
- **A page frozen on its own JavaScript reads as “never stable”.** `browser_wait_dom_stable` answers `mutations: 0` and `calm: False` after its own cap, which looks like a busy page rather than a dead one.
- **The DOM wait counts every mutation.** A page with hover effects or a live clock may never be stable; narrow the scope in the caller.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8d925b16
browser_wait  57a69cae
-->
