"""
Paths for our tests: the repository must run clean `python -m pytest` from the root.

No `PYTHONPATH` and no wrappers: `clacoto_path` lays out `hooks/`, `scripts/`, and `tools/<topic>/`,
so collection sees the tests, and the tests themselves see the layer modules under ordinary
names (`tool_.tool_find`). Running from another directory works too: the anchor is this
file, not the current directory.

Memory discipline for the suite (the full run must fit a small container):

* heavy optional stacks (the bge-m3 encoder, qdrant, pydantic_ai, cv2, playwright) are
  imported by test files at run time, not at collection — every xdist worker collects
  everything, so a collection-time import lands in all workers at once;
* the real semantic encoder is forbidden in tests: a session guard replaces it with a
  raiser, and the per-test reset fails a test that warmed the real model anyway;
* process-lifetime caches keyed by paths (`tool_find._ROOTS_SCAN`, the semantic indexes,
  the project scan) are cleared after every test — a `tmp_path` root must not accumulate;
* with xdist, whole files go to one worker (`--dist loadfile`) so a heavy import is paid
  by the worker that owns the file, not by all of them;
* every worker reports its peak RSS at the end (`pytest_terminal_summary`) — a memory
  regression is visible in the run output, not only under a cap;
* the machine's real home is nobody's playground: every test runs under a temporary `HOME`, and
  a write into the real `~/.claude` settings fails the run — a file that moves on its own (the
  running tool's state) is reported as a note at the end of the session (the fixtures below);
* the launching console's markers (`DSH_SHELL`, `DSH_SESSION_ID`, `CLAUDE_CODE_SESSION_ID`,
  `TOOL_USAGE_SYNTHETIC`) are cleared for every test: a suite started from a DSH card shell
  must not mark every test journal record synthetic; a test that needs a console sets it itself.
"""
import ctypes
import hashlib
import os
import resource
import sys
from pathlib import Path

# OpenCV must not wake the GPU in tests: on a machine with an NVIDIA driver the first
# ORB/matchTemplate call initialises OpenCL and loads libcuda + libnvidia-opencl — ~100 MB
# RSS kept for the whole worker. The test frames are small synthetic CPU images; the
# results are identical with OpenCL off (measured: same keypoints and matches).
os.environ.setdefault('OPENCV_OPENCL_RUNTIME', 'disabled')

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import clacoto_path  # noqa: E402,F401  — lays out the layers itself on import

import pytest  # noqa: E402

# Process-lifetime caches keyed by paths or names: a test's tmp_path root must not live
# past the test. Only modules already imported are touched — the reset never imports.
_CLACOTO_TEST_DICT_CACHES = (
    ('clacoto.tool_.tool_find', '_ROOTS_SCAN'),
    ('clacoto.tool_.tool_find_semantic', '_SEMANTIC_INDEXES'),
    ('clacoto.browser.scenario.browser_scenario_store', '_CACHE'),
    ('clacoto.tool_.recipe.tool_recipe_live', '_LIVE_FILE_NAMES'),
)
_CLACOTO_TEST_LRU_CACHES = (
    ('clacoto.tool_.tool_find', ('_stem', '_synonym_groups', '_ru_en_map', '_bin_runner_cached')),
    ('clacoto.tool_.tool_find_affinity', ('_imports', '_wraps')),
    ('clacoto.project.project_tools', ('_project_tools_scan',)),
)


def clacoto_test_cache_reset() -> list:
    """Clear the known process-lifetime caches of already-imported layer modules.

    Returns the names cleared (`module.attr`) — the regression test asserts on them.
    A module not yet imported is skipped: the reset must not drag code into the process.
    """
    cleared = []
    for name, attr in _CLACOTO_TEST_DICT_CACHES:
        module = sys.modules.get(name)
        cache = getattr(module, attr, None)
        if isinstance(cache, dict) and cache:
            cache.clear()
            cleared.append(f'{name}.{attr}')
    for name, attrs in _CLACOTO_TEST_LRU_CACHES:
        module = sys.modules.get(name)
        if module is None:
            continue
        for attr in attrs:
            fn = getattr(module, attr, None)
            clear = getattr(fn, 'cache_clear', None)
            if clear is not None:
                clear()
                cleared.append(f'{name}.{attr}')
    return cleared


