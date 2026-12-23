# Tool and page tie — how a page stays true to its tool

> A tool names its page, the page keeps a fingerprint of both sides, and a change of either one
> fails the tests until somebody has compared them.

Search: documentation is out of date, page does not match the code, Documentation line, sync a page with its tool, unverified page, docs fingerprint

The shape of a page is on [`pattern_docs.md`](pattern_docs.md); the body and its text rules are on
[`pattern_docs_text.md`](pattern_docs_text.md). The tie checker is `src/clacoto/docs_/docs_tie.py`.

## 1. What it is for

Code changes and its page stays as it was. The tie makes that visible: the tool names its page, the
page holds a fingerprint of both sides, and a change of either side stops the landing until a person
compares them. A fingerprint says "nothing changed since the comparison", not "somebody read it";
the `unverified` mark keeps the difference honest.

## 2. What counts as one

One tie is one tool and one page in the same package's `docs/tool/` folder.

- `Documentation: <page>` stands once, in the module docstring, right after `Search:`. The page
  travels in the wheel (`clacoto/docs/...` or `clacoto_tools/docs/...`), so the line resolves to the
  installed file even without a checkout. The value is
  a page name without folder and extension; the page is `docs/tool/<page>.md` of the same package
  — or of the same project for a tool in `.clacoto/tools/`. The line carries the tie, not the file
  name: one page can serve a group, and renaming a module does not force renaming its page.
- A test, `__init__.py`, `conftest.py`, a bootstrap file or a `setup.py` beside its
  `pyproject.toml` carries no line. Python tools are the
  checked kind; JavaScript, `.mjs` and CSS have no module docstring, so the same two lines stand in
  the first comment of the file and their findings are best-effort `look`. A runnable Python tool
  without either line gets one `documentation_line` stop naming both missing lines; one with
  `Documentation:` but no `Search:` gets one stop naming the missing `Search:` line.
- The layout floor is never a namespace: `src/<package>/`, `hooks/`, `scripts/`, `etc/`,
  `.clacoto/tools/`, `static/` and `plugins/<name>/` are stripped from the front (combined forms too);
  the first remaining folder ending with `_` is the namespace, or the first remaining one when none
  does; a file standing directly there has none.
- The page must name at least one of its tools in its text. More than 15 tools on one page is a
  `look`: split the page or group the tools.

What to write where:

| Case | What to write |
|------|---------------|
| a tool with commands or traps of its own | its own page |
| a small tool | the page of its group; a page that only repeats a docstring is not written |
| a project tool that wraps a universal one | the project's page, which links to the universal page |
| a test, `__init__.py`, `conftest.py` | nothing |

## 3. Where it lives

The line is in the tool's module docstring (or the first comment of JS/CSS). The footprint block is
at the end of the page, written by `docs_lint --sync`:

```markdown
<!-- docs_lint:synced — written by docs_lint, do not edit
page          91d0aa42
pdf_extract   3fa9c1e0
pdf_merge     b21e077c  unverified
-->
```

`docs_lint` writes the block; the checker reads the line and the block. The command is
`cct docs_.docs_lint --sync <page>`; with a folder or repository root it writes the block to
every tool page with at least one tool, prints one line per page and totals, marks new pairs
`unverified` and keeps every existing pair whose hash did not change. A page with a syntax
error in a tool is reported and skipped, and the command exits 1. General pages (`guide/`,
`rule/`, `reference/`) have no tie; only their links, commands and search phrases are checked.
The reader sees the tie as a line `📄 <path>` in `cct find` results, at the end of
`--help` and next to a command error. The path is the page that exists: relative to the checkout
when it lives there, absolute inside an installed package; when no page is found the old
`docs/tool/<page>.md` name is printed as the fallback.

## 4. The shape

```python
"""Extract the text of a PDF page by page.

Search: pdf text, read pdf, extract text from pdf
Documentation: pdf_tooling
"""
```

- **The block lives in the page, not in the tool.** In the tool, one corrected typo in a group page
  would edit forty source files, and two parallel branches would conflict in all of them.
- **The page side** is the text without this block.
- **The tool side** is what a caller sees: the module docstring without the `Documentation:` line,
  public functions with their arguments and docstrings, command-line options. Bodies, comments and
  formatting do not count; an internal edit does not ask for a comparison.
- **The price:** behaviour changed only inside, with the same options and docstrings, is not noticed.
- An unverified pair is a record made without a comparison — by a mass move or a first run; the
  `unverified` mark rides on its row. `--sync <page> --verified` removes it only when the reader is
  not the author.

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `documentation_line` | stop | lint | a Python tool has one non-empty `Search:` and `Documentation:` line in that order; a tool missing both gets one finding naming both, missing only `Search:` gets one finding; JS, `.mjs` and CSS are best-effort `look` | the line carries the tie, not the file name, and a runnable tool is searchable before it is tied |
| `documentation_page` | stop | lint | the line names a `tool/<page>.md` that exists; JS/CSS is best-effort `look` | a line to a missing page ties to nothing |
| `tool_page` | stop | lint | a page in `tool/` is named by at least one tool | the tie is two-way: an orphan page has no code to stay true to |
| `many_tools` | look | lint | more than 15 tools naming one page is flagged | the page is about to outgrow its limit |
| `page_mentions` | stop | lint | the page mentions every tool that names it; JS/CSS-only pages are `look` | the line was filled in only to pass |
| `fingerprint` | stop | lint | the synced block matches both sides; JS/CSS is best-effort `look` | a change of either side stops the landing until somebody compared them |

## 6. Exceptions

- JavaScript, `.mjs` and CSS are checked best effort from their first comment only: their tie
  findings are `look`, never a `stop`, because the language has no stable signature to hash.
- A whole-tree `--sync` writes every linked tool page; a page whose tool has a syntax error is
  skipped and reported while the other pages still sync. A new pair enters `unverified` without
  clearing an existing pair whose hash did not change.
- A page in `tool/` that no tool names is a `stop`; a page with more than 15 tools is a `look`.
- A fingerprint may miss, be malformed, lack a page row, lack a tool row or name a tool that no
  longer points at the page: every case is reported with the `--sync` remedy. A stale row for a
  JS/CSS tool is `look`.
- A tool changed and the page is right as it stands: `--sync <page> --unchanged "<why>"` records the
  reason in the journal and keeps the comparison.
- A fingerprint cannot see an internal behaviour change with the same signature and docstring; that
  remains a reader's job. The checker reads the merged result before a push, because two branches
  can each be in sync and still break the pair when they meet.

## 7. Moving old ones

1. Add `Documentation: <page>` once, right after `Search:`, to the tool's module docstring; make the
   page exist in the same package's `docs/tool/` and mention every tool that names it.
2. Run `cct docs_.docs_lint --sync <page>` for one page or `--sync <folder|root>` for every
   tool page; it writes the fingerprint block from the current page and tools.
3. If the tool changed and the page is right as it stands, run
   `cct docs_.docs_lint --sync <page> --unchanged "<why>"` so the comparison is recorded.
4. A pair recorded without a comparison stays marked `unverified`; a reader who is not the author
   compares it and runs `--sync <page> --verified`.
5. Run the tie check and the page's links before landing; the merged result is what is checked.
