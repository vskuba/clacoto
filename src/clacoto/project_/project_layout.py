"""
The project layout: the names of the `.clacoto/` folders come from one config, not from a dozen lines.

One `.clacoto/` folder of a project is arranged the same in all projects, and the layout is set
once — `layout.json`, shipped next to this reader in `clacoto/project_/`:

    {"dir": ".clacoto", "core": "core", "tools": "tools", "report": "report"}

    dir     — the project folder where everything belonging to the layer lives;
    core    — the submodule of the layer (`<dir>/<core>/`);
    tools   — the tools of the project (`<dir>/<tools>/<topic>_/`);
    report  — the artifacts of the layer, not in git (`<dir>/<report>/`).

There is no entry point in the project: `cct` puts the plugin on PATH and finds the project itself
by `core`. The old entry (`<dir>/bin/cct`) is only a sign of the migration, `project_.project_tools migrate` removes it.
`project_.project_tools migrate`.

The file is read by everyone who needs these names (`project_.project_` and through it the whole layer).
It is read once per process, with a cache; there is no file, the file is broken, or the values do
not qualify — the default values are taken silently: the layout is a setting, not a condition of life.

⚠ The module loads early (next to `clacoto_path`), so only stdlib lives here:
`json`/`os`, no `pathlib` at the start.
"""
import json
import os
import re

# The default values: they are also the reference the values from the file must match.
PROJECT_LAYOUT_DEFAULTS = {'dir': '.clacoto', 'core': 'core', 'tools': 'tools',
                           'report': 'report'}

# The config file ships next to this reader: `layout.json` in the same package directory
# (`src/clacoto/project_/` in the checkout, `clacoto/project_/` in an installed wheel), so the
# path is just this module's own directory — no climb to the layer root, it works installed too.
PROJECT_LAYOUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'layout.json')

# A folder name is one path segment: a letter/digit/dot/dash/underscore, not `..`.
# Paths with separators and double dots in the config are not a setting but a breakage.
_CLACOTO_LAYOUT_NAME = re.compile(r'^[A-Za-z0-9._-]+$')

# The cache for the process: `{}` — nothing has been read yet.
_LAYOUT: dict | None = None


def project_layout() -> dict:
    """The folder names of the layout: from the shipped `layout.json`, otherwise by default.

    The value is taken once per process (the cache); the read and the parse happen on the first
    call. Broken JSON, a missing file, unknown or unworthy values — the full default set is taken
    silently: half "from the config, half from the head" does not happen.

    Returns:
        dict: the same set of keys as `PROJECT_LAYOUT_DEFAULTS`.
    """
    global _LAYOUT
    if _LAYOUT is None:
        _LAYOUT = _read()
    return dict(_LAYOUT)


def _read() -> dict:
    """Read and check the config; any failure gives the default values."""
    try:
        with open(PROJECT_LAYOUT_FILE, encoding='utf-8') as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return dict(PROJECT_LAYOUT_DEFAULTS)
    if not isinstance(raw, dict):
        return dict(PROJECT_LAYOUT_DEFAULTS)
    out = {}
    for key, default in PROJECT_LAYOUT_DEFAULTS.items():
        value = raw.get(key, default)
        if not _ok_name(value):
            return dict(PROJECT_LAYOUT_DEFAULTS)      # one doubtful name — the whole set is doubtful
        out[key] = value
    return out


def _ok_name(value) -> bool:
    """The folder name qualifies: a non-empty single segment, neither a dot nor two dots."""
    return (isinstance(value, str) and value not in ('.', '..')
            and bool(_CLACOTO_LAYOUT_NAME.match(value)))
