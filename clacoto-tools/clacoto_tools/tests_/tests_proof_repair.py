"""Check 5: a change that says it fixes a fault has a test that fails on base.

Search: fix proven by test, test fails on old code, new name only
Documentation: tests_proof

Only a change whose commit subject starts with `fix` (or is run with
`--fix`) is judged. The tests of head are run over the head sources and over
the base sources in a copy. At least one test must fail on the base sources
and pass on the head. A test that fails on the base only because a name does
not exist there is `new_name_only` and does not count. There is no
confirmation for this check.
"""
import ast
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import clacoto_tools.tests_.tests_proof_lang_python as lang_python

_IGNORE = shutil.ignore_patterns(
    '.git', '__pycache__', '.pytest_cache', '.venv', 'node_modules', '.mypy_cache')
_NAME_PATTERNS = (
    re.compile(r'\bNameError\b'),
    re.compile(r'\bImportError\b'),
    re.compile(r'\bModuleNotFoundError\b'),
    re.compile(r"module '[^']+' has no attribute '[^']+'"),
    re.compile(r"type object '[^']+' has no attribute '[^']+'"),
)


def tests_proof_repair_run(ctx: dict) -> list:
    """Run the fix check when the change says it repairs a fault.

    Search: run fix check, prove a fix with a failing old test
    Args:
        ctx: `{'repo', 'base', 'head', 'command'}` for the change, with an
            optional `fix` flag forcing the check.
    """
    repo, base, head, command = ctx['repo'], ctx['base'], ctx['head'], ctx['command']
    if not (ctx.get('fix') or _says_fix(repo, base, head)):
        return []
    changed_tests = lang_python.tests_proof_lang_python_tests_changed_files(
        repo, base, head)
    changed_files = lang_python.tests_proof_lang_python_changed_files(
        repo, base, head)
    with tempfile.TemporaryDirectory(prefix='tests_proof_fix_') as tmp:
        head_report = Path(tmp) / 'head.xml'
        base_report = Path(tmp) / 'base.xml'
        head_results = _run_junit(repo, command, head_report)
        copy = Path(tmp) / 'copy'
        shutil.copytree(repo, copy, ignore=_IGNORE)
        _restore_base_sources(repo, base, copy, changed_files)
        base_results = _run_junit(copy, command, base_report)
    candidates = []
    for key, outcome in sorted(head_results.items()):
        if outcome != 'passed':
            continue
        base_outcome = base_results.get(key)
        if base_outcome not in ('failed', 'error'):
            continue
        text = base_results.get(('__message__', key), '')
        candidates.append({'key': key, 'new_name_only': _new_name_only(text)})
    valid = [item for item in candidates if not item['new_name_only']]
    if valid:
        return []
    new_name = [item for item in candidates if item['new_name_only']]
    if new_name:
        return [_new_name_finding(repo, head, changed_tests, changed_files,
                                  item['key']) for item in new_name]
    location = _fallback_location(changed_tests, changed_files)
    return [{
        'check': 'fix',
        'kind': 'not_proven',
        'file': location[0],
        'line': location[1],
        'message': 'no test of the change fails on the base sources and passes on the head',
    }]


def _says_fix(repo, base, head) -> bool:
    """Whether a commit subject or the branch name starts with `fix`.

    Search: does a change say fix, fix commit subject or branch
    """
    proc = subprocess.run(
        ['git', '-C', str(repo), 'log', '--format=%s', f'{base}..{head}'],
        capture_output=True, text=True)
    for subject in proc.stdout.splitlines():
        if re.match(r'^\s*fix\b', subject, re.IGNORECASE):
            return True
    branch = subprocess.run(
        ['git', '-C', str(repo), 'symbolic-ref', '--quiet', '--short', 'HEAD'],
        capture_output=True, text=True)
    if branch.returncode == 0 and re.match(r'^\s*fix\b', branch.stdout.strip(),
                                           re.IGNORECASE):
        return True
    return False


def _restore_base_sources(repo, base, copy: Path, changed_files: list) -> None:
    """Replace changed non-test Python files in the copy with their base text.

    Search: base sources in a copy, old source files for a fix check
    """
    for path in changed_files:
        if lang_python.tests_proof_lang_python_path_is_test(path):
            continue
        old = lang_python.tests_proof_lang_python_file_text(repo, base, path)
        target = copy / path
        if old:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(old, encoding='utf-8')
        elif target.exists():
            target.unlink()


def _run_junit(repo, command, report: Path) -> dict:
    """Run the test command with a JUnit report and map tests to outcomes.

    Search: test outcomes from junit xml, run tests and collect failures
    """
    argv = lang_python._prepare_command(command)
    argv = list(argv) + [f'--junitxml={report}']
    if 'no:cacheprovider' not in argv:
        argv += ['-p', 'no:cacheprovider']
    if '-n' in argv and 'xdist' not in argv:
        argv += ['-p', 'xdist']
    scratch = report.parent / 'tmp'
    scratch.mkdir(exist_ok=True)
    env = lang_python.tests_proof_lang_python_env_run(scratch)
    try:
        subprocess.run(argv, cwd=str(repo), env=env, capture_output=True,
                       text=True, timeout=900)
    except (subprocess.TimeoutExpired, OSError):
        return {}
    return _parse_junit(report)


def _parse_junit(report: Path) -> dict:
    """Outcomes and failure messages from a JUnit XML report.

    Search: read junit results, parse pytest junit outcomes
    """
    if not report.exists():
        return {}
    try:
        tree = ElementTree.parse(report)
    except (ElementTree.ParseError, OSError):
        return {}
    results = {}
    for case in tree.iter('testcase'):
        key = (case.get('classname', ''), case.get('name', ''))
        failure = case.find('failure')
        error = case.find('error')
        skipped = case.find('skipped')
        if failure is not None or error is not None:
            element = failure if failure is not None else error
            text = ' '.join(filter(None, [
                element.get('message', ''), element.text or '']))
            results[key] = 'failed' if failure is not None else 'error'
            results[('__message__', key)] = text
        elif skipped is not None:
            results[key] = 'skipped'
        else:
            results[key] = 'passed'
    return results


def _new_name_only(text: str) -> bool:
    """Whether a base failure only says that a name does not exist there.

    Search: failure because a name is new, new name only failure message
    """
    return any(pattern.search(text or '') for pattern in _NAME_PATTERNS)


def _new_name_finding(repo, head, changed_tests: list, changed_files: list,
                      key) -> dict:
    """A `new_name_only` finding for one test that does not count.

    Search: new_name_only finding, test fails only for a missing name
    """
    path, line = _test_location(repo, head, changed_tests, key[1])
    if not path:
        path, line = _fallback_location(changed_tests, changed_files)
    return {
        'check': 'fix',
        'kind': 'new_name_only',
        'file': path,
        'line': line,
        'message': f'{key[1]}: test fails on the base only because a name does not exist there',
    }


def _test_location(repo, head, changed_tests: list, name: str) -> tuple:
    """File and line of a test by its simple name in the changed test files.

    Search: locate a test function, test file and line for a finding
    """
    simple = name.split('[', 1)[0]
    for path in changed_tests:
        source = lang_python.tests_proof_lang_python_file_text(repo, head, path)
        if not source:
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == simple):
                return path, node.lineno
    return '', 0


def _fallback_location(changed_tests: list, changed_files: list) -> tuple:
    """First changed test file, else first changed file, line one.

    Search: fallback file for a fix finding, finding location without test
    """
    if changed_tests:
        return changed_tests[0], 1
    if changed_files:
        return changed_files[0], 1
    return '', 1
