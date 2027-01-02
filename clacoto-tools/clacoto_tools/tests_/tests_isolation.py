"""Session isolation for pytest suites: a temporary home, a clean console environment, an end report.

The machine's real home is nobody's playground, and the console that launched the suite is not
part of the tests: every session gets a temporary `HOME` (with the XDG cache and config dirs in
it), the session-id environment variables the usage journal reads are dropped, and the run is
marked a verification probe — a test's searches never land in the human's journals. A test that
needs the real environment opts out with the `clacoto_real_env` marker.

Two ways reach it, and a suite must name it itself:

* the suite's root conftest — `pytest_plugins = ['clacoto_tools.tests_.tests_isolation']`, at the
  module level, unconditional — the adoption point of every suite of the ecosystem, read by the
  `isolation` line of `deploy_precheck` (`tests_isolation_adopt`): a declaration hidden inside
  `try:`/`if:` is skipped exactly on the machine where the base is not installed, and the suite
  then runs on the real home, so a branch around the line is a stop finding;
* the project's OWN declaration — a `pytest11` entry in its own `pyproject.toml`, or
  `-p clacoto_tools.tests_.tests_isolation` in its pytest ini. Both are the project saying it.

Installing this distribution switches nothing on, and never did any good: the package used to ship a
`pytest11` entry point, which loaded the plugin into every project of the interpreter — a side
effect nobody asked for, and the dangerous direction, because a suite could lose the isolation
without anyone noticing and then write into the real home. A suite that declares nothing gets no
isolation from us; what still covers it is the OS-level line, `tests_sandbox`, which runs a suite in
a fresh home whatever the suite says.

With the line present and the plugin not importable, pytest fails while loading the conftest:
a suite without the isolation refuses to start.

What every session gets by default:

1. a temporary `HOME` per test (`.claude/` seeded, a git identity in `.gitconfig`), plus
   `XDG_CACHE_HOME` and `XDG_CONFIG_HOME` inside it — a write lands in the temporary home, not
   in the real `~`; a test that sets a home of its own keeps working (the redirect follows the
   environment);
2. the console environment dropped: every session-id name `tool_usage_session_id` reads (the
   names come from `TOOL_USAGE_SESSION_ENV` — no second copy), the synthetic marker and the DSH
   shell marker, and `CLACOTO_USAGE_PROBE=1` set (`TOOL_USAGE_PROBE_ENV`) — the run is a probe,
   the journals record it probe+synthetic and the decisions report drops it;
3. the launching project put away: at configure — before any module import can capture it —
   every name the env registry declares is dropped (`config_env_injected`: the project label,
   the service settings; names from the registry, no second copy), and the session stands in a
   neutral directory, not in the tree the run was launched from — a foreign checkout labels
   neither the journals nor the settings of someone else's tests;
4. the real home watched twice: per test by size and mtime (a change of a watched file fails the
   run), at the end of the session by content — a file that moves on its own (a live session's
   state) is reported as a note, not failed on — and by an audit hook (`tests_live_home_guard`)
   that records every write under the watched real-home subtrees and every subprocess env that
   drops or hands back the real HOME, failing the session with the offending test ids;
5. a per-test memory discipline and a per-worker memory watch: the layer's process-lifetime caches
   keyed by paths are cleared after every test (a dead `tmp_path` root must not accumulate), the
   freed heap is returned to the OS, and each worker's peak RSS plus the tests that grew it the most
   are printed in the terminal summary and written as one `tests.memory` journal line for the stats
   report. The growth is measured after the reset and trim — what a test RETAINED, not a spike.
   Beside it, a daemon thread per worker samples the test process and its descendants
   (`/proc/<pid>/task/*/children`, own memory `(resident - shared)` from `statm`) about
   every half second while a test runs, and the run's `tests.run` event carries the heavy
   tests: time >= `tests.slow_seconds` or peak >= `tests.memory_mib`. A daemon container
   outside the process tree is not in the tree — the docs say so, it is not chased.
   The reset knows one exception, declared by the core through the seam: a cache marked self-
   verifying (`'basetemp'` scope — the catalog memo of a static tree, re-checked by `stat` marks on
   every hit) loses only the entries keyed under the run's temp tree; the entries of the committed
   checkout survive — the AST walk of the layer is seconds, and paying it per test was the suite's
   center of gravity (recon 19.12). Everything that depends on per-test state is still cleared.
6. the bench level: a test marked `clacoto_bench` sits out the default run — the marked ones are
   the measured heavy benches (whole search passes over the live repository), and their seconds and
   retained memory would otherwise tax every suite run. On demand the level comes back: `-m
   clacoto_bench` (which makes the run partial) or `CLACOTO_TESTS_BENCH=1` (which keeps it full);
7. no real model in any test: at session start the switch `CLACOTO_TESTS_NO_REAL_MODEL=1` is set
   (inherited by every subprocess) and a catch-all at the library boundary is installed
   (`tests_model_guard`): the encoder factory refuses bge-m3 and `onnxruntime.InferenceSession` /
   `transformers` / `sentence_transformers` constructors raise a loud error naming the `fake_encoder`
   fixture. The huggingface cache env (`HF_HOME`, `HF_HUB_CACHE`, `TRANSFORMERS_CACHE`) is redirected
   into the temporary home, so no real weights are read. A test that ranks by meaning takes the
   `fake_encoder` fixture; the opt-in marker `clacoto_real_encoder` lifts the switch for an
   explicit real-model quality bench.
 8. a strict tmp_path discipline: one session kept, and only the failed tests' dirs
   (`tmp_path_retention_count = 1`, `tmp_path_retention_policy = "failed"` — registered defaults
   a suite's own ini may override), and under the sandbox the run's whole tmp tree (per-test
   homes, xdist worker dirs, the neutral cwd stand) lives in one basetemp inside the wrapper's
   run home: a passed run leaves nothing behind, a failed one keeps exactly the dirs worth
   inspecting and prints where they are.

The opt-out marker `clacoto_real_env`: the test runs with the machine's real environment — no
temporary home, no console drops, and the dropped project names handed back. For the few tests
that read the real env on purpose; the end-of-session report still watches the real home, so a
write into the watched settings files is reported either way.

An outer line stands over the session: a plain `pytest` re-execs itself into an OS sandbox
(`tests_sandbox`) — the real home mounted read-only for the whole run, whatever the test code
does and however pytest is launched. The in-process isolation below is the second line.

This plugin is a **universal tool** (rule 8): it imports no core module. Two of its jobs are core
concerns, so they reach the core through the universal seam (`tests_seam`) the core subscribes to —
writing the suite's `tests.run` / `tests.memory` events into the unified journal, and clearing the
core's process-lifetime caches between tests. The plugin decides whether a session emits and hands
the launch context to the seam; the core subscriber owns the journal target, the write and its own
cache declarations. The no-real-model guard is universal too (`tests_model_guard`). An absent
subscriber degrades softly: the isolation keeps working, only the journal write and the core caches
are skipped.

The pytest hooks live under prefixed names (`tests_isolation_configure` and friends) and are
exposed to pytest under their fixed names as module aliases — the layer's naming rules own the
function names, pytest owns the hook names.

Search: pytest isolation plugin, temporary home for tests, drop session id in tests,
Documentation: tests_isolation
drop caller project env before collection, neutral cwd for the test session,
plain pytest auto sandbox re-exec, per-worker memory watch peak rss,
ecosystem cache reset between tests, tests memory journal record,
bench level clacoto_bench skipped by default, run bench on demand,
no real model in tests, fake encoder fixture, clacoto_real_encoder opt-in marker,
strict tmp_path retention one session failed dirs, run basetemp under the sandbox home.
"""
import contextvars
import hashlib
import json
import os
import resource
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from clacoto_tools.config_.config_channel import CONFIG_CHANNEL_PATH, config_channel_base
from clacoto_tools.config_.config_env import (  # the names come from the env registry, not copied here
    TOOL_USAGE_DSH_SHELL_ENV, TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SESSION_ENV,
    TOOL_USAGE_SYNTHETIC_ENV, config_env_injected)
from clacoto_tools.tests_ import tests_install_guard  # the audit-hook install guard
from clacoto_tools.tests_ import tests_lint           # the repository's lints as tests
from clacoto_tools.tests_ import tests_live_home_guard  # the audit-hook live-HOME guard (rule 8)
from clacoto_tools.tests_ import tests_sandbox  # the OS sandbox the plain pytest run re-execs into
from clacoto_tools.tests_ import tests_seam  # the universal seam the core subscribes to (events, caches)
from clacoto_tools.tests_.tests_model_guard import (  # the no-real-model guard: a universal tool (rule 8)
    CLACOTO_REAL_ENCODER_MARKER, CLACOTO_TESTS_NO_REAL_MODEL_ENV,
    clacoto_model_guard_fake_encoder, clacoto_model_guard_hf_env,
    clacoto_model_guard_install, clacoto_model_guard_uninstall)

