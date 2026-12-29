"""
Which tests a change touches: test selection by the module dependency graph.

Search: select tests affected by a change, run only affected tests, tests by dependency
graph, test selection changed files, reverse dependency test closure, full run triggers.
Documentation: code_deps_tests

    cct code_deps_tests [--base REF] [--explain]
    cct code_deps_tests . --base master --json

The namespace graph of `code_deps` answers "who reads whom" per package; a test run
needs the finer grain — one module per file. This module builds that graph over the
same walk and the same reference shapes (`code_deps._file_refs`: module-level and lazy
imports, `importlib.import_module` names, `'clacoto.x.y'` string constants; relative
imports are resolved here on top), turns it around, and walks the reverse edges from
the changed files: the tests of every changed module plus the tests of every module
that depends on a changed one, transitively. A module's tests are its next-door
`<module>_test.py` and every test file that reaches it through the graph; test files
are graph nodes themselves, so a test importing a changed module is selected directly.

Changed DATA files (a lexicon, a `.txt`, a `.json` a module reads) seed the modules
whose string constants name them — and through them their dependents. Docstring prose
is not a reference, here as in `code_deps`.

A FULL run is forced, with the reason printed, when the change touches what the whole
suite stands on:

* any `conftest.py` — changed directly or reached through a chain of real imports
  (module-level or lazy): its fixtures load for every test. A soft string reference
  (a cache-reset name in the conftest) is not an import and forces nothing;
* pytest config or dependencies: `pyproject.toml` (it carries both `[tool.pytest]`
  and the dependency lists), `pytest.ini`, `setup.cfg`, `tox.ini`, `requirements*`;
* the test isolation plugin `tests_/tests_isolation.py`;
* the interpreter/packaging entries `sitecustomize.py`, `setup.py`;
* a hub module: its transitive reverse-dependents exceed `CODE_DEPS_TESTS_HUB_SHARE`
  (40%) of all modules — selecting most of the suite piecewise is slower than running it.
  One exception: a hub edit that only ADDS top-level names (a new constant, a new function —
  a purely-additive diff against the `git` pre-image, no existing definition touched, no new
  top-level statement that runs code). Such an edit cannot change what the unchanged tree
  already does, so instead of FULL it selects the hub's own tests, the tests of its direct
  importers and the tests of files naming the added symbols. A modified or removed
  definition stays FULL, as does a change to a hub a conftest imports;
* a changed file that maps to no module and is not prose (`.md`, `.rst`) — an unmapped
  change is not proven safe, so the whole suite runs.

Machine-local artifacts are not a change: untracked files under the agent and memory
folders, cache directories and `.pickle` files (the `CODE_DEPS_TESTS_LOCAL_*` list) drop
out of the change set before any trigger sees them — a card's own `.clacoto/memory/*.json`
must not force the suite it queues for. Git decides: the same path COMMITTED (a project's
trusted memory record) stays a real change and is judged as any other data file.

The changed files come from `git diff --name-only <base>...HEAD` plus the working tree
(unstaged, staged, untracked); `changed=` passes an explicit list instead (a measurement
over historical commits). Nothing here runs the tests — the answer is the list. The runners
are `deploy_integrate` (its test step is fast by default) and the test-sandbox plan
(`clacoto_tools.tests_.tests_budget`, reached through the `clacoto.tests_seam` subscription of
`clacoto/clacoto_tests_seam.py`).
"""
import argparse
import ast
import json
import os
import sys
import warnings
from collections import deque
from pathlib import Path, PurePosixPath

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[4])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto_tools.file_.file_walk import file_walk
from clacoto_tools.git_.git_command import git_command_ask, git_command_need
from clacoto.project.project import project_is_layer_dir
from clacoto.clacoto.code_ import code_deps

# A changed module whose reverse-dependents exceed this share of all modules forces a
# full run: the piecewise selection would be most of the suite anyway.
CODE_DEPS_TESTS_HUB_SHARE = 0.4

# Files that carry the pytest configuration or the dependency lists: a change to any of
# them can redirect every test, so the whole suite runs. `pyproject.toml` holds both
# `[tool.pytest]` and the dependencies — the whole file is the trigger, conservatively.
# them can redirect every test, so the whole suite runs. `pyproject.toml` holds both
# `[tool.pytest]` and the dependencies — the whole file is the trigger, conservatively;
# `uv.lock` is the resolved environment both suites run in.
CODE_DEPS_TESTS_CONFIG = ('pyproject.toml', 'pytest.ini', 'setup.cfg', 'tox.ini', 'uv.lock')

