# JS is alive the way the browser reads it: parsing ESM and classic scripts, the address of the breakage, the import graph

> The page is dead, `node --check` is silent, the stack is empty — because the
> CommonJS parser of node does not see the breakage that is visible to the browser (ESM), and an
> unparsable module has no stack at all. `js_check(file)` parses the code exactly the way the browser
> parses it, and gives an address with a piece of source plus the import graph. Every inline block
> of a page — also code: both a module and a classic script. The tool is
> `clacoto_tools/js_/js_check.py`, CLI: `python3 -m clacoto_tools.js_.js_check file.js page.html`.

## 1. Why not `file_check` and not `node --check` by hand

`file_check` answers the question about bytes (a stub, a stub fragment, a header), here
the question is about code: will it parse. Exactly that case: a line-continuation backslash got
into a multiline single-quoted template string — node reads `.js` as `.js` with the CJS parser and
is silent, while the browser on the ESM parser dies with "Invalid or unexpected token" even before
execution — the stack is empty, nowhere to look. The block's body is written into a temporary `.mjs` with
a line-offset up to the place in the template — the line number from node comes out native.

## 2. A graph instead of guessing

`imported_by` — where the file's imports look; for a page — out of its own inline module.
The quotes and wrappers in templates can be any: `{{ static_url('js/…') }}` is also an import.

## 3. A script and a module — two parsers

The browser distinguishes the breeds strictly: `type=module` — the ESM parser, everything else —
the script one, and `import` in a script is for it a syntax error. `node --check`
on `.js` is not this strict: in node 24 it guesses the module's purpose itself and lets
an import inside a "script" through — a browser would have fallen. Therefore classic blocks are checked
by compiling `vm.Script`: it repeats the browser down to "Cannot use import
statement outside a module". Blocks with `src=` and non-JS types (`application/json`,
importmap) are not code, they are skipped; the breed counter is in `blocks`.

## Rakes

1. **node is a system dependency**: no binary — `FileNotFoundError`, not a
   silent skip (like ffmpeg in `adb_rec`).
2. **`.js` ≠ a module for node**: the check always goes through a `.mjs` copy; checking
   "as is" means checking not what the browser reads.
3. **a classic block does not enter the graph**: statically it imports nothing,
   its absence in `imported_by` is not a breakage but a property of the marked breed.


## ⚠⚠ A page module with shared statics: `js_static_run`

Pages connect common modules by an absolute path — `/static/js/notification.js`.
For the browser that is enough: the panel's serving looks for the file in two directories (its own and the common
submodule `dashboard`), and the path resolves into a URL.

But node walks the **file system** and knows nothing of `/static/`: it takes it for
an absolute path from the disk root and answers `ERR_MODULE_NOT_FOUND`. The test falls,
though in the browser the module works — verified both ways.

```python
from js_.js_static import js_static_run

done = js_static_run(script, roots=[own_public, 'dashboard'])
assert done.returncode == 0, done.stderr
```

⚠ Directories **in search order**: the project's own, then the common one — the same order as
the serving's. If they diverge, the test would check not the file the server serves.

⚠⚠ The hook is set via `node:module`.`register`, not `--import`: the latter executes
the file in the same thread, and the resolve interception from it **does not work** — the refusal
looks exactly like with no hook at all.

⚠ There were three ways, two are bad: symlinks of shared files — an extra entity in git and
they do not exist on Windows; node understands relative paths, but then the file must lie
on the project's disk, i.e. there would be no common submodule.