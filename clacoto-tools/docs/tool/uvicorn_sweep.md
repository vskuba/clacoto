# uvicorn_sweep — walk the panel's pages and find the dead ones

> Visit each panel page in its own browser, catch a dead module through the console, and return the number of pages with findings.

Search: walk panel pages find dead, panel page module died, page stuck loading, console page-error check, sweep pages before deploy

## 1. What it is for

The suite checks the domain and the handlers, but does not answer whether a human sees the page.
Between a green suite and a working page lies a layer where the most unpleasant defects live:
markup drawn, buttons dead. `uvicorn_sweep` visits pages in a browser and reports findings. The return code is 1 when at
least one page has findings, 0 when all are intact, so the walk can check a deployment.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_sweep / /admin/orders /admin/data --skip /node/list
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_sweep /admin/orders --base http://127.0.0.1:8000 --size 1440x900
```

`--base` sets the panel address. `--size` sets the viewport. `--skip` names a handler the
installation deliberately lacks; it is repeatable.

## 3. The main find is a fell module, and it is caught only by the console

An error while parsing a JS module tears it in the middle, but the markup is already drawn: tabs,
panels, and text are in place. The page looks alive and does not answer to presses. Three live
cases, each cost a day: a reference to a `const` before its declaration leaves the panel's
`Загрузка…` ("Loading…") caption forever; a typo in a function name makes tabs not switch; an
import of a nonexistent name draws the page with dead buttons.

This is caught only by the `page-error` level in the console. `window.onerror` is useless: the
error happens before a listener is attached. A deliberately broken page looked intact while the
parse went by `window.onerror` and the `error` level. The level is exactly `page-error`, not
`error`: the second is broken resources ("Failed to load resource") and passes what the walk is
looking for.

## 4. What else counts as a find

| Find (code label) | Sign |
|-------------------|------|
| `MODULE DIED` | a `page-error` in the console |
| `JS:` | an error caught after load — `window` error or an unhandled promise |
| `STUCK on "Загрузка…"` (the panel's own caption, "Loading…") | the caption remained in the visible panel |
| `EMPTY` | the visible `.page-pane` (else the whole body) has fewer than 20 characters |
| `did not load` | a resource answered 4xx or 5xx |
| `did not open` | the browser did not reach the page |
| `the sweep did not finish` | the script returned no value; the page died earlier |

"Slow" is deliberately not a find: a slow page is a separate question with separate thresholds,
and mixing it with dead pages gives noise.

## 5. The tabs are found by themselves

A list of tabs is not an argument: that would be a second copy of the markup, and it drifts
silently. A page gets a tab added, the check does not know and says "intact". All nodes with a
`data-tab` on the page are walked.

## 6. The handlers that are absent deliberately are named by the project

A panel can have handlers whose absence is legal: an `optionalList` in the common layer swallows
their refusal, and the page lives without them. Such addresses are passed to `--skip`; knowing
which exactly is installation knowledge. A favicon is filtered out always: a mirror does not have
it by construction, and a 404 for it arrives on every intact page.

## 7. Each page is its own browser visit

Ten pages are ten visits, a minute and a half. One visit with navigations would be faster, but
the first fallen page would carry off the rest: a module error tears the navigation too.

## 8. Worked example

Check a handful of pages and read the summary:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_sweep / /admin/orders /admin/data --skip /node/list
```

The output marks each page with a check or a cross and prints `pages with findings: 1 of 3`. The
exit code is 1 whenever at least one page has a finding, 0 when all are intact.

## 9. Pitfalls

- Catching errors through `window.onerror` misses a fallen module; it fails earlier.
- Filtering the console by the `error` level sees broken resources, not a code breakage.
- A list of tabs as an argument drifts from the markup silently.
- Counting a favicon's 404 as a find makes the walk noisy on every intact page.
- `--skip` matches by substring: `/node/list` also swallows `/node/list-extra`.
- A page behind login needs a mirror with the cookie, not the raw panel URL.
- The whole sweep gets a fixed 20-second budget; a page with many tabs can run out of it and be
  reported as `the sweep did not finish`, which is a finding, not an intact page.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3018cfc4
uvicorn_sweep 8485283c
-->
