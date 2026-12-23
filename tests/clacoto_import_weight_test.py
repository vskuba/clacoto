"""The weight of imports: the layer's packages import light, the test guards hold.

Every xdist worker collects every test file, so anything a package or a test module
imports at module top lands in all workers at once. The full suite must fit a small
container (peak RSS well under the configured memory limit), so the heavy optional stacks stay
behind run-time imports. These tests pin the rule:

* importing every `clacoto` package (and the browser pool) loads no forbidden heavy
  library — torch, diffusers, cv2, playwright, qdrant_client, pydantic_ai and the rest;
* no source file imports a forbidden library at module top (the static net, submodules and
  tests included — a heavy name belongs in the function or behind `function_lazy_importer`);
* collecting the whole suite in a clean process loads no forbidden library (the collection
  floor every xdist worker pays is duplicated into all workers);
* the root conftest's cache reset really clears the path-keyed process caches;
* OpenCV's OpenCL runtime stays disabled: on a GPU machine the first ORB call otherwise
  loads libcuda and keeps ~100 MB RSS in every worker that touches cv2.

The forbidden list is the single place these libraries are named; all three import guards
read it. numpy, Pillow and httpx stay off it (core workhorses, under the weight bar); fastapi
is framework-bound in the router modules but reaches no collection path.
"""
import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]    # the repo root: this file lives in `tests/`

# The heavy optional stacks: none of them may arrive with a package import or a module-top
# import in any source file. numpy and Pillow are core requirements (requirements.txt) and
# are not on the list. httpx stays off the list too: it is the layer's HTTP workhorse,
# imported at module top by ~90 files (logging_ itself), and its marginal collection cost
# (~18 MiB after numpy/PIL) is under the 20 MiB bar. fastapi is framework-bound: the router
# modules build their routes at import and keep it at top — but no collection path reaches
# them now (auth_primitive's Request is annotation-only, the router tests defer to fixtures).
# logfire and requests are on the list: they ride in behind fastapi and behind pydantic's
# plugin entry point, and the conftest disables pydantic plugins in tests to keep them out.
FORBIDDEN_EAGER_IMPORTS = (
    'torch', 'diffusers', 'transformers', 'tensorflow', 'sentence_transformers',
    'cv2', 'playwright', 'qdrant_client', 'fastembed', 'pydantic_ai',
    'anthropic', 'openai', 'onnxruntime', 'tokenizers', 'scipy', 'pandas', 'matplotlib',
    'aiomysql', 'rq', 'redis', 'pypdf', 'deep_translator', 'pymysql', 'logfire', 'requests',
)

_IMPORT_ALL_SCRIPT = '''
import importlib
import os
import sys
from pathlib import Path

# Mirror the root conftest's test environment: pydantic plugins off (the logfire plugin
# otherwise pulls logfire + requests into any process that builds a BaseModel), OpenCV OpenCL off.
os.environ.setdefault('PYDANTIC_DISABLE_PLUGINS', '1')
os.environ.setdefault('OPENCV_OPENCL_RUNTIME', 'disabled')

repo = sys.argv[1]
# The core is a plain src-layout package: the checkout root no longer carries a
# `clacoto_path.py` shim that lays the floors out on import, so name the floor explicitly.
# The tools bootstrap comes from the installed distribution.
sys.path.insert(0, os.path.join(repo, 'src'))
import clacoto_tools.path  # noqa: F401 — the tools bootstrap; the base root is explicit

base = Path(repo) / 'src' / 'clacoto'
names = sorted(entry.name for entry in base.iterdir()
               if not entry.name.startswith(('__', '.'))
               and (entry.is_dir() or entry.name.endswith('.py')))
for name in names:
    module = name[:-3] if name.endswith('.py') else name
    try:
        importlib.import_module('clacoto.' + module)
    except ImportError as exc:
        # panel_ is a deliberate migration stub: its __init__ raises with the new address.
        if module != 'panel_' or 'moved' not in str(exc):
            raise
import clacoto_tools.browser.browser_pool  # the pool module: playwright must stay behind start()

forbidden = sys.argv[2].split(',')
loaded = [one for one in forbidden if one in sys.modules]
if loaded:
    raise SystemExit('forbidden eager imports: ' + ', '.join(loaded))
print(len(names))
'''


