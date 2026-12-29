"""The adoption of the shared isolation by a test suite: the static check behind the `isolation` line.

One isolation for the whole ecosystem lives in `tests_isolation`, and a suite reaches it only by
SAYING SO — one of three declarations, every one of them written by the project itself:

    pytest_plugins = ['clacoto_tools.tests_.tests_isolation']        # root conftest.py

    [project.entry-points.pytest11]
    "clacoto_tools.tests_.tests_isolation" = "clacoto_tools.tests_.tests_isolation"

    addopts = -p clacoto_tools.tests_.tests_isolation                # pytest ini / pyproject addopts

The second channel is a project's OWN manifest: a repo that ships the plugin as its own `pytest11`
entry has declared it, and that counts — it is read from the repo's `pyproject.toml`, never from an
installed package. `clacoto-tools` itself declares no `pytest11` entry, so having the distribution
in the interpreter switches nothing on: an install is not a choice, and a suite that never chose the
isolation runs against the real home.

The conftest line must stand at the module level, unconditional. Hidden inside `try:`/`if:` —
the old "is the base installed?" probes — it is skipped exactly on the machine where the base is
not installed: the suite then runs against the **real home** and the report stays green. Both
`clacoto.` and `clacoto_tools.` spellings of the plugin module are accepted (the core is moving to
`clacoto_tools` imports).

What the check says about a repo:

* the root conftest names the plugin at module level, or a pyproject `pytest11` entry / pytest
  ini `-p` names a `tests_.tests_isolation` module — clean, no findings;
* the name stands inside a branch (`try`/`if`/a function) and no other channel adopts —
  `stop`: the adoption is conditional;
* the conftest exists but never names the plugin, no entry point / `-p` adopts, yet the repo
  carries test files — `stop`: the suite touches the real home;
* no conftest, no other channel, yet the repo carries test files — `stop`: nothing adopts the
  isolation;
* no conftest and no own tests — a note: there is no pytest suite here to adopt anything (the
  layer's own checkout vendored under `.clacoto/` is the layer's suite, not this repo's).

The entries are precheck-shaped (`check`/`level`/`where`/`what`); the line itself is wired into
`deploy_precheck`, so every repo of the ecosystem passes it before anything deploys.

Search: conftest adopts the isolation plugin, conditional pytest_plugins finding, pytest11
Documentation: tests_isolation
entry point adoption, pytest addopts -p adoption, repo without isolation adoption, suite starts
on the real home
"""
import ast
import configparser
import shlex
from pathlib import Path

from clacoto_tools.config_.config_root import (CLACOTO_DIR, CLACOTO_SUBMODULE_DIR,
                                         PROJECT_LEGACY_SUBMODULE_DIR)
from clacoto_tools.file_.file_walk import file_walk

# The check line's name and its strict level — the shape a precheck finding is made of.
TESTS_ISOLATION_ADOPT_CHECK = 'isolation'
TESTS_ISOLATION_ADOPT_STOP = 'stop'

# The canonical registration name of the shared isolation plugin — one copy for the conftest
# lines, a project's own `pytest11` entry and this check; pytest dedupes the load ways by name, so
# where a project declares the plugin twice, the second declaration costs nothing.
TESTS_ISOLATION_ADOPT_PLUGIN = 'clacoto_tools.tests_.tests_isolation'

# The module tail every spelling of the plugin shares: `clacoto.tests_.tests_isolation`,
# `clacoto_tools.tests_.tests_isolation`; a string naming the plugin is judged by this tail.
_TESTS_ISOLATION_MODULE_TAIL = ('tests_', 'tests_isolation')

# The name pytest reads out of the conftest module namespace; every assignment form the
# declaration may take (`=`, `+=`, the annotated one) is watched on this name.
_ADOPT_TARGET = 'pytest_plugins'

# The ini files pytest reads addopts from, with the section each uses.
_PYTEST_INI_FILES = (('pytest.ini', 'pytest'), ('setup.cfg', 'tool:pytest'),
                     ('tox.ini', 'pytest'))


