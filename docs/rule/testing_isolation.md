# Testing Isolation — working data, live HTTP, the shared pytest plugin

> Tests never touch a working installation: the database is separate, outward sends are
> stubbed always, live HTTP is forbidden and watched by `http_mock_guard`, and the shared
> pytest plugin gives every session a temporary home and a clean environment.

Search: isolate tests from working data, no live http in tests, http mock guard watcher, shared pytest isolation plugin, temporary home per test

## 1. Isolation from working data

1. Tests are not run against a working installation. Never, "just to look" — either.
2. The test database is a separate one. A schema file that chooses the database itself
   **cannot** be applied "to the test database" without removing that line (see
   [database migrations](database_migrations.md) §2).
3. Ad-hoc verification scripts that open a connection pool are obliged to close it in
   `finally` — otherwise a dozen runs exhaust the working application's pool.
4. Tests that send something outward (mail, messengers, payments) are stubbed by default.
   A real send — only by an explicit flag.
5. A test does not depend on there being someone else's run on the installation. A common
   database and the cleanup of data created by tests by a sign (a name prefix, a separate
   schema) make this plot inevitable: a second run knocks down the first one's rows, and it
   falls on a `404` or an empty answer where the edit is nowhere relevant. It is treated by
   isolating a run's data — your own prefix on a file, a schema of its own, a retry on an
   absent row — not by the order of runs. While a dependency remains, this is an open gap:
   it is written in the documentation as a gap, a separate task is started, and a green run
   is not considered proven while the run was a single one. Before a run, check
   machine-like that there is no neighbor: `pgrep -af pytest`.

## 2. No live HTTP in tests

> **Tests use only a fake HTTP object.** A real client is not created and a real query
> does not go out — neither to a neighboring project, nor to a foreign site, nor anywhere
> except your own installation. Need an external call — that means you need a stub; there
> is no stub — that means the test must not be written.

There are three reasons, and each is verified by deed:

* **a test against a foreign system checks not us.** It reddens from a foreign restart,
  from a busy pool, from a renamed record — and is silent about the very thing it was
  written for;
* **it writes into a foreign system.** A run occupies a tab in a common pool; a login into
  a foreign site's API is an action under a live account, and frequent logins there are
  counted as suspicion and answered with a block. A block costs an account, not a query;
* **the important cannot be checked with them.** A busy browser, a stale token, a cut
  connection, "wait a moment" — you cannot wait for these at the needed second, and with a
  stub it is one line.

### 2.1 A watcher is mandatory: a promise here does not work

A stub is forgotten, and a **forgotten stub is not visible**: the test greens, it just goes
to a foreign system and does work there. So they check not eyes, but code —
`clacoto_tools/http_/http_mock.py`, one watcher for all projects:

```python
from http_.http_mock import http_mock_guard

@pytest.fixture(scope='session', autouse=True)
def no_outside_http():
    with http_mock_guard(allow=[('localhost', 8021), ('127.0.0.1', 8021)]):
        yield
```

### 2.2 Two things the watcher itself gets caught on

**Place it on HTTP, not on the socket.** A socket watcher is the first thing that comes to
mind, and it **does not catch**: different paths lead there (httpx, websockets, your own
clients), and you have to remember each new one. The httpx transport is one door for all
the process's clients; websockets are substituted separately, they have their own stack.

**Place it on the whole run, not on a test.** Some work outlives the test that started it:
an endpoint replies at once and writes its data down later. That work continues past the
next test and may only stop at the end of the run — where the watcher, removed with its
test, does not exist.

⚠ **A socket watcher on each test is green while the suite logs into the live site under
live accounts** — and feeds its failed-login counter, because of which the site closes the
whole project address. The leak shows only in a log of external queries read with the
eyes.

### 2.3 Stubs turn on always, not on request

The stub fixtures are **`autouse`**. While they were asked for by name, a forgotten test
went to the live system; tests that ask for a stub by name get the same object.

## 3. The shared pytest isolation plugin

`clacoto_tools.tests_.tests_isolation` is **one plugin for every suite** — the layer's own
suite, the extension plugin repos, any project that runs pytest against the layer. The
adoption point is one line in the suite's root conftest — **mandatory, and unconditional**:

```python
pytest_plugins = ['clacoto_tools.tests_.tests_isolation']   # module level, not inside try:/if:
```

The layer declares no `pytest11` entry point, so installing it loads nothing anywhere — an
installed dependency is not a choice, and a suite must not inherit an isolation it never asked
for. The channels a project may use instead are its OWN words: the manifest entry it ships itself,
or the pytest `-p` name it puts in its ini. `tests_isolation_adopt` counts both, pytest dedupes the
load ways by module name, and a repo that writes the plugin twice pays for one load. Whichever
channel a repo picks, the conftest line is where adoption is visible to a reader. The `isolation` line of `deploy_precheck` (`tests_isolation_adopt`) reads
exactly it: a suite whose conftest does not declare the plugin, or declares it inside a
`try:`/`if:` branch, is a `stop` — a branched line is skipped on the machine where the base
is not installed, which is precisely the machine that needs the isolation. And with the
line present and the plugin not importable, pytest fails while loading the conftest — a
suite without the isolation refuses to start.

