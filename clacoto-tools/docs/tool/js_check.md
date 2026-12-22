# js_check — parse JavaScript the way the browser parses it

> A page can be dead while `node --check` is silent: node guesses the module type, while the browser uses the strict ESM or classic parser. `js_check` parses each script as its browser breed and names the break with a source line and the import graph.

Search: check javascript parses like a browser, esm syntax check of page scripts, find a broken js module, import graph of page scripts

## 1. Purpose

`js_check` parses JavaScript files and inline `<script>` blocks as the browser does. It returns parse errors with file, line and a source chunk, the block breed counts, and `imported_by`. The name reads backwards: those are the addresses the file itself imports, its own edges, not the callers that pull it in. A module is parsed as ESM; a classic script is compiled as a script. Inline blocks are lifted from HTML with their own line numbers.

Use it before opening a broken page or after editing a template. `file_check` answers whether bytes look intact; this tool answers whether the code parses.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.js_.js_check static/app.js
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.js_.js_check static/app.js templates/page.html
```

Each argument is a `.js`, `.mjs`, `.htm` or `.html` file; anything else stops the run with `error: not
code: …` and exit 1, and a run that finds a break exits 1 too. The line for an intact file names the
block breeds and the imported addresses; a broken one prints `BROKEN file:line` with the error and
the offending source line. From Python, `js_check(path)` returns the parse result with errors, blocks
and the import graph. A `<script src=...>` and a non-JS type (`application/json`, importmap) are not
code and are skipped; an empty `<script></script>` is neither counted nor parsed; the breed counter
is in `blocks`.

## 3. How it works

A `.js` file is copied to a temporary `.mjs` and parsed as a module; node's own `.js` guess is not trusted because it can accept an import in a script that a browser rejects. A classic `<script>` block is compiled with `vm.Script`, which repeats the browser's “Cannot use import statement outside a module”. For an inline block, the body is written to a temporary file with a line offset to the block's position in the HTML, so the reported line is the page line.

`imported_by` collects the addresses the checked file imports, quoted specifiers as they stand, including a template wrapper such as `{{ static_url('js/...') }}`. A classic block has no imports and therefore no graph edge; that is a property of the breed, not a missing edge. A page with several broken blocks reports the first one only; the rest are found as they are fixed.

A page module that imports a shared static path such as `/static/js/notification.js` is a separate case: node walks the file system, treats `/static/` as a path from the disk root and fails with `ERR_MODULE_NOT_FOUND`, while the browser serves it from the project or the common `dashboard` submodule. `js_static_run(script, roots=[own_public, 'dashboard'])` hooks node's resolver; roots are in search order (the project's own, then the common one), matching the serving order. The hook is installed through `node:module` `register`, not `--import`, because the latter runs in the same thread and its resolve interception does not work. Symlinks of shared files and relative paths are the two rejected alternatives: one adds entities to git and breaks on Windows, the other requires the file on the project disk and loses the common submodule.

## 4. Known problems

- **Node is required.** A machine without `node` raises `FileNotFoundError`; the check is not silently skipped.
- **One parse gets 10 seconds.** `JS_CHECK_TIMEOUT` is the ceiling per node call, and a node that hangs past it raises `RuntimeError` rather than holding the caller.
- **A `.js` file is checked as a module.** That matches the browser's ESM path; a file meant as a classic script must be checked as an HTML block.
- **A classic block does not appear in the import graph.** Its absence is not a break.
- **An absolute static path is not a disk path.** `ERR_MODULE_NOT_FOUND` from node for `/static/js/...` is a resolver mismatch; use `js_static_run` and the serving roots rather than changing the import to a disk path.
- **A template-generated script may not be parsed.** A block built by a server template is checked only if it is in the HTML at rest.
- **A dynamic import string is not resolved.** Only a literal import is a graph edge; a computed URL is not.
- **Node's parser version can differ from the browser.** A new syntax may pass on node and fail in an older browser, or the reverse.
- **The tool parses, it does not run.** A runtime error or a missing export needs a test or `js_static_run`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a1d173f7
js_check      d1d63ae0
-->
