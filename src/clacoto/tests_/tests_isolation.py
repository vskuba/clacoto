"""Session isolation for pytest suites: a temporary home, a clean console environment, an end report.

The machine's real home is nobody's playground, and the console that launched the suite is not
part of the tests: every session gets a temporary `HOME` (with the XDG cache and config dirs in
it), the session-id environment variables the usage journal reads are dropped, and the run is
marked a verification probe — a test's searches never land in the human's journals. A test that
needs the real environment opts out with the `clacoto_real_env` marker.

Two ways to load it:

* the suite's conftest: `pytest_plugins = ["clacoto.tests_.tests_isolation"]`;
* the `pytest11` entry point — automatic when `clacoto` is pip-installed.

What every session gets by default:

1. a temporary `HOME` per test (`.claude/` seeded, a git identity in `.gitconfig`), plus
   `XDG_CACHE_HOME` and `XDG_CONFIG_HOME` inside it — a write lands in the temporary home, not
   in the real `~`; a test that sets a home of its own keeps working (the redirect follows the
   environment);
2. the console environment dropped: every session-id name `tool_usage_session_id` reads (the
   names come from `TOOL_USAGE_SESSION_ENV` — no second copy), the synthetic marker and the DSH
   shell marker, and `CLACOTO_USAGE_PROBE=1` set (`TOOL_USAGE_PROBE_ENV`) — the run is a probe,
   the journals record it probe+synthetic and the decisions report drops it;
3. the real home watched: per test by size and mtime (a change of a watched file fails the run),
   at the end of the session by content — a file that moves on its own (a live session's state)
   is reported as a note, not failed on.

The opt-out marker `clacoto_real_env`: the test runs with the machine's real environment — no
temporary home, no console drops. For the few tests that read the real env on purpose; the
end-of-session report still watches the real home, so a write into the watched settings files
is reported either way.

The pytest hooks live under prefixed names (`tests_isolation_configure` and friends) and are
exposed to pytest under their fixed names as module aliases — the layer's naming rules own the
function names, pytest owns the hook names.

Search: pytest isolation plugin, temporary home for tests, drop session id in tests.
"""
import hashlib
import os
from pathlib import Path

import pytest

from clacoto.config_.config_env import (  # the names come from the env registry, not copied here
    TOOL_USAGE_DSH_SHELL_ENV, TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SESSION_ENV,
    TOOL_USAGE_SYNTHETIC_ENV)

# The opt-out marker: a test marked with it runs with the machine's real environment.
ISOLATION_MARKER = 'clacoto_real_env'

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
    """Register the opt-out marker and the notes slot of the session report.

    Search: pytest configure isolation, marker registration.
    """
    config.addinivalue_line(
        'markers',
        f'{ISOLATION_MARKER}: run with the machine\'s real environment — no temporary home, '
        'no console env drops')
    config._clacoto_home_notes = []


def tests_isolation_sessionfinish(session, exitstatus):
    """The worker's notes travel to the controller through `workeroutput` (an xdist run).

    Search: pytest session finish home notes.
    """
    config = session.config
    if hasattr(config, 'workeroutput'):
        config.workeroutput['clacoto_home_notes'] = list(_CLACOTO_HOME_NOTES)
    else:
        config._clacoto_home_notes = list(_CLACOTO_HOME_NOTES)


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


# The hook names pytest calls — the module aliases the prefixed functions above. The private
# section below is read by them at run time, so the definitions come after the publics.
pytest_configure = tests_isolation_configure
pytest_sessionfinish = tests_isolation_sessionfinish
pytest_testnodedown = tests_isolation_testnodedown
pytest_terminal_summary = tests_isolation_terminal_summary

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


# Env prefixes of plugin options a console carries — dropped for every test (the console guard).
CLACOTO_CONSOLE_PLUGIN_PREFIXES = ('CLAUDE_PLUGIN_OPTION_', 'CLACOTO_PLUGIN_')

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