# The interpreter and packaging entries: every python of the checkout reads them.
CODE_DEPS_TESTS_ENTRIES = ('sitecustomize.py', 'setup.py')

# The workspace member of the monorepo checkout: every file under `clacoto-tools/` belongs
# to the TOOLS package, and the tools never import the core. A tools-only change therefore
# runs the tools suite alone (the member's own pytest) and never a core test; a change in
# a single root-level file — the conftest, a config, a dependency list, the lock — belongs
# to BOTH packages and forces both suites. A tree without the member dir has one package:
# every scope there answers 'core' (the split-repo behaviour).
CODE_DEPS_TESTS_TOOLS_DIR = 'clacoto-tools'
CODE_DEPS_TESTS_TOOLS_PKG = 'clacoto_tools'

# Prose: a change to documentation selects no tests (unless a module names the file).
CODE_DEPS_TESTS_DOC_EXT = ('.md', '.rst')

# Machine-local artifacts of a checkout: where cards write (memories, the agent folder,
# this harness's profile) and what tools cache. An UNTRACKED file under one of these
# patterns is not a change to the repository — it must not seed, and it must not answer
# "maps to no module — full run" (a card worktree poisoned its own suite with its own
# memory jsons). The list is explicit; a committed file of the same name stays a change.
CODE_DEPS_TESTS_LOCAL_DIRS = ('.claude', '.clacoto/memory')          # root-relative prefixes
CODE_DEPS_TESTS_LOCAL_FILES = ('.clacoto/.env', '.env', '.clacoto/dsh.json')
CODE_DEPS_TESTS_LOCAL_ANY = ('__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache')
CODE_DEPS_TESTS_LOCAL_EXT = ('.pickle',)

CODE_DEPS_TESTS_FULL = 'full'
CODE_DEPS_TESTS_SELECTED = 'selected'
CODE_DEPS_TESTS_NONE = 'none'


def code_deps_tests_graph(root='.') -> dict:
    """The module-level graph of a tree: one node per `.py` file, edges by reference.

    Search: module dependency graph, file level import edges, module graph for tests.

    Args:
        root: a layer root, a project root, or a directory to walk itself.

    Returns:
        dict: {'files': {path: {'module': dotted address, 'test': bool}},
        'edges': [{'from', 'to', 'kind'}], 'dangling': {dotted: [paths]}} — `dangling`
        names the references that land in no file of the tree (a deleted module is
        found through it). Paths are absolute strings; `kind` is the `code_deps` one.
    """
    base = Path(root).resolve()
    spots = code_deps._walk_spots(base, hooks=True)
    member = base / CODE_DEPS_TESTS_TOOLS_DIR / CODE_DEPS_TESTS_TOOLS_PKG
    if member.is_dir():                               # the monorepo member joins the walk
        spots = spots + [member]
    walked = {one for spot in spots
              for one in file_walk(spot, ('.py',), skip=code_deps.CODE_DEPS_SKIP,
                                   prune=project_is_layer_dir)}
    if base.is_dir():
        walked.update(base.glob('*.py'))                 # clacoto_tools.path, conftest, setup
        if (base / 'tests').is_dir():                    # the cross-cutting suite dir
            walked.update(file_walk(base / 'tests', ('.py',),
                                    skip=code_deps.CODE_DEPS_SKIP))
    files = sorted(walked)

    index, addresses = {}, {}
    for path in files:
        addrs = _addresses(path, base)
        addresses[str(path)] = addrs[0] if addrs else ''
        for addr in addrs:
            index.setdefault(addr, str(path))

    edges, dangling = [], {}
    for path in files:
        owner = str(path)
        refs = code_deps._file_refs(path) + _relative_refs(path, addresses[owner])
        for ref in refs:
            spellings = [ref['module']] + [f'{ref["module"]}.{name}'
                                           for name in ref.get('names', [])
                                           if name != ref['module']]
            for dotted in spellings:
                target = index.get(dotted)
                if target and target != owner:
                    edges.append({'from': owner, 'to': target, 'kind': ref['kind']})
                elif not target:
                    dangling.setdefault(dotted, []).append(owner)

    return {'files': {str(path): {'module': addresses[str(path)],
                                  'test': _is_test(path, base)} for path in files},
            'edges': edges, 'dangling': dangling}


