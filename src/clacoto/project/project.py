"""
Where the project root is, which Python runs in it, and with what environment.

The module answers three questions every one-off script works out again from
scratch — and gets wrong in the same way.

**Where the root is.** The root comes from the module's own location whenever that
location is inside the project: the submodule `<root>/.clacoto/core/src/clacoto/project/`
and a standalone checkout both resolve by place,
however the process was started. Walking up from the working directory is reserved for
the one case where the place says nothing about the project — a pip install, where the
layer lies in `site-packages/clacoto` and the project is wherever the process runs. That
walk is bounded by project markers (`.clacoto/`, then `.git`) and never returns a
directory inside `site-packages`, so it cannot drift into someone else's repository or
a foreign `.env` in the home directory (the trouble that led `config` to count on its
own — see its header). An explicit `CLACOTO_PROJECT_ROOT` overrides every case.

**What to run it with.** The system `python3` does not see the project's
dependencies — they live in `.venv`. Hence `ModuleNotFoundError` on the very
first import line, even though the package is installed.

**With which `PYTHONPATH`.** The root **and** `clacoto`, both at once: the
application gets them from compose, tests get them from `pyproject.toml`, and a
one-off script gets them from nowhere, so `from mysql_.mysql_ import …` fails.
The order matches production — modules load under the same names, not as second
copies (`clacoto.md`, §2).

**About checkouts.** A role works in `<root>/.claude/worktrees/<branch>` — a
separate working directory of the same repository. For Python it is a standalone
root: its own `clacoto`, symlinks to `.env` and `.venv`. But everything addressed
by *repository* rather than by directory must look at the main checkout —
`project_main_root`.

Search: where is the project root, which Python runs in the project, the project environment.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

# Layout folder names come from the layer config `project_/layout.json` (a single
# file for the whole layer, shipped next to its reader). The reader is a package neighbour
# (`project_/project_layout.py`); without it (flat checkout, layer root not on the
# path) the same defaults written below apply: the layout does not change, only the
# place where you tune it.
try:
    from clacoto.project.project_layout import project_layout
except ImportError:
    project_layout = None

_LAYOUT = (project_layout() if project_layout else
           {'dir': '.clacoto', 'core': 'core', 'tools': 'tools', 'report': 'report'})

# Ceiling for a single git question. Seconds: `rev-parse` answers instantly, but
# git in a directory on a network share or with a broken index hangs — and hangs
# the entry point that only asked where the root is.
PROJECT_GIT_TIMEOUT = 10.0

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

# The project's tools subfolder inside `.clacoto/`: `<dir>/tools/<topic>_/`. In a
# project that has not migrated the layout, topics sit directly in `.clacoto/` —
# `clacoto_tool_dirs` sees them right after the fresh root, and
# `project_.project_tools migrate` moves them.
CLACOTO_TOOLS_NAME = _LAYOUT['tools']
CLACOTO_TOOLS_DIR = f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}'

# The intermediate layout's legacy tools folder (`src` inside `.clacoto/`): walks
# read it where a project has not moved again yet, and `migrate` relocates it.
CLACOTO_SRC_LEGACY_NAME = 'src'
CLACOTO_SRC_LEGACY_DIR = f'{CLACOTO_DIR}/{CLACOTO_SRC_LEGACY_NAME}'

# The tools folder's previous home — where `.clacoto/` lived before the rename.
# Live wherever the project has not migrated yet: the layer reads it second
# everywhere, and `project_.project_tools migrate --layout` moves it.
CLACOTO_LEGACY_DIR = 'project_ai'

# Subfolders of `.clacoto/` that the layer creates for its artifacts: they are not
# tool namespaces and must not reach the inventory, search or gates — the config
# enumerates them (`report`).
CLACOTO_ARTIFACT_DIRS = (_LAYOUT['report'],)

# The legacy project tools root — what `.clacoto/` was before the move. Live
# wherever the project has not migrated yet: search roots and the entry point
# include it last, and `cct_setup` reminds about the move in one line.
PROJECT_LEGACY_TOOLS_DIR = 'src'

# The layer's directory inside the project: the submodule is `clacoto/` now, and
# used to be `py_modules/` — the name comes from this module's location, not from a
# constant: it is correct both in Clacoto's own checkout and in a submodule under
# either name. Computed after `project_layer_up` below (the src layout keeps three
# floors: `<root>/src/clacoto/project/`; a wheel has no repo root — the package
# directory itself is the layer then).

# The layer folder's name on the consumer side: the fresh layout hides the layer in
# a container — `.clacoto/core/`, next to the project's tools; `clacoto/` at the
# root was canonical, `py_modules/` before it. Search looks for all three and
# `migrate --submodule` relocates them; the walk order is this one — fresh first.
# The layer folder's name under the fresh layout (`core` inside `.clacoto/`, from
# the config): by it (plus a checkout marker inside) walks of project tools cut the
# layer off.
CLACOTO_CORE_NAME = _LAYOUT['core']
CLACOTO_SUBMODULE_HOME = f'{CLACOTO_DIR}/{CLACOTO_CORE_NAME}'
CLACOTO_SUBMODULE_DIR = 'clacoto'
PROJECT_LEGACY_SUBMODULE_DIR = 'py_modules'
CLACOTO_SUBMODULE_DIRS = (CLACOTO_SUBMODULE_HOME, CLACOTO_SUBMODULE_DIR,
                          PROJECT_LEGACY_SUBMODULE_DIR)

# The retired project entry point: `cct` lives in the plugin's `bin/` and finds the
# project itself, so `.clacoto/bin/` remains only as a migration marker — `migrate`
# and the gates clear it. The path is needed for exactly that — it must not appear
# in command texts.
CLACOTO_ENTRY = f'{CLACOTO_DIR}/bin/cct'

# Previous entry-point locations: in the legacy folder and, earlier still, in the
# `bin/` root of a non-migrated project; they are migration markers too, and
# `migrate` includes them next.
CLACOTO_LEGACY_ENTRY = f'{CLACOTO_LEGACY_DIR}/bin/project_ai'
PROJECT_LEGACY_ENTRY = 'bin/project_ai'

# Names from the former branding — kept so project code imports as before; the
# values are current ones, because the layer's paths moved with the rename.
PROJECT_AI_DIR = CLACOTO_DIR
PROJECT_AI_ENTRY = CLACOTO_ENTRY
PROJECT_AI_ARTIFACT_DIRS = CLACOTO_ARTIFACT_DIRS


def project_find_cmd() -> str:
    """The intent-search command — one you can run right here.

    ⚠ We promise bare `python` nowhere: some systems don't have it at all. Inside
    a project and from the plugin — `cct find`: the plugin's binary on PATH finds
    the project via `.clacoto/core` itself and searches the project together with
    the layer; outside a project (the Clacoto repository itself without the
    plugin) — `PYTHONPATH` and `python3`, which exists everywhere.
    """
    if _project_in_plugin() or _project_in_consumer():
        return 'cct find'
    return f'PYTHONPATH={project_layer_label()} python3 -m clacoto.tool_.tool_find'


def project_entry_shown() -> str:
    """The entry point shown in hints and run lines: `cct` — one name for all projects."""
    return 'cct'


def project_exec(module: str, *args: str) -> str:
    """A layer module invocation as a string runnable right here (the same choice as
    `project_find_cmd`: the project entry point or `PYTHONPATH=… python3 -m`)."""
    tail = (' ' + ' '.join(args)) if args else ''
    if _project_in_plugin() or _project_in_consumer():
        return f'cct {module}{tail}'
    return f'PYTHONPATH={project_layer_label()} python3 -m {module}{tail}'


def clacoto_env_value(name: str) -> str:
    """Value of a `CLACOTO_*` environment variable, falling back to the former `PROJECT_AI_*`.

    Projects that wrote `.env` under the old name keep reading the layer the way
    they used to after a submodule update: the layer checks the new name first,
    then the old one.
    """
    value = os.environ.get(name)
    if value:
        return value
    if name.startswith('CLACOTO_'):
        return os.environ.get('PROJECT_AI_' + name[len('CLACOTO_'):], '')
    return ''


def project_layer_up(path) -> int:
    """How many floors up from a layer module file to the layer root — by path tail, drive-free.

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
    return 1