def pytest_configure(config):
    # Whole files to one worker: a heavy run-time import (cv2, qdrant, pydantic_ai) is
    # paid by the worker that owns the file, not spread over all of them. An explicit
    # --dist on the command line keeps its say.
    if getattr(config.option, 'numprocesses', None) and config.getoption('dist', 'load') == 'load':
        config.option.dist = 'loadfile'
    config._clacoto_mem_peaks = {}
    config._clacoto_home_notes = []


def pytest_sessionfinish(session, exitstatus):
    peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    config = session.config
    if hasattr(config, 'workeroutput'):          # an xdist worker: the controller collects
        config.workeroutput['clacoto_mem_peak_kb'] = peak_kb
        config.workeroutput['clacoto_home_notes'] = list(_CLACOTO_HOME_NOTES)
    else:
        config._clacoto_mem_peaks['main'] = peak_kb
        config._clacoto_home_notes = list(_CLACOTO_HOME_NOTES)


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    # optionalhook: the hook spec exists only while xdist is loaded (`-p no:xdist` runs too)
    output = getattr(node, 'workeroutput', {})
    peak_kb = output.get('clacoto_mem_peak_kb')
    if peak_kb:
        node.config._clacoto_mem_peaks[node.gateway.id] = peak_kb
    node.config._clacoto_home_notes.extend(output.get('clacoto_home_notes') or ())


def pytest_terminal_summary(terminalreporter):
    peaks = getattr(terminalreporter.config, '_clacoto_mem_peaks', {})
    if peaks:
        total_mb = sum(peaks.values()) / 1024
        lines = [f'peak RSS: {name} {kb / 1024:.0f} MB' for name, kb in sorted(peaks.items())]
        lines.append(f'peak RSS total: {total_mb:.0f} MB')
        terminalreporter.write_sep('-', 'memory')
        for line in lines:
            terminalreporter.write_line(line)
    notes = getattr(terminalreporter.config, '_clacoto_home_notes', [])
    if notes:
        terminalreporter.write_sep('-', 'the real home')
        for note in notes:
            terminalreporter.write_line(note)


# ————— the real home is not a test playground —————
#
# A test that writes into the machine's real `~/.claude` leaves a mark nobody looks for: the
# suite stays green, and the person's settings are gone by the time they notice (one incident:
# `~/.claude/settings.json` was overwritten with a 45-byte minimal dict). Two guards, both
# cheap — every test runs under a temporary `HOME` (a redirect, not a hope), and the real files
# are watched: per test by size and mtime, at the end of the session by content.
# The watched set is not only settings: `~/.local/bin/cct` is the machine's entry point, and one
# test run inside a worktree was enough to repoint it at a checkout that no longer exists.

# The files of the real home a test must not change; one that is not there is watched as missing.
# `~/.local/bin/cct` is watched as a link: the incident this guard remembers is not a rewrite of a
# settings file but the machine's `cct` quietly repointed into a session worktree.
CLACOTO_HOME_GUARD_FILES = ('.claude/settings.json', '.claude/settings.local.json',
                            '.claude/CLAUDE.md', '.claude.json', '.local/bin/cct')

# The files a test's write fails the run on — the person's own settings, notes and entry point.
CLACOTO_HOME_STRICT_FILES = ('.claude/settings.json', '.claude/settings.local.json', '.claude/CLAUDE.md',
                             '.local/bin/cct')

# The files that move on their own: `.claude.json` is the running tool's state (the project list,
# the session counters), rewritten while the suite runs. A change there is reported as a note at
# the end of the session, not failed on — otherwise every run with a live session open would be
# red for something no test did.
CLACOTO_HOME_NOTE_FILES = ('.claude.json',)

