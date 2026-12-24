"""The project's tool files: their names, the inventory over them, the scaffold that lays them out.

Search: project tool file names, inventory of the project tools, scaffold layout of clacoto files, declaration path of a tool file
Documentation: project_setup

A leaf of the project package: it imports `clacoto.project.project` (and the shared bootstrap or
config lazily, the same way the hub did) and nothing from the search floor. It exists so the
ring `project_tools` ↔ `project_setup` / `tool_find_project` / `tool_find_steps` breaks: the
setup checklist, the project search and the chain steps all read these file facts, while the
dispatcher (`project_tools_main`, `cct` itself) reads them too — before, every one of those
reads crossed into the hub and the hub reached the search floor back, closing the circle at
call time. `project_tools` keeps answering every name from here at its historical address (an
import rebind), so consumers do not change their imports.

What lives here:

* the fixed file names of a project's declarations (`PROJECT_TOOLS_NS`, `PROJECT_TOOLS_FIND_FILE`,
  `PROJECT_TOOLS_RESOLVE_FILE`, `PROJECT_TOOLS_DOCTOR_FILE`, `PROJECT_TOOLS_LOGS_FILE`,
  `PROJECT_TOOLS_REPORT_FILE`, `PROJECT_TOOLS_RELEASE_FILE`, `PROJECT_TOOLS_ENV_FILE`,
  `PROJECT_TOOLS_SERVICES_FILE`), the scaffold table and the `.gitignore`/`CLAUDE.md` marks;
* `project_files_declaration` — where a declaration file actually lies (the layouts of a
  not-yet-migrated project included), and `project_files_load` — a module by path;
* `project_files_index` — the inventory: records for every `.py` in the project's tool
  directories, built on the fly by one `ast` walk, cached per root;
* `project_files_project` and `project_files_journal_labels` — the project's name for the
  journal and the labels it may carry;
* `project_files_init` / `project_files_init_text` / `project_files_claude_update` /
  `project_files_claude_state` — the scaffold: files laid out idempotently, the report, the
  `CLAUDE.md` section;
* `project_files_class_find` — the project's search class from its declaration: a descendant
  is recognized by the name of its base, the default comes from the caller (this leaf never
  imports the search floor, or the ring it cuts would close through it).
"""
import ast
import importlib.util
import re
import sys
from functools import lru_cache
from pathlib import Path

from clacoto_tools.config_.config_root import config_root_layer_checkout
from clacoto.project.project import (CLACOTO_ARTIFACT_DIRS, CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                                     CLACOTO_MODULES_DIR, CLACOTO_SUBMODULE_HOME,
                                     CLACOTO_TOOLS_DIR, PROJECT_LEGACY_TOOLS_DIR,
                                     clacoto_env_value, clacoto_tool_dirs,
                                     project_layout_legacy_notice)

# Project infrastructure in the project's tools namespace: the search class and the rename hook
# live in `src/clacoto_/` and are looked for there; in layouts that were not moved —
# the same tail under the former roots (`.clacoto/`, `project_ai/`, `src/` — see
# `project_files_declaration`).
PROJECT_TOOLS_NS = 'clacoto_'
PROJECT_TOOLS_FIND_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_find.py'
PROJECT_TOOLS_RESOLVE_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_resolve.py'
# Declaration files for doctor, logs, report and release: the same fixed paths as find/resolve.
PROJECT_TOOLS_DOCTOR_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_doctor.py'
PROJECT_TOOLS_LOGS_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_logs.py'
PROJECT_TOOLS_REPORT_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_report.py'
PROJECT_TOOLS_RELEASE_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_release.py'
PROJECT_TOOLS_ENV_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_env.py'
PROJECT_TOOLS_SERVICES_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_services.py'
# The project name for the journal and for labels; `_PYTHON` — only in the bin and `.env.example` templates.
PROJECT_TOOLS_NAME_ENV = 'CLACOTO_NAME'
# Width of the name column — the same table the project search backend prints.
PROJECT_TOOLS_WIDTH = 20
# Package plumbing is not a tool; tests live next to the module and are not asked into the list.
PROJECT_TOOLS_SKIP = ('__init__',)
PROJECT_TOOLS_SUFFIX_SKIP = ('_test',)
# The English spelling of the layer's search line (the shared pattern matches the Russian one).
PROJECT_TOOLS_SEARCH_LINE = re.compile(r'^\s*Search:\s*(.+?)\s*\.?\s*$', re.IGNORECASE)
PROJECT_TOOLS_SUGGEST = 6        # ceiling of the "did you mean" hints
# A snapshot of the templates taken when migrate starts: in a core-only project the module runs
# from the `clacoto/` being moved, and after `git mv` the `__file__`/template path is already empty.
PROJECT_FILES_TEMPLATES: dict = {}
# The project's default search class — the hub registers it here at its own import
# (`project_tools` keeps the builder beside the dispatcher it serves). This leaf never imports
# the search floor or the hub, so the default arrives as a callable, once, at load.
PROJECT_FILES_CLASS_DEFAULT = None


