# js_test_skip — who hid a test, and what justifies it

> A run where half the tests are `.skip` is green and checks nothing. `js_test_skip` lists every skip, conditional switch and `.only`, with a nesting path, a file:line and whether a justification comment is nearby.

Search: find skipped tests in js suites, who turned off a test and why, it dot skip without a note, forgotten test dot only

## 1. Purpose

`js_test_skip` scans mocha, wdio or Playwright spec trees and classifies findings: `skip` (explicitly hidden), `conditional` (switched off by a condition) and `only` (isolated; the rest did not run). Each finding has a file, line, column and a nesting path such as `describe "..." › it "..."`. A `skip` needs a justification comment carrying a tag (`@note` by default, matched without case) at the tail of the same line or in the comment lines directly above it.

Use it as a check on a suite or before a release. It reads files; it does not run tests.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.js_.js_test_skip e2e/specs
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.js_.js_test_skip e2e/specs --json --limit 0
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.js_.js_test_skip specs --tag '@todo' --fail-on only,conditional
```

`roots` are spec trees or files; `--json` prints the machine report; `--tag` changes the justification tag (repeatable); `--any-comment` accepts any nearby comment; `--fail-on` lists the categories that fail the exit (`missing_note`, `only`, `conditional`, `skip`); `--limit` bounds report lines, 25 by default (0 means all). The default failing set is `missing_note,only`.

## 3. How it works

The scanner uses the JavaScript lexer from `js_mask` (`js_mask_text` blanks strings, comments and regexes with positions intact) so a `.skip` in a test title or a comment is not a finding. `js_test_skip_scan_text(text, …)` is the pure text function; `js_test_skip_scan(paths, …)` walks a tree with `file_walk` over `.js .mjs .cjs .jsx .ts .tsx`, skips `JS_TEST_SKIP_SKIP_DIRS` and reads a file that cannot be opened in silence; `js_test_skip_lint(roots, …)` returns the verdict and `js_test_skip_format(report)` the summary. It counts nesting by brackets and records the call's chain; `it.skip`, `describe.skip`, `this.skip()`, `pending()`, `describe['skip']` and any receiver with `.skip` are `skip` markers, the `x…` aliases (`xit`, `xdescribe`, `xtest`, `xspec`, `xcontext`) count as skip and the `f…` ones (`fit`, `fspec`, `fdescribe`) as `only`. A condition (`ternary`, `&&`, an `if` block) around the call makes it `conditional`, which is information unless `--fail-on conditional` is given; the condition's words (at most three) go to `gate`, and `by` names the kind of the switch-off: `date`, `env` or `code`.

A justification is a comment at the tail of the skip line or in the comment lines above it — the walk goes upward through comments, tolerates one empty line, and stops at the first line of code. A conditional skip does not require a justification by default; a weekend check should not redden every Saturday. The exit is 1 when the number of violations is nonzero, 0 when there are none or all are closed.

## 4. Known problems

- **A skip built in a variable or a loop is not seen.** `const skipOn = cond ? it : it.skip; skipOn(...)` cannot be linked statically; the marker's own line is reported, the calls through the variable are not. A body that is not a function literal keeps no nesting path either — the finding stands, its `scope` is short.
- **A condition in plain words is no condition.** The check vocabulary is calendar words, `process.env`, a `SCREAMING_CASE` constant and names carrying `config`/`flag`/`env`; `(isProd ? describe : describe.skip)` with a lowercase `isProd` is read as a plain `skip`, and a note is asked of it.
- **A justification in another file does not count.** The rule is about a comment next to the line, not a README or a ticket.
- **Agent worktree copies are excluded.** `.claude`, `coverage` and `allure-results` join the `file_walk` skip list so a copy of the tree inside the repository does not double every number.
- **A conditional skip is not a missing note.** It is a separate category; redden it only with `--fail-on conditional`. `--fail-on skip` is harsher: it fails every explicit skip, justified or not.
- **The report includes source lines.** Do not keep secrets in test titles; a finding prints the line.
- **A dynamic skip from a config is invisible.** The body of a loop or a config value is not in the source.
- **The scan is static.** It does not know whether the test actually ran; a runtime `.skip` outside the source is not found.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bbe993b2
js_test_skip  833e63c0
-->
