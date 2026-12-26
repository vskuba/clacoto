# clacoto_tests_seam — the core's subscription to the universal test-isolation seam

> The shared test isolation is a universal tool and may not import the core. It emits suite
> events and resets process-lifetime caches through the universal seam; this module is the
> **core's subscriber**, declared in `pyproject.toml`, so the arrow stays core → universal.

Search: core test isolation subscription, tests seam entry point, suite event journal recorder, core cache reset declaration, sandbox journal relay

## 1. What it is for

Take this when you **add a core cache** that must reset between tests, or when **suite events
are missing from the journal**. The universal `tests_.tests_seam` owns the discovery and calls
the subscriber's `configure`, `record`, `relay`, `select`, `caches` and `lints`; the core declares its
own knowledge here and names no universal module at its top. The universal side is described
in [../rule/testing.md](../rule/testing.md) §“The core subscriber”.

## 2. Commands

| Task | Command |
|---|---|
| the declared entry point | `python -c "from importlib.metadata import entry_points; print([e.value for e in entry_points(group='clacoto.tests_seam')])"` |
| the subscription keys | `PYTHONPATH=src:. python -c "from clacoto.clacoto.clacoto_tests_seam import clacoto_tests_seam_subscription as s; print(sorted(s()))"` |
| the core cache tables | `PYTHONPATH=src:. python -c "from clacoto.clacoto.clacoto_tests_seam import clacoto_tests_seam_caches; print([len(t) for t in clacoto_tests_seam_caches()])"` |
| run a suite and inspect the journal | `pytest -q` then `python -m clacoto.clacoto.clacoto_journal --kinds` |

The Python API is `clacoto_tests_seam_subscription()`, `_configure(context)`, `_record(kind,
payload, context)`, `_relay(child_home, context)`, `_select(context)` and `_caches()`; the
subscription dict is what the universal seam loads.

```bash
python -c "from importlib.metadata import entry_points; print([e.value for e in entry_points(group='clacoto.tests_seam')])"
```

## 3. How it works

**configure** runs at pytest configure, before the project-env drop and before fixtures swap
`HOME`: it captures the journal target from the live launch environment (`CLACOTO_JOURNAL_FILE`
/ `CLACOTO_JOURNAL_DIR`, else the launch home's default), and declares the checkout trees
static for the catalog memo. **record** writes one `tests.run` or `tests.memory` event to the
journal, attributed to the repo's **main** checkout (the envelope cwd the stats resolver
buckets by), honors the journal off switch and is failure-soft; the budget setter also calls it
for the `tests.slots.set` event. **relay** runs before a
sandboxed session's temp home is removed: it reads that home's journal and appends the suite
events to the real target, preserving time, session, project, main-checkout cwd and the
synthetic verdict; an explicit env override means there is nothing to relay. **select** asks
`code_deps_tests` which tests a change touches; an error propagates to the seam, which treats
it as no answer and the run stays the full suite. **lints** offers the repository lints a test run
can carry — `docs` (`docs_lint`); see `clacoto-tools/docs/tool/tests_lint.md`. `lekalo14` is not
one of them: it is a check of its own and runs before the tests ([`pattern.md`](../rule/pattern.md)). **caches** declares the core's dict, lru,
singleton and ContextVar caches in the shapes the universal reset walks; only already-imported
modules are touched.

## 4. Known problems

1. **No `tests.*` events appear** — the journal is off (`TOOL_USAGE_OFF=1`), the process is an
   xdist worker or a synthetic temp-home child (the universal side filters those out), or the
   journal target was not captured. Check `CLACOTO_JOURNAL_FILE` and run without xdist.
2. **A sandboxed suite's events die with the temp home** — the relay must run before the
   wrapper removes the home. An explicit `CLACOTO_JOURNAL_FILE`/`DIR` override points the child
   at a surviving target, so there is nothing to relay; without one, the relay is the path.
3. **A core cache leaks between tests** — add its module and attribute to the right table in
   `clacoto_tests_seam.py`; a cache keyed by a `tmp_path` needs the `basetemp` purge scope, an
   LRU needs the tuple of methods, a ContextVar names its declared default.
4. **The cache reset imports a module that was not loaded** — by design the reset touches only
   already-imported modules; declaring a cache never drags code into the process.
5. **A selection answer is wrong or missing** — `select` delegates to `code_deps_tests`; an
   error is treated as no answer and the full suite runs. Inspect `code_deps_tests` directly
   when the plan is suspicious.
6. **The entry point is not found in a pip install** — the subscription is declared under
   `[project.entry-points."clacoto.tests_seam"]`; a source checkout needs `pip install -e .`
   or the project's path bootstrap. Check the metadata above.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e68326f5
clacoto_tests_seam 43935fdf
-->