# The opt-out marker: a test marked with it runs with the machine's real environment.
ISOLATION_MARKER = 'clacoto_real_env'
# The audit-hook watch starts with the plugin import: module imports of the suite are inside
# the net too (the isolation plugin is imported from the root conftest before collection).
tests_live_home_guard.tests_live_home_guard_install()
tests_install_guard.tests_install_guard_install()
# The bench level: the measured heavy benches, skipped by default and run on demand.
CLACOTO_BENCH_MARKER = 'clacoto_bench'
# The env switch running the bench level inside a full run; read at configure, before the drop.
TESTS_BENCH_ENV = 'CLACOTO_TESTS_BENCH'
# The launcher marks who started the suite: integrate / precheck / deploy_tests set it when
# they run pytest; a bare `pytest` carries nothing and reads 'manual'. Captured at configure,
# before the env drop.
TESTS_RUN_TRIGGER_ENV = 'CLACOTO_TESTS_TRIGGER'
TESTS_RUN_TRIGGERS = ('integrate', 'precheck', 'manual', 'deploy_tests')
# The launcher marks a SELECTED run: `deploy_integrate --fast` sets it only when its
# `code_deps_tests` selection actually reached the command (paths appended); a FULL decision
# falls back to the whole suite and carries no mark. Read at configure, before the env drop.
TESTS_FAST_ENV = 'CLACOTO_TESTS_FAST'
# The wrapper marks how long a FULL run stood in the slot queue: `tests_budget` measures the wait
# and hands it to the child before spawning. Read at configure, before the env drop; a run that
# took its slot at once, a selected run and a run outside the wrapper carry nothing (0.0).
TESTS_SLOT_WAIT_ENV = 'CLACOTO_TESTS_SLOT_WAIT'
# How many of the slowest test ids one suite-run event carries.
TESTS_RUN_SLOWEST = 5
# How many names of failed tests one suite-run event carries; the counts beside them are complete.
TESTS_RUN_FAILING = 300
# How many of the biggest RSS-growth tests one worker keeps and the session reports.
TESTS_MEM_TOP_N = 8
# The slow/heavy thresholds of a `tests.run` event: the settings rows of the Tests tab
# (one place each — `tests.slow_seconds` and `tests.memory_mib` in the settings registry);
# these are only the fallbacks when the registry cannot answer.
TESTS_SLOW_SECONDS_SETTING = 'tests.slow_seconds'
TESTS_MEMORY_MIB_SETTING = 'tests.memory_mib'
TESTS_SLOW_SECONDS_DEFAULT = 10.0
TESTS_MEMORY_MIB_DEFAULT = 200.0
# How many heavy tests one suite-run event carries, largest excess first.
TESTS_RUN_HEAVY = 200
# The peak sampler's tick: about half a second, only while a test runs.
TESTS_HEAVY_SAMPLE_S = 0.5
# How far back a run looks for the tests that were heavy before: runs of the repo, journal bytes.
TESTS_HEAVY_PREVIOUS_RUNS = 20
TESTS_HEAVY_JOURNAL_TAIL = 4 * 1024 * 1024
# Env prefixes of plugin options a console carries — dropped for every test (the console guard).
CLACOTO_CONSOLE_PLUGIN_PREFIXES = ('CLAUDE_PLUGIN_OPTION_', 'CLACOTO_PLUGIN_')

# The watched set of the real home: a test that changes one of these files fails the run.
# The unified journal is watched too (the D1 rule): during a test the journal's own guard sends
# every write to the temporary home, so the real `events.jsonl` must not move while a test runs;
# an appender that names the real path explicitly fails the per-test tripwire. The journal is
# the core's channel (rule 9), so the tripwire does not spell it: the ledger row of the owner
# answers the directory, the live segment's file joins it. No row — nothing watched (the base
# declares the row, so the tripwire stands). The session finish legitimately appends the run's
# `tests.run` event, so the journal sits in the per-test set only and the session-end sweep
# watches the set without it.
# The launcher's failure file: one nodeid per line, written as each test fails, so a run
# killed before its summary still names the tests that had failed.
CLACOTO_TESTS_FAILURES_FILE_ENV = 'CLACOTO_TESTS_FAILURES_FILE'
_CLACOTO_FAILURES_FILE: list = []
CLACOTO_HOME_JOURNAL_FILE = next(
    (one.name.removeprefix('~/') + '/events.jsonl' for one in config_channel_base()
     if one.kind == CONFIG_CHANNEL_PATH and one.owner == 'clacoto/clacoto_journal.py'), '')
CLACOTO_HOME_GUARD_FILES = (
    '.claude/settings.json',     # plugin enable/disable and the settings a test must not rewrite
    '.claude/settings.local.json',
    '.claude/CLAUDE.md',         # the memory file a plugin writes on session start
    '.claude.json',              # the onboarding state: plugin trust, project entries
    '.local/bin/cct',            # the machine's entry point: a repointed link is a change
) + ((CLACOTO_HOME_JOURNAL_FILE,) if CLACOTO_HOME_JOURNAL_FILE else ())
# The same files at the end of the session: checked by content, not by size and mtime.
CLACOTO_HOME_STRICT_FILES = (
    '.claude/settings.json', '.claude/settings.local.json',
    '.claude/CLAUDE.md', '.local/bin/cct',
) + ((CLACOTO_HOME_JOURNAL_FILE,) if CLACOTO_HOME_JOURNAL_FILE else ())
# The set the session report compares: the guard files minus the journal, which the session
# finish itself legitimately writes at the very end (after the last per-test window closed).
CLACOTO_HOME_SESSION_FILES = tuple(f for f in CLACOTO_HOME_GUARD_FILES
                                   if f != CLACOTO_HOME_JOURNAL_FILE)
def tests_isolation_home_state(home, deep=False):
    """The watched files of a home: `rel` -> content digest or `None` when the file is absent.

    `deep` reads the content (the end-of-session check); the default is size and mtime — the
    per-test tripwire must not read every settings file after every test.

    Search: home guard state, watched files snapshot.
    """
    state = {}
    for rel in CLACOTO_HOME_GUARD_FILES:
        path = Path(home) / rel
        try:
            st = path.stat()
        except OSError:
            state[rel] = None
            continue
        if deep:
            state[rel] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        else:
            state[rel] = f'{st.st_size}:{st.st_mtime_ns}'
    return state


def tests_isolation_home_diff(before, after, files=CLACOTO_HOME_GUARD_FILES):
    """The watched files whose state changed: one line per file, empty when nothing moved.

    Search: home guard diff, changed watched files.
    """
    lines = []
    for rel in files:
        if before.get(rel) != after.get(rel):
            lines.append(f'{rel}: {before.get(rel)!r} -> {after.get(rel)!r}')
    return lines


def tests_isolation_home_check(home, before, files=CLACOTO_HOME_STRICT_FILES, deep=False):
    """The tripwire: a changed watched file fails the run with the changed files named.

    Search: home tripwire, fail on real home write.
    """
    lines = tests_isolation_home_diff(before, tests_isolation_home_state(home, deep=deep), files)
    if lines:
        raise AssertionError(
            'the test run changed the real home — tests must write under a temporary HOME:\n  '
            + '\n  '.join(lines))
    return lines


def tests_isolation_cache_reset(basetemp=None) -> list:
    """Clear the known process-lifetime caches of already-imported layer modules.

    Search: ecosystem cache reset between tests, clear path keyed caches, tmp_path root leak,
    static-tree cache survives the reset, basetemp scoped purge

    Returns the names cleared (`module.attr`) — the regression test asserts on them. A module not
    yet imported is skipped: the reset must not drag code into the process. This is the
    ecosystem-wide reset every suite carrying the plugin runs after each test.

    The tables are the universal caches plus the core's, the latter declared through the seam
    (`tests_seam.tests_seam_caches`) — the universal plugin names no core module itself: dicts,
    lru functions, assignment singletons, and the process-wide ContextVars a subscriber declares
    (`(module, attr[, value])` — the var is set back to the value the entry names, None when the
    entry omits it; a test's search context must not ride into the next test, the worker thread
    keeps ONE context across the suite). Merging
    never imports a cache's module: only `sys.modules` entries already present are touched.

    Args:
        basetemp: the run's temp tree; entries of a cache declared with the `'basetemp'` scope
            (a dict entry whose third element names it) are keyed by absolute tree paths —
            the keys under this root go out, the others stay: a self-verifying cache of a static
            tree (the checkout inventory memo, re-checked by `stat` marks on every hit) is exactly
            the per-test-independent payload the suite pays once per worker. Without a basetemp
            the scoped caches clear whole — doubt is the reason to clear, never to keep.

    Returns:
        list: the `module.attr` names the reset actually dropped.
    """
    tables = tests_seam.tests_seam_caches()       # a subscriber set may answer with the old triple
    core_dict, core_lru, core_singleton = tables[0], tables[1], tables[2]
    core_ctx = tables[3] if len(tables) > 3 else ()
    dict_caches = _CLACOTO_TEST_DICT_CACHES + core_dict
    lru_caches = _CLACOTO_TEST_LRU_CACHES + core_lru
    singleton_caches = _CLACOTO_TEST_SINGLETON_CACHES + core_singleton
    contextvar_caches = core_ctx
    cleared = []
    for entry in dict_caches:
        name, attr = entry[0], entry[1]
        scope = entry[2] if len(entry) > 2 else ''
        module = sys.modules.get(name)
        cache = getattr(module, attr, None)
        if not isinstance(cache, dict) or not cache:
            continue
        if scope == 'basetemp' and basetemp:
            root = str(Path(basetemp).resolve()) + os.sep
            stale = [key for key in cache if isinstance(key, str) and key.startswith(root)]
            for key in stale:
                cache.pop(key, None)
            if stale:
                cleared.append(f'{name}.{attr}')
            continue
        cache.clear()
        cleared.append(f'{name}.{attr}')
    for name, attrs in lru_caches:
        module = sys.modules.get(name)
        if module is None:
            continue
        for attr in attrs:
            fn = getattr(module, attr, None)
            clear = getattr(fn, 'cache_clear', None)
            if clear is not None:
                clear()
                cleared.append(f'{name}.{attr}')
    for name, attr in singleton_caches:
        module = sys.modules.get(name)
        if module is not None and getattr(module, attr, None) is not None:
            setattr(module, attr, None)
            cleared.append(f'{name}.{attr}')
    for entry in contextvar_caches:
        name, attr = entry[0], entry[1]
        reset = entry[2] if len(entry) > 2 else None     # an entry names its own start value
        module = sys.modules.get(name)
        var = getattr(module, attr, None) if module is not None else None
        if isinstance(var, contextvars.ContextVar):
            # a context var outlives the test that set it — the worker thread runs the whole
            # suite in ONE context: the next test must not read a previous search's merged
            # ranking or cache status through it (the land failure of 20.12: an M4 test's
            # `learned:` row rode into another worker-test's faked CLI card)
            var.set(reset)
            cleared.append(f'{name}.{attr}')
    return cleared


