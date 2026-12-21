"""
Automatically add the layer layout to `PYTHONPATH` — mode (a), Docker, and `bin/cct`.

For the layer root to land in `PYTHONPATH`, Python imports this file itself at startup
(that is what `site` does): `clacoto_path` lays `hooks/`, `scripts/`, and `tools/<topic>/`
out across `sys.path` — project code needs no changes.

The file shares its name with other `sitecustomize` modules (for example, Ubuntu's system
one) and may be seen first — so we go on to call the one next along `sys.path`: foreign
`sitecustomize` work must not silently disappear.

Nothing here is allowed to crash the interpreter: any failure is a silent skip, and Python
carries on loading as best it can.
"""
import os
import sys

_here = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
# The core is a regular package under the checkout's src floor; the installed tools package sits
# on sys.path on its own. The base root stays the explicit layer root for the path helpers.
_floors = [os.path.join(_here, name) for name in ('src', 'hooks', 'scripts')]
for _floor in reversed(_floors):
    if os.path.isdir(_floor) and _floor not in sys.path:
        sys.path.insert(0, _floor)
# The tools bootstrap may live in an installed wheel; the base checkout still owns its floors.
os.environ.setdefault('CLACOTO_PATH_ROOT', _here)

try:
    import clacoto_tools.path  # noqa: F401  — the tools bootstrap; the base root is explicit
except Exception:
    pass
else:
    try:
        from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_install
        clacoto_alias_path_install()
    except Exception:
        pass

try:
    # Check that this is the sitecustomize site sees: call the next one on the path, skipping ourselves.
    _here = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
    _rest = [entry for entry in sys.path
             if os.path.realpath(entry or os.getcwd()) != _here]
    # Look for the candidate by file (`importlib` is costly on an empty spot — cheaper startup),
    # then call it through `PathFinder`: a foreign file may have its own loader.
    if any(os.path.isfile(os.path.join(entry, 'sitecustomize.py')) for entry in _rest):
        import importlib.machinery
        import importlib.util

        _spec = importlib.machinery.PathFinder.find_spec('sitecustomize', _rest)
        if _spec is not None and _spec.loader is not None:
            _other = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_other)
except Exception:
    pass