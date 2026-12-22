"""Dependent tests of extensions: an extension declares tests that must pass against an integrated base.

Search: extension dependent tests, run extension tests against an integrated base, dependent_tests
profile key, discover extension dependent tests generically, integration dependent step.
Documentation: deploy_integrate

The base owns the integration loop (`deploy_integrate`); an extension that renders or contracts
against the base's model — a render identity of its own, say — declares a `dependent_tests`
command in its committed `.clacoto/dsh.json`. When the base integrates, the loop discovers every
installed enabled clacoto-dependent extension (plugin mode) and every entry-point registration,
reads each one's `dependent_tests`, and runs it against the integrated worktree — so a base
change that breaks an extension's contract is caught before landing. **No extension name lives
here**: the discovery is the generic plugin/entry-point machinery, the command is the extension's
own; an extension that declares nothing contributes nothing.

The command's tokens: `{python}` (an interpreter that carries the extension's own declared
deps — see `deploy_dependent_python`), `{base}` (the integrated base worktree), `{extension}`
(the extension root), `{layer_src}` (the directory holding the running `clacoto` package), plus
the profile's own `{repo}`/`{worktree}`. The command sets its own `PYTHONPATH`/`CLACOTO_ROOT`
against `{base}` and runs in the extension root, so the extension's tests import the integrated
base, not the installed snapshot.

`dependent_python: "{land_python}"` asks the base integration to prepare a land-owned venv
for this extension (its pinned lock/export installed, the current base overlaid) instead of
pointing at a shared interpreter; the loop resolves the token before running the command.

⚠ The interpreter belongs to the extension, never to the base by default. A dependent test
imports the extension's code, which imports the extension's dependencies; the base's venv
carries only the base's own, and a bare system python carries neither — running there produces
a collection error (`No module named …`) that looks like a broken contract but proves nothing
about the base. So `{python}` resolves over the extension root (the explicit pointer, its
`.venv`, the checkout behind an installed copy) and must actually import the extension's own
packages plus their top-level third-party imports before the command runs; an extension whose
deps no found interpreter carries is skipped with that reason, not failed.
"""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path

# The profile file and the keys an extension fills to declare its base-dependent tests.
DEPLOY_DEPENDENT_PROFILE = '.clacoto/dsh.json'
DEPLOY_DEPENDENT_KEY = 'dependent_tests'
# The optional key naming the interpreter that carries this extension's deps: either a path or
# the NAME of an environment variable holding one.
DEPLOY_DEPENDENT_PYTHON_KEY = 'dependent_python'

# How far up from a tool root the repo root is sought: a package sits a floor or two below it.
_DEPENDENT_WALK_UP = 5

# Seconds one import probe may take before it counts as "this interpreter does not answer".
_DEPENDENT_PROBE_TIMEOUT = 30.0


