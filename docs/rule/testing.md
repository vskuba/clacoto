# Testing Rules — a check after implementation

> Functionality is not considered ready until it is verified by a run. The main suite is
> **integration, over HTTP, against a raised application**, under a dedicated test account.

## 1. A mandatory check after implementation

The minimum that is done **always**, before the words "ready":

1. **Syntax/import** — the module is imported, and not just "looks right".
2. **Searching old references** — `grep` over the former names after a rename: string
   calls, configs, documentation, templates. Static analysis does not see them.
3. **Schema changes** — applied and verified with a query (see `rule/database.md`).
4. **A working call** — at least one real call of the whole path: an endpoint, a tool,
   a scheduler task. Not "the code looks correct", but "it executed and returned what was expected".
5. **A knowingly bad input** — empty, absent, too big, of a wrong type.

Point 4 is the most skipped and the most valuable. Three of four errors are found exactly by it.

## 2. The integration suite

The tests hit a **running application over HTTP**, like a real client. The reason: this way
the whole chain is checked — routing, authorization, schemas, the DB, serialization. A unit test
on a function will not catch a forgotten permission check on a route.

Requirements:

- **the application must be running** — this is the suite's precondition, and it is written in the
  documentation; otherwise the first run looks like a mass failure
- the base URL is from the environment, with a local default value
- one authorized-session fixture, reused by all tests
- the tests **do not depend on order** and clean up the data they created
- the async mode is configured in the suite's config, not with a decorator on each test

### A test's name

A name is **in Latin letters**, like any identifier (`rule/code.md`, section 1). Cyrillic
breaks the `-k` selection: you have to type the name by hand, and mid-command you need another
layout. The test's docstring, meanwhile, is in **English** and explains what exactly is caught
(the old "in Russian" line was stale — the measured tree is 98.7% English; `rule/code.md` §1.2).

A test lives **next to the module it tests** — `<module>_test.py` beside `<module>.py`, in both
trees; a `tests/` suite dir is for cross-cutting tests only. The mechanical shape (names,
docstrings, asserts, order, the no-live-network stub) is the **test profile** of `code_lint`,
assembled in `docs/rule/pattern_tool.md` ("The test file") and checked by `cct code_.code_lint`.

A name is built from the checked module's prefix and an English phrase about the essence — in the same
namespace as the function itself:

```
test_task_state_late_round_skips_closed_subtask   # .clacoto/tools/project/task/task_state.py
test_llm_reasoning_disable_falls_back_to_minimal  # llm.reasoning_disable
```

The prefix is not an ornament: `pytest -k "task_state"` works by it, and by a fallen name
you immediately see which module broke. Transliteration does not do — `test_nezakrytuyu` is
not readable in any language, a name must be translated in words.

## 3. The test account

**A separate full-fledged account, not an admin one** (see `rule/auth.md`) — so that in logs and
traces it is visible who exactly acted: a human or the suite.

The chain of getting credentials:

1. the process's environment variables,
2. if empty — the local environment file (`.env.local`),
3. if empty — the test does not "fall silently", but **explicitly reports there are no credentials**.

A login and a password are **never in the tests' code** and not in the repository.

## 4. What must be checked

| Area | Check |
|---------|----------|
| Rights | a call under a limited role → 403, not 200 |
| Field policies | an attempt to write a forbidden field → the field did not change |
| Validation | empty, zero, negative, huge values |
| Idempotency | a repeat call does not create a duplicate |
| Ownership | access to someone else's identifier → 404/403 |
| Error format | an error in the common format, without a traceback inside the answer |

"Checked under an admin" is not checked. Rights break exactly on limited roles.

## 5. Isolation from working data

1. Tests are not run against a working installation. Never, "just to look" — either.
2. The test database is a separate one. A schema file that chooses the database itself **cannot** be
   applied "to the test database" without removing that line (see `rule/database.md`).
3. Ad-hoc verification scripts that open a connection pool are obliged to close it in
   `finally` — otherwise a dozen runs exhaust the working application's pool.
4. Tests that send something outward (mail, messengers, payments) are stubbed by
   default. A real send — only by an explicit flag.
5. A test does not depend on there being someone else's run on the installation. A common database and
   the cleanup of data created by tests by a sign (a name prefix, a separate schema) make this
   plot inevitable: a second run knocks down the first one's rows, and it falls on a `404` or
   an empty answer where the edit is nowhere relevant. It is treated by isolating a run's data — your own
   prefix on a file, a schema of its own, a retry on an absent row —
   not by the order of runs. While a dependency remains, this is an open gap: it is written
   in the documentation as a gap, a separate task is started, and a green run is not considered
   proven while the run was a single one. Before a run, check machine-like that
   there is no neighbor: `pgrep -af pytest`.

