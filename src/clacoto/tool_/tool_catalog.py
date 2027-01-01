"""
The shared-layer inventory: what is here at all — public functions and their documentation pages.

Search: layer inventory, what tools exist, public functions list, catalog cache.
Documentation: tool_find

clacoto has no registry and no entry point; a neighbouring namespace is unseen until you
look into it. The inventory is built by walking the tree; a function renamed yesterday is
visible today. The walk is slow — seconds for the whole layer — so its result is stored in a
pickle cache, **one file per root** — `~/.cache/clacoto/tool_catalog.<root hash>.pickle`; a
repeat is checked not by a walk but by one `stat` of each recorded folder and file — tens of
milliseconds. A root of the cache directory does not push another one out: a search over two
roots (the project tools and the layer) hits both from the second call, while one shared slot
thrashed between them and never hit at all. No more than `TOOL_CATALOG_CACHE_ROOTS_MAX` root
files live in the directory, the least recently used goes out. Any missing or moved stamp,
another root or another format version — the inventory is rebuilt: **a stale answer the cache
never gives**, a cache failure (no rights, broken file) — silently walk again. The cache path
is set by `TOOL_CATALOG_CACHE` (empty value or `0` — cache off; the root hash is appended to
the file name all the same), the directory of the default name — `TOOL_CATALOG_CACHE_DIR`.

Over the disk cache stands an in-process **memo for static trees**. A test suite inventories the
same checkout tree hundreds of times; between two calls of one process the tree rarely moves, and
the disk cache is off under tests by design. A root declared static (`tool_catalog_static_add`, or
the same paths through `TOOL_CATALOG_STATIC`) is therefore remembered in the process too, keyed by
the resolved tree path and verified by the same content marks as the disk file — one `stat` of each
recorded folder and file, not a walk and not a parse: an edit between calls rebuilds, so the memo,
like the cache, never answers stale. A tree whose walk can depend on what stands OUTSIDE it — a
`plugins/` floor, pruned by the enabled-plugins settings of the home — is not remembered even under
the declaration: its marks do not guarantee its answer. A tree nobody declared (a test's own tmp
layer) keeps being walked fresh on every call, exactly as before; the isolation plugin purges memo
entries keyed under the run's temp tree after every test and keeps the checkout's. `TOOL_CATALOG_MEMO=0`
switches the memo off; the command line declares nothing and changes not at all.

The inventory is the public functions of the tree. A function says "what does it do"
(`uvicorn_panel_request`); a module names its documentation page with `Documentation:` instead of a
topic row in `docs/readme.md`, and docs search reads the page heads directly.

The `[CLI]` mark is computed per function, not per module: the function is reachable from the
module's CLI — called (directly or through helpers) from the `__main__` block, or named like
one of the declared subcommands. A module with `__main__` but without calling the function
does not get this mark.

Cut at the root and not indexed: nested projects with their own `.clacoto/core` layout (the
un-migrated ones — the old entry `project_ai/bin/project_ai` or `bin/project_ai`) or project
declarations `clacoto_*` in the tools directory, — as well as artifact subfolders (`report/`)
under the tools directory (§ `tool_find_project`): both live by their own entry point, and
their docstrings in the layer inventory — only noise rising in output above the real tools.
"""
import ast
import contextvars
import hashlib
import importlib.util
import json
import os
import pickle
import re
import sys

from functools import lru_cache
from pathlib import Path

# The file is also run by path (`python3 clacoto/tool_/tool_catalog.py`). Then the file's own directory is first on the path, and a sibling namespace (`file_`) is not found at all.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto_tools.config_.config_root import config_root_layer_up
from clacoto_tools.file_.file_walk import FILE_WALK_DOT_KEEP, FILE_WALK_SKIP, file_walk
from clacoto.project.project import (CLACOTO_ARTIFACT_DIRS, CLACOTO_DIR, CLACOTO_ENTRY,
                               CLACOTO_LEGACY_DIR, CLACOTO_LEGACY_ENTRY, CLACOTO_SRC_LEGACY_DIR,
                               CLACOTO_SRC_LEGACY_NAME, CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_NAME,
                               CLACOTO_TOOLS_DIR, PROJECT_LEGACY_ENTRY,
                               PROJECT_LEGACY_TOOLS_DIR, project_is_layer_dir)
from clacoto.docs_.docs_paths import docs_paths_indexes

# The inventory root: the checkout root in a checkout, the installed package directory
# in a wheel (`site-packages/clacoto`) — never the floors above it (`lib/pythonX` would
# sweep all site-packages into the inventory).
TOOL_CATALOG_ROOT = Path(__file__).resolve().parents[config_root_layer_up(__file__)]
TOOL_CATALOG_TOPICS = docs_paths_indexes()

# A row of the «Contents» table in the docs index: | `name.md` | description |
TOOL_CATALOG_TOPIC_ROW = re.compile(r'^\|\s*`([\w./-]+\.md)`\s*\|\s*(.+?)\s*\|\s*$')

# A docstring line «Search: a, b, c» — how a person words the task; the old Russian
# marker «Ищут словами: а; б; в» is accepted equally during the transition period.
# The line is not shown in output: it is indexed by `tool_find` under a high weight.
TOOL_CATALOG_SEARCH_ROW = re.compile(
    r'^\s*(?:Ищут словами|Search):\s*(.+?)\s*\.?\s*$', re.IGNORECASE)

# A docstring line «Documentation: page» — the docs page kept in sync with the module.
TOOL_CATALOG_DOCUMENTATION_ROW = re.compile(
    r'^\s*Documentation:\s*(\S+?)\s*$', re.IGNORECASE)

# A line **resembling** the search one, but the search will not see it: «Search words —»,
# «Searching a page:», «Ищут словам:», «Ищут словами -». The strict pattern above catches
# only the correct line; this one is "around it": `tool_catalog_search_typos` counts its findings.
# So prose («Search results: 404», «ищут дольше всего:») does not become a finding, after the
# word there must come either «слов»/«words»/«phrases»/«terms» (in any case and inflection),
# or punctuation right away.
TOOL_CATALOG_SEARCH_NEAR = re.compile(
    r'^[ \t]*(?:ищ[еуы][мт]?(?:ся)?'
    r'|search(?:es|ing)?(?:[ \t]+(?:words?|phrases?|term[s]?)?)?)'
    r'[ \t]*(?:[:;]|[-–—]|\bслов)', re.IGNORECASE)

# Subcommands shown for a hit whose name matched none of them: beyond that — «+N».
TOOL_CATALOG_SUBS_SHOWN = 6

# The inventory cache on disk: a pickle file with the records and tree stamps (folders — `mtime_ns`,
# files — `(mtime_ns, size)`), one file per root — the base name plus the hash of the resolved
# root path. A search inventories two and more roots (the project tools, the layer); in a single
# shared slot the roots overwrote each other and the cache never hit. Cache validity — only
# `stat` of what was recorded, without a walk: a changed file is caught by its stamp, a new or
# deleted one under a folder — by the timestamp of the folder itself. Any cache failure (no
# rights, broken file) — silently walk again, the answer does not change.
TOOL_CATALOG_CACHE_ENV = 'TOOL_CATALOG_CACHE'            # path to the file; '' or `0` — cache off
TOOL_CATALOG_CACHE_DIR_ENV = 'TOOL_CATALOG_CACHE_DIR'    # directory for the default name (tests)
TOOL_CATALOG_CACHE_FILENAME = 'tool_catalog.pickle'
TOOL_CATALOG_CACHE_FILE = Path.home() / '.cache' / 'clacoto' / TOOL_CATALOG_CACHE_FILENAME
TOOL_CATALOG_CACHE_VERSION = 10   # cache format; editing record fields — +1
                                  # (10: per-file records beside their marks; 9: the module
                                  #  documentation page; 8: topics from both docs folders; 7: the
                                  #  module rare-by-design flag; 4: the module exit contract field;
                                  #  3: the src/clacoto layout; 2: the hooks/scripts floors)