def deploy_dependent_roots() -> list:
    """The repo roots of extensions that may declare dependent tests; failure-soft, deduplicated.

    Search: discover extension roots for dependent tests, plugin mode entry point extension roots.

    Two generic routes, no extension named: the installed enabled clacoto-dependent plugins
    (the `clacoto_tools.path` registry helpers, plugin mode) and the `clacoto.extensions` entry-point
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
    """The discovered dependent-test plans: `{'root', 'command', 'python'}` per declaring extension.

    Search: dependent test plans, extensions declaring dependent tests, integration dependent plans.

    The `python` value is the interpreter resolved for this extension root — see
    `deploy_dependent_python`; '' when no candidate carries the extension's deps (the caller
    skips that extension with the reason instead of running a doomed command).

    Returns:
        list[dict]: one per extension with a non-empty `dependent_tests`; empty when none declares.
    """
    plans = []
    for root in deploy_dependent_roots():
        command = deploy_dependent_command(root)
        if command:
            plans.append({'root': root, 'command': command,
                          'python': deploy_dependent_python(root)})
    return plans


def deploy_dependent_python(root) -> str:
    """An interpreter that carries the extension's own declared dependencies; '' when none found.

    Search: extension interpreter for dependent tests, plugin venv python resolution,
    interpreter with the extension's deps, dependent_python profile key.

    A profile key `dependent_python` of `{land_python}` is returned as the token itself: the
    base integration prepares the land-owned venv for it (pinned lock/export + current base)
    and fills the command's tokens before running. Otherwise the candidates, in order, each
    probed by `deploy_dependent_probe`:
    1. the profile key `dependent_python` — a path, or the NAME of an environment variable
       holding one (the extension may name any interpreter it likes);
    2. `<root>/.venv/bin/python` — the extension's own virtual environment;
    3. the checkout behind an installed copy: the profile may live in a linked git worktree
       (its `.git` file points into the main repository), whose `.venv` serves both copies.
    Never the base's interpreter and never the bare system python: neither carries the
    extension's deps unless it happens to be one of the candidates above.
    """
    raw = _dependent_profile_dict(root).get(DEPLOY_DEPENDENT_PYTHON_KEY)
    if isinstance(raw, str) and raw.strip() == '{land_python}':
        # The base integration owns the token: it builds the land venv from the extension's
        # lock and the integrated base before running the command (see deploy_integrate).
        return raw.strip()
    for py in _dependent_python_candidates(root):
        ok, _why = deploy_dependent_probe(py, root)
        if ok:
            return py
    return ''


def deploy_dependent_probe(py, root) -> tuple:
    """Whether `py` imports every module the extension needs; failure-soft, no network.

    Search: probe an interpreter has the extension deps, import check before dependent tests.

    The needed names are read from the extension's own tree: its shipped packages plus the
    top-level third-party modules those packages import at module level (an AST walk, so no
    dependency resolver and no install runs here). The probe asks the interpreter for each
    name through `importlib.util.find_spec` with the extension's src floors on `PYTHONPATH`;
    the integrated base is deliberately NOT among them — the question is what the extension
    itself declares, which the base can never supply for it.

    Args:
        py: the interpreter path to ask; empty or unexecutable — False at once.
        root: the extension repo root.

    Returns:
        tuple: (bool, reason) — '' on success, otherwise one line naming the first missing
        module (or the probe's failure) for this interpreter.
    """
    if not py or not (Path(py).is_file() and os.access(py, os.X_OK)):
        return False, f'the interpreter does not execute: {py or "(empty)"}'
    names = _dependent_needed_names(root)
    if not names:
        # Nothing importable under the root: there is nothing to carry.
        return True, ''
    from clacoto.deploy_.deploy_profile import deploy_profile_env  # noqa: PLC0415 — one env owner
    env = deploy_profile_env()
    # `sys.path[0]` for `-c` is the current directory: run the probe from `/`, otherwise a
    # package next to the extension root (the base's own `clacoto`) would answer for itself.
    env['PYTHONPATH'] = ':'.join(str(one) for one in _dependent_src_dirs(root))
    script = ('import importlib.util, sys\n'
              'missing = [n for n in sys.argv[1:] if not importlib.util.find_spec(n)]\n'
              'print("\\n".join(missing))\n'
              'sys.exit(1 if missing else 0)\n')
    try:
        done = subprocess.run([py, '-c', script, *names], capture_output=True, text=True,
                              timeout=_DEPENDENT_PROBE_TIMEOUT, env=env, check=False, cwd='/')
    except subprocess.TimeoutExpired:
        return False, f'{py}: the probe timed out after {_DEPENDENT_PROBE_TIMEOUT:g} s'
    except OSError as bad:
        return False, f'{py}: the probe did not start: {bad}'
    if done.returncode != 0:
        detail = (done.stdout or done.stderr or '').strip().splitlines()
        tail = detail[-1] if detail else f'return code {done.returncode}'
        return False, f'{py}: cannot import {", ".join(names)} ({tail})'
    return True, ''


def _dependent_python_candidates(root) -> list:
    """The interpreters to try for this extension root, in priority order; existing files only.

    A candidate keeps the path it was found by — resolving symlinks would move a `.venv`'s
    interpreter out of its home and hide its site-packages — but `..` segments are folded and
    the same real file is never offered twice under two spellings.
    """
    root = Path(root)
    out, seen = [], set()

    def add(value):
        value = str(value or '').strip()
        if not value:
            return
        path = Path(os.path.expandvars(os.path.expanduser(value)))
        if not path.is_absolute():
            path = Path(os.path.normpath(str(root / path)))
        else:
            path = Path(os.path.normpath(str(path)))
        try:
            key = str(path.resolve())
        except OSError:
            return
        if path.is_file() and os.access(path, os.X_OK) and key not in seen:
            seen.add(key)
            out.append(str(path))

    named = _dependent_profile_dict(root).get(DEPLOY_DEPENDENT_PYTHON_KEY)
    if isinstance(named, str) and named.strip():
        # The pointer may name an environment variable holding the path.
        named = os.path.expandvars(named.strip())
        if '/' not in named and not named.startswith('~'):
            # A bare identifier reads as an environment variable name; anything else as a path.
            add(os.environ.get(named, ''))
        else:
            add(named)
    add(root / '.venv' / 'bin' / 'python')
    main = _dependent_main_checkout(root)
    if main is not None:
        add(main / '.venv' / 'bin' / 'python')
    return out


def _dependent_profile_dict(root) -> dict:
    """The extension's parsed profile object; {} when missing or broken."""
    try:
        with open(Path(root) / DEPLOY_DEPENDENT_PROFILE, encoding='utf-8') as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _dependent_main_checkout(root):
    """The main repository of a linked git worktree; None for a plain directory or a main copy.

    An installed plugin copy may sit inside a `git worktree` of the developer's checkout: its
    `.git` file points into `<main>/.git/worktrees/<name>`, and the main checkout's `.venv` is
    the interpreter the same sources run with during development.
    """
    pointer = Path(root) / '.git'
    try:
        text = pointer.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    if not text.startswith('gitdir:'):
        return None                                   # a directory-style .git: this IS the main copy
    gitdir = Path(text[len('gitdir:'):].strip())
    if not gitdir.is_absolute():
        gitdir = Path(root) / gitdir
    for part in (gitdir, *gitdir.parents):
        if part.name == '.git' and part.parent != Path(root):
            return part.parent
    return None


def _dependent_needed_names(root) -> list:
    """What the extension's interpreter must carry: its shipped packages + their third-party imports.

    Search: extension declared deps without a resolver, top-level imports of a package tree.

    The extension's own packages are those under its src floors (a directory carrying an
    `__init__.py`). Their module-level `import x` / `from x import …` names are collected by
    parsing each file (`ast`, no execution); stdlib names and the extension's own code drop
    out — what remains is exactly the set of dependencies the extension declares for itself.
    A name already findable through the extension's src floors is local code, not a dependency:
    the probe runs with those floors on `PYTHONPATH`, so asking for it would only punish an
    interpreter that carries everything real. Only top-level import statements count — a
    function-body or guarded (`try:`/`if TYPE_CHECKING:`) import may name a floor the command's
    own `PYTHONPATH` lays out later, and a collection error from a hard module-level import is
    exactly what this probe exists to catch before it looks like a broken contract. A file that
    does not parse contributes nothing (its suite would fail on its own).
    """
    src_dirs = _dependent_src_dirs(root)
    own = {child.name for src in src_dirs
           for child in _dependent_children(src)
           if child.is_dir() and (child / '__init__.py').is_file()}
    # Names the extension's floors answer for themselves: their packages, their root modules,
    # and the base under test — a `clacoto` floor lies on the command's PYTHONPATH, never in
    # the interpreter's site-packages, so it must not be demanded of the interpreter either.
    local = set(own)
    for src in src_dirs:
        for child in _dependent_children(src):
            if child.suffix == '.py':
                local.add(child.stem)
    stdlib = sys.stdlib_module_names
    names = set()
    floors = src_dirs + _dependent_base_dirs()

    def findable(name):
        """Whether a floor of the command's own PYTHONPATH holds `name` — a directory or module.

        Checked on the filesystem, never by import: an interpreter's site-packages must not
        answer (it would hide a real dependency), and the base under test lies on the command's
        PYTHONPATH (`{base}/src:{base}`), not in the venv, so it is local code too.
        """
        return any((floor / name).exists() or (floor / f'{name}.py').is_file()
                   for floor in floors)
    for pkg_name in sorted(own):
        for py in sorted({one.resolve() for src in src_dirs
                          for one in (src / pkg_name).rglob('*.py')}):
            try:
                tree = ast.parse(py.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            for stmt in tree.body:
                if isinstance(stmt, ast.Import):
                    found = [one.name.split('.')[0] for one in stmt.names]
                elif isinstance(stmt, ast.ImportFrom) and stmt.level == 0 and stmt.module:
                    # `from . import x` is relative — the extension's own code.
                    found = [stmt.module.split('.')[0]]
                else:
                    continue
                for top in found:
                    if not top or top in local or top in stdlib or top.startswith('_'):
                        continue
                    if findable(top):
                        local.add(top)          # answered here: no second question, no demand
                        continue
                    names.add(top)
    return sorted(names | own)


def _dependent_base_dirs() -> list:
    """The integrated-base floors a dependent command puts on PYTHONPATH through `{base}`.

    The loop fills `{base}` with the integration worktree of the main checkout; asking the
    interpreter about the base itself would punish one that carries everything real — the
    command supplies the base, not the venv. Failure-soft: outside a layer checkout — nothing.
    """
    try:
        from clacoto_tools.config_.config_root import config_root_main_root  # noqa: PLC0415
        main = config_root_main_root(Path(__file__).resolve().parent)
    except Exception:  # noqa: BLE001 — no git, broken repo: the src floors alone answer
        return []
    return [one for one in (main / 'src', main) if one.is_dir()]


def _dependent_children(path) -> list:
    """The immediate children of a directory; an unreadable floor yields none."""
    try:
        return list(path.iterdir())
    except OSError:
        return []


def _dependent_src_dirs(root) -> list:
    """The extension's source floors that hold its code: `src/`, `scripts/`, the root itself.

    `scripts/` belongs: an extension's packages import their own resolver module by name, and
    the dependent command carries the floor on its PYTHONPATH — a name answered here is the
    extension's own code, not a dependency to demand of the interpreter.
    """
    root = Path(root)
    out = []
    for spot in (root / 'src', root / 'scripts', root):
        if spot.is_dir():
            out.append(spot)
    return out


def _dependent_plugin_roots() -> list:
    """The install paths of installed enabled clacoto-dependent plugins (plugin mode); failure-soft."""
    try:
        from clacoto.clacoto.clacoto_extensions import (  # noqa: PLC0415 — the plugin-mode seam
            clacoto_plugin_depends_on, clacoto_plugin_enabled,
            clacoto_plugin_registry_entries)
        entries = clacoto_plugin_registry_entries(os.path.expanduser('~'))
    except Exception:  # noqa: BLE001 — a broken registry: no plugin mode
        return []
    out = []
    for name, install in entries:
        try:
            if not clacoto_plugin_depends_on(install) or not clacoto_plugin_enabled(name):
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
