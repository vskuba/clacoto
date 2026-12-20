"""The adoption of the shared isolation by a test suite: the static check behind the `isolation` line.

One isolation for the whole ecosystem lives in `tests_isolation`, and every suite reaches it
through one line in its root conftest:

    pytest_plugins = ['clacoto_tools.tests_.tests_isolation']

The line must stand at the module level, unconditional. Hidden inside `try:`/`if:` — the old
"is the base installed?" probes — it is skipped exactly on the machine where the base is not
installed: the suite then runs against the **real home** and the report stays green. The other
way around is loud — with the line present and the plugin not importable, pytest fails while
loading the conftest, so a suite without the isolation refuses to start. The conditional form
is the one silent hole, and this module closes it statically, before the suite runs: it reads
the root `conftest.py` with the AST and says what it sees.

What the check says about a repo:

* the root conftest names the plugin at module level — clean, no findings;
* the name stands inside a branch (`try`/`if`/a function) — `stop`: the adoption is conditional;
* the conftest exists but never names the plugin, yet the repo carries test files — `stop`:
  the suite touches the real home;
* no conftest, yet the repo carries test files — `stop`: nothing adopts the isolation;
* no conftest and no own tests — a note: there is no pytest suite here to adopt anything (the
  layer's own checkout vendored under `.clacoto/` is the layer's suite, not this repo's).

The entries are precheck-shaped (`check`/`level`/`where`/`what`); the line itself is wired into
`deploy_precheck`, so every repo of the ecosystem passes it before anything deploys.

Search: conftest adopts the isolation plugin, conditional pytest_plugins finding, repo without isolation adoption, suite starts on the real home
"""
import ast
from pathlib import Path

from clacoto_tools.config_.config_root import (CLACOTO_DIR, CLACOTO_SUBMODULE_DIR,
                                         PROJECT_LEGACY_SUBMODULE_DIR)
from clacoto_tools.file_.file_walk import file_walk

# The check line's name and its strict level — the shape a precheck finding is made of.
TESTS_ISOLATION_ADOPT_CHECK = 'isolation'
TESTS_ISOLATION_ADOPT_STOP = 'stop'

# The canonical registration name of the shared isolation plugin — one copy for the conftest
# lines, the `pytest11` entry point and this check; pytest dedupes the two load ways by name,
# so where the entry point already loaded the plugin, the conftest line costs nothing.
TESTS_ISOLATION_ADOPT_PLUGIN = 'clacoto_tools.tests_.tests_isolation'

# The name pytest reads out of the conftest module namespace; every assignment form the
# declaration may take (`=`, `+=`, the annotated one) is watched on this name.
_ADOPT_TARGET = 'pytest_plugins'


def tests_isolation_adopt_drift(root='.') -> list:
    """The `isolation` findings of one repo: does its conftest adopt the shared isolation?

    Search: conftest adopts the isolation plugin, conditional pytest_plugins finding, repo without a conftest suite

    Args:
        root: the repo root whose root `conftest.py` is read.

    Returns:
        list[dict]: entries `{check, level, where, what}`; an entry with an empty `level` is a
            message about the check itself, not a finding. Empty list — the conftest adopts.
    """
    base = Path(root)
    conftest = base / 'conftest.py'
    if conftest.is_file():
        return _adopt_conftest(conftest, base)
    if _adopt_has_own_tests(base):
        return [_adopt_stop('', 'no root conftest.py, yet the repo carries test files — nothing '
                               'adopts the base isolation; create conftest.py with '
                               f'pytest_plugins = [{TESTS_ISOLATION_ADOPT_PLUGIN!r}]')]
    return [_adopt_note(f'{base.name} has no root conftest.py and no test files — '
                        'isolation adoption not checked')]


def _adopt_conftest(conftest: Path, base: Path) -> list:
    """Findings for a repo that does have a root conftest: where the declaration stands."""
    try:
        tree = ast.parse(conftest.read_text(encoding='utf-8'))
    except (SyntaxError, ValueError, UnicodeDecodeError, OSError) as err:
        return [_adopt_stop('conftest.py',
                            f'the root conftest.py cannot be read for the adoption check: {err}')]
    declared, nested = _adopt_scan(tree)
    if declared:
        return []
    if nested:
        return [_adopt_stop(f'conftest.py:{nested}',
                            'the base isolation is adopted conditionally — inside a branch the '
                            'line is skipped exactly on the machine without the base, and the '
                            'suite runs on the real home; move pytest_plugins = '
                            f'[{TESTS_ISOLATION_ADOPT_PLUGIN!r}] to the module level')]
    if _adopt_has_own_tests(base):
        return [_adopt_stop('conftest.py',
                            'the conftest does not adopt the base isolation — add pytest_plugins = '
                            f'[{TESTS_ISOLATION_ADOPT_PLUGIN!r}] at the module level, '
                            'unconditional; without the plugin the suite runs on the real home')]
    return [_adopt_note(f'{base.name} has a root conftest.py without the adoption line and no '
                        'test files — isolation adoption not checked')]


def _adopt_scan(tree) -> tuple:
    """Where the conftest names the plugin in a `pytest_plugins` assignment: `(top, nested_line)`."""
    module_level = {id(node) for node in tree.body}
    top = False
    nested = 0
    for node in ast.walk(tree):
        value = _adopt_assigned(node)
        if value is None or not _adopt_names_plugin(value):
            continue
        if id(node) in module_level:
            top = True
        elif not nested:
            nested = node.lineno
    return top, nested


def _adopt_assigned(node):
    """The right-hand side of a `pytest_plugins` assignment, None for any other node."""
    if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if any(isinstance(one, ast.Name) and one.id == _ADOPT_TARGET for one in targets):
            return node.value
    return None


def _adopt_names_plugin(value) -> bool:
    """Whether the value tree holds the plugin's registered name as a string constant."""
    return any(isinstance(one, ast.Constant) and one.value == TESTS_ISOLATION_ADOPT_PLUGIN
               for one in ast.walk(value))


def _adopt_has_own_tests(base: Path) -> bool:
    """Whether the repo carries its own pytest files; the vendored layer checkout is not its suite."""
    vendored = {Path(CLACOTO_DIR).name, CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR}
    files = file_walk(base, ('.py',), prune=lambda folder: Path(folder).name in vendored)
    return any(path.name.endswith('_test.py') or path.name.startswith('test_') for path in files)


def _adopt_stop(where: str, what: str) -> dict:
    """A finding that holds the deploy: the isolation is skipped where it is needed."""
    return {'check': TESTS_ISOLATION_ADOPT_CHECK, 'level': TESTS_ISOLATION_ADOPT_STOP,
            'where': where, 'what': what}


def _adopt_note(what: str, where: str = '') -> dict:
    """A message about the check itself, not a finding: `level` is empty on purpose."""
    return {'check': TESTS_ISOLATION_ADOPT_CHECK, 'level': '', 'where': where, 'what': what}
