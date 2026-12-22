# web_unit — test a page's inline script on node with DOM stubs

> Handler logic can be checked without a browser. `web_unit` takes the page's inline script, runs it on node with stubs for the DOM, `FileReader` and `Image`, and runs a test file against it.

Search: unit test a page inline script, test page handlers without a browser, node dom stubs for page js, run js tests against html page

## 1. Purpose

`web_unit` runs the logic of a page's inline script without rendering it. It reads the last template script from an HTML page (or a JS file), appends a test file, and executes the result on node with a minimal DOM stub. The test file uses the helpers `t`, `fire`, `tick` and `storage`. Defaults, `window.X_SET` bridges and percentages are the usual targets.

Use it for defaults, normalization, percentages and bridge functions; use `web_drive` when the test needs real layout, real network or a real file input.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_unit ./index.html ./tests.js
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_unit ./index.html ./tests.js --json
```

`page` is an HTML page or a JS file; `tests` is a JS file with the test helpers; `--json` prints one JSON object. From Python, `web_unit_run(page, tests, timeout)` returns the summary.

## 3. How it works

The module extracts the page's last inline script, appends the test file after it, and runs the whole under node with stubs that create nodes on demand. `FileReader` and `Image` callbacks fire asynchronously (`setTimeout`), so a test awaits `tick()` after an event. `form.elements` and `getElementById` share one registry so a test sees the same field through both entrances. The `Image` stub asks the tests for `global.__image_size(url)`; a `[width, height]` answer sizes the image, and `null` makes it fire `onerror`; without it the stub reports 706×706. The CLI exits 1 when a test fails and 2 when the tests throw before the summary.

The test file uses `t(name, cond)` for a check (a boolean, not a function), `fire(id_or_node, type)` to dispatch, `await tick()` to wait for an async callback and `storage(key)` to read one `localStorage` entry. `web_unit_run` returns `{'passed', 'failed', 'results', 'log'}` where `log` is node's stderr. A missing node is created rather than raising, which mirrors a document that a script queries before the template exists.

## 4. Known problems

- **Node is a system dependency.** A machine without `node` fails with a clear error; the tests do not fall back to a Python stub.
- **The stubs are not a browser.** No layout, no CSS, no real `Image` decode and no network; a test that needs them belongs in `web_drive`.
- **The stubs repeat browser signatures.** `File(parts, name, opts)`, callbacks through `setTimeout`, and `navigator` as a getter on recent node; changing them to simplify the test checks the stub, not the page.
- **Only the last inline script is used.** A page with several scripts may need a JS file extracted by hand.
- **Callbacks must be awaited.** A test that checks a `FileReader` result without `await tick()` sees the synchronous stub state, not the browser behavior.
- **A test file is trusted code.** It runs on node with the page script; do not pass a file from an untrusted source.
- **A green unit run says nothing about rendering.** Check the frame or geometry separately with `web_shot` and `web_probe`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b711007b
web_unit      e2fe5f52
-->