def project_files_declaration(root, rel: str) -> Path:
    """The project's declaration file for a canonical path: where it actually lies.

    Search: canonical path of the declaration file, where the project declaration actually lies, resolve the declaration location

    The `PROJECT_TOOLS_*_FILE` constants give the fresh path (`tools/clacoto_/` inside
    `.clacoto/`); in a project that has not moved its layout yet, the same file lies
    directly in `.clacoto/` or under an inherited root — and under the namespace's
    former name. The variant that exists on disk is returned (of several — the
    freshest); a missing file is optional, the loader takes it in good part.

    Args:
        root: the project root; if it points inside `.clacoto/`, declarations are also
            looked for at the project root above it (see `_project_files_roots`).
        rel: the canonical declaration path (`clacoto_/clacoto_find.py` in `.clacoto/tools/`).

    Returns:
        Path: a path from the root — an existing one if any variant exists.
    """
    for base in _project_files_roots(root):
        for stem in _project_files_stems(rel):
            for name in (CLACOTO_TOOLS_DIR, CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                         PROJECT_LEGACY_TOOLS_DIR):
                for cand in _project_files_tails(stem):
                    file = base / name / cand
                    if file.is_file():
                        return file
    return Path(root) / CLACOTO_TOOLS_DIR / _project_files_stems(rel)[0]


def project_files_legacy_notice(root) -> str:
    """A reminder line about a stale layout; empty — nothing to move.

    Search: reminder line about a stale layout, nothing to move when empty, old tools layout notice

    The mechanics live in `clacoto.project.project.project_layout_legacy_notice`; here it is
    only a shorter step for setup and the doctor: a project also lives the old way, but
    it must see the line exactly once per run.
    """
    return project_layout_legacy_notice(root)


def project_files_index(root) -> list[dict]:
    """Records for every `.py` in `.clacoto/tools/*/` — no imports, one `ast`; a root or the folder itself.

    Search: index of every py in the tools folders, ast records without imports, build the inventory of project tools

    The inventory is built on the fly, so it never goes stale: a module added today
    shows up in `list` and in search the same day. Neither a missing key, nor an
    incompatible dependency, nor a neighbour's syntax error breaks the walk — reading
    a module here means reading the file. Cached per root per process: search touches
    the index at every step of the chain.

    Args:
        root: the project root (its tool directories are walked — `.clacoto/tools/`
            and, until the project migrated, the former ones) or the tools directory
            itself — the inventory is built over one and the same walk, a project has
            nothing to override its own walk with. Artifact subfolders
            (`CLACOTO_ARTIFACT_DIRS`) are not part of the walk: they are layer output,
            not tools.

    Returns:
        list[dict]: `package`, `name`, `module` (`db_.db_query`), `path`, `summary`
        (the module docstring's first line), `search` (phrases from the docstring's
        "Search: ..." lines), `runnable` (the top-level `__main__` guard — without it
        `python -m` cannot run the module), `broken` (the file did not parse). Order —
        by `module`.

    ⚠ `broken` does not mean "the module is bad" but "the file did not parse":
    syntax or encoding. Such a module is marked right in `list` so it does not vanish
    from the answer in silence.
    """
    root = Path(root)
    dirs = clacoto_tool_dirs(root) or [root]
    records: dict = {}
    for src in dirs:
        for record in _project_files_scan(
                str(src.resolve()), src.name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR)):
            records.setdefault(record['module'], record)   # .clacoto overrides the inherited one
    return list(records.values())


def project_files_project(root='.') -> str:
    """The project name for the journal and labels: `CLACOTO_NAME`, else the name in the
    project's own `.env` files, else the root folder's name.

    Search: project name for journal and labels, clacoto name or folder name, what is this project called

    The order matters: the name is read from the environment **after** the
    `config_/config_.py` layers, which load the project's `.clacoto/.env`, `.env` and
    `.env.local` at import — writing the name into `.clacoto/.env` is enough, there is
    nowhere to set it in a bin script and no reason to. An editable or pip install resolves the config base to
    the layer itself and never reads the project's `.env`, so the plain parse below keeps
    the label the same either way of running — the journal does not split one project
    between two labels. The same label writes `project=` into the journal of runs and
    searches, and `usage` filters its own by it.
    """
    name = ''
    try:
        from clacoto_tools.config_.config_ import config_get  # the import is the layer itself: .env + .env.local
        name = str(config_get(PROJECT_TOOLS_NAME_ENV) or '')
        if not name:
            name = str(config_get('PROJECT_AI_NAME') or '')   # the former `.env` label — a name too
            if name:
                from clacoto.clacoto.clacoto_alias import clacoto_alias_warn
                clacoto_alias_warn('PROJECT_AI_NAME', PROJECT_TOOLS_NAME_ENV, 'env-var')
    except Exception:  # noqa: BLE001 — no config layer (or dotenv) — bare environment
        name = clacoto_env_value(PROJECT_TOOLS_NAME_ENV)
    if name.strip():
        return name.strip()
    names = _project_files_env_names(root)
    return names[0] if names else Path(root).resolve().name


