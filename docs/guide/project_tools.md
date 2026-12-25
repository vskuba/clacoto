# Project tools — layout, module contract, launching, and search

> Your own tools live in `.clacoto/tools/<namespace>_/`; the shared layer lives in `.clacoto/core`.
> A tool is a normal module with a searchable docstring and a `__main__` guard. `cct` finds it by
> short name or canonical address, and `cct find` ranks project tools before the layer.

Search: how project tools are arranged, module contract for a tool, run a project tool, search and rename a tool, new tool in five steps

## 1. Two layers, one entry point

The project-local entry point is retired: the clacoto plugin puts `cct` on `PATH`, and `cct`
resolves the project by the nearest `.clacoto/` directory. The two code layers are:

- `.clacoto/tools/<ns>_/` — this project's tools. A namespace folder groups one topic; a file is
  one tool. The `clacoto_` namespace is reserved for the fixed files the layer loads by path.
- `.clacoto/core` — the shared layer (a git submodule; a pip install is the other supported
  deployment). The layer knows no project names and never imports project tools.

The layout folder is `.clacoto/`, its tools folder is `.clacoto/tools/`; the constants
`CLACOTO_DIR` and `CLACOTO_TOOLS_NAME` name them. Layer artifacts — reports, scripts, and data
the layer creates for the project — live in `.clacoto/report/` and elsewhere under `.clacoto/`;
they are not tools, do not enter the inventory, and are not searched. Old layouts still work:
the dispatcher, search, doctor, and hooks read `.clacoto/tools/` and the legacy `.clacoto/` and
`src/` roots together, with the current root first.

`cct list` prints the inventory; `cct find "<words>"` searches both layers; `cct <module> [args]`
runs one. The dispatcher lives in `src/clacoto/project/project_tools.py`; a module launch goes
through `clacoto.tool_.tool_run`, which passes a refusal through as its code and turns an unhandled
exception into code 70. `cct setup`, `cct init`, `cct migrate`, `cct usage`, `cct projects` (the
machine registry of installed projects — see [`../tool/project_registry.md`](../tool/project_registry.md)),
and the fixed declarations are described in [`../tool/project_setup.md`](../tool/project_setup.md)
and the other tool pages.

The project name is not in the entry point: it is `CLACOTO_NAME`, or the root directory's name.
The interpreter is `CLACOTO_PYTHON`, then `.venv/bin/python`, then `python3`; see
[`project_config.md`](project_config.md).

## 2. The arrangement of `.clacoto/tools/`

```
.clacoto/tools/
  db_/db_query.py              # one-off database queries
  billing_/billing_invoice.py  # one topic per namespace
  clacoto_/                    # fixed names: search, registries, doctor, logs, report, release
```

A function's name starts with its namespace and its file's name: `db_/db_query.py` contains
`db_query(...)`. The package wrapper `__init__.py` is empty; the test is `NAME_test.py` next to
the module. The `clacoto_` namespace is the one fixed name: the layer loads
`clacoto_find.py`, `clacoto_env.py`, `clacoto_services.py`, `clacoto_doctor.py`,
`clacoto_logs.py`, `clacoto_report.py`, `clacoto_release.py`, and the optional
`clacoto_resolve.py` by path.

The naming rules are `docs/rule/naming.md` and `docs/rule/pattern_tool.md`; `cct clacoto.code_.code_lint`
checks the shape. If a project package collides with a layer package, `cct init` adds
`pkgutil.extend_path` to the project wrapper; an ordinary `__init__.py` would otherwise win the
whole `PYTHONPATH` and hide the layer half.

## 3. The module contract

A tool is an ordinary Python module. Three things make it findable and runnable:

1. **The docstring's first line is the search text.** It should use the words a person would ask
   with ("One-off SQL query to the project database with table output"), not a formal title. Below
   it, a `Search:` line with synonyms is required in the module and in every public function;
   `Args`/`Returns` on public functions follow `docs/rule/code_docstring.md`. The full shape is in
   `docs/rule/pattern_tool.md`.
2. **A CLI with an `argparse` parser and a top-level `__main__` guard.** The dispatcher executes
   the module with `runpy.run_module`; without the guard the module is marked non-runnable in
   `list` and is not launched by a short name. Return the exit code from `_main`, not from a
   `sys.exit` in the middle of the code.
3. **A test next door: `NAME_test.py`.** The generated `conftest.py` puts `.clacoto/tools` and the
   layer on `PYTHONPATH`; `pytest .clacoto/tools` works without installing the project.

## 4. Launch: a short name, a full name, a typo

The dispatcher looks a short name up by file in `.clacoto/tools/*/<name>.py`, then
`<name>_.py`; a hyphen equals an underscore (`hello-world` == `hello_world`). A full canonical
address passes as is: project tools are `ns_.module`, layer tools are `clacoto.<package>.<module>`
(for example `cct clacoto.project.project_db`). A name that is not found prints a hint from the
live inventory and exits `2`; before the hint the dispatcher asks the rename hook.

If two packages hold the same stem, the short name refuses to guess and asks for the full one;
`list` prints the full launch lines. The launch line in `find` output names `cct` when the entry is
on `PATH`, otherwise the module form.

