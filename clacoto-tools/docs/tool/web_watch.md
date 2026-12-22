# web_watch — what the page's scripts changed, and whether it is visible

> A hidden attribute is intent; the layout is fact. `web_watch` watches a page, records what each script step changed, and reports visibility through the whole ancestor chain.

Search: watch page changes after script steps, check element visibility through ancestors, journal of page layout changes, what did a step change on the page

## 1. Purpose

`web_watch` is the layout journal. It opens a live page, installs a `MutationObserver` on one or more selectors, runs ordered script steps and reports, after each step, which attributes changed and whether the node is visible. Visibility is computed from `display` and `visibility` along the ancestor chain, with the culprit named.

Use it when a step hides or reveals a node and the attribute says one thing while the screen says another. For a static geometry probe use `web_probe`; for a screenshot use `web_shot`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_watch https://panel.example/app \
  --watch .row --watch #summary --step 'document.querySelector("#tab").click()' \
  --init 'app|init|{"mode":"grid"}'
```

`--watch CSS` repeats and selects the nodes to watch; `--step JS` repeats in order and is the body of an async function; `--init "file|name|argument"` names the embedded module to initialize, empty means autodetect. From Python, `web_watch(src, watch, steps, login=..., init=..., chrome=..., size=...)` returns the journal.

## 3. How it works

The module loads the page (logging in from the project environment), initializes the page's embedded module, then hangs a `MutationObserver` on each watched node with attribute old values. Before and after each step it evaluates visibility from `getComputedStyle` over the ancestors; an attribute change alone is not the verdict. The journal is `{'before': {selector: {'visible', 'why'}}, 'steps': [{'step', 'changes': [{'selector', 'attribute', 'was', 'now'}], 'visible': {...}}]}`. A hidden fact names the culprit in `why` (`#id: display` of the ancestor that hid it, or the `display` rule overriding the `hidden` attribute); a missing node is `{'visible': False, 'why': 'no node'}`. A step runs as the body of an async function and can use the shell's `wait(fn, ms, base)` to wait for a repaint.

The observer is on the watched node itself and catches its attributes; hiding by an ancestor does not appear in the mutation record, which is why every journal entry also carries the visibility fact.

## 4. Known problems

- **The watch selector must exist.** A missing node is not observed; the journal cannot report changes on a node that was not there.
- **An attribute is not visibility.** `.hidden` can be overridden by an author `display` rule; read the visibility field, not the attribute.
- **An animation changes style without changing layout.** Use the computed visibility and geometry, not a frame count.
- **The init module may be ambiguous.** Pass `--init` on a page with several modules; autodetect can choose the wrong one.
- **A step is real JavaScript.** It can navigate, click or write; review it before running against a live account.
- **The page's login comes from `.env`.** A stale credential yields the logged-out page; check the response before interpreting the journal.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          96df96ef
web_watch     c69b24ad
-->