# The layer root by this module's place: the checkout root (src or tools layout),
# the package directory itself in a wheel, the root in the former flat layout.
CLACOTO_MODULES_DIR = Path(__file__).resolve().parents[project_layer_up(__file__)]


def project_layer_checkout(path=None) -> Path | None:
    """The layer's checkout root by a module file's place; None — a wheel install.

    Search: layer checkout root; requirements path in a wheel; checkout-only files.

    A checkout holds the repository around the layer: `src/clacoto/` under the root
    (the former layouts — their own markers, the same ones `project_is_layer_dir`
    knows). A wheel install has no repository: `site-packages/clacoto` is the package
    itself, and the checkout-only files (requirements*.txt, docs/, hooks/, the repo
    bin/) do not ship. Callers that need those files must degrade on None — never
    point into `lib/pythonX`.

    Args:
        path: a layer module file; empty — this module's own place.

    Returns:
        Path | None: the checkout root, or None when the layer runs installed.
    """
    file = Path(__file__ if path is None else path).resolve()
    root = file.parents[project_layer_up(file)]
    if any((root / marker).exists() for marker in
           ('src/clacoto', 'clacoto_path.py', 'project_/project_.py',
            'tools/dev/project_/project_.py')):
        return root
    return None


def project_root() -> Path:
    """
    The root of the project Clacoto is attached to.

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
    layer = Path(__file__).resolve().parents[project_layer_up(__file__)]
    if layer.name == CLACOTO_CORE_NAME and layer.parent.name == CLACOTO_DIR:
        return layer.parent.parent                      # `<root>/.clacoto/core/`
    if _project_in_pip():
        return _project_root_from_cwd()                 # installed layer — the project is by cwd
    return _project_root_by_place()                     # a checkout or the flat layer — by place, by cwd if borrowed


def clacoto_submodule_dirs(root=None) -> list:
    """
    The layer folders under the given root that exist on disk: `.clacoto/core/`,
    `clacoto/`, `py_modules/` — in that order (fresh layout first).

    A single place for everyone looking for the layer at someone else's root
    (interpreter probes, run statistics, submodule state): the order is set by
    `CLACOTO_SUBMODULE_DIRS`, and the function creates no directories.

    Args:
        root: the project root; empty — `project_root()`.

    Returns:
        list[Path]: existing folders; in Clacoto's own checkout — an empty list.
    """
    base = Path(root) if root else project_root()
    return [d for d in (base / name for name in CLACOTO_SUBMODULE_DIRS) if d.is_dir()]


def project_is_layer_dir(path) -> bool:
    """Whether `path` is the shared layer's checkout, not a project's tools folder.

    Project-tool walks (`pytest .clacoto`, the inventory, `find`) cut
    `.clacoto/core/` off by this predicate: the layer is indexed once — as the
    shared one, under its own label; otherwise thousands of layer files would
    climb into the project inventory. The marker is not just the name `core` (too
    commonplace) but the name in place plus layer-checkout markers inside.

    Args:
        path: the directory the walk encountered (usually a `Path` inside a prune
            predicate).

    Returns:
        bool: True — prune this walk branch: it is the layer, judged in its own place.
    """
    path = Path(path)
    if path.name != CLACOTO_CORE_NAME or path.parent.name != CLACOTO_DIR:
        return False
    # Layer checkout marker: the previous layout had a package at the root, the
    # tools layout at the `tools/dev/` floor, the src layout at `src/clacoto/`,
    # and the root `clacoto_path.py` is the surest sign of a checkout.
    return any((path / one).exists() for one in
               ('clacoto_path.py', 'src/clacoto/project/project.py',
                'project_/project_.py', 'tools/dev/project_/project_.py'))


def project_layer_label() -> str:
    """The layer folder relative to the root, for hints: `.clacoto/core`, `clacoto`,
    `py_modules`; in Clacoto's own checkout — the folder's own name.

    Bare `CLACOTO_MODULES_DIR.name` under the fresh layout would say "core" — a
    path nothing can be found by; here it is a path you can paste into a command.
    """
    layer, root = CLACOTO_MODULES_DIR, project_root()
    if layer == root:
        return layer.name
    try:
        return str(layer.relative_to(root))
    except ValueError:                                 # layer outside the root — call it as it is
        return layer.name


def clacoto_dir(root=None, part: str = '') -> Path:
    """
    The `.clacoto/` layout folder at the project root: the `bin/` entry point, the
    `core/` layer, the project's own `src/` tools, and the layer's artifacts —
    reports, scripts and data the layer produced for this project.

    Args:
        root: the project root; empty — `project_root()`.
        part: a subfolder or file inside `.clacoto/`, e.g. 'report'.

    Returns:
        Path: `<root>/.clacoto[/part]`; the folder may not exist yet.

    ⚠ The folder name is the constant `CLACOTO_DIR`: the layer's tools and
    artifacts go here, not into hidden folders and not into the project root.
    Artifact subfolders are listed in `CLACOTO_ARTIFACT_DIRS` — they are not part
    of the tool inventory.
    """
    base = Path(root) if root else project_root()
    return base / CLACOTO_DIR / part if part else base / CLACOTO_DIR


def clacoto_tool_dirs(root=None) -> list:
    """
    The project's tool directories that exist on disk: `.clacoto/tools/`,
    `.clacoto/src/`, `.clacoto/`, `project_ai/`, `src/`.

    A single place for everyone in the layer that needs the project's namespaces:
    the dispatcher, search, the inventory and the gates. The order matters:
    `.clacoto/tools/` first — the current tools are there; `.clacoto/` next — in a
    project whose topics were not moved, its entries inside the project override
    the inherited ones, and moved ones (`src/` first) are only overridden by name
    but not lost. None of the directories at all — an empty list: a project without
    tools is not an error, it is a library.

    Args:
        root: the project root; empty — `project_root()`.

    Returns:
        list[Path]: existing directories; this function creates no directories.
    """
    base = Path(root) if root else project_root()
    dirs = [d for d in (base / CLACOTO_TOOLS_DIR,) if d.is_dir()]
    for name in (CLACOTO_SRC_LEGACY_DIR, CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                 PROJECT_LEGACY_TOOLS_DIR):
        d = base / name
        if not d.is_dir():
            continue
        if (name == CLACOTO_SRC_LEGACY_DIR and (base / CLACOTO_TOOLS_DIR).is_dir()
                and not any(d.glob('*_/'))):
            continue                                 # moved `src/`: topics already in `tools/`
        if (name == CLACOTO_DIR and any((base / one).is_dir()
                                        for one in (CLACOTO_TOOLS_DIR, CLACOTO_SRC_LEGACY_DIR))
                and not any(d.glob('*_/'))):
            continue                                 # moved `.clacoto/`: topics already in `tools/`
        if (name == CLACOTO_LEGACY_DIR and (base / CLACOTO_DIR).is_dir()
                and not any(d.glob('*_/'))):
            continue                                 # only the old entry point survived the move
        dirs.append(d)
    return dirs


def clacoto_src_leftovers(root=None) -> list:
    """Names of what sits in `.clacoto/` outside the layout: leftovers await the move to `tools/`.

    The layout leaves only `core/`, `tools/`, artifact folders and dot-files
    (`.gitignore`) in `.clacoto/`; everything else is a remnant of earlier layouts:
    the retired `bin/` entry point, the intermediate `src/`, topics one by one —
    `project_.project_tools migrate` moves them.

    Args:
        root: the project root; empty — `project_root()`.

    Returns:
        list[str]: names of `.clacoto/` children, alphabetically; no folder — an
        empty list.
    """
    base = Path(root) if root else project_root()
    keep = {CLACOTO_CORE_NAME, CLACOTO_TOOLS_NAME, *CLACOTO_ARTIFACT_DIRS}
    try:
        return sorted(e.name for e in (base / CLACOTO_DIR).iterdir()
                      if e.name not in keep and not e.name.startswith('.'))
    except OSError:
        return []


# Names from the former branding — kept so project code imports as before.
project_ai_dir = clacoto_dir
project_ai_tool_dirs = clacoto_tool_dirs


def project_layout_legacy_notice(root=None) -> str:
    """
    One line about a stale layout — for `setup` and the doctor; empty — the project is current.

    A project lives the old way too (`project_ai/`, or tools in `src/` with the
    entry point at `bin/project_ai`), but the layer remembers where that moved to
    and reminds exactly once per run — not with a saw, but with a line carrying a
    ready command. If the layer is in place (`.clacoto/core`) yet `.clacoto/` still
    holds topics outside `tools/` — or the previous entry point (`bin/`), or the
    intermediate `src/`: the layout is half-migrated, and the same line asks to move
    the rest.

    Args:
        root: the project root; empty — `project_root()`.

    Returns:
        str: a `⚠ …` line with the move command, or '' — nothing to remind about.
    """
    base = Path(root) if root else project_root()
    fresh = (base / CLACOTO_SUBMODULE_HOME).is_dir() or (base / CLACOTO_ENTRY).is_file()
    if fresh:
        if clacoto_src_leftovers(base):
            return (f'⚠ stale layout: {CLACOTO_DIR}/<topic>_/ and former folders → '
                    f'{CLACOTO_TOOLS_DIR}/ — project_.project_tools migrate')
        return ''                                    # layer and topics in place — project is current
    if (base / CLACOTO_LEGACY_ENTRY).is_file() or (base / CLACOTO_LEGACY_DIR).is_dir():
        return (f'⚠ stale layout: {CLACOTO_LEGACY_DIR}/ → {CLACOTO_TOOLS_DIR}/ — '
                'project_.project_tools migrate --layout')
    if (base / PROJECT_LEGACY_TOOLS_DIR).is_dir() or (base / PROJECT_LEGACY_ENTRY).is_file():
        return (f'⚠ stale layout: {PROJECT_LEGACY_TOOLS_DIR}/ and {PROJECT_LEGACY_ENTRY}'
                f' → {CLACOTO_TOOLS_DIR}/ — '
                'project_.project_tools migrate --layout --from-src')
    return ''


def project_main_root(root=None) -> Path:
    """
    The main checkout's root — the same for the project and all of its worktrees.

    Needed by everything that remembers a project by directory rather than by
    working copy. A live example: docker compose records the project name from the
    directory it was started in, so from a worktree `docker compose port <service>
    <port>` answers "service is not running" although the container is running.

    Args:
        root: someone else's checkout for which the main checkout is sought (tools
            aimed at a neighbouring project). Empty — Clacoto's own checkout.

    Returns:
        The main checkout's root; outside git — the same `root` (without an
        argument — `project_root()`).
    """
    base = Path(root) if root else project_root()
    # In an ordinary copy `--git-common-dir` returns a relative `.git`; in a
    # worktree — an absolute path to the main `.git`. Both reduce to "the
    # parent of `.git`".
    common = project_git(base, 'rev-parse', '--git-common-dir')
    if not common:
        return base

    path = Path(common)
    if not path.is_absolute():
        path = (base / path).resolve()
    return path.parent if path.name == '.git' else base


def project_python() -> Path:
    """
    The project's interpreter: from the virtual environment, when it exists.

    The search order — the active environment (`VIRTUAL_ENV`), `.venv` and `venv`
    at the root, the main checkout's `.venv`, and only then the current
    interpreter. The last step is an honest fallback, not a working one: project
    dependencies usually are not in it, and an import will fail.

    Returns:
        Path to the interpreter executable.
    """
    if _project_in_pip():
        # The layer is installed into the project's own environment: the running
        # interpreter IS that environment's python — no probe under a foreign root.
        return Path(sys.executable)
    venv = os.environ.get('VIRTUAL_ENV')
    if venv and _executable(Path(venv) / 'bin' / 'python'):
        return Path(venv) / 'bin' / 'python'

    root = project_root()
    for candidate in (root / '.venv' / 'bin' / 'python', root / 'venv' / 'bin' / 'python'):
        if _executable(candidate):
            return candidate

    # The main checkout is asked last: it costs a git run.
    candidate = project_main_root() / '.venv' / 'bin' / 'python'
    return candidate if _executable(candidate) else Path(sys.executable)


def project_env(extra: dict | None = None, strip: tuple = ()) -> dict:
    """
    The child process environment: `PYTHONPATH` with the project root and with `clacoto`.

    The inherited `PYTHONPATH` is not wiped but appended at the tail — our own
    paths must win.

    Args:
        extra: variables on top of the finished environment; values are coerced to
            strings.
        strip: names of inherited variables the child process does not get (with a
            trailing `*` — a whole prefix). Without it foreign noise beats the
            project: `config` reads `.env` without `override`, so whatever already
            arrived in `os.environ` can no longer be displaced from `.env`.

    Returns:
        A dict ready for `subprocess(env=…)`.
    """
    root = project_root()
    layer = str(CLACOTO_MODULES_DIR)                  # submodule/checkout — where we lie ourselves
    if _project_in_pip():
        # The layer is a plain installed package (`site-packages/clacoto`); putting that
        # directory on PYTHONPATH would only re-add its `config/` shadow over the project's.
        parts = [str(root)]
    else:
        parts = [str(root)] if str(root) == layer else [str(root), layer]
    inherited = os.environ.get('PYTHONPATH')
    if inherited:
        parts.append(inherited)

    env = dict(os.environ)
    for pat in strip:
        if pat.endswith('*'):
            for k in [k for k in env if k.startswith(pat[:-1])]:
                del env[k]
        else:
            env.pop(pat, None)
    env['PYTHONPATH'] = os.pathsep.join(parts)
    if extra:
        env.update({str(key): str(value) for key, value in extra.items()})
    return env


def project_git(cwd, *args: str) -> str:
    """Ask git one line in this directory; no answer — empty string.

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
    """
    try:
        done = subprocess.run(['git', *args], cwd=str(cwd), capture_output=True,
                              text=True, timeout=PROJECT_GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def project_path_in_install(path) -> bool:
    """Whether `path` lies inside the running Python install (`sys.prefix` or a `site-packages`).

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


