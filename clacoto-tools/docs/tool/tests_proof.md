# tests_proof — does the change's tests notice the change?

> One command answers, for a git change and its test command, whether every
> changed executable line runs and whether putting a changed function back
> to its old body makes a test fall. Counts, never scores.

Search: changed lines run by tests, revert a function and see a test fall, weak test check, tests_proof

## 1. Purpose

Logic changes, no test notices, the fault reaches production. `tests_proof`
gives exact mechanical answers instead of a feeling: two runs over the same
code give the same answer, and nothing depends on time, randomness, network
or date. The answer is a count and a list of `file:line` rows, never a
percentage.

## 2. Commands

```bash
python -m clacoto_tools.tests_.tests_proof [repo] [--base REF] [--command CMD] [--only lines,revert]
```

- `repo` defaults to the current directory; `--head` defaults to `HEAD`.
- `--base` defaults to the merge base with the default branch (`master`,
  then `main`, then `origin/HEAD`).
- `--command` defaults to `python -m pytest -q -p no:cacheprovider`.
- Exit code is 0 with no findings, 1 with findings, 2 on a usage error.
  `--json` prints the same result as JSON.

The tool imports no `clacoto` and no project code: it works in any project
with a git history and a test command.

## 3. The two checks

### 3.1 Changed lines run (`tests_proof_lines`)

Every added executable line of the change must be executed by at least one
test (a line executed only at import counts as run by the suite). The
Python adapter reads `git diff -U0`, keeps only lines that belong to a
statement in the new file's AST, and traces one test run with a small
pytest plugin recording, per test node, the lines executed during the test.

A line that genuinely cannot run in tests gets a written confirmation with
a reason in `tests_proof_confirms.json` at the repository root:

```json
{"confirms": [{"file": "src/calc.py", "hash": "<sha256 of the stripped line>",
               "reason": "platform-only path, tested on the device"}]}
```

The confirmation is bound to the line's content hash: edit the line and the
confirmation expires, and the line is reported again.

### 3.2 Reverts fall (`tests_proof_revert`)

In a temporary copy of the new code, each changed function is spliced back
to its old body one at a time, and only the tests that execute it (from
check 1's coverage map) are run. At least one must fail; otherwise the
function is listed as `weak`. A function new in the change has only
check 1. When the signature changed too, the old body under the new
signature is tried first: a fall only with the full old definition is
reported apart as `signature_only` — it proves the call sites, not the
logic. A function no test executes is reported as `no_test_executes`.

## 4. The frame and later checks

The frame (`tests_proof`) runs the registered checks in order; check 1's
coverage map feeds check 2, so the suite is traced once. A later check is
one file with the same shape: it takes a `ctx` of
`{'repo', 'base', 'head', 'command'}` and returns findings of
`{'check', 'kind', 'file', 'line', 'message'}`. Planned, not built:
weakened tests, tests that cannot fail, a fix with a test failing on old
code, stubs equal to the real signature, order, leftovers, error branches,
counters, old-versus-new answers, parameter pairs, invariants.

## 5. Languages

Language lives behind an adapter answering four questions: which added
lines are executable, which tests run which lines, which functions changed
body, and what a revert splice looks like. `tests_proof_lang_python`
answers them with `git diff`, the `ast` module, a `sys.settrace` pytest
plugin and a source-range splice. A PHP/PHPUnit adapter answers the same
four with `git diff`, a token pass over the PHP source, a PHPUnit coverage
driver and a function-range splice; the two checks do not change.

## 6. Samples

`clacoto_tools/tests_/tests_proof_samples/` holds a good and a broken
project per check, each as a base and a head commit with a recorded
expected answer. `tests_proof_samples_test.py` builds the repos and runs
the command in a clean environment (`env -i`, no `clacoto` installed) and
gets the same answer.

## 7. Known problems

- Check 1 traces with `sys.settrace`: a suite that depends on
  entry-point pytest plugins runs without them (conftest plugins still
  load), so a finding can come from a plugin, not from the change.
- Check 2 reverts by source splice: a function moved between classes or
  re-indented in the change may splice into a wrong indent and fail for
  that reason; read the finding before trusting it.
- A test that fails on the new code makes the function `baseline_red`:
  fix the test first, then judge the revert.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          55ed9644
clacoto_tools.tests_.tests_proof_samples.lines_bad.base.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_bad.head.calc dac80563  unverified
clacoto_tools.tests_.tests_proof_samples.lines_good.base.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_good.head.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.revert_bad.base.calc 8f3a7598  unverified
clacoto_tools.tests_.tests_proof_samples.revert_bad.head.calc 8f3a7598  unverified
clacoto_tools.tests_.tests_proof_samples.revert_good.base.calc 8f3a7598  unverified
clacoto_tools.tests_.tests_proof_samples.revert_good.head.calc 8f3a7598  unverified
tests_proof   448601fe  unverified
tests_proof_lang_python 45809697  unverified
tests_proof_lines 3dc53a1e  unverified
tests_proof_revert 228777b2  unverified
-->