## 5. Search and renames: the fixed `clacoto_` files

`cct find` delegates to the search class at `.clacoto/tools/clacoto_/clacoto_find.py`, a descendant
of `ToolFindProject` from `clacoto.tool_.tool_find_project`. The class must answer `roots()` — the
directory whose subdirectories are namespaces (`.clacoto/tools`, not the repository root); the
`Search roots:` header shows what really went through search. `local()` is optional and ranks
project module docstrings, which the shared search
does not read the same way; the base adds the layer and keeps project finds first. `shadowed()`
returns canonical names of layer tools that must not appear in this project's finds (for example a
layer database tool that does not fit the project's key scheme).

```python
from pathlib import Path

from clacoto.project.project import clacoto_tool_dirs
from clacoto.tool_.tool_find_project import ToolFindProject

ROOT = Path(__file__).resolve().parents[2]


class ClacotoFind(ToolFindProject):
    def roots(self):
        return clacoto_tool_dirs(ROOT)

    def shadowed(self):
        return ['clacoto.project.project_db']
```

Without the file, `find` still searches the existing tool directories with the default class; the
file is created because most projects have a search detail of their own. A rename hook is
`.clacoto/tools/clacoto_/clacoto_resolve.py` with `clacoto_resolve(name: str) -> str | None`: the
dispatcher calls it for an unknown name before the hint. The hook prints its own note; returning
`None` or raising falls back to the ordinary hint. The public indexer and resolver are
`project_tools_index(root)` and `project_tools_resolve(name, records=...)`; do not copy them into a
project. The local scorer is `tool_find_project_local_find` in `clacoto.tool_.tool_find_project`;
the old names `project_tools_local_find` and `project_tools_find_local` remain lazy doors to it
for callers outside the layer.

## 6. What goes where: clacoto or `.clacoto/tools/`

A tool tied to this project (its database, API, files) goes into `.clacoto/tools/`. A tool that
would move to another repository without edits goes into clacoto, where this project and the next
one find it. The test is one question: "will the function move to another repository unchanged?"

A project tool imports the layer with an ordinary import; the entry point's `PYTHONPATH` is already
configured:

```python
from text_.text_cyrillic import text_cyrillic_has   # do not write another `re`
```

The reverse dependency — the layer importing `.clacoto/tools/` — is an error: the layer does not
know project names.

## 7. Moving a script into a tool

1. Move the body into `.clacoto/tools/<ns>_/<ns>_<matter>.py`; split it into public functions with
   `Args`/`Returns`, leaving the linear part in `_main`.
2. Make the first docstring line an intention wording; add the `Search:` line at module and
   function level.
3. Move the script's `argparse` arguments into `_main`; end with `sys.exit(_main())` under the
   `__main__` guard.
4. Add `NAME_test.py` next door, testing the pure functions without launching the CLI.
5. Check `cct list`, `cct find "<intention>"`, and `pytest .clacoto/tools`; remove the old call
   paths (`python scripts/...`) from docs and cron in the same commit.

## 8. A new tool in five steps

- [ ] 1. `cct find "<what you need>"` — the ready thing may already exist in the project or the
      layer.
- [ ] 2. Create `.clacoto/tools/<ns>_/<ns>_<matter>.py`: a docstring first line in human words,
      public functions with the namespace prefix, `_main`, and the `__main__` guard.
- [ ] 3. Add `.clacoto/tools/<ns>_/<ns>_<matter>_test.py` next door.
- [ ] 4. Run `pytest .clacoto/tools` and `cct find "<intention>"`; both must see it.
- [ ] 5. Commit the tool, the test, and, if the topic is new, a line in the project's `CLAUDE.md`.

## 9. Check

```bash
cct list
cct find "<intention>"
pytest .clacoto/tools
```

The new tool must appear in `cct list` with a launch line, `cct find` must return it, and its
test must pass. `cct <name> --help` must show the CLI arguments; a non-runnable mark in `list`
means the `__main__` guard is missing.

## 10. If it fails

- **A module without a `__main__` guard does not launch by a short name.** It appears in `list` as
  non-runnable; run `cct <name>` after every edit.
- **An empty docstring is invisible to `find`.** `list` shows it, the search passes by; the
  "docstring empty" mark is the warning.
- **A full name imports the package.** `find_spec` executes `__init__.py`; keep it empty and light.
- **`init` never overwrites.** Existing scaffold files keep their content; diff the templates in
  `.clacoto/core/src/clacoto/project/template/` by hand.
- **Same-named modules in old and new roots cause a short-name refusal.** Move the layout whole,
  not file by file.
- **The log is common to all projects.** `CLACOTO_NAME` (or the root name) is the only separator;
  `cct usage` filters by it silently.
- **A host template's `{env}` is the environment prefix, not its name.** `'{env}db.shop'` on
  production becomes `db.shop`; a log `index_template` uses `{env}` for the raw environment name
  and `{name}` for the service name.
- **A fixed declaration is looked up by name.** `clacoto_doctor_checks` named differently is
  silently ignored; the same holds for the search class and the registries.
- **A layer tool is called by its canonical address.** `cct clacoto.project.project_db` is stable;
  a short `project_db` resolves only while it is unique.
