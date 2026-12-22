# Docs Blocks — generated tables inside markdown pages

> A table in a docs page that describes code drifts the moment the code moves — and a table that
> lies is worse than no table. A **marker block** is regenerated in place from the code itself, so
> the table cannot fall out of sync; everything outside the markers is prose and survives every
> regeneration byte for byte. One engine serves the layer and every project on it.

Search: generated docs blocks, marker block regeneration, docs toc generator, docs block drift check, render table from code

The About page's fact blocks are rendered by `src/clacoto/docs_/docs_about.py`; the engine
here regenerates them like any other block.

## 1. What it is for

Take this page when a docs table must stay in step with the code it describes, or when a
generated block drifted. The engine renders marker blocks, the CLI regenerates them, and the
precheck holds the project to the registry.

## 2. The markers

A block is a pair of HTML comments around the generated content:

```markdown
<!-- generated:NAME -->
… the rendered table, replaced on every regeneration …
<!-- /generated:NAME -->
```

The closing marker carries a slash and repeats the name — the same shape the `clacoto:begin` block
of `project_tools.py` uses, generalized: **any name, in any file**. The engine never touches a line
outside the pair, so a page keeps its headings, prose and hand-written sections around the block.

## 3. The registry

`DOCS_BLOCKS` is a list of `(file, name, renderer)` triples — the blocks the layer ships:

| File | Name | Renderer |
|------|------|----------|
| `docs/reference/claude_hooks.md` | `hook-gates` | `docs_blocks_gate_table` |
| `docs/readme.md` | `docs-toc` | `docs_blocks_docs_toc` |

A **project registers its own blocks** by passing its own list to `docs_blocks_regenerate(root, registry)`
or `docs_blocks_drift(root, registry)` — a triple of the same shape, the renderer a function taking the
root and returning a markdown string. Nothing else is needed: `--docs` creates a missing file with its
block, and the precheck `docs` line holds the project to whatever registry it declares.

## 4. The renderers

⚠ A renderer **walks the tree with `os` and parses with `ast` — it never imports the code it
describes**: a renderer that imports can die on a broken module and take the docs down with it.
Three are shipped, each usable on its own:

- `docs_blocks_tools_table(tools_dir)` — a `Package | Module | What it does` table over a tools
  directory: one row per `.py`, the first line of its module docstring, test modules skipped.
  Public on purpose — point it at your own tools dir (a project's `docs/structure.md`, say).
- `docs_blocks_gate_table(root)` — one row per module of `hooks/claude_hook/gate/`: the tools from
  the parsed `CLACOTO_HOOK_CHECKS` registry (`ast.literal_eval` over the assignment), the About from
  the module docstring, a link to the gate's doc page when `docs/tool/<stem>.md` exists.
- `docs_blocks_docs_toc(root)` — one row per `docs/**/*.md`: the file and its first `# ` heading,
  falling back to the file stem.

A missing directory is a note row (`_(no tools found)_`), never a crash; a gate table without a
parseable registry keeps its rows and puts a dash in the tools column.

## 5. The CLI

```bash
python -m clacoto.docs_.docs_blocks --docs    # regenerate every block in place
python -m clacoto.docs_.docs_blocks --check   # drift findings on stdout, exit 1 on any
python -m clacoto.docs_.docs_blocks           # the registry itself
```

`--root` defaults to `.`. `--docs` reports what happened to each file (`created`, `updated`,
`already current`); one pass converges — a missing file is created before the first render, so a
table that lists the page it lives in does not miss itself.

## 6. The drift check

`docs_blocks_drift(root)` answers what a regeneration would change:

- a registered file **missing** — `look`: create it with `--docs`;
- a file **without the markers** — `stop`: insert the block with `--docs`;
- block content **different from the renderer's** — `stop`: regenerate with `--docs`.

The `docs` line of `deploy_precheck` maps these findings straight through (levels included) and runs
where the blocks live — the `.clacoto/core` submodule of a consumer project or the layer checkout —
skipped with a note elsewhere. Like `env`, its applicability depends on the repository, not the change.

## 7. Known problems

- ⚠⚠ **Hand edits inside the markers are overwritten** on the next `--docs` — put prose outside the
  block, or change the renderer and regenerate.
- ⚠ A renderer that imports the described code dies with it — walk the tree instead.
- ⚠ Idempotency is deliberate: files are created **before** the bodies are rendered, so a TOC that
  lists its own page sees it on the first pass.
- ⚠ A half-written block (one marker) is repaired by `docs_blocks_replace`, not crashed on; a second
  pass over a regenerated tree changes nothing.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          18fdbc93
docs_about    a5262948  unverified
docs_blocks   50fb60d3  unverified
-->
