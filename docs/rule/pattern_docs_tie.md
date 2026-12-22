# Tool and page tie — how a page stays true to its tool

> A tool names its page, the page keeps a fingerprint of both sides, and a change of either one
> stops the landing until somebody has compared them.

Search: documentation is out of date, page does not match the code, Documentation line, sync a page with its tool, unverified page, docs fingerprint

## 1. The line in the tool

`Documentation: <page>` stands once, in the module docstring. The value is a page name without
folder and extension; the page is `docs/tool/<page>.md` of the **same package**
— or of the same project, for a tool in `.clacoto/tools/`.

| Case | What to write |
|------|---------------|
| a tool with commands or traps of its own | its own page |
| a small tool | the page of its group; a page that only repeats a docstring is not written |
| a project tool that wraps a universal one | the project's page, which links to the universal page |
| a test, `__init__.py`, `conftest.py` | nothing |

The line carries the tie, not the file name: one page can serve a group, and renaming a module does
not force renaming its page.

## 2. What breaks the tie

| Break | Level |
|-------|-------|
| a tool without the line | stop |
| the line names a page that does not exist, or a page outside `tool/` | stop |
| a page in `tool/` that no tool names | stop |
| a page that never mentions one of its tools | stop: the line was filled in only to pass |
| a fingerprint that does not match (§ 3) | stop |
| more than 15 tools on one page | warning: the page is about to outgrow its limit |

## 3. The fingerprints

`docs_lint` writes them at the end of the page:

```markdown
<!-- docs_lint:synced — written by docs_lint, do not edit
page          91d0aa42
pdf_extract   3fa9c1e0
pdf_merge     b21e077c  unverified
-->
```

- **They live in the page, not in the tool.** In the tool, one corrected typo in a group page would
  edit forty source files, and two parallel branches would conflict in all of them.
- **The page side** is the text without this block.
- **The tool side** is what a caller sees: the module docstring, public functions with their
  arguments and docstrings, command line options. An internal edit does not ask for a comparison:
  a check that fires on every commit gets confirmed without reading.
- ⚠ The price: behaviour changed only inside, with the same options and docstrings, is not noticed.

## 4. When one side changed

1. `docs_lint` stops and says what changed: the option or function of the tool, or the tools to
   compare with an edited page.
2. Compare them, and fix the side that is wrong.
3. Record the comparison: `cct docs_.docs_lint --sync <page>`.
4. The tool changed and the page is right as it stands → a reason is required, and it goes to the
   journal: `--sync <page> --unchanged "<why>"`.

Two branches can each be in sync and still break the pair when they meet: one changed the tool, the
other the page. That is why the check runs on the merged result, before it is pushed.

## 5. Unverified pairs

A fingerprint says "nothing has changed since the comparison". It does not say that a comparison
took place. A pair recorded without one — by a mass move, by a first run — is marked `unverified`.

- The mark is removed by a reader who compared the page with the code and is **not its author**:
  `--sync <page> --verified`.
- `docs_lint` prints the number of unverified pairs. Until it is zero, documentation is in debt.

## 6. The page reaches the reader

An existing page helps nobody who does not open it. The tie is therefore shown where the tool is met:
in the results of `cct find`, in `--help`, and next to the error when a command fails —
`📄 docs/tool/pdf_tooling.md`.

## 7. Limits

- JavaScript and CSS have no module docstring: the same two lines, `Search:` and `Documentation:`,
  stand in the first comment of the file, and the same checks read them there.
- General pages (`guide/`, `rule/`, `reference/`) have no tie. Only their links, commands and
  search phrases are checked.

⚠ **Not built yet:** everything `docs_lint` does here, and § 6.