def project_root_of_checkout(checkout) -> Path:
    """The project a standalone Clacoto checkout serves: itself, or the consumer by the cwd.

    Search: project root for a layer clone, editable install env file, which env.local a clone reads

    The checkout runs its own code (the working directory inside it) — the checkout. A
    working directory outside it — the checkout's code is borrowed by another project
    (`PYTHONPATH`, or `pip install -e` of the clone into the consumer's venv): the
    consumer found by the cwd markers wins; nothing found — the checkout. The one rule
    for `project_root()` and for `config_base_dir` (the `.env.local` lookup): before
    2026-12-15 the latter answered «the clone» unconditionally, and an editable layer
    read the clone's `.env.local` instead of the project's.
    """
    checkout = Path(checkout)
    cwd = Path.cwd()
    if checkout == cwd or checkout in cwd.parents:
        return checkout                                 # the checkout runs its own code
    return _cwd_root_by_markers() or checkout


# ── implementation details ──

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


def _project_in_pip() -> bool:
    """The layer runs from a pip install: a wheel inside the running Python install, or an
    editable install (PEP 660) of THIS checkout — the code lives outside site-packages, but
    the distribution's `direct_url.json` names the very directory the module runs from, so
    the project is still found by cwd. A foreign checkout (the tests' fake ones) is not an
    install of itself: the URL must match the running module's own root."""
    if project_path_in_install(CLACOTO_MODULES_DIR):
        return True
    import json
    from importlib.metadata import PackageNotFoundError, distribution
    from urllib.parse import unquote, urlparse
    try:
        dist = distribution('clacoto')
    except PackageNotFoundError:
        return False
    raw = dist.read_text('direct_url.json')
    if not raw:
        return False
    try:
        url = json.loads(raw).get('url', '')
    except ValueError:
        return False
    if not url.startswith('file://'):
        return False
    source = Path(unquote(urlparse(url).path)).resolve()
    return source == Path(CLACOTO_MODULES_DIR).resolve()


