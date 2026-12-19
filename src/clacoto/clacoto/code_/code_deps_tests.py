"""
Which tests a change touches: test selection by the module dependency graph.

Search: select tests affected by a change, run only affected tests, tests by dependency
graph, test selection changed files, reverse dependency test closure, full run triggers.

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
  (40%) of all modules — selecting most of the suite piecewise is slower than running it;
* a changed file that maps to no module and is not prose (`.md`, `.rst`) — an unmapped
  change is not proven safe, so the whole suite runs.

The changed files come from `git diff --name-only <base>...HEAD` plus the working tree
(unstaged, staged, untracked); `changed=` passes an explicit list instead (a measurement
over historical commits). Nothing here runs the tests — the answer is the list. The runners
are `deploy_integrate` (its test step is fast by default) and the test-sandbox plan
(`clacoto.tests_.tests_budget`, reached through the `clacoto.tests_seam` subscription of
`clacoto/clacoto_tests_seam.py`).
"""
import argparse
import ast
import json
import sys
import warnings
from collections import deque
from pathlib import Path, PurePosixPath

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — it lays the layer floors on the path itself

from clacoto.file_.file_walk import file_walk
from clacoto.git_.git_command import git_command_ask, git_command_need
from clacoto.project.project import project_is_layer_dir
from clacoto.clacoto.code_ import code_deps

# A changed module whose reverse-dependents exceed this share of all modules forces a
# full run: the piecewise selection would be most of the suite anyway.
CODE_DEPS_TESTS_HUB_SHARE = 0.4

# Files that carry the pytest configuration or the dependency lists: a change to any of
# them can redirect every test, so the whole suite runs. `pyproject.toml` holds both
# `[tool.pytest]` and the dependencies — the whole file is the trigger, conservatively.
CODE_DEPS_TESTS_CONFIG = ('pyproject.toml', 'pytest.ini', 'setup.cfg', 'tox.ini')

# The interpreter and packaging entries: every python of the checkout reads them.
CODE_DEPS_TESTS_ENTRIES = ('sitecustomize.py', 'setup.py')

