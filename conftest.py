"""
Paths for our tests: the repository must run clean `python -m pytest` from the root.

No `PYTHONPATH` and no wrappers: `clacoto_path` lays out `hooks/`, `scripts/`, and `tools/<topic>/`,
so collection sees the tests, and the tests themselves see the layer modules under ordinary
names (`tool_.tool_find`). Running from another directory works too: the anchor is this
file, not the current directory.

Session isolation AND the suite's memory discipline live in the shared plugin
`clacoto_tools.tests_.tests_isolation` — loaded below through `pytest_plugins`, which is the way any
suite adopts it: by naming it. Installing the layer switches nothing on (the tools distribution
ships no `pytest11` entry point), so this line is load-bearing — remove it and the suite runs
against the real home, which is what `tests_isolation_adopt` stops a deploy for.
The plugin carries the temporary home, the clean console environment, the end-of-session report,
the ecosystem-wide per-test cache reset + malloc trim, and the per-worker memory watch (each
worker's peak RSS and the top RSS-growth tests, in the terminal summary and a `tests.memory`
journal line the stats report reads).

What this conftest keeps is the suite's own collection-time discipline:

* heavy optional stacks (the bge-m3 encoder, qdrant, pydantic_ai, cv2, playwright) are
  imported by test files at run time, not at collection — every xdist worker collects
  everything, so a collection-time import lands in all workers at once;
* the real semantic encoder never loads in tests: the isolation plugin's temporary home
  has no model cache, and the test that exercises the encoder slot requests the
  `no_real_semantic_model` fixture beside the semantic tests (`tool_find_semantic_test.py`)
  — a raiser in the slot. The guard stays out of this conftest on purpose: a conftest
  import of `tool_find_semantic`, even lazy, pulls its whole dependency chain into every
  test's closure and forces a full run for any change along it (`code_deps_tests`);
* with xdist, a run that names no dist puts whole files on one worker (`--dist loadfile`)
  so a heavy import is paid by the worker that owns the file, not by all of them — the
  fallback; a FULL run names `--dist worksteal` of its own (the layer default and the
  budget plan) and hands files over to workers as they free up.
"""
import os
import sys
from pathlib import Path

# OpenCV must not wake the GPU in tests: on a machine with an NVIDIA driver the first
# ORB/matchTemplate call initialises OpenCL and loads libcuda + libnvidia-opencl — ~100 MB
# RSS kept for the whole worker. The test frames are small synthetic CPU images; the
# results are identical with OpenCL off (measured: same keypoints and matches).
os.environ.setdefault('OPENCV_OPENCL_RUNTIME', 'disabled')

# Pydantic discovers plugins by entry point the first time a BaseModel class is built, and
# the installed `logfire` plugin pulls logfire (~47 MB RSS) and requests (~21 MB) into every
# worker at collection — although no code here uses logfire. The plugin only adds observability
# hooks, never changes validation results, so tests run identically with plugins off. This is
# a test-environment setting (like the OpenCV one above); production keeps its plugins.
os.environ.setdefault('PYDANTIC_DISABLE_PLUGINS', '1')

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_SRC = str(Path(_HERE) / 'src')
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
for _floor in (str(Path(_HERE) / 'scripts'), str(Path(_HERE) / 'hooks')):
    if _floor not in sys.path:
        sys.path.insert(0, _floor)
# The monorepo's workspace member goes in front too: the suite tests the checkout's own
# tools, not a copy the interpreter happens to carry from an earlier install.
_TOOLS = str(Path(_HERE) / 'clacoto-tools')
if os.path.isdir(_TOOLS) and _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
# The tools bootstrap may be installed while this checkout owns the base floors and core.
os.environ.setdefault('CLACOTO_PATH_ROOT', _HERE)

import clacoto_tools.path  # noqa: E402,F401 — the tools bootstrap; the base root is explicit

try:
    from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_install
    clacoto_alias_path_install()
except Exception:                        # a tools-only checkout has no core alias rows
    pass

# The shared session-isolation plugin: the temporary home, the console environment drops, the
# real-home report, the per-test memory discipline and the per-worker memory watch live there
# (one place, also usable by other suites).
pytest_plugins = ['clacoto_tools.tests_.tests_isolation', 'clacoto_settings_source_plugin']


def pytest_sessionstart(session):
    """Keep the base checkout root visible after the isolation plugin drops the launcher env."""
    os.environ.setdefault('CLACOTO_PATH_ROOT', _HERE)
    _declare_static_catalog_roots()


def pytest_configure(config):
    """One file per xdist worker: a heavy import is paid by the worker that owns the file."""
    # Whole files to one worker: a heavy run-time import (cv2, qdrant, pydantic_ai) is
    # paid by the worker that owns the file, not spread over all of them — the fallback for
    # runs that name no dist. An explicit --dist on the command line keeps its say (a FULL
    # run names `--dist worksteal`: the layer default and the budget plan).
    if getattr(config.option, 'numprocesses', None) and config.getoption('dist', 'load') == 'load':
        config.option.dist = 'loadfile'


def _declare_static_catalog_roots():
    """Declare the checkout's tool roots static once per worker: the catalog memo then answers
    a repeat `tool_catalog` by `stat` marks instead of a fresh AST walk of the whole tree.

    Search: static catalog roots in tests, declare checkout and collection roots for the memo

    The seam declares the layer root (and the launch cwd); the installed collections' roots
    (the `clacoto-tools` member tree) are separate roots the search scans on its own, so they
    need the same declaration — without it every `tool_find_roots` call rebuilt their
    inventories. A declaration is a permission, not a promise of freshness: `_cache_fresh`
    re-checks the tree's stamps on every hit and rebuilds on the first doubt, and the
    per-test reset keeps entries outside the run's basetemp. Failure-soft: the memo is speed,
    never law.
    """
    try:
        from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog_static_add
        from clacoto.tool_.tool_collections import tool_collections
    except Exception:                        # noqa: BLE001 — a tools-only checkout has no catalog
        return
    roots = {Path(TOOL_CATALOG_ROOT).resolve()}
    try:
        for row in tool_collections():
            if row.get('root'):
                roots.add(Path(row['root']).resolve())
    except Exception:                        # noqa: BLE001 — a broken discovery adds no root
        pass
    for root in roots:
        if root.is_dir():
            tool_catalog_static_add(root)
