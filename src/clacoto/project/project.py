"""
Which Python runs in the project, with what environment, and which entry point to name.

The layout/root half of this module moved to the tool side — `clacoto_tools.config_.config_root`
is now THE single layer/project-root resolver (the core/tools split): where the root is,
the main checkout of a worktree, the `.clacoto/` layout names. The old names stay here as
deprecated aliases re-exported from it, so a consumer importing them from this module
keeps working; new code imports `config_.config_root` directly.

**What to run it with.** The system `python3` does not see the project's
dependencies — they live in `.venv`. Hence `ModuleNotFoundError` on the very
first import line, even though the package is installed.

**With which `PYTHONPATH`.** The root **and** `clacoto`, both at once: the
application gets them from compose, tests get them from `pyproject.toml`, and a
one-off script gets them from nowhere, so `from mysql_.mysql_ import …` fails.
The order matches production — modules load under the same names, not as second
copies (`guide/clacoto.md`, §3).

**About checkouts.** A role works in `<root>/.claude/worktrees/<branch>` — a
separate working directory of the same repository. For Python it is a standalone
root: its own `clacoto`, symlinks to `.env` and `.venv`. But everything addressed
by *repository* rather than by directory must look at the main checkout —
`project_main_root` (an alias of `config_root_main_root`).

**Whose conventions a repository owes.** `project_is_clacoto` answers whether the
tree belongs to the layer's ecosystem at all: the layer's own checkout, a project
with tools on the layer, the layer vendored or named as a dependency. A check reads
it before it demands anything of the house rules; a standalone repository — one that
never asked for Clacoto — is not to be held for not importing it. The repository's
own `.clacoto/dsh.json` may state the answer outright.

Search: which Python runs in the project, the project environment, the entry point to name,
does this repository belong to clacoto.
Documentation: project_run
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

# The layout/root resolver lives on the tool side (the core/tools split).
from clacoto_tools.config_.config_root import (
    CLACOTO_ARTIFACT_DIRS, CLACOTO_CORE_NAME, CLACOTO_DIR, CLACOTO_ENTRY,
    CLACOTO_LEGACY_DIR, CLACOTO_LEGACY_ENTRY, CLACOTO_MODULES_DIR,
    CLACOTO_SRC_LEGACY_DIR, CLACOTO_SRC_LEGACY_NAME, CLACOTO_SUBMODULE_DIR,
    CLACOTO_SUBMODULE_DIRS, CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_DIR,
    CLACOTO_TOOLS_NAME, PROJECT_AI_ARTIFACT_DIRS, PROJECT_AI_DIR, PROJECT_AI_ENTRY,
    PROJECT_GIT_TIMEOUT, PROJECT_LEGACY_ENTRY, PROJECT_LEGACY_SUBMODULE_DIR,
    PROJECT_LEGACY_TOOLS_DIR,
    config_root_git, config_root_in_pip, config_root_layer_checkout,
    config_root_layer_up, config_root_main_root, config_root_project_root,
)

# The layout resolver is the tools dependency, so its own `CLACOTO_MODULES_DIR` names the
# tools package; the core's own layer root is resolved from this file the same way.
CLACOTO_MODULES_DIR = Path(__file__).resolve().parents[config_root_layer_up(__file__)]

# Deprecated aliases of the moved resolver (the core/tools split): the old names keep
# working for consumers that import them from here; new code imports config_.config_root.
project_root = config_root_project_root
project_main_root = config_root_main_root
project_layer_up = config_root_layer_up
project_layer_checkout = config_root_layer_checkout


def project_find_cmd() -> str:
    """The intent-search command — one you can run right here.

    Search: intent search command runnable here, the cct find invocation to type, how to launch the tool search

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
    """The entry point shown in hints and run lines: `cct` — one name for all projects.

    Search: entry point name shown in hints, cct as the one run command, which command do hints print
    """
    return 'cct'


def project_exec(module: str, *args: str) -> str:
    """A layer module invocation as a string runnable right here (the same choice as
    `project_find_cmd`: the project entry point or `PYTHONPATH=… python3 -m`).

    Search: layer module call as a runnable string, how to run a layer module from here, build the run line for a module

    """
    tail = (' ' + ' '.join(args)) if args else ''
    if _project_in_plugin() or _project_in_consumer():
        return f'cct {module}{tail}'
    return f'PYTHONPATH={project_layer_label()} python3 -m {module}{tail}'


