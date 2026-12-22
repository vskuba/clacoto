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


def _clacoto_plugin_venv_sync():
    """Sync the installed plugin's data venv before any consumer imports from it.

    Only an installed plugin cache (not a dev checkout) and only when this interpreter IS the
    plugin's data-directory venv: the venv survives a plugin update, so its pinned dependencies
    must be re-synced before the consumer's first import (`clacoto_tools`, `clacoto.text_`). A
    hook or cct call already ensures the venv through `claude_plugin_venv_ensure`; this guard
    covers external console scripts that just pick the venv python and import the layer.
    """
    if os.environ.get('CLACOTO_PLUGIN_VENV_SYNCING'):
        return
    root = os.path.realpath(_here)
    if '/.claude/plugins/cache/' not in root.replace(os.sep, '/'):
        return
    try:
        prefix = os.path.realpath(sys.prefix)
    except OSError:
        return
    data = os.environ.get('CLAUDE_PLUGIN_DATA', '').strip()
    candidates = [data] if data else []
    if not candidates:
        base = os.path.join(os.path.expanduser('~'), '.claude', 'plugins', 'data')
        try:
            names = sorted(os.listdir(base))
        except OSError:
            names = []
        candidates = [os.path.join(base, name) for name in names
                      if name.startswith('clacoto')]
    chosen = None
    for one in candidates:
        try:
            legacy = os.path.realpath(os.path.join(one, 'venv'))
            versions = os.path.realpath(os.path.join(one, 'venvs'))
            if prefix == legacy or os.path.dirname(prefix) == versions:
                chosen = one
                break
        except OSError:
            pass
    if chosen is None:
        return
    try:
        from claude_plugin.claude_plugin_venv import claude_plugin_venv_ensure
        report = claude_plugin_venv_ensure(root, chosen, create_missing=False)
        printing = report.get('action') == 'newer' or (
            not report.get('ok') and report.get('action') not in ('current', 'absent'))
        if printing:
            line = report.get('line')
            if line:
                sys.stderr.write(line + '\n')
    except Exception:
        pass


_clacoto_plugin_venv_sync()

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
        from clacoto.clacoto.clacoto_settings_guard import clacoto_settings_guard_install
        clacoto_settings_guard_install()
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