def code_deps_tests_select(root='.', base='', changed=None,
                           hub_share=CODE_DEPS_TESTS_HUB_SHARE) -> dict:
    """The tests a change touches, or the reason the whole suite must run.

    Search: select affected tests, tests for changed files, full run decision,
    which tests to run after a change.

    Args:
        root: the tree to judge (a layer or project root).
        base: git ref the change stands against (`base...HEAD` plus the working tree);
            empty — the working tree against HEAD only. It is also the pre-image the
            additive-hub check compares the changed file against.
        changed: explicit changed-file list (relative paths); None — ask git.
        hub_share: the reverse-dependent share of a module that forces a full run.

    Returns:
        dict: {'mode': 'full'|'selected'|'none', 'full': bool, 'reasons': [str],
        'tests': [relative paths], 'why': {test: reason}, 'chains': {test: [addresses]},
        'changed': [paths], 'modules': int, 'test_files': int, 'base': str,
        'affected': int, 'scope': 'core'|'tools'|'both'} — `chains` is the shortest
        dependency path from a changed file to the test, for `--explain`; `test_files` is
        the whole test-file count of the tree (a runner says `N of M test files` with it),
        `base` echoes the ref judged. In a monorepo checkout `scope` names which package's
        suite the decision sends: a tools change never runs a core test, a root shared file
        runs both suites; outside a monorepo the scope is always 'core'.
    """
    base_dir = Path(root).resolve()
    graph = code_deps_tests_graph(base_dir)
    files = graph['files']
    changed = (_changed_files(base_dir, base) if changed is None
               else sorted({str(one) for one in changed}))
    changed = _drop_local_artifacts(base_dir, changed)

    reasons, reason_scopes, seeds, data, data_hits = [], {}, {}, [], set()
    has_member = (base_dir / CODE_DEPS_TESTS_TOOLS_DIR / CODE_DEPS_TESTS_TOOLS_PKG).is_dir()
    member = str(base_dir / CODE_DEPS_TESTS_TOOLS_DIR) + os.sep if has_member else ''

    def add_reason(text: str, scope: str) -> None:
        reasons.append(text)
        reason_scopes[text] = scope

    for rel in changed:
        path = str((base_dir / rel).resolve())
        name = PurePosixPath(rel).name
        parts = PurePosixPath(rel).parts
        scope = _scope_of(rel, has_member)
        if name == 'conftest.py':
            add_reason(f'{rel}: conftest fixtures apply to the whole suite', scope)
        elif name in CODE_DEPS_TESTS_CONFIG:
            add_reason(f'{rel}: pytest config / dependencies — every test may turn', scope)
        elif name.startswith('requirements'):
            add_reason(f'{rel}: dependency list — every import may turn', scope)
        elif name == 'tests_isolation.py' and 'tests_' in parts:
            add_reason(f'{rel}: the test isolation plugin — every test runs under it',
                       'both' if has_member else 'core')     # named by the conftest of both suites
        elif name in CODE_DEPS_TESTS_ENTRIES and (
                len(parts) == 1
                or (len(parts) == 2 and parts[0] == CODE_DEPS_TESTS_TOOLS_DIR)):
            add_reason(f'{rel}: interpreter/packaging entry — every python reads it', scope)
        elif path in files:
            seeds.setdefault(path, f'changed module {files[path]["module"]}'
                             if not files[path]['test'] else 'changed test file')
        elif rel.endswith('.py'):
            _seed_deleted(seeds, graph, base_dir, rel)
        elif PurePosixPath(rel).suffix.lower() not in CODE_DEPS_TESTS_DOC_EXT:
            data.append(rel)

    if data:
        readers = _data_readers(files, base_dir, data)
        for rel in data:
            hit = readers.get(rel, [])
            if hit:
                data_hits.update(hit)
                for reader in hit:
                    seeds.setdefault(reader, f'reads changed data {rel}')
            else:
                add_reason(f'{rel}: maps to no module — not proven safe, full run',
                           _scope_of(rel, has_member))

    modules = sum(1 for one in files.values() if not one['test'])
    test_files = sum(1 for one in files.values() if one['test'])
    additive = {}
    for path, label in list(seeds.items()):
        if files.get(path, {}).get('test'):
            continue
        closure = _reverse_closure(graph, path)
        dependents = sum(1 for one in closure if not files[one]['test'])
        if modules and dependents > hub_share * modules:
            added = (_additive_names(base_dir, _relative(path, base_dir), base)
                     if label.startswith('changed module') and path not in data_hits
                     else None)
            if added is None:
                add_reason(f'hub module {files[path]["module"]}: {dependents} '
                           f'reverse-dependent modules of {modules} '
                           f'(> {hub_share:.0%}) — full run',
                           _scope_of(_relative(path, base_dir), has_member))
            else:
                additive[path] = added

    if reasons:
        return _full(reasons, reason_scopes, changed, modules, test_files, base, has_member)

    narrow = {}
    for path, added in additive.items():
        got, why_full = _narrow_hub(graph, files, base_dir, path, added, member=member,
                                    has_member=has_member)
        if why_full:
            add_reason(why_full[0], why_full[1])
        else:
            narrow.update(got)
    if reasons:
        return _full(reasons, reason_scopes, changed, modules, test_files, base, has_member)

    normal = {p: label for p, label in seeds.items() if p not in additive}
    crossings = []
    for path in _walk_back(graph, normal, hard_only=True, member=member,
                           crossings=crossings):
        if Path(path).name == 'conftest.py':
            add_reason(f'{_relative(path, base_dir)} is affected through real imports — '
                       f'its fixtures load for every test, full run',
                       _scope_of(_relative(path, base_dir), has_member))
    _add_crossing_reasons(crossings, base_dir, has_member, add_reason)
    if reasons:
        return _full(reasons, reason_scopes, changed, modules, test_files, base, has_member)

    visited = _walk_back(graph, normal, member=member, crossings=crossings)
    _add_crossing_reasons(crossings, base_dir, has_member, add_reason)
    if reasons:
        return _full(reasons, reason_scopes, changed, modules, test_files, base, has_member)
    for path, info in narrow.items():
        visited.setdefault(path, info)

    tests, why, chains = {}, {}, {}
    for path, info in visited.items():
        if files[path]['test'] and Path(path).name != 'conftest.py':
            if path != info['seed']:
                info = {**info, 'label': info['label'] + ' (via dependency chain)'}
            tests[path] = info
    for path, info in visited.items():
        if files[path]['test']:
            continue
        neighbour = str(Path(path).with_name(Path(path).stem + '_test.py'))
        if neighbour in files and neighbour not in tests:
            tests[neighbour] = {'seed': info['seed'], 'chain': info['chain'] + [neighbour],
                                'label': f'tests of {files[path]["module"]} ({info["label"]})'}
    out = sorted(tests)
    for path in out:
        info = tests[path]
        rel = _relative(path, base_dir)
        why[rel] = info['label']
        chains[rel] = [files[one]['module'] or _relative(one, base_dir)
                       for one in info['chain']]
    scope = (_merge_scopes('tools' if (member and one.startswith(member)) else 'core'
                           for one in out) if has_member else 'core')
    return {'mode': CODE_DEPS_TESTS_SELECTED if out else CODE_DEPS_TESTS_NONE,
            'full': False, 'reasons': [], 'tests': [_relative(one, base_dir) for one in out],
            'why': why, 'chains': chains, 'changed': changed, 'modules': modules,
            'test_files': test_files, 'base': base, 'affected': len(visited), 'scope': scope}