# Prose: a change to documentation selects no tests (unless a module names the file).
CODE_DEPS_TESTS_DOC_EXT = ('.md', '.rst')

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
    walked = {one for spot in spots
              for one in file_walk(spot, ('.py',), skip=code_deps.CODE_DEPS_SKIP,
                                   prune=project_is_layer_dir)}
    if base.is_dir():
        walked.update(base.glob('*.py'))                 # clacoto_path, conftest, setup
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
            empty — the working tree against HEAD only.
        changed: explicit changed-file list (relative paths); None — ask git.
        hub_share: the reverse-dependent share of a module that forces a full run.

    Returns:
        dict: {'mode': 'full'|'selected'|'none', 'full': bool, 'reasons': [str],
        'tests': [relative paths], 'why': {test: reason}, 'chains': {test: [addresses]},
        'changed': [paths], 'modules': int, 'test_files': int, 'base': str,
        'affected': int} — `chains` is the shortest dependency path from a changed file
        to the test, for `--explain`; `test_files` is the whole test-file count of the
        tree (a runner says `N of M test files` with it), `base` echoes the ref judged.
    """
    base_dir = Path(root).resolve()
    graph = code_deps_tests_graph(base_dir)
    files = graph['files']
    changed = (_changed_files(base_dir, base) if changed is None
               else sorted({str(one) for one in changed}))

    reasons, seeds, data = [], {}, []
    for rel in changed:
        path = str((base_dir / rel).resolve())
        name = PurePosixPath(rel).name
        parts = PurePosixPath(rel).parts
        if name == 'conftest.py':
            reasons.append(f'{rel}: conftest fixtures apply to the whole suite')
        elif name in CODE_DEPS_TESTS_CONFIG:
            reasons.append(f'{rel}: pytest config / dependencies — every test may turn')
        elif name.startswith('requirements'):
            reasons.append(f'{rel}: dependency list — every import may turn')
        elif name == 'tests_isolation.py' and 'tests_' in parts:
            reasons.append(f'{rel}: the test isolation plugin — every test runs under it')
        elif name in CODE_DEPS_TESTS_ENTRIES and len(parts) == 1:
            reasons.append(f'{rel}: interpreter/packaging entry — every python reads it')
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
                for reader in hit:
                    seeds.setdefault(reader, f'reads changed data {rel}')
            else:
                reasons.append(f'{rel}: maps to no module — not proven safe, full run')

    modules = sum(1 for one in files.values() if not one['test'])
    test_files = sum(1 for one in files.values() if one['test'])
    for path, label in list(seeds.items()):
        if files.get(path, {}).get('test'):
            continue
        closure = _reverse_closure(graph, path)
        dependents = sum(1 for one in closure if not files[one]['test'])
        if modules and dependents > hub_share * modules:
            reasons.append(f'hub module {files[path]["module"]}: {dependents} reverse-dependent '
                           f'modules of {modules} (> {hub_share:.0%}) — full run')

    if reasons:
        return {'mode': CODE_DEPS_TESTS_FULL, 'full': True, 'reasons': reasons,
                'tests': [], 'why': {}, 'chains': {}, 'changed': changed,
                'modules': modules, 'test_files': test_files, 'base': base, 'affected': 0}

    for path in _walk_back(graph, seeds, hard_only=True):
        if Path(path).name == 'conftest.py':
            reasons.append(f'{_relative(path, base_dir)} is affected through real imports — '
                           f'its fixtures load for every test, full run')
    if reasons:
        return {'mode': CODE_DEPS_TESTS_FULL, 'full': True, 'reasons': reasons,
                'tests': [], 'why': {}, 'chains': {}, 'changed': changed,
                'modules': modules, 'test_files': test_files, 'base': base, 'affected': 0}

    visited = _walk_back(graph, seeds)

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
    return {'mode': CODE_DEPS_TESTS_SELECTED if out else CODE_DEPS_TESTS_NONE,
            'full': False, 'reasons': [], 'tests': [_relative(one, base_dir) for one in out],
            'why': why, 'chains': chains, 'changed': changed, 'modules': modules,
            'test_files': test_files, 'base': base, 'affected': len(visited)}


def code_deps_tests_format(res: dict, explain=False) -> str:
    """The decision in words: the selected tests with a reason each, or the full-run why.

    Search: test selection report, affected tests list text, full run reason report.
    """
    if res['full']:
        out = [f'FULL RUN ({len(res["reasons"])} reason(s)):']
        out += [f'  - {one}' for one in res['reasons']]
        out.append(f'{len(res["changed"])} changed file(s); the whole suite runs.')
        return '\n'.join(out)
    if not res['tests']:
        return (f'No tests affected: {len(res["changed"])} changed file(s), '
                f'{res["modules"]} modules in the graph.')
    out = [f'{len(res["tests"])} test file(s) selected of {res["modules"]} modules '
           f'({len(res["changed"])} changed file(s), {res["affected"]} affected node(s)):']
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


def _seed_deleted(seeds: dict, graph: dict, base: Path, rel: str) -> None:
    """A deleted module seeds the files that still name it — their imports break."""
    path = base / rel
    for addr in _addresses(path, base):
        for reader in graph['dangling'].get(addr, []):
            seeds.setdefault(reader, f'references deleted module {addr}')
    neighbour = str(path.with_name(path.stem + '_test.py'))
    if neighbour in graph['files']:
        seeds.setdefault(neighbour, f'tests of deleted module {rel}')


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


def _walk_back(graph: dict, seeds: dict, hard_only=False) -> dict:
    """BFS over the reverse edges from every seed; each node keeps its shortest chain.

    `hard_only` follows real imports (module-level and lazy) alone: a conftest reached
    through a soft string reference (a cache-reset name) does not change its behaviour,
    a conftest reached through an import chain does — every test loads it.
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
        for parent in rev.get(node, []):
            if parent not in visited:
                visited[parent] = {'seed': info['seed'], 'chain': info['chain'] + [parent],
                                   'label': info['label']}
                queue.append(parent)
    return visited


def _relative(path: str, base: Path) -> str:
    """A path for the report and the runner: relative to the root when it fits."""
    try:
        return Path(path).resolve().relative_to(base).as_posix()
    except ValueError:
        return str(path)


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
