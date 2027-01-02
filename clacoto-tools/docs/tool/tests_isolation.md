# Tests isolation — temporary home, clean environment, model guard, live-home watch, and seams

> The shared pytest isolation: a temp HOME per test, dropped caller project env, no real model, a real-home audit, and core seams.

Search: pytest isolation plugin, temporary home for tests, drop session id in tests, no real model in tests, live home audit hook, tests isolation seam

## 1. What it is for

`tests_isolation` is the shared pytest plugin. It gives each test a temporary `HOME` with XDG
dirs, drops the launching project's env, sets `CLACOTO_USAGE_PROBE=1`, watches the real home,
and blocks real model loading. `tests_isolation_adopt` statically checks that a suite adopts
the plugin. `tests_live_home_guard` is the audit hook for writes under the real home. `tests_install_guard`
is the audit hook for installs: an unmarked test that runs `uv pip install`, `uv sync` or
`pip install` fails the run, naming the test.
`tests_model_guard` refuses real model construction. `tests_seam` discovers core subscribers
for journal events, cache reset, test selection, and repository lints. `tests_plugin_seams`
provides reusable plugin-suite helpers.

## 2. How to call

Nothing adopts the suite: the package ships no `pytest11` entry point, so installing it loads no
plugin anywhere. A suite adopts the plugin by naming it itself — at module level in its root
`conftest.py`:

```python
pytest_plugins = ['clacoto_tools.tests_.tests_isolation']
```

Check adoption:

```python
from clacoto_tools.tests_.tests_isolation_adopt import tests_isolation_adopt_drift

findings = tests_isolation_adopt_drift('/srv/repo')
```

Two other channels are the project's own words, not an install: a `pytest11` entry in its own
`pyproject.toml`, or `-p clacoto_tools.tests_.tests_isolation` in its pytest ini. Both count as
adoption, and `tests_isolation_adopt` reads them; an installed dependency alone is not one.

The conftest line must remain unconditional. A plain `pytest` run is also re-exec'd into the OS
sandbox by the plugin's cmdline hook; the in-process isolation is the second line, and the wrapper
holds without the plugin — see `tests_sandbox.md`.

## 3. Worked example

A test that intentionally needs the machine marks itself and opts out of the temporary
environment:

```python
import pytest

@pytest.mark.clacoto_real_env
def test_reads_real_settings():
    ...
```

For a test that ranks by meaning, use the `fake_encoder` fixture. A real-model quality bench
uses `@pytest.mark.clacoto_real_encoder`. The plugin also registers `clacoto_bench` (skipped by
default; call it back with `-m clacoto_bench` or `CLACOTO_TESTS_BENCH=1`) and sets `tmp_path`
retention to one session, failed tests only. Each worker reports peak RSS and top retained-growth
tests as a `tests.memory` event. A daemon thread per worker also samples the test process tree
every 0.5 s while a test runs, and the run's `tests.run` event carries `heavy`: the tests over
the `tests.slow_seconds` or `tests.memory_mib` settings with their peak memory above the
process's level at the test's start.

## 4. Known problems

- A conditional `pytest_plugins` line inside `try` or `if` is skipped exactly when the base is
  missing. The adoption check reports a stop.
- A suite without any adoption runs on the real home. The check fails it before deployment.
- The live-home guard records writes under the watched real-home subtrees (`.cache`, `.local`,
  `.claude`, `.claude.json`, `.claude-plugin`, `.config`) and subprocesses that drop `HOME`.
  `CLACOTO_TESTS_ALLOW_REAL_HOME=1` is a whole-run escape hatch; prefer the marker. The session
  verdict keeps the first 200 violations whole and counts the rest ("and N more"), and one
  `tests.home_write` journal row records the run's total, its first five `~`-relative paths,
  the caller and the repository.
- The model guard is loud, not a skip. A direct real model construction fails the test; the
  semantic top-up may degrade to lexical search.
- The grammar pack would download its parsers into every temporary home, and a stalled download
  hangs the suite. Tests read the parsers the account already has; without them they download.
- A missing core seam subscriber is soft: journal events and core cache reset are skipped, but
  the isolation itself still works.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          33e7c88c
tests_install_guard e464fd86  unverified
tests_isolation 5f9759ca
tests_isolation_adopt f09ec84d
tests_live_home_guard 427ee4cf
tests_model_guard ef87e0e1
tests_plugin_seams 6ebe2c76
tests_seam    81e768d8
-->