def project_files_journal_labels(project: str, root) -> set:
    """Every journal label this project may carry: the current name, the names in the project's
    own `.env` files and the root folder's name.

    Search: journal labels this project may carry, every name the project logs under, which labels find this project

    The pip migration split one project's history between two labels — the `.env` name the
    reader wrote and the folder name the Bash hook's owner logic wrote — and a project without
    a `.env` carries only the folder name. The reader counts all of them; a label that never
    appears simply matches nothing.
    """
    labels = {str(project or '').strip(), *_project_files_env_names(root), Path(root).resolve().name}
    return {label for label in labels if label}


def project_files_tools(root) -> list[dict]:
    """The project's runnable modules — what `list` shows and `find` searches.

    Search: runnable modules of the project, what list shows and find searches, inventory of project tools
    """
    return [r for r in project_files_index(root) if r['runnable'] and not r['broken']]


def project_files_load(file, name: str):
    """A project module by path: a fixed name must not settle in `sys.modules` from a foreign root.

    Search: load a project module by path, fresh module not from sys.modules, import a project file by path

    No file — None without noise (the file is optional). An error while executing — also
    None, but on stderr: a broken hook, search file or registry must not look like "the
    project did not create them".

    Args:
        file: the path to the file (`.clacoto/clacoto_/clacoto_find.py` — a path from the project root).
        name: the dot-name for the spec (`clacoto_...`); the module settles in the system
            cache under it — so the loader must give a unique name, not rely on the path.
    """
    file = Path(file)
    if not file.is_file():
        return None
    spec = importlib.util.spec_from_file_location(name, file)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 — foreign code: the dispatcher must not fall
        # The path tail: both `.clacoto/clacoto_/file.py` and `.clacoto/tools/clacoto_/file.py`
        # are visible in full, and a machine prefix is no hint.
        print(f'⚠ {"/".join(file.parts[-4:])}: {exc}', file=sys.stderr)
        return None
    return module


def project_files_class_find(root='.'):
    """The project's search class: a `ToolFindProject` descendant from `.clacoto/clacoto_/clacoto_find.py`, or the hub's default.

    Search: project search class from the declaration, subclass of the find base, which search class does the project use

    The file is loaded by path, not imported by name: the name is fixed and identical in
    every project, and the `sys.modules` cache must not substitute a class from a foreign
    root (non-migrated projects still have the file under `src/` — both roots are searched).
    A class counts as one defined in the file itself (imported names do not count) and
    constructible without arguments — that is how `tool_find_project_main` builds it. A
    broken or missing file is not an error: search proceeds with `default_cls` over the
    tool roots plus the shared layer, so a person gets a working `find`, not a traceback.

    The base class itself is not imported here: this module is the leaf both the project
    hub and the search floor read, and a top of its own back into `tool_find_project`
    would close the ring the inventory seam just opened. A descendant is recognized by
    the name of its base (`ToolFindProject` in the MRO) — the same seam as
    `project_setup`'s declaration probes; the default comes from the hub, registered once
    at load (`_project_files_class_default_register`). With no declaration class and no
    hub loaded — None: the shared floor keeps its own law (`tool_find_steps` reads this
    as "no project search", which is its documented failure-soft answer).
    """
    module = project_files_load(project_files_declaration(root, PROJECT_TOOLS_FIND_FILE),
                                f'{PROJECT_TOOLS_NS}clacoto_find')
    if module:
        for value in vars(module).values():
            if (isinstance(value, type) and value.__module__ == module.__name__
                    and _project_files_is_find_subclass(value)):
                return value()
    return PROJECT_FILES_CLASS_DEFAULT(root) if PROJECT_FILES_CLASS_DEFAULT is not None else None


