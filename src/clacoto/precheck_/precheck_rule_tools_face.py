"""The `tools_face` precheck rule: one check, one answer.

Search: tools_face precheck rule, frozen tools face, universal names modules.
Documentation: deploy_precheck
"""
import ast
import subprocess
import warnings
from clacoto.clacoto.code_.code_deps_graph import CODE_DEPS_CORE
_TOOLS_FACE_FILE = 'clacoto_tools/api.py'
_TOOLS_FACE_MEMBER_FILE = 'clacoto-tools/clacoto_tools/api.py'
                          # the same face inside the monorepo's workspace member
_TOOLS_FACE_SEQ_NAMES = ('CLACOTO_TOOLS_API_NAMES', 'CLACOTO_TOOLS_API_MODULES')

from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP, DEPLOY_PRECHECK_LOOK


def precheck_rule_tools_face(base: Path, going) -> list[dict]:
    """The frozen tools face: core reaches the universal side only at its public names.

    Search: tools_face precheck rule, deploy precheck tools_face check.

    After the split the face ships in the installed `clacoto-tools` distribution, so the
    declarations are read from the installed `clacoto_tools.api` module (its spec origin),
    never from a file in the base tree. A checkout carrying a local `clacoto_tools.api.py`
    (the combined layout and the packaging test fixtures) is read directly. In the monorepo
    the member carries the face in the tree: `clacoto-tools/clacoto_tools/api.py` is that
    local face, and the fit is decided by the version the member declares for itself.
    A missing face
    or a missing tools distribution is `stop` — it must not hide an unresolved dependency.

    The scan covers production core code and core tests in this repository. A production
    core file importing a universal name/module absent from the face is `stop`; a test file
    is `look`. The face may only grow inside one tools major: when the base branch still
    carries the previous face file, a major drop or a removed name/module without a bump is
    `stop`; the tools repository's own face test holds the same baseline outside this tree.
    """
    rel = _TOOLS_FACE_FILE
    spot = base / rel
    if not spot.is_file() and (base / _TOOLS_FACE_MEMBER_FILE).is_file():
        spot, rel = base / _TOOLS_FACE_MEMBER_FILE, _TOOLS_FACE_MEMBER_FILE
    local_face = spot.is_file()
    face_path = spot
    if local_face:
        face_text = spot.read_text(encoding='utf-8')
    else:
        try:
            import importlib.util
            spec = importlib.util.find_spec('clacoto_tools.api')
        except Exception:  # noqa: BLE001 — a broken path finder is a missing face
            spec = None
        if spec is None or not spec.origin:
            return [{'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                     'where': 'clacoto-tools',
                     'what': 'clacoto_tools.api is not importable — install clacoto-tools>=1.0,<2'}]
        face_path = Path(spec.origin)
        face_text = face_path.read_text(encoding='utf-8')
    now = _tools_face_decl(face_text)
    if now is None:
        return [{'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                 'where': precheck_base.precheck_base_short(base, face_path),
                 'what': 'the tools-face declarations did not parse'}]
    face_names = set(now['names'])
    face_modules = set(now['modules'])
    out = []
    if not local_face:
        try:
            from clacoto.clacoto.clacoto_versions import clacoto_tools_state
            state = clacoto_tools_state()
        except Exception:  # noqa: BLE001 — the face answered; the version guard degrades alone
            state = None
        if state is not None and not state.get('fits', True):
            out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                        'where': precheck_base.precheck_base_short(base, face_path),
                        'what': state.get('problem') or 'clacoto-tools is outside the core range'})
    elif spot == base / _TOOLS_FACE_MEMBER_FILE:
        # The member tree IS the distribution here: the version it declares for itself
        # must fit the range the core reads — the same verdict the installed face gets.
        try:
            import tomllib
            member_version = tomllib.loads((base / 'clacoto-tools' / 'pyproject.toml')
                                           .read_text(encoding='utf-8'))['project']['version']
            from clacoto.clacoto.clacoto_versions import clacoto_tools_state, _range_fits
            state = clacoto_tools_state()
            fits = _range_fits(member_version, state['range'])
        except Exception:  # noqa: BLE001 — an unreadable manifest keeps its own verdict alone
            fits = True
        if not fits:
            out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                        'where': precheck_base.precheck_base_short(base, spot),
                        'what': f'clacoto-tools {member_version} is outside the range the '
                                f'core declares ({state["range"]}) — update the tools or the core'})
    got = subprocess.run(['git', '-C', str(base), 'show', f'{precheck_base.precheck_base_base_ref(base)}:{rel}'],
                         capture_output=True, text=True, check=False)
    if got.returncode == 0:
        before = _tools_face_decl(got.stdout)
        if before is not None:
            if now['major'] < before['major']:
                out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                            'where': precheck_base.precheck_base_short(base, face_path),
                            'what': f'CLACOTO_TOOLS_API_MAJOR went down '
                                    f'({before["major"]} -> {now["major"]}) — the major only moves up'})
            elif now['major'] == before['major']:
                for old in sorted(set(before['names']) - face_names):
                    out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                                'where': precheck_base.precheck_base_short(base, face_path),
                                'what': f'tools face name `{old}` was removed without a '
                                        f'CLACOTO_TOOLS_API_MAJOR bump — the list only grows'})
                for old in sorted(set(before['modules']) - face_modules):
                    out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                                'where': precheck_base.precheck_base_short(base, face_path),
                                'what': f'tools face module `{old}` was removed without a '
                                        f'CLACOTO_TOOLS_API_MAJOR bump — the list only grows'})
    try:
        from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_fold_renamed as fold  # noqa: PLC0415 — the core fold
    except Exception:  # noqa: BLE001 — a broken/absent bootstrap leaves the raw addresses
        fold = lambda name: name
    src = base / 'src' / 'clacoto'
    universal_heads = {one.split('.')[1] for one in face_modules
                       if one.startswith('clacoto_tools.') and len(one.split('.')) > 2}
    universal_heads |= {one.split(':')[0].split('.')[1] for one in face_names
                        if one.startswith('clacoto_tools.') and len(one.split(':')[0].split('.')) > 2}
    if src.is_dir():
        universal_heads |= {child.name for child in src.iterdir()
                            if child.is_dir() and child.name not in (set(CODE_DEPS_CORE) | {'clacoto'})
                            and not child.name.startswith('__')}
    known_modules = set(face_modules)
    known_modules |= {one.split(':')[0] for one in face_names}
    for path, is_test in _tools_face_core_files(base):
        for ref in _tools_face_refs(path, base, fold, universal_heads, known_modules):
            module = ref['module']
            names = ref['names']
            kind = ref['kind']
            problems = []
            old_names = ([name for name in names if name in universal_heads]
                         if module == 'clacoto' else [])
            old_address = (module == 'clacoto_path' or module.startswith('clacoto_path.')
                           or (module.startswith('clacoto.')
                               and not module.startswith('clacoto.clacoto.')
                               and _tools_face_is_universal(module)))
            if old_names:
                problems.append(f'old universal address `clacoto.{old_names[0]}` — import it as '
                                f'`clacoto_tools.{old_names[0]}` (the face is `clacoto_tools.api`)')
            elif old_address:
                problems.append(f'old universal address `{module}` — import it as '
                                f'`clacoto_tools.<pkg>` (the face is `clacoto_tools.api`)')
            elif kind == 'import':
                if module not in face_modules:
                    problems.append(f'import of universal module `{module}` is not in '
                                    f'CLACOTO_TOOLS_API_MODULES')
            elif kind == 'dynamic':
                if module not in face_modules:
                    problems.append(f'dynamic import of universal module `{module}` is not in '
                                    f'CLACOTO_TOOLS_API_MODULES')
            elif kind == 'from':
                if not names:
                    if module not in face_modules:
                        problems.append(f'import of universal module `{module}` is not in '
                                        f'CLACOTO_TOOLS_API_MODULES')
                for name in names:
                    full = f'{module}.{name}'
                    if full in face_modules or f'{module}:{name}' in face_names:
                        continue
                    problems.append(f'universal name `{module}:{name}` is not on the tools face')
            elif kind == 'attr':
                for name in names:
                    if name.startswith('__') and name.endswith('__'):
                        continue                      # dunder module attributes are interpreter data
                    if f'{module}:{name}' not in face_names:
                        problems.append(f'universal attribute `{module}:{name}` is not on the '
                                        f'tools face')
            for what in problems:
                out.append({'check': 'tools_face',
                            'level': (DEPLOY_PRECHECK_LOOK if is_test
                                      else DEPLOY_PRECHECK_STOP),
                            'where': f"{precheck_base.precheck_base_short(base, path)}:{ref['line']}",
                            'what': what})
    return out