def clacoto_env_value(name: str) -> str:
    """Value of a `CLACOTO_*` environment variable, falling back to the former `PROJECT_AI_*`.

    Search: clacoto env variable with the old fallback, project ai legacy name lookup, read a layer env setting

    Projects that wrote `.env` under the old name keep reading the layer the way
    they used to after a submodule update: the layer checks the new name first,
    then the old one.
    """
    value = os.environ.get(name)
    if value:
        return value
    if name.startswith('CLACOTO_'):
        old = 'PROJECT_AI_' + name[len('CLACOTO_'):]
        value = os.environ.get(old, '')
        if value:
            from clacoto.clacoto.clacoto_alias import clacoto_alias_warn
            clacoto_alias_warn(old, name, 'env-var')   # the old name supplied the value
        return value
    return ''


def clacoto_submodule_dirs(root=None) -> list:
    """
    The layer folders under the given root that exist on disk: `.clacoto/core/`,
    `clacoto/`, `py_modules/` — in that order (fresh layout first).

    Search: layer folders under a root that exist, which clacoto checkouts live here, find the core checkout directories

    A single place for everyone looking for the layer at someone else's root
    (interpreter probes, run statistics, submodule state): the order is set by
    `CLACOTO_SUBMODULE_DIRS`, and the function creates no directories.

    Args:
        root: the project root; empty — `config_root_project_root()`.

    Returns:
        list[Path]: existing folders; in Clacoto's own checkout — an empty list.
    """
    base = Path(root) if root else config_root_project_root()
    return [d for d in (base / name for name in CLACOTO_SUBMODULE_DIRS) if d.is_dir()]