# Scaffold files: a path relative to the root → a template from `src/clacoto/project/template/`; `None` — an
# empty package plumbing file. The paths are fixed: the infrastructure is the same in every
# project. The project has no entry point — the plugin puts `cct` in PATH (it finds the project by `core/`).
PROJECT_TOOLS_SCAFFOLD = {
    PROJECT_TOOLS_FIND_FILE: 'find.py.tmpl',
    f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/__init__.py': None,
    PROJECT_TOOLS_ENV_FILE: 'env.py.tmpl',
    PROJECT_TOOLS_SERVICES_FILE: 'services.py.tmpl',
    PROJECT_TOOLS_DOCTOR_FILE: 'doctor.py.tmpl',
    PROJECT_TOOLS_LOGS_FILE: 'logs.py.tmpl',
    PROJECT_TOOLS_REPORT_FILE: 'report.py.tmpl',
    PROJECT_TOOLS_RELEASE_FILE: 'release.py.tmpl',
    f'{CLACOTO_TOOLS_DIR}/hello_/hello_world.py': 'hello_world.py.tmpl',
    f'{CLACOTO_TOOLS_DIR}/hello_/hello_world_test.py': 'hello_world_test.py.tmpl',
    f'{CLACOTO_TOOLS_DIR}/hello_/__init__.py': None,
    '.env.example': 'env.example.tmpl',
    'conftest.py': 'conftest.py.tmpl',
}
# What is appended to `.gitignore`: local keys, personal recipes, the project's venv, the pytest
# cache, the local Claude Code settings (they hold this machine's absolute paths) and the search
# memory's machine-local drafts/counters stay out of git (the trusted records ARE committed).
PROJECT_TOOLS_GITIGNORE = ('.env.local', '.clacoto/.env', '.recipe/', '.venv', '__pycache__/',
                           '.claude/settings.local.json', '.clacoto/memory/local/')
# The marker of the section in `CLAUDE.md` — idempotence of the edit is checked by it, not by file name.
# ⚠ The heading of an old section, kept in the project's language: it is data matched in the
# CLAUDE.md files written before markers existed.
PROJECT_TOOLS_CLAUDE_MARK = '## Инструменты: сначала поиск'
# The section's borders: between them the layer's text, outside them the project's; the section is
# replaced whole by them (old sections without markers are found by the heading).
PROJECT_TOOLS_CLAUDE_BEGIN = '<!-- clacoto:begin -->'
PROJECT_TOOLS_CLAUDE_END = '<!-- clacoto:end -->'
# The glue line: one namespace, two homes (`.clacoto/tools/<ns>/` and the layer's `<ns>/`).
PROJECT_TOOLS_NS_GLUE = "__path__ = __import__('pkgutil').extend_path(__path__, __name__)"


def project_files_init(root='.') -> list[tuple]:
    """Unfold the project tools: search, an example, the configs — leaving our own files alone.

    Search: unfold project tools and configs, scaffold leaving own files alone, set up project tools for the first time

    No name is needed: everything laid out is found by shared paths (`.clacoto/tools/clacoto_/`),
    and the project name for the journal comes from `CLACOTO_NAME` or from the root directory.
    Idempotent: an existing file stays as it is (`skipped`) — the project may have edited it by
    hand; a file of a non-migrated project that lies under an inherited directory behaves the
    same — a new template is not layered over it. Only appendable files are edited: `.gitignore`
    gets the missing lines, and the `CLAUDE.md` section gets the layer verbatim: the layer's text
    lives between the `clacoto:begin`/`clacoto:end` markers, and a stale section (including an old
    one without markers) is replaced; outside the markers the file stays byte for byte.

    Args:
        root: the project root; by default the current directory.

    Returns:
        list[tuple]: `(path relative to the root, 'created' | 'appended' | 'skipped')`
        for every file touched, in the order of touching.
    """
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)     # the root may not exist yet — `init` from scratch
    report = []

    for rel, template in PROJECT_TOOLS_SCAFFOLD.items():
        file = root / rel
        if (file.exists() or (template or rel.startswith(f'{CLACOTO_TOOLS_DIR}/'))
                and _project_files_declaration_legacy(root, rel)):
            # our own (including under former directories) is left alone: a second copy is not needed
            report.append((rel, 'skipped'))
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        if template:
            file.write_text(_project_files_template(template).read_text(encoding='utf-8'),
                            encoding='utf-8')
        else:
            file.write_text('', encoding='utf-8')
        report.append((rel, 'created'))

    # `.env.example` already belongs to the project (Laravel: it is in .gitignore, with its own
    # secrets) — we neither edit it nor compete with it: the layer's key example goes to .clacoto/.env.example.
    if (root / '.env.example').is_file():
        rel = f'{CLACOTO_DIR}/.env.example'
        report.append((rel, _project_files_write_template(root, rel, 'env.example.tmpl')))

    # The project's machine file `.clacoto/.env`: every key with its default, mode 0600; the
    # gitignore mark below keeps it out of commits. A re-run appends missing keys, never edits.
    try:
        from clacoto_tools.config_.config_local import config_local_ensure
        created, added = config_local_ensure(root)
        report.append((f'{CLACOTO_DIR}/.env',
                       'created' if created else
                       ('updated: ' + ', '.join(added) if added else 'skipped')))
    except ImportError:  # noqa: BLE001 — without dotenv the file is the person's; the doctor reminds
        pass

    for rel, marks in (('.gitignore', PROJECT_TOOLS_GITIGNORE),):
        file = root / rel
        have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
        missing = [mark for mark in marks if mark not in have]
        if not missing:
            report.append((rel, 'skipped'))
            continue
        chunk = '\n'.join(_project_files_appended(rel, missing))
        file.write_text((have.rstrip('\n') + '\n\n' + chunk + '\n') if have else chunk + '\n',
                        encoding='utf-8')
        report.append((rel, 'appended' if have else 'created'))

    action = _project_files_core_ignore(root)    # reports stay out of commits, in silence
    if action != 'skipped':
        report.append((f'{CLACOTO_DIR}/.gitignore', action))

    report.append(('CLAUDE.md', project_files_claude_update(root)))

    # Matching namespaces: one package in the project and in the layer is glue, not a silent PYTHONPATH war.
    # A colliding name may be bare (a layer package that dropped its underscore) or trailing-underscore.
    for dir in sorted(d for src in clacoto_tool_dirs(root) for d in src.glob('*')
                      if d.is_dir() and d.name in _project_files_layer_names()):
        rel, action = project_files_init_namespace(root, dir.name)
        if action != 'skipped':           # the report holds only files really touched
            report.append((rel, action))

    return report


