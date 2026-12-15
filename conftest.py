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
  regression is visible in the run output, not only under a cap.
"""
import ctypes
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


def pytest_sessionfinish(session, exitstatus):
    peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    config = session.config
    if hasattr(config, 'workeroutput'):          # an xdist worker: the controller collects
        config.workeroutput['clacoto_mem_peak_kb'] = peak_kb
    else:
        config._clacoto_mem_peaks['main'] = peak_kb


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    # optionalhook: the hook spec exists only while xdist is loaded (`-p no:xdist` runs too)
    peak_kb = getattr(node, 'workeroutput', {}).get('clacoto_mem_peak_kb')
    if peak_kb:
        node.config._clacoto_mem_peaks[node.gateway.id] = peak_kb


def pytest_terminal_summary(terminalreporter):
    peaks = getattr(terminalreporter.config, '_clacoto_mem_peaks', {})
    if not peaks:
        return
    total_mb = sum(peaks.values()) / 1024
    lines = [f'peak RSS: {name} {kb / 1024:.0f} MB' for name, kb in sorted(peaks.items())]
    lines.append(f'peak RSS total: {total_mb:.0f} MB')
    terminalreporter.write_sep('-', 'memory')
    for line in lines:
        terminalreporter.write_line(line)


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