def code_deps_tests_format(res: dict, explain=False) -> str:
    """The decision in words: the selected tests with a reason each, or the full-run why.

    Search: test selection report, affected tests list text, full run reason report.
    """
    if res['full']:
        out = [f'FULL RUN ({len(res["reasons"])} reason(s), '
               f'suite: {res.get("scope", "core")}):']
        out += [f'  - {one}' for one in res['reasons']]
        out.append(f'{len(res["changed"])} changed file(s); the whole suite runs.')
        return '\n'.join(out)
    if not res['tests']:
        return (f'No tests affected: {len(res["changed"])} changed file(s), '
                f'{res["modules"]} modules in the graph.')
    out = [f'{len(res["tests"])} test file(s) selected of {res["modules"]} modules '
           f'({len(res["changed"])} changed file(s), {res["affected"]} affected node(s), '
           f'suite: {res.get("scope", "core")}):']
    for test in res['tests']:
        out.append(f'  {test} — {res["why"][test]}')
        if explain and res['chains'].get(test):
            out.append('      via ' + ' -> '.join(res['chains'][test]))
    return '\n'.join(out)


def _main(argv) -> int:
    """CLI: the selected tests and the reason for each; `--json` for a runner."""
    ap = argparse.ArgumentParser(
        prog='code_deps_tests',
        description='Select the tests a change touches by the module dependency graph.')
    ap.add_argument('root', nargs='?', default='.', help='the tree to judge')
    ap.add_argument('--base', default='', metavar='REF',
                    help='git ref the change stands against (base...HEAD plus the working tree)')
    ap.add_argument('--explain', action='store_true',
                    help='print the dependency chain behind each selected test')
    ap.add_argument('--json', action='store_true', help='machine-readable decision')
    ns = ap.parse_args(argv)
    res = code_deps_tests_select(ns.root, base=ns.base)
    if ns.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print(code_deps_tests_format(res, explain=ns.explain))
    return 0


