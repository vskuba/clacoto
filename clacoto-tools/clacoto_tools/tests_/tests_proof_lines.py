"""Check 1: every changed executable line is run by at least one test.

Search: changed lines run by tests, uncovered changed line, confirm a line cannot run
Documentation: tests_proof

A logic change no test notices is a fault that reaches production quietly.
This check asks the adapter for the added executable lines of the change
and for the coverage map of one test run, and lists every added line no
test (and not even the import) executed. The answer is a count and a list,
never a score: 0 not run, otherwise `file:line` rows.

A line that genuinely cannot run in tests (an `os.environ` branch, a
platform-only path) is not forced into one: it gets a written confirmation
with a reason in `tests_proof_confirms.json` at the repository root, bound
to the line's content hash. Edit the line and the confirmation expires —
the line is reported again until a human re-confirms it.
"""
import ast
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import clacoto_tools.tests_.tests_proof_lang_python as lang_python


def tests_proof_lines_confirm_hash(text: str) -> str:
    """Hash binding a confirmation to one exact line of content.

    Search: confirmation hash for a line, bind confirm to line content
    """
    return hashlib.sha256(text.strip().encode('utf-8')).hexdigest()


def tests_proof_lines_confirms(repo) -> dict:
    """Confirmations by `(file, content hash)`; empty when no file exists.

    Search: load tests_proof confirmations, read confirms file
    """
    path = Path(repo) / 'tests_proof_confirms.json'
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    confirms = {}
    for entry in data.get('confirms', []):
        confirms[(entry['file'], entry['hash'])] = entry.get('reason', '')
    return confirms


def tests_proof_lines_plant(source: str, line: int, marker: str) -> str:
    """Source with an exit and a marker file planted before the line's statement.

    Search: plant an exit before a statement, marker file at a changed line
    """
    ranges = lang_python.tests_proof_lang_python_statement_ranges(source)
    found = _statement_range(ranges, line)
    if found is None:
        return source
    anchor = _plant_anchor(source, found[0], found[1])
    return _plant_lines(source, [(anchor, marker)])


def tests_proof_lines_settle(repo, command, file: str, source: str, lines: list,
                             timeout: int = 300) -> set:
    """Changed lines whose planted exit was reached in a copy of the repository.

    Search: settle a line by planting an exit, run the tests that cover the file
    """
    ranges = lang_python.tests_proof_lang_python_statement_ranges(source)
    groups = {}
    for line in lines:
        found = _statement_range(ranges, line)
        if found is not None:
            groups.setdefault(found, set()).add(line)
    ran = set()
    if not groups:
        return ran
    with tempfile.TemporaryDirectory(prefix='tests_proof_plant_') as tmp:
        tmp = Path(tmp)
        copy = tmp / 'repo'
        shutil.copytree(Path(repo), copy, ignore=shutil.ignore_patterns(
            '.git', '__pycache__', '.pytest_cache', '.venv', 'node_modules',
            '.mypy_cache'))
        target = copy / file
        markers = tmp / 'markers'
        markers.mkdir()
        pending = dict(groups)
        while pending:
            plants = []
            marker_of = {}
            for index, key in enumerate(sorted(pending)):
                marker = markers / f'plant-{index}'
                marker_of[key] = marker
                if marker.exists():
                    marker.unlink()
                plants.append((_plant_anchor(source, key[0], key[1]), marker))
            target.write_text(_plant_lines(source, plants), encoding='utf-8')
            lang_python.tests_proof_lang_python_tests_run(
                copy, command, None, timeout=timeout)
            target.write_text(source, encoding='utf-8')
            hit = [key for key in pending if marker_of[key].exists()]
            if not hit:
                break
            for key in hit:
                ran.update(pending.pop(key))
    return ran