def tests_isolation_configure(config):
    """Drop the launching project's environment, register the opt-out marker and the notes slot,
    and set the strict tmp_path retention the shared isolation applies to every suite.

    Search: pytest configure isolation, marker registration, drop caller project env,
    strict tmp_path retention defaults, run basetemp under the sandbox home.

    The drop happens here, before collection: a module that reads the environment at import
    must not bake the launcher's values into itself — an import-time capture cannot be
    returned to by any later fixture.

    The suite-run context (`tests.run`) is captured here too, BEFORE the drop and before any
    fixture swaps `HOME`: the launch directory, the home the process started with, the trigger
    marker, the fast marker and the bench switch. The per-test temporary homes never touch these —
    the one event a real session writes lands in the home it was launched with. The journal target
    itself is a core concern: the seam's subscribers capture it from the live launch environment
    here, before the drop removes the journal env overrides (`tests_seam_configure`), so the
    universal plugin names no journal path and no core module.

    The tmp tree of the run gets its discipline here too: the strict retention defaults
    (`_tests_isolation_retention_defaults`) and the run's basetemp under the sandbox home
    (`_tests_isolation_basetemp_under_home`) — both before the built-in tmpdir plugin creates the
    factory, which happens at its own `pytest_configure`, after this one.
    """
    config._clacoto_tests_cwd = os.getcwd()
    config._clacoto_tests_home = Path(os.environ.get('HOME') or Path.home()).expanduser()
    tests_live_home_guard.tests_live_home_guard_install()
    _tests_isolation_retention_defaults(config)
    _tests_isolation_basetemp_under_home(config)
    trigger = os.environ.get(TESTS_RUN_TRIGGER_ENV, '').strip()
    config._clacoto_tests_trigger = trigger if trigger in TESTS_RUN_TRIGGERS else 'manual'
    config._clacoto_tests_fast = os.environ.get(TESTS_FAST_ENV, '').strip() == '1'
    config._clacoto_tests_slot_wait = _clacoto_tests_env_seconds(TESTS_SLOT_WAIT_ENV)
    config._clacoto_tests_bench = os.environ.get(TESTS_BENCH_ENV, '').strip() == '1'
    tests_seam.tests_seam_configure({'home': str(config._clacoto_tests_home),
                                     'cwd': config._clacoto_tests_cwd})
    _clacoto_project_env_drop()
    tests_lint.tests_lint_add(config)
    config.addinivalue_line(
        'markers',
        f'{ISOLATION_MARKER}: run with the machine\'s real environment — no temporary home, '
        'no console env drops')
    config.addinivalue_line(
        'markers',
        f'{CLACOTO_BENCH_MARKER}: a measured heavy bench, skipped in the default run — call it '
        f'back with `-m {CLACOTO_BENCH_MARKER}` or {TESTS_BENCH_ENV}=1')
    config.addinivalue_line(
        'markers',
        f'{CLACOTO_REAL_ENCODER_MARKER}: lift the no-real-model switch for an explicit quality '
        'bench — the real encoder may load (heavy: ~1 GB); every other test uses fake_encoder')
    config._clacoto_home_notes = []
    # The per-worker memory watch: peak RSS per worker and the top tests by retained RSS growth.
    config._clacoto_mem_peaks = {}
    config._clacoto_mem_top = []
    # The per-test peak sampler's results (nodeid -> peak MiB above the start level),
    # folded from the workers' `clacoto_heavy_peaks` at testnodedown.
    config._clacoto_heavy_peaks = {}
    _TESTS_PEAKS.clear()


def tests_isolation_collection_modifyitems(config, items):
    """The bench level sits out the default run: marked items skip unless the run calls them back.

    Search: bench level skipped by default, run bench tests on demand, clacoto_bench marker gate.

    The call-back is a marker expression naming the marker (a `-m clacoto_bench` run, which makes
    the run partial anyway) or the env switch read at configure (the run stays full). The check
    skips, not deselects: the bench items are visible in the run's report as skips, so a suite
    that quietly lost its bench is visible in the skip count.
    """
    if config._clacoto_tests_bench or CLACOTO_BENCH_MARKER in (config.option.markexpr or ''):
        return
    bench = pytest.mark.skip(
        reason=f'bench level: call it back with `-m {CLACOTO_BENCH_MARKER}` or {TESTS_BENCH_ENV}=1')
    for item in items:
        if item.get_closest_marker(CLACOTO_BENCH_MARKER):
            item.add_marker(bench)


def tests_isolation_sessionstart(session):
    """The suite-run clock starts here — the same span pytest's own summary duration measures.

    Search: pytest session start suite run clock, no real model switch set at session start.

    The no-real-model switch is set here, once per process (controller and each xdist worker):
    `CLACOTO_TESTS_NO_REAL_MODEL=1` in the environment, inherited by every subprocess a test
    launches, so a live CLI smoke is covered too. The library-boundary catch-all is installed
    alongside it. The `clacoto_real_encoder` marker lifts the switch for one marked bench test.

    The launcher's failure file is taken out of the environment: a pytest that a test starts
    would write its own expected failures there. Only the controller keeps the name.
    """
    session.config._clacoto_tests_start = time.time()
    name = os.environ.pop(CLACOTO_TESTS_FAILURES_FILE_ENV, '')
    _CLACOTO_FAILURES_FILE[:] = [] if hasattr(session.config, 'workerinput') else [name]
    os.environ[CLACOTO_TESTS_NO_REAL_MODEL_ENV] = '1'
    clacoto_model_guard_install()


def tests_isolation_sessionfinish(session, exitstatus):
    """The worker's notes travel to the controller through `workeroutput` (an xdist run);
    the controller records the one `tests.run` event of the session.

    Search: pytest session finish home notes, tests run journal event.
    """
    config = session.config
    peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if hasattr(config, 'workeroutput'):
        config.workeroutput['clacoto_home_notes'] = list(_CLACOTO_HOME_NOTES)
        config.workeroutput['clacoto_mem_peak_kb'] = peak_kb
        config.workeroutput['clacoto_mem_top'] = _tests_isolation_mem_tagged(config)
        config.workeroutput['clacoto_heavy_peaks'] = dict(_TESTS_PEAKS)
    else:
        config._clacoto_home_notes = list(_CLACOTO_HOME_NOTES)
        config._clacoto_mem_peaks['main'] = peak_kb
        config._clacoto_heavy_peaks = dict(_TESTS_PEAKS)
        _tests_isolation_mem_merge(config, _tests_isolation_mem_tagged(config))
    # The home-write summary is taken BEFORE the session's own journal events: the plugin's
    # `tests.run` write appends to the launch home's journal, which is not a test's leak.
    home_writes = tests_live_home_guard.tests_live_home_guard_summary()
    _clacoto_tests_run_emit(session, exitstatus)
    _clacoto_tests_home_write_emit(session, home_writes)
    _clacoto_tests_memory_emit(session)
    # Restore the process to its pre-session state: the switch and the import hook are session
    # affairs (a long-lived process that ran pytest must not keep forbidding real models after).
    os.environ.pop(CLACOTO_TESTS_NO_REAL_MODEL_ENV, None)
    clacoto_model_guard_uninstall()


@pytest.hookimpl(optionalhook=True)
def tests_isolation_testnodedown(node, error):
    """A finished worker's home notes join the controller's report.

    Search: xdist worker home notes.
    """
    output = getattr(node, 'workeroutput', {})
    node.config._clacoto_home_notes.extend(output.get('clacoto_home_notes') or ())
    peak = output.get('clacoto_mem_peak_kb')
    if peak:
        node.config._clacoto_mem_peaks[node.gateway.id] = peak
    _tests_isolation_mem_merge(node.config, output.get('clacoto_mem_top') or ())
    heavy_peaks = getattr(node.config, '_clacoto_heavy_peaks', None)
    if heavy_peaks is None:
        heavy_peaks = node.config._clacoto_heavy_peaks = {}
    heavy_peaks.update(output.get('clacoto_heavy_peaks') or {})


def tests_isolation_runtest_logreport(report):
    """Append a failed test's nodeid to the launcher's failure file, as it fails.

    Search: per-failure line file, failed tests before the kill, reporter line in shared plugin.
    """
    if not report.failed or not any(_CLACOTO_FAILURES_FILE):
        return
    try:
        with open(_CLACOTO_FAILURES_FILE[0], 'a', encoding='utf-8') as handle:
            handle.write(report.nodeid + '\n')
    except OSError:
        pass


def tests_isolation_terminal_summary(terminalreporter):
    """The real-home report at the end of the session: a line per changed watched file.

    Search: real home report end of session.
    """
    notes = [note for note in getattr(terminalreporter.config, '_clacoto_home_notes', []) if note]
    if notes:
        terminalreporter.write_sep('-', 'the real home')
        for note in notes:
            terminalreporter.write_line(note)
    _tests_isolation_mem_summary(terminalreporter)


def tests_isolation_cmdline_main(config):
    """The run lands in the OS sandbox unless it is already there.

    Search: plain pytest under the OS sandbox, auto re-exec into bubblewrap.

    The in-process isolation above is the second line; the OS sandbox is the first: a plain
    `pytest` carries no wrapper, so the hook re-runs the same arguments through the sandbox
    wrapper (`tests_sandbox.tests_sandbox_autorun`) before the session starts. A run that already
    carries the sandbox marker (the wrapper's own child, an xdist worker) falls through untouched.
    """
    return tests_sandbox.tests_sandbox_autorun(config)


@pytest.fixture(name='fake_encoder')
def tests_isolation_fake_encoder():
    """A deterministic fake encoder for tests that rank by meaning — no real model loads.

    Search: fake encoder fixture for semantic tests, deterministic encoder without a model.

    The shared `clacoto_model_guard_fake_encoder`: a normalized bag-of-words hashing vector per
    text, stable run to run, with a `model_tag` the vector cache keys on. Pass it as `encoder=` to
    the semantic index / hits / recipe search. The real encoder is forbidden in tests (the
    `CLACOTO_TESTS_NO_REAL_MODEL` switch); the one opt-in for a real-model quality bench is the
    `clacoto_real_encoder` marker.
    """
    return clacoto_model_guard_fake_encoder


# The hook names pytest calls — the module aliases the prefixed functions above. The private
# section below is read by them at run time, so the definitions come after the publics.
pytest_configure = tests_isolation_configure
pytest_collection_modifyitems = tests_isolation_collection_modifyitems
pytest_collect_file = tests_lint.tests_lint_collect
pytest_sessionstart = tests_isolation_sessionstart
pytest_runtest_logreport = tests_isolation_runtest_logreport
pytest_sessionfinish = tests_isolation_sessionfinish
pytest_testnodedown = tests_isolation_testnodedown
pytest_terminal_summary = tests_isolation_terminal_summary
pytest_cmdline_main = tests_isolation_cmdline_main


