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
import hashlib
import json
import subprocess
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
    ranges = {}
    for item in changed:
        ranges.setdefault(item['file'], lang_python.tests_proof_lang_python_statement_ranges(
            lang_python.tests_proof_lang_python_file_text(repo, head, item['file'])))
    findings = []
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
        # A child process whose environment dropped the trace markers may
        # have run the line unseen: the answer is not run, but not sure.
        if coverage.get('dropped_env'):
            findings.append({
                'check': 'lines',
                'kind': 'cannot_tell',
                'file': item['file'],
                'line': item['line'],
                'message': 'changed line not run in the traced process; a child '
                           f"process dropped the trace environment: {item['text'].strip()}",
            })
        else:
            findings.append({
                'check': 'lines',
                'kind': 'not_run',
                'file': item['file'],
                'line': item['line'],
                'message': f"changed line not run by any test: {item['text'].strip()}",
            })
    return {'findings': findings, 'coverage': coverage}
