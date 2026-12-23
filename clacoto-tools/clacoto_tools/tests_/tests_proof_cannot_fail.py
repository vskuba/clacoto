"""Check 4: a changed test cannot fail whatever the code does.

Search: test cannot fail, no assertion test, constant assertion, assertion after return
Documentation: tests_proof

A test that never asserts is green for any code. This check reads the syntax
trees of the changed test files: a test with no assertion at all (an assert,
pytest.raises/warns, mock.assert_*, or a call of a helper that asserts in
the test file or a conftest.py), a constant assertion, an assertion after an
unconditional return, and an assertion inside if or except that is the only
one in the test and did not run in the trace are reported. Confirmations in
tests_proof_confirms.json are bound to the test's content; editing the test
expires its confirmation.
"""
import ast
import hashlib
import json
import operator
from pathlib import Path

import clacoto_tools.tests_.tests_proof_lang_python as lang_python


def tests_proof_cannot_fail_run(ctx: dict) -> list:
    """Run the cannot-fail check and return its findings.

    Search: run cannot-fail check, find tests with no assertion or constant assert
    Args:
        ctx: `{'repo', 'base', 'head', 'command'}` for the change.
    """
    repo, base, head, command = ctx['repo'], ctx['base'], ctx['head'], ctx['command']
    files = lang_python.tests_proof_lang_python_tests_changed_files(repo, base, head)
    if not files:
        return []
    confirms = _confirms(repo, 'cannot_fail')
    findings = []
    conditional = []
    for path in files:
        if Path(path).name == 'conftest.py':
            continue
        source = lang_python.tests_proof_lang_python_file_text(repo, head, path)
        if not source:
            continue
        lines = source.splitlines()
        tests = _tests(source, lines)
        if not tests:
            continue
        defs = _helper_defs(repo, path, source)
        for qualified in sorted(tests):
            test = tests[qualified]
            scope = test['source']
            confirmed = (path, tests_proof_cannot_fail_hash(scope)) in confirms
            if confirmed:
                continue
            findings.extend(_static_findings(path, qualified, test, defs))
            conditional.extend(_conditional_candidates(
                path, qualified, test, defs, conditional))
    if conditional:
        findings.extend(_conditional_findings(repo, command, conditional))
    findings.sort(key=lambda item: (item['file'], item['line'] or 0, item['kind']))
    return findings


def tests_proof_cannot_fail_hash(text: str) -> str:
    """Hash binding a confirmation to the content of one test.

    Search: confirmation hash for a test, bind confirm to test content
    """
    return hashlib.sha256(text.strip().encode('utf-8')).hexdigest()


def _confirms(repo, check: str) -> set:
    """Confirmations for this check by `(file, content hash)`.

    Search: load confirmations for a check, read tests_proof confirms
    """
    path = Path(repo) / 'tests_proof_confirms.json'
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding='utf-8'))
    return {
        (entry['file'], entry['hash'])
        for entry in data.get('confirms', [])
        if entry.get('check') == check
    }


def _tests(source: str, lines: list) -> dict:
    """Test functions by qualified name with node, source and line.

    Search: collect tests from a test file, map test names to nodes
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name.startswith('test_'):
                    qualified = f'{prefix}.{child.name}' if prefix else child.name
                    start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                    found[qualified] = {
                        'node': child,
                        'source': '\n'.join(lines[start - 1:child.end_lineno]),
                        'line': child.lineno,
                        'qualname': '::'.join(qualified.split('.')),
                    }
            elif isinstance(child, ast.ClassDef):
                visit(child, f'{prefix}.{child.name}' if prefix else child.name)

    visit(tree, '')
    return found


def _helper_defs(repo, path, source) -> dict:
    """Functions of the test file and its conftest.py by name.

    Search: helper functions that assert, test file and conftest helpers
    """
    defs = {}
    _add_defs(source, defs)
    root = Path(repo).resolve()
    directory = (root / path).resolve().parent
    while True:
        conftest = directory / 'conftest.py'
        if conftest.exists() and conftest != (root / path).resolve():
            try:
                _add_defs(conftest.read_text(encoding='utf-8'), defs)
            except (OSError, UnicodeDecodeError):
                pass
        if directory == root or directory.parent == directory:
            break
        directory = directory.parent
    resolved = {}
    for name, nodes in defs.items():
        resolved[name] = any(_function_asserts(node, defs, set())
                             for node in nodes)
    return resolved


def _add_defs(source: str, defs: dict) -> None:
    """Add function definitions of one source to a name-to-nodes map.

    Search: collect helper definitions, map helper names to nodes
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.setdefault(node.name, []).append(node)