def tests_isolation_adopt_drift(root='.') -> list:
    """The `isolation` findings of one repo: does it adopt the shared isolation?

    Search: conftest adopts the isolation plugin, conditional pytest_plugins finding, pytest11
    entry point adoption, pytest addopts -p adoption, repo without a conftest suite

    Args:
        root: the repo root whose root `conftest.py`, `pyproject.toml` and pytest ini are
            read.

    Returns:
        list[dict]: entries `{check, level, where, what}`; an entry with an empty `level` is a
            message about the check itself, not a finding. Empty list — the isolation is
            adopted by at least one channel.
    """
    base = Path(root)
    conftest = base / 'conftest.py'
    if conftest.is_file():
        try:
            tree = ast.parse(conftest.read_text(encoding='utf-8'))
        except (SyntaxError, ValueError, UnicodeDecodeError, OSError) as err:
            return [_adopt_stop('conftest.py',
                                f'the root conftest.py cannot be read for the adoption check: {err}')]
        declared, nested = _adopt_scan(tree)
        if declared:
            return []
        if _adopt_pyproject(base) or _adopt_pytest_ini(base):
            return []
        if nested:
            return [_adopt_stop(f'conftest.py:{nested}',
                                'the base isolation is adopted conditionally — inside a branch the '
                                'line is skipped exactly on the machine without the base, and the '
                                'suite runs on the real home; move pytest_plugins = '
                                f'[{TESTS_ISOLATION_ADOPT_PLUGIN!r}] to the module level')]
        if _adopt_has_own_tests(base):
            return [_adopt_stop('conftest.py',
                                'the conftest does not adopt the base isolation — add '
                                f'pytest_plugins = [{TESTS_ISOLATION_ADOPT_PLUGIN!r}] at the '
                                'module level, unconditional, or name the plugin in a pyproject '
                                'pytest11 entry point / pytest addopts -p; without it the suite '
                                'runs on the real home')]
        return [_adopt_note(f'{base.name} has a root conftest.py without the adoption line and no '
                            'test files — isolation adoption not checked')]
    if _adopt_pyproject(base) or _adopt_pytest_ini(base):
        return []
    if _adopt_has_own_tests(base):
        return [_adopt_stop('', 'no root conftest.py, yet the repo carries test files — nothing '
                               'adopts the base isolation; create conftest.py with '
                               f'pytest_plugins = [{TESTS_ISOLATION_ADOPT_PLUGIN!r}], or name '
                               'the plugin in a pyproject pytest11 entry point / pytest addopts '
                               '-p')]
    return [_adopt_note(f'{base.name} has no root conftest.py and no test files — '
                        'isolation adoption not checked')]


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
    """Whether the value tree holds a `tests_.tests_isolation` module name as a string."""
    return any(isinstance(one, ast.Constant) and isinstance(one.value, str)
               and _adopt_is_isolation_module(one.value)
               for one in ast.walk(value))


def _adopt_is_isolation_module(name: str) -> bool:
    """Whether a string names a `*.tests_.tests_isolation` plugin module (both prefixes)."""
    value = name.strip()
    if ':' in value:
        value = value.split(':', 1)[0]
    parts = value.split('.')
    return (len(parts) >= 3 and tuple(parts[-2:]) == _TESTS_ISOLATION_MODULE_TAIL
            and all(part.isidentifier() for part in parts))


def _adopt_pyproject(base: Path) -> bool:
    """Whether `pyproject.toml` adopts the isolation via a `pytest11` entry or `addopts -p`."""
    manifest = base / 'pyproject.toml'
    if not manifest.is_file():
        return False
    try:
        text = manifest.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return False
    data = _adopt_toml(text)
    if data is None:
        return _adopt_pyproject_text(text)
    project = data.get('project') if isinstance(data, dict) else None
    if isinstance(project, dict):
        groups = project.get('entry-points')
        if isinstance(groups, dict):
            points = groups.get('pytest11')
            if isinstance(points, dict) and any(
                    isinstance(value, str) and _adopt_is_isolation_module(value)
                    for value in points.values()):
                return True
    tool = data.get('tool') if isinstance(data, dict) else None
    pytest = tool.get('pytest') if isinstance(tool, dict) else None
    ini = pytest.get('ini_options') if isinstance(pytest, dict) else None
    if isinstance(ini, dict) and _adopt_addopts_value(ini.get('addopts')):
        return True
    return False


def _adopt_toml(text: str):
    """Parse `pyproject.toml`; None when `tomllib` is absent, `{}` when it cannot parse it."""
    try:
        import tomllib
    except ImportError:                     # Python 3.10: the text fallback answers
        return None
    try:
        data = tomllib.loads(text)
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _adopt_pyproject_text(text: str) -> bool:
    """Read the two pyproject channels by text when `tomllib` is absent (Python 3.10)."""
    section = ''
    for raw in text.splitlines():
        line = raw.split('#', 1)[0].strip()
        if line.startswith('[') and line.endswith(']'):
            section = line.strip('[]').strip().strip('"\'')
            continue
        if '=' not in line:
            continue
        key, _, value = line.partition('=')
        value = value.strip().strip('"\'')
        if section == 'project.entry-points.pytest11' \
                and _adopt_is_isolation_module(value):
            return True
        if section == 'tool.pytest.ini_options' and key.strip() == 'addopts' \
                and _adopt_addopts_value(value):
            return True
    return False


def _adopt_pytest_ini(base: Path) -> bool:
    """Whether a pytest ini file adopts the isolation via `addopts -p`."""
    for name, section in _PYTEST_INI_FILES:
        path = base / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding='utf-8')
            parser = configparser.RawConfigParser(interpolation=None)
            parser.read_string(text)
            if parser.has_section(section) \
                    and _adopt_addopts_value(parser.get(section, 'addopts', fallback='')):
                return True
        except (OSError, UnicodeDecodeError, configparser.Error):
            continue
    return False


def _adopt_addopts_value(value) -> bool:
    """Whether an `addopts` value (string or list) carries `-p <isolation module>`."""
    if isinstance(value, str):
        return _adopt_addopts_names(value)
    if isinstance(value, (list, tuple)):
        return _adopt_addopts_names(' '.join(one for one in value if isinstance(one, str)))
    return False


def _adopt_addopts_names(value: str) -> bool:
    """Whether an `addopts` token line passes the isolation module to pytest `-p`."""
    try:
        tokens = shlex.split(value)
    except ValueError:
        tokens = value.split()
    for index, token in enumerate(tokens):
        if token == '-p':
            if index + 1 < len(tokens) and _adopt_is_isolation_module(tokens[index + 1]):
                return True
        elif token.startswith('-p') and len(token) > 2:
            if _adopt_is_isolation_module(token[2:].lstrip('=')):
                return True
    return False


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