def project_files_claude_update(root='.', append: bool = True) -> str:
    """The tools section in `CLAUDE.md`: append it, replace a stale one, or leave it alone.

    Search: tools section in the claude md, append or replace or leave, update the tool section of claude md

    The layer's text lives between the `clacoto:begin`/`clacoto:end` markers; outside them is
    the project's text, which stays byte for byte. A section without markers (written before the
    markers existed) is found by its heading (`PROJECT_TOOLS_CLAUDE_MARK`) and runs to the next
    `## ` or to the end of the file — and it too is replaced whole.

    Args:
        root: the project root.
        append: whether to append the section where it never was (`init` — yes; `migrate` — no:
            writing half a page into a foreign `CLAUDE.md` unasked is exactly the surprise the
            owner asked not to repeat).

    Returns:
        str: 'created' | 'replaced' | 'appended' | 'skipped' — what was done to the file.
    """
    root = Path(root).resolve()
    file = root / 'CLAUDE.md'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    body = _project_files_claude_body()

    if PROJECT_TOOLS_CLAUDE_BEGIN in have and PROJECT_TOOLS_CLAUDE_END in have:
        start, end = have.index(PROJECT_TOOLS_CLAUDE_BEGIN), have.index(PROJECT_TOOLS_CLAUDE_END)
        if end >= start and have[start:end + len(PROJECT_TOOLS_CLAUDE_END)] == body:
            return 'skipped'
        file.write_text(have[:start] + body + have[end + len(PROJECT_TOOLS_CLAUDE_END):],
                        encoding='utf-8')
        return 'replaced'

    if PROJECT_TOOLS_CLAUDE_MARK in have:                  # the old format: from the heading to `## `
        start = have.index(PROJECT_TOOLS_CLAUDE_MARK)
        nxt = have.find('\n## ', start)
        head = have[:start].rstrip('\n')
        tail = have[nxt + 1:] if nxt >= 0 else ''
        file.write_text((head + '\n\n' if head else '') + body
                        + ('\n\n' + tail if tail else '\n'), encoding='utf-8')
        return 'replaced'

    if not append and have:
        return 'skipped'       # there was no section — migrate will not write one into foreign text
    chunk = body + '\n'
    file.write_text((have.rstrip('\n') + '\n\n' + chunk) if have else chunk, encoding='utf-8')
    return 'created' if not have else 'appended'


def project_files_claude_state(root='.') -> tuple:
    """The tools section in `CLAUDE.md`: (whether present, whether current) — for the doctor and setup.

    Search: is the claude md tools section present and current, tools section state for the doctor, does claude md know the tools

    Args:
        root: the project root.

    Returns:
        tuple: (bool, bool) — (the section was found, it matches the layer's template).
    """
    file = Path(root).resolve() / 'CLAUDE.md'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    body = _project_files_claude_body()
    if PROJECT_TOOLS_CLAUDE_BEGIN in have and PROJECT_TOOLS_CLAUDE_END in have:
        start, end = have.index(PROJECT_TOOLS_CLAUDE_BEGIN), have.index(PROJECT_TOOLS_CLAUDE_END)
        return True, end >= start and have[start:end + len(PROJECT_TOOLS_CLAUDE_END)] == body
    found = PROJECT_TOOLS_CLAUDE_MARK in have
    return found, found and body in have                   # stale text differs from the template