def _function_asserts(node, defs: dict, seen: set) -> bool:
    """Whether a helper asserts directly or through another helper.

    Search: does a helper assert, follow helper calls to assertions
    """
    if id(node) in seen:
        return False
    seen.add(id(node))
    for child in ast.walk(node):
        if child is not node and isinstance(
                child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(child, ast.Assert):
            return True
        if isinstance(child, (ast.With, ast.AsyncWith)):
            for item in child.items:
                if isinstance(item.context_expr, ast.Call):
                    name = _dotted(item.context_expr.func).rsplit('.', 1)[-1]
                    if name in ('raises', 'warns'):
                        return True
        if isinstance(child, ast.Call):
            dotted = _dotted(child.func)
            last = dotted.rsplit('.', 1)[-1]
            if last.startswith('assert_'):
                return True
            if isinstance(child.func, ast.Name):
                for target in defs.get(child.func.id, []):
                    if target is not node and _function_asserts(target, defs, seen):
                        return True
    return False


def _static_findings(path, qualified, test, defs) -> list:
    """Findings that need no trace: no assertion, constant, after return.

    Search: static cannot-fail findings, no assertion and constant assert
    """
    node = test['node']
    findings = []
    assertions = _assertion_sites(node, defs)
    if not assertions:
        findings.append(_finding(
            path, test['line'], 'no_assertion',
            f'{qualified}: test has no assertion'))
    for child in _walk_test(node):
        if isinstance(child, ast.Assert) and _constant_assertion(child.test):
            findings.append(_finding(
                path, child.lineno, 'constant_assertion',
                f'{qualified}: constant assertion: {_unparse(child)}'))
    for line, text in _after_return_assertions(node):
        findings.append(_finding(
            path, line, 'after_return',
            f'{qualified}: assertion after an unconditional return: {text}'))
    return findings


def _walk_test(node):
    """Walk a test body without entering nested functions or classes.

    Search: statements of a test, walk one test without nested definitions
    """
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop(0)
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        yield child
        stack = list(ast.iter_child_nodes(child)) + stack


def _assertion_sites(node, defs) -> list:
    """Assertion constructs in one test: assert, raises/warns, mock, helper.

    Search: assertions of a test, count assertion sites in a test
    """
    found = []

    def visit(current):
        for child in ast.iter_child_nodes(current):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Assert):
                found.append({'kind': 'assert', 'node': child, 'line': child.lineno})
                continue
            if isinstance(child, (ast.With, ast.AsyncWith)):
                matched = False
                for item in child.items:
                    if isinstance(item.context_expr, ast.Call):
                        last = _dotted(item.context_expr.func).rsplit('.', 1)[-1]
                        if last in ('raises', 'warns'):
                            matched = True
                if matched:
                    found.append({'kind': 'raises', 'node': child, 'line': child.lineno})
            if isinstance(child, ast.Call):
                dotted = _dotted(child.func)
                last = dotted.rsplit('.', 1)[-1]
                if last.startswith('assert_'):
                    found.append({'kind': 'mock_assert', 'node': child,
                                  'line': child.lineno})
                    continue
                if isinstance(child.func, ast.Name) and defs.get(child.func.id):
                    found.append({'kind': 'helper', 'node': child,
                                  'line': child.lineno})
                    continue
            visit(child)

    visit(node)
    return found


def _constant_assertion(expr) -> bool:
    """Whether an assertion expression is always true whatever the code does.

    Search: constant assertion expression, assert true or same expression
    """
    if _constant_truth(expr) is True:
        return True
    if isinstance(expr, ast.Compare):
        if len(expr.ops) == 1 and isinstance(expr.ops[0], (ast.Eq, ast.Is)) \
                and ast.dump(expr.left) == ast.dump(expr.comparators[0]):
            return True
        return _constant_compare(expr) is True
    return False


def _constant_truth(expr):
    """Truth value of a literal expression, or None when it is not constant.

    Search: literal truth value, constant truth of an assertion expression
    """
    if isinstance(expr, ast.Constant):
        return bool(expr.value)
    if isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
        return bool(expr.elts)
    if isinstance(expr, ast.Dict):
        return bool(expr.keys)
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        inner = _constant_truth(expr.operand)
        if inner is None:
            return None
        return not inner
    return None


def _constant_compare(expr):
    """Truth of a comparison of literal values, or None when unknown.

    Search: literal comparison truth, constant comparison of literals
    """
    operators = {ast.Eq: operator.eq, ast.NotEq: operator.ne,
                 ast.Lt: operator.lt, ast.LtE: operator.le,
                 ast.Gt: operator.gt, ast.GtE: operator.ge,
                 ast.Is: operator.is_, ast.IsNot: operator.is_not,
                 ast.In: lambda a, b: a in b,
                 ast.NotIn: lambda a, b: a not in b}
    try:
        left = ast.literal_eval(expr.left)
        rights = [ast.literal_eval(item) for item in expr.comparators]
    except (ValueError, TypeError, SyntaxError):
        return None
    current = left
    for op, right in zip(expr.ops, rights):
        function = operators.get(type(op))
        if function is None:
            return None
        if not function(current, right):
            return False
        current = right
    return True


