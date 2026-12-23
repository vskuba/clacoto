# Docs blocks — generated tables inside markdown pages

> A marker pair around a table lets the engine replace it from the code itself. Everything
> outside the pair survives byte for byte, and a drifted block is a `stop` finding in the
> precheck.

Search: docs blocks, generated marker, docs drift, regenerate docs, table from code

## 1. Purpose

`src/clacoto/docs_/docs_blocks.py` regenerates and checks the markdown blocks that describe
code: hook gate tables, docs contents and index tables, API names, and the About page's
fact lists. The About page's fact blocks are rendered by
`src/clacoto/docs_/docs_about.py`; the engine here regenerates them like any other block.
A project registers its own blocks by passing a registry to
`docs_blocks_regenerate` or `docs_blocks_drift`. Renderers walk the tree with `ast` and `os`
and never import the described code. The page also covers the two docs-tooling helpers
that name it: `src/clacoto/docs_/docs_paths.py` (page paths and page-home lookup) and the
root test plugin `clacoto_settings_source_plugin.py` (settings entry points for tests).

## 2. Commands

```bash
python -m clacoto.docs_.docs_blocks --docs
python -m clacoto.docs_.docs_blocks --check
python -m clacoto.docs_.docs_blocks --docs --only docs/readme.md
python -m clacoto.docs_.docs_blocks --root . --check
PYTHONPATH=src:. python3 -m pytest src/clacoto/docs_/docs_blocks_test.py
```

`--docs` and `--check` are mutually exclusive; `--only` takes one or more repo-relative
registered files and restricts either mode. `--check` exits `1` when it prints any finding and `0`
otherwise; with neither mode the command lists the registry.

## 3. How it works

### 3.1 Markers and replacement

A block is `<!-- generated:NAME -->`, the rendered body, and `<!-- /generated:NAME -->`.
`docs_blocks_replace` handles both markers (first block of that name), a dangling opening
marker (cut from it, fresh block appended), a dangling closing marker (block put in its
place), and no markers (block appended). A half-written pair is repaired on the next
regeneration. Hand edits inside the markers are overwritten.

### 3.2 Registry and renderers

`DOCS_BLOCKS` is a list of `(file, name, renderer)` triples; the renderer takes the root and
returns markdown.

| File | Name | Renderer |
|------|------|----------|
| `docs/rule/pattern.md` | `pattern-entities` | `docs_blocks_pattern_entities` |
| `docs/reference/claude_hooks.md` | `hook-gates` | `docs_blocks_gate_table` |
| `docs/readme.md` | `docs-toc` | `docs_blocks_docs_toc` |
| `clacoto-tools/docs/readme.md` | `docs-toc` | `docs_blocks_tools_docs_toc` |
| `docs/reference/api_names.md` | `api-names` | `docs_blocks_api_names` |
| `docs/reference/clacoto_about.html` | `about-glance` | `docs_about_glance` |
| `docs/reference/clacoto_about.html` | `about-namespaces` | `docs_about_namespaces` |
| `docs/reference/clacoto_about.html` | `about-hooks` | `docs_about_hooks` |
| `docs/reference/clacoto_about.html` | `about-entry-points` | `docs_about_entry_points` |
| `docs/reference/clacoto_about.html` | `about-extensions` | `docs_about_extensions` |

`docs_blocks_tools_table(tools_dir)` is public but not in this registry: it renders a
package/module/first-docstring-line table over any tools directory and skips test modules and an
`__init__.py` without a docstring. `docs_blocks_gate_table(root)` reads `CLACOTO_HOOK_CHECKS` by parsing the dispatcher
(`ast.literal_eval` over the assignment), uses the first docstring line as About, and
links `docs/tool/<stem>.md` when the page exists.
`docs_blocks_docs_toc` and `docs_blocks_tools_docs_toc` build the numbered folder tables
from page heads; `docs_blocks_pattern_entities` puts `pattern.md` first and lists the
one-word `pattern_<entity>.md` kinds, naming the holding check (`pattern_lint` when the kind
has its own `src/clacoto/pattern_/pattern_<entity>.py` module, otherwise the lint the page
mentions most); `docs_blocks_api_names` reads the API declarations; the About renderers read
the package tree. A missing directory or source usually renders a note row, not a crash; a missing
or malformed About tools manifest raises instead.

### 3.3 Drift and regeneration

`docs_blocks_drift(root)` reports a missing registered file as `look`, and missing markers,
a failed renderer or content different from the renderer as `stop`. Every finding names
`python -m clacoto.docs_.docs_blocks --docs`. `docs_blocks_regenerate`
creates missing files first, then renders all bodies, so a TOC that lists its own page sees
it in one pass; its results say `created`, `updated` or `already current`. The About page is
mirrored into the package when the tree carries `src/clacoto`.

`docs_blocks_layer_dir(base)` chooses `.clacoto/core` first, then the checkout, and only a
tree carrying `src/clacoto/docs_/docs_blocks.py` and at least one registered file qualifies.
`docs_blocks_prose_numbers` holds the "the N packages" statements in `README.md` and
`docs/guide/clacoto.md` to the core package count; `docs_blocks_page_home_drift` reports a page
whose stem names a module of the other package. The `docs` line of `deploy_precheck` runs
all three and maps their levels; elsewhere it is skipped with a note.

### 3.4 The docs paths and the settings plugin

`docs_paths.py` defines `CLACOTO_DOCS_DIR` (`docs`), `CLACOTO_TOOLS_DOCS_DIR`
(`clacoto-tools/docs`), `CLACOTO_DOCS_INDEX` (`readme.md`), `CLACOTO_DOCS_DIRS`,
`docs_paths_indexes`, `docs_paths_page`, `docs_paths_index_page_stems` and
`docs_paths_page_home`. The last is the cheap home lookup used by
`docs_blocks_page_home_drift`. The root pytest plugin
`clacoto_settings_source_plugin.py` registers the `clacoto.settings` entry points from
`pyproject.toml` for tests through an autouse fixture; it is a test-only companion and is
not loaded in a production process.

## 4. Known problems

- Hand edits inside the markers are lost on the next `--docs`; change the renderer instead.
- A renderer that imports the code it describes can die with it; the shipped renderers parse
  or read files only, except that the About tools manifest must exist and be valid.
- `docs_blocks_drift` reports a missing file as `look`; the precheck still stops on other
  findings in that tree.
- `docs_blocks_layer_dir` applies the layer's registry only to a tree that is the layer; an
  extension or a project with its own `docs/readme.md` is skipped.
- A block name must be unique in its file; only the first pair of that name is replaced.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b34e401a
clacoto_settings_source_plugin 925efa86
docs_about    a5262948
docs_blocks   a81e9fa8
docs_paths    dcd2a7b8
-->
