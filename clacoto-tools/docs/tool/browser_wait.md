# browser_wait — wait for a sign, not for the clock

> A fixed pause is always wrong: wasted on a fast page, too short on a slow one. `browser_wait` waits for the DOM to stop changing, the network to go quiet, or a text to appear.

Search: wait for dom to stop changing, wait for network idle, wait for text on a page, condition based browser wait

## 1. Purpose

`browser_wait` gives three end signs: `browser_wait_dom_stable` (the DOM stopped changing), `browser_wait_network_idle` (the page stopped asking the server) and `browser_wait_text` (a text appeared, optionally inside a selector). Each waits for a window of silence rather than an event; the load event can fire while the list is still empty.

Use it instead of `wait_ms` in a scenario or a script, and before a capture when the page renders after load.

## 2. Commands

```python
from browser_.browser_wait import (
    browser_wait_dom_stable, browser_wait_network_idle, browser_wait_text,
)

stable = await browser_wait_dom_stable(page, quiet_ms=500, timeout_ms=10000)
network = await browser_wait_network_idle(page, quiet_ms=500, timeout_ms=10000)
seen = await browser_wait_text(page, 'Saved', selector='main', timeout_ms=8000)
```

`browser_wait_dom_stable` and `browser_wait_network_idle` return a dict with `calm` and the waited time; `browser_wait_text` returns a bool.

## 3. How it works

The DOM wait installs a `MutationObserver` in the page and resolves after `quiet_ms` without a mutation or after `timeout_ms`. The network wait listens to request activity and resolves after a quiet window. The text wait polls the visible text (inside `selector` when given) until the substring appears or the timeout expires. A timeout is a result, not an exception: the dict keeps `calm=False`, and the text wait returns `False`.

The same pattern is used on the phone (`adb_state_settle`): wait for a window of silence, not for an event that may lie.

## 4. Known problems

- **An animation never calms.** A page with a running animation or a timer can fail the DOM wait; use the network wait or a specific text.
- **Long polling keeps the network busy.** A chat page may never be network-idle; wait for the specific message text instead.
- **A text wait is a substring.** Waiting for `total` also matches `subtotal`; use a full phrase or a number that appears once.
- **A timeout does not raise.** Check `calm` or the bool before assuming the page is ready.
- **The DOM wait counts every mutation.** A page with hover effects or a live clock may never be stable; narrow the scope in the caller.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b54514a7
browser_wait  57a69cae  unverified
-->