def _addresses(path: Path, base: Path) -> list:
    """The dotted spellings of one file: the canonical address first, the short alias after.

    `src/clacoto/pkg/mod.py` → `clacoto.pkg.mod` (and the transition short `pkg.mod`);
    the nested core keeps only the full address; `hooks/`/`scripts` floors answer by
    their package; a root-level file answers by its stem.
    """
    try:
        parts = list(path.resolve().relative_to(base).parts)
    except ValueError:
        return []
    if not parts or not parts[-1].endswith('.py'):
        return []
    parts[-1] = parts[-1][:-3]
    if parts[-1] == '__init__':
        parts = parts[:-1]
    if not parts:
        return []
    if len(parts) > 2 and parts[0] == 'src' and parts[1] == 'clacoto':
        rest = parts[2:]
        out = ['clacoto.' + '.'.join(rest)]
        if rest[0] != 'clacoto':
            out.append('.'.join(rest))
        return out
    if len(parts) > 2 and parts[0] == '.clacoto' and parts[1] == 'tools':
        return ['.'.join(parts[2:])]
    if (len(parts) > 2 and parts[0] == CODE_DEPS_TESTS_TOOLS_DIR
            and parts[1] == CODE_DEPS_TESTS_TOOLS_PKG):
        return ['.'.join(parts[1:])]                  # the monorepo member: clacoto_tools.…
    if parts[0] in ('hooks', 'scripts'):
        return ['.'.join(parts[1:])]
    return ['.'.join(parts)]


def _is_test(path: Path, base: Path) -> bool:
    """A test file by the tool pattern: `*_test.py`, `test_*.py`, `conftest.py`, a `tests/` dir.

    `tests_` is the harness package, not a suite dir — its files are tests only by name.
    """
    if path.name == 'conftest.py' or path.stem.endswith('_test') or path.stem.startswith('test_'):
        return True
    try:
        parts = path.resolve().relative_to(base).parts
    except ValueError:
        return False
    return 'tests' in parts[:-1]


def _relative_refs(path: Path, address: str) -> list:
    """Relative imports (`from . import x`, `from ..pkg import y`) as module references.

    The namespace graph skips them; a module-level selection must not — a sibling
    reached relatively is a dependent like any other. The package base comes from the
    file's own address; a package `__init__` stands in its own package.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, ValueError, OSError, UnicodeDecodeError):
        return []
    parts = address.split('.') if address else []
    if path.name != '__init__.py':
        parts = parts[:-1]
    out = []
    _collect_relative(tree, parts, code_deps.CODE_DEPS_MODULE, out)
    return out


def _collect_relative(node, base_parts, kind, out) -> None:
    """One walk level of the relative imports; a function body switches to lazy."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ImportFrom) and child.level:
            keep = len(base_parts) - (child.level - 1)
            if keep >= 0:
                prefix = base_parts[:keep]
                tail = child.module.split('.') if child.module else []
                dotted = '.'.join(prefix + tail)
                if dotted:
                    out.append({'module': dotted, 'line': child.lineno, 'kind': kind,
                                'names': [alias.name for alias in child.names
                                          if alias.name != '*']})
        _collect_relative(child, base_parts,
                          code_deps.CODE_DEPS_LAZY if isinstance(
                              child, (ast.FunctionDef, ast.AsyncFunctionDef)) else kind, out)


def _data_readers(files: dict, base: Path, data: list) -> dict:
    """Which modules name the changed data files: {relative data path: [reader paths]}.

    A string constant naming a file — its basename (`with_name('lexicon.txt')`) or a
    path the changed file ends with — is the reference; docstring prose is not, as
    everywhere in the graph.
    """
    wanted = {}
    for path in files:
        for value in _data_consts(Path(path)):
            wanted.setdefault(value, []).append(path)
    out = {}
    for rel in data:
        name = PurePosixPath(rel).name
        hits = set(wanted.get(name, []))
        for value, readers in wanted.items():
            if '/' in value and rel.endswith(value):
                hits.update(readers)
        if hits:
            out[rel] = sorted(hits)
    return out


