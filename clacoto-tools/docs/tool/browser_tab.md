# browser_tab — work with an already open tab of live Chrome

> A person logs in themselves and asks “have a look”. `browser_tab` reads that tab, takes a frame, reads or fills a form, and opens a temporary tab without touching the person's session.

Search: read an already open chrome tab, find chrome tab by url, fill a form in live chrome, open chrome with remote debugging, close unresponsive chrome tabs

## 1. Purpose

`browser_tab` is for a live Chrome started with `--remote-debugging-port`: the person is logged in to a site that must not be logged in again by a password. `browser_tab` lists tabs, reads the visible text and a frame of one tab, opens a temporary tab, and reads or fills forms. `browser_tab_cdp` is the CDP plumbing; `browser_tab_form` is the form reader and filler; `browser_cdp_unstick` closes tabs that do not answer CDP.

Use it when navigating again would lose a filled form or trigger a re-login check. A fresh page belongs to `browser_once` or `web_shot`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_tab list
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_tab read payoneer --shot /tmp/p.png
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_tab chrome
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_tab form upwork
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_tab fill upwork 'Hourly rate=25'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_tab open https://www.upwork.com
```

`--cdp` sets the DevTools endpoint; `read` takes `--selector`, `--shot` and `--full`; `fill` takes the tab match and `key=value` pairs; `open` reads and closes the temporary tab. From Python, `browser_cdp_unstick(cdp, timeout)` returns and closes unresponsive tabs.

## 3. How it works

The module connects to one tab's websocket instead of Playwright's `connect_over_cdp`. Playwright polls every tab, so one hung tab freezes the connection; here only the named tab is touched. `browser_tab_cdp_list` and `browser_tab_cdp_find` locate the tab by address or title. The text parser is the same visible-text walk as `browser_read_page`, so hidden templates and password values are dropped.

`browser_tab_form` reads labels by a fixed order (`<label for>`, wrapper, aria, heading, placeholder) and returns radio groups as one line. `fill` sets the value, uses real keyboard events for masked fields, and clicks the label of hidden radios or checkboxes. It never presses Submit. `browser_cdp_unstick` evaluates a cheap expression in each tab and closes the ones that time out.

## 4. Known problems

- **Chrome must already be running with a debug port.** `browser_tab chrome` raises it if needed; without the port the calls cannot connect.
- **A hung tab can still freeze Playwright.** Use the bare CDP path here; call `browser_cdp_unstick` before a Playwright connection when a tab may be stuck.
- **The text is personal data.** A bank or mail page is not sent to memory or an external service.
- **`fill` does not submit.** Review the values and let a person press the final button.
- **The form may change.** Labels and control types are parsed at call time; a redesign is a new read, not a cached answer.
- **A page with a nested iframe may hide the field.** The form reader sees the top document; a cross-domain frame needs its own target.
- **Opening a new tab is not the same as a person's tab.** `open` uses a temporary tab and closes it; it does not change the person's page.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3041798d
browser_cdp_unstick 47de5429  unverified
browser_tab   58c70701  unverified
browser_tab_cdp c4259196  unverified
browser_tab_form 3035e934  unverified
-->