# Taken at import time — before a single fixture had the chance to patch the environment.
_REAL_HOME = Path(os.environ.get('HOME') or Path.home()).expanduser()

# What the end of the session reports without failing the run.
_CLACOTO_HOME_NOTES = []


def clacoto_home_state(home, deep=False):
    """The state of the watched files of one home: size and mtime — with `deep`, the content too.

    A file that is not there is `None`: a test that creates one in the real home changes it too.
    """
    state = {}
    for rel in CLACOTO_HOME_GUARD_FILES:
        path = Path(home) / rel
        try:
            if path.is_symlink():
                # A link is watched by where it points: a repoint is exactly the change that
                # hurts, and it leaves no trace in the target's size or mtime.
                state[rel] = ('link', os.readlink(path))
                continue
            stat = path.stat()
        except OSError:
            state[rel] = None
            continue
        entry = [stat.st_size, stat.st_mtime_ns]
        if deep:
            try:
                entry.append(hashlib.sha256(path.read_bytes()).hexdigest())
            except OSError:
                entry.append('')
        state[rel] = tuple(entry)
    return state


def clacoto_home_diff(before, after, files=CLACOTO_HOME_GUARD_FILES):
    """What moved between two states — one line per file, empty when the home stood still."""
    return [f'{rel}: {before.get(rel)} -> {after.get(rel)}'
            for rel in files if before.get(rel) != after.get(rel)]


def clacoto_home_check(home, before, files=CLACOTO_HOME_STRICT_FILES, deep=False):
    """The tripwire's promise in one call: the watched files are as they were, or the run fails.

    `deep` must match the state that was taken — a shallow state and a deep one never agree.
    Returns the lines of the change — empty when the home stood still.
    """
    lines = clacoto_home_diff(before, clacoto_home_state(home, deep=deep), files)
    assert not lines, _clacoto_home_complaint(home, lines)
    return lines


def _clacoto_home_complaint(home, lines):
    return (f'the test run changed the real home {home} — point the writes at a temporary home; '
            f'changed: {"; ".join(lines)}')


def _clacoto_home_note(home, lines):
    """A change no test caused is reported at the end of the session, not failed on."""
    if lines:
        _CLACOTO_HOME_NOTES.append(f'the real home {home} moved during the run (a live session, '
                                   f'not a test): {"; ".join(lines)}')


@pytest.fixture(autouse=True)
def _clacoto_tmp_home(tmp_path_factory, monkeypatch):
    """Every test gets its own home: `HOME`, `Path.home()` and `expanduser('~')` point at it.

    The directory holds an empty `.claude/`, so a test that writes a settings file needs no
    `mkdir` and still writes somewhere of its own. A test that needs another home sets it itself
    (`monkeypatch.setenv('HOME', ...)`) — the redirect is a default, not a cage; a subprocess
    started from the test inherits it through the environment.

    The home also carries a git identity in `~/.gitconfig`: a test that commits in a scratch
    repository does not depend on the machine's config, and one that sets an identity of its own
    in the repository still wins — a repository config sits above the global one.
    """
    home = tmp_path_factory.mktemp('clacoto-home')
    (home / '.claude').mkdir(exist_ok=True)
    (home / '.gitconfig').write_text('[user]\n\tname = Clacoto Test\n\temail = test@clacoto.local\n',
                                     encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    # `Path.home()` follows the environment, so a test that sets a home of its own is answered
    # the same way by all three; the fixture's home is the fallback when HOME is cleared.
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: Path(os.environ.get('HOME') or home)))
    return home