def tests_isolation_basetemp(request) -> str:
    """The run's basetemp with a trailing separator, '' when the session has no temp tree yet.

    Search: run basetemp for the per-test sweeps, temp tree root detection for cache purge

    The one place the plugin asks "what does the run own on disk": the module sweep and the
    scoped cache purge both key on it, and a session without a usable temp factory answers ''
    (the sweeps then take their strict branch: evict everything keyed by a path, clear everything
    declared scoped — doubt is the reason to clear, never to keep). The path is given as the
    factory reports it — the module sweep compares against where modules were really loaded from,
    a scoped cache resolves the root itself before matching its resolved keys.
    """
    factory = getattr(request.config, '_tmp_path_factory', None)
    if factory is None:
        return ''
    try:
        return str(Path(factory.getbasetemp())) + os.sep
    except (OSError, AttributeError):
        return ''



def _tests_isolation_retention_defaults(config) -> None:
    """The strict tmp_path retention every suite carrying the plugin inherits: one session kept,
    and only the failed tests' dirs.

    Search: strict tmp_path retention defaults, pytest basetemp cleanup policy from a plugin.

    Replaces the registered defaults of `tmp_path_retention_count` (3 → 1) and
    `tmp_path_retention_policy` ("all" → "failed") before the built-in tmpdir plugin reads them —
    the plugin's `pytest_configure` runs before the factory is created, so the registered defaults
    are still replaceable here; the description and the type stand as registered, only the default
    changes, so a value a suite sets itself parses exactly as before. A suite that sets either
    value in its own ini (or `--override-ini`) keeps its own: the ini beats the registered
    default, and the plugin never writes the ini.
    """
    inidict = getattr(getattr(config, '_parser', None), '_inidict', None)
    if not inidict:
        return
    for name, default in (('tmp_path_retention_count', 1),
                          ('tmp_path_retention_policy', 'failed')):
        entry = inidict.get(name)
        if entry is not None:
            inidict[name] = (entry[0], entry[1], default)


def _tests_isolation_basetemp_under_home(config) -> None:
    """The wrapper's run home holds the run's pytest basetemp: one tree the wrapper cleans up.

    Search: sandbox basetemp under run home, pytest worker dirs one tree cleanup.

    Under the sandbox marker the session home is the wrapper's fresh temp dir; pointing
    `config.option.basetemp` inside it puts everything pytest makes — the per-test homes, the
    xdist worker dirs, the neutral cwd stand — under the one directory the wrapper removes when
    the run passes, and keeps (minus the rest of the home) when it fails. An xdist worker
    inherits the controller's basetemp and gets its own dir inside it, so no worker dir is left
    outside the run tree. A run with its own `--basetemp` keeps it: the option was given, not
    defaulted, and pytest never touches a user-named basetemp. A bare pytest run (no marker) is
    left to pytest's own defaults — the numbered basetemp under the temp dir, which pytest itself
    removes when the session passes under the strict policy.

    Each pytest process gets its own dir under the run home's `basetemp`: pytest removes a given
    basetemp on first use, so two processes sharing one home — a test launching a nested pytest
    that keeps the run's HOME — must not share one dir, or the nested run removes the parent's
    live tree. The process id makes the dir unique; the stable parent is the one the wrapper keeps
    on a failed run and prints.
    """
    marker = os.environ.get(tests_sandbox.TESTS_SANDBOX_MARKER_ENV)
    if marker != tests_sandbox.TESTS_SANDBOX_MARKER_BWRAP:
        return
    if getattr(config.option, 'basetemp', None):
        return
    basetemp = (config._clacoto_tests_home / tests_sandbox.TESTS_SANDBOX_BASETEMP_NAME
                / str(os.getpid()))
    config.option.basetemp = str(basetemp)
    basetemp.mkdir(parents=True, exist_ok=True)


# The home the pytest process started with — read at import, before any fixture has had a
# chance to patch the environment. The session report compares the end state against it.
_REAL_HOME = Path(os.environ.get('HOME') or Path.home()).expanduser()

# The notes of the session report: a watched file moved during the run.
_CLACOTO_HOME_NOTES = []


def _clacoto_home_complaint(home, lines):
    """The session-report text of a changed watched file."""
    return (f'the test run changed the real home ({home}) — a test wrote where it should not:\n  '
            + '\n  '.join(lines))


def _clacoto_home_note(home, lines):
    """Record a moved watched file: a line of the end-of-session report, not a failure."""
    _CLACOTO_HOME_NOTES.append(_clacoto_home_complaint(home, lines))


def _clacoto_isolation_off(request) -> bool:
    """The opt-out: a test marked `clacoto_real_env` keeps the machine's real environment."""
    return request.node.get_closest_marker(ISOLATION_MARKER) is not None


@pytest.fixture(autouse=True)
def _clacoto_real_encoder_guard(request, monkeypatch):
    """The one opt-in: a test marked `clacoto_real_encoder` lifts the no-real-model switch.

    Search: clacoto_real_encoder marker lifts the no real model switch for a quality bench.

    The switch is set for the whole session at session start; for a marked bench test it is lifted
    here (monkeypatch restores it afterwards), so the encoder factory and the library-boundary
    wrappers call through to the real model. Every other test keeps the switch and uses fake_encoder.
    """
    if request.node.get_closest_marker(CLACOTO_REAL_ENCODER_MARKER) is not None:
        monkeypatch.delenv(CLACOTO_TESTS_NO_REAL_MODEL_ENV, raising=False)


# What the launching project injected into the environment; kept for the marker's restore.
_CLACOTO_PROJECT_ENV: dict = {}


def _clacoto_project_env_drop() -> None:
    """The launcher's project environment leaves the process before anything reads it.

    Search: drop caller project env, foreign CLACOTO_NAME in tests, project identity leak suite.

    A project runner exports what the registry names — the label the journals answer with, the
    service settings — into every command it launches; a layer suite run from that project's
    shell would answer its tests with a foreign identity (`CLACOTO_NAME` of someone else, a
    strategy that was supposed to be missing). The names come from the registry
    (`config_env_injected`) — a newly declared variable is covered without a second copy. The
    values stay in `_CLACOTO_PROJECT_ENV`; the `clacoto_real_env` marker hands them back.
    """
    for name in config_env_injected():
        _CLACOTO_PROJECT_ENV.setdefault(name, os.environ.pop(name, ''))


@pytest.fixture(autouse=True)
def _clacoto_project_env_guard(monkeypatch, request):
    """A marked test gets the launcher's project names back: the opt-out covers the drop too.

    A value the code captured at import time cannot be returned by a fixture — the import
    already happened; that is the marker's honest limit, the drop at configure is what makes
    imports see the clean environment instead.
    """
    if _clacoto_isolation_off(request):
        for name, value in _CLACOTO_PROJECT_ENV.items():
            monkeypatch.setenv(name, value)


@pytest.fixture(autouse=True)
def _clacoto_tests_env_guard():
    """A plain `os.environ` write by the code under test must not greet the next test.

    Search: env snapshot restore between tests, os.environ leak dispatcher label, journal identity
    leak suite, project label persists across tests worker.

    The drop at configure cleans the launcher's environment, but a worker runs many tests in one
    process: code under test that writes the environment with a plain assignment — the dispatcher's
    `os.environ[CLACOTO_NAME] = project` — would leave its value standing for the next test, whose
    journal then answers with a stranger's label. Snapshot the whole mapping before the test and
    restore it after: cheap (a few dozen entries) and it covers every writer, present and future.
    `monkeypatch`'s own setenv lands inside the snapshot, so the two never fight — its undo restores
    the value the snapshot holds, the plain write goes back to what it was before the test.
    """
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture(autouse=True, scope='session')
def _clacoto_neutral_cwd(tmp_path_factory):
    """The session stands in a neutral dir: the tree that launched the run is not a fixture.

    Search: neutral cwd for the test session, foreign launch directory isolation.

    The suite anchors on files, not on the standing place (the root conftest's own law), so
    the move is invisible to the tests; what it removes is the accidental reach — a default
    root taken from the floor, a `.env` of the stranger's tree. The starting place comes back
    at the end, if it still exists.
    """
    started = Path.cwd()
    stand = tmp_path_factory.mktemp('clacoto-cwd')
    os.chdir(stand)
    try:
        yield stand
    finally:
        if started.is_dir():
            os.chdir(started)


@pytest.fixture(autouse=True)
def _clacoto_tmp_home(tmp_path_factory, monkeypatch, request):
    """Every test gets its own home: the real `~` stays untouched, the test writes under a temp dir.

    The redirect is a default, not a cage: a test that sets `HOME` of its own is answered the
    same way — `Path.home()`, `expanduser('~')` and the child processes follow the environment.
    A test marked `clacoto_real_env` runs with the machine's real home instead.
    """
    if _clacoto_isolation_off(request):
        return
    home = tmp_path_factory.mktemp('clacoto-home')
    # Seeded the way the real home looks to the tools: an empty `.claude/` (a write lands in a
    # fresh dir, not next to the person's settings), a git identity for the tests that commit,
    # and the XDG dirs the layer's caches write into — inside the temporary home.
    (home / '.claude').mkdir(exist_ok=True)
    (home / '.cache').mkdir(exist_ok=True)
    (home / '.config').mkdir(exist_ok=True)
    (home / '.gitconfig').write_text('[user]\n\tname = Test\n\temail = test@local\n',
                                     encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('XDG_CACHE_HOME', str(home / '.cache'))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home / '.config'))
    # The huggingface cache env follows the home too: a library that looks model weights up by
    # `HF_HOME` / `TRANSFORMERS_CACHE` rather than `HOME` finds the empty temp cache, not the real
    # one. Per test through monkeypatch, so the redirect is restored afterwards (one owner: the guard).
    for name, value in clacoto_model_guard_hf_env(home).items():
        monkeypatch.setenv(name, value)
    # The grammar pack downloads its parsers into an empty cache: one download per test, and a
    # stalled one hangs the suite. The parsers already on the machine are read from where they are.
    grammars = _tests_isolation_grammar_cache()
    if grammars and 'TREE_SITTER_LANGUAGE_PACK_CACHE_DIR' not in os.environ:
        monkeypatch.setenv('TREE_SITTER_LANGUAGE_PACK_CACHE_DIR', grammars)
    # `Path.home()` reads the environment itself — the redirect has to carry it too.
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: Path(os.environ.get('HOME') or home)))
    return home


