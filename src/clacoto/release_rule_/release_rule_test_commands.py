"""The tests_started_uniformly release rule: one specification, findings when it does not hold.

Search: tests_started_uniformly rule, deploy lint tests_started_uniformly, release rule tests_started_uniformly.
Documentation: deploy_lint
"""
from pathlib import Path
import ast
import json
import re
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_relative

DEPLOY_LINT_TEST_COMMAND_KEYS = (
    'test', 'precheck', 'lint', 'smoke', 'dependent_tests', 'dependent_python')

DEPLOY_LINT_TEST_HARDCODED = (
    (re.compile(r'(^|\s)-n\s*\d+\b'), 'a worker count'),
    (re.compile(r'--numprocesses(?:=|\s+)\d+\b'), 'a worker count'),
    (re.compile(r'--dist(?:=|\s+)\S+'), 'a distribution mode'),
    (re.compile(r'MemoryMax\s*=|CLACOTO_TESTS_MEMORY_LIMIT_MB'), 'a memory limit'),
    (re.compile(r'memory_limit_mb'), 'a memory limit'),
)

DEPLOY_LINT_PYTEST_OPTION_FILES = (
    'pyproject.toml', 'pytest.ini', 'setup.cfg', 'tox.ini')

def release_rule_test_commands(context):
    """No test command in the profile and no worker/memory literal in a command or conftest.
    Search: release_rule_test_commands release rule, deploy lint release_rule_test_commands.
    """
    root = Path(context['repo'])
    found = []
    profile = root / '.clacoto' / 'dsh.json'
    if profile.is_file():
        relative = _lint_relative(root, profile)
        try:
            data = json.loads(profile.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            for key in DEPLOY_LINT_TEST_COMMAND_KEYS:
                if key not in data:
                    continue
                found.append(_lint_finding(
                    relative,
                    f'the profile carries a `{key}` command; one launcher starts every test',
                    f'remove `{key}` from the profile; declare test files in '
                    f'[tool.clacoto.tests] tests and values in pyproject.toml, '
                    f'let deploy_.deploy_tests run them'))
            for key, value in data.items():
                if key in DEPLOY_LINT_TEST_COMMAND_KEYS or not isinstance(value, str):
                    continue
                for pattern, name in DEPLOY_LINT_TEST_HARDCODED:
                    if pattern.search(value):
                        found.append(_lint_finding(
                            relative,
                            f'`{key}` hard-codes {name} in a command',
                            'remove the literal; tests.workers, tests.memory_limit_mb '
                            'and tests.dist in the settings are the one source'))
    spots = []
    for name in ('conftest.py',):
        spots.extend(root.rglob(name))
    spots.extend(root / one for one in DEPLOY_LINT_PYTEST_OPTION_FILES
                 if (root / one).is_file())
    for path in sorted(set(spots)):
        try:
            rel_parts = path.relative_to(root).parts
        except ValueError:
            continue
        if '.git' in rel_parts or any(part in ('node_modules', '.venv') for part in rel_parts):
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except OSError:
            continue
        relative = _lint_relative(root, path)
        skip = set()
        if path.name == 'conftest.py':
            try:
                tree = ast.parse(text)
            except SyntaxError:
                tree = None
            if tree is not None:
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                         ast.AsyncFunctionDef)):
                        body = getattr(node, 'body', [])
                        if body and isinstance(body[0], ast.Expr) and isinstance(
                                body[0].value, ast.Constant) and isinstance(
                                body[0].value.value, str):
                            skip.update(range(body[0].lineno, body[0].end_lineno + 1))
        for lineno, line in enumerate(text.splitlines(), 1):
            if lineno in skip:
                continue
            code = line.split('#', 1)[0] if path.name == 'conftest.py' else line
            for pattern, name in DEPLOY_LINT_TEST_HARDCODED:
                if pattern.search(code):
                    found.append(_lint_finding(
                        f'{relative}:{lineno}',
                        f'hard-codes {name} in a test file or pytest option',
                        'remove the literal; tests.workers, tests.memory_limit_mb and '
                        'tests.dist in the settings are the one source'))
    return found