## 5.1 ⚠⚠ There is no live HTTP in tests

> **Tests use only a fake HTTP object.** A real client is not created and a real query does not
> go out — neither to a neighboring project, nor to a foreign site, nor anywhere except your own
> installation. Need an external call — that means you need a stub; there is no stub — that means the test must not be written.

There are three reasons, and each was verified by deed:

* **a test against a foreign system checks not us.** It reddens from a foreign restart, from a busy pool,
  from a renamed record — and is silent about the very thing it was written for;
* **it writes into a foreign system.** A run occupies a tab in a common pool; a login into a foreign site's
  API is an action under a live account, and frequent logins there are counted
  as suspicion and answered with a block. A block costs an account, not a query;
* **the important cannot be checked with them.** A busy browser, a stale token, a cut connection,
  "wait a moment" — you cannot wait for these at the needed second, and with a stub it is one line.

### A watcher is mandatory: a promise here does not work

A stub is forgotten, and a **forgotten stub is not visible**: the test greens, it just goes to
a foreign system and does work there. So they check not eyes, but code —
`clacoto_tools/http_/http_mock.py`, one watcher for all projects:

```python
from http_.http_mock import http_mock_guard

@pytest.fixture(scope='session', autouse=True)
def no_outside_http():
    with http_mock_guard(allow=[('localhost', 8021), ('127.0.0.1', 8021)]):
        yield
```

### ⚠⚠ Two things the watcher itself gets caught on

**Place it on HTTP, not on the socket.** A socket watcher is the first thing that comes to
mind, and it **does not catch**: different paths lead there (httpx, websockets, your own
clients), and you have to remember each new one. The httpx transport is one door for all the
process's clients; websockets are substituted separately, they have their own stack.

**Place it on the whole run, not on a test.** Part of the work goes into background
tasks a test does not wait for (an endpoint answers right away, and takes the data down later). Such a
task lives until the next test or until the run's end — when the watcher, removed together
with its own test, no longer stands.

⚠ **This is not theory.** In ExampleAi a socket watcher stood on each test and was
green, while the suite **four times per run** logged into the live site under
live accounts — and fed its failed-login counter, because of which the site
closed the whole project address. They saw this only when they started a log of external
queries and read it with their eyes.

### Stubs turn on always, not on request

The stub fixtures are **`autouse`**. While they were asked for by name, a forgotten test went to
the live system; tests that ask for a stub by name get the same object.

## 5.2 The shared pytest isolation plugin

`clacoto_tools.tests_.tests_isolation` is **one plugin for every suite** — the layer's own suite, the
extension plugin repos, any project that runs pytest against the layer. The adoption point is
one line in the suite's root conftest — **mandatory, and unconditional**:

```python
pytest_plugins = ['clacoto_tools.tests_.tests_isolation']   # module level, not inside try:/if:
```

An installed layer also brings the `pytest11` entry point, which loads the plugin by itself;
pytest dedupes the two load ways by the module name, so where the plugin is already loaded the
conftest line costs nothing — but it must stand: it is the place where adoption is visible. The
`isolation` line of `deploy_precheck` (`tests_isolation_adopt`) reads exactly it: a suite whose
conftest does not declare the plugin, or declares it inside a `try:`/`if:` branch, is a `stop` —
a branched line is skipped on the machine where the base is not installed, which is precisely
the machine that needs the isolation. And with the line present and the plugin not importable,
pytest fails while loading the conftest — a suite without the isolation refuses to start.

⚠ **Asked of the ecosystem only.** The line is owed by a repository that runs pytest **against
the layer**; a standalone project — its own dependencies, the layer named nowhere — is not asked
to import what it never chose. `project_.project.project_is_clacoto(root)` answers that, and the
repository's own `.clacoto/dsh.json` may state it outright as `"clacoto_conventions": false` or
`true`. Where the answer is no, `deploy_precheck` prints one `conventions` line — "not a Clacoto
project — conventions skipped" — instead of this and the other house-rule findings; the rule for
the repositories that do belong here is unchanged.

What every session gets, for free:

1. **a temporary `HOME` per test** — `XDG_CACHE_HOME` and `XDG_CONFIG_HOME` inside it too, so a
   cache or config write lands in the temp home, never in the real `~` (the layer's own journals:
   `~/.cache/claude_recipe_show/recipes.jsonl`, `~/.cache/tool_usage/usage.jsonl` stay still);
   a test that sets a home of its own keeps working — the redirect follows the environment;
