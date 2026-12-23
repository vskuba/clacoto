# tests_proof — does the change's tests notice the change?

> One command answers, for a git change and its test command, whether every
> changed executable line runs, whether putting a changed function back to
> its old body makes a test fall, whether the changed tests stay strong,
> whether a fix is proven, and whether test stubs match the real signatures.
> Counts, never scores.

Search: changed lines run by tests, revert a function and see a test fall, weak test check, weakened test check, tests that cannot fail, fix proof, stub signature check, tests_proof

## 1. Purpose

Logic changes, no test notices, the fault reaches production. `tests_proof`
gives exact mechanical answers instead of a feeling: two runs over the same
code give the same answer, and nothing depends on time, randomness, network
or date. The answer is a count and a list of `file:line` rows, never a
percentage.

## 2. Commands

```bash
python -m clacoto_tools.tests_.tests_proof [repo] [--base REF] [--head REF] \
    [--command CMD] [--only lines,revert,weakened,cannot_fail,fix,stub] [--fix]
```

- `repo` defaults to the current directory; `--head` defaults to `HEAD`.
- `--base` defaults to the merge base with the default branch (`master`,
  then `main`, then `origin/HEAD`).
- `--command` defaults to `python -m pytest -q -p no:cacheprovider`.
- `--fix` runs the fix check even when the commit does not say it repairs a
  fault.
- Exit code is 0 with no findings, 1 with findings, 2 on a usage error.
  `--json` prints the same result as JSON.

The tool imports no `clacoto` and no project code: it works in any project
with a git history and a test command.

## 3. The six checks

### 3.1 Changed lines run (`tests_proof_lines`)

Every added executable line of the change must be executed by at least one
test (a line executed only at import counts as run by the suite). The
Python adapter reads `git diff -U0`, keeps only lines that belong to a
statement in the new file's AST, and traces one test run with a small
pytest plugin recording, per test node, the lines executed during the test.
The trace starts at module level, before the first conftest and the first
import of the product code, and child processes started by tests report
too (the plugin is also loaded as `sitecustomize` in the child). When a
test hands a child an environment without the trace markers, the child's
lines cannot be seen; an uncovered line is then settled by planting an
exit with a marker file before its statement in a copy of the repository
and running the same test command again there (all tests of the run, not
only the traced ones): marker present means run, absent means `not_run`.
A trace that hits its time limit reports `not_finished` instead of a
silent 0.

A line that genuinely cannot run in tests gets a written confirmation with
a reason in `tests_proof_confirms.json` at the repository root:

```json
{"confirms": [{"file": "src/calc.py", "hash": "<sha256 of the stripped line>",
               "reason": "platform-only path, tested on the device"}]}
```

The confirmation is bound to the line's content hash: edit the line and the
confirmation expires, and the line is reported again.

### 3.2 Reverts fall (`tests_proof_revert`)