def project_files_init_namespace(root='.', ns: str = '') -> tuple:
    """Stitch one namespace of the project and of the layer: `pkgutil.extend_path` in `<tools root>/<ns>/__init__.py`.

    Search: stitch project and layer namespaces, extend path in the namespace init, one namespace over project and layer

    When a project has `.clacoto/tools/<ns>/` (in non-migrated ones — `.clacoto/<ns>/` or
    `src/<ns>/`) and clacoto has a `<ns>/` with the same name, `import ns_.anything` takes
    the package from the `PYTHONPATH` winner: the project does not see the layer's modules,
    the layer does not see the project's. One `extend_path` line makes the package
    two-homed and both halves stay importable. It applies to a collision only: without an
    identical name in the layer there is nothing to edit.

    Args:
        root: the project root.
        ns: the package name (`db_`); the rights are `init`'s: our own is not overwritten.

    Returns:
        tuple: `(path relative to the root, 'created' | 'appended' | 'skipped')`;
        `skipped` — no collision and no edit needed (the glue is already in the file).
    """
    try:
        from clacoto_tools.path import clacoto_path_layer_dirs
    except ImportError as exc:
        raise ImportError(
            'this operation needs a clacoto checkout: clacoto_tools.path is not part of a wheel install'
        ) from exc
    root = Path(root).resolve()
    layer = config_root_layer_checkout(__file__)
    if layer is None:
        raise ImportError(
            'this operation needs a clacoto checkout: a wheel install has no layer tree to stitch')
    if not any(d.name == ns for d in clacoto_path_layer_dirs(layer)):
        return (f'{CLACOTO_DIR}/{ns}/__init__.py', 'skipped')   # no collision — nothing to edit
    for src in clacoto_tool_dirs(root):
        file = src / ns
        if not file.is_dir():
            continue
        rel = str(file.relative_to(root)) + '/__init__.py'   # the edit belongs to the plumbing file
        init = file / '__init__.py'
        have = init.read_text(encoding='utf-8', errors='replace') if init.is_file() else ''
        if PROJECT_TOOLS_NS_GLUE in have:
            return (rel, 'skipped')                       # the glue is already in place
        if have.strip():
            init.write_text(have.rstrip('\n') + f'\n\n{PROJECT_TOOLS_NS_GLUE}\n', encoding='utf-8')
            return (rel, 'appended')                      # foreign code is left alone, an append only
        init.write_text(f'# The same package as in clacoto: modules live in both directories.\n'
                        f'{PROJECT_TOOLS_NS_GLUE}\n', encoding='utf-8')
        return (rel, 'created')
    return (f'{CLACOTO_DIR}/{ns}/__init__.py', 'skipped')


def project_files_init_text(report: list) -> str:
    """The scaffold report as text: `+` created, `~` appended, `=` skipped — one line per file.

    Search: scaffold report as text, created appended skipped lines, render the init results

    An action may carry a note after a colon (`updated: KEY, KEY`); the note goes to the
    line after `—`, so a re-run of setup says which keys it added to the machine file.
    """
    marks = {'created': '+', 'appended': '~', 'replaced': '~', 'updated': '~', 'skipped': '='}
    return '\n'.join(f'{marks.get(action.partition(":")[0], "~")} {rel}'
                     + (f' — {action}' if ':' in action else '')
                     for rel, action in report)


def _project_files_is_find_subclass(value) -> bool:
    """Whether the class descends from `ToolFindProject`, by the name in its MRO (no import of the floor)."""
    return any(getattr(base, '__name__', '') == 'ToolFindProject' for base in value.__mro__[1:])


def _project_files_roots(root) -> list:
    """Roots to look for declarations in: the given one plus the project root above it.

    Projects derive their path from the tools' `__file__` (`Path(mod.__file__).parents[2]`);
    once tools moved a floor deeper, such a root points inside `.clacoto/tools/`.
    Declarations do lie there too, but the loader expects the project root — above the
    last `.clacoto/`.
    """
    probe = Path(root)
    parts = probe.parts
    name = CLACOTO_DIR.strip('/')
    if name in parts:  # only into `.clacoto/`: foreign trees up the tree are left alone
        cut = len(parts) - 1 - parts[::-1].index(name)
        return [probe, Path(*parts[:cut])]
    return [probe]


def _project_files_stems(rel: str) -> list:
    """Declaration path tails without the root name: what to pair candidate roots with."""
    for prefix in (f'{CLACOTO_TOOLS_DIR}/', f'{CLACOTO_DIR}/', f'{CLACOTO_LEGACY_DIR}/',
                   f'{PROJECT_LEGACY_TOOLS_DIR}/'):
        if rel.startswith(prefix):
            return [rel[len(prefix):]]
    return [rel]