def _after_return_assertions(node) -> list:
    """Assertions that follow an unconditional return in a test block.

    Search: assertion after return, unreachable assertion in a test
    """
    found = []

    def scan_statements(statements):
        returned = False
        for statement in statements:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef,
                                      ast.ClassDef)):
                continue
            if returned:
                for child in ast.walk(statement):
                    if isinstance(child, ast.Assert):
                        found.append((child.lineno, _unparse(child)))
                continue
            if isinstance(statement, ast.Return):
                returned = True
                continue
            for body_field in ('body', 'orelse', 'finalbody'):
                block = getattr(statement, body_field, None)
                if isinstance(block, list):
                    scan_statements(block)
            for handler in getattr(statement, 'handlers', []) or []:
                scan_statements(handler.body)

    scan_statements(node.body)
    return found


def _conditional_candidates(path, qualified, test, defs, existing) -> list:
    """Conditional-only assertions that the trace still has to judge.

    Search: assertion only inside if or except, conditional assertion candidate
    """
    sites = _assertion_sites(test['node'], defs)
    if len(sites) != 1:
        return []
    site = sites[0]
    if not _inside_if_or_except(test['node'], site['node']):
        return []
    return [{
        'path': path,
        'qualified': qualified,
        'line': site['line'],
        'test': test,
    }]


def _inside_if_or_except(test, target) -> bool:
    """Whether a node sits inside an if statement or except handler.

    Search: assertion inside if or except, conditional assertion ancestry
    """
    def search(node, inside):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                continue
            if child is target:
                return inside
            child_inside = inside or isinstance(child, (ast.If, ast.ExceptHandler))
            if search(child, child_inside):
                return True
        return False

    return search(test, False)


def _conditional_findings(repo, command, candidates: list) -> list:
    """Resolve conditional candidates against one trace of the test files.

    Search: check conditional assertion ran in trace, unrun conditional assertion
    """
    files = sorted({item['path'] for item in candidates})
    try:
        coverage = lang_python.tests_proof_lang_python_coverage(
            repo, command, files)
    except Exception:
        coverage = {'per_test': {}, 'session': set(), 'returncode': 1}
    findings = []
    for item in candidates:
        path = item['path']
        test = item['test']
        nodes = _nodeids(coverage.get('per_test', {}), path, test['qualname'])
        if not nodes:
            findings.append(_finding(
                path, item['line'], 'cannot_tell',
                f"{item['qualified']}: trace did not run this test"))
            continue
        target = str((Path(repo) / path).resolve())
        ran = any(
            any(absolute == target and line == item['line']
                for absolute, line in coverage['per_test'][node])
            for node in nodes)
        if not ran:
            findings.append(_finding(
                path, item['line'], 'conditional_assertion',
                f"{item['qualified']}: assertion inside if or except did not run"))
    return findings


def _nodeids(per_test: dict, path: str, qualname: str) -> list:
    """Trace nodeids belonging to one test function in one file.

    Search: find trace nodes of a test, nodeid for test function
    """
    wanted = qualname.split('::')
    function = wanted[-1]
    class_name = wanted[-2] if len(wanted) >= 2 else None
    found = []
    for nodeid in per_test:
        parts = nodeid.split('::')
        if len(parts) < 2:
            continue
        node_path = parts[0].replace('\\', '/')
        if not (path == node_path or path.endswith('/' + node_path)
                or node_path.endswith('/' + path)):
            continue
        names = parts[1:]
        last = names[-1].split('[', 1)[0]
        if last != function:
            continue
        if class_name and (len(names) < 2 or names[-2] != class_name):
            continue
        found.append(nodeid)
    return found


def _finding(path, line, kind, message) -> dict:
    """One cannot-fail finding.

    Search: build cannot-fail finding, finding shape for a test
    """
    return {
        'check': 'cannot_fail',
        'kind': kind,
        'file': path,
        'line': line,
        'message': message,
    }


def _dotted(node) -> str:
    """Dotted name of a Name/Attribute chain, empty otherwise.

    Search: dotted name from syntax node, attribute chain name
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f'{base}.{node.attr}' if base else node.attr
    return ''


def _unparse(node) -> str:
    """Unparsed source of a syntax node, used in messages.

    Search: node text for a finding message, unparse a syntax node
    """
    try:
        return ast.unparse(node)
    except Exception:
        return ast.dump(node)
