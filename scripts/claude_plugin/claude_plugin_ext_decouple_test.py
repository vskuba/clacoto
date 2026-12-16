"""`claude_plugin_ext_decouple_test`: clacoto knows nothing about a specific plugin addon — not by an import line.

The separation rule: the dependency goes one way only — the plugin addon (its own repository,
its own marketplace, the `hooks/` and `scripts/` floors with the `claude_session_ext_*`/`claude_hook_ext_*` modules) imports
clacoto, the other way never. The test guards this statically: it walks the `*.py` of the repository
(except `__pycache__` and `.claude` — there foreign imports are lawful) and in the parsed AST looks for any
references to foreign floors: the packages `dsh_`, `claude_dsh`, the modules `*_ext_dsh` — in `import`,
`from ... import`, and in the strings of `importlib.import_module`/`__import__`. The search strings —
by the start of the name, so that `dsh_board` inside `dsh_.` does not hide in composite paths.
"""
import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]      # the repository: .../scripts/claude_plugin/ -> root
# The floors of the foreign plugin: the package prefix and the extension module suffix.
DECUPLE_PACKAGES = ('dsh_', 'claude_dsh')
DECUPLE_SUFFIX = '_ext_dsh'
# Where to look for the module name in a call: a direct call and a return of a name from a function.
DECUPLE_IMPORT_FNS = ('import_module', '__import__')


def test_generic_tree_imports_nothing_from_plugin():
    """No `*.py` outside the plugin imports `dsh_`, `claude_dsh`, `*_ext_dsh`."""
    offenders = []

    for path in _py_files():
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError):                # not our file — do not judge
            continue

        offenders += [f'{path.relative_to(REPO)}: {module}'
                      for module in _imports_of(tree) if _is_foreign(module)]

    assert offenders == []


def test_guard_sees_a_real_offender(tmp_path):
    """The guard itself is alive: a stand-in import of a foreign package is found and named."""
    sample = ('import dsh_.dsh_board\n'
              'from claude_dsh import gate\n'
              'importlib.import_module("claude_session_ext_dsh")\n')
    offenders = [module for module in _imports_of(ast.parse(sample)) if _is_foreign(module)]
    assert offenders == ['dsh_.dsh_board', 'claude_dsh', 'claude_session_ext_dsh']


def _py_files():
    """The `*.py` of the repository, except the service directories."""
    for path in sorted(REPO.rglob('*.py')):
        rel = path.relative_to(REPO)
        if '__pycache__' in rel.parts or '.claude' in rel.parts:
            continue
        yield path


def _module_name(node) -> str:
    """The module name from `Import`/`ImportFrom` — with dots, as the importer will find it."""
    if isinstance(node, ast.Import):
        return ' '.join(a.name for a in node.names)
    if isinstance(node, ast.ImportFrom):
        return node.module or ''
    return ''


def _first_arg_name(call: ast.Call):
    """The first string argument of the call (the module name in `import_module('dsh_.x')`)."""
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    return None


def _imports_of(tree: ast.AST):
    """The module names this code calls: through `import` and through the call functions."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield _module_name(node)
        elif isinstance(node, ast.Call):
            func = node.func
            name = getattr(func, 'attr', None) or getattr(func, 'id', None)
            if name in DECUPLE_IMPORT_FNS:
                module = _first_arg_name(node)
                if module:
                    yield module


def _is_foreign(module: str) -> bool:
    """The name belongs to a foreign floor: the package `dsh_`/`claude_dsh` or the module `*_ext_dsh`."""
    parts = module.split('.')
    head = parts[0]
    tail = parts[-1]
    return head in DECUPLE_PACKAGES or head.endswith(DECUPLE_SUFFIX) or tail.endswith(DECUPLE_SUFFIX)