2. **a clean console environment** — every session-id name the usage journal reads is dropped (the
   names come from `TOOL_USAGE_SESSION_ENV`, never copied), and `CLACOTO_USAGE_PROBE=1` is set: a
   suite run is a probe, its journal records are probe+synthetic and the decisions report drops
   them — a test's searches never land in the human's journals;
3. **the real home watched** — per test by size and mtime (a changed watched file fails the run),
   at the end of the session by content (every move is a line of the end report, including a file
   that moves on its own), and by an audit hook (`tests_live_home_guard`) that records every
   write under the real home's watched subtrees and every subprocess env that drops or spells out
   the real `HOME`; the session fails listing the offending test ids, with only the toolchain's
   `__pycache__` / `.pyc` / `.pyc.<pid>` bytecode traffic exempt.

A test that truly needs the machine's real environment opts out with the marker:

```python
@pytest.mark.clacoto_real_env
def test_reads_the_real_environment(): ...
```

The whole-run escape hatch `CLACOTO_TESTS_ALLOW_REAL_HOME=1` mutes the live-HOME guard for a
deliberate machine-facing run; the per-test allowance is the marker.

**The smoke probes are covered by the same plugin**: `deploy_smoke_env_clean` keeps the caller's
`HOME`, so under the suite every probe inherits the temporary home and its `~/.cache` writes land
there — the leak where a probe wrote into the real `~/.cache` journals is closed by the plugin, not
by a change in `deploy_smoke`. The clean env also drops `PYTEST_CURRENT_TEST` (so a probe reaches
the catalog disk cache instead of rebuilding the layer inventory) and restores the test model guard
when the caller has it (so a probe never spawns the real encoder daemon or loads a model).

The plugin is the second line of defence. The first is an **OS-level sandbox**: a plain `pytest` or
`python -m pytest` re-execs itself under `bwrap` before any test code runs, with the real home bound
read-only and a fresh temporary home in its place — a write into the real `~` fails `EROFS` whatever
the test does, and the sandbox is inherited by xdist workers and subprocesses. It is a wrapper command
and a pytest hook, not a test-code convention. See [`tool/tests_sandbox.md`](../../clacoto-tools/docs/tool/tests_sandbox.md).

The same entrances **plan the run's price** (`tests_budget`, `clacoto-tools/docs/tool/tests_sandbox.md` § 8): a bare
whole-suite `pytest -q -n 8` runs the `code_deps_tests` selection against the default branch
instead of the suite; a FULL run — forced by the selector or chosen with `--full` /
`CLACOTO_TESTS_FULL=1` — waits for one of the machine's full-suite slots (default 2) and gets its
`-n` from cores over active runs. Runs with explicit paths and filtered runs pass untouched.

