"""The single layer/project-root resolver: where the layer lies, which project it serves, where the main checkout is.

The module answers the layout questions every one-off script works out again from
scratch — and gets wrong in the same way. It is the **tool side** of the layout
contract (the core/tools split): stdlib only, every place resolved by the module's
own location, no core import. Extension plugins and the hooks (`src/clacoto/hook_/claude_hook/`)
should import their root/layout answers from here; the core `project.project` keeps
the old names as deprecated aliases re-exported from this module.

**Where the root is.** The root comes from the module's own location whenever that
location is inside the project: the submodule `<root>/.clacoto/core/src/clacoto/config_/`
and a standalone checkout both resolve by place, however the process was started.
Walking up from the working directory is reserved for the one case where the place
says nothing about the project — a pip install, where the layer lies in
`site-packages/clacoto` and the project is wherever the process runs. That walk is
bounded by project markers (`.clacoto/`, then `.git`) and never returns a directory
inside `site-packages`, so it cannot drift into someone else's repository or a foreign
`.env` in the home directory. An explicit `CLACOTO_PROJECT_ROOT` overrides every case.

**About checkouts.** A role works in `<root>/.claude/worktrees/<branch>` — a separate
working directory of the same repository. For Python it is a standalone root: its own
`clacoto`, symlinks to `.env` and `.venv`. But everything addressed by *repository*
rather than by directory must look at the main checkout — `config_root_main_root`.

**The layout names.** The `.clacoto/` folder names come from one config — `layout.json`
shipped next to this module — read once per process with a silent fallback to the
defaults (`config_root_layout`). The constants below are the one place the whole layer
reads them from.

Search: where is the project root, layer root by place, main checkout of a worktree, the .clacoto layout names.
Documentation: config_env
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# The layout defaults: they are also the reference the values from the file must match.
CONFIG_ROOT_LAYOUT_DEFAULTS = {'dir': '.clacoto', 'core': 'core', 'tools': 'tools',
                               'report': 'report'}

# The config file ships next to this reader: `layout.json` in the same package directory
# (`src/clacoto/config_/` in the checkout, `clacoto/config_/` in an installed wheel), so the
# path is just this module's own directory — no climb to the layer root, it works installed too.
CONFIG_ROOT_LAYOUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'layout.json')

# A folder name is one path segment: a letter/digit/dot/dash/underscore, not `..`.
# Paths with separators and double dots in the config are not a setting but a breakage.
_CONFIG_ROOT_LAYOUT_NAME = re.compile(r'^[A-Za-z0-9._-]+$')

# The cache for the process: None — nothing has been read yet.
_LAYOUT_CACHE: dict | None = None


def config_root_layout() -> dict:
    """The folder names of the layout: from the shipped `layout.json`, otherwise by default.

    Search: the .clacoto folder names, layout config read, dir core tools report names.

    The value is taken once per process (the cache); the read and the parse happen on the first
    call. Broken JSON, a missing file, unknown or unworthy values — the full default set is taken
    silently: half "from the config, half from the head" does not happen.

    Returns:
        dict: the same set of keys as `CONFIG_ROOT_LAYOUT_DEFAULTS`.
    """
    global _LAYOUT_CACHE
    if _LAYOUT_CACHE is None:
        try:
            with open(CONFIG_ROOT_LAYOUT_FILE, encoding='utf-8') as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            raw = None
        out = None
        if isinstance(raw, dict):
            out = {}
            for key, default in CONFIG_ROOT_LAYOUT_DEFAULTS.items():
                value = raw.get(key, default)
                # one doubtful name — the whole set is doubtful; a name is one path
                # segment: a letter/digit/dot/dash/underscore, neither '.' nor '..'
                if not (isinstance(value, str) and value not in ('.', '..')
                        and _CONFIG_ROOT_LAYOUT_NAME.match(value)):
                    out = None
                    break
                out[key] = value
        _LAYOUT_CACHE = dict(CONFIG_ROOT_LAYOUT_DEFAULTS) if out is None else out
    return dict(_LAYOUT_CACHE)


def config_root_layer_up(path) -> int:
    """How many floors up from a layer module file to the layer root — by path tail, drive-free.

    Search: floors up to the layer root, layer root by path tail, wheel package directory.

    In the previous flat layout the module sits at `<layer>/<package>/file.py` (one
    floor); in the tools layout at `<layer>/tools/<topic>/<package>/file.py` and in
    the src layout at `<layer>/src/clacoto/<package>/file.py` (three both). Checking
    the floor word in place is enough: only the layer's own files are passed here,
    foreign files don't reach it. A wheel install (`site-packages/clacoto/<pkg>/`)
    has no repo root — one floor up is the package directory itself. The arithmetic
    leaves the drive alone — it works for test paths that don't exist either.
    """
    parts = Path(str(path)).resolve().parts
    if len(parts) >= 4 and parts[-4] in ('tools', 'src'):
        return 3
    if len(parts) >= 3 and parts[-3] == 'clacoto_tools':
        root = Path(str(path)).resolve().parents[2]
        if (root / 'pyproject.toml').is_file() and (root / 'clacoto_tools').is_dir():
            return 2
    return 1


_LAYOUT = config_root_layout()

# The project's root folder for everything the shared layer (Clacoto) owns: the
# layer's submodule (`<dir>/core/`), the project's own tools
# (`<dir>/tools/<ns>_/`), and the layer's artifacts — reports, scripts and data
# the layer produces for the project. The entry point does not live in the
# project: `cct` puts the plugin on PATH and finds the project via `core/` itself.
# The name comes from the config (`dir`); in non-migrated projects tools still sit
# directly in `.clacoto/` (enumerated by `clacoto_tool_dirs`), and before that — in
# `src/` and `project_ai/` (see `PROJECT_LEGACY_TOOLS_DIR`). Not tables or other
# project code.
CLACOTO_DIR = _LAYOUT['dir']

# The project's tools subfolder inside CLACOTO_DIR: one namespace per topic
# (`tools/text_/`, `tools/bot_/`), each a package directory with `__init__.py`.
CLACOTO_TOOLS_NAME = _LAYOUT['tools']
CLACOTO_TOOLS_DIR = f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}'

# The intermediate tools layout (2026-12-16): topics moved into `src/` before the
# `tools/<topic>/` shape won; `project_.project_tools migrate` moves them on.
CLACOTO_SRC_LEGACY_NAME = 'src'
CLACOTO_SRC_LEGACY_DIR = f'{CLACOTO_DIR}/{CLACOTO_SRC_LEGACY_NAME}'

# The former project tools folder — read by search/inventory/checks until the
# project migrates (`project_.project_tools migrate --layout`).
CLACOTO_LEGACY_DIR = 'project_ai'

# The layer's artifact folders inside CLACOTO_DIR: reports, scripts and data the
# layer produced for this project. Not tools — the inventory and the search skip
# them; the commit check reads them as the layer's own output.
CLACOTO_ARTIFACT_DIRS = (_LAYOUT['report'],)

# The project's own legacy tools directories, in the order the readers walk them:
# the current tools first, then the former homes. `clacoto_tool_dirs` enumerates
# the ones that exist; a project whose topics were not moved keeps its entries
# directly in `.clacoto/` and they override the layer's same-named packages.
PROJECT_LEGACY_TOOLS_DIR = 'src'

# The layer's submodule folder inside CLACOTO_DIR: the checkout of the shared
# layer, addressed by place (`<root>/.clacoto/core/`). The name comes from the
# config (`core`).
CLACOTO_CORE_NAME = _LAYOUT['core']
CLACOTO_SUBMODULE_HOME = f'{CLACOTO_DIR}/{CLACOTO_CORE_NAME}'

# The former submodule homes, kept so a project that has not re-pointed its
# submodule still resolves: `clacoto/` (the rename era) and `py_modules/` (before
# the rename). The fresh layout wins; the legacy ones are read in this order.
CLACOTO_SUBMODULE_DIR = 'clacoto'
PROJECT_LEGACY_SUBMODULE_DIR = 'py_modules'
CLACOTO_SUBMODULE_DIRS = (CLACOTO_SUBMODULE_HOME, CLACOTO_SUBMODULE_DIR,
                          PROJECT_LEGACY_SUBMODULE_DIR)

# The entry point: there is none in the project — `cct` puts the plugin on PATH
# and finds the project via `core/`. The old entries are signs of the migration.
CLACOTO_ENTRY = f'{CLACOTO_DIR}/bin/cct'
CLACOTO_LEGACY_ENTRY = f'{CLACOTO_LEGACY_DIR}/bin/project_ai'
PROJECT_LEGACY_ENTRY = 'bin/project_ai'

# Names from the former branding — kept so project code imports as before; the
# values are current ones, because the layer's paths moved with the rename.
PROJECT_AI_DIR = CLACOTO_DIR
PROJECT_AI_ENTRY = CLACOTO_ENTRY
PROJECT_AI_ARTIFACT_DIRS = CLACOTO_ARTIFACT_DIRS

# The layer root by this module's place: the checkout root (src or tools layout),
# the package directory itself in a wheel, the root in the former flat layout.
CLACOTO_MODULES_DIR = Path(__file__).resolve().parents[config_root_layer_up(__file__)]

# Ceiling for a single git question. Seconds: `rev-parse` answers instantly, but
# git in a directory on a network share or with a broken index hangs — and hangs
# the entry point that only asked where the root is.
PROJECT_GIT_TIMEOUT = 10.0


def config_root_layer_checkout(path=None) -> Path | None:
    """The layer's checkout root by a module file's place; None — a wheel install.

    Search: layer checkout root; requirements path in a wheel; checkout-only files.

    A checkout holds the repository around the layer: `src/clacoto/` under the root
    (the former layouts — their own markers, the same ones `project_is_layer_dir`
    knows). A wheel install has no repository: `site-packages/clacoto` is the package
    itself, and the checkout-only files (requirements*.txt, docs/, hooks/, the repo
    bin/) do not ship. Callers that need those files must degrade on None — never
    point into `lib/pythonX`. An installed `config_root` reads the base checkout named
    by `CLACOTO_PATH_ROOT`; a checkout keeps answering by its own place.

    Args:
        path: a layer module file; empty — this module's own place.

    Returns:
        Path | None: the checkout root, or None when the layer runs installed.
    """
    env = _config_root_env_preferred()
    if env is not None:
        return env
    file = Path(__file__ if path is None else path).resolve()
    root = _config_root_checkout_at(file)
    if root is not None:
        return root
    if _CONFIG_ROOT_SELF_CHECKOUT is None:
        return _config_root_env_checkout()
    return None


def config_root_project_root() -> Path:
    """The root of the project Clacoto is attached to.

    Search: where is the project root, project root by place, the consumer project of an installed layer.

    The rule, in order:

    1. `CLACOTO_PROJECT_ROOT` — an explicit absolute path wins over everything (the entry
       point and the plugin pass the project they found; a one-off run can pin it).
    2. The submodule, by place: the layer at `<root>/.clacoto/core/` → `<root>`.
       Exact, and independent of the working directory.
    3. A pip install: the layer lies inside the running Python install
       (`site-packages/clacoto`), so its place says nothing about the project. The
       root is the first ancestor of the working directory holding `.clacoto/`, or
       failing that `.git`; never a directory inside `site-packages`; nothing found
       — the working directory itself.
    4. Otherwise (a standalone Clacoto checkout, a plugin clone) — by place: the
       checkout around the layer; the former flat layout — the folder above it.
       A working directory standing outside that checkout (the checkout's code
       borrowed from elsewhere by `PYTHONPATH`) is a stronger claim: the consumer
       found by cwd wins, as under pip.

    Returns:
        Absolute path to the root. For a worktree — the worktree's own root.
    """
    override = os.environ.get('CLACOTO_PROJECT_ROOT', '').strip()
    if override and Path(override).is_absolute():
        return Path(override)
    env_checkout = _config_root_env_preferred()
    if env_checkout is not None:
        if (env_checkout.name == CLACOTO_CORE_NAME
                and env_checkout.parent.name == CLACOTO_DIR):
            return env_checkout.parent.parent
        return config_root_of_checkout(env_checkout)
    layer = Path(__file__).resolve().parents[config_root_layer_up(__file__)]
    if layer.name == CLACOTO_CORE_NAME and layer.parent.name == CLACOTO_DIR:
        return layer.parent.parent                      # `<root>/.clacoto/core/`
    if config_root_in_pip():
        return _project_root_from_cwd()                 # installed layer — the project is by cwd
    return _project_root_by_place()                     # a checkout or the flat layer — by place, by cwd if borrowed


def config_root_main_root(root=None) -> Path:
    """The main checkout's root — the same for the project and all of its worktrees.

    Search: main checkout of a worktree, git common dir root, compose project directory.

    Needed by everything that remembers a project by directory rather than by
    working copy. A live example: docker compose records the project name from the
    directory it was started in, so from a worktree `docker compose port <service>
    <port>` answers "service is not running" although the container is running.

    Args:
        root: someone else's checkout for which the main checkout is sought (tools
            aimed at a neighbouring project). Empty — Clacoto's own checkout.

    Returns:
        The main checkout's root; outside git — the same `root` (without an
        argument — `config_root_project_root()`).
    """
    base = Path(root) if root else config_root_project_root()
    # In an ordinary copy `--git-common-dir` returns a relative `.git`; in a
    # worktree — an absolute path to the main `.git`. Both reduce to "the
    # parent of `.git`".
    common = config_root_git(base, 'rev-parse', '--git-common-dir')
    if not common:
        return base

    path = Path(common)
    if not path.is_absolute():
        path = (base / path).resolve()
    return path.parent if path.name == '.git' else base


# The files that mark one package root inside a git repository for release placement:
# a Python package or a plugin.
CONFIG_ROOT_PACKAGE_PYPROJECT = 'pyproject.toml'
CONFIG_ROOT_PACKAGE_PLUGIN = '.claude-plugin/plugin.json'
CONFIG_ROOT_PACKAGE_MARKERS = (CONFIG_ROOT_PACKAGE_PYPROJECT, CONFIG_ROOT_PACKAGE_PLUGIN)


def config_root_package(path, git_root=None) -> dict:
    """The git root, package root and package subdirectory holding `path` for release placement.

    Search: package root in repository, plugin subfolder root, git root and package root,
    nearest package marker, multi-plugin repository.

    A package root is the nearest ancestor carrying `pyproject.toml` or
    `.claude-plugin/plugin.json`; the search stops at the git root and falls back
    to it when no marker stands between the path and that root. `git_root` may be
    supplied by a caller that already asked git, saving the repeated call. Outside
    git the nearest package marker is the root; with no marker the directory is its
    own root. A file is judged by its parent folder. This is release placement: the
    `clacoto-tools` member keeps its own package root for its tag prefix.

    Args:
        path: a directory or file inside the package, or the package root itself.
        git_root: an already resolved git root; empty — ask git through the path.

    Returns:
        dict: `{'git_root', 'package_root', 'subdir'}` with resolved paths and the
        package-relative directory as a POSIX string (`''` at the git root).
    """
    path = Path(path).resolve()
    if path.is_file():
        path = path.parent
    if git_root:
        base = Path(git_root).resolve()
    else:
        answer = config_root_git(str(path), 'rev-parse', '--show-toplevel')
        if answer:
            base = Path(answer).resolve()
        else:
            base = path
            for one in (path, *path.parents):
                if (one / '.git').exists():
                    base = one
                    break
            else:
                marker_root = None
                for one in (path, *path.parents):
                    if any((one / marker).is_file() for marker in CONFIG_ROOT_PACKAGE_MARKERS):
                        marker_root = one
                        break
                if marker_root is not None:
                    base = marker_root
    package = _config_root_package_root(path, base)
    try:
        relative = package.relative_to(base).as_posix()
    except ValueError:
        relative = ''
    return {'git_root': base, 'package_root': package,
            'subdir': '' if relative == '.' else relative}


def config_root_project(path, git_root=None) -> dict:
    """The git root and the project root whose folder `path` belongs to.

    Search: project root inside repository, project folder boundary, plugin package root,
    nearest .clacoto marker, git root fallback.

    A project root is the nearest ancestor carrying `.claude-plugin/plugin.json` or its
    own `.clacoto/` folder; the search stops at the git root and falls back to it when no
    marker stands between the path and that root. A `pyproject.toml` alone never makes a
    project. `git_root` may be supplied by a caller that already asked git, saving the
    repeated call. Outside git no project is claimed: `git_root` and `project_root` are
    `None` and callers keep their git-less fallback. A `.clacoto/` in the home directory
    or above the git root is never considered.

    Args:
        path: a directory or file inside the project, or the project root itself.
        git_root: an already resolved git root; empty — ask git through the path.

    Returns:
        dict: `{'git_root', 'project_root', 'subdir'}` with resolved paths and the
        project-relative directory as a POSIX string (`''` at the git root), or both
        roots `None` outside git.
    """
    path = Path(path).resolve()
    if path.is_file():
        path = path.parent
    base = None
    if git_root:
        base = Path(git_root).resolve()
    else:
        answer = config_root_git(str(path), 'rev-parse', '--show-toplevel')
        if answer:
            base = Path(answer).resolve()
        else:
            for one in (path, *path.parents):
                if (one / '.git').exists():
                    base = one
                    break
    if base is None:
        return {'git_root': None, 'project_root': None, 'subdir': ''}
    project = _config_root_project_root(path, base)
    try:
        relative = project.relative_to(base).as_posix()
    except ValueError:
        relative = ''
    return {'git_root': base, 'project_root': project,
            'subdir': '' if relative == '.' else relative}


def config_root_project_main(path) -> Path | None:
    """The project root in the MAIN checkout for `path` — a worktree keeps its project subdirectory.

    Search: main checkout project root, plugin package in a worktree, project folder in main checkout.

    The project root is resolved in the current checkout, then the git root is moved to its
    main checkout (`config_root_main_root`) and the project subdirectory is applied there.
    A project at the git root resolves to the main checkout root; a plugin package in a
    multi-plugin repository keeps its own folder under the main repository. Outside git
    no project is claimed — `None`, so callers keep their git-less answer.
    """
    place = config_root_project(path)
    git_root = place['git_root']
    if git_root is None:
        return None
    git_root = Path(git_root)
    try:
        main_root = config_root_main_root(git_root)
    except Exception:                    # noqa: BLE001 — a repo fact must not break callers
        main_root = git_root
    if place['subdir']:
        return (Path(main_root) / place['subdir']).resolve()
    return Path(main_root).resolve()


def config_root_of_checkout(checkout) -> Path:
    """The project a standalone Clacoto checkout serves: itself, or the consumer by the cwd.

    Search: project root for a layer clone, editable install env file, which env.local a clone reads

    The checkout runs its own code (the working directory inside it) — the checkout. A
    working directory outside it — the checkout's code is borrowed by another project
    (`PYTHONPATH`, or `pip install -e` of the clone into the consumer's venv): the
    consumer found by the cwd markers wins; nothing found — the checkout. The one rule
    for `config_root_project_root()` and for `config_base_dir` (the `.env.local` lookup): before
    2026-12-15 the latter answered «the clone» unconditionally, and an editable layer
    read the clone's `.env.local` instead of the project's.
    """
    checkout = Path(checkout)
    cwd = Path.cwd()
    if checkout == cwd or checkout in cwd.parents:
        return checkout                                 # the checkout runs its own code
    return _cwd_root_by_markers() or checkout


def config_root_in_install(path) -> bool:
    """Whether `path` lies inside the running Python install (`sys.prefix` or a `site-packages`).

    Search: is the layer pip installed, path inside site-packages, the install test.

    The pip-install test for the layer: an installed layer lives at
    `site-packages/clacoto`, so its place is inside the interpreter's own prefix —
    unlike a submodule (`.clacoto/core`) or a standalone checkout, which are not.
    """
    try:
        target = Path(path).resolve()
        roots = [Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve()]
    except (OSError, RuntimeError):
        return False
    roots.extend(_site_packages_dirs())
    return any(target == base or base in target.parents for base in roots)


def config_root_in_pip() -> bool:
    """Whether the layer runs from a pip install — a wheel or an editable install of this checkout.

    Search: layer installed by pip, editable install detection, direct_url of the layer.

    A wheel inside the running Python install, or an editable install (PEP 660) of
    THIS checkout — the code lives outside site-packages, but the distribution's
    `direct_url.json` names the very directory the module runs from, so the project
    is still found by cwd. A foreign checkout (the tests' fake ones) is not an
    install of itself: the URL must match the running module's own root.
    """
    if config_root_in_install(CLACOTO_MODULES_DIR):
        return True
    from importlib.metadata import PackageNotFoundError, distribution
    from urllib.parse import unquote, urlparse
    for dist_name in ('clacoto', 'clacoto-tools'):
        try:
            dist = distribution(dist_name)
        except PackageNotFoundError:
            continue
        raw = dist.read_text('direct_url.json')
        if not raw:
            continue
        try:
            url = json.loads(raw).get('url', '')
        except ValueError:
            continue
        if not url.startswith('file://'):
            continue
        source = Path(unquote(urlparse(url).path)).resolve()
        if source == Path(CLACOTO_MODULES_DIR).resolve():
            return True
    return False


def config_root_git(cwd, *args: str) -> str:
    """Ask git one line in this directory; no answer — empty string.

    Search: ask git one line, git rev-parse helper, git answer or empty.

    Args:
        cwd: the directory to ask from (a repository root or a submodule checkout
            — git figures it out itself).
        *args: arguments after `git` (`'rev-parse', 'HEAD'`).

    Returns:
        stdout without trailing whitespace; empty — git is not installed, the
        directory is not a repository, or the command returned a non-zero code.

    ⚠ A refusal is indistinguishable from an empty answer — by design: the caller
    here needs a fact ("here is the sha" / "there is no sha"), not an analysis of
    the cause. Need the cause — call `subprocess` yourself.

    ⚠ A 10 s ceiling: `git` hangs in a directory on a network share or with a
    broken index, and the project root is asked from every entry point.

    ⚠ This module ships self-contained in the wheel (stdlib only, no layer import), so the
    runner stays here; `git_.git_command` is the full-layer mirror of the same call.
    """
    try:
        done = subprocess.run(['git', *args], cwd=str(cwd), capture_output=True,
                              text=True, timeout=PROJECT_GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def _config_root_is_checkout(root) -> bool:
    """Whether `root` is a checkout root rather than an installed wheel's site-packages."""
    root = Path(root)
    if (root / 'src' / 'clacoto').is_dir():
        return True
    if ((root / 'pyproject.toml').is_file()
            and (root / 'clacoto_tools').is_dir()):
        return True
    if (root / 'project_' / 'project_.py').exists():
        return True
    if (root / 'tools' / 'dev' / 'project_' / 'project_.py').exists():
        return True
    return (root / 'clacoto_tools/path.py').is_file() and not (root / 'clacoto').is_dir()


def _config_root_env_checkout() -> Path | None:
    """The base checkout named by `CLACOTO_PATH_ROOT`, when it holds a layer checkout."""
    raw = os.environ.get('CLACOTO_PATH_ROOT', '').strip()
    if not raw:
        return None
    root = Path(raw).resolve()
    return root if _config_root_is_checkout(root) else None


def _config_root_checkout_at(file) -> Path | None:
    """The checkout root around one module file, or None when it is an installed wheel file."""
    file = Path(file).resolve()
    root = file.parents[config_root_layer_up(file)]
    return root if _config_root_is_checkout(root) else None


def _config_root_is_base_checkout(root) -> bool:
    """Whether `root` is the base checkout (it holds the core), not a tools checkout or wheel."""
    root = Path(root)
    return ((root / 'src' / 'clacoto' / 'clacoto').is_dir()
            or (root / 'project_' / 'project_.py').exists()
            or (root / 'tools' / 'dev' / 'project_' / 'project_.py').exists())


# Whether this module itself runs from a checkout: False in an installed tools wheel. An
# editable tools install is a checkout too, but not the base checkout; `CLACOTO_PATH_ROOT`
# names the base around it.
_CONFIG_ROOT_SELF_CHECKOUT = _config_root_checkout_at(__file__)
_CONFIG_ROOT_SELF_IS_BASE = bool(
    _CONFIG_ROOT_SELF_CHECKOUT and _config_root_is_base_checkout(_CONFIG_ROOT_SELF_CHECKOUT))


def _config_root_env_preferred():
    """The `CLACOTO_PATH_ROOT` checkout when it is the base around this installed tools layer."""
    env = _config_root_env_checkout()
    if env is None:
        return None
    if not _CONFIG_ROOT_SELF_IS_BASE:
        return env
    if _CONFIG_ROOT_SELF_CHECKOUT is not None and env != _CONFIG_ROOT_SELF_CHECKOUT:
        return env
    return None


def _site_packages_dirs() -> list:
    """Resolved `site-packages` directories of the running interpreter (system, venv and user)."""
    import site
    names = []
    try:
        names.extend(site.getsitepackages())
    except AttributeError:                              # a virtualenv without the global helper
        pass
    try:
        names.append(site.getusersitepackages())
    except AttributeError:
        pass
    out = []
    for name in names:
        try:
            out.append(Path(name).resolve())
        except (OSError, RuntimeError):
            continue
    return out


def _cwd_root_by_markers() -> Path | None:
    """The first ancestor of the working directory holding the project's mark.

    `.clacoto/` first (the project's own tools folder, the mark the plugin launcher
    uses), failing that `.git`. Ancestors inside `site-packages` are skipped: the
    distribution is never the project. No marker anywhere — None.
    """
    try:
        from clacoto_tools.path import clacoto_path_ancestors   # the layer's public ancestor walk, reused
    except ImportError:
        # a wheel ships no root clacoto_tools/path.py — the same six-line walk, locally
        def clacoto_path_ancestors(here):
            out = [here]
            while os.path.dirname(here) != here:
                here = os.path.dirname(here)
                out.append(here)
            return out
    cwd = Path.cwd()
    chain = [Path(one) for one in clacoto_path_ancestors(str(cwd))]
    installed = _site_packages_dirs()

    def outside_install(base: Path) -> bool:
        return not any(base == sp or sp in base.parents for sp in installed)

    for base in chain:
        if outside_install(base) and (base / CLACOTO_DIR).is_dir():
            return base
    for base in chain:
        if outside_install(base) and (base / '.git').exists():
            return base
    return None


def _project_root_from_cwd() -> Path:
    """The project root by the working directory — for an installed layer.

    The marks are the ones `_cwd_root_by_markers` knows. No marker anywhere —
    the working directory itself: with the layer installed, an arbitrary folder
    is the best candidate for the project.
    """
    return _cwd_root_by_markers() or Path.cwd()


def _project_root_by_place() -> Path:
    """The project root by the layer's place — a checkout or the former flat layer.

    The checkout is the repository around the layer (`config_root_layer_checkout`); when no
    repository surrounds it — a wheel, a flat layer — the folder above the layer, as
    ever. A working directory standing outside the checkout — a foreign interpreter
    borrowed this code by `PYTHONPATH` and runs it over someone else's project —
    is a stronger claim: the consumer found by the cwd markers wins, exactly as under
    pip. Nothing found — the checkout itself, never the borrowed-from directory.
    """
    checkout = config_root_layer_checkout(__file__)
    if checkout is None:
        return Path(__file__).resolve().parents[config_root_layer_up(__file__)].parent
    return config_root_of_checkout(checkout)


def _config_root_package_root(path: Path, git_root: Path) -> Path:
    """The nearest package marker from `path` up to `git_root`, else the git root."""
    if not (path == git_root or git_root in path.parents):
        return git_root
    candidate = path
    while True:
        if any((candidate / one).is_file() for one in CONFIG_ROOT_PACKAGE_MARKERS):
            return candidate
        if candidate == git_root or candidate.parent == candidate:
            return git_root
        candidate = candidate.parent


def _config_root_project_root(path: Path, git_root: Path) -> Path:
    """The nearest project marker from `path` up to `git_root`, else the git root."""
    if not (path == git_root or git_root in path.parents):
        return git_root
    candidate = path
    while True:
        if ((candidate / CONFIG_ROOT_PACKAGE_PLUGIN).is_file()
                or (candidate / CLACOTO_DIR).is_dir()):
            return candidate
        if candidate == git_root or candidate.parent == candidate:
            return git_root
        candidate = candidate.parent