@lru_cache(maxsize=None)
def _project_files_scan(src: str, skip_artifacts: bool) -> tuple:
    """Walk one tools directory once per process; outward a list, so the cache is not dirty from edits."""
    from clacoto.tool_.tool_catalog import TOOL_CATALOG_SEARCH_ROW, tool_catalog_documentation

    records = []
    for file in sorted(f for pkg in _project_files_pkg_dirs(src) for f in pkg.glob('*.py')):
        if skip_artifacts and file.parent.name in CLACOTO_ARTIFACT_DIRS:
            continue                                     # layer output, not a tool
        if file.stem in PROJECT_TOOLS_SKIP or file.stem.endswith(PROJECT_TOOLS_SUFFIX_SKIP):
            continue
        record = {'package': file.parent.name, 'name': file.stem,
                  'module': f'{file.parent.name}.{file.stem}', 'path': str(file),
                  'summary': '', 'search': '', 'documentation': '',
                  'runnable': False, 'broken': False}
        try:
            tree = ast.parse(file.read_text(encoding='utf-8'))
        except (SyntaxError, ValueError, UnicodeDecodeError, OSError):
            record['broken'] = True
            records.append(record)
            continue
        doc = ast.get_docstring(tree) or ''
        for line in doc.splitlines():
            if line.strip():
                record['summary'] = line.strip()
                break
        # The "Search:" phrases are the same kind the shared layer indexes for
        # functions; a layer docstring never sees a module's docstring at all, and
        # without them a module is searched by its title only. The shared pattern knows
        # the layer's Russian phrase; the English spelling must index the same way, so
        # both match here.
        rows = [m.group(1) for line in doc.splitlines()
                if (m := TOOL_CATALOG_SEARCH_ROW.match(line) or PROJECT_TOOLS_SEARCH_LINE.match(line))]
        if rows:
            record['search'] = '; '.join(rows)
        record['documentation'] = tool_catalog_documentation(doc)
        record['runnable'] = _project_files_main_guard(tree)
        records.append(record)
    return tuple(records)


def _project_files_core_ignore(root) -> str:
    """`.clacoto/.gitignore`: one-off `report/` reports stay out of the project's commits; idempotent."""
    file = root / CLACOTO_DIR / '.gitignore'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    if 'report/' in have:
        return 'skipped'
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text((have.rstrip('\n') + '\n' if have else '') + 'report/\n', encoding='utf-8')
    return 'appended' if have else 'created'


def _project_files_declaration_legacy(root, rel: str):
    """A scaffold file outside `src/`: in the place it lay before moving deeper; none — None.

    There are three former places — directly in `.clacoto/`, the predecessor folder
    `project_ai/`, and the old root `src/` at all; everywhere the file could also lie under
    the namespace's former name (`project_ai_`) — predecessor names are enumerated by the
    same list as in
    `project_files_declaration`.
    """
    for stem in _project_files_stems(rel):
        for name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR):
            for cand in _project_files_tails(stem):
                file = Path(root) / name / cand
                if file.is_file():
                    return file
    return None


def _project_files_tails(tail: str) -> tuple:
    """The declaration file name across all layouts: the current one, then the former ones (`project_ai_`)."""
    old = tail.replace(f'{PROJECT_TOOLS_NS}', 'project_ai_')
    mixed = old.replace('project_ai_/', f'{PROJECT_TOOLS_NS}/')
    return (tail, mixed, old) if old != tail else (tail,)


def _project_files_template(name: str) -> Path:
    """The template file from `src/clacoto/project/template/`."""
    return Path(__file__).resolve().parent / 'template' / name


def _project_files_template_bytes(name: str) -> bytes:
    """The template's content: from the snapshot taken at migrate's start if the module tree already moved."""
    if name in PROJECT_FILES_TEMPLATES:
        return PROJECT_FILES_TEMPLATES[name]
    return _project_files_template(name).read_bytes()


def _project_files_claude_body() -> str:
    """The tools section for `CLAUDE.md`: a template whose layout addresses come from the config.

    The template's placeholders are `{tools}` and `{core}`: the folder names come from
    `layout.json`, so the section does not age when the layout is configured otherwise than the standard.
    """
    return (_project_files_template_bytes('claude_section.md.tmpl').decode('utf-8')
            .rstrip('\n')
            .replace('{tools}', CLACOTO_TOOLS_DIR).replace('{core}', CLACOTO_SUBMODULE_HOME))


def _project_files_write_template(root, rel: str, name: str) -> str:
    """Lay out one file from the template if it does not exist yet; return the action for the init report."""
    file = Path(root) / rel
    if file.exists():
        return 'skipped'
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(_project_files_template(name).read_text(encoding='utf-8'), encoding='utf-8')
    return 'created'


def _project_files_appended(rel: str, missing: list) -> list:
    """The appended lines: the `CLAUDE.md` section comes from the template, `.gitignore` — plain names."""
    if rel == 'CLAUDE.md':
        return [_project_files_claude_body()]
    return list(missing)


def _project_files_main_guard(tree: ast.Module) -> bool:
    """Whether the module has a top-level guard `if __name__ == '__main__':` (a run through `runpy`)."""
    for node in tree.body:
        test = node.test if isinstance(node, ast.If) else None
        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == '__name__'
                and any(isinstance(c, ast.Constant) and c.value == '__main__'
                        for c in test.comparators)):
            return True
    return False