def _cwd_root_by_markers() -> Path | None:
    """The first ancestor of the working directory holding the project's mark.

    `.clacoto/` first (the project's own tools folder, the mark the plugin launcher
    uses), failing that `.git`. Ancestors inside `site-packages` are skipped: the
    distribution is never the project. No marker anywhere — None.
    """
    try:
        from clacoto_path import _ancestors             # the layer's own ancestor walk, reused
    except ImportError:
        # a wheel ships no root clacoto_path.py — the same six-line walk, locally
        def _ancestors(here):
            out = [here]
            while os.path.dirname(here) != here:
                here = os.path.dirname(here)
                out.append(here)
            return out
    cwd = Path.cwd()
    chain = [Path(one) for one in _ancestors(str(cwd))]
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

    The checkout is the repository around the layer (`project_layer_checkout`); when no
    repository surrounds it — a wheel, a flat layer — the folder above the layer, as
    ever. A working directory standing outside the checkout — a foreign interpreter
    borrowed this code by `PYTHONPATH` and runs it over someone else's project —
    is a stronger claim: the consumer found by the cwd markers wins, exactly as under
    pip. Nothing found — the checkout itself, never the borrowed-from directory.
    """
    checkout = project_layer_checkout(__file__)
    if checkout is None:
        return Path(__file__).resolve().parents[project_layer_up(__file__)].parent
    return project_root_of_checkout(checkout)


def _project_in_consumer() -> bool:
    """The layer runs from a consumer project: a submodule (`.clacoto/core`) or a pip install.

    Both attach the layer to someone else's project, so the entry point is `cct` and
    the project root is the consumer's — not the layer's own folder.
    """
    return (f'/{CLACOTO_SUBMODULE_HOME}/' in CLACOTO_MODULES_DIR.as_posix() + '/'
            or _project_in_pip())


def _project_in_plugin() -> bool:
    """The layer runs from the Claude Code plugin cache: `cct` is on PATH and there is no relative path to the layer."""
    return '/.claude/plugins/' in CLACOTO_MODULES_DIR.as_posix()


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='The project root, its interpreter and environment.')
    parser.add_argument('command', choices=['root', 'main-root', 'python', 'env'],
                        help='root — the checkout root; main-root — the repository root; '
                             'python — the interpreter; env — variables for a child process')
    parser.add_argument('--only', default='',
                        help='env: only keys with these comma-separated prefixes '
                             '(values from the .env the config read)')
    args = parser.parse_args()

    if args.command == 'root':
        print(project_root())
    elif args.command == 'main-root':
        print(project_main_root())
    elif args.command == 'python':
        print(project_python())
    elif args.only:
        from clacoto.config_.config_ import config_get   # the import reads .env into os.environ
        for key in sorted(os.environ):
            if any(key.startswith(p.strip()) for p in args.only.split(',')):
                print(f'{key}={config_get(key)}')
    else:
        print(f"PYTHONPATH={project_env()['PYTHONPATH']}")