def test_package_imports_load_no_heavy_library():
    """Importing every clacoto package in a clean process loads no forbidden stack.

    A subprocess, not this one: the rest of the suite legitimately loads cv2 and
    playwright at run time, and `sys.modules` here cannot tell the two apart.
    """
    result = subprocess.run(
        [sys.executable, '-c', _IMPORT_ALL_SCRIPT, str(REPO),
         ','.join(FORBIDDEN_EAGER_IMPORTS)],
        capture_output=True, text=True, timeout=120, cwd=str(REPO))
    assert result.returncode == 0, result.stdout + result.stderr
    assert int(result.stdout.strip()) >= 8     # every core package really went through the import


def test_cache_reset_clears_the_path_keyed_caches():
    """The isolation plugin's ecosystem reset drops a seeded root inventory: a tmp_path root must
    not accumulate past the test. The reset lives in the shared plugin, not the conftest. The
    cached recipe root singleton is reset to None so the next test recomputes against its own cwd."""
    from clacoto_tools.tests_ import tests_isolation
    import clacoto.tool_.tool_find as tf
    import clacoto.tool_.recipe.tool_recipe_store as store

    tf._ROOTS_SCAN['/nonexistent/mem-hunt-root'] = [{'name': 'fake'}]
    store._VIEW_MODMAP_CACHE[('/nonexistent/mem-hunt-root',)] = {'dead': 'root'}
    store._ROOT_CACHE = Path('/nonexistent/mem-hunt-root')
    cleared = tests_isolation.tests_isolation_cache_reset()
    assert '/nonexistent/mem-hunt-root' not in tf._ROOTS_SCAN
    assert 'clacoto.tool_.tool_find._ROOTS_SCAN' in cleared
    assert not store._VIEW_MODMAP_CACHE
    assert 'clacoto.tool_.recipe.tool_recipe_store._VIEW_MODMAP_CACHE' in cleared
    assert store._ROOT_CACHE is None
    assert 'clacoto.tool_.recipe.tool_recipe_store._ROOT_CACHE' in cleared


def test_opencv_opencl_stays_disabled_in_tests():
    """The conftest sets OPENCV_OPENCL_RUNTIME=disabled before any cv2 import: the GPU
    runtime costs ~100 MB RSS per worker on a machine with an NVIDIA driver, and the
    synthetic test frames gain nothing from it (identical keypoints and matches).
    """
    assert os.environ.get('OPENCV_OPENCL_RUNTIME') == 'disabled'


def test_no_module_top_heavy_imports_in_source():
    """No source file imports a forbidden heavy library at module top.

    The static net under the package-import guard: that one imports the packages, this one
    reads every source file (submodules and tests included) and flags an import that would
    execute on collection. A heavy name belongs inside the function that needs it or behind
    `function_lazy_importer` — not at the top where every xdist worker pays it.
    """
    libs = set(FORBIDDEN_EAGER_IMPORTS)
    rows = []
    bases = [REPO / one for one in ('src', 'tests', 'hooks', 'scripts', 'bin')]
    files = [path for base in bases if base.exists()
             for path in sorted(base.rglob('*.py')) if '__pycache__' not in path.parts]
    files += [REPO / one for one in ('conftest.py', 'sitecustomize.py', 'setup.py')
              if (REPO / one).exists()]
    for path in files:
        visitor = _ModuleTopImports(libs)
        visitor.visit(ast.parse(path.read_text(encoding='utf-8')))
        rows += [f'{path.relative_to(REPO)}:{lineno}: {name}' for lineno, name in visitor.hits]
    assert not rows, 'module-top heavy imports (move into the function or behind function_lazy_importer):\n' \
                     + '\n'.join(rows)


