# The test sandbox — a pytest run lands in an OS sandbox, the real home is read-only

> The shared isolation plugin (`tests_isolation`) gives every test a temporary home *inside* the
> pytest process — but it only holds while the plugin is loaded and the test code cooperates. The
> sandbox is the outer line: it runs a test command under an OS sandbox (bubblewrap), so **whatever
> the test code does, and however pytest is launched**, a write into the real home fails with `EROFS`.
> Protection does not depend on the test code, on conftest loading, or on the plugin being active.

Search: os sandbox for pytest, real home read-only in tests, bubblewrap test run, test sandbox fail closed, full-suite slots and workers, test run selection

## 1. Why a second line

The plugin alone was not enough: a suite run as plain `python -m pytest src/` took its `HOME` from
the environment, the plugin was not active, and the real `~/.claude/settings.json`, `~/.claude.json`,
a venv console script and a systemd user unit were overwritten. The sandbox closes that gap at the
OS level — a write into the real home is refused by the kernel, not by a convention in the test code.

The automatic route (the re-exec below) needs the plugin loaded — and the plugin loads only where the
suite declared it: this package ships no `pytest11` entry point, so an install switches nothing on.
That is why the adoption itself is enforced: the `isolation` line of `deploy_precheck`
(`tests_isolation_adopt`) stops a repo whose conftest dropped the plugin, wrapped it into a
`try:`/`if:` branch, or never wrote it at all.

A suite that declares nothing still lands inside this wrapper when it is run through it: the fresh
`HOME` and the read-only real home come from the OS, not from the plugin. Proven by
`test_the_wrapper_isolates_a_suite_that_declares_nothing` — a temporary project with no conftest, our
plugin blocked with `-p no:`, writes into `HOME` while the launched home stays byte for byte as it
was. The wrapper is therefore the line that does not depend on anybody's declaration; the plugin is
the one that makes a bare `pytest` reach for the wrapper in the first place.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.tests_.tests_sandbox -- pytest src/
PYTHONPATH=clacoto-tools python -m clacoto_tools.tests_.tests_sandbox --full -- pytest -q
PYTHONPATH=clacoto-tools python -m clacoto_tools.tests_.tests_sandbox --no-sandbox -- pytest src/
PYTHONPATH=clacoto-tools python -m clacoto_tools.tests_.tests_budget status
```

The wrapper runs the command in the sandbox. `--full` forces a full-suite slot for a bare
whole-suite command; explicit paths and filters are left alone. `--no-sandbox` opts out for a run
that truly cannot be sandboxed. `tests_budget status` shows which full-suite slots are held;
`tests_budget slots N` sets the machine-wide cap.

## 3. The two ways in

* **the wrapper CLI** — `python -m clacoto_tools.tests_.tests_sandbox [--no-sandbox] [--full] -- <command...>` —
  runs any test command in the sandbox. The profile test commands of the ecosystem repos use it; the
  hook `claude_hook_test_sandbox` holds a plain `pytest` command that does not go through the
  wrapper and prints this command.
* **the automatic re-exec** — a plain `pytest` / `python -m pytest` also lands in the sandbox: the
  isolation plugin's `pytest_cmdline_main` hook sees the sandbox marker absent and re-runs the same
  arguments through `tests_sandbox_run` before the session starts. An xdist worker inherits the
  marker, so it does not re-exec.

## 4. The sandbox shape

Bubblewrap, unprivileged user namespaces. The whole root stays writable (`--bind / /` — the repo
under test and `/tmp` are the host's, a child process inherits all of it), the real home is re-mounted
read-only on top of it (`--ro-bind`), the run's own directory is bound writable on top of that (so a
`.pytest_cache` inside the repo still writes), `/dev`, `/proc` and `/dev/shm` are fresh mounts, and
`HOME`, the four `XDG_*` dirs and the temp trio `TMPDIR`/`TEMP`/`TMP` point at a fresh run root
made for the run — the root itself is bound writable on top of the read-only home, so a session
whose `TMPDIR` is a private scratch under its own home still gives the child a writable temp dir,
and everything the child makes as "temp" lands inside the run's tree. The network is **not**
unshared — a test that needs it keeps it.

The marker `CLACOTO_TESTS_SANDBOX=bwrap` is set in the sandboxed process; `CLACOTO_TESTS_SANDBOX_REAL_HOME`
names the home the write must fail on, for a proof test or a curious child.

## 5. Fail closed

When bubblewrap is not available the run **fails closed** (exit `70`, `EX_SOFTWARE`) with the reason
named, unless it opts out. A test run that cannot be sandboxed should not silently run unsandboxed.

## 6. Nesting

A run that already carries the marker — a nested re-exec from inside a sandbox — does not wrap again:
it runs directly in the sandbox it is already in, with a fresh home of its own. The sandbox shape is
inherited by child processes, so a nested bwrap is not needed (and, on a machine whose AppArmor
strips capabilities from bwrap children, is not even possible).

## 7. Opting out

A run that truly cannot be sandboxed opts out with `--no-sandbox` on the CLI or `CLACOTO_TESTS_SANDBOX_OFF=1`
in the environment; the env weighs the same from any entrance — the wrapper CLI and a plain pytest
re-exec. The marker still says "the wrapper saw this run" so the plugin does not re-exec. The opt-out
run keeps its environment, yet still owns a run root inside the family: pytest's temp root
(`PYTEST_DEBUG_TEMPROOT`) points at its `basetemp`, so the cleanup and the sweep below cover it too.

## 8. What the run leaves behind

A run cleans up after itself. The isolation plugin points pytest's basetemp inside the run's fresh
home (`<run home>/basetemp/<pid>`, inside the kept `<run home>/basetemp`), so everything a run
makes — the per-test homes, the xdist worker dirs, the neutral cwd stand — lives in one tree.
Before cleanup the wrapper relays the child's suite events from the fresh home into the real
journal through the seam. The wrapper then:

* **a passed run** (exit 0) removes the whole fresh home;
* **a failed run** keeps only `basetemp` — with the strict retention defaults the plugin sets
  for every suite (`tmp_path_retention_count = 1`, `tmp_path_retention_policy = "failed"`) only the
  failed tests' dirs are inside — and prints on stderr where they are; a failed run that never
  reached pytest leaves an empty basetemp and removes the whole tree;
* **a crashed run** (fail-closed exit 70) removes the whole fresh home like a pass.

Retained trees are bounded, and the bound is an AND — a tmpfs `/tmp` dies of inodes long before
bytes, and the incident this rule came from was exactly that: a hundred retained basetemps filled
the inode table while the bytes looked fine. On every start the wrapper sweeps its OWN family
(`clacoto-tests-sandbox-*` dirs carrying the tool's own marker — a `.runlock`, or, for roots made
before the lock, an `owner.pid` — whose wrapper is gone: a free `.runlock`, or a dead pid; a
family-named dir with neither marker is not the tool's work and stands untouched). Of those trees
it keeps the three most recent (`tests.sandbox_keep_failed` setting, `CLACOTO_TESTS_SANDBOX_KEEP`
env) that are not older than 24 hours (`tests.sandbox_keep_max_age_hours` setting,
`CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS` env): a tree stays only when both bounds let it — the cap
alone once kept gigabytes of yesterday's failures forever — and the rest goes; the result prints
in one line (`sandbox: kept 3 failed trees, removed 37 (2.1 G, 410k inodes)`). A hard guard sits
in front: when the temp dir's filesystem holds under 10 % free inodes or under 2 G free bytes,
the sweep goes down to one kept tree and says so on stderr. A live run
always holds its own dir with an exclusive flock taken the moment the root exists — the sweep
try-locks before it touches anything, because a lock is a fact across pid namespaces and pid
reuse while a pid is not — and nothing outside the family prefix is ever touched:
pytest's own `/tmp/pytest-of-<user>` is kept out of the picture by the `PYTEST_DEBUG_TEMPROOT`
routing above, not by deleting it.

## 9. How to check

```bash
# the wrapper runs a command in the sandbox
python -m clacoto_tools.tests_.tests_sandbox -- pytest src/