In temporary copies of the new code, each changed function is spliced back
to its old body one at a time, and only the tests that execute it (from
check 1's coverage map) are run. Up to four functions are checked side by
side, each in its own copy, stopping at the first test that falls. At least
one must fail; otherwise the function is listed as `weak`. A function new
in the change has only check 1; a changed test function itself is no
revert candidate (reverting a stronger test to its old body passes on the
new code by construction), and neither is a function whose old and new
code differ only in docstrings, comments or layout.
When the signature changed too, the old
body under the new signature is tried first: a fall only with the full old
definition is reported apart as `signature_only` — it proves the call
sites, not the logic. A function no test executes is reported as
`no_test_executes`. When the executing tests are already red on the new
code, nothing can be said: one `baseline_red` line names the red tests
instead of one finding per function. A run that hits its time limit
reports `not_finished` instead of a silent 0.

A `weak` function is controlled once: the copy of that function is
replaced with `raise AssertionError` and the same tests run again. If they
still pass, they load another copy (an editable install or an absolute
path), and the finding becomes `not_from_copy` naming the file the trace
really executed. If the control also cannot tell which file was loaded, the
finding is `cannot_tell` instead of green.

### 3.3 Weakened tests (`tests_proof_weakened`)

For changed test files, the base and head test functions are compared as
syntax trees, not as text: a moved or reformatted test gives no finding.
The findings are:

- `assertion_removed` — an assertion was removed from an existing test;
- `test_removed` — a test was removed while the function it ran still
  exists (the base trace is used when cheap, otherwise `cannot_tell`);
- `skip_added` — a skip/xfail decorator, `pytest.skip` or
  `pytest.importorskip` was added;
- `loosened` — an exact comparison became looser (`==` to `in`, `>=`, a
  bare truth check, or `pytest.raises(X)` to a base class of `X`);
- `not_finished` — the base trace hit its time limit, so the removed test
  could not be judged.

A changed expectation is not a weakening one can prove, so it is not a
finding: a check that is sometimes wrong is not used by anybody.

A written confirmation in `tests_proof_confirms.json` can suppress a
finding, bound to the test function's content hash:

```json
{"confirms": [{"check": "weakened", "file": "tests/test_calc.py",
               "hash": "<sha256 of the test function source>",
               "reason": "the old value is documented elsewhere"}]}
```

The hash is `tests_proof_weakened_hash` over the test source from its first
decorator to its last line. Changing the test content expires the
confirmation.

### 3.4 Tests that cannot fail (`tests_proof_cannot_fail`)

For changed test files, a test is reported when it has no assertion at all
(no `assert`, `pytest.raises`/`warns`, `mock.assert_*`, or a call to a
helper that asserts and is defined in the test file or `conftest.py`), when
its assertion is constant (`assert True`, a string, a tuple, or the same
expression on both sides), when an assertion follows an unconditional
`return`, or when its only assertion sits in an `if`/`except` branch that
did not run in the trace. The last case reports `conditional_assertion`
when the trace proves the line did not run and `cannot_tell` when the trace
cannot settle it. Confirmations use the same `tests_proof_confirms.json`
with `"check": "cannot_fail"` and the hash from
`tests_proof_cannot_fail_hash`.

### 3.5 A fix with a failing old test (`fix`)

The check is named `fix`; its module is `tests_proof_repair`. It runs only
when a commit subject between base and head starts with the word `fix`
(case-insensitive) or the current branch name starts with `fix`, or when
`--fix` is given. Head tests are run over the head
sources and over a copy of the base sources: at least one test must fail on
old code and pass on new code. A failure that happens only because a name
does not exist on the old code is named `new_name_only` and does not prove
the fix. With no confirming test the finding is `not_proven`; there is no
confirmation file for this check.

### 3.6 Stubs match the real signature (`tests_proof_stub`)

In changed test files, a function given to `monkeypatch.setattr`,
`mock.patch(..., new=)`, `side_effect`, or assigned over a module
attribute is judged at the call sites of the patched name in the module
where it is patched: each call is bound to both the stub signature and the
real signature read from the syntax tree of the real module. A name the
checkout does not contain — a standard library or an installed package —
is read in a child process: the module is imported and `inspect.signature`
answers; a class is read by its `__init__` (a class stub too). A call the
stub accepts and the real function refuses is the fault — a call with
`*args`/`**kwargs` that cannot be bound is no finding at all and is
counted only in one closing line:

- `call_refused` — a call site of the patched name binds to the stub but
  not to the real function;
- `async_mismatch` — an async stub for a normal function or the reverse;
- `missing_target` — the target does not exist in the real module;
- `cannot_tell` — the real module cannot be resolved, or a builtin has
  no signature (one line per name, not per place);
- `unbound_calls` — one closing line counting the `*args`/`**kwargs`
  call sites that could not be bound.

### 3.7 Confirmations

`tests_proof_weakened` and `tests_proof_cannot_fail` share
`tests_proof_confirms.json` at the repository root with the existing line
confirmations. A row carries `check` (`weakened` or `cannot_fail`), `file`,
`hash` and `reason`; a changed test expires it. Line rows keep their old
shape and are unaffected by the new `check` field.

## 4. The frame and later checks

The frame (`tests_proof`) runs the registered checks in order; check 1's
coverage map feeds check 2, so the suite is traced once. A later check is
one file with the same shape: it takes a `ctx` of
`{'repo', 'base', 'head', 'command'}` (plus `'fix'` for the opt-in fix
flag) and returns findings of
`{'check', 'kind', 'file', 'line', 'message'}`. Planned, not built: order,
leftovers, error branches, counters, old-versus-new answers, parameter
pairs, invariants.

## 5. Languages

Language lives behind an adapter answering the questions: which added
lines are executable, which tests run which lines, which functions changed
body, what a revert splice looks like, which test files changed, which
files a run really loaded, and the coverage of selected test nodes.
`tests_proof_lang_python` answers them with `git diff`, the `ast` module, a
`sys.settrace` pytest plugin and a source-range splice. A PHP/PHPUnit
adapter answers the same with `git diff`, a token pass over the PHP source,
a PHPUnit coverage driver and a function-range splice; the checks do not
change.

## 6. Samples

`clacoto_tools/tests_/tests_proof_samples/` holds a good and a broken
project per check, each as a base and a head commit with a recorded
expected answer (`lines`, `revert`, `weakened`, `cannot_fail`, `fix`,
`stub`, plus the not-from-copy revert control and the dropped-environment
line cases). `tests_proof_samples_test.py` builds the repos and runs the
command in a clean environment (`env -i`, no `clacoto` installed) and gets
the same answer. The same test plants every changed line of the line
samples: a `not_run` line planted leaves the tests green and a line called
run planted makes them fall. Another test runs a full check and asserts
the caller's temp folder stays empty: the test command's `TMPDIR`, `TEMP`
and `TMP` point inside the tool's own temporary tree, so temp files a
test harness leaves behind are removed with it.

## 7. Known problems

- Check 1 traces with `sys.settrace`: a suite that depends on
  entry-point pytest plugins runs without them (conftest plugins still
  load), so a finding can come from a plugin, not from the change.
- Check 2 reverts by source splice: a function moved between classes or
  re-indented in the change may splice into a wrong indent and fail for
  that reason; read the finding before trusting it.
- A test that fails on the new code makes one `baseline_red` line naming
  the red tests: fix the tests first, then judge the reverts.
- `weakened` and `cannot_fail` read Python syntax trees and the trace of
  changed test files: dynamically generated tests or assertions inside
  helpers from another package may be reported as `cannot_tell`, not
  guessed.
- `fix` runs the changed tests twice and can be slow on a large change;
  it is opt-in by the commit subject or `--fix`.
- `stub` reads the real module from the checkout: an installed third-party
  or dynamically built function has no syntax tree and becomes
  `cannot_tell`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2668e01b
clacoto_tools.tests_.tests_proof_samples.cannot_fail_bad.base.calc 567f44d4  unverified
clacoto_tools.tests_.tests_proof_samples.cannot_fail_bad.head.calc 567f44d4  unverified
clacoto_tools.tests_.tests_proof_samples.cannot_fail_good.base.calc 567f44d4  unverified
clacoto_tools.tests_.tests_proof_samples.cannot_fail_good.head.calc 567f44d4  unverified
clacoto_tools.tests_.tests_proof_samples.fix_good.base.calc 58afbf1b  unverified
clacoto_tools.tests_.tests_proof_samples.fix_good.head.calc 58afbf1b  unverified
clacoto_tools.tests_.tests_proof_samples.fix_new_name_bad.base.calc 4656b75f  unverified
clacoto_tools.tests_.tests_proof_samples.fix_new_name_bad.head.calc 57920b19  unverified
clacoto_tools.tests_.tests_proof_samples.fix_unproven_bad.base.calc 58afbf1b  unverified
clacoto_tools.tests_.tests_proof_samples.fix_unproven_bad.head.calc 58afbf1b  unverified
clacoto_tools.tests_.tests_proof_samples.lines_bad.base.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_bad.head.calc dac80563  unverified
clacoto_tools.tests_.tests_proof_samples.lines_child.base.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_child.head.calc 8d3a4579  unverified
clacoto_tools.tests_.tests_proof_samples.lines_child_env_drop.base.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_child_env_drop.head.calc 8d3a4579  unverified
clacoto_tools.tests_.tests_proof_samples.lines_child_env_drop_not_run.base.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_child_env_drop_not_run.head.calc 8d3a4579  unverified
clacoto_tools.tests_.tests_proof_samples.lines_good.base.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_good.head.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_import.base.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.lines_import.head.calc 5a9e757a  unverified
clacoto_tools.tests_.tests_proof_samples.revert_bad.base.calc 8f3a7598  unverified
clacoto_tools.tests_.tests_proof_samples.revert_bad.head.calc 8f3a7598  unverified
clacoto_tools.tests_.tests_proof_samples.revert_good.base.calc 8f3a7598  unverified
clacoto_tools.tests_.tests_proof_samples.revert_good.head.calc 8f3a7598  unverified
clacoto_tools.tests_.tests_proof_samples.revert_not_from_copy_bad.base.calc 58afbf1b  unverified
clacoto_tools.tests_.tests_proof_samples.revert_not_from_copy_bad.head.calc 58afbf1b  unverified
clacoto_tools.tests_.tests_proof_samples.stub_bad.base.calc 7e023944  unverified
clacoto_tools.tests_.tests_proof_samples.stub_bad.head.calc a55c6044  unverified
clacoto_tools.tests_.tests_proof_samples.stub_good.base.calc 7e023944  unverified
clacoto_tools.tests_.tests_proof_samples.stub_good.head.calc 7e023944  unverified
clacoto_tools.tests_.tests_proof_samples.weakened_bad.base.calc 567f44d4  unverified
clacoto_tools.tests_.tests_proof_samples.weakened_bad.head.calc 567f44d4  unverified
clacoto_tools.tests_.tests_proof_samples.weakened_good.base.calc 5cb1ff36  unverified
clacoto_tools.tests_.tests_proof_samples.weakened_good.head.calc 567f44d4  unverified
tests_proof   e2f99100  unverified
tests_proof_cannot_fail 87ec2e71  unverified
tests_proof_lang_python 9f0725c6  unverified
tests_proof_lines 1b85d438  unverified
tests_proof_repair 1cc64d2b  unverified
tests_proof_revert 65c579c3  unverified
tests_proof_stub 0242b57e  unverified
tests_proof_weakened 89a43c66  unverified
-->