**The plugin is a universal tool (rule 8): it imports no core module.** Its core-side jobs —
writing the suite's `tests.run` / `tests.memory` events into the unified journal, clearing the
core's process-lifetime caches between tests, and answering the run planner with the test
selection — reach the core through a universal seam the core *subscribes* to —
`tests_/tests_seam.py`, entry-point group `clacoto.tests_seam`. They are done by the core
subscriber (`clacoto/clacoto_tests_seam.py`, declared in the
layer's `pyproject.toml`); the plugin only decides whether a session emits and hands it the launch
context. The seam discovers the subscription installed (metadata) or, in a source checkout, straight
from the layer's `pyproject.toml` — so a suite that never imports the core still records its events.
The no-real-model guard (§5.3) is universal too (`tests_/tests_model_guard.py`). An absent subscriber
degrades softly: the isolation keeps working, only the journal write and the core caches are skipped.

## 5.3 ⚠⚠ Tests never run a real model

> **A test never loads a real model — not bge-m3, not any model added next year.** A test that
> ranks by meaning takes the **`fake_encoder`** fixture; the one exception is an explicit quality
> bench, marked **`clacoto_real_encoder`**. This is one rule for every repo of the ecosystem (the
> base layer and every extension), carried by the same shared isolation plugin (§5.2).

A real encoder is heavy: bge-m3 int8 ONNX is a ~1 GB load and ~18 s, and under the suite's memory
cap that load OOM-kills a worker. A test that warmed it for an incidental recipe or a weak query
was a latent crash, not a check of meaning. So the model is forbidden in tests by construction:

1. **One env switch, set at session start.** The isolation plugin sets
   `CLACOTO_TESTS_NO_REAL_MODEL=1` in the environment (registered in `config_/config_env.py`).
   Every subprocess a test launches inherits it, so a live CLI smoke is covered too — no per-test
   `TOOL_RECIPE=0` / `TOOL_FIND_SEMANTIC=0` workaround is needed to keep the encoder cold.
2. **The encoder factory honors the switch.** `tool_.tool_find_semantic._semantic_encoder` (shared
   by the recipe search) refuses to load bge-m3 while the switch is on — it raises *before*
   importing onnxruntime, so no test process pays the load. The optional semantic top-up and the
   recipe block treat the refusal as their usual gentle "no embeddings" skip; the lexical search is
   untouched.
3. **A catch-all at the library boundary, not per-model.** `tests_/tests_model_guard.py` guards
   `onnxruntime.InferenceSession`, `sentence_transformers.SentenceTransformer` and `transformers`
   `from_pretrained`. A model added next year is covered without new code. The catch-all is cheap:
   it patches a library only once that library is imported (a lazy import hook), never importing a
   heavy lib just to patch it.
4. **Fail loudly, never silently.** With the switch on and no opt-in marker, an attempt to construct
   a real model raises `ClacotoRealModelForbiddenError` naming the fix: *"a real model in a test —
   use the fake_encoder fixture or mark clacoto_real_encoder"*. The test fails; nothing degrades
   silently.
5. **No real weights read.** The temporary home (§5.2) already redirects `Path.home()`; the plugin
   also points `HF_HOME`, `HF_HUB_CACHE` and `TRANSFORMERS_CACHE` into the temp home, so a library
   that looks weights up by its own env finds the empty temp cache, not the real `~/.cache`.
6. **A static line in the precheck.** `code_lint` rule `test_model_import` (T6): a `*_test.py` (or
   `conftest.py`) that imports `onnxruntime` / `transformers` / `sentence_transformers` at the module
   top is a **stop** unless the file carries the `clacoto_real_encoder` marker. A lazy import inside
   a guard test that verifies the refusal is not a module-top model import.

The fake encoder is deterministic: a normalized bag-of-words hashing vector per text (no model, no
numpy at import), stable run to run, with a `model_tag` the vector cache keys on. Pass it as
`encoder=` to the semantic index / hits / recipe search, or take the `fake_encoder` fixture:

```python
def test_ranks_by_meaning(fake_encoder):
    hits = tool_find_semantic_hits('screen shot', roots=[proj], encoder=fake_encoder)
    assert hits[0]['name'] == 'cap_screen'
```

The one opt-in marker lifts the switch for a single marked bench test (monkeypatch restores it
afterwards), so the real encoder may load there — heavy, and only for an explicit quality bench:

```python
@pytest.mark.clacoto_real_encoder
def test_real_encoder_quality_bench(): ...
```
## 6. A test that launches a subprocess

The `pythonpath` from `pyproject.toml` works **only inside the pytest process**:
a subprocess does not inherit it (verified live). A test that calls
`python3 -m package.module` is obliged to pass the search paths itself, otherwise locally it is
green, and in a fresh environment it falls on `ModuleNotFoundError`. The ready environment is
assembled by `project_.project_env()` — do not glue `PYTHONPATH` by hand.
If `project_` is not at hand, a short pattern:

```python
root = os.path.dirname(os.path.dirname(os.path.abspath(__import__("pdf_").__file__)))
subprocess.run([sys.executable, "-m", "pdf_.pdf_", "info", path],
               capture_output=True, text=True,
               env={**os.environ, "PYTHONPATH": root})
```

The root is counted from the module's file, not from the `cwd`: nobody guarantees
the launch's working directory.

## 7. The "ready" checklist

- [ ] the module is imported
- [ ] `grep` over old names — empty
- [ ] the schema is applied, verified with a query
- [ ] the scenario was executed in full at least once
- [ ] a bad input was checked
- [ ] checked under a limited role
- [ ] the project documentation is updated
- [ ] **if something could not be checked — that is said straight, naming exactly what**

## Pitfalls

1. **"The code looks right"** instead of a run — the most frequent reason of a broken release
2. **`grep` after a rename is forgotten** — string calls stayed on the old name
3. **The application is not running** — the suite looks like a total failure
4. **Tests depend on order** — green locally, red in CI
5. **Checked only under an admin** — a user finds the 403
6. **Credentials in the tests' code** — a secret in the repository forever
7. **The connection pool is not closed** — the working application is left without connections
8. **A test's subprocess without PYTHONPATH** — green under pytest, red in a fresh environment
9. **The outward watcher on the socket and on each test** — catches neither websockets nor background
   tasks a test does not wait for; a green suite meanwhile goes to live systems (§5.1)

Which environment tests run in, and which tests a landing runs — [`tool/deploy_integrate.md`](../tool/deploy_integrate.md) § 8, § 13.3.
