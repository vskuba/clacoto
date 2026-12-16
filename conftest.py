"""
Paths for our tests: the repository must run clean `python -m pytest` from the root.

No `PYTHONPATH` and no wrappers: `clacoto_path` lays out `hooks/`, `scripts/`, and `tools/<topic>/`,
so collection sees the tests, and the tests themselves see the layer modules under ordinary
names (`tool_.tool_find`). Running from another directory works too: the anchor is this
file, not the current directory.

Session isolation (the temporary home, the clean console environment, the end-of-session report)
is the shared plugin `clacoto.tests_.tests_isolation` — loaded below through `pytest_plugins`;
the same module is also a `pytest11` entry point, so a project that pip-installs the layer gets
it without a conftest line. What this conftest keeps is the suite's own memory discipline.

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
  regression is visible in the run output, not only under a cap.
"""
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

# The shared session-isolation plugin: the temporary home, the console environment drops and
# the real-home report live there (one place, also usable by other suites).
pytest_plugins = ['clacoto.tests_.tests_isolation']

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
    """One file per xdist worker: a heavy import is paid by the worker that owns the file."""
    # Whole files to one worker: a heavy run-time import (cv2, qdrant, pydantic_ai) is
    # paid by the worker that owns the file, not spread over all of them. An explicit
    # --dist on the command line keeps its say.
    if getattr(config.option, 'numprocesses', None) and config.getoption('dist', 'load') == 'load':
        config.option.dist = 'loadfile'
    config._clacoto_mem_peaks = {}


def pytest_sessionfinish(session, exitstatus):
    """Record the worker's peak RSS; under xdist it travels to the controller via workeroutput."""
    config = session.config
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if hasattr(config, 'workeroutput'):
        config.workeroutput['clacoto_mem_peak_kb'] = peak
    else:
        config._clacoto_mem_peaks['main'] = peak


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    """A finished worker's peak RSS joins the controller's summary."""
    output = getattr(node, 'workeroutput', {})
    peak = output.get('clacoto_mem_peak_kb')
    if peak:
        node.config._clacoto_mem_peaks[node.gateway.id] = peak


def pytest_terminal_summary(terminalreporter):
    """The memory report at the end of the session: peak RSS per worker, biggest first."""
    peaks = getattr(terminalreporter.config, '_clacoto_mem_peaks', {})
    if peaks:
        terminalreporter.write_sep('-', 'memory')
        for nodeid, peak in sorted(peaks.items(), key=lambda item: -item[1]):
            terminalreporter.write_line(f'{peak / 1024:8.1f} MiB  {nodeid}')


_LIBC = None  # the trim handle, resolved once: a teardown must not spawn a subprocess (a test
              # may stand `Popen` in for the code under test), so no `find_library` here.


def _clacoto_malloc_trim():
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
def _clacoto_test_memory_guard(request):
    """The per-test memory guard: the caches a test filled do not survive into the next test.

    A cache keyed by a path is a leak when the path is a `tmp_path` that is gone: the next test
    that scans the same shape gets the dead root's entries. The reset runs after the test — a
    test that asserts on a cache reads it before the reset. The worker's peak RSS is reported at
    the end of the session, so a test that keeps growing is visible in the run output.
    """
    yield request.node.nodeid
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