def project_is_layer_dir(path) -> bool:
    """Whether `path` is the shared layer's checkout, not a project's tools folder.

    Search: is this the shared layer checkout, a layer path not a project tools folder, is this directory clacoto itself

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
    # and the former root `clacoto_path.py` is the surest sign of a checkout.
    return any((path / one).exists() for one in
               ('clacoto_path.py', 'src/clacoto/project/project.py',
                'project_/project_.py', 'tools/dev/project_/project_.py'))


# The repository's check profile: the same machine-local file whose `precheck`/`lint`/`test`
# commands `deploy_.deploy_integrate` reads. Only ONE key is read here — a boolean — so that the
# conventions question is answered in the identity layer without importing the deploy package
# (which imports this one). The commands keep their single reader; this is not a second one.
PROJECT_CLACOTO_PROFILE = f'{CLACOTO_DIR}/dsh.json'
PROJECT_CLACOTO_PROFILE_KEY = 'clacoto_conventions'

# The structural signs of the layer's OWN checkout: the current `src/` layout, the root
# launcher, and the two former floors. A tree holding any of these IS the layer — whatever its
# dependency files say. The same set `project_is_layer_dir` reads, applied to a root.
PROJECT_CLACOTO_LAYER_MARKS = ('clacoto_path.py', 'src/clacoto/project/project.py',
                               'project_/project_.py', 'tools/dev/project_/project_.py')

# The places only the layer's layout creates: a project's tools on the layer (current and
# former homes), the folder the layer's submodule is checked out into. Bare `src/`, `hooks/`,
# `data/` prove nothing — every Python repository has them — and so proves little a bare
# `.clacoto/`: that is exactly where a standalone repository keeps the profile naming ITS test
# command, and a false "belongs here" is the thing this predicate must never do to it.
PROJECT_CLACOTO_OWN_DIRS = (CLACOTO_TOOLS_DIR, CLACOTO_SRC_LEGACY_DIR, CLACOTO_SUBMODULE_HOME,
                            CLACOTO_LEGACY_DIR)

# The former submodule homes: a folder named `clacoto` or `py_modules` at the root counts only
# with the layer inside it — the names are too commonplace to carry the verdict alone.
PROJECT_CLACOTO_VENDOR_DIRS = (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)

# Where a dependency on the layer is written down: the packaging files of the tools this
# ecosystem installs with, plus `.gitmodules` — a repository carrying the layer as a submodule
# belongs here even while that submodule's folder stands empty.
PROJECT_CLACOTO_DEP_FILES = ('pyproject.toml', 'setup.py', 'setup.cfg', 'Pipfile',
                             'uv.lock', 'poetry.lock', '.gitmodules')
PROJECT_CLACOTO_DEP_GLOBS = ('requirements*.txt',)

# The layer's distribution name as a whole word: `clacoto>=0.1`, `clacoto[extra]`,
# `…/clacoto.git`, the entry-point group `clacoto.extensions` — but not `myclacoto` and not a
# module named `clacoto_notes.py`: a word character on either side keeps the token out.
PROJECT_CLACOTO_DEP_RE = re.compile(r'(?<![A-Za-z0-9_])clacoto(?![A-Za-z0-9_])')


def project_is_clacoto(root='.') -> bool:
    """Whether this repository owes the Clacoto conventions, or stands outside the ecosystem.

    Search: is this repository a clacoto project, does the repo owe the clacoto conventions,
    a standalone project without the layer, skip clacoto checks for a foreign repository

    Args:
        root: the repository root to judge; a path or a string.

    Returns:
        bool: True — the layer's own checkout, or a repository attached to it (project tools on
        the layer, the layer vendored or named as a dependency). False — a standalone repository:
        the house rules of the layer (the tool pattern, the base isolation, the env and alias
        registries, the docs blocks, the boundaries) are not owed here, and a check must not
        demand them.

    ⚠⚠ The check profile answers first: `<root>/.clacoto/dsh.json`, key `clacoto_conventions`
    (`true`/`false`), is an explicit human decision and outranks every structural sign. A key
    that is missing, unreadable, or not a boolean is NOT an answer — the structure decides. That
    is how a repository which merely mentions the word `clacoto` in a comment of its lockfile
    switches the conventions off, and how a repository that lives in an unusual layout — a layer
    checkout renamed, a vendored copy without markers — switches them on.

    ⚠ Failure-soft by construction: a missing file, an unreadable one, a broken JSON — the sign
    is simply absent. A repository is never held down by the predicate misreading the disk; the
    worst it can do here is fall back to the structural answer.

    ⚠ The signs are about ATTACHMENT to the layer, not about quality: a project with the layer
    vendored but never imported still owes the conventions, because the layer's docs, registry
    and isolation are what its own tooling reads.
    """
    stated = _project_conventions_flag(Path(root))
    if stated is not None:
        return stated

    base = Path(root)

    if any((base / one).exists() for one in PROJECT_CLACOTO_LAYER_MARKS):
        return True                                     # this repository is the layer itself
    if any((base / one).is_dir() for one in PROJECT_CLACOTO_OWN_DIRS):
        return True                                     # the layer's layout is in place
    if any(_project_has_layer_marks(base / one) for one in PROJECT_CLACOTO_VENDOR_DIRS):
        return True                                     # a vendored checkout of the layer

    return _project_names_layer(base)                   # the layer is a declared dependency


def project_code_packages(root='.') -> list:
    """The top-level import packages the repository's pyproject names and has on disk.

    Search: top-level import package directory, pyproject package discovery, code directory
    of a plain library repository.

    A repository shaped as a plain library (`pyproject.toml`, a package folder beside it, no
    `src/` or `.clacoto/`) still has code to check. The package is the top-level folder whose
    name equals the project's distribution name (normalised to an import name) or a package the
    setuptools declaration lists, and it holds `__init__.py` at the root. Nothing is invented
    from the folder list: only a name the manifest declares counts.

    Args:
        root: the repository root to read; a path or a string.

    Returns:
        list[str]: the existing package folder names, in manifest order; empty when the
        manifest is missing, unreadable or names no package folder.
    """
    base = Path(root)
    manifest = base / 'pyproject.toml'
    if not manifest.is_file():
        return []
    try:
        text = manifest.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return []
    data = _project_pyproject_parse(text)
    candidates = []
    project = data.get('project') if isinstance(data, dict) else None
    if isinstance(project, dict):
        name = project.get('name')
        if isinstance(name, str):
            candidates.append(_project_package_name(name, distribution=True))
    tool = data.get('tool') if isinstance(data, dict) else None
    setuptools = tool.get('setuptools') if isinstance(tool, dict) else None
    if isinstance(setuptools, dict):
        packages = setuptools.get('packages')
        if isinstance(packages, list):
            candidates += [_project_package_name(one) for one in packages
                           if isinstance(one, str)]
        elif isinstance(packages, dict):
            found = packages.get('find')
            if isinstance(found, dict):
                include = found.get('include') or []
                if isinstance(include, list):
                    candidates += [_project_package_name(one) for one in include
                                   if isinstance(one, str)]
    out = []
    for one in candidates:
        if not one or one in out:
            continue
        folder = base / one
        if folder.is_dir() and (folder / '__init__.py').is_file():
            out.append(one)
    return out


def project_layer_label() -> str:
    """The layer folder relative to the root, for hints: `.clacoto/core`, `clacoto`,
    `py_modules`; in Clacoto's own checkout — the folder's own name.

    Search: layer folder name for hints, clacoto core relative label, how the layer is shown in a hint

    Bare `CLACOTO_MODULES_DIR.name` under the fresh layout would say "core" — a
    path nothing can be found by; here it is a path you can paste into a command.
    """
    layer, root = CLACOTO_MODULES_DIR, config_root_project_root()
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

    Search: the dot clacoto layout folder at the root, where the entry point and config live, find the project layer directory

    Args:
        root: the project root; empty — `config_root_project_root()`.
        part: a subfolder or file inside `.clacoto/`, e.g. 'report'.

    Returns:
        Path: `<root>/.clacoto[/part]`; the folder may not exist yet.

    ⚠ The folder name is the constant `CLACOTO_DIR`: the layer's tools and
    artifacts go here, not into hidden folders and not into the project root.
    Artifact subfolders are listed in `CLACOTO_ARTIFACT_DIRS` — they are not part
    of the tool inventory.
    """
    base = Path(root) if root else config_root_project_root()
    return base / CLACOTO_DIR / part if part else base / CLACOTO_DIR