@pytest.fixture(autouse=True)
def _clacoto_module_cache(request):
    """A test's imports from its own temp tree do not outlive it.

    Search: stale sys.modules after a temp dir is removed, per-test module cache isolation.

    Strict retention removes a passed test's `tmp_path` dir at teardown, but the modules that test
    imported from it (a generated project, a stand-in package) stay in `sys.modules` — the next
    test importing the same name would resolve it against a deleted path. Popping every module
    whose file lives under the session's basetemp keeps each test's imports to itself; the layer
    under the checkout is outside that tree, so it stays cached and the run does not re-import it.

    ⚠ The key is where the module was really loaded from (`__spec__.origin`), not `__file__`:
    the suite's own tests fake an installed layout by monkeypatching a layer module's `__file__`
    into their temp tree, and the sweep runs before that patch is undone — popping on the lie
    would evict a live layer module and every later test holding its import-time reference would
    patch a stale object while the code under test re-imports a fresh one.
    """
    yield
    root = tests_isolation_basetemp(request)
    if not root:
        return
    for name, module in list(sys.modules.items()):
        spec = getattr(module, '__spec__', None)
        origin = getattr(spec, 'origin', None) or getattr(module, '__file__', None)
        if origin and Path(origin).is_absolute() and str(Path(origin)).startswith(root):
            del sys.modules[name]




@pytest.fixture(autouse=True)
def _clacoto_console_env_guard(monkeypatch, request):
    """The launching console's markers are dropped: a suite run is a probe, not a person's session.

    Every session-id name `tool_usage_session_id` reads is dropped (the names come from the
    env registry — a new console name is covered without a second copy), so a test's journal records
    are not attributed to the human's session; `CLACOTO_USAGE_PROBE=1` marks the run a probe at
    the source. A test that needs a console sets the names itself — a fixture only drops what
    the console happened to carry. The plugin options the console carries (`CLAUDE_PLUGIN_OPTION_*`
    from the plugin's userConfig, the legacy `CLACOTO_PLUGIN_*` names) are dropped too: they pick
    the interpreter and the hooks' reach, and a test of that choice must see only what it set.
    A test marked `clacoto_real_env` keeps the console as it is.
    """
    if _clacoto_isolation_off(request):
        return
    for name in TOOL_USAGE_SESSION_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv(TOOL_USAGE_SYNTHETIC_ENV, raising=False)
    monkeypatch.delenv(TOOL_USAGE_DSH_SHELL_ENV, raising=False)
    for name in [key for key in os.environ if key.startswith(CLACOTO_CONSOLE_PLUGIN_PREFIXES)]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(TOOL_USAGE_PROBE_ENV, '1')


@pytest.fixture(autouse=True)
def _clacoto_shell_env_guard(monkeypatch, request):
    """The shell must not decide: the console variables are fixed for every test.

    Search: shell env fixed for tests, NO_COLOR COLUMNS TERM TZ LANG isolation.

    `NO_COLOR` switches colour off, `COLUMNS` narrows the human text, `TERM` and `LANG` change
    what the libraries answer, and `TZ` moves local time — a suite run from a shell carrying
    any of them would answer differently from the same suite run from another shell. The
    variables are removed (`NO_COLOR`, `COLUMNS`) or fixed (`TERM`, `LANG`, `TZ`) before the
    test, so the test that cares sets its own value on top; a `clacoto_real_env` test keeps
    the machine's shell as it is. `TZ` is applied with `tzset` too: the C library reads the
    variable only when told.
    """
    if _clacoto_isolation_off(request):
        yield
        return
    monkeypatch.delenv('NO_COLOR', raising=False)
    monkeypatch.delenv('COLUMNS', raising=False)
    monkeypatch.setenv('TERM', 'xterm')
    monkeypatch.setenv('LANG', 'C.UTF-8')
    old_tz = os.environ.get('TZ')
    monkeypatch.setenv('TZ', 'UTC')
    tzset = getattr(time, 'tzset', None)
    if tzset is not None:
        tzset()
    yield
    if tzset is not None:
        if old_tz is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = old_tz
        tzset()


@pytest.fixture(autouse=True)
def _clacoto_live_home_window(request):
    """Attribute the test's writes to it; the allowance of a marked test never outlives the test.

    Search: live HOME guard window per test, clacoto_real_env allowance window.

    The audit hook is installed at plugin import and watches collection too; each test opens its
    attribution window here, then the session verdict names every write that landed outside the
    sandbox home. A `clacoto_real_env` mark passes the test's writes through — the documented
    per-test opt-out; the whole-run escape hatch is `CLACOTO_TESTS_ALLOW_REAL_HOME=1`.
    """
    tests_live_home_guard.tests_live_home_guard_window_open(
        request.node.nodeid, _clacoto_isolation_off(request))
    yield
    tests_live_home_guard.tests_live_home_guard_window_close()


@pytest.fixture(autouse=True)
def _clacoto_install_window(request):
    """Attribute the test's installs to it; the allowance of a marked test never outlives it.

    Search: install guard window per test, real_install marker allowance.

    A `real_install` mark passes the test's `uv pip install` / `pip install` through — the
    documented per-test opt-out; the whole-run escape hatch is `CLACOTO_TESTS_INSTALL_OK=1`.
    """
    tests_install_guard.tests_install_guard_window_open(
        request.node.nodeid, request.node.get_closest_marker(tests_install_guard.TESTS_INSTALL_MARKER)
        is not None)
    yield
    tests_install_guard.tests_install_guard_window_close()


@pytest.fixture(autouse=True)
def _clacoto_real_home_tripwire(request):
    """A write into the real home fails the test that made it, while the test runs.

    The checked set is small and stable (the settings files and the entry point); a test that
    needs to write under the real home is marked `clacoto_real_env` and the tripwire stands down
    for it — the session report still watches. The per-test check is by size and mtime, so a
    rewrite within the same nanosecond is left to the session check.
    """
    before = tests_isolation_home_state(_REAL_HOME)
    yield _REAL_HOME
    if not _clacoto_isolation_off(request):
        tests_isolation_home_check(_REAL_HOME, before)


@pytest.fixture(autouse=True, scope='session')
def _clacoto_live_home_watch():
    """The session verdict: a write outside the sandbox home fails the run at its end (17.12).

    Search: live HOME guard session verdict, tests wrote outside the sandbox HOME.

    The per-test `HOME` redirect of the isolation already holds the suite inside the sandbox;
    this covers what the redirect cannot: module imports at collection time, a handler thread
    answering after its test, a subprocess env that silently drops `HOME`. Every violation the
    audit hook recorded names the test that ran it; the list here is the incident report, and
    an empty list is the guarantee.
    """
    yield
    violations = tests_live_home_guard.tests_live_home_guard_violations()
    if violations and not _clacoto_live_home_foreign_guard():
        lines = list(violations)
        overflow = tests_live_home_guard.tests_live_home_guard_overflow()
        if overflow:
            lines.append(f'and {overflow} more')
        raise RuntimeError('tests wrote outside the sandbox HOME (owner rule, incident 17.12):\n  '
                           + '\n  '.join(lines))


@pytest.fixture(autouse=True, scope='session')
def _clacoto_install_watch():
    """The session verdict: an unmarked test that installed a real package fails the run.

    Search: install guard session verdict, test installed a real package.

    The environment is a parameter or a stub; the one marked test with a tiny local wheel
    carries the `real_install` mark. Every recorded install names the test that ran it.
    """
    yield
    violations = tests_install_guard.tests_install_guard_violations()
    if violations:
        raise RuntimeError('tests installed real packages (mark the one test real_install):\n  '
                           + '\n  '.join(violations))


def _clacoto_live_home_foreign_guard() -> bool:
    """Whether a suite still carries its own audit-hook live-home guard module.

    A released plugin that predates the shared guard keeps its own copy during the move; its
    module is loaded in the same process and its own session verdict is the guard of record.
    The shared one still records, but does not fail the run a second time for the plugin's
    deliberate guard self-tests (the `clacoto_real_env` window remains the per-test opt-out).
    """
    for name, module in list(sys.modules.items()):
        if module is None or name == tests_live_home_guard.__name__:
            continue
        if name.rsplit('.', 1)[-1].endswith('_live_home_guard'):
            return True
    return False


@pytest.fixture(autouse=True, scope='session')
def _clacoto_real_home_untouched():
    """The session report: the real home watched by content — every move is a line at the end.

    The journal stands out of this set on purpose: the session finish appends the run's own
    `tests.run` event to the real journal at the very end — the per-test tripwire watches the
    file for the tests, the session sweep must not read its own write as a complaint.
    """
    before = tests_isolation_home_state(_REAL_HOME, deep=True)
    yield _REAL_HOME
    moved = tests_isolation_home_diff(before, tests_isolation_home_state(_REAL_HOME, deep=True),
                                       files=CLACOTO_HOME_SESSION_FILES)
    if moved:
        _clacoto_home_note(_REAL_HOME, moved)


# ── the suite-run event (`tests.run`) ──
# One event per real pytest session, written by the controller at session finish from the
# context captured at configure. A child run launched under a temporary HOME (the plugin's own
# self-tests, a nested pytest) is synthetic and writes nothing — its captured home is a temp
# tree, so the event is skipped before any write. The write itself is a core concern: the plugin
# hands the event to the universal seam (`tests_seam`), whose core subscriber resolves the journal
# target from the launch home (captured at configure, before the env drop and the HOME swaps) and
# appends to the unified journal. The universal plugin names no journal path and no core module.