# The exit-code contract a module declares in its docstring, the ONE parser the decisions, the
# catalog and the usage stats share. A module writes one line per kind of non-zero answer:
#   Crash codes: 70            — a traceback or an unhandled defect (also 70 and signals by default)
#   Usage codes: 1, 2          — bad arguments / a working refusal
#   No-result codes: 3         — the tool worked, the answer is empty (no row, no match)
#   Refusal codes: 5, 6        — expected "no" answers / verdicts that are not defects
# Zero is success implicitly. The line wording is English and project-neutral; no project name
# belongs in the base. A module without the lines keeps the default contract (70 / a signal is a
# crash, every other non-zero code is an expected refusal).
TOOL_CATALOG_EXIT_LINE = re.compile(
    r'\s*(crash codes|refusal codes|usage codes|no[- ]result codes|no answer codes)\s*:\s*(.*)',
    re.IGNORECASE)
TOOL_CATALOG_EXIT_KINDS = {'crash codes': 'crash', 'refusal codes': 'refusal',
                           'usage codes': 'usage', 'no-result codes': 'no_result',
                           'no result codes': 'no_result', 'no answer codes': 'no_result'}


def tool_catalog_exit_contract(doc: str) -> dict:
    """Parse a module docstring's exit-code contract into sorted code tuples by kind.

    Search: exit code contract, crash codes declaration, usage refusal codes, expected no-result codes.

    Returns only the non-empty kinds: `{'crash': (70,), 'usage': (1, 2)}`. A tool that declares
    nothing keeps the core default — 70 and signals are crashes, every other non-zero code is an
    expected refusal — so an absent key is not an empty contract, it is the default one.
    """
    found = {}
    for line in str(doc or '').splitlines():
        match = TOOL_CATALOG_EXIT_LINE.match(line)
        if not match:
            continue
        kind = TOOL_CATALOG_EXIT_KINDS[match.group(1).lower()]
        found.setdefault(kind, set()).update(int(x) for x in re.findall(r'-?\d+', match.group(2)))
    return {kind: tuple(sorted(codes)) for kind, codes in found.items() if codes}


def tool_catalog_rare_doc(doc: str) -> bool:
    """Whether a module docstring declares the tool rare by design (`Rare: …`).

    Search: rare by design declaration, module rare flag, rare alternative docstring.

    A shown-but-never-run tool is not an unused description when its docstring says it is a
    rare alternative; the decisions page uses the same parser as the catalog records.
    """
    return any(re.match(r'\s*rare\s*:', line, re.IGNORECASE)
               for line in str(doc or '').splitlines())


TOOL_CATALOG_CACHE_DIGITS = 12    # hex digits of the root hash in the file name of the slot
TOOL_CATALOG_CACHE_ROOTS_MAX = 16  # root slots in the directory; the least used goes out

# The in-process memo of the static trees: `{resolved root: payload}` with the payload in the
# SAME shape as the disk slot (`version`, `roots`, `dirs`, `files`, `entries`) — so the same
# `_cache_fresh` verifies both. A root enters the memo only when declared static
# (`tool_catalog_static_add`, `TOOL_CATALOG_STATIC`) and when its walked tree carries no
# `plugins/` floor (its pruning would read the home settings — content marks do not
# guarantee its answer). The records of the payload are the memo's own: a hit copies them
# before marking, a builder of another list never dirties the remembered inventory.
TOOL_CATALOG_MEMO_ENV = 'TOOL_CATALOG_MEMO'      # `0` — the memo off (speed only, never truth)
TOOL_CATALOG_STATIC_ENV = 'TOOL_CATALOG_STATIC'  # static roots, `os.pathsep` — separated
_STATIC_ROOTS: set = set()                       # declared roots (resolved) — see `tool_catalog_static_add`
_CATALOG_MEMO: dict = {}                         # resolved root -> payload; declared only, reset-scoped
# The per-file records handed to `_build` for an incremental walk, and the parts the walk
# produced. Context-local, so two threads building different roots do not swap them; `_build`
# keeps its two-argument signature that callers and test wrappers count.
_BUILD_PREVIOUS = contextvars.ContextVar('tool_catalog_build_previous', default=None)
_BUILD_PARTS = contextvars.ContextVar('tool_catalog_build_parts', default=None)

# Branches the inventory does not take — the rule lives in the `file_walk` prune (`_prune_branch`):
# a nested project (its own `.clacoto/core` layout; the un-migrated ones — the old entry) is searched
# by its own entry point, in the layer inventory it is a duplicate; artifact subfolders (`report/`)
# under the tools directory — a layer output, not tools.
# A nested project — by any sign of the layout or by project declarations (`clacoto_*`; the
# un-migrated ones — `project_ai_*`) in any tools directory.
# In the walk roots — the root of the layer itself: its launch files (the path bootstrap) are not tools.
TOOL_CATALOG_BOOTSTRAP = ('path.py', 'path_test.py', 'api.py', '__init__.py',
                          'sitecustomize.py', 'conftest.py')

# Layout floors in paths: `src/clacoto/`, the former `tools/<topic>/`, the package floors
# `hooks/` and `scripts/` and the plugin floor `plugins/<name>/…`. The old `harness/` and
# `plugin/` remain — lines of the old years. The walk order and the path words for the search
# are computed without them — the inventory of one tree does not depend on whether the
# packages lie flat or on floors (the same order — the same matches at equal weights).
TOOL_CATALOG_FLOOR = re.compile(r'(?<![\w.-])(?:clacoto-tools/clacoto_tools|src/clacoto(?:/clacoto)*|tools/[a-z0-9_]+|plugins/[^/]+/(?:harness|hooks|scripts)|hooks|scripts|harness|plugin)/')


def tool_catalog_namespace(where: str) -> str:
    """The namespace of a record: the package, not the layout floor.

    `src/clacoto/pkg/…`, the nested core `src/clacoto/clacoto/pkg/…`, the former
    `tools/<topic>/pkg/…`, `src/clacoto/hook_/claude_hook/…`, `scripts/claude_plugin/…` and the
    plugin floor fold into `pkg` — the map, the filters and the area affinity stay
    the same across moves. The core's own `__init__.py` belongs to `clacoto`.
    The floor words `hooks`/`scripts` fold only behind their own package: the project's
    `scripts/deploy.py` is not a floor.

    Search: namespace of a path, which package this file lives in.
    """
    parts = str(where).split('/')
    if parts and parts[0] == 'plugins' and parts[2:3] == ['harness'] and len(parts) > 3:
        parts = parts[3:]                    # plugins/<plugin>/harness/<package>/… → package and file
    if parts and parts[0] == 'plugins' and len(parts) > 4 and parts[2] in ('hooks', 'scripts'):
        parts = parts[3:]                 # plugins/<plugin>/<floor>/… → package and file
    if parts[:2] == ['src', 'clacoto'] and len(parts) > 2:
        if parts[2] == 'clacoto':
            # the nested core: `src/clacoto/clacoto/pkg/…` → pkg; the glue module → `clacoto`
            if len(parts) < 4 or parts[3] == '__init__.py':
                return 'clacoto'
            return parts[3][:-3] if parts[3].endswith('.py') else parts[3]
        if parts[2] == 'hook_' and len(parts) > 4:
            return parts[3]                        # the hooks beside their registration: `hook_/claude_hook/…`
        return parts[2]
    if parts[:2] == ['clacoto-tools', 'clacoto_tools'] and len(parts) > 2:
        return parts[2]                  # the monorepo member floor: the package lives one floor deeper
    if parts[0] == 'tools' and len(parts) > 2:
        return parts[2]
    if parts[0] in ('hooks', 'scripts') and tuple(parts[1:2]) == _NAMESPACE_FLOORS.get(parts[0]):
        return parts[1]                            # floor of the new layout: `scripts/claude_plugin/…`
    if parts[0] in ('harness', 'plugin') and len(parts) > 1:
        return parts[1]                        # the old floors — for the sake of old records
    return parts[0]


