# Testing Rules — a check after implementation

> Functionality is not considered ready until it is verified by a run. The main suite is
> **integration, over HTTP, against a raised application**, under a dedicated test account.

Search: check after implementation, integration suite over http, test account credentials, what must be checked in tests, subprocess test pythonpath

Isolation from working data — [testing isolation](testing_isolation.md); tests never run a
real model — [testing model](testing_model.md).

## 1. A mandatory check after implementation

The minimum that is done **always**, before the words "ready":

1. **Syntax/import** — the module is imported, and not just "looks right".
2. **Searching old references** — `grep` over the former names after a rename: string
   calls, configs, documentation, templates. Static analysis does not see them.
3. **Schema changes** — applied and verified with a query (see
   [database migrations](database_migrations.md) §2).
4. **A working call** — at least one real call of the whole path: an endpoint, a tool, a
   scheduler task. Not "the code looks correct", but "it executed and returned what was
   expected".
5. **A knowingly bad input** — empty, absent, too big, of a wrong type.

Point 4 is the most skipped and the most valuable. Three of four errors are found exactly
by it.

## 2. The integration suite

The tests hit a **running application over HTTP**, like a real client. The reason: this way
the whole chain is checked — routing, authorization, schemas, the DB, serialization. A unit
test on a function will not catch a forgotten permission check on a route.

Requirements:

- **the application must be running** — this is the suite's precondition, and it is written
  in the documentation; otherwise the first run looks like a mass failure
- the base URL is from the environment, with a local default value
- one authorized-session fixture, reused by all tests
- the tests **do not depend on order** and clean up the data they created
- the async mode is configured in the suite's config, not with a decorator on each test

### 2.1 A test's name

A name is **in Latin letters**, like any identifier ([code Latin](code_latin.md) §1).
Cyrillic breaks the `-k` selection: you have to type the name by hand, and mid-command you
need another layout. The test's docstring, meanwhile, is in **English** and explains what
exactly is caught ([code Latin](code_latin.md) §1).

A test lives **next to the module it tests** — `<module>_test.py` beside `<module>.py`, in
both trees; a `tests/` suite dir is for cross-cutting tests only. The mechanical shape
(names, docstrings, asserts, order, the no-live-network stub) is the **test profile** of
`code_lint`, assembled in `docs/rule/pattern_test.md` and checked by `cct code_.code_lint`.

A name is built from the checked module's prefix and an English phrase about the essence —
in the same namespace as the function itself:

```
test_task_state_late_round_skips_closed_subtask   # .clacoto/tools/project/task/task_state.py
test_llm_reasoning_disable_falls_back_to_minimal  # llm.reasoning_disable
```

The prefix is not an ornament: `pytest -k "task_state"` works by it, and by a fallen name
you immediately see which module broke. Transliteration does not do —
`test_nezakrytuyu` is not readable in any language, a name must be translated in words.

## 3. The test account

**A separate full-fledged account, not an admin one** (see [auth](auth.md)) — so that in
logs and traces it is visible who exactly acted: a human or the suite.

The chain of getting credentials:

1. the process's environment variables,
2. if empty — the local environment file (`.env.local`),
3. if empty — the test does not "fall silently", but **explicitly reports there are no
   credentials**.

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

## 5. A test that launches a subprocess

The `pythonpath` from `pyproject.toml` works **only inside the pytest process**: a
subprocess does not inherit it (verified live). A test that calls
`python3 -m package.module` is obliged to pass the search paths itself, otherwise locally
it is green, and in a fresh environment it falls on `ModuleNotFoundError`. The ready
environment is assembled by `clacoto.project.project_env()` — do not glue `PYTHONPATH` by hand.
If `clacoto.project` is not at hand, a short pattern:

```python
root = os.path.dirname(os.path.dirname(os.path.abspath(__import__("pdf_").__file__)))
subprocess.run([sys.executable, "-m", "pdf_.pdf_", "info", path],
               capture_output=True, text=True,
               env={**os.environ, "PYTHONPATH": root})
```

The root is counted from the module's file, not from the `cwd`: nobody guarantees the
launch's working directory.

## 6. The "ready" checklist

- [ ] the module is imported
- [ ] `grep` over old names — empty
- [ ] the schema is applied, verified with a query
- [ ] the scenario was executed in full at least once
- [ ] a bad input was checked
- [ ] checked under a limited role
- [ ] the project documentation is updated
- [ ] **if something could not be checked — that is said straight, naming exactly what**

## 7. Pitfalls

1. **"The code looks right"** instead of a run — the most frequent reason of a broken
   release
2. **`grep` after a rename is forgotten** — string calls still use the replaced name
3. **The application is not running** — the suite looks like a total failure
4. **Tests depend on order** — green locally, red in CI
5. **Checked only under an admin** — a user finds the 403
6. **Credentials in the tests' code** — a secret in the repository forever
7. **The connection pool is not closed** — the working application is left without
   connections
8. **A test's subprocess without PYTHONPATH** — green under pytest, red in a fresh
   environment
9. **The outward watcher on the socket and on each test** — catches neither websockets nor
   background tasks a test does not wait for; a green suite meanwhile goes to live systems
   ([testing isolation](testing_isolation.md) §2)

Which environment tests run in, and which tests a landing runs —
[`rule/deploy_env.md`](deploy_env.md) § 4, [`tool/deploy_integrate.md`](../tool/deploy_integrate.md) § 3.

## 8. Why

A call that actually runs proves the path; a test that never leaves the process can miss routing, permissions and serialization.

## 9. Example

❌ Unit-testing a handler and calling the endpoint "checked".
✅ Run the integration suite over HTTP against a raised app under the test account.