@pytest.fixture(autouse=True)
def _clacoto_console_env_guard(monkeypatch):
    """The console that launched the suite must not leak into the journal tests.

    A suite started from a DSH card shell carries `DSH_SHELL` / `DSH_SESSION_ID`; the journal
    writer would mark every test record synthetic (`tool_usage_log`). The console markers and
    the probe flag are cleared for every test; a test that needs a console or a probe scope
    sets it itself (`monkeypatch.setenv`) — the guard is a default, not a cage.
    """
    for name in ('DSH_SHELL', 'DSH_SESSION_ID', 'CLAUDE_CODE_SESSION_ID', 'TOOL_USAGE_SYNTHETIC',
                 'CLACOTO_USAGE_PROBE'):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _clacoto_real_home_tripwire():
    """A test that touches the real `~/.claude` settings fails here — three stats before, three after.

    The redirect above keeps a test from landing there by accident; this one catches the test
    that hardcoded the machine's home anyway. No reading and no hashing: the suite's memory and
    time do not grow.
    """
    before = clacoto_home_state(_REAL_HOME)
    yield _REAL_HOME
    clacoto_home_check(_REAL_HOME, before, CLACOTO_HOME_STRICT_FILES)


@pytest.fixture(autouse=True, scope='session')
def _clacoto_real_home_untouched():
    """The end of the session: the real `~/.claude` files are as they were, byte for byte.

    The per-test tripwire sees size and mtime; this one reads the content as well — a rewrite
    that kept both (a same-second write, a copy back) is still a change. A file of the note set
    is reported instead of failed on: it moves on its own while the suite runs.
    """
    before = clacoto_home_state(_REAL_HOME, deep=True)
    yield _REAL_HOME
    clacoto_home_check(_REAL_HOME, before, CLACOTO_HOME_STRICT_FILES, deep=True)
    _clacoto_home_note(_REAL_HOME, clacoto_home_diff(
        before, clacoto_home_state(_REAL_HOME, deep=True), CLACOTO_HOME_NOTE_FILES))


# ————— private machinery —————


_LIBC = None


def _clacoto_malloc_trim() -> None:
    """Return freed heap to the OS: a transient spike (an image, a live inventory scan)
    must not raise the worker's RSS floor for the rest of the run. Linux glibc only;
    anywhere else the call is silently absent.
    """
    global _LIBC
    try:
        if _LIBC is None:
            _LIBC = ctypes.CDLL('libc.so.6')
        _LIBC.malloc_trim(0)
    except (OSError, AttributeError):
        pass


@pytest.fixture(autouse=True)
def _clacoto_test_memory_guard():
    """After every test: drop the path-keyed caches; fail a test that warmed the real model.

    The semantic encoder is replaced for the whole session (see the fixture below); a test
    that restores the real one and loads bge-m3 (~1 GB RSS) is failed here by the
    `model_tag` marker the real encoder carries, and the encoder is dropped so the next
    test does not inherit the weight.
    """
    yield
    sem = sys.modules.get('clacoto.tool_.tool_find_semantic')
    encoder = getattr(sem, '_SEMANTIC_ENCODER', None)
    if sem is not None and getattr(encoder, 'model_tag', None):
        sem._SEMANTIC_ENCODER = None
        sem._SEMANTIC_INDEXES.clear()
        pytest.fail('the real bge-m3 encoder was loaded in a test (~1 GB RSS); '
                    'pass a fake encoder or stub tool_find_semantic_hits')
    clacoto_test_cache_reset()
    _clacoto_malloc_trim()


@pytest.fixture(autouse=True, scope='session')
def _clacoto_no_real_semantic_model():
    """The real bge-m3 encoder never loads in tests: the top-up is exercised with fakes.

    `tool_find_semantic_hits` swallows encoder errors by design (the lexical search must
    survive a broken top-up), so an accidental call returns no hits instead of eating a
    gigabyte; a test that asserts semantic output must provide its own fake encoder.
    """
    import clacoto.tool_.tool_find_semantic as sem

    def _forbidden(texts):
        raise AssertionError('the real bge-m3 encoder must not load in tests; '
                             'pass a fake encoder or stub tool_find_semantic_hits')

    saved = sem._SEMANTIC_ENCODER
    sem._SEMANTIC_ENCODER = _forbidden
    yield
    sem._SEMANTIC_ENCODER = saved