def _data_consts(path: Path) -> set:
    """String constants of one file that look like file names, docstrings excluded."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, ValueError, OSError, UnicodeDecodeError):
        return set()
    prose = code_deps._prose_nodes(tree)
    out = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        value = node.value
        if id(node) in prose or not value or len(value) > 300:
            continue
        if '/' in value or ('.' in value and ' ' not in value
                            and value.rsplit('.', 1)[-1].isalnum()):
            out.add(value)
    return out


def _changed_files(base: Path, ref: str) -> list:
    """Changed files: `base...HEAD` when a ref is given, plus the whole working tree."""
    names = set()
    if ref:
        names.update(git_command_need(base, 'diff', '--name-only', f'{ref}...HEAD').splitlines())
    for args in (('diff', '--name-only', 'HEAD'), ('diff', '--name-only', '--cached'),
                 ('ls-files', '--others', '--exclude-standard')):
        names.update(git_command_ask(base, *args).splitlines())
    return sorted(one for one in names if one.strip())


def _drop_local_artifacts(base: Path, changed: list) -> list:
    """The change set without untracked machine-local artifacts (card memories, agent dirs).

    A path matching `CODE_DEPS_TESTS_LOCAL_*` drops out only when git does not track it:
    a project that COMMITS its `.clacoto/memory` records keeps those changes in the set.
    """
    spots = {}
    for one in changed:
        rel = _relative(one, base)
        if _is_local_artifact(rel):
            spots[one] = rel
    if not spots:
        return changed
    tracked = set(git_command_ask(base, 'ls-files', '--',
                                  *sorted(set(spots.values()))).splitlines())
    return [one for one in changed if one not in spots or spots[one] in tracked]


def _is_local_artifact(rel: str) -> bool:
    """Whether a root-relative path is a machine-local artifact of the checkout."""
    path = PurePosixPath(rel)
    if path.suffix.lower() in CODE_DEPS_TESTS_LOCAL_EXT:
        return True
    if any(one in path.parts for one in CODE_DEPS_TESTS_LOCAL_ANY):
        return True
    if path.as_posix() in CODE_DEPS_TESTS_LOCAL_FILES:
        return True
    for spot in CODE_DEPS_TESTS_LOCAL_DIRS:
        segs = PurePosixPath(spot).parts
        if len(path.parts) > len(segs) and path.parts[:len(segs)] == segs:
            return True
    return False


def _seed_deleted(seeds: dict, graph: dict, base: Path, rel: str) -> None:
    """A deleted module seeds the files that still name it — their imports break."""
    path = base / rel
    for addr in _addresses(path, base):
        for reader in graph['dangling'].get(addr, []):
            seeds.setdefault(reader, f'references deleted module {addr}')
    neighbour = str(path.with_name(path.stem + '_test.py'))
    if neighbour in graph['files']:
        seeds.setdefault(neighbour, f'tests of deleted module {rel}')


# The additive-hub check: a change is additive when it only binds fresh top-level names.
# Everything that runs at import time — imports (they execute the imported module),
# `if`/`for`/`try` blocks, bare expressions, a constant built by a call — must survive the
# diff untouched, so those statements are compared verbatim instead of as bindings.
def _additive_names(base: Path, rel: str, ref: str):
    """The top-level names a purely-additive edit adds; None if not proven additive.

    The pre-image is the `git` version of the file (the merge-base with `ref`, HEAD when
    empty); the diff of the two ASTs may only add statements that bind fresh names and
    define, not run. No repo, no pre-image, an unparseable file, an edit of an existing
    definition, a new import or any new statement that calls code — all answer None, and
    None keeps today's hub rule: full run.
    """
    spot = ref or 'HEAD'
    if ref:
        spot = git_command_ask(base, 'merge-base', ref, 'HEAD') or spot
    old_src = git_command_ask(base, 'show', f'{spot}:{rel}')
    if not old_src.strip():
        return None
    try:
        new_src = (base / rel).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    return _added_bindings(old_src, new_src)


def _added_bindings(old_src: str, new_src: str):
    """The names added by an additive-only module edit; None when anything else changed."""
    old_tree, new_tree = _parse_module(old_src), _parse_module(new_src)
    if old_tree is None or new_tree is None:
        return None
    fixed_old, binds_old = _top_defs(old_tree)
    fixed_new, binds_new = _top_defs(new_tree)
    if fixed_old != fixed_new:
        return None                     # an import or executable statement moved
    old_names = set()
    for names, _dump, _node in binds_old:
        old_names |= names
    shared, added = [], []
    for names, dump, node in binds_new:
        if names <= old_names:
            shared.append((names, dump))
        elif names & old_names:
            return None                 # one statement rebinds an old name together with a new one
        else:
            added.append((names, node))
    if shared != [(names, dump) for names, dump, _node in binds_old]:
        return None                     # a definition modified, removed, or reordered
    out = set()
    for names, node in added:
        if any(one.startswith('__') for one in names) or not _pure_addition(node):
            return None                 # dunders and running code change the module everywhere
        out |= names
    return out


def _parse_module(src: str):
    """Parse module source; a broken file is no answer at all (None forces the full run)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            return ast.parse(src)
    except (SyntaxError, ValueError, UnicodeDecodeError):
        return None