def _tools_face_decl(text: str):
    """Parse the frozen tools face declarations from `clacoto_tools.api.py` with `ast`.

    Returns `{'major', 'names', 'modules'}` or None when the declarations are absent or
    unreadable. The file is data to this check, never imported.
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    major = None
    seqs = {}
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        key = node.targets[0].id
        if key == 'CLACOTO_TOOLS_API_MAJOR' and isinstance(node.value, ast.Constant):
            major = node.value.value
        elif key in _TOOLS_FACE_SEQ_NAMES and isinstance(node.value, (ast.Tuple, ast.List)):
            seqs[key] = tuple(one.value for one in node.value.elts
                              if isinstance(one, ast.Constant) and isinstance(one.value, str))
    if not isinstance(major, int) or any(key not in seqs for key in _TOOLS_FACE_SEQ_NAMES):
        return None
    return {'major': major, 'names': seqs['CLACOTO_TOOLS_API_NAMES'],
            'modules': seqs['CLACOTO_TOOLS_API_MODULES']}

def _tools_face_core_files(base: Path):
    """Core Python files under `base`, each paired with whether it is a test file.

    The scope is the core packages (`CODE_DEPS_CORE` plus nested `clacoto`), the
    core-in-place floors, the root bootstrap files and the root tests. Universal packages are
    outside the core scan; a test file is reported as `look`, production code as `stop`.
    """
    out, seen = [], set()

    def add(path: Path, is_test: bool):
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key not in seen and path.is_file():
            seen.add(key)
            out.append((path, is_test))

    core_heads = set(CODE_DEPS_CORE) | {'clacoto'}
    src = base / 'src' / 'clacoto'
    if src.is_dir():
        for child in sorted(src.iterdir()):
            if child.is_dir():
                if child.name in core_heads:
                    for path in child.rglob('*.py'):
                        if '__pycache__' not in path.parts:
                            add(path, path.name.endswith('_test.py'))
            elif child.suffix == '.py':
                add(child, child.name.endswith('_test.py'))
    for floor in ('hooks', 'scripts'):
        floor_dir = base / floor
        if floor_dir.is_dir():
            for path in floor_dir.rglob('*.py'):
                if '__pycache__' not in path.parts:
                    add(path, path.name.endswith('_test.py'))
    for name in ('sitecustomize.py', 'conftest.py'):
        add(base / name, False)
    root_tests = base / 'tests'
    if root_tests.is_dir():
        for path in root_tests.rglob('*.py'):
            if '__pycache__' not in path.parts:
                add(path, True)
    return out

def _tools_face_is_universal(module: str) -> bool:
    """Whether a canonical module address belongs to the universal side."""
    if module == 'clacoto_path' or module.startswith('clacoto_path.'):
        return True
    if module == 'clacoto_tools' or module.startswith('clacoto_tools.'):
        return True
    if module.startswith('clacoto.'):
        parts = module.split('.')
        return len(parts) > 1 and parts[1] not in set(CODE_DEPS_CORE) | {'clacoto'}
    return False

def _tools_face_chain(node) -> list:
    """The attribute chain of a `Name` root, or [] when the node is not one."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return []
    parts.append(node.id)
    return list(reversed(parts))