⚠ **Asked of the ecosystem only.** The line is owed by a repository that runs pytest
**against the layer**; a standalone project — its own dependencies, the layer named nowhere
— is not asked to import what it never chose. `clacoto.project.project.project_is_clacoto(root)`
answers that, and the repository's own `.clacoto/dsh.json` may state it outright as
`"clacoto_conventions": false` or `true`. Where the answer is no, `deploy_precheck` prints
one `conventions` line — "not a Clacoto project — conventions skipped" — instead of this
and the other house-rule findings; the rule for the repositories that do belong here is
unchanged.

What every session gets, for free:

1. **a temporary `HOME` per test** — `XDG_CACHE_HOME` and `XDG_CONFIG_HOME` inside it too,
   so a cache or config write lands in the temp home, never in the real `~` (the layer's
   own journals: `~/.cache/claude_recipe_show/recipes.jsonl`,
   `~/.cache/tool_usage/usage.jsonl` stay still); a test that sets a home of its own keeps
   working — the redirect follows the environment;
2. **a clean console environment** — every session-id name the usage journal reads is
   dropped (the names come from `TOOL_USAGE_SESSION_ENV`, never copied), and
   `CLACOTO_USAGE_PROBE=1` is set: a suite run is a probe, its journal records are
   probe+synthetic and the decisions report drops them — a test's searches never land in
   the human's journals;
3. **the real home watched** — per test by size and mtime (a changed watched file fails the
   run), at the end of the session by content (every move is a line of the end report,
   including a file that moves on its own), and by an audit hook (`tests_live_home_guard`)
   that records every write under the real home's watched subtrees and every subprocess env
   that drops or spells out the real `HOME`; the session fails listing the offending test
   ids, with only the toolchain's `__pycache__` / `.pyc` / `.pyc.<pid>` bytecode traffic
   exempt.

A test that truly needs the machine's real environment opts out with the marker:

```python
@pytest.mark.clacoto_real_env
def test_reads_the_real_environment(): ...
```

The whole-run escape hatch `CLACOTO_TESTS_ALLOW_REAL_HOME=1` mutes the live-HOME guard for
an intentional run against the real machine; the marker is the per-test opt-in.

**The smoke probes are covered by the same plugin**: `deploy_smoke_env_clean` keeps the
caller's `HOME`, so under the suite every probe inherits the temporary home and its
`~/.cache` writes land there — the leak where a probe wrote into the real `~/.cache`
journals is closed by the plugin, not by a change in `deploy_smoke`. The clean env also
drops `PYTEST_CURRENT_TEST` (so a probe reaches the catalog disk cache instead of
rebuilding the layer inventory) and restores the test model guard when the caller has it
(so a probe never spawns the real encoder daemon or loads a model).

The plugin is the second line of defence. The first is an **OS-level sandbox**: a plain
`pytest` or `python -m pytest` re-execs itself under `bwrap` before any test code runs, with
the real home bound read-only and a fresh temporary home in its place — a write into the
real `~` fails `EROFS` whatever the test does, and the sandbox is inherited by xdist
workers and subprocesses. It is a wrapper command and a pytest hook, not a test-code
convention. See [`tool/tests_sandbox.md`](../../clacoto-tools/docs/tool/tests_sandbox.md).

The same entrances **plan the run's price** (`tests_budget`,
[`tests_sandbox.md`](../../clacoto-tools/docs/tool/tests_sandbox.md) §10): a bare
`pytest -q -n 8` runs the whole suite by default — no flag or setting, no silent selection.
The fast lane is opt-in: `--fast`, `CLACOTO_TESTS_FAST=1`, or the `tests.fast` setting makes
the plan ask `code_deps_tests` for the selection against the default branch, and its one
summary line names the selected and total test files, the reason, and the
run-all switch (`CLACOTO_TESTS_FULL=1` / `--full`). A whole-suite run — the default, or a selector FULL
answer — waits for one of the machine's full-suite slots (default 2); its `-n` is
`tests.workers` (default 8), cut by cores over the active runs and never widened. The memory
scope is the env `CLACOTO_TESTS_MEMORY_LIMIT_MB` over the `tests.memory_limit_mb` setting
over the repository's `[tool.clacoto.tests] memory_mib` in `pyproject.toml` over the shared
default 3072 MiB; the dry plan prints the value that won and its source. Runs with explicit
paths and filtered runs pass untouched.

**The plugin is a universal tool ([ecosystem](../rule/ecosystem.md) §1.1, rule 8): it
imports no core module.** Its core-side jobs — writing the suite's `tests.run` /
`tests.memory` events into the unified journal, clearing the core's process-lifetime caches
between tests, and answering the run planner with the test selection — reach the core
through a universal seam the core *subscribes* to — `tests_/tests_seam.py`, entry-point
group `clacoto.tests_seam`. They are done by the core subscriber
(`clacoto/clacoto_tests_seam.py`, declared in the layer's `pyproject.toml`); the plugin only
decides whether a session emits and hands it the launch context. The seam discovers the
subscription installed (metadata) or, in a source checkout, straight from the layer's
`pyproject.toml` — so a suite that never imports the core still records its events. The
no-real-model guard ([testing model](testing_model.md) §1) is universal too
(`tests_/tests_model_guard.py`). An absent subscriber degrades softly: the isolation keeps
working, only the journal write and the core caches are skipped.

## 4. Why

A test that touches working data or the network leaves state behind and fails on another machine; a temporary home and a guard keep it repeatable.

## 5. Example

❌ A test that writes to the working database and calls a live HTTP endpoint.
✅ A separate test database, a stubbed outward call, and the shared isolation plugin.