def _clacoto_tests_synthetic_home(home) -> bool:
    """Whether the launch home is a temporary test tree — a child run, not a person's suite.

    Search: tests run synthetic home, child pytest temp home skip.

    Inside the OS sandbox (the `bwrap` marker) the session's own home is a fresh temp tree by
    design, so the tempdir clause would silence every sandboxed run: there only a `pytest-of-`
    fixture home — or a home under the run's `pytest-basetemp` — marks a child run. Outside the
    sandbox the answer is the plain one.
    """
    parts = Path(home).parts
    if any(one.startswith('pytest-of-') or one == tests_sandbox.TESTS_SANDBOX_BASETEMP_NAME
           for one in parts):
        return True
    if os.environ.get(tests_sandbox.TESTS_SANDBOX_MARKER_ENV) == tests_sandbox.TESTS_SANDBOX_MARKER_BWRAP:
        return False
    tmp = tempfile.gettempdir()
    return str(home) == tmp or str(home).startswith(tmp + os.sep)


def _clacoto_tests_main_root(cwd) -> Path:
    """The project root in the git MAIN checkout of the launch directory — the stats subject.

    Search: tests run repo main root, suite run worktree to main repo, plugin project main root.
    """
    from clacoto_tools.config_.config_root import config_root_project_main  # noqa: PLC0415
    try:
        root = config_root_project_main(cwd)
        return root if root is not None else Path(cwd)
    except Exception:                    # noqa: BLE001 — a repo fact must not break the report
        return Path(cwd)


def _clacoto_tests_place(config) -> str:
    """The folder the run belongs to: where it was launched, or pytest's own root when that is deeper.

    Search: tests run project folder, plugin suite launched from the repository root.

    `pytest plugin/tests/x.py` started at the root of a repository with several packages takes
    the package's `pyproject.toml` as its root; the run is the package's, not the repository's.
    """
    root = Path(str(getattr(config, 'rootpath', '') or os.getcwd()))
    launched = getattr(config, '_clacoto_tests_cwd', '')
    if not launched or Path(launched).resolve() in root.resolve().parents:
        return str(root)
    return str(launched)


def _clacoto_tests_suite_kind(config) -> str:
    """'partial' when explicit file args or a -k/-m expression narrow the run; else 'full'.

    Search: tests run suite kind full partial, pytest selection narrow.
    """
    opt = config.option
    if getattr(opt, 'file_or_dir', None) or getattr(opt, 'keyword', '') \
            or getattr(opt, 'markexpr', ''):
        return 'partial'
    return 'full'


def _clacoto_tests_workers(config) -> int:
    """The xdist worker count of the run; 0 when the suite ran in one process.

    Search: tests run xdist workers, pytest numprocesses.
    """
    n = getattr(config.option, 'numprocesses', 0) or 0
    if isinstance(n, int):
        return n
    if str(n) == 'auto':
        return os.cpu_count() or 0
    return 0


def _clacoto_tests_durations(stats) -> dict:
    """Every test's total duration (setup+call+teardown), nodeid -> seconds.

    Search: tests run per nodeid duration, pytest durations by test.
    """
    durs: dict = {}
    for reports in stats.values():
        for rep in reports:
            if getattr(rep, 'when', None) not in ('setup', 'call', 'teardown'):
                continue
            nodeid = getattr(rep, 'nodeid', '')
            if nodeid:
                durs[nodeid] = durs.get(nodeid, 0.0) + float(getattr(rep, 'duration', 0) or 0)
    return durs


def _clacoto_tests_slowest(stats) -> list:
    """The slowest test ids with their total duration (setup+call+teardown), newest report wins.

    Search: tests run slowest tests, pytest per nodeid duration.
    """
    top = sorted(_clacoto_tests_durations(stats).items(), key=lambda kv: kv[1],
                 reverse=True)[:TESTS_RUN_SLOWEST]
    return [{'id': nid, 'sec': round(sec, 3)} for nid, sec in top if sec > 0]


def _clacoto_tests_heavy_limits() -> tuple:
    """The slow/heavy thresholds from the Tests tab settings; defaults when the registry cannot answer.

    Search: heavy thresholds settings slow_seconds memory_mib.
    """
    slow, mem = TESTS_SLOW_SECONDS_DEFAULT, TESTS_MEMORY_MIB_DEFAULT
    try:
        from clacoto_tools.config_.config_setting import config_setting_get  # noqa: PLC0415
        got_slow = config_setting_get(TESTS_SLOW_SECONDS_SETTING)
        got_mem = config_setting_get(TESTS_MEMORY_MIB_SETTING)
        if isinstance(got_slow, (int, float)) and not isinstance(got_slow, bool):
            slow = float(got_slow)
        if isinstance(got_mem, (int, float)) and not isinstance(got_mem, bool):
            mem = float(got_mem)
    except Exception:                        # noqa: BLE001 — the thresholds must not break the report
        pass
    return max(0.0, slow), max(0.0, mem)


def _clacoto_tests_heavy(stats, peaks, slow_seconds, memory_mib, previous_ids=()):
    """The heavy tests of the run and the previous heavy ones that ran below the limits now.

    Search: tests run heavy selection, peak_mib slow_seconds memory_mib.

    `heavy` carries every test with time >= `slow_seconds` or peak >= `memory_mib`, at most
    `TESTS_RUN_HEAVY`, largest excess first (the largest of the two ratios to the limits, so a
    test far over either limit leads). `heavy_below` carries the ids of `previous_ids` (the last
    known heavy ones) that ran this time and are below both limits — the honest counterpart: a
    test that was heavy before and is fast now must leave the heavy table, and only a run that
    actually ran it can say so. `peaks` is nodeid -> peak MiB above the start level, from the
    per-test sampler; a test without a peak reads 0.0.
    """
    durs = _clacoto_tests_durations(stats)
    heavy, heavy_ids = [], set()
    for nodeid, sec in durs.items():
        peak = float((peaks or {}).get(nodeid, 0.0) or 0.0)
        if sec >= slow_seconds or peak >= memory_mib:
            heavy.append({'id': nodeid, 'sec': round(sec, 3), 'peak_mib': round(peak, 1)})
            heavy_ids.add(nodeid)
    heavy.sort(key=lambda row: (-max(row['sec'] / slow_seconds if slow_seconds else 0.0,
                                     row['peak_mib'] / memory_mib if memory_mib else 0.0),
                                -row['sec'], -row['peak_mib']))
    below = []
    for nodeid in dict.fromkeys(previous_ids or ()):
        if nodeid in heavy_ids or nodeid not in durs:
            continue
        sec, peak = durs[nodeid], float((peaks or {}).get(nodeid, 0.0) or 0.0)
        if sec < slow_seconds and peak < memory_mib:
            below.append({'id': nodeid, 'sec': round(sec, 3), 'peak_mib': round(peak, 1)})
    below.sort(key=lambda row: (-row['sec'], -row['peak_mib']))
    return heavy[:TESTS_RUN_HEAVY], below


def _clacoto_tests_previous_heavy(config, repo_name='') -> tuple:
    """The test ids the last runs of this repo named as heavy; empty when none is known.

    Search: previous heavy ids journal tail, heavy_below last known heavy.

    The tail of the journal is read backwards over the newest `TESTS_HEAVY_PREVIOUS_RUNS` runs of
    the repo, not only the last one: a partial run between two full ones names other tests, and a
    repaired test must be seen below the limits several times before its median leaves the table.
    Ids come from `heavy` and `heavy_below`; a row written before `heavy` existed gives its
    `slowest`. Failure-soft: an unreadable journal means no previous heavy ones are known.
    """
    try:
        home = getattr(config, '_clacoto_tests_home', None)
        if home is None:
            return ()
        override = os.environ.get('CLACOTO_JOURNAL_FILE')
        if override:
            path = Path(override)
        elif os.environ.get('CLACOTO_JOURNAL_DIR'):
            path = Path(os.environ['CLACOTO_JOURNAL_DIR']) / 'events.jsonl'
        else:
            path = Path(home) / '.cache' / 'clacoto' / 'journal' / 'events.jsonl'
        with open(path, 'rb') as handle:
            handle.seek(max(0, handle.seek(0, 2) - TESTS_HEAVY_JOURNAL_TAIL))
            lines = handle.read().decode('utf-8', errors='ignore').splitlines()
    except OSError:
        return ()
    ids, runs = {}, 0
    for line in reversed(lines):
        if '"tests.run"' not in line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        payload = event.get('payload') if isinstance(event, dict) else None
        if event.get('kind') != 'tests.run' or not isinstance(payload, dict):
            continue
        if repo_name and payload.get('repo') and payload.get('repo') != repo_name:
            continue
        keys = ('heavy', 'heavy_below') if 'heavy' in payload else ('slowest',)
        for key in keys:
            ids.update((str(one['id']), None) for one in (payload.get(key) or [])
                       if isinstance(one, dict) and one.get('id'))
        runs += 1
        if runs >= TESTS_HEAVY_PREVIOUS_RUNS:
            break
    return tuple(ids)


def _clacoto_tests_failing(stats) -> list:
    """The first ids that failed or broke in setup, each once: names only, never the output.

    Search: tests run failed tests names, pytest failing node ids.
    """
    names = dict.fromkeys(getattr(rep, 'nodeid', '') for kind in ('failed', 'error')
                          for rep in stats.get(kind, []))
    return [{'id': one} for one in names if one][:TESTS_RUN_FAILING]


def _clacoto_tests_env_seconds(name: str) -> float:
    """A seconds-value from an environment marker read at configure; 0.0 when absent or junk.

    Search: parse env seconds marker, slot wait env float fallback.

    The wrapper writes its child markers in plain decimal seconds; a test environment with a
    stray value must not bend the event — the honest zero reads "no wait recorded".
    """
    try:
        return max(0.0, float(os.environ.get(name, '').strip() or 0))
    except ValueError:
        return 0.0