def clacoto_tool_dirs(root=None) -> list:
    """
    The project's tool directories that exist on disk: `.clacoto/tools/`,
    `.clacoto/src/`, `.clacoto/`, `project_ai/`, `src/`.

    Search: project tool directories that exist, which tools folders does this project have, list the tool roots on disk

    A single place for everyone in the layer that needs the project's namespaces:
    the dispatcher, search, the inventory and the checks. The order matters:
    `.clacoto/tools/` first — the current tools are there; `.clacoto/` next — in a
    project whose topics were not moved, its entries inside the project override
    the inherited ones, and moved ones (`src/` first) are only overridden by name
    but not lost. None of the directories at all — an empty list: a project without
    tools is not an error, it is a library.

    Args:
        root: the project root; empty — `config_root_project_root()`.

    Returns:
        list[Path]: existing directories; this function creates no directories.
    """
    base = Path(root) if root else config_root_project_root()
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

    Search: what sits in the layout outside its places, leftovers waiting for the tools move, stale files under dot clacoto

    The layout leaves only `core/`, `tools/`, artifact folders and dot-files
    (`.gitignore`) in `.clacoto/`; everything else is a remnant of earlier layouts:
    the retired `bin/` entry point, the intermediate `src/`, topics one by one —
    `cct project.project_tools migrate` moves them.

    Args:
        root: the project root; empty — `config_root_project_root()`.

    Returns:
        list[str]: names of `.clacoto/` children, alphabetically; no folder — an
        empty list.
    """
    base = Path(root) if root else config_root_project_root()
    keep = {CLACOTO_CORE_NAME, CLACOTO_TOOLS_NAME, *CLACOTO_ARTIFACT_DIRS}
    try:
        return sorted(e.name for e in (base / CLACOTO_DIR).iterdir()
                      if e.name not in keep and not e.name.startswith('.'))
    except OSError:
        return []


def project_layout_legacy_notice(root=None) -> str:
    """
    One line about a stale layout — for `setup` and the doctor; empty — the project is current.

    Search: one line about a stale layout, layout reminder for setup and doctor, does the project still use the old layout

    A project lives the old way too (`project_ai/`, or tools in `src/` with the
    entry point at `bin/project_ai`), but the layer remembers where that moved to
    and reminds exactly once per run — not with a saw, but with a line carrying a
    ready command. If the layer is in place (`.clacoto/core`) yet `.clacoto/` still
    holds topics outside `tools/` — or the previous entry point (`bin/`), or the
    intermediate `src/`: the layout is half-migrated, and the same line asks to move
    the rest.

    Args:
        root: the project root; empty — `config_root_project_root()`.

    Returns:
        str: a `⚠ …` line with the move command, or '' — nothing to remind about.
    """
    base = Path(root) if root else config_root_project_root()
    fresh = (base / CLACOTO_SUBMODULE_HOME).is_dir() or (base / CLACOTO_ENTRY).is_file()
    if fresh:
        if clacoto_src_leftovers(base):
            return (f'⚠ stale layout: {CLACOTO_DIR}/<topic>_/ and former folders → '
                    f'{CLACOTO_TOOLS_DIR}/ — cct project.project_tools migrate')
        return ''                                    # layer and topics in place — project is current
    if (base / CLACOTO_LEGACY_ENTRY).is_file() or (base / CLACOTO_LEGACY_DIR).is_dir():
        return (f'⚠ stale layout: {CLACOTO_LEGACY_DIR}/ → {CLACOTO_TOOLS_DIR}/ — '
                'cct project.project_tools migrate --layout')
    if (base / PROJECT_LEGACY_TOOLS_DIR).is_dir() or (base / PROJECT_LEGACY_ENTRY).is_file():
        return (f'⚠ stale layout: {PROJECT_LEGACY_TOOLS_DIR}/ and {PROJECT_LEGACY_ENTRY}'
                f' → {CLACOTO_TOOLS_DIR}/ — '
                'cct project.project_tools migrate --layout --from-src')
    return ''


def project_python() -> Path:
    """
    The project's interpreter: from the virtual environment, when it exists.

    Search: project interpreter, venv python, which python for project, virtual environment python.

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

    root = config_root_project_root()
    for candidate in (root / '.venv' / 'bin' / 'python', root / 'venv' / 'bin' / 'python'):
        if _executable(candidate):
            return candidate

    # The main checkout is asked last: it costs a git run.
    candidate = config_root_main_root() / '.venv' / 'bin' / 'python'
    return candidate if _executable(candidate) else Path(sys.executable)


