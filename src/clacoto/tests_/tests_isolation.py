"""Session isolation for pytest suites: a temporary home, a clean console environment, an end report.

The machine's real home is nobody's playground, and the console that launched the suite is not
part of the tests: every session gets a temporary `HOME` (with the XDG cache and config dirs in
it), the session-id environment variables the usage journal reads are dropped, and the run is
marked a verification probe — a test's searches never land in the human's journals. A test that
needs the real environment opts out with the `clacoto_real_env` marker.

Two ways reach it, and a suite must name it anyway:

* the suite's root conftest — `pytest_plugins = ['clacoto.tests_.tests_isolation']`, at the
  module level, unconditional — the adoption point of every suite of the ecosystem, read by the
  `isolation` line of `deploy_precheck` (`tests_isolation_adopt`): a declaration hidden inside
  `try:`/`if:` is skipped exactly on the machine where the base is not installed, and the suite
  then runs on the real home, so a branch around the line is a stop finding;
* the `pytest11` entry point — automatic when `clacoto` is pip-installed; pytest dedupes the
  two load ways by the module name, so where the entry point already loaded the plugin, the
  conftest line costs nothing — but it must stand.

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
4. the real home watched: per test by size and mtime (a change of a watched file fails the run),
   at the end of the session by content — a file that moves on its own (a live session's state)
   is reported as a note, not failed on.

The opt-out marker `clacoto_real_env`: the test runs with the machine's real environment — no
temporary home, no console drops, and the dropped project names handed back. For the few tests
that read the real env on purpose; the end-of-session report still watches the real home, so a
write into the watched settings files is reported either way.

An outer line stands over the session: a plain `pytest` re-execs itself into an OS sandbox
(`tests_sandbox`) — the real home mounted read-only for the whole run, whatever the test code
does and however pytest is launched. The in-process isolation below is the second line.

The pytest hooks live under prefixed names (`tests_isolation_configure` and friends) and are
exposed to pytest under their fixed names as module aliases — the layer's naming rules own the
function names, pytest owns the hook names.

Search: pytest isolation plugin, temporary home for tests, drop session id in tests,
drop caller project env before collection, neutral cwd for the test session,
plain pytest auto sandbox re-exec.
"""
import hashlib
import os
import tempfile
import time
from pathlib import Path

import pytest

from clacoto.config_.config_env import (  # the names come from the env registry, not copied here
    TOOL_USAGE_DSH_SHELL_ENV, TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SESSION_ENV,
    TOOL_USAGE_SYNTHETIC_ENV, config_env_injected)
from clacoto.tests_ import tests_sandbox  # the OS sandbox the plain pytest run re-execs into

# The opt-out marker: a test marked with it runs with the machine's real environment.
ISOLATION_MARKER = 'clacoto_real_env'
# The launcher marks who started the suite: integrate / precheck set it when they run pytest;
# a bare `pytest` carries nothing and reads 'manual'. Captured at configure, before the env drop.
TESTS_RUN_TRIGGER_ENV = 'CLACOTO_TESTS_TRIGGER'
TESTS_RUN_TRIGGERS = ('integrate', 'precheck', 'manual')
# How many of the slowest test ids one suite-run event carries.
TESTS_RUN_SLOWEST = 5
# Env prefixes of plugin options a console carries — dropped for every test (the console guard).
CLACOTO_CONSOLE_PLUGIN_PREFIXES = ('CLAUDE_PLUGIN_OPTION_', 'CLACOTO_PLUGIN_')

# The watched set of the real home: a test that changes one of these files fails the run.
CLACOTO_HOME_GUARD_FILES = (
    '.claude/settings.json',     # plugin enable/disable and the settings a test must not rewrite
    '.claude/settings.local.json',
    '.claude/CLAUDE.md',         # the memory file a plugin writes on session start
    '.claude.json',              # the onboarding state: plugin trust, project entries
    '.local/bin/cct',            # the machine's entry point: a repointed link is a change
)
# The same files at the end of the session: checked by content, not by size and mtime.
CLACOTO_HOME_STRICT_FILES = (
    '.claude/settings.json', '.claude/settings.local.json',
    '.claude/CLAUDE.md', '.local/bin/cct',
)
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


