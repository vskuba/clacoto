"""
Paths for our tests: the repository must run clean `python -m pytest` from the root.

No `PYTHONPATH` and no wrappers: `clacoto_path` lays out `hooks/`, `scripts/`, and `tools/<topic>/`,
so collection sees the tests, and the tests themselves see the layer modules under ordinary
names (`tool_.tool_find`). Running from another directory works too: the anchor is this
file, not the current directory.
"""
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import clacoto_path  # noqa: E402,F401  — lays out the layers itself on import