def tool_catalog_module_name(where: str, package: str = '') -> str:
    """The import address of a record's file, optionally under a collection package.

    Search: module address from a path; wheel module name fallback; src/clacoto fold.

    With `package` (a collection package such as `clacoto_tools`, or the installed core package
    `clacoto`) the relative path is prefixed by it; without it the layer's path helper answers
    and a plain wheel folds the src floor locally — the one place the fallback lives, reused by
    the stats, the journal keys and the find launch line. The monorepo member floor is cut
    first: beside the core the importable address starts at the package, not at `clacoto-tools`.
    """
    text = str(where).replace(os.sep, '/')
    if text.startswith('clacoto-tools/clacoto_tools/'):
        text = text[len('clacoto-tools/'):]     # the member floor: `clacoto_tools/pkg/f.py` remains
    if package:
        if text.startswith(f'{package}/'):
            text = text[len(package) + 1:]
        elif text.startswith(f'src/{package}/'):
            text = text[len(f'src/{package}/'):]
        if text.endswith('.py'):
            text = text[:-3]
        if text.endswith('/__init__'):
            text = text[:-len('/__init__')]
        folded = text.replace('/', '.')
        return f'{package}.{folded}' if folded else package
    # The helper is resolved once per process (`_module_name_helper`), not re-imported per
    # call: a failed import is never cached by Python, so the old per-call try re-walked every
    # path finder on every record — tens of thousands of failed imports per search in a wheel.
    helper = _module_name_helper()
    if helper is not None:
        return helper(text)
    if text.endswith('.py'):
        text = text[:-3]
    if text.startswith('src/'):
        text = text[len('src/'):]
    if text.endswith('/__init__'):
        text = text[:-len('/__init__')]
    return text.replace('/', '.')


TOOL_CATALOG_NESTED = ((CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_DIR),
                       (CLACOTO_SUBMODULE_HOME, CLACOTO_SRC_LEGACY_DIR),
                       (CLACOTO_ENTRY, CLACOTO_TOOLS_DIR),
                       (CLACOTO_ENTRY, CLACOTO_SRC_LEGACY_DIR),
                       (CLACOTO_ENTRY, CLACOTO_DIR),
                       (CLACOTO_LEGACY_ENTRY, CLACOTO_LEGACY_DIR),
                       (PROJECT_LEGACY_ENTRY, PROJECT_LEGACY_TOOLS_DIR))
TOOL_CATALOG_NESTED_SRC = ('clacoto_', 'project_ai_')  # project declaration prefixes
# The layout's plugins directory — the same name as `CLACOTO_PATH_PLUGINS` in the path bootstrap.
TOOL_CATALOG_PLUGINS = 'plugins'
# Packages folded onto the floors of the new layout: the name folding goes by them.
_NAMESPACE_FLOORS = {'hooks': ('claude_hook',), 'scripts': ('claude_plugin',)}


def tool_catalog(root=None, package: str = '') -> list[dict]:
    """The library inventory as one list — public functions and their documentation pages.

    Search: library inventory of public functions and topics, list all tools and documentation, the catalog of the layer

    Args:
        root: the clacoto root; empty — the one where this file lives.

    Returns:
        list[dict]: records with the fields `kind` (`func` or `topic`), `where` (path from
        the root), `name`, `summary` (the first line of the docstring or the index row),
        `text` (the whole docstring — for fine search), `search` (phrases from the
        «Search: …» line — how the task is worded in living words), `cli` (the function is
        executed by the module's CLI: it is called from `__main__` or named like a declared
        subcommand), `subs` (the module's declared subcommands), `imports` (libraries the
        module calls), `missing` (of them not present in this environment — by them the
        search puts a ⚠), `line`.

    ⚠ The walk parses the syntax tree, it does not import the modules: heavy dependencies
    are not loaded and the file code is not executed. The cost — only functions of the
    **module level** are visible; class methods do not land in the inventory.

    ⚠ A file with a syntax error is silently skipped: the inventory is an auxiliary thing
    and should not fall over another's unfinished edit.

    ⚠ A repeat of the same tree is taken from the disk cache (`TOOL_CATALOG_CACHE_FILE`,
    the path is set by `TOOL_CATALOG_CACHE_ENV`): before the answer the timestamps and sizes
    of the recorded folders and files are checked — only `stat`, without a walk; an edit of any
    file changes the mark, and the next call sees it — the cache does not give stale records.
    A declared-static tree is additionally taken from the in-process memo (see
    `tool_catalog_static_add`) under the same check. The cache is only an acceleration: its
    absence, a failure or a switch change the speed but not the answer. The returned list is
    new on every call; the records inside must not be changed in place — whoever needs their
    own copy of a record makes `dict(record)` (that is what `tool_find` does).

    ⚠ Only **regular** files land in the inventory: a symlink to a device or a fifo
    (`zero.py -> /dev/zero`) would be read to the end of memory, not to the end of the file.
    """
    base = Path(root) if root else TOOL_CATALOG_ROOT
    if not package and _tool_catalog_core_package(base):
        package = 'clacoto'
    return _catalog(base, package)


def tool_catalog_static_add(root) -> None:
    """Declare a tree static: its inventory may be remembered in the process between calls.

    Search: mark a tree static for the catalog memo, share a checkout inventory across tests

    The command line declares nothing and keeps walking each call from the disk cache or the
    tree; a test suite calls this once per worker for its own checkout, and the heavy
    `tool_find`/`tool_stats` cluster stops paying a fresh AST-walk per test. The declaration is
    a permission, not a promise of freshness: every later call re-checks the tree by the recorded
    `stat` marks and rebuilds on the first doubt, so an edit between tests lands in the answer.
    A tree carrying a `plugins/` floor is never remembered even under the declaration — its walk
    reads the enabled-plugins settings of the home, which no tree mark sees.

    Args:
        root: the tree to declare; resolved the same way the cache keys resolve it.
    """
    _STATIC_ROOTS.add(str(Path(root).resolve()))


def tool_catalog_covers(outer, inner) -> bool:
    """Whether the walk of the `outer` root already indexes the tree of `inner`.

    Search: root inside a root, duplicate search roots, nested root covered by the outer one.

    A root inside another root is a second inventory of the same files: the records differ
    only by the path prefix, and the search pays for it with a full second walk of the tree.
    The inner root is covered when the outer walk really reaches it — no step of the path is
    a service directory or a dot (except `.clacoto`), no branch on the way is cut by
    `_prune_branch` — and when the inner inventory has nothing outside that walk: the documentation pages are read
    from a root itself, not from a nested tree.

    Symlinks answer through the resolved paths: both roots are walked resolved in the search
    (`tool_find._roots`), and a resolved path has no symlink steps left in it.
    """
    inner_base, outer_base = Path(inner).resolve(), Path(outer).resolve()
    try:
        rel = inner_base.relative_to(outer_base)
    except ValueError:
        return False                                   # a different tree altogether
    if not rel.parts:
        return False                                   # the same path — not an inner root
    if any((inner_base / one).exists() for one in TOOL_CATALOG_TOPICS):
        return False                 # the topics of a nested root the outer walk does not see
    path = outer_base
    for part in rel.parts:
        path = path / part
        if (path.name in FILE_WALK_SKIP
                or (path.name.startswith('.') and path.name not in FILE_WALK_DOT_KEEP)
                or _prune_branch(path)):
            return False                               # the outer walk does not come here
    return True


def tool_catalog_subcommand(where: str, name: str, subs) -> str:
    """A declared subcommand with the same name as the function, or '' if there is none.

    Search: which subcommand matches a function name, declared argparse subcommands of a tool.

    Functions in this layer are named after the module (`code.md` §2.2), so argparse also
    calls them by the same name, only with `-` instead of `_`: `jira_api_issue_text` →
    `issue-text`. If the command is named differently (`branches` for `jira_api_issue_branches`)
    — '': the call graph from the `__main__` block catches it.

    Args:
        where: the module path from the root, `jira_/jira_api.py`.
        name: the function name, `jira_api_issue_text`.
        subs: the module's declared subcommands (the record's `subs` field).

    Returns:
        str: the subcommand name from `subs` or ''.
    """
    stem = Path(where).stem.rstrip('_')  # `pdf_/pdf_.py`: the prefix is `pdf_`, not `pdf__`
    forms = {name.replace('-', '_')}
    if stem and name.startswith(stem + '_'):
        forms.add(name[len(stem) + 1:].replace('-', '_'))
    return next((sub for sub in subs if sub.replace('-', '_') in forms), '')