def tests_isolation_configure(config):
    """Drop the launching project's environment, register the opt-out marker and the notes slot.

    Search: pytest configure isolation, marker registration, drop caller project env.

    The drop happens here, before collection: a module that reads the environment at import
    must not bake the launcher's values into itself — an import-time capture cannot be
    returned to by any later fixture.

    The suite-run context (`tests.run`) is captured here too, BEFORE the drop and before any
    fixture swaps `HOME`: the launch directory, the home the process started with, the trigger
    marker and the journal path resolved from that home. The per-test temporary homes never
    touch these — the one event a real session writes lands in the home it was launched with.
    """
    config._clacoto_tests_cwd = os.getcwd()
    config._clacoto_tests_home = Path(os.environ.get('HOME') or Path.home()).expanduser()
    trigger = os.environ.get(TESTS_RUN_TRIGGER_ENV, '').strip()
    config._clacoto_tests_trigger = trigger if trigger in TESTS_RUN_TRIGGERS else 'manual'
    config._clacoto_tests_journal = _clacoto_tests_journal_target(config._clacoto_tests_home)
    _clacoto_project_env_drop()
    config.addinivalue_line(
        'markers',
        f'{ISOLATION_MARKER}: run with the machine\'s real environment — no temporary home, '
        'no console env drops')
    config._clacoto_home_notes = []


def tests_isolation_sessionstart(session):
    """The suite-run clock starts here — the same span pytest's own summary duration measures.

    Search: pytest session start suite run clock.
    """
    session.config._clacoto_tests_start = time.time()


def tests_isolation_sessionfinish(session, exitstatus):
    """The worker's notes travel to the controller through `workeroutput` (an xdist run);
    the controller records the one `tests.run` event of the session.

    Search: pytest session finish home notes, tests run journal event.
    """
    config = session.config
    if hasattr(config, 'workeroutput'):
        config.workeroutput['clacoto_home_notes'] = list(_CLACOTO_HOME_NOTES)
    else:
        config._clacoto_home_notes = list(_CLACOTO_HOME_NOTES)
    _clacoto_tests_run_emit(session, exitstatus)


@pytest.hookimpl(optionalhook=True)
def tests_isolation_testnodedown(node, error):
    """A finished worker's home notes join the controller's report.

    Search: xdist worker home notes.
    """
    output = getattr(node, 'workeroutput', {})
    node.config._clacoto_home_notes.extend(output.get('clacoto_home_notes') or ())


def tests_isolation_terminal_summary(terminalreporter):
    """The real-home report at the end of the session: a line per changed watched file.

    Search: real home report end of session.
    """
    notes = [note for note in getattr(terminalreporter.config, '_clacoto_home_notes', []) if note]
    if notes:
        terminalreporter.write_sep('-', 'the real home')
        for note in notes:
            terminalreporter.write_line(note)


def tests_isolation_cmdline_main(config):
    """The run lands in the OS sandbox unless it is already there.

    Search: plain pytest under the OS sandbox, auto re-exec into bubblewrap.

    The in-process isolation above is the second line; the OS sandbox is the first: a plain
    `pytest` carries no wrapper, so the hook re-runs the same arguments through the sandbox
    wrapper (`tests_sandbox.tests_sandbox_autorun`) before the session starts. A run that already
    carries the sandbox marker (the wrapper's own child, an xdist worker) falls through untouched.
    """
    return tests_sandbox.tests_sandbox_autorun(config)


