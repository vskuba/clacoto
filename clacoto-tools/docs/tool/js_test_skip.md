# Test skip lint — who is hidden in mocha/wdio, who turned it off with a condition, and what justifies it

> A run in which half the tests are marked `.skip` is green. It checks nothing and
> reports nothing. This module drags every skip out into the open — with an address, a
> nesting path (`describe … › it …`) and an answer to the question whether there is a
> justification nearby; a forgotten `.only` it counts as a run error, and a turning-off by date or
> by environment it gives as a separate category so that a weekend-gate does not pretend to be a bug.

## 1. Why a separate tool

A silently green run is exactly the breakage that is not visible. The layer's neighbors (`js_`)
are about syntax and about the browser: they do not know what an `it` is and why `it.skip` is worse than
a fallen test. In the repository itself the test runner does not count skipped ones in a way that
reaches a human in a report, and `grep` over `skip` drowns in test titles where the word
`skip` is ordinary text.

The measured cases for which the module was written.

| Repository | What was found |
|-------------|-------------|
| `acme-e2e` | 47 skips in 30 files, justifications — zero; almost all are `config.env === constants.ENV.prod && this.skip()` in `before` |
| `fe-acme-e2e` | `describe.skip('Download CSV', …)` — `e2e-web/specs/acme/transactions/downloadCSV.spec.js:15`, without a comment |
| `fe-acme-e2e` | `(isItSaturday ? describe : describe.skip)('Check Bin management', …)` — `e2e-web/specs/acme/generalSettings/crudBinManagement.spec.js:34` |

The second case is the reason for a separate category: the test is turned off not by a person but by
a calendar. This is not "a skip without justification", it is another rule and another conversation about it.

## 2. Categories and rules

| Category | What it is | Default rule |
|-----------|---------|-------------------|
| `skip` | `it.skip`, `describe.skip`, `xit`, `this.skip()`, `pending()`, `describe['skip']` | a justification comment is required (`missing_note`) |
| `conditional` | turned off by a condition: a ternary, `&&`, an `if` block | info; it reddens only if you ask `--fail-on conditional` |
| `only` | `.only`, `fit`, `fdescribe` | an error (`only`) |

A justification — a comment on the line above or in the tail of the same line, obliged to carry a tag
(`@note` by default, `--tag` changes it; `--any-comment` accepts any comment).
The set of rules that fail the exit is configurable: `--fail-on missing_note,only` by
default, values `missing_note | only | conditional | skip`.

⚠ A justification is required for an explicitly turned-off test. A conditional skip does not
climb into `missing_note`, otherwise an on-duty weekend-gate would redden the run every Saturday.

## 3. How it is built

| Piece | What it does |
|-------|-----------|
| `js_test_skip_scan_text(text, …)` | a pure function on text: reads nothing, returns `list[JsTestSkip]` |
| `js_test_skip_scan(paths, …)` | the same over a tree; the walk is `file_walk`, exclusions are `JS_TEST_SKIP_SKIP_DIRS` |
| `js_test_skip_lint(roots, …)` | the verdict: numbers by categories + a list of violations |
| `js_test_skip_format(report)` | a summary in words, per files |
| `main()` | CLI: `python3 -m clacoto_tools.js_.js_test_skip <path> … [--json] [--tag] [--fail-on] [--limit]` |
| `js_mask_text` (`tool/js_mask.md`) | extinguishes strings, comments and regexes, positions intact |

Nesting is counted by brackets, without an AST and without node: a stack of curly braces gives the path
`describe "…" › before`, and the find knows its line, column and line code.

## 4. What the module does not see

| Limitation | Why |
|-------------|--------|
| `const skipOn = cond ? it : it.skip` and the calls `skipOn('…')` | the marker stands in the assignment, not in the call; statically they cannot be linked |
| a skip built by a loop or from a config | the test's body is not in the source |
| a justification in a neighboring file, in a README, in a ticket | the rule is about a comment nearby — otherwise any text in the file would become a "justification" |
| agent copies of the tree (`.claude/worktrees`) | excluded: with them 34 files with skips become 82 |

## 5. How to call

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.js_.js_test_skip e2e/specs            # summary in words
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.js_.js_test_skip . --json             # by machine
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.js_.js_test_skip specs --tag '@todo' --fail-on only,conditional
```

The exit is `1` if the number of violations is nonzero; `0` — if there are no finds or all of them are closed
by a justification. A static mode: files are only read, no network, no node, no test
run; the content of spec files gets into the report line by line, because an address without a line
is useless, — one should not keep secrets in test titles.