def tool_catalog_cli_mark(record: dict) -> str:
    """The `[CLI]` mark for printing: with the exact command name or with the module's vocabulary.

    Search: cli mark for printing a catalog entry, command name or module vocabulary mark, the cli tag of a tool

    `[CLI]` means "running the module's CLI executes this function". When the function is named
    like a command — its name is shown (`[CLI: issue-text]`); when another command reaches it
    (a helper, a command with a different name) — the module's subcommands, so the mark does not
    look like an invitation to guess the name.

    Args:
        record: an inventory record (`func`; the `cli` and `subs` fields).

    Returns:
        str: the line suffix — `'  [CLI: issue-text]'`, `'  [CLI]'` or ''.
    """
    if not record.get('cli'):
        return ''

    subs = record.get('subs') or ()
    if not subs:
        return '  [CLI]'

    own = tool_catalog_subcommand(record['where'], record['name'], subs)
    if own:
        return f'  [CLI: {own}]'

    extra = len(subs) - TOOL_CATALOG_SUBS_SHOWN
    return '  [CLI: ' + ', '.join(subs[:TOOL_CATALOG_SUBS_SHOWN]) + \
        (f' +{extra}' if extra > 0 else '') + ']'


def tool_catalog_search_typos(root=None) -> list[dict]:
    """Typos in the search lines: the line looks like a marker but is not indexed.

    Checks the docstrings under the root: a line starts like a marker — with the verb
    («ищут», «ищется» — any case) or «search» — and then either «слов…» in any case,
    «words»/«phrases»/«terms», or punctuation right away, — but does not match
    `TOOL_CATALOG_SEARCH_ROW`: typed «Ищут словом:», «Search words —» or with a stray
    word in between. The ranker indexes such a line as prose, and the tool stops being
    found by its own words — silently, without a single error in the code.

    Search: a typo in the «Search:» line; the search line does not find the tool; check
    the project docstrings for search lines

    Args:
        root: the repository root — clacoto or the project tool directory
            (`.clacoto`, for un-migrated ones — `src`); empty — the one
            where this file lives.

    Returns:
        list[dict]: findings with the fields `where` (path from the root), `line` (the
        line number in the file), `text` (the line itself) and `hint`.

    ⚠ Prose that starts with «search» as an ordinary word («search results: 404»,
    «ищут дольше всего:») is **not** a finding: after the word there must come the root
    «слов»/«words»/«phrases»/«terms» or punctuation right away. A marker line with the
    correct spelling is never flagged — `TOOL_CATALOG_SEARCH_ROW` guards the correctness.

    ⚠ Looks only at docstrings and only through the syntax tree: a file that
    `ast.parse` could not, passes by, and a line in a comment is not a marker.
    """
    base = Path(root) if root else TOOL_CATALOG_ROOT
    out = []

    for path in file_walk(base, ('.py',), prune=_prune_branch):
        if not path.is_file():  # a symlink to /dev/zero or a fifo: the read never ends
            continue
        try:
            source = path.read_text(encoding='utf-8')
            tree = ast.parse(source)
        except (SyntaxError, UnicodeDecodeError, OSError, MemoryError):
            continue

        lines = source.splitlines()
        where = path.relative_to(base).as_posix()

        for node in ast.walk(tree):
            if not isinstance(node, (ast.Module, ast.FunctionDef,
                                     ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            # A docstring — a string literal as the first statement of the body; its `lineno`
            # points at the opening quotes, so the number of each line
            # is taken from the source, not from the literal's value.
            if not (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(getattr(node.body[0], 'value', None), ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                continue
            doc = node.body[0].value
            for number in range(doc.lineno, (doc.end_lineno or doc.lineno) + 1):
                line = lines[number - 1] if 0 < number <= len(lines) else ''
                if (TOOL_CATALOG_SEARCH_NEAR.match(line)
                        and not TOOL_CATALOG_SEARCH_ROW.match(line)):
                    out.append({'where': where, 'line': number,
                                'text': line.strip()[:100],
                                'hint': 'fix to "Search: phrases, comma-separated" '
                                        '(the legacy "Ищут словами: фразы; через точку с запятой" also works)'})

    return out


def tool_catalog_documentation(doc: str) -> str:
    """The page stem a module docstring names on its «Documentation:» line.

    Search: documentation page of a module, docs page line, module documentation pointer.

    Empty when the module names no page. The value is a page stem (``docs_lint``); a path
    through ``docs/tool`` and a trailing ``.md`` are accepted and normalized to the stem.
    """
    for line in str(doc or '').splitlines():
        found = TOOL_CATALOG_DOCUMENTATION_ROW.match(line)
        if not found:
            continue
        value = found.group(1).strip().strip('`').replace('\\', '/')
        if value.startswith('docs/tool/'):
            value = value[len('docs/tool/'):]
        if value.endswith('.md'):
            value = value[:-3]
        return value
    return ''


def tool_catalog_doc_line(documentation: str) -> str:
    """The «📄 <path>» line of a found tool; empty without a page.

    Search: documentation line of a tool, where the tool docs page lives, page link.

    The page is resolved to the file that exists: relative to the current directory in a
    checkout, absolute when the page lives inside an installed package. When no page is
    found, the historical `docs/tool/<page>.md` name is returned unchanged.
    """
    stem = str(documentation or '').strip().strip('`').replace('\\', '/')
    if stem.startswith('docs/tool/'):
        stem = stem[len('docs/tool/'):]
    if stem.endswith('.md'):
        stem = stem[:-3]
    if not stem:
        return ''
    page = _tool_catalog_doc_page_path(stem)
    return f'📄 {page}' if page else f'📄 docs/tool/{stem}.md'


def tool_catalog_file_documentation(path: str | Path) -> str:
    """The documentation page stem of the module in a Python file, without importing it.

    Search: documentation page of a tool file, read the module docs line from source.
    """
    try:
        source = Path(path).read_text(encoding='utf-8')
        tree = ast.parse(source)
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return ''
    return tool_catalog_documentation(ast.get_docstring(tree) or '')


def tool_catalog_module_documentation(module: str) -> str:
    """The documentation page stem of an importable module, without executing it.

    Search: documentation page of a module, tool help page, module docs pointer.
    """
    try:
        spec = importlib.util.find_spec(str(module))
    except (ImportError, ModuleNotFoundError, AttributeError, TypeError, ValueError):
        spec = None
    origin = getattr(spec, 'origin', '') or ''
    if not origin or not origin.endswith('.py'):
        loaded = sys.modules.get(str(module))
        origin = getattr(loaded, '__file__', '') or ''
    return tool_catalog_file_documentation(origin) if origin else ''


def _tool_catalog_doc_page_path(stem: str) -> str:
    """The existing docs/tool file for a page stem: relative under the current directory,
    absolute elsewhere, so the printed path opens from where it was printed."""
    name = f'{stem}.md'
    cwd = Path.cwd().resolve()
    package = Path(__file__).resolve().parents[1]
    roots = [cwd, cwd / 'clacoto-tools']
    try:
        from clacoto_tools.config_.config_root import config_root_project_root
        project = Path(config_root_project_root()).resolve()
        roots += [project, project / 'clacoto-tools']
    except Exception:                                   # noqa: BLE001 — no project root
        pass
    roots.append(package)
    if package.parent.name == 'src':
        roots.append(package.parents[1])
    try:
        origin = getattr(importlib.util.find_spec('clacoto_tools'), 'origin', '') or ''
    except (ImportError, ValueError):
        origin = ''
    if origin:
        tools = Path(origin).resolve().parent
        roots.append(tools)
        if (tools.parent / 'pyproject.toml').is_file():
            roots.append(tools.parent)
    for root in roots:
        page = root / 'docs' / 'tool' / name
        if page.is_file():
            page = page.resolve()
            return (page.relative_to(cwd) if page.is_relative_to(cwd) else page).as_posix()
    return ''


@lru_cache(maxsize=1)
def _module_name_helper():
    """The checkout's path-to-module helper, resolved once per process (or None in a wheel).

    Search: resolve the clacoto_tools.path module-name helper once, cache the bootstrap import

    The helper lives in the installed `clacoto_tools` distribution. Python never caches a
    failed import, so a per-call `try: from clacoto_tools.path …` would re-walk every path
    finder on every call — tens of thousands of failed imports per search. Whether the
    helper exists is a property of the install, not of the call: resolve it once and reuse
    the answer (the function, or None for the local fold).
    """
    try:
        from clacoto_tools.path import clacoto_path_module_name
        return clacoto_path_module_name
    except ImportError:
        return None


def _plugin_unindexed(path: Path) -> bool:
    """A `plugins/<name>` directory — a plugin the settings do not enable.

    The rule is the same as for the path layout (`clacoto_plugin_enabled`): the repository
    arrives whole with every install, and another plugin's tools must not land in the output
    where they were not enabled. A plugin is recognised by the `hooks/`, `scripts/` floors
    (the old installs — `harness/`) or by the `.claude-plugin/` manifest — a random `plugins/`
    folder deep in the tree does not fall under the rule.
    """
    if not any((path / floor).is_dir()
               for floor in ('hooks', 'scripts', 'harness', '.claude-plugin')):
        return False
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_plugin_enabled
    except ImportError:
        return False
    return not clacoto_plugin_enabled(path.name)


def _prune_branch(path: Path) -> bool:
    """Prune a branch: a nested project with its own layout,
    artifacts (`report/`) under the tools directory, a disabled plugin from `plugins/`.

    A predicate for `file_walk(prune=...)` — the `FILE_WALK_SKIP` names do not matter here:
    a demo and another project differ not by the directory name but by a sign inside it.
    The walk root is not shown to the predicate (`file_walk` does not pass it): a layout of its own
    at the walked repository does not cancel the branch.
    """
    if path.parent.name == TOOL_CATALOG_PLUGINS and _plugin_unindexed(path):
        return True             # another plugin's tools do not climb into the output
    if path.name in CLACOTO_ARTIFACT_DIRS and path.parent.name in (CLACOTO_DIR,
                                                                    CLACOTO_LEGACY_DIR):
        return True                                    # a layer output, not a tool
    if path.name == 'section_' and (path / 'tool_stats_section.py').is_file():
        return True                                    # stats section plugins are report parts
    if path.name in (CLACOTO_TOOLS_NAME, CLACOTO_SRC_LEGACY_NAME) \
            and path.parent.name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR):
        return True                          # `.clacoto/tools` is walked by its own root, not twice
    if project_is_layer_dir(path):
        return True                                    # the layer submodule: it is indexed by itself
    try:
        for entry, tools in TOOL_CATALOG_NESTED:
            if path.joinpath(*entry.split('/')).exists():
                return True
            if (path / tools).is_dir() and any(
                    next((path / tools).glob(f'{src}*'), None) is not None
                    for src in TOOL_CATALOG_NESTED_SRC):
                return True
        return False
    except OSError:                                    # the tree is unreachable — prune nothing by it
        return False


def _catalog(base: Path, package: str = '') -> list[dict]:
    """The inventory of a root reusing the previous walk: the tree is the same — the records from the memo or the cache.

    The in-process memo of a declared-static tree answers first; its payload is verified by the
    same `_cache_fresh` as a disk slot, so neither the memo nor the cache goes stale: an edit
    between calls, a moved or gone stamp — and the walk runs again. The disk cache follows; a disk
    hit is not copied into the memo — the memo remembers its own builds. A payload of the current
    version with the same root and package, whose marks moved, is reused per file: the walk
    parses only the files whose mark changed or which are new; the unchanged files come from the
    payload and the deleted ones drop out. An old or broken payload is not reused — the full walk
    answers, never an error. Any cache failure — path, rights, broken pickle — does not change
    the answer: a walk as with the cache off.
    """
    key = _memo_key(base, package)
    if key:
        remembered = _CATALOG_MEMO.get(key)
        if remembered is not None and _cache_fresh(remembered, base, package):
            # the dependency mark is set again even on a memo hit (the environment — venv,
            # paths — may have moved), and on a copy: the records of the payload belong to
            # the memo alone, the caller gets its own list of its own dicts
            return _mark_missing([dict(record) for record in remembered['entries']], base)

    path = _cache_path(base, package)
    saved = None
    if path is not None:
        saved = _cache_load(path)
        if saved is not None and _cache_fresh(saved, base, package, parts=True):
            # the slot is marked as used even on a hit: the directory of roots trims
            # by the file time — the least used root goes out, not the least rebuilt one
            _cache_touch(path)
            # the dependency mark is set again even on a hit: the tree is the same, but
            # the environment (venv, paths) may have changed — the cache does not know about it
            return _mark_missing(saved['entries'], base)

    previous = _saved_file_records(saved, base, package)
    previous_token = _BUILD_PREVIOUS.set(
        (base, package, previous) if previous is not None else None)
    parts_token = _BUILD_PARTS.set(None)
    try:
        records = _build(base, package)
        parts = _BUILD_PARTS.get()
    finally:
        _BUILD_PREVIOUS.reset(previous_token)
        _BUILD_PARTS.reset(parts_token)

    if path is not None or key:
        dirs, files = _stamps(base)
        if path is not None:
            if parts is None:
                parts = _parts_from_records(files, records)
            elif not base.is_file():
                # The marks beside the records are the ones read before the file was parsed;
                # a change after the read stays visible to the next freshness check.
                for where, part in parts.items():
                    mark = _part_mark(part)
                    if mark is not None and where in files:
                        files[where] = mark
            _cache_store(path, base, records, dirs, files, package, parts)   # into the cache — without marks: they come from the environment
        if key and not _settings_pruned_floor(dirs):
            # without marks here too, and without the caller's dicts: the memo keeps its own.
            # The payload mirrors the disk slot (`_cache_store`): `_cache_fresh` reads `roots`
            # as the plain resolved root and `package` as its own field — keying `roots` by the
            # memo address (with the `\0package` suffix) made every package-specific entry
            # read stale and rebuild on every call.
            memo_payload = {'version': TOOL_CATALOG_CACHE_VERSION,
                            'roots': [str(base.resolve())],
                            'dirs': dirs, 'files': files,
                            'entries': [dict(record) for record in records]}
            if package:
                memo_payload['package'] = package
            _CATALOG_MEMO[key] = memo_payload

    return _mark_missing(records, base)


def _memo_key(base: Path, package: str = '') -> str:
    """The memo address of the tree: declared static and the switch on — the resolved path, else ''.

    The declaration lives in `_STATIC_ROOTS` (`tool_catalog_static_add`); `TOOL_CATALOG_STATIC`
    adds roots from outside the process (`os.pathsep` — separated), `TOOL_CATALOG_MEMO=0` switches
    the memo off. Both are read at the moment of the call — otherwise a test could not swap them.
    """
    if (os.environ.get(TOOL_CATALOG_MEMO_ENV) or '').strip() == '0':
        return ''
    key = str(base.resolve())
    static = key in _STATIC_ROOTS
    if not static:
        extra = os.environ.get(TOOL_CATALOG_STATIC_ENV) or ''
        static = any(one.strip() and str(Path(one.strip()).expanduser().resolve()) == key
                     for one in extra.split(os.pathsep))
    return (key + ('\0' + package if package else '')) if static else ''


def _settings_pruned_floor(dirs: dict) -> bool:
    """Whether the walked tree carries a `plugins/` floor: its branch cut reads the home settings.

    `_plugin_unindexed` answers from the enabled-plugins settings of the home and of the project —
    those stand OUTSIDE the walked tree, and no folder or file mark of it notices their change.
    A tree with a directory under a `plugins` parent does not enter the memo even under a static
    declaration: the marks of it do not guarantee its inventory.
    """
    return any(TOOL_CATALOG_PLUGINS in rel.split('/')[:-1] for rel in dirs)


def _mark_missing(records: list[dict], base: Path) -> list[dict]:
    """The `missing` mark: which libraries of a record are not in this environment — the search is more honest.

    The check — `find_spec`: the module is not imported, only searched; the whole import tree
    — a few milliseconds. Doubt (a check error) — "present": there is no reason to scare a hit
    for nothing. Names with a trailing underscore — local namespace packages (the `clacoto`
    rule), no need to search them with foreign finders; nor anything lying in the root itself
    (`acme_/` in a project tree).
    """
    verdicts: dict[str, bool] = {}

    for record in records:
        missing = []
        for name in record.get('imports') or ():
            if name not in verdicts:
                verdicts[name] = _import_present(name, base)
            if not verdicts[name]:
                missing.append(name)
        record['missing'] = tuple(missing)

    return records


def _import_present(name: str, base: Path) -> bool:
    """Is the name imported in this environment (or is it its own, from the walk root)."""
    if name.endswith('_') or name in ('clacoto', 'clacoto_tools', 'clacoto_path'):
        # the layer's own package and namespaces; `clacoto_path` is the deprecated alias of
        # the installed `clacoto_tools.path` bootstrap and is never a missing dependency
        return True
    if name.startswith(('clacoto_tools.', 'clacoto.clacoto.')):
        return True                             # the layer's own tools/core subpackages
    try:
        if (base / name).is_dir() or (base / f'{name}.py').is_file():
            return True
        if (base / 'src' / name).is_dir():
            return True                         # the src layout: the package under src/
        return importlib.util.find_spec(name) is not None
    except (ImportError, OSError, TypeError, ValueError):
        return True                             # the check tripped — we do not scare


def _build(base: Path, package: str = '') -> list[dict]:
    """The tree walk: functions, reusing the previous per-file records when `_catalog` supplies them.

    A direct call walks the whole tree; `_catalog` hands it the reusable per-file payload of the
    root around the call, so unchanged files are taken without a parse. Keeping the two-argument
    signature means the callers and test wrappers that count builds stay unchanged.

    Search: layer inventory, tool catalog build without cache, functions of one root.
    """
    pending = _BUILD_PREVIOUS.get()
    previous = None
    if pending is not None and pending[0] == base and pending[1] == package:
        previous = pending[2]
    records, parts = _functions_parts(base, package, previous)
    _BUILD_PARTS.set(parts)
    return records


def _cache_path(base: Path, package: str = '') -> Path | None:
    """The cache slot of this root; None — the cache is off or there is nowhere to write.

    Empty path: `TOOL_CATALOG_CACHE` — a ready path to the file (empty value or `0`
    — cache off), else the directory `TOOL_CATALOG_CACHE_DIR` with the default name,
    else `TOOL_CATALOG_CACHE_FILE`. Whichever name comes out, the hash of the resolved root
    goes into it (`_cache_slot`): each root of a search keeps its own inventory, roots do not
    overwrite each other. The directory is read at the moment of the call — otherwise a test
    could not swap it for its own. Under pytest without an explicit path — None: the tests do not
    write into the home `~/.cache` (the same rule as `tool_find_journal`).
    """
    raw = os.environ.get(TOOL_CATALOG_CACHE_ENV)
    if raw is not None:
        raw = raw.strip()
        if raw in ('', '0'):
            return None                                # empty value — cache off
        if raw:
            return _cache_slot(Path(raw), base, package)
    directory = str(os.environ.get(TOOL_CATALOG_CACHE_DIR_ENV) or '').strip()
    if directory:
        return _cache_slot(Path(directory) / TOOL_CATALOG_CACHE_FILENAME, base, package)
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None                                    # the tests do not write into the home ~/.cache
    return _cache_slot(TOOL_CATALOG_CACHE_FILE, base, package)


def _cache_slot(path: Path, base: Path, package: str = '') -> Path:
    """The file name of the root: the base name plus the hash of the resolved root path.

    The hash is the address, not the guard: even at a collision a foreign root is rejected
    by the `roots` stamp of the payload (`_cache_fresh`) — a rebuild, never a stale answer.
    The old single-slot name (the base name without a hash) matches the trim pattern of
    `_cache_trim` and leaves the directory with the others.
    """
    stem, suffix = os.path.splitext(path.name)
    address = str(base.resolve()) + (('\0' + package) if package else '')
    digest = hashlib.sha256(address.encode('utf-8')).hexdigest()
    return path.with_name(f'{stem}.{digest[:TOOL_CATALOG_CACHE_DIGITS]}{suffix}')


def _cache_touch(path: Path) -> None:
    """A hit marks the slot as used: the trim of the root files keeps the living ones.

    One `utime`, the content is not rewritten; a failed touch does not change the answer.
    """
    try:
        os.utime(path, None)
    except OSError:
        pass


def _cache_trim(path: Path) -> None:
    """No more than `TOOL_CATALOG_CACHE_ROOTS_MAX` root slots live in the directory.

    "Stale" — by the file time: a hit touches its slot (`_cache_touch`), so the least recently
    used root goes out, not the least often rebuilt one. Besides the per-root names, the
    pattern catches the old single-slot file (the name without a hash): nobody reads it
    anymore, and there is no sense in its taking up room. A slot of another tool in the same
    directory is untouched — the pattern knows only the names that this cache gives out.
    """
    stem, suffix = os.path.splitext(path.name)
    stem = re.sub(rf'\.[0-9a-f]{{{TOOL_CATALOG_CACHE_DIGITS}}}$', '', stem)
    pattern = re.compile(rf'^{re.escape(stem)}'
                         rf'(?:\.[0-9a-f]{{{TOOL_CATALOG_CACHE_DIGITS}}})?{re.escape(suffix)}$')
    try:
        slots = sorted((f.stat().st_mtime_ns, f) for f in path.parent.iterdir()
                       if f.is_file() and pattern.match(f.name))
    except OSError:
        return
    for _, stale in slots[:-TOOL_CATALOG_CACHE_ROOTS_MAX]:
        try:
            stale.unlink()
        except OSError:
            pass


def _cache_fresh(saved: dict, base: Path, package: str = '', parts: bool = False) -> bool:
    """The cache is good: the version and the root are the same, every recorded stamp holds.

    The check — only `stat` of the recorded folders and files, without a walk and reading bytes:
    a changed file is caught by its stamp, a new or deleted one under a folder — by the timestamp
    of the folder itself (its directory changes mtime on any addition and deletion inside).
    A stamp gone, moved, another root or version — the cache will not be good:
    doubt is itself the reason to rebuild the inventory. `parts` asks the disk payload to carry
    the per-file records beside their marks and to have them agree with the file stamps.
    """
    if not isinstance(saved, dict):
        return False
    if saved.get('version') != TOOL_CATALOG_CACHE_VERSION:
        return False
    if saved.get('roots') != [str(base.resolve())]:
        return False
    if saved.get('package', '') != package:
        return False
    if not _records_valid(saved.get('entries')):
        return False
    dirs = saved.get('dirs')
    files = saved.get('files')
    if not isinstance(dirs, dict) or not isinstance(files, dict):
        return False
    if parts:
        file_records = saved.get('file_records')
        if not _file_records_valid(file_records):
            return False
        try:
            for rel, part in file_records.items():
                if rel in files and _part_mark(part) != _mark_pair(files[rel]):
                    return False
        except (TypeError, ValueError):
            return False
    for rel, mtime in dirs.items():
        try:
            if (base / rel).stat().st_mtime_ns != mtime:
                return False
        except (OSError, TypeError, ValueError):
            return False
    for rel, mark in files.items():
        pair = _mark_pair(mark)
        if pair is None:
            return False
        try:
            stat = (base / rel).stat()
        except (OSError, TypeError, ValueError):
            return False
        if (stat.st_mtime_ns, stat.st_size) != pair:
            return False
    return True


_RECORD_FIELDS = frozenset(('kind', 'where', 'module', 'package', 'name', 'summary', 'text',
                            'search', 'cli', 'subs', 'imports', 'exit', 'rare',
                            'documentation', 'line'))


def _mark_pair(value) -> tuple | None:
    """A file mark as `(mtime_ns, size)`, or None when the value is not one."""
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return None
    if not all(isinstance(item, int) and not isinstance(item, bool) for item in value):
        return None
    return (value[0], value[1])


def _part_mark(part) -> tuple | None:
    """The mark beside one file's records, or None when it is not a valid mark."""
    if not isinstance(part, dict):
        return None
    return _mark_pair(part.get('mark'))


def _records_valid(records) -> bool:
    """Whether a record list has the record shape the cache writes (no environment marks)."""
    if not isinstance(records, list):
        return False
    try:
        for record in records:
            if not isinstance(record, dict):
                return False
            if not _RECORD_FIELDS.issubset(record.keys()):
                return False
            if 'missing' in record:
                return False
        return True
    except (TypeError, ValueError):
        return False


def _file_records_valid(file_records) -> bool:
    """Whether the per-file map has a valid mark and record list for every file."""
    if not isinstance(file_records, dict):
        return False
    try:
        for where, part in file_records.items():
            if not isinstance(where, str) or not isinstance(part, dict):
                return False
            mark = part.get('mark')
            if mark is not None and _mark_pair(mark) is None:
                return False
            if not _records_valid(part.get('records')):
                return False
        return True
    except (TypeError, ValueError):
        return False


def _saved_file_records(saved: dict | None, base: Path, package: str = '') -> dict | None:
    """The per-file records of a payload the incremental walk may reuse; None — a full build."""
    if not isinstance(saved, dict):
        return None
    if saved.get('version') != TOOL_CATALOG_CACHE_VERSION:
        return None
    if saved.get('roots') != [str(base.resolve())]:
        return None
    if saved.get('package', '') != package:
        return None
    if not _records_valid(saved.get('entries')):
        return None
    if not isinstance(saved.get('dirs'), dict) or not isinstance(saved.get('files'), dict):
        return None
    file_records = saved.get('file_records')
    if not _file_records_valid(file_records):
        return None
    return file_records


def _parts_from_records(files: dict, records: list[dict]) -> dict:
    """Per-file records grouped by `where` for a build whose walk was replaced by a wrapper."""
    grouped: dict[str, list] = {}
    for record in records:
        if isinstance(record, dict):
            grouped.setdefault(record.get('where', ''), []).append(record)
    parts = {}
    for rel, mark in files.items():
        if isinstance(rel, str) and rel.endswith('.py'):
            parts[rel] = {'mark': _mark_pair(mark), 'records': grouped.pop(rel, [])}
    for rel, file_records in grouped.items():
        parts.setdefault(rel, {'mark': None, 'records': file_records})
    return parts


def _stamps(base: Path) -> tuple[dict, dict]:
    """Tree stamps for the cache: folders `{path: mtime_ns}` and files `{path: (mtime_ns, size)}`.

    One `os.walk` by the same rules as `file_walk` (service branches and dots —
    past, `prune` — in place), plus the topic index files of both docs folders. All walked folders are recorded —
    including the pruned ones (`_prune_branch`): the content of a pruned branch can change the pruning decision.
    Paths — from the root; a root move is caught by the `roots` check, not by these paths. An unreachable stamp is not written: the check will not find it and
    will rebuild the inventory.
    """
    dirs: dict[str, int] = {}
    files: dict[str, tuple] = {}
    if base.is_file():
        mark = _file_mark(base)
        return dirs, ({base.name: mark} if mark else files)

    for folder, subdirs, names in os.walk(base):
        _stamp_dir(dirs, base, Path(folder))
        kept = []
        for name in subdirs:
            if (name in FILE_WALK_SKIP
                    or (name.startswith('.') and name not in FILE_WALK_DOT_KEEP)):
                continue                               # a service branch: does not affect the inventory
            path = Path(folder) / name
            if _prune_branch(path):
                _stamp_dir(dirs, base, path)           # a pruned branch: the decision may flip
                continue
            kept.append(name)
        subdirs[:] = kept
        for name in names:
            if os.path.splitext(name)[1] == '.py':
                mark = _file_mark(Path(folder) / name)
                if mark:
                    files[(Path(folder) / name).relative_to(base).as_posix()] = mark

    for rel in TOOL_CATALOG_TOPICS:                    # `.md` indexes are not taken by the `.py` walk
        mark = _file_mark(base / rel)
        if mark:
            files[rel] = mark
    return dirs, files


def _stamp_dir(dirs: dict, base: Path, path: Path) -> None:
    """A folder timestamp into the cache dictionary; the path — from the root, posix."""
    try:
        dirs[path.relative_to(base).as_posix()] = path.stat().st_mtime_ns
    except (OSError, ValueError):
        pass


def _file_mark(path: Path) -> tuple | None:
    """A file stamp for the cache: `(mtime_ns, size)`; an unreachable file — None."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _cache_load(path: Path) -> dict | None:
    """The content of the cache file; None — the file is absent or broken (nothing to repair, we go around)."""
    try:
        with open(path, 'rb') as handle:
            data = pickle.load(handle)
    except (OSError, ValueError, EOFError, AttributeError, ImportError, IndexError,
            pickle.UnpicklingError, MemoryError, TypeError):
        return None

    return data if isinstance(data, dict) else None


def _cache_store(path: Path, base: Path, records: list[dict], dirs: dict, files: dict,
                 package: str = '', parts: dict | None = None) -> None:
    """Write the cache atomically: a temporary file and `os.replace` — the reader sees either
    the old file or the new one, but not a strip from the middle of the write. Parallel builders
    meanwhile do not disturb each other: the winner is the last, and the content of both is the same.
    `parts` is the per-file records beside their marks; `entries` shares the same record dicts so
    the pickle stores each record once. Any write failure is swallowed: the cache is an acceleration,
    the inventory does not depend on it.
    """
    payload = {'version': TOOL_CATALOG_CACHE_VERSION,
               'roots': [str(base.resolve())],
               'dirs': dirs, 'files': files, 'entries': records,
               'file_records': parts if parts is not None else {}}
    if package:
        payload['package'] = package
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            pickle.dump(payload, handle)
        os.replace(tmp, path)
        _cache_trim(path)                # the directory of roots holds the cap, not the whole history
    except (OSError, TypeError, pickle.PicklingError):
        try:
            os.unlink(tmp)
        except OSError:
            pass                       # the cache is an acceleration; did not write — no big deal


def _functions(base: Path, package: str = '') -> list[dict]:
    """Module-level public functions from all `*.py` under the root."""
    return _functions_parts(base, package)[0]


def _functions_parts(base: Path, package: str = '',
                      previous: dict | None = None) -> tuple[list[dict], dict]:
    """The functions of a root and per-file records beside their marks.

    When `previous` carries the per-file records of a reusable payload, a file whose mark is
    unchanged keeps its records without a parse; a changed or new file is parsed; a deleted or
    newly pruned file is absent from the current walk and drops out. Files that gave no records
    keep an empty list, so they are not parsed again while their mark holds.
    """
    out = []
    parts: dict[str, dict] = {}
    saved_parts = previous if isinstance(previous, dict) else {}
    for path in file_walk(base, ('.py',), prune=_prune_branch):
        where = path.relative_to(base).as_posix()
        mark = _file_mark(path)
        saved = saved_parts.get(where)
        if (mark is not None and isinstance(saved, dict)
                and _part_mark(saved) == mark
                and isinstance(saved.get('records'), list)):
            records = saved['records']
        else:
            records = _file_functions(path, base, package)
        parts[where] = {'mark': mark, 'records': records}
        out.extend(records)

    # the order — by the path without floors: a package moving onto a floor does not change the order of records,
    # and with it the tie-breaking of equal weights in `tool_find` (the sort is stable)
    out.sort(key=lambda record: (TOOL_CATALOG_FLOOR.sub('', record['where']), record['line']))
    return out, parts


def _file_functions(path: Path, base: Path, package: str) -> list[dict]:
    """The module-level public function records of one `*.py` file; [] when skipped or unparsable."""
    if not path.is_file():  # a symlink to /dev/zero or a fifo: the read never ends
        return []
    try:
        source = path.read_text(encoding='utf-8')
        tree = ast.parse(source)
    except (SyntaxError, UnicodeDecodeError, OSError, MemoryError):
        return []

    where = path.relative_to(base).as_posix()
    if '/' not in where and where in TOOL_CATALOG_BOOTSTRAP:
        return []                                  # the layer's path bootstrap, not a tool
    guard, subs, called, imports = _cli_map(tree, source)
    module_doc = ast.get_docstring(tree) or ''
    exit_contract = tool_catalog_exit_contract(module_doc)
    module_rare = tool_catalog_rare_doc(module_doc)
    documentation = tool_catalog_documentation(module_doc)
    out = []

    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name.startswith('_'):
            continue

        doc = (ast.get_docstring(node) or '').strip()
        # "Reachable from the CLI" — not "the module has a __main__": the function is either reached
        # from the `__main__` block or named like a declared subcommand.
        cli = guard and (node.name in called
                         or bool(tool_catalog_subcommand(where, node.name, subs)))
        out.append({
            'kind': 'func',
            'where': where,
            'module': tool_catalog_module_name(where, package),
            'package': package,
            'name': node.name,
            'summary': _summary(doc),
            'text': doc,
            'search': _search(doc),
            'cli': cli,
            'subs': subs,
            'imports': imports,
            'exit': exit_contract,
            'rare': module_rare,
            'documentation': documentation,
            'line': node.lineno,
        })
    return out


def _topics(base: Path) -> list[dict]:
    """Documentation topics — rows of the «Contents» tables of both docs indexes."""
    out = []
    for rel in TOOL_CATALOG_TOPICS:
        index = base / rel
        try:
            lines = index.read_text(encoding='utf-8').splitlines()
        except OSError:
            continue
        folder = Path(rel).parent.as_posix()

        for number, line in enumerate(lines, 1):
            found = TOOL_CATALOG_TOPIC_ROW.match(line)
            if not found:
                continue

            name, about = found.group(1), found.group(2)
            # The table header («| File | Contents |») does not fit the pattern,
            # and the separator row — fits only in the form of an empty name.
            if not name.endswith('.md'):
                continue

            out.append({
                'kind': 'topic',
                'where': f'{folder}/{name}',
                'name': name[:-3],
                'summary': about,
                'text': about,
                'search': '',
                'cli': False,
                'subs': (),
                'line': number,
            })

    return out


def _main() -> int:
    """CLI: `python3 -m tool_.tool_catalog [--kind func|topic] [--json] [--typos ROOT]`."""
    import argparse
    import json

    ap = argparse.ArgumentParser(
        description='The shared-layer inventory: public functions and their documentation pages. '
                    'Built by a tree walk; a repeat — from the cache by file fingerprints.')
    ap.add_argument('--kind', default='', choices=['', 'func', 'topic'],
                    help='only functions or only topics')
    ap.add_argument('--namespace', default='',
                    help='only this namespace (`adb_`, `image_`)')
    ap.add_argument('--cli', action='store_true',
                    help='only what the module CLI executes')
    ap.add_argument('--json', action='store_true', help='machine output')
    ap.add_argument('--typos', nargs='?', const='', default=None, metavar='ROOT',
                    help='not an inventory but a check of the «Search:» lines in docstrings; '
                         'the root — clacoto or the project .clacoto, without an argument — own; '
                         'exit code 1 — there are lines the search will not see')
    ns = ap.parse_args()

    if ns.typos is not None:
        rows = tool_catalog_search_typos(ns.typos or None)
        for row in rows:
            print(f"  {row['where']}:{row['line']}  {row['text']}")
        print(f'\nsearch lines typed with a typo: {len(rows)}' if rows
              else 'all search lines are typed correctly')
        return 1 if rows else 0

    rows = [r for r in tool_catalog()
            if (not ns.kind or r['kind'] == ns.kind)
            and (not ns.namespace or tool_catalog_namespace(r['where']) == ns.namespace)
            and (not ns.cli or r['cli'])]
    if ns.json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    for r in rows:
        mark = '🔧' if r['kind'] == 'func' else '📄'
        print(f"{mark} {r['where']}:{r['name']}{tool_catalog_cli_mark(r)}")
        if r['summary']:
            print(f"      {r['summary']}")
    print(f'\ntotal: {len(rows)}')
    return 0


def _search(doc: str) -> str:
    """Phrases from the «Search: a, b, c» line (or the legacy «Ищут словами: а; б; в»).

    The line may stand anywhere in the docstring and continue on the following
    lines up to a blank one — so the phrases are not spread into `Args` and not broken
    by a line wrap. It does not land in `summary`, because `summary` takes the first
    line. Empty — the docstring has no such line.

    Commas and semicolons both separate the phrases; they are normalized to `; ` so
    the field reads the same whichever marker the docstring uses.
    """
    lines = doc.splitlines()
    for number, line in enumerate(lines):
        found = TOOL_CATALOG_SEARCH_ROW.match(line)
        if not found:
            continue

        phrases = [found.group(1).replace(',', ';')]
        for tail in lines[number + 1:]:
            if not tail.strip() or tail.rstrip().endswith(':'):
                break
            phrases.append(tail.strip().replace(',', ';'))

        return '; '.join(phrases).rstrip('.')

    return ''


def _summary(doc: str) -> str:
    """The first line of the docstring — the one answering "why call it" (code_docstring.md §1.1)."""
    if not doc:
        return ''

    first = doc.split('\n', 1)[0].strip()
    # A docstring started on a new line after the quotes: the first line is empty.
    if not first:
        rest = doc.strip().split('\n', 1)
        first = rest[0].strip() if rest else ''

    return first


def _cli_map(tree: ast.Module, source: str = '') -> tuple:
    """The module's CLI: the `__main__` guard, subcommands, who is reached, which libraries are called.

    Reached — means called from the `if __name__ == '__main__'` block directly or through
    helpers (including private ones), transitively over the module-level functions. The names
    argparse builds on the fly (`getattr`) are invisible to the walk — `tool_catalog_subcommand`
    catches them by name.

    The library names — the top parts of all the file's `import`s, and inside function bodies too
    (`from pypdf import PdfReader` inside a function — the same module dependency).
    Wrapped in `try:` or in `if TYPE_CHECKING:` are not counted: there the dependency is
    knowingly spare, without it the module lives.

    `source` is the text the tree was parsed from: a plain substring test cuts the walk before
    it starts — a file without `add_parser` cannot name a subcommand, a file without `__main__`
    cannot carry the guard (and then no name is reached, by definition). Without the source
    the full traversal answers, as before. Imports are statements, so in a file with neither
    marker the walk descends only into statements; `add_parser` is a call inside any
    expression, so a file carrying it still gets the full walk. One traversal collects all
    four answers, carrying the spare flag down: an import inside a `try:` body or an `if
    TYPE_CHECKING:` block is spare, the rest is a dependency.
    """
    funcs = {node.name: node for node in tree.body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    subs: list[str] = []
    guard = False
    seeds: set[str] = set()
    imports: set[str] = set()
    maybe_subs = not source or 'add_parser' in source
    maybe_guard = not source or '__main__' in source
    need_expressions = maybe_subs

    stack = [(tree, False)]
    while stack:
        node, spare = stack.pop()
        if (maybe_subs and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'add_parser' and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            subs.append(node.args[0].value)
        if maybe_guard and isinstance(node, ast.If) and _main_guard(node.test):
            guard = True
            seeds |= _loads(node)
        if isinstance(node, (ast.Import, ast.ImportFrom)) and not spare \
                and getattr(node, 'level', 0) == 0:   # relative ones — own, neighbouring
            if isinstance(node, ast.Import):
                imports |= {item.name.split('.')[0] for item in node.names}
            elif node.module:
                imports.add(node.module.split('.')[0])
        if isinstance(node, ast.Try):
            for child in node.body:
                stack.append((child, True))
            for child in (*node.handlers, *node.orelse, *node.finalbody):
                stack.append((child, spare))
            continue
        child_spare = spare or (isinstance(node, ast.If) and _type_checking(node.test))
        for child in ast.iter_child_nodes(node):
            if not need_expressions and not _holds_statements(child):
                continue
            stack.append((child, child_spare))

    called: set[str] = set()
    if maybe_guard:
        stack = [name for name in seeds if name in funcs]
        while stack:
            name = stack.pop()
            if name in called:
                continue
            called.add(name)
            stack += [item for item in _loads(funcs[name])
                      if item in funcs and item not in called]

    return guard, tuple(sorted(set(subs))), called, tuple(sorted(imports))


def _holds_statements(node) -> bool:
    """Whether a node can contain imports or the main guard: statements and their holders."""
    if isinstance(node, ast.stmt):
        return True
    if isinstance(node, ast.ExceptHandler):
        return True
    match_case = getattr(ast, 'match_case', None)
    return bool(match_case and isinstance(node, match_case))


def _type_checking(test: ast.expr) -> bool:
    """The `if TYPE_CHECKING:` guard — names only for type hints, not needed at runtime."""
    return isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING'


def _main_guard(test: ast.expr) -> bool:
    """The `if __name__ == '__main__':` guard — in any order of operands and quotes."""
    return (isinstance(test, ast.Compare)
            and any(isinstance(c, ast.Constant) and c.value == '__main__'
                    for c in [test.left, *test.comparators]))


def _loads(node) -> set[str]:
    """The names the subtree uses: calls, `func=…` in add_parser, references to functions."""
    return {item.id for item in ast.walk(node) if isinstance(item, ast.Name)
            and isinstance(item.ctx, ast.Load)}


def _tool_catalog_core_package(base: Path) -> bool:
    """Whether a root is the installed regular core package directory (`site-packages/clacoto`)."""
    return (base.name == 'clacoto' and (base / 'clacoto').is_dir()
            and (base / 'tool_').is_dir())


if __name__ == '__main__':
    raise SystemExit(_main())