def _clacoto_tests_run_payload(session, exitstatus):
    """The session's machine facts: counts, seconds, workers, trigger, the fast marker, the
    slowest and the failing ids; None when nothing ran (a collection-only or empty session is not a suite run).

    Search: tests run payload, pytest session counts duration slowest.
    """
    config = session.config
    tr = config.pluginmanager.get_plugin('terminalreporter')
    stats = getattr(tr, 'stats', {}) or {}
    passed = len(stats.get('passed', []))
    failed = len(stats.get('failed', []))
    errors = len(stats.get('error', []))
    skipped = len(stats.get('skipped', []))
    collected = int(getattr(session, 'testscollected', 0) or 0)
    if not collected and not (passed or failed or errors or skipped):
        return None
    cwd = _clacoto_tests_place(config)
    main = _clacoto_tests_main_root(cwd)
    start = getattr(config, '_clacoto_tests_start', 0)
    slot_wait = float(getattr(config, '_clacoto_tests_slot_wait', 0) or 0)
    out = {
        'repo': main.name if main else Path(cwd).name,
        'suite': _clacoto_tests_suite_kind(config),
        'collected': collected, 'passed': passed, 'failed': failed,
        'skipped': skipped, 'errors': errors,
        'seconds': round(time.time() - start, 2) if start else 0.0,
        'workers': _clacoto_tests_workers(config),
        'exitstatus': int(exitstatus),
        'trigger': getattr(config, '_clacoto_tests_trigger', 'manual'),
        'fast': bool(getattr(config, '_clacoto_tests_fast', False)),
        'slowest': _clacoto_tests_slowest(stats),
    }
    slow_seconds, memory_mib = _clacoto_tests_heavy_limits()
    heavy, heavy_below = _clacoto_tests_heavy(
        stats, getattr(config, '_clacoto_heavy_peaks', {}) or {}, slow_seconds, memory_mib,
        _clacoto_tests_previous_heavy(config, out['repo']))
    out['heavy'] = heavy
    if heavy_below:
        out['heavy_below'] = heavy_below
    failing = _clacoto_tests_failing(stats)
    if failing:
        out['failing'] = failing
    if slot_wait > 0:
        # Only a run that actually stood in the slot queue reports a wait; a run that took its
        # slot at once reports none — the Tests page counts the waited runs, not the quiet pool.
        out['slot_wait_s'] = round(slot_wait, 1)
    return out


def _clacoto_tests_emit(session, kind, payload) -> None:
    """Hand one suite event to the seam's subscribers; controller only, synthetic skipped, failure-soft.

    Search: emit suite journal event, pytest session journal write, tests run tests memory emit.

    The controller emits (an xdist worker has `workerinput` and stays silent — the controller's
    terminal reporter holds the aggregated facts). A child run under a temporary HOME is skipped.
    The write itself — the journal target, the MAIN-checkout attribution, the off switch — is the
    core subscriber's job (`tests_seam`); the universal plugin only decides whether this session
    emits at all and passes the launch context. The seam is failure-soft: no subscriber, no write,
    and a subscriber that raises never breaks the suite report.
    """
    config = session.config
    if payload is None or hasattr(config, 'workerinput'):
        return
    home = getattr(config, '_clacoto_tests_home', None)
    if home is None or _clacoto_tests_synthetic_home(home):
        return
    cwd = _clacoto_tests_place(config)
    tests_seam.tests_seam_emit(kind, payload, {'home': str(home), 'cwd': cwd})


def _clacoto_tests_run_emit(session, exitstatus) -> None:
    """Write the one `tests.run` event of a real session: counts, duration, workers, slowest ids.

    Search: emit tests run event, pytest session journal write.
    """
    try:
        payload = _clacoto_tests_run_payload(session, exitstatus)
    except Exception:                    # noqa: BLE001 — the journal must not break the suite report
        return
    _clacoto_tests_emit(session, 'tests.run', payload)


def _clacoto_tests_home_write_emit(session, summary=None) -> None:
    """Write the one `tests.home_write` event of a real session, when a test wrote the real home.

    Search: emit tests home write event, journal run wrote into the home folder.

    One row for the whole run (not one per violation): the total count, the first five
    `~`-relative paths, the run's caller (its trigger) and its repository — the same
    hand-off as `tests.run`, so the tools package names no core module. A clean run
    writes nothing. `summary` is the home-write fact captured before the session's own
    journal events; absent, it is read now. Failure-soft: the journal must not break the
    suite report.
    """
    try:
        if summary is None:
            summary = tests_live_home_guard.tests_live_home_guard_summary()
        if not summary.get('count'):
            return
        config = session.config
        cwd = _clacoto_tests_place(config)
        main = _clacoto_tests_main_root(cwd)
        payload = {'repo': main.name if main else Path(cwd).name,
                   'caller': getattr(config, '_clacoto_tests_trigger', 'manual'),
                   'count': int(summary['count']),
                   'paths': list(summary.get('paths') or [])}
        _clacoto_tests_emit(session, 'tests.home_write', payload)
    except Exception:                    # noqa: BLE001 — the journal must not break the suite report
        return


# ── the per-worker memory watch ──
# A cheap watch every session carries: each worker's peak RSS and the tests that grew it the most.
# The growth is measured AFTER the per-test cache reset and malloc trim, so it is what a test
# RETAINED (a leak or a first heavy import), not a transient spike the trim already returned. The
# peaks travel to the controller via workeroutput; the terminal summary prints them and the one
# `tests.memory` journal line carries them to the stats report (the "memory allocated to tests"
# chart). The record is deliberately flat: run id, repo, timestamp, per-worker peak MiB, the total
# peak and the top tests — no report page is built here.

# This process's bounded top-growth list: `[delta_mib, nodeid]`, biggest first.
_TESTS_MEM_TOP: list = []
# The page size, captured once at import — before any test can stand `os.sysconf` in for the code
# under test (the proc_ tests do). Reading it per measurement would let such a test inflate the
# reported RSS by its fake page size; the watch must measure the real process, not the test's stub.
try:
    _TESTS_MEM_PAGE_SIZE = os.sysconf('SC_PAGE_SIZE')
except (ValueError, OSError, AttributeError):
    _TESTS_MEM_PAGE_SIZE = 4096