# The hook names pytest calls — the module aliases the prefixed functions above. The private
# section below is read by them at run time, so the definitions come after the publics.
pytest_configure = tests_isolation_configure
pytest_sessionstart = tests_isolation_sessionstart
pytest_sessionfinish = tests_isolation_sessionfinish
pytest_testnodedown = tests_isolation_testnodedown
pytest_terminal_summary = tests_isolation_terminal_summary
pytest_cmdline_main = tests_isolation_cmdline_main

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
    # `Path.home()` reads the environment itself — the redirect has to carry it too.
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: Path(os.environ.get('HOME') or home)))
    return home


@pytest.fixture(autouse=True)
def _clacoto_console_env_guard(monkeypatch, request):
    """The launching console's markers are dropped: a suite run is a probe, not a person's session.

    Every session-id name `tool_usage_session_id` reads is dropped (the names come from the
    env registry — a new console name is covered without a second copy), so a test's journal records
    are not attributed to the human's session; `CLACOTO_USAGE_PROBE=1` marks the run a probe at
    the source. A test that needs a console sets the names itself — a fixture only drops what
    the console happened to carry. The plugin options the console carries (`CLAUDE_PLUGIN_OPTION_*`
    from the plugin's userConfig, the legacy `CLACOTO_PLUGIN_*` names) are dropped too: they pick
    the interpreter and the gates' reach, and a test of that choice must see only what it set.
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
def _clacoto_real_home_untouched():
    """The session report: the real home watched by content — every move is a line at the end."""
    before = tests_isolation_home_state(_REAL_HOME, deep=True)
    yield _REAL_HOME
    moved = tests_isolation_home_diff(before, tests_isolation_home_state(_REAL_HOME, deep=True))
    if moved:
        _clacoto_home_note(_REAL_HOME, moved)


# ── the suite-run event (`tests.run`) ──
# One event per real pytest session, written by the controller at session finish from the
# context captured at configure. A child run launched under a temporary HOME (the plugin's own
# self-tests, a nested pytest) is synthetic and writes nothing — its captured home is a temp
# tree, so the event is skipped before any write. The journal path is the one resolved from the
# launch home BEFORE the per-test fixtures swap HOME, so a real session's event lands in the
# real home cache and a temp-home child's would land in its own temp tree (it is skipped anyway).

def _clacoto_tests_journal_target(home) -> Path:
    """The live journal segment for the launch home: the env overrides, else the default layout.

    Search: tests run journal path, suite run journal target from home.

    Resolved here, at configure, rather than by the core journal resolver: that resolver reads
    the live environment at call time, but the project-env drop (right after this capture)
    removes `CLACOTO_JOURNAL_FILE`/`CLACOTO_JOURNAL_DIR`, and the per-test fixtures swap `HOME`.
    The launch home and its overrides are gone by session finish, so the target is fixed now.
    """
    from clacoto.clacoto.clacoto_journal import (CLACOTO_JOURNAL_DIR_ENV,  # noqa: PLC0415
                                                 CLACOTO_JOURNAL_FILE_ENV)
    override = os.environ.get(CLACOTO_JOURNAL_FILE_ENV)
    if override:
        return Path(override)
    folder = os.environ.get(CLACOTO_JOURNAL_DIR_ENV)
    base = Path(folder) if folder else Path(home) / '.cache' / 'clacoto' / 'journal'
    return base / 'events.jsonl'


def _clacoto_tests_synthetic_home(home) -> bool:
    """Whether the launch home is a temporary test tree — a child run, not a person's suite.

    Search: tests run synthetic home, child pytest temp home skip.

    Inside the OS sandbox (the `bwrap` marker) the session's own home is a fresh temp tree by
    design, so the tempdir clause would silence every sandboxed run: there only a `pytest-of-`
    fixture home marks a child run. Outside the sandbox the answer is the plain one.
    """
    parts = Path(home).parts
    if any(one.startswith('pytest-of-') for one in parts):
        return True
    if os.environ.get(tests_sandbox.TESTS_SANDBOX_MARKER_ENV) == tests_sandbox.TESTS_SANDBOX_MARKER_BWRAP:
        return False
    tmp = tempfile.gettempdir()
    return str(home) == tmp or str(home).startswith(tmp + os.sep)


def _clacoto_tests_main_root(cwd) -> Path:
    """The git MAIN checkout of the launch directory — the stats resolver's subject for the run.

    Search: tests run repo main root, suite run worktree to main repo.
    """
    from clacoto.config_.config_root import config_root_git, config_root_main_root  # noqa: PLC0415
    top = config_root_git(cwd, 'rev-parse', '--show-toplevel')
    base = Path(top) if top else Path(cwd)
    try:
        return config_root_main_root(base)
    except Exception:                    # noqa: BLE001 — a repo fact must not break the report
        return base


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


def _clacoto_tests_slowest(stats) -> list:
    """The slowest test ids with their total duration (setup+call+teardown), newest report wins.

    Search: tests run slowest tests, pytest per nodeid duration.
    """
    durs: dict = {}
    for reports in stats.values():
        for rep in reports:
            if getattr(rep, 'when', None) not in ('setup', 'call', 'teardown'):
                continue
            nodeid = getattr(rep, 'nodeid', '')
            if nodeid:
                durs[nodeid] = durs.get(nodeid, 0.0) + float(getattr(rep, 'duration', 0) or 0)
    top = sorted(durs.items(), key=lambda kv: kv[1], reverse=True)[:TESTS_RUN_SLOWEST]
    return [{'id': nid, 'sec': round(sec, 3)} for nid, sec in top if sec > 0]


def _clacoto_tests_run_payload(session, exitstatus):
    """The session's machine facts: counts, seconds, workers, trigger, the slowest ids; None when
    nothing ran (a collection-only or empty session is not a suite run).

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
    cwd = getattr(config, '_clacoto_tests_cwd', '') or str(config.rootpath)
    main = _clacoto_tests_main_root(cwd)
    start = getattr(config, '_clacoto_tests_start', 0)
    return {
        'repo': main.name if main else Path(cwd).name,
        'suite': _clacoto_tests_suite_kind(config),
        'collected': collected, 'passed': passed, 'failed': failed,
        'skipped': skipped, 'errors': errors,
        'seconds': round(time.time() - start, 2) if start else 0.0,
        'workers': _clacoto_tests_workers(config),
        'exitstatus': int(exitstatus),
        'trigger': getattr(config, '_clacoto_tests_trigger', 'manual'),
        'slowest': _clacoto_tests_slowest(stats),
    }


