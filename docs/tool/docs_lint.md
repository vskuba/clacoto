# Docs lint — checks documentation pages and their tie to tools

> The `docs_lint` command checks pages against `docs/rule/pattern_docs.md` and
> `docs/rule/pattern_docs_tie.md`. It reads pages through `docs_page` and tool ties through
> `docs_tie`, and `--sync` writes fingerprints.

Search: docs lint check, documentation page linter, docs tool tie check, sync documentation fingerprints

## 1. Purpose

`docs_lint` checks one page, a folder or a repository for the page shape, required parts,
links, commands, the generated contents page, search rank and tool ties.
`docs_page` parses a page into its head, sections, code and synced block; `docs_tie` reads
`Documentation:` lines, compares tool fingerprints and reports a missing or stale tie. The
module also contains the page templates used by `--new` and the repository switch used by the
tests. A page is among the first three docs results for each of its own `Search:` phrases
(`search_rank`); `docs/readme.md` carries a current `docs-toc` block (`contents`).

## 2. Commands

```bash
cct docs_.docs_lint <file|folder>
cct docs_.docs_lint --json --full <file|folder>
cct docs_.docs_lint --sync docs/tool/docs_lint.md
cct docs_.docs_lint --sync docs/tool/docs_lint.md docs/tool/tool_usage.md
cct docs_.docs_lint --sync docs/tool/docs_lint.md --unchanged "the page text is still right"
cct docs_.docs_lint --sync <folder|repo-root>
python -m clacoto.docs_.docs_blocks --docs --root <repo>
```

`--full` lists look findings too; `--json` prints the same rows as JSON. The summary counts
`unchecked` sibling links; without a local checkout they are looks, never passes. `--sync`
takes one or more tool pages and writes or updates each fingerprint block at the end of the
page; with a folder or repository root it updates every tool page that names a tool. It
reports one line per page and totals, marks new pairs `unverified`, leaves unchanged existing
pairs alone and skips a page whose tool has a syntax error. Several pages exit with the worst
code: 0 all synced, 1 a page failed, 2 a page does not exist. When the tool changed and the
page text needs no change, `--unchanged "<why>"` records the reason in the journal instead
of requiring a page edit. `--verified` clears the `unverified` mark from the rows.
`--new <folder> <name>` creates a page from the folder template and creates
`docs/readme.md` with the `docs-toc` marker when it is missing.
`docs_blocks --docs --root` renders the contents block for any repository with the marker;
`--check` reports drift.

## 3. How it works

A run finds the repository root and the `docs/` roots, parses every page with `docs_page`
once and calls `docs_tie` for the tool tie. Page rules cover the head, numbered sections,
required parts, length, links, anchors, section references, history traces, commands,
duplicate or rare text, `contents`, `search_rank` and sibling links; the search rank
check uses only the checked repository's own docs roots. The linter has no page exceptions and reads no markers. The Cyrillic-prose rule is
`page_cyrillic` in `lekalo14`; its false findings are excused in `.lekalo14/exceptions.yaml` with a
reason.
The tool tie
requires every tool that names a page to be named in the page body, scans `.js`, `.mjs` and
`.css`, strips layout floors before the namespace, and uses a dotted module path in fingerprint
rows when two tools share a stem. A Python tool module missing both `Search:` and
`Documentation:` gets one finding naming both lines. Tracked Markdown outside `docs/` is a stop
unless it is one of `CLAUDE.MD`, `README.MD`, `SKILL.MD`, `CHANGELOG.MD`, `VENDORED.MD` or a
licence, copying, copyright or notice file, lives under `node_modules`, `vendor`, `vendors`,
`third_party`, `third-party`, `bower_components` or `plans`, or lives in a package's own `docs/`
folder with a `pyproject.toml`.

Sibling links are configured in the linted repository's `pyproject.toml`; the linter itself names
no repository. The check is offline and uses only the checkout named by `path` (relative to the
repository root):

```toml
[[tool.clacoto.docs.siblings]]
name = "clacoto"
path = "../clacoto"
prefixes = ["clacoto", "clacoto-tools"]
url = "https://github.com/vskuba/clacoto"
```

`name` matches the repository in a GitHub URL and is stripped from a path with that prefix;
`prefixes` adds other path prefixes inside the same checkout; `url` pins the GitHub owner and
repository. A dead page, anchor or `§` section is a stop; malformed configuration is a look on
`pyproject.toml`. A missing checkout, an ambiguous or unresolved bare `docs/...` page is
`sibling_unchecked`, a look, never a pass; the check never uses the network.

## 4. Known problems

- The lint is checked by tests and the deploy precheck's `docs_lint` row; it is switched on per repository.
- `docs_lint_switch` only reports whether the `docs/` roots have the switched layout; the
  test seam runs `docs_lint` regardless, so it does not count existing findings as debt.
- A syntax error in a tool file is a stop and prevents `--sync` from writing that page's
  fingerprint; whole-tree sync skips that page and exits 1 while the other pages sync.
- A page's own `Search:` phrases must keep it among the first three docs results; a page
  that loses its rank is a `search_rank` stop.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6f06e0f7
docs_lint     eb7436f5
docs_page     64b9188d
docs_tie      ead38415
-->
