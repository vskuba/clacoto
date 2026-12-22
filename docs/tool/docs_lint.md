# Docs lint — checks documentation pages and their tie to tools

> The `docs_lint` command checks pages against `docs/rule/pattern_docs.md` and
> `docs/rule/pattern_docs_tie.md`. It reads pages through `docs_page` and tool ties through
> `docs_tie`, and `--sync` writes fingerprints.

Search: docs lint check, documentation page linter, docs tool tie check, sync documentation fingerprints

## 1. Purpose

`docs_lint` checks one page, a folder or a repository for the page shape, required parts,
links, commands, exceptions and tool ties. `docs_page` parses a page into its head,
sections, code and synced block; `docs_tie` reads `Documentation:` lines, compares tool
fingerprints and reports a missing or stale tie. The module also contains the page
templates used by `--new` and the repository switch used by the tests.

## 2. Commands

```bash
cct docs_.docs_lint <file|folder>
cct docs_.docs_lint --json --full <file|folder>
cct docs_.docs_lint --sync docs/tool/docs_lint.md
```

`--full` lists look findings too; `--json` prints the same rows as JSON. `--sync` writes
or updates the fingerprint block at the end of a tool page. `--new <folder> <name>`
creates a page from the folder template.

## 3. How it works

A run finds the repository root and the `docs/` roots, parses every page with `docs_page`
and calls `docs_tie` for the tool tie. Page rules cover the head, numbered sections,
required parts, length, links, anchors, section references, English text, history traces,
commands and duplicate or rare text. Exceptions are `pattern_lint: allow <rule> — <why>`
markers in the page. The tool tie requires every tool that names a page to be named in
the page body, and its fingerprint rows use a dotted module path when two tools share a
stem. Tracked Markdown outside `docs/` is a stop unless it is a listed exception or lives
in a package's own `docs/` folder with a `pyproject.toml`.

## 4. Known problems

- The lint is checked by tests; a deploy precheck or hook does not run it.
- A repository whose `docs/` tree does not have the switched layout gets existing findings
  counted as debt; a new page is checked immediately.
- A syntax error in a tool file is a stop and prevents `--sync` from writing a valid
  fingerprint.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9975fca8
docs_lint     dd4e4648  unverified
docs_page     6c716ea2  unverified
docs_tie      b9d27184  unverified
-->
