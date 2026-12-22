# js_static — run a page module on node with its static paths

> Pages import shared modules by an absolute `/static/...` path that the browser resolves through the server, while node looks on the disk root. `js_static` teaches node the serving's static directories and runs the module.

Search: run page js module on node, resolve static absolute imports, node module not found static js, call a frontend function from python

## 1. Purpose

`js_static_run(script, roots, prefix, timeout)` runs an ESM script on node with a resolver that maps `/static/<path>` to the given roots in search order. It returns the `CompletedProcess` as is; the test decides what a nonzero exit means. The script is the same body that would go to `node --input-type=module -e`.

Use it when a test imports a page module that in turn imports a shared `/static/` file. Symlinks and relative paths are not a solution: symlinks are an extra repository entity and absent on Windows, and relative paths require the shared file to sit on the project's disk.

## 2. Commands

```python
from js_.js_static import js_static_run

done = js_static_run(
    "const m = await import('/static/js/notification.js');"
    "console.log(JSON.stringify(Object.keys(m)));",
    roots=[own_public, 'dashboard'],
)
assert done.returncode == 0, done.stderr
```

`script` is the module body; `roots` are the static directories in search order (the project's own first, then the shared one) — an empty or `None` entry is dropped quietly, so a project without a shared submodule passes a placeholder; `prefix` is the served path prefix (default `/static/`); `timeout` bounds the node process (default 60 seconds). A missing `node` raises `FileNotFoundError`.

## 3. How it works

The function writes a loader and a registrar into a temporary directory and runs `node --input-type=module --import=<registrar> -e <script>`. The loader resolves a specifier starting with the prefix by joining the tail to each root in order and returning the first existing file. The registrar installs the hook with `node:module`.`register`, which runs the loader in a separate thread; an `--import` file in the same thread does not intercept the resolution.

The environment carries the roots and prefix to the node process. The returned process is not checked by the helper: a nonzero code, a stderr line or a timeout is the caller's verdict.

## 4. Known problems

- **Node is required.** A missing binary raises `FileNotFoundError`, not a skipped test.
- **The roots order is the serving's order.** The project's own directory first, then the shared submodule; a different order tests a file the server would not serve.
- **The prefix must match the server.** The default `/static/` matches the panel's serving; a different deployment needs its own prefix.
- **A failure is not raised.** `returncode` and `stderr` carry the reason; the caller must assert.
- **A static path no root holds looks like a broken hook.** node answers the same `ERR_MODULE_NOT_FOUND` it gives without any resolver, so before suspecting the hook compare the roots with where the serving really finds the file.
- **A timeout is an exception from the process runner.** Give a cold start enough margin; a long import chain can approach the limit.
- **A computed import is not resolved.** Only a specifier starting with the prefix is mapped; a relative import behaves as normal node resolution.
- **The helper does not install dependencies.** It runs an existing module; a missing package is a node error in `stderr`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6406008e
js_static     5a74488f
-->