def tests_proof_lines_run(ctx: dict) -> dict:
    """Run check 1 and return `{'findings': [...], 'coverage': ...}`.

    Search: run changed-lines check, find added lines no test runs
    Args:
        ctx: `{'repo', 'base', 'head', 'command'}` for the change.
    """
    repo, base, head, command = ctx['repo'], ctx['base'], ctx['head'], ctx['command']
    changed = lang_python.tests_proof_lang_python_changed_lines(repo, base, head)
    if not changed:
        return {'findings': [], 'coverage': None}
    files = sorted({item['file'] for item in changed})
    try:
        coverage = lang_python.tests_proof_lang_python_coverage(repo, command, files)
    except subprocess.TimeoutExpired:
        return {'findings': [{
                    'check': 'lines',
                    'kind': 'not_finished',
                    'file': '',
                    'line': 0,
                    'message': 'not finished: coverage run timed out after 900 s',
                }], 'coverage': None}
    covered = set(coverage['session'])
    for lines in coverage['per_test'].values():
        covered.update(lines)
    confirms = tests_proof_lines_confirms(repo)
    sources = {}
    ranges = {}
    for item in changed:
        if item['file'] not in sources:
            sources[item['file']] = lang_python.tests_proof_lang_python_file_text(
                repo, head, item['file'])
            ranges[item['file']] = lang_python.tests_proof_lang_python_statement_ranges(
                sources[item['file']])
    findings = []
    doubt = []
    for item in changed:
        absolute = str((Path(repo) / item['file']).resolve())
        # A multi-line statement traces only its first and last lines, so
        # a changed line counts as run when any line of its statement did.
        if any(start <= item['line'] <= end
               and any((absolute, line) in covered for line in range(start, end + 1))
               for start, end in ranges[item['file']]):
            continue
        if (item['file'], tests_proof_lines_confirm_hash(item['text'])) in confirms:
            continue
        if coverage.get('dropped_env'):
            # A child process whose environment dropped the trace markers may
            # have run the line unseen: settle it by planting an exit.
            doubt.append(item)
            continue
        findings.append({
            'check': 'lines',
            'kind': 'not_run',
            'file': item['file'],
            'line': item['line'],
            'message': f"changed line not run by any test: {item['text'].strip()}",
        })
    if doubt:
        try:
            ran = _settle_doubt(repo, command, head, sources, doubt, coverage)
        except subprocess.TimeoutExpired:
            return {'findings': [{
                'check': 'lines',
                'kind': 'not_finished',
                'file': '',
                'line': 0,
                'message': 'not finished: planting run timed out after 300 s',
            }], 'coverage': coverage}
        for item in doubt:
            if (item['file'], item['line']) in ran:
                continue
            findings.append({
                'check': 'lines',
                'kind': 'not_run',
                'file': item['file'],
                'line': item['line'],
                'message': f"changed line not run by any test: {item['text'].strip()}",
            })
    return {'findings': findings, 'coverage': coverage}


def _settle_doubt(repo, command, head, sources, doubt, coverage) -> set:
    """Settle doubtful items file by file by planting an exit in a copy.

    Search: settle a line the trace could not see, plant an exit in a copy
    """
    by_file = {}
    for item in doubt:
        by_file.setdefault(item['file'], []).append(item['line'])
    ran = set()
    for file, lines in sorted(by_file.items()):
        for line in tests_proof_lines_settle(
                repo, command, file, sources[file], lines):
            ran.add((file, line))
    return ran


def _statement_range(ranges: list, line: int):
    """Smallest statement range holding the line, None when outside all.

    Search: statement range of a line, which statement holds a line
    """
    containing = [(start, end) for start, end in ranges if start <= line <= end]
    if not containing:
        return None
    return min(containing, key=lambda pair: (pair[1] - pair[0], pair[0]))


def _plant_anchor(source: str, start: int, end: int) -> int:
    """Line to plant before: a statement, before its decorators and future imports.

    Search: insert before a statement, plant anchor line
    """
    anchor = start
    try:
        tree = ast.parse(source)
    except SyntaxError:
        tree = None
    if tree is not None:
        for node in ast.walk(tree):
            if getattr(node, 'lineno', None) == start \
                    and getattr(node, 'end_lineno', None) == end:
                for decorator in getattr(node, 'decorator_list', []):
                    anchor = min(anchor, decorator.lineno)
    future_end = 0
    for index, text in enumerate(source.splitlines(), start=1):
        if text.strip().startswith('from __future__ import '):
            future_end = index
    if anchor <= future_end:
        anchor = future_end + 1
    return anchor


def _plant_lines(source: str, plants: list) -> str:
    """Insert exit plants before the given lines (1-based), bottom-up.

    Search: insert exit plants into a source, plant several exits
    """
    lines = source.splitlines()
    by_anchor = {}
    for anchor, marker in plants:
        by_anchor.setdefault(anchor, []).append(marker)
    for anchor in sorted(by_anchor, reverse=True):
        text = lines[anchor - 1]
        indent = text[:len(text) - len(text.lstrip())]
        for marker in by_anchor[anchor]:
            lines.insert(anchor - 1, _plant_text(indent, marker))
    return '\n'.join(lines) + '\n'


def _plant_text(indent: str, marker: str) -> str:
    """The line that writes the marker file and exits before a statement.

    Search: exit with marker file, planted exit text
    """
    return (f"{indent}__import__('pathlib').Path({str(marker)!r}).write_text('x'); "
            f"__import__('os')._exit(77)")