def _clacoto_tests_run_emit(session, exitstatus) -> None:
    """Write the one `tests.run` event of a real session; failure-soft, never breaks the suite.

    Search: emit tests run event, pytest session journal write.

    The controller emits (an xdist worker has `workerinput` and stays silent — the controller's
    terminal reporter holds the aggregated counts). A child run under a temporary HOME is skipped.
    The event is attributed to the repo's MAIN checkout: a suite run is the repo's health fact,
    and the stats resolver counts a linked worktree under its project — so the envelope cwd is the
    main root, the same subject the report buckets by, never the executing worktree or a temp dir.
    """
    config = session.config
    if hasattr(config, 'workerinput'):
        return
    home = getattr(config, '_clacoto_tests_home', None)
    journal = getattr(config, '_clacoto_tests_journal', None)
    if home is None or journal is None or _clacoto_tests_synthetic_home(home):
        return
    if os.environ.get('TOOL_USAGE_OFF') == '1':
        return
    try:
        payload = _clacoto_tests_run_payload(session, exitstatus)
        if payload is None:
            return
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append  # noqa: PLC0415
        cwd = getattr(config, '_clacoto_tests_cwd', '') or os.getcwd()
        main = _clacoto_tests_main_root(cwd)
        before = os.getcwd()
        try:
            if main.is_dir():
                os.chdir(main)
            clacoto_journal_append('tests.run', payload, project=payload['repo'], path=str(journal))
        finally:
            os.chdir(before)
    except Exception:                    # noqa: BLE001 — the journal must not break the suite report
        pass
