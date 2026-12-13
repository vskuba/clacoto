# uvicorn_sweep — walk the panel's pages and find the dead ones

The suite checks the domain and the handlers, but does not answer the question "will a human see
this?". Between a green suite and a working page lies a layer where
the most unpleasant defects live.

```bash
PYTHONPATH=.clacoto/core python3 -m uvicorn_.uvicorn_sweep \
    / /admin/orders /admin/data /admin/scenario --skip /node/list
```

```
✓ /
✓ /admin/orders
✗ /admin/data  МОДУЛЬ УПАЛ: ReferenceError: histBox is not defined   ("MODULE FELL")
✓ /admin/scenario

страниц с находками: 1 из 4                                            ("pages with finds: 1 of 4")
```

The return code equals the number of pages with finds, so the walk serves as a gate
before a deployment.

## ⚠⚠ The main find is a fell module, and it is caught only by the console

An error while parsing a JS module tears it in the middle, **but the markup is
already drawn by that moment**: the tabs are in place, the panels are in place, the text is there.
The page looks alive and simply does not answer to presses.

Three live cases, each cost a day:

| What happened | How it looked to a human |
|---|---|
| a reference to a `const` before its declaration | "Загрузка…" ("Loading…") forever |
| a typo in a function's name | the tabs do not switch |
| an import of something nonexistent | the page draws itself, the buttons are dead |

⚠⚠ This is caught **only** by the `page-error` level in the console. A `window.onerror`
is useless: the error happens before our script had time to hang
a listener. Verified on ourselves — a deliberately broken page got "intact"
while the parse went by `window.onerror` and the `error` level.

⚠ The level is exactly `page-error`, not `error`: the second one is broken resources
("Failed to load resource"), and filtering by it passes exactly what the
walk was started for.

## What else counts as a find

| The find (the code's labels) | The sign |
|---------|---------|
| `МОДУЛЬ УПАЛ` ("module fell") | a `page-error` in the console |
| `ЗАСТЫЛО на «Загрузка…»` ("stuck on 'Loading…'") | the caption remained in the visible panel |
| `ПУСТО` ("empty") | the panel has fewer than 20 characters |
| `не загрузилось` ("did not load") | a resource answered 4xx/5xx |
| `не открылась` ("did not open") | the browser did not reach the page |
| `обход не доработал` ("the walk did not finish") | the script returned no value — the page died earlier |

⚠ "Slow" is deliberately not counted as a find: a slow page is a separate
question with separate thresholds, and in one ledger with the dead ones it gives noise
in which a dead one cannot be made out.

## ⚠⚠ The tabs are found by themselves

A list of tabs is not passed as an argument: that is a second copy of the markup, and it
drifts apart silently — a page got a tab added, the check does not know about it and says
"intact". All nodes with a `data-tab` that exist on the page are walked.

## ⚠ The handlers that are absent deliberately are named by the project

A panel can have handlers whose absence is legal: an `optionalList` in the common
layer swallows their refusal, and the page lives without them. Such addresses are passed
to `skip` — knowing which exactly is a property of the installation, and a list in the common layer would be
a project's knowledge out of place.

A favicon is filtered out always: a mirror does not have it by construction, and a 404 for it
arrives on every intact page.

## ⚠ Each page is its own browser visit

Ten pages — ten visits, a minute and a half. One visit with navigations would
be faster, but the very first fell page would carry off the rest: a module's error
tears the navigation too.

## Pitfalls

1. **Catching errors through `window.onerror`** — a fell module will never be caught,
   it falls earlier
2. **Filtering the console by the `error` level** — that is broken resources, not
   a code breakage
3. **A list of tabs as an argument** — drifts apart from the markup silently
4. **Counting a favicon's 404 as a find** — the walk snarls on every intact
   page and stops meaning anything