def _top_defs(tree: ast.Module) -> tuple:
    """Module-level statements split three ways: prose skipped, running compared verbatim,
    binding collected as (names, dump, node); unenumerable bindings fall to the running side.
    """
    fixed, binds = [], []
    for stmt in tree.body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) \
                and isinstance(stmt.value.value, str):
            continue                    # module docstring: the text checks read it, not the graph
        names = _bound_names(stmt)
        dump = ast.dump(stmt)
        if names is None:
            fixed.append(dump)
        else:
            binds.append((names, dump, stmt))
    return fixed, binds


def _bound_names(stmt):
    """The fresh top-level names one statement binds; None when it cannot be enumerated."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return frozenset({stmt.name})
    if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        out = set()
        for target in targets:
            names = _target_names(target)
            if names is None:
                return None
            out |= names
        return frozenset(out) if out else None
    return None


def _target_names(target):
    """Names bound by an assignment target; attribute/subscript/starred targets run code."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        out = set()
        for element in target.elts:
            if not isinstance(element, ast.Name):
                return None
            out.add(element.id)
        return out
    return None


def _pure_addition(node) -> bool:
    """Whether a binding statement only defines: nothing executes at import time."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return True                     # a body runs when called, not when the module loads
    if isinstance(node, ast.ClassDef):
        rest = [one for one in node.body
                if not isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef))]
        rest += list(node.bases) + [one.value for one in node.keywords]
        return not any(_executes(one) for one in rest)
    value = node.value
    return value is None or not _executes(value)


def _executes(node) -> bool:
    """Whether evaluating this node runs code (a call, await or yield in its expression)."""
    return any(isinstance(one, (ast.Call, ast.Await, ast.Yield, ast.YieldFrom))
               for one in ast.walk(node))


def _narrow_hub(graph: dict, files: dict, base: Path, path: str, added: set,
                member='', has_member=True) -> tuple:
    """The tests an additive hub change runs: its own, its direct importers', and the files
    naming the added names — or the reason (and scope) the narrowing does not hold.

    The reverse closure of a hub is most of the suite — that is the whole point of this
    rule — so no walk-back happens here. An additive edit can matter only where the module
    is actually read (its importers, whose own definitions stay untouched) or where the new
    names are spelled out; string spellings of `module.name` land in the graph's `dangling`
    map, which is searched for each added name. A conftest importing the hub breaks the
    rule: its fixtures load for every test whatever it imports. In the monorepo a hub
    inside the member narrows inside the member alone: a core importer merely reads the
    tools, and a tools change never runs a core test.
    """
    rev = {}
    for edge in graph['edges']:
        if edge['kind'] in (code_deps.CODE_DEPS_MODULE, code_deps.CODE_DEPS_LAZY):
            rev.setdefault(edge['to'], []).append(edge['from'])
    addr = files[path]['module'] or _relative(path, base)
    inside = bool(member) and path.startswith(member)
    out = {}

    def take(test_path: str, chain: list, label: str) -> None:
        if inside and member and not test_path.startswith(member):
            return                                    # a tools change runs the tools suite
        if files.get(test_path, {}).get('test') and Path(test_path).name != 'conftest.py':
            out.setdefault(test_path, {'seed': test_path, 'chain': chain, 'label': label})

    own = str(Path(path).with_name(Path(path).stem + '_test.py'))
    take(own, [path, own], f'additive change to hub {addr}: its own tests')
    for importer in sorted(set(rev.get(path, []))):
        if Path(importer).name == 'conftest.py':
            return {}, (f'conftest {_relative(importer, base)} imports the hub {addr}: '
                        f'its fixtures load for every test, full run',
                        _scope_of(_relative(importer, base), has_member))
        if files[importer]['test']:
            take(importer, [path, importer], f'additive change to hub {addr}: a test imports it')
        else:
            imp = files[importer]['module'] or _relative(importer, base)
            neighbour = str(Path(importer).with_name(Path(importer).stem + '_test.py'))
            take(neighbour, [path, importer, neighbour],
                 f'additive change to hub {addr}: tests of direct importer {imp}')
    spellings = [addr]
    rest = addr.split('.')
    if len(rest) > 2 and rest[0] == 'clacoto' and rest[1] != 'clacoto':
        spellings.append('.'.join(rest[1:]))         # the short alias the graph indexes too
    for name in sorted(added):
        for spelling in spellings:
            for namer in sorted(set(graph['dangling'].get(f'{spelling}.{name}', []))):
                if namer == path or namer not in files:
                    continue
                who = files[namer]['module'] or _relative(namer, base)
                label = f'additive change to hub {addr}: {who} names the added {name}'
                if files[namer]['test']:
                    take(namer, [path, namer], label)
                else:
                    neighbour = str(Path(namer).with_name(Path(namer).stem + '_test.py'))
                    take(neighbour, [path, namer, neighbour], label)
    return out, ''


def _reverse_closure(graph: dict, seed: str) -> set:
    """Transitive reverse-dependents of one node (the seed itself excluded)."""
    rev = {}
    for edge in graph['edges']:
        rev.setdefault(edge['to'], []).append(edge['from'])
    seen, queue = set(), deque([seed])
    while queue:
        for parent in rev.get(queue.popleft(), []):
            if parent not in seen:
                seen.add(parent)
                queue.append(parent)
    seen.discard(seed)
    return seen


def _walk_back(graph: dict, seeds: dict, hard_only=False, member='',
               crossings=None) -> dict:
    """BFS over the reverse edges from every seed; each node keeps its shortest chain.

    `hard_only` follows real imports (module-level and lazy) alone: a conftest reached
    through a soft string reference (a cache-reset name) does not change its behaviour,
    a conftest reached through an import chain does — every test loads it.

    `member` (the monorepo's tools dir, with a trailing separator) marks a tools seed's
    border. A tools change can be read by a core module (at module level or through an
    import inside a function, or as registry data read at run time); the walk cannot
    prove the core unaffected, so the crossing is recorded in `crossings` and the caller
    forces the full run and says why. Without `crossings` the old border stop remains.
    """
    rev = {}
    for edge in graph['edges']:
        if hard_only and edge['kind'] not in (code_deps.CODE_DEPS_MODULE, code_deps.CODE_DEPS_LAZY):
            continue
        rev.setdefault(edge['to'], []).append(edge['from'])
    visited = {path: {'seed': path, 'chain': [path], 'label': label}
               for path, label in seeds.items()}
    queue = deque(seeds)
    while queue:
        node = queue.popleft()
        info = visited[node]
        inside = bool(member) and info['seed'].startswith(member)
        for parent in rev.get(node, []):
            if parent in visited:
                continue
            if inside and not parent.startswith(member):
                if crossings is not None:
                    crossings.append((node, parent))
                continue
            visited[parent] = {'seed': info['seed'], 'chain': info['chain'] + [parent],
                               'label': info['label']}
            queue.append(parent)
    return visited


def _add_crossing_reasons(crossings, base: Path, has_member: bool, add_reason) -> None:
    """One full-run reason per the first crossing of the tools border by a core reader."""
    if not crossings:
        return
    node, parent = crossings[0]
    add_reason(
        f'{_relative(parent, base)} reads tools {_relative(node, base)} — the selection '
        f'cannot follow a tools change into the core (an import or data read at run time); '
        f'full run',
        'both' if has_member else 'core')


def _scope_of(rel: str, has_member: bool) -> str:
    """The package scope of a root-relative changed path: 'core', 'tools' or 'both'.

    Search: two package test scoping, monorepo change belongs to which suite.

    Everything under `clacoto-tools/` is the tools package; a single file at the checkout
    root (the conftest, a config, a requirements list, the lock) is read by both suites;
    the rest — `src/`, `tests/`, `hooks/`, `scripts/` — is core. Without a member dir the
    tree is one package and every path answers 'core'.
    """
    parts = PurePosixPath(rel).parts
    if not parts or not has_member:
        return 'core'
    if parts[0] == CODE_DEPS_TESTS_TOOLS_DIR:
        return 'tools'
    if len(parts) == 1:
        return 'both'
    return 'core'


def _merge_scopes(scopes) -> str:
    """What the suites are when you combine per-file scopes: core + tools is both."""
    got = {one or 'core' for one in scopes}
    if not got or got == {'core'}:
        return 'core'
    if 'both' in got or got == {'core', 'tools'}:
        return 'both'
    return 'tools'


def _full(reasons: list, reason_scopes: dict, changed: list, modules: int,
          test_files: int, base: str, has_member: bool) -> dict:
    """The FULL answer with the scope its reasons add up to."""
    scope = (_merge_scopes(reason_scopes.get(one, 'core') for one in reasons)
             if has_member else 'core')
    return {'mode': CODE_DEPS_TESTS_FULL, 'full': True, 'reasons': reasons,
            'tests': [], 'why': {}, 'chains': {}, 'changed': changed,
            'modules': modules, 'test_files': test_files, 'base': base, 'affected': 0,
            'scope': scope}


def _relative(path: str, base: Path) -> str:
    """A path for the report and the runner: relative to the root when it fits."""
    try:
        return Path(path).resolve().relative_to(base).as_posix()
    except ValueError:
        return str(path)


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
