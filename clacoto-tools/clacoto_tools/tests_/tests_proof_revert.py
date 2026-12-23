"""Check 2: put each changed function back to its old body and see a test fall.

Search: revert changed function, old body fails test, weak test revert, signature-only failure
Documentation: tests_proof

A test that stays green when the function it guards goes back to its old
body guards nothing. This check works in temporary copies of the new code:
one changed function at a time is spliced back to its old body, and only
the tests that execute it (from check 1's coverage map) are run. At least
one must fail; if none does, the function is listed as weak. Up to four
functions are checked side by side, each in its own copy, stopping at the
first test that falls. A run that hits its time limit reports
`not finished` instead of silence. When the executing tests are already
red on the new code, nothing can be said: one `baseline_red` line names
them all.

When the signature changed too, a failure may come only from the new call
sites: the old body under the new signature is tried first. Only when that
stays green and the full old definition falls is the failure reported apart
as `signature_only` — it proves the call sites, not the logic.
"""
import ast
import concurrent.futures
import shutil
import subprocess
import tempfile
from pathlib import Path

import clacoto_tools.tests_.tests_proof_lang_python as lang_python

_IGNORE = shutil.ignore_patterns(
    '.git', '__pycache__', '.pytest_cache', '.venv', 'node_modules', '.mypy_cache')
_MAX_PARALLEL = 4


def tests_proof_revert_run(ctx: dict, coverage) -> list:
    """Run check 2 and return the findings, sorted by file and function.

    Search: run revert check, splice old bodies and rerun executing tests
    Args:
        ctx: `{'repo', 'base', 'head', 'command'}` for the change.
        coverage: the coverage map from check 1, or `None` when check 1
            was skipped — then no test selection exists and every changed
            function is reported as `no_test_executes`.
    """
    repo, base, head, command = ctx['repo'], ctx['base'], ctx['head'], ctx['command']
    changed = lang_python.tests_proof_lang_python_changed_functions(repo, base, head)
    candidates = [item for item in changed
                  if not item['is_new']
                  and not _is_test_function(item)
                  and not _code_equivalent(item['old_source'], item['new_source'])]
    if not candidates:
        return []
    per_test = (coverage or {}).get('per_test', {})
    candidates.sort(key=lambda item: (item['file'], item['qualified']))
    with tempfile.TemporaryDirectory(prefix='tests_proof_revert_') as tmp:
        results = []
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=min(_MAX_PARALLEL, len(candidates))) as pool:
            futures = [
                pool.submit(_revert_worker, Path(tmp) / f'copy-{index}',
                            candidates[index::min(_MAX_PARALLEL, len(candidates))],
                            repo, command, per_test)
                for index in range(min(_MAX_PARALLEL, len(candidates)))]
            for future in concurrent.futures.as_completed(futures):
                results.append(future.result())
    findings = []
    red_names = set()
    for worker_findings, worker_red in results:
        findings.extend(worker_findings)
        red_names.update(worker_red)
    if red_names:
        findings.append({
            'check': 'revert',
            'kind': 'baseline_red',
            'file': '',
            'line': 0,
            'message': 'baseline red: ' + ', '.join(sorted(red_names)),
        })
    findings.sort(key=lambda item: (item['file'], item['line'] or 0, item['kind']))
    return findings


def _is_test_function(item: dict) -> bool:
    """Whether the changed function is a test itself, not code a test guards.

    Search: changed test function, revert a test function
    """
    return item['qualified'].rsplit('.', 1)[-1].startswith('test_')


def _code_equivalent(old_source: str, new_source: str) -> bool:
    """Whether two function sources differ only in docstrings, comments and layout.

    Search: docstring-only change, function text changed but code the same
    """
    old = _code_tree(old_source)
    new = _code_tree(new_source)
    return old is not None and old == new