def _project_files_layer(root) -> Path:
    """The layer directory for short names: the project's `clacoto`, otherwise the layer where this module lives."""
    local = Path(root) / 'clacoto'
    return local if local.is_dir() else CLACOTO_MODULES_DIR


def _project_files_layer_pkg_dir(layer):
    """The directory whose children are the layer's packages: `src/clacoto`, the wheel package itself, or None."""
    src = Path(layer) / 'src' / 'clacoto'
    if src.is_dir():
        return src
    if Path(layer).name == 'clacoto':
        return Path(layer)                  # a wheel install: site-packages/clacoto (PEP 420 too)
    return None


def _project_files_pkg_dirs(base, layer=False) -> list:
    """Package directories of a root or a layer; a project's tool directory lists its own children only.

    `layer=True` asks the combined layer listing (`src/clacoto` plus the installed tools
    slice). A project's `.clacoto/tools/` is not the layer: the installed tools packages
    must not leak into its inventory or name resolution.
    """
    if layer:
        roots = []
        try:
            from clacoto.tool_.tool_collections import tool_collections
            roots = [Path(row['root']) for row in tool_collections()]
        except Exception:                    # noqa: BLE001 — a broken discovery leaves the core only
            roots = []
        out = []
        for root in roots:
            try:
                out.extend(sorted((p for p in root.iterdir()
                                   if p.is_dir() and not p.name.startswith(('__', '.'))),
                                  key=lambda p: p.name))
            except OSError:
                continue
        return out or _project_files_pkg_dirs(Path(__file__).resolve().parents[1])
    try:
        dirs = sorted((p for p in Path(base).iterdir()
                       if p.is_dir() and not p.name.startswith(('__', '.'))),
                      key=lambda p: p.name)
        nested = Path(base) / 'clacoto'
        if Path(base).name == 'clacoto' and nested.is_dir():
            dirs = [d for d in dirs if d != nested]        # a wheel: the nested core flattens
            dirs.extend(sorted((p for p in nested.iterdir()
                               if p.is_dir() and not p.name.startswith(('__', '.'))),
                              key=lambda p: p.name))
        return dirs
    except OSError:
        return []


@lru_cache(maxsize=1)
def _project_files_layer_names() -> frozenset:
    """The core and collection top-level package names a project should not silently shadow."""
    names = set()
    base = _project_files_layer_pkg_dir(CLACOTO_MODULES_DIR) or CLACOTO_MODULES_DIR
    try:
        names.update(p.name for p in base.iterdir()
                     if not p.name.startswith(('__', '.'))
                     and (p.is_dir() or p.suffix == '.py'))
    except OSError:
        pass
    try:
        from clacoto.tool_.tool_collections import tool_collections
        for row in tool_collections():
            try:
                names.update(p.name for p in Path(row['root']).iterdir()
                             if p.is_dir() and not p.name.startswith(('__', '.')))
            except OSError:
                continue
    except Exception:                        # noqa: BLE001 — a broken discovery adds no names
        pass
    return frozenset(names)


def _project_files_env_names(root) -> list:
    """Names from the project's own `.env` files — a plain parse, no config layer.

    `CLACOTO_NAME` first, the legacy `PROJECT_AI_NAME` after it; the machine file
    `.clacoto/.env` wins over `.env.local`, `.env.local` — over `.env` (the dotenv
    precedence), a value one overrides stays in the list — the journal may carry it
    from before the override. A missing file, a directory or a binary — an empty list, the name
    falls to the root folder. The result feeds both the label of new records and the label set
    the reader counts (`project_files_journal_labels`)."""
    found: dict = {}
    for rel in (f'{CLACOTO_DIR}/.env', '.env.local', '.env'):
        try:
            text = (Path(root) / rel).read_text(encoding='utf-8', errors='replace')
        except (OSError, UnicodeError):
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, _, value = line.partition('=')
            key = key.strip().removeprefix('export ').strip()
            value = value.split('#', 1)[0].strip().strip('"').strip("'")
            if key in (PROJECT_TOOLS_NAME_ENV, 'PROJECT_AI_NAME') and value:
                found.setdefault(key, []).append(value)
    names: list = []
    for key in (PROJECT_TOOLS_NAME_ENV, 'PROJECT_AI_NAME'):
        for value in found.get(key, []):
            if value not in names:
                names.append(value)
                if key != PROJECT_TOOLS_NAME_ENV:
                    from clacoto.clacoto.clacoto_alias import clacoto_alias_warn
                    clacoto_alias_warn(key, PROJECT_TOOLS_NAME_ENV, 'env-var')
    return names


def _project_files_class_default_register(factory) -> None:
    """The hub hands the leaf the builder of the default search class (`(root) -> finder`).

    Search: register the default search class builder, who supplies the project finder default
    """
    global PROJECT_FILES_CLASS_DEFAULT
    PROJECT_FILES_CLASS_DEFAULT = factory

