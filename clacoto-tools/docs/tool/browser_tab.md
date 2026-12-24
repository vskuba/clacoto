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

`--cdp` sets the DevTools endpoint for every subcommand (`http://127.0.0.1:9223` by default); `read` takes `--selector`, `--shot` and `--viewport` (a frame of the visible part only — the default frame is the page whole), `form` takes `--root`, `fill` takes the tab match plus `"label=value"` pairs and `--json` for combobox values, `open` takes `--keep`, `--wait` (8 s) and `--selector`, `chrome` takes `--url`. Exit codes: `fill` answers 1 when any field failed, `chrome` answers 1 when the process came up but DevTools does not, everything else answers 0. From Python, `browser_cdp_unstick(cdp, timeout)` returns and closes unresponsive tabs.

## 3. How it works

The module connects to one tab's websocket instead of Playwright's `connect_over_cdp`. Playwright polls every tab, so one hung tab freezes the connection; here only the named tab is touched. `browser_tab_cdp_list` answers `{id, url, title, ws}` for targets of type `page`, `browser_tab_cdp_find` takes the tab whose address or title contains the match — case-insensitively, the first hit, which is Chrome's most recently active one — and raises `LookupError` listing what is open when nothing fits. One CDP call waits for its own id and skips the events on the way, so a chatty page does not derail the answer; the socket itself is given 20 s. The text parser is the same visible-text walk as `browser_read_page`, so hidden templates are dropped, and the answer carries `chars` and `truncated` against the character cap.

`browser_tab_form` reads labels by a fixed order (`<label for>` or a wrapper label, `aria-label`, `aria-labelledby`, a heading nearby, the placeholder) and returns radio groups as one `radio-group` line with `choices`, the group's label being the `legend` or the `role="radiogroup"` name rather than the first option. Fields that are not on screen are skipped, except a hidden radio or checkbox with a visible label — that is how a custom switch is built, and it is exactly the one a click on the input does not take. A password field reports `***`, a select lists at most 60 options. `fill` matches a key against label, name, placeholder and aria (an exact name wins), and answers `ok: false` with candidates instead of guessing when the key fits nothing or several; it sets the value, and when the field reads back something else — a money or card mask ate the text — it clears and types character by character with real key events, then presses Tab. A radio or checkbox is clicked on its label with a real mouse, and a checkbox is clicked only when the state differs; a combobox gets its text typed and then polls for a visible option for up to 3 s. It never presses Submit, and hands the money fields (`$`, `€`, rate, bid, price, budget, connects) out as a separate list. `browser_cdp_unstick` evaluates `1` in each page with a 3 s timeout and closes the silent ones through `/json/close/<id>`, which works even when the renderer is dead; `browser_cdp_unresponsive` only looks.

`browser_tab_open` opens the address in its own tab, waits for `readyState` (30 s at most) and then until the visible character count stops growing for 1.5 s, reads, and closes the tab. `browser_tab_chrome` starts `google-chrome` with the profile and `--remote-debugging-port` in a new session, so the end of the agent's session does not kill it and the logins survive; the profile is `BROWSER_TAB_CHROME_PROFILE` (env or `.clacoto/.env`), else the newest `~/.<name>-chrome`, else `~/.chrome`, and the port is the one in `--cdp` (9223 when the address names none).

## 4. Known problems

- **Chrome must already be running with a debug port.** `browser_tab chrome` raises it if needed; without the port the calls cannot connect.
- **A hung tab can still freeze Playwright.** Use the bare CDP path here; call `browser_cdp_unstick` before a Playwright connection when a tab may be stuck.
- **Closing a stuck tab loses what was not saved.** A typed form in that tab is gone. That is why `browser_cdp_unresponsive` only looks and `browser_cdp_unstick` closes; the port not answering at all is an `OSError` — Chrome was started without `--remote-debugging-port`.
- **A sticky header can steal a click.** Before the mouse event the point under the element is checked; on interception the click goes to the element in JS, and the answer says `js-click` instead of `mouse` — a widget that listens only to real mouse events may ignore it.
- **The text is personal data.** A bank or mail page is not sent to memory or an external service.
- **`fill` does not submit.** Review the values and let a person press the final button.
- **The form may change.** Labels and control types are parsed at call time; a redesign is a new read, not a cached answer.
- **A page with a nested iframe may hide the field.** The form reader sees the top document; a cross-domain frame needs its own target.
- **Opening a new tab is not the same as a person's tab.** `open` uses a temporary tab and closes it; it does not change the person's page.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a27c83de
browser_cdp_unstick 47de5429
browser_tab   c0dca5d9
browser_tab_cdp c4259196
browser_tab_form a3aa1eef
-->
