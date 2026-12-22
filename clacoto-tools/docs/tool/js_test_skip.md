# js_test_skip — who hid a test, and what justifies it

> A run where half the tests are `.skip` is green and checks nothing. `js_test_skip` lists every skip, conditional switch and `.only`, with a nesting path, a file:line and whether a justification comment is nearby.

Search: find skipped tests in js suites, who turned off a test and why, it dot skip without a note, forgotten test dot only

## 1. Purpose

`js_test_skip` scans mocha, wdio or Playwright spec trees and classifies findings: `skip` (explicitly hidden), `conditional` (switched off by a condition) and `only` (isolated; the rest did not run). Each finding has a file, line, column and a nesting path such as `describe "..." › it "..."`. A `skip` needs a justification comment carrying a tag (`@note` by default) on the line above or at the tail of the same line.

Use it as a gate on a suite or before a release. It reads files; it does not run tests.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.js_.js_test_skip e2e/specs
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.js_.js_test_skip e2e/specs --json --limit 0
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.js_.js_test_skip specs --tag '@todo' --fail-on only,conditional
```

`roots` are spec trees or files; `--json` prints the machine report; `--tag` changes the justification tag (repeatable); `--any-comment` accepts any nearby comment; `--fail-on` lists the categories that fail the exit (`missing_note`, `only`, `conditional`, `skip`); `--limit` bounds report lines (0 means all). The default failing set is `missing_note,only`.

## 3. How it works

The scanner uses the JavaScript lexer from `js_mask` (`js_mask_text` blanks strings, comments and regexes with positions intact) so a `.skip` in a test title or a comment is not a finding. `js_test_skip_scan_text(text, …)` is the pure text function; `js_test_skip_scan(paths, …)` walks a tree with `file_walk` and skips `JS_TEST_SKIP_SKIP_DIRS`; `js_test_skip_lint(roots, …)` returns the verdict and `js_test_skip_format(report)` the summary. It counts nesting by brackets and records the call's chain; `it.skip`, `describe.skip`, `xit`, `this.skip()`, `pending()` and `describe['skip']` are `skip` markers. A condition (`ternary`, `&&`, an `if` block) around the call makes it `conditional`, which is information unless `--fail-on conditional` is given. `.only`, `fit` and `fdescribe` are an error by default.

A justification is a comment on the line above or in the tail of the same line, carrying the configured tag. A conditional skip does not require a justification by default; a weekend gate should not redden every Saturday. The exit is 1 when the number of violations is nonzero, 0 when there are none or all are closed.

## 4. Known problems

- **A skip built in a variable or a loop is not seen.** `const skipOn = cond ? it : it.skip; skipOn(...)` cannot be linked statically.
- **A justification in another file does not count.** The rule is about a comment next to the line, not a README or a ticket.
- **Agent worktree copies are excluded.** `.claude/worktrees` is skipped so duplicates do not inflate the report.
- **A conditional skip is not a missing note.** It is a separate category; redden it only with `--fail-on conditional`.
- **The report includes source lines.** Do not keep secrets in test titles; a finding prints the line.
- **A dynamic skip from a config is invisible.** The body of a loop or a config value is not in the source.
- **The scan is static.** It does not know whether the test actually ran; a runtime `.skip` outside the source is not found.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2d56cc74
js_test_skip  8893491f  unverified
-->