_COLLECTION_FLOOR_PLUGIN = '''
import os
import sys


def pytest_collection_finish(session):
    forbidden = os.environ['GUARD_FORBIDDEN'].split(',')
    # A test may stand a stub in sys.modules (qdrant_test stubs fastembed): a stub is a
    # bare ModuleType with no __file__ and carries no weight. Only a real library counts.
    loaded = sorted(one for one in forbidden
                    if getattr(sys.modules.get(one), '__file__', None) is not None)
    with open(os.environ['GUARD_RESULT_FILE'], 'w') as handle:
        handle.write(','.join(loaded))
'''


def test_collection_loads_no_heavy_library(tmp_path):
    """Collecting the whole suite in a clean process loads no forbidden heavy library.

    This pins the metric the suite's memory ceiling is judged against: every xdist worker
    collects every test file, so a library present after collection is duplicated into all
    eight workers. A subprocess with the sandbox off (collection only, no tests run) and a
    tiny plugin that records which forbidden names landed in sys.modules.
    """
    plugin = tmp_path / 'collection_floor_plugin.py'
    plugin.write_text(_COLLECTION_FLOOR_PLUGIN, encoding='utf-8')
    result_file = tmp_path / 'loaded.txt'
    env = dict(os.environ)
    env['PYTHONPATH'] = str(tmp_path) + os.pathsep + env.get('PYTHONPATH', '')
    env['GUARD_FORBIDDEN'] = ','.join(FORBIDDEN_EAGER_IMPORTS)
    env['GUARD_RESULT_FILE'] = str(result_file)
    env['CLACOTO_TESTS_SANDBOX_OFF'] = '1'      # collection only: no need for the OS sandbox
    proc = subprocess.run(
        [sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider',
         '-p', 'collection_floor_plugin'],
        capture_output=True, text=True, timeout=300, cwd=str(REPO), env=env)
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-3000:]
    loaded = result_file.read_text(encoding='utf-8').strip()
    assert not loaded, f'heavy libraries loaded at collection (duplicated into every worker): {loaded}'


class _ModuleTopImports(ast.NodeVisitor):
    """Imports executed at module import time: not inside a function, not under
    `if TYPE_CHECKING:` (annotations only), not under `if __name__ == '__main__':`
    (a CLI entry, never run on import). Class bodies and module-level try/except count.
    """

    def __init__(self, libs):
        self.libs = libs
        self.hits = []
        self.func_depth = 0
        self.skip_depth = 0

    def visit_FunctionDef(self, node):
        self.func_depth += 1
        self.generic_visit(node)
        self.func_depth -= 1

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_If(self, node):
        if self._is_type_checking(node.test) or self._is_main_guard(node.test):
            self.skip_depth += 1
            for child in node.body:
                self.visit(child)
            self.skip_depth -= 1
            for child in node.orelse:
                self.visit(child)
        else:
            self.generic_visit(node)

    def visit_Import(self, node):
        for alias in node.names:
            self._record(node.lineno, alias.name)

    def visit_ImportFrom(self, node):
        if node.module and node.level == 0:
            self._record(node.lineno, node.module)

    @staticmethod
    def _is_type_checking(test):
        return (isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING') or \
               (isinstance(test, ast.Attribute) and test.attr == 'TYPE_CHECKING')

    @staticmethod
    def _is_main_guard(test):
        # `__name__ == '__main__'` (either operand order)
        if not isinstance(test, ast.Compare):
            return False
        nodes = [test.left, *test.comparators]
        has_name = any(isinstance(n, ast.Name) and n.id == '__name__' for n in nodes)
        has_main = any(isinstance(n, ast.Constant) and n.value == '__main__' for n in nodes)
        return has_name and has_main

    def _record(self, lineno, name):
        if self.func_depth == 0 and self.skip_depth == 0 and name.split('.')[0] in self.libs:
            self.hits.append((lineno, name))
