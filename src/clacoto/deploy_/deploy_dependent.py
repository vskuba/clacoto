"""Dependent tests of extensions: an extension declares tests that must pass against an integrated base.

Search: extension dependent tests, run extension tests against an integrated base, dependent_tests
profile key, discover extension dependent tests generically, integration dependent step.

The base owns the integration loop (`deploy_integrate`); an extension that renders or contracts
against the base's model — the dashboard's render identity, say — declares a `dependent_tests`
command in its committed `.clacoto/dsh.json`. When the base integrates, the loop discovers every
installed enabled clacoto-dependent extension (plugin mode) and every entry-point registration,
reads each one's `dependent_tests`, and runs it against the integrated worktree — so a base
change that breaks an extension's contract is caught before landing. **No extension name lives
here**: the discovery is the generic plugin/entry-point machinery, the command is the extension's
own; an extension that declares nothing contributes nothing.

The command's tokens: `{python}` (the main checkout's interpreter), `{base}` (the integrated base
worktree), `{extension}` (the extension root), `{layer_src}` (the directory holding the running
`clacoto` package), plus the profile's own `{repo}`/`{worktree}`. The command sets its own
`PYTHONPATH`/`CLACOTO_ROOT` against `{base}` and runs in the extension root, so the extension's
tests import the integrated base, not the installed snapshot.
"""
import os
from pathlib import Path

# The profile file and the key an extension fills to declare its base-dependent tests.
DEPLOY_DEPENDENT_PROFILE = '.clacoto/dsh.json'
DEPLOY_DEPENDENT_KEY = 'dependent_tests'

# How far up from a tool root the repo root is sought: a package sits a floor or two below it.
_DEPENDENT_WALK_UP = 5


def deploy_dependent_roots() -> list:
    """The repo roots of extensions that may declare dependent tests; failure-soft, deduplicated.

    Search: discover extension roots for dependent tests, plugin mode entry point extension roots.

    Two generic routes, no extension named: the installed enabled clacoto-dependent plugins
    (the `clacoto_path` registry helpers, plugin mode) and the `clacoto.extensions` entry-point
    registrations (pip mode), whose tool roots are walked up to the repo root holding the
    profile. A broken registry, manifest or registration degrades alone — never a crash.

    Returns:
        list[Path]: existing repo roots in discovery order (plugin mode first), deduplicated.
    """
    out, seen = [], set()
    for root in _dependent_plugin_roots():
        if str(root) not in seen:
            seen.add(str(root))
            out.append(root)
    for root in _dependent_entry_roots():
        if str(root) not in seen:
            seen.add(str(root))
            out.append(root)
    return out


def deploy_dependent_command(root):
    """The `dependent_tests` command an extension declares; a shell string or argv list, else ''.

    Search: read extension dependent_tests command, dependent tests profile key.

    A missing file, broken JSON or absent key is '' — the extension declares nothing.
    """
    import json
    try:
        with open(Path(root) / DEPLOY_DEPENDENT_PROFILE, encoding='utf-8') as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return ''
    if not isinstance(raw, dict):
        return ''
    return raw.get(DEPLOY_DEPENDENT_KEY) or ''


def deploy_dependent_plans() -> list:
    """The discovered dependent-test plans: `{'root', 'command'}` for each extension that declares one.

    Search: dependent test plans, extensions declaring dependent tests, integration dependent plans.

    Returns:
        list[dict]: one per extension with a non-empty `dependent_tests`; empty when none declares.
    """
    plans = []
    for root in deploy_dependent_roots():
        command = deploy_dependent_command(root)
        if command:
            plans.append({'root': root, 'command': command})
    return plans


def _dependent_plugin_roots() -> list:
    """The install paths of installed enabled clacoto-dependent plugins (plugin mode); failure-soft."""
    try:
        from clacoto_path import (_plugin_depends_on_clacoto,  # noqa: PLC0415 — the plugin-mode seam
                                  _plugin_install_entries, clacoto_path_plugin_enabled)
        entries = _plugin_install_entries(os.path.expanduser('~'))
    except Exception:  # noqa: BLE001 — no clacoto_path (a wheel) or a broken registry: no plugin mode
        return []
    out = []
    for name, install in entries:
        try:
            if not _plugin_depends_on_clacoto(install) or not clacoto_path_plugin_enabled(name):
                continue
            root = Path(install).resolve()
        except Exception:  # noqa: BLE001 — one plugin's failure degrades alone
            continue
        if root.is_dir():
            out.append(root)
    return out


def _dependent_entry_roots() -> list:
    """The repo roots of the `clacoto.extensions` entry-point registrations (pip mode); failure-soft."""
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions  # noqa: PLC0415
        registrations = clacoto_extensions()
    except Exception:  # noqa: BLE001 — no metadata backend / broken install: nothing discovered
        return []
    out = []
    for registration in registrations:
        for tool_root in registration.get('tool_roots') or []:
            root = _dependent_repo_root(tool_root)
            if root is not None:
                out.append(root)
    return out


def _dependent_repo_root(tool_root):
    """The repo root holding the profile, walked up from a tool root; None when none is found."""
    path = Path(tool_root)
    for spot in [path, *path.parents][:_DEPENDENT_WALK_UP]:
        if (spot / DEPLOY_DEPENDENT_PROFILE).is_file():
            return spot
    return None