# a plain pytest also lands in the sandbox (the plugin re-execs)
pytest src/

# the proof: a tiny test writes to the real home, the write is refused
python -m pytest tests_/tests_sandbox_test.py -q -k real_home
```

The proof test (`test_plain_pytest_run_refuses_a_real_home_write` in `tests_sandbox_test.py`) runs a
tiny pytest file through plain `python -m pytest` against a **fake** real-home dir: the test writes to
`$REAL_HOME/x` and asserts the write is refused, and a pre-seeded `~/.claude/settings.json` is left
unchanged.

## 10. The price of a run: selection, slots, workers, memory

Before the sandbox wraps a command, both entrances hand it to `tests_budget`. A bare run without
the fast lane runs the whole suite; the plan is what makes an opted-in fast run cost what the
change touches, not what the suite weighs (measured 19.12: four cards ran the whole clacoto suite
at once, 32 xdist workers on 32 cores, load 71):

* **whole by default** — a pytest command with no explicit paths and no filters (`-k`, `-m`,
  `--lf`) runs the whole suite unless the caller asks for the fast lane with `--fast`,
  `CLACOTO_TESTS_FAST=1`, or the `tests.fast` setting (env `CLACOTO_TESTS_FAST_DEFAULT`). The
  dry plan prints `tests-budget: FULL — ...`; a test run without the flag or setting runs
  everything and takes a full-suite slot.
* **the opt-in selection** — when asked, the wrapper asks the seam (`tests_seam_select`) for the
  `code_deps_tests` decision against the repo's default branch and appends the selected test
  files. One plain summary line prints before the child starts:
  `tests-budget: fast selection 12 of 512 test files selected vs master — 4 changed file(s): a.py,
  b.py; run all with CLACOTO_TESTS_FULL=1 (or --full); no full-suite slot taken`. It names how
  many of how many test files, why, and how to run all.
* **the FULL case** — the default run, a selector FULL answer (a conftest, pytest config,
  dependencies, the isolation plugin, a hub module, an unmappable change), or the caller's
  `--full` / `CLACOTO_TESTS_FULL=1` takes one of the machine's **full-suite slots**:
  `CLACOTO_TESTS_SLOTS` (default 2), or the stored `tests.slots` setting (the env outranks it),
  lock files under the base run dir (`~/.cache/clacoto/runs/full-suite`, override
  `CLACOTO_TESTS_SLOT_DIR`). One pool for the whole machine: clacoto, plugins and every repo
  running through the base sandbox contend for the same slots. A waiting run prints that it waits
  and for whom (`waiting for a full-suite slot — 2 of 2 held: clacoto (pid 4242, 41 min),
  shop-api (pid 871, 12 min)`); a slot of a dead pid is taken over, as is one older than four
  hours. A selected run takes no slot.
* **the workers** — `tests.workers` (default 8, env `CLACOTO_TESTS_WORKERS`) names the width a
  full run without `-n` gets; the plan bounds any `-n`/`--numprocesses` by cores over active
  full runs, so two concurrent suites never ask for 64 workers on 32 cores. The plan cuts, it
  never widens: a profile number already smaller stands; `auto` takes the derived width; a run
  without xdist stays serial. `tests.dist` (default `worksteal`, env `CLACOTO_TESTS_DIST`) picks
  the xdist mode.
  A repository with a heavy suite names its own number, `[tool.clacoto.tests] workers` in
  `pyproject.toml`; the launcher takes it instead of the default, never more than a third of the
  processors. The env and a stored setting still win.
* **the memory cap** — the env `CLACOTO_TESTS_MEMORY_LIMIT_MB` over the stored
  `tests.memory_limit_mb` setting over the repository's own
  `[tool.clacoto.tests] memory_mib` in `pyproject.toml` over the shared default 3072 MiB. The
  dry plan prints `tests-budget: memory cap 4096 MiB (repository pyproject.toml
  [tool.clacoto.tests])` (or env/setting/default), so the winning source is visible; the
  systemd scope gets that value and `MemorySwapMax=0` unless the command already names its own
  `MemoryMax=`.
* **untouched** — commands with explicit paths, filtered runs, non-pytest commands, runs already
  inside a sandbox (the outer run owns the budget), trees with no git and trees with no seam
  subscriber when the fast lane is off pass byte for byte; `CLACOTO_TESTS_BUDGET_OFF=1` switches
  the plan off entirely.
* **the honest mark** — a selected run sets `CLACOTO_TESTS_FAST=1` in the child, so its
  `tests.run` event lands on the Tests page as a fast run; a full run records `fast: false`.
* **the other test settings** — `tests.check_timeout_s` (default 3600) and `tests.log_keep`
  (default 5) drive `deploy_integrate`'s check ceiling and log retention, not the sandbox.

Who holds the slots now: `PYTHONPATH=src:. python -m clacoto_tools.tests_.tests_budget`.

## 11. See also

* [`rule/testing_isolation.md`](../../../docs/rule/testing_isolation.md) §3 — the shared pytest isolation plugin (the second line).
* `clacoto_tools/tests_/tests_sandbox.py` — the sandbox module.
* `clacoto_tools/tests_/tests_budget.py` — the run plan: selection, the full-suite slots, the workers.
* `src/clacoto/clacoto/code_/code_deps_tests.py` — the selector behind the seam answer.
* `clacoto_tools/tests_/tests_isolation_adopt.py` — the adoption check behind the `isolation` precheck line.
* `src/clacoto/hook_/claude_hook/claude_hook_test_sandbox.py` — the hook that holds a plain pytest run.

The test step of a landing — [`tool/deploy_integrate.md`](../../../docs/tool/deploy_integrate.md) § 3
(the fast lane), § 1 (the `test` step).

## 12. Known problems

- `bwrap` missing fails closed. Install it or opt out with `--no-sandbox` deliberately.
- A run already inside the sandbox does not wrap again. It runs in the sandbox it is already in,
  with a fresh home.
- A selected run takes no slot. A full run waits for a shared slot and prints whom it waits for.
- A slot of a dead pid or older than four hours is taken over. A fresh live run keeps its slot.
- Explicit paths, filtered runs, non-pytest commands, and trees without a seam subscriber pass
  through unchanged.

## 13. Connecting a project from scratch

A project that never heard of Clacoto connects with one command, `tests_connect` — the
plan, the marked conftest block, the development dependency and the install into the
project's own interpreter, then `--check` proving a plain `pytest` entered the sandbox:

```bash
python -m clacoto_tools.tests_.tests_connect --apply
python -m clacoto_tools.tests_.tests_connect --check
```

The guide [`connect_test_sandbox`](../guide/connect_test_sandbox.md) is the whole job:
for whom, what changes, what may break at the first connection, and how to undo it. This
page stays the reference for the sandbox shape; the connection only switches it on.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          dc58913c
tests_budget  a56e59ca
tests_sandbox f862ae5e
-->