def _tools_face_refs(path: Path, base: Path, fold, universal_heads: set, known_modules: set) -> list:
    """Import-like references of one file, including module-attribute uses.

    Returns rows `{'line', 'module', 'names', 'kind'}` with `module` canonicalized when it is
    a layer module; records only references that can name the universal side (imports,
    importlib calls, and attribute chains rooted at a universal module). A broken file yields
    no rows.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, ValueError, OSError, UnicodeDecodeError):
        return []
    core_heads = set(CODE_DEPS_CORE) | {'clacoto'}

    def canon(module: str) -> str:
        if not module:
            return ''
        if module == 'clacoto_path' or module.startswith('clacoto_path.'):
            return module
        if module == 'clacoto_tools' or module.startswith('clacoto_tools.'):
            return module
        folded = fold(module)
        if folded.startswith('clacoto.'):
            return folded
        head = folded.split('.')[0]
        if head in universal_heads:
            return 'clacoto_tools.' + folded
        if head in core_heads:
            return 'clacoto.' + folded
        return ''

    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod = canon(alias.name)
                if mod and alias.asname:
                    aliases[alias.asname] = mod
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            mod = canon(node.module)
            for alias in node.names:
                if alias.name == '*':
                    continue
                full = canon(mod + '.' + alias.name) if mod else ''
                if full in known_modules:
                    aliases[alias.asname or alias.name] = full
    out = []
    seen = set()

    def add(line: int, module: str, names: list, kind: str):
        if not module:
            return
        key = (line, module, tuple(names), kind)
        if key in seen:
            return
        seen.add(key)
        out.append({'line': line, 'module': module, 'names': names, 'kind': kind})

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(node.lineno, canon(alias.name), [alias.name], 'import')
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            add(node.lineno, canon(node.module),
                [alias.name for alias in node.names if alias.name != '*'], 'from')
        elif isinstance(node, ast.Call):
            func = node.func
            named = (func.id if isinstance(func, ast.Name)
                     else func.attr if isinstance(func, ast.Attribute) else '')
            if named in ('import_module', '__import__') and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    add(node.lineno, canon(first.value), [], 'dynamic')
        elif isinstance(node, ast.Attribute):
            chain = _tools_face_chain(node)
            if not chain:
                continue
            module, rest = '', []
            if chain[0] in aliases:
                module, rest = aliases[chain[0]], chain[1:]
            else:
                for index in range(len(chain), 0, -1):
                    cand = canon('.'.join(chain[:index]))
                    if cand and cand in known_modules:
                        module, rest = cand, chain[index:]
                        break
                if not module:
                    # A module attribute chain can start at `clacoto_path` without being an
                    # imported module in known_modules; try its root as well.
                    if chain[0] == 'clacoto_path':
                        module, rest = 'clacoto_path', chain[1:]
            if module and rest:
                add(node.lineno, module, [rest[0]], 'attr')
    return [one for one in out
            if _tools_face_is_universal(one['module'])
            or (one['module'] == 'clacoto'
                and any(name in universal_heads for name in one['names']))]