def _tests_isolation_rss_pages() -> int:
    """This process's resident pages, straight off /proc/self/statm; 0 when the read fails."""
    try:
        with open('/proc/self/statm', 'rb') as handle:
            return int(handle.read().split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def _tests_isolation_rss_mib() -> float:
    """The process's current RSS in MiB, read from /proc (cheap; no psutil import per test)."""
    return _tests_isolation_rss_pages() * _TESTS_MEM_PAGE_SIZE / 1048576.0


def _tests_isolation_mem_cap_mib(proc: str = '/proc/self/cgroup',
                                 base: str = '/sys/fs/cgroup') -> float:
    """The memory ceiling this process runs under, MiB; 0 — no ceiling to draw against.

    Search: cgroup memory limit of the run, systemd scope memory max read, memory ceiling mib.

    The suite of the ecosystem runs inside a scoped launch (`systemd-run --user --scope -p
    MemoryMax=…`), so the cap the peaks must be judged against is the process's OWN cgroup2
    limit, not a number a report repeats from the profile: the journal carries what the run
    really had. The path comes from `/proc/self/cgroup` (`0::<path>` on the unified hierarchy);
    an unrestricted cgroup answers `max`. Outside a scope, on a foreign hierarchy or a denied
    read — 0: no line on the chart, never a guessed one. (`proc`/`base` stand where the kernel
    files for the tests; production calls read the real ones.)
    """
    try:
        rel = ''
        with open(proc, encoding='utf-8') as handle:
            for line in handle:
                parts = line.rstrip('\n').split(':', 2)
                if len(parts) == 3 and parts[0] == '0' and parts[2].startswith('/'):
                    rel = parts[2]
        if not rel:
            return 0.0
        raw = (Path(base) / rel.lstrip('/') / 'memory.max').read_text().strip()
    except (OSError, ValueError):
        return 0.0
    if raw in ('', 'max'):
        return 0.0
    try:
        return round(int(raw) / 1048576.0, 1)
    except ValueError:
        return 0.0


def _tests_isolation_mem_record(nodeid, delta_mib) -> None:
    """Keep the biggest retained RSS growths of this worker, bounded to TESTS_MEM_TOP_N."""
    delta = round(delta_mib, 1)
    if delta <= 0:
        return
    _TESTS_MEM_TOP.append([delta, nodeid])
    _TESTS_MEM_TOP.sort(key=lambda row: -row[0])
    del _TESTS_MEM_TOP[TESTS_MEM_TOP_N:]


def _tests_isolation_worker_id(config) -> str:
    """This process's xdist worker id from the worker input, or 'main' for a single-process session."""
    return (getattr(config, 'workerinput', None) or {}).get('workerid', 'main')


def _tests_isolation_mem_tagged(config) -> list:
    """This worker's top growths tagged with its id: `[delta_mib, nodeid, worker]`."""
    worker = _tests_isolation_worker_id(config)
    return [[delta, nodeid, worker] for delta, nodeid in _TESTS_MEM_TOP]


def _tests_isolation_mem_merge(config, entries) -> None:
    """Fold tagged growth entries into the controller's bounded global top list."""
    top = getattr(config, '_clacoto_mem_top', None)
    if top is None:
        top = config._clacoto_mem_top = []
    top.extend(entries)
    top.sort(key=lambda row: -row[0])
    del top[TESTS_MEM_TOP_N:]


def _tests_isolation_mem_summary(terminalreporter) -> None:
    """The memory report: peak RSS per worker (biggest first) and the top RSS-growth tests."""
    config = terminalreporter.config
    peaks = getattr(config, '_clacoto_mem_peaks', {})
    if not peaks:
        return
    terminalreporter.write_sep('-', 'memory')
    for nodeid, peak in sorted(peaks.items(), key=lambda item: -item[1]):
        terminalreporter.write_line(f'{peak / 1024:8.1f} MiB  {nodeid}')
    top = getattr(config, '_clacoto_mem_top', [])
    if top:
        terminalreporter.write_line('  top RSS growth (retained after reset+trim):')
        for delta, nodeid, worker in top:
            terminalreporter.write_line(f'{delta:8.1f} MiB  [{worker}] {nodeid}')


def _clacoto_tests_memory_payload(session) -> dict | None:
    """The session's memory facts: run id, repo, suite kind, timestamp, per-worker peak MiB, sums,
    the fast marker, top tests.

    Search: tests memory payload, worker peak rss top growth record.

    `total_mib` is the sum of the per-worker peaks: the number a run's memory ceiling (a systemd
    MemoryMax) is judged against — no single worker shows the whole suite's footprint.
    """
    config = session.config
    peaks = getattr(config, '_clacoto_mem_peaks', {})
    if not peaks:
        return None
    workers = {nodeid: round(peak / 1024, 1) for nodeid, peak in peaks.items()}
    cwd = _clacoto_tests_place(config)
    main = _clacoto_tests_main_root(cwd)
    start = getattr(config, '_clacoto_tests_start', 0) or time.time()
    top = [{'id': nodeid, 'grow_mib': delta, 'worker': worker}
           for delta, nodeid, worker in getattr(config, '_clacoto_mem_top', [])]
    return {
        'run': f'{int(start)}-{os.getpid()}',
        'repo': main.name if main else Path(cwd).name,
        'suite': _clacoto_tests_suite_kind(config),
        'ts': round(time.time(), 3),
        'workers': workers,
        'peak': max(workers.values()),
        'total_mib': round(sum(workers.values()), 1),
        'cap_mib': _tests_isolation_mem_cap_mib(),
        'fast': bool(getattr(config, '_clacoto_tests_fast', False)),
        'top': top,
    }


def _clacoto_tests_memory_emit(session) -> None:
    """Write the one `tests.memory` event of a real session; failure-soft, never breaks the suite.

    Search: emit tests memory event, worker peak rss journal write.
    """
    try:
        payload = _clacoto_tests_memory_payload(session)
    except Exception:                    # noqa: BLE001 — the journal must not break the suite report
        return
    _clacoto_tests_emit(session, 'tests.memory', payload)


# ── the per-test peak sampler ──
# One daemon thread per worker samples, about every half a second and only while a test
# runs, the memory of the test process AND all its descendants — a browser or a database a
# test started counts, not only the pytest process itself. Each process counts by its own
# memory, `(resident - shared)` pages from `/proc/<pid>/statm`, so pages shared by the
# browser processes are not counted many times. The baseline is the same tree total at the
# start of the test; `peak_mib` is the largest excess over it. A process that vanished is
# skipped. A daemon container outside the process tree is not in the tree — the docs say so,
# it is not chased. Failure-soft: a broken read never bends the test's result. The sampler
# takes its `reader` and its `tick` as arguments, so the tests drive it with fakes and never
# wait on a wall clock.

_TESTS_PEAKS: dict = {}


def _tests_isolation_proc_reader(pid):
    """`(children, own MiB)` of one process, or None when it vanished.

    Search: proc statm own memory, task children descendants, peak sampler reader.

    Own memory is `(resident - shared)` pages from `/proc/<pid>/statm` (field 1 and 3);
    children are the pids listed by `/proc/<pid>/task/*/children`. A vanished process
    answers None; a process with no children file answers an empty list.
    """
    try:
        with open(f'/proc/{pid}/statm', 'rb') as handle:
            fields = handle.read().split()
        own = max(0, int(fields[1]) - int(fields[3])) * _TESTS_MEM_PAGE_SIZE / 1048576.0
    except (OSError, ValueError, IndexError):
        return None
    children = []
    try:
        import glob as _glob  # noqa: PLC0415 — local: the import must not cost every reader
        for path in _glob.glob(f'/proc/{pid}/task/*/children'):
            try:
                with open(path, encoding='utf-8') as handle:
                    children.extend(int(one) for one in handle.read().split() if one.isdigit())
            except (OSError, ValueError):
                continue
    except Exception:                        # noqa: BLE001 — children are a best-effort walk
        pass
    return children, own


def _tests_isolation_tree_mib(root_pid, reader) -> float:
    """The own memory of a process and all its descendants, MiB; vanished processes skipped.

    Search: descendant tree memory total, proc children walk.
    """
    total, seen, stack = 0.0, set(), [root_pid]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        got = reader(pid)
        if got is None:
            continue
        children, own = got
        total += float(own or 0.0)
        stack.extend(children or ())
    return total


def _tests_isolation_peak_track(root_pid, reader, tick, stop) -> float:
    """The largest tree excess over the start baseline, sampled while `stop` is unset.

    Search: peak sampler track, baseline tree total, sample tick stop.

    `reader` answers `_tests_isolation_proc_reader`'s shape, `tick(seconds)` waits one
    interval — both injected, so a test drives the sampler with a fake tree and a tick that
    stops it after a few rounds, never a wall clock. The first sample is the baseline; the
    peak is the largest `total - baseline` over the later samples, floored at 0.0.
    """
    try:
        baseline = _tests_isolation_tree_mib(root_pid, reader)
    except Exception:                        # noqa: BLE001 — no baseline, no peak: honest zero
        return 0.0
    peak = 0.0
    while not stop.is_set():
        tick(TESTS_HEAVY_SAMPLE_S)
        if stop.is_set():
            break
        try:
            total = _tests_isolation_tree_mib(root_pid, reader)
        except Exception:                    # noqa: BLE001 — one broken sample is skipped
            continue
        peak = max(peak, total - baseline)
    return max(0.0, peak)


@pytest.fixture(autouse=True)
def _clacoto_tests_heavy_guard(request):
    """Sample the test's process tree while it runs and record its peak for `tests.run`.

    The thread is a daemon, one per worker, started before the test and stopped after it;
    The tick is the stop event's own wait, so the end of a test wakes the thread at once: a sleep
    would make every test of the suite wait out the rest of its half second.
    A test shorter than one tick records 0.0 — the honest "no sample landed", not a spike.
    The result lands in `_TESTS_PEAKS` for the session finish, failure-soft throughout.
    `CLACOTO_TESTS_HEAVY_OFF=1` stands the sampler down (for measuring its cost).
    """
    if os.environ.get('CLACOTO_TESTS_HEAVY_OFF'):
        yield
        return
    stop = threading.Event()
    holder: list = []
    thread = threading.Thread(target=lambda: holder.append(
        _tests_isolation_peak_track(os.getpid(), _tests_isolation_proc_reader,
                                    stop.wait, stop)), daemon=True)
    try:
        thread.start()
    except Exception:                        # noqa: BLE001 — no thread, the test runs on
        thread = None
    yield
    stop.set()
    if thread is not None:
        thread.join(timeout=2.0)
    try:
        _TESTS_PEAKS[request.node.nodeid] = float(holder[0]) if holder else 0.0
    except Exception:                        # noqa: BLE001 — the peak never bends the result
        pass


# The UNIVERSAL process-lifetime caches, keyed by paths or names: a test's `tmp_path` root must not
# live past the test. Only modules already imported are touched — the reset never imports. The core's
# caches are not named here (a universal tool names no core module, rule 8): the core declares them
# through the seam (`tests_seam.tests_seam_caches`), and the reset merges the two tables. A dict
# entry is `(module, attr)` — cleared whole — or `(module, attr, 'basetemp')`: a self-verifying
# cache keyed by tree paths, purged only under the run's temp tree (the checkout entries survive).
_CLACOTO_TEST_DICT_CACHES = (
    ('clacoto_tools.browser.scenario.browser_scenario_store', '_CACHE'),
    ('clacoto_tools.config_.config_setting', '_CACHE'),      # the settings store: parsed file memo +
    ('clacoto_tools.config_.config_setting', '_MANUAL'),     # the extension rows — all keyed by paths
    ('clacoto_tools.config_.config_setting', '_DISCOVERED'), # or keys of a home that may be gone
)
_CLACOTO_TEST_LRU_CACHES = ()
# Singletons cached by assignment (a path or None): reset to None so the next test recomputes
# against its own cwd instead of inheriting a dead tmp_path root.
_CLACOTO_TEST_SINGLETON_CACHES = (
    ('clacoto_tools.config_.config_setting', '_DISCOVERED_AT'),  # else the cleared rows stay hidden
)


_LIBC = None  # the trim handle, resolved once: a teardown must not spawn a subprocess (a test
              # may stand `Popen` in for the code under test), so no `find_library` here.


def _tests_isolation_malloc_trim() -> None:
    """Return freed heap memory to the OS so a worker's RSS is what it uses, not what it peaked at.

    Linux glibc only; anywhere else the call is silently absent.
    """
    global _LIBC
    try:
        if _LIBC is None:
            import ctypes
            _LIBC = ctypes.CDLL('libc.so.6')
        _LIBC.malloc_trim(0)
    except (OSError, AttributeError):
        pass


@pytest.fixture(autouse=True)
def _clacoto_tests_memory_guard(request):
    """The per-test memory guard: the caches a test filled do not survive into the next test, and
    the freed heap is returned to the OS. The retained RSS growth is recorded for the memory watch.

    A cache keyed by a path is a leak when the path is a `tmp_path` that is gone: the next test
    that scans the same shape gets the dead root's entries. The reset runs after the test — a test
    that asserts on a cache reads it before the reset. The run's basetemp travels to the reset so
    the caches declared self-verifying (`'basetemp'` scope) lose only their temp-tree entries:
    the inventory of the committed checkout is the per-WORKER payload, everything keyed by a
    per-test tree goes out with the test that made it.
    """
    rss0 = _tests_isolation_rss_mib()
    yield
    tests_isolation_cache_reset(basetemp=tests_isolation_basetemp(request))
    _tests_isolation_malloc_trim()
    _tests_isolation_mem_record(request.node.nodeid, _tests_isolation_rss_mib() - rss0)


def _tests_isolation_grammar_cache() -> str:
    """The account's own cache folder when it already holds tree-sitter grammars, else empty.

    The account's home comes from the password database: `HOME` is a temporary folder here.
    """
    try:
        import pwd
        cache = Path(pwd.getpwuid(os.getuid()).pw_dir) / '.cache'
    except (ImportError, KeyError):
        return ''
    return str(cache) if (cache / 'tree-sitter-language-pack').is_dir() else ''


@pytest.fixture(autouse=True)
def _clacoto_tests_gio_no_session_bus(monkeypatch):
    """Tests give `gio` no session bus and the local VFS, never the desktop trash daemon."""
    monkeypatch.delenv('DBUS_SESSION_BUS_ADDRESS', raising=False)
    monkeypatch.setenv('GIO_USE_VFS', 'local')