def project_env(extra: dict | None = None, strip: tuple = ()) -> dict:
    """
    The child process environment: `PYTHONPATH` with the project root and with `clacoto`.

    Search: child process env, pythonpath for subprocess, project environment, env with clacoto path.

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
    root = config_root_project_root()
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


def _project_conventions_flag(base: Path):
    """The profile's explicit `clacoto_conventions` answer: True, False, or None — not stated."""
    try:
        raw = json.loads((base / PROJECT_CLACOTO_PROFILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None                                     # no profile, or a broken one: no answer
    value = raw.get(PROJECT_CLACOTO_PROFILE_KEY) if isinstance(raw, dict) else None

    return value if isinstance(value, bool) else None


def _project_has_layer_marks(spot: Path) -> bool:
    """Whether a vendored folder holds the layer's checkout (by its name alone it means nothing)."""
    return spot.is_dir() and any((spot / one).exists() for one in PROJECT_CLACOTO_LAYER_MARKS)


def _project_names_layer(base: Path) -> bool:
    """Whether a dependency declaration of the repository names the layer's distribution."""
    files = [base / one for one in PROJECT_CLACOTO_DEP_FILES if (base / one).is_file()]
    for pattern in PROJECT_CLACOTO_DEP_GLOBS:
        files += sorted(base.glob(pattern))

    return any(PROJECT_CLACOTO_DEP_RE.search(_project_text(one)) for one in files)


def _project_text(path: Path) -> str:
    """A declaration file as text; unreadable — empty, which is the same as "no sign"."""
    try:
        return path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''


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


def _project_pyproject_parse(text: str) -> dict:
    """Parse a pyproject manifest; absent or broken TOML is an empty manifest."""
    try:
        import tomllib
    except ImportError:                     # Python 3.10: no tomllib — no manifest answer
        return {}
    try:
        data = tomllib.loads(text)
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _project_package_name(name: str, distribution: bool = False) -> str:
    """A distribution or package-pattern name as the top-level import package word."""
    value = name.strip()
    if distribution:
        value = value.lower().replace('-', '_').replace('.', '_')
    else:
        value = value.split('*', 1)[0].split('.', 1)[0].strip().lower()
    return value if value.isidentifier() else ''


def _project_layer_is_base_checkout() -> bool:
    """The base checkout around this core is the active layer, not an installed tools wheel."""
    root = os.environ.get('CLACOTO_PATH_ROOT', '').strip()
    if not root:
        return False
    try:
        return Path(__file__).resolve().is_relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return False


def _project_in_pip() -> bool:
    """Whether the layer is installed — a base checkout around this core is not."""
    return False if _project_layer_is_base_checkout() else config_root_in_pip()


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
        print(config_root_project_root())
    elif args.command == 'main-root':
        print(config_root_main_root())
    elif args.command == 'python':
        print(project_python())
    elif args.only:
        from clacoto_tools.config_.config_ import config_get   # the import reads .env into os.environ
        for key in sorted(os.environ):
            if any(key.startswith(p.strip()) for p in args.only.split(',')):
                print(f'{key}={config_get(key)}')
    else:
        print(f"PYTHONPATH={project_env()['PYTHONPATH']}")
