# browser_probe — reconnaissance for a scenario

> A scenario is written from the live page, not from a guess at its HTML. `browser_probe` opens the page, runs the preparation steps, returns roles, labels and selectors, and closes the temporary session.

Search: recon page fields and buttons for a scenario, find selectors on a live page, probe a modal before writing a scenario, element selector algorithm

## 1. Purpose

`browser_probe` answers “what to call this by in the scenario”: the element role, its accessible name and a ready selector. `browser_selector` is the shared selector algorithm used by the probe, the snapshot and the recorder, so one element has one address everywhere.

Use it before writing steps. The page text (`browser_read`) answers a different question and is useless for choosing a selector.

## 2. Commands

```python
from clacoto_tools.browser.browser_probe import browser_probe_page

got = await browser_probe_page(
    'https://shop.example/product/',
    steps=[{'action': 'click', 'selector': '.btn-fastorder'},
           {'action': 'wait_ms', 'value': '3000'}],
    selector='#modal-quickorder')

# [{'role': 'textbox', 'name': 'Your name', 'selector': '#contact-name'}, ...]
```

`selector` narrows the snapshot root; `steps` are executed before the snapshot in the same session; `roles` filters by accessible role, and an empty `roles` means every role — `proxy` names the exit the scenario will later use. The function closes its temporary session itself.

## 3. How it works

The probe is a client of the container, not a Playwright call: with steps it runs `POST /browser/scenario/run` — its own `goto` prepended to the caller's list — then `POST /browser/snapshot` over the session that run kept open, and closes that session in a `finally`; without steps it goes straight to the snapshot, which opens and closes a session of its own. Each call waits 120 s, because a live site with its scripts and modals is slow. The elements come back in page order, filtered to the requested roles and to those that got a selector at all. The selector algorithm runs inside the page and takes the first candidate that matches exactly one element: `#id`, `data-testid`/`data-test`/`data-qa`, `tag[name=…]`, `tag[aria-label=…]`, `tag[placeholder=…]`, `input[type=…]`, other `data-*` (a purely numeric or longer-than-60 value is skipped), up to three classes with digits and state names (`active`, `selected`, `hidden`, …) dropped, and only then the bare tag. An index selector such as `div:nth-child(3)` is never issued.

The accessibility tree sees `<div contenteditable>` as a textbox and an `<a>` with a handler as a button; tag parsing gets those wrong. The result reports a failure in an `error` field rather than raising, because a foreign site is not obliged to answer.

## 4. Known problems

- **A snapshot is cut at about sixty elements.** Without a root, menus and the footer fill the answer and a modal form is missing. Pass the modal selector (`#modal-quickorder`, `.popup`, `form`).
- **An element with no stable address is not in the answer at all.** The probe lists what got a selector; a control you can see but cannot find in the list is one whose every candidate matched several elements. Take a parent, or write the selector by hand.
- **Half the forms exist only after a click.** Put the click and the wait in `steps`; the modal must still be open at snapshot time.
- **The selector may stop matching after a redesign.** It is computed from the live page, not cached; re-probe after a layout change.
- **An error is a field, not an exception.** Check `error` before iterating the result; a missing page otherwise looks like an empty list.
- **A failed probe still opened a session.** The function closes it in a `finally`; do not call the lower-level session helpers and forget the close.
- **A role name is not a tag.** A link that acts as a button is a button; use the role from the answer, not the HTML name.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          efcd4bb7
browser_probe 6efd58ce
browser_selector fde63fa5
-->