def _code_tree(source: str):
    """The syntax tree with docstrings removed, as text; None on a syntax error."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree, include_attributes=False)


def _revert_worker(copy: Path, items: list, repo, command, per_test: dict) -> tuple:
    """Revert a worker's functions, one at a time, in its own copy of the repo.

    Search: revert worker, own copy per worker, parallel revert functions
    """
    shutil.copytree(repo, copy, ignore=_IGNORE)
    try:
        findings = []
        red_names = set()
        baseline = {}
        for item in items:
            item_findings, item_red = _revert_one(
                copy, item, command, per_test, baseline, repo)
            findings.extend(item_findings)
            red_names.update(item_red)
        return findings, red_names
    finally:
        shutil.rmtree(copy, ignore_errors=True)


def _revert_one(copy: Path, item: dict, command, per_test: dict, baseline: dict, repo) -> tuple:
    """Revert one function in the copy and classify the result.

    Search: revert one function, classify weak or signature-only
    """
    path = copy / item['file']
    original = path.read_text(encoding='utf-8')
    nodes = _executing_tests(item, per_test, repo)
    if not nodes:
        return [_finding(item, 'no_test_executes',
                         'no test executes this function')], set()
    key = tuple(sorted(nodes))
    if key not in baseline:
        try:
            baseline[key] = lang_python.tests_proof_lang_python_tests_run(
                copy, command, sorted(nodes))
        except subprocess.TimeoutExpired:
            return [_finding(item, 'not_finished',
                             'not finished: tests did not finish after 300 s')], set()
    code, failed = baseline[key]
    if code != 0:
        return [], set(failed)
    if not item['signature_changed']:
        path.write_text(lang_python.tests_proof_lang_python_splice(
            original, item['new_range'], item['old_source']), encoding='utf-8')
        try:
            code, _ = lang_python.tests_proof_lang_python_tests_run(
                copy, command, sorted(nodes), stop_at_first=True)
        except subprocess.TimeoutExpired:
            return [_finding(item, 'not_finished',
                             'not finished: tests did not finish after 300 s')], set()
        finally:
            path.write_text(original, encoding='utf-8')
        if code == 0:
            return _control(copy, item, command, nodes, repo)
        return [], set()
    # Signature changed: old body under the new signature first.
    path.write_text(lang_python.tests_proof_lang_python_splice(
        original, item['new_range'], item['old_source'], body_only=True),
        encoding='utf-8')
    try:
        code, _ = lang_python.tests_proof_lang_python_tests_run(
            copy, command, sorted(nodes), stop_at_first=True)
    except subprocess.TimeoutExpired:
        return [_finding(item, 'not_finished',
                         'not finished: tests did not finish after 300 s')], set()
    finally:
        path.write_text(original, encoding='utf-8')
    if code != 0:
        return [], set()
    path.write_text(lang_python.tests_proof_lang_python_splice(
        original, item['new_range'], item['old_source']), encoding='utf-8')
    try:
        code, _ = lang_python.tests_proof_lang_python_tests_run(
            copy, command, sorted(nodes), stop_at_first=True)
    except subprocess.TimeoutExpired:
        return [_finding(item, 'not_finished',
                         'not finished: tests did not finish after 300 s')], set()
    finally:
        path.write_text(original, encoding='utf-8')
    if code != 0:
        return [_finding(item, 'signature_only',
                         'only the old signature fails; the old body under the new signature does not')], set()
    return _control(copy, item, command, nodes, repo)


def _control(copy: Path, item: dict, command, nodes: list, repo) -> tuple:
    """Prove the copy is what the tests run before calling a function weak.

    Search: control a weak finding, raise AssertionError in the copy, not from copy
    """
    path = copy / item['file']
    original = path.read_text(encoding='utf-8')
    control = _control_source(item['new_source'])
    if control is None:
        return [_finding(item, 'cannot_tell',
                         'cannot build the AssertionError control body')], set()
    path.write_text(lang_python.tests_proof_lang_python_splice(
        original, item['new_range'], control), encoding='utf-8')
    try:
        code, _ = lang_python.tests_proof_lang_python_tests_run(
            copy, command, sorted(nodes), stop_at_first=True)
    except subprocess.TimeoutExpired:
        return [_finding(item, 'not_finished',
                         'not finished: tests did not finish after 300 s')], set()
    finally:
        path.write_text(original, encoding='utf-8')
    if code != 0:
        return [_finding(item, 'weak',
                         'no executing test fails with the old body')], set()
    loaded = lang_python.tests_proof_lang_python_loaded_files(
        copy, command, sorted(nodes), item['qualified'])
    target = str((copy / item['file']).resolve())
    others = [str(Path(name).resolve()) for name in loaded
              if str(Path(name).resolve()) != target]
    if not others:
        return [_finding(item, 'cannot_tell',
                         'tests stay green with AssertionError; no loaded file observed')], set()
    return [_finding(
        item, 'not_from_copy',
        f'tests stay green with AssertionError; tests load {_display_path(others[0], copy, repo)}')], set()


def _control_source(new_source: str):
    """The function definition with `raise AssertionError` as its body.

    Search: build an AssertionError body, replace function body for control
    """
    try:
        tree = ast.parse(new_source)
    except SyntaxError:
        return None
    node = None
    for child in tree.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            node = child
            break
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
        return None
    lines = new_source.splitlines()
    if node.body[0].lineno == node.lineno:
        # A one-line `def f(): return x` has its body on the header line.
        prefix = lines[node.lineno - 1][:node.body[0].col_offset].rstrip()
        header = lines[:node.lineno - 1] + [prefix]
        indent = ' ' * (node.col_offset + 4)
    else:
        header = lines[:node.body[0].lineno - 1]
        indent = ' ' * node.body[0].col_offset
    return '\n'.join(header + [indent + 'raise AssertionError'])


def _display_path(path: str, copy: Path, repo) -> str:
    """A stable display path: copy-relative, then repo-relative, then absolute.

    Search: display the loaded file path, stable path for finding message
    """
    target = Path(path).resolve()
    for root in (Path(copy).resolve(), Path(repo).resolve()):
        try:
            return target.relative_to(root).as_posix()
        except ValueError:
            continue
    return str(target)


def _executing_tests(item: dict, per_test: dict, repo) -> list:
    """Test nodes whose executed lines intersect the function's new range.

    Search: tests executing a function, select tests by function range
    """
    # Coverage lines are (absolute path, line); only this file counts.
    target = str((Path(repo) / item['file']).resolve())
    return [nodeid for nodeid, lines in per_test.items()
            if any(path == target and item['new_range'][0] <= line <= item['new_range'][1]
                   for path, line in lines)]


def _finding(item: dict, kind: str, message: str) -> dict:
    """One revert finding for a changed function.

    Search: build revert finding, function finding from range
    """
    return {
        'check': 'revert',
        'kind': kind,
        'file': item['file'],
        'line': item['new_range'][0],
        'message': f"{item['qualified']}: {message}",
    }
