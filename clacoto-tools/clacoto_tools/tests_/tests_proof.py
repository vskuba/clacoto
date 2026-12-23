"""tests_proof: exact mechanical answers about a change and its tests.

Search: tests_proof, check changed lines and reverts, run tests checks on a change
Documentation: tests_proof

One command answers, for a git repository and a base ref, whether the
change's tests notice the change. Counts, never scores: two runs over the
same code give the same answer, and nothing depends on time, randomness,
network or date.

The frame runs the registered checks in order and prints one sorted report.
A check is one file: `tests_proof_lines` (every changed executable line
runs), `tests_proof_revert` (putting a function back to its old body makes
a test fall), `tests_proof_weakened` (a changed test was not weakened),
`tests_proof_cannot_fail` (a changed test can fail), `tests_proof_repair` (a
fix has a test failing on old code) and `tests_proof_stub` (a stub has the
real function's signature). Check 1's coverage map feeds check 2, so the
suite is traced once. Later checks — order, leftovers, error branches,
counters, old-versus-new answers, parameter pairs, invariants — register
as one file each with the same `ctx` shape and the same finding shape;
the frame does not change.

The language lives behind an adapter (`tests_proof_lang_python` for
pytest). The frame imports no `clacoto` and no project code: it works in
any project with a git history and a test command.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import clacoto_tools.tests_.tests_proof_cannot_fail as check_cannot_fail
import clacoto_tools.tests_.tests_proof_repair as check_fix
import clacoto_tools.tests_.tests_proof_lines as check_lines
import clacoto_tools.tests_.tests_proof_revert as check_revert
import clacoto_tools.tests_.tests_proof_stub as check_stub
import clacoto_tools.tests_.tests_proof_weakened as check_weakened


def tests_proof_default_base(repo) -> str:
    """Merge base with the default branch; the default branch is detected.

    Search: default base for tests_proof, merge base with master or main
    """
    default = None
    proc = subprocess.run(
        ['git', '-C', str(repo), 'symbolic-ref', '--quiet', 'refs/remotes/origin/HEAD'],
        capture_output=True, text=True)
    if proc.returncode == 0 and proc.stdout.strip():
        default = proc.stdout.strip().rsplit('/', 1)[-1]
    if not default or not _ref_exists(repo, default):
        for candidate in ('master', 'main'):
            if _ref_exists(repo, candidate):
                default = candidate
                break
    if not default:
        raise RuntimeError('no default branch (master/main) and no origin/HEAD')
    proc = subprocess.run(
        ['git', '-C', str(repo), 'merge-base', default, 'HEAD'],
        capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def tests_proof_default_command() -> list:
    """The default test command when the caller names none.

    Search: default test command for tests_proof, pytest default
    """
    return [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider']


def tests_proof_run(ctx: dict, only=None) -> dict:
    """Run the registered checks over one change and collect the findings.

    Search: run tests_proof, run all checks on a change
    Args:
        ctx: `{'repo', 'base', 'head', 'command'}` for the change.
        only: check names to run (`'lines'`, `'revert'`, `'weakened'`,
        `'cannot_fail'`, `'fix'`, `'stub'`); `None` runs all.
    Returns:
        `{'findings': [...], 'counts': {name: n, ...}}` with findings sorted
        by file, line and kind.
    """
    checks = {'lines': check_lines.tests_proof_lines_run,
              'revert': check_revert.tests_proof_revert_run,
              'weakened': check_weakened.tests_proof_weakened_run,
              'cannot_fail': check_cannot_fail.tests_proof_cannot_fail_run,
              'fix': check_fix.tests_proof_repair_run,
              'stub': check_stub.tests_proof_stub_run}
    wanted = list(checks) if only is None else list(only)
    unknown = [name for name in wanted if name not in checks]
    if unknown:
        raise ValueError(f'unknown check: {unknown[0]}')
    coverage = None
    findings = []
    for name in wanted:
        if name == 'lines':
            result = checks[name](ctx)
            coverage = result['coverage']
            findings.extend(result['findings'])
        elif name == 'revert':
            findings.extend(checks[name](ctx, coverage))
        else:
            findings.extend(checks[name](ctx))
    findings.sort(key=lambda item: (item['file'], item['line'] or 0, item['kind']))
    counts = {name: sum(1 for item in findings if item['check'] == name)
              for name in checks}
    return {'findings': findings, 'counts': counts}


def tests_proof_format(result: dict, ctx: dict) -> str:
    """Deterministic report: header, sorted findings, counts only.

    Search: format tests_proof report, findings list and counts
    """
    lines = [
        f"tests_proof: repo={ctx['repo']} base={ctx['base']} head={ctx['head']}",
        "checks: lines, revert, weakened, cannot_fail, fix, stub",
    ]
    for item in sorted(result['findings'],
                       key=lambda i: (i['file'], i['line'] or 0, i['kind'])):
        location = f"{item['file']}:{item['line']}" if item['line'] else item['file']
        lines.append(f"{location} [{item['kind']}] {item['message']}")
    counts = result['counts']
    order = ('lines', 'revert', 'weakened', 'cannot_fail', 'fix', 'stub')
    parts = ', '.join(f"{name}: {counts.get(name, 0)}" for name in order)
    lines.append(f"findings: {len(result['findings'])} ({parts})")
    return '\n'.join(lines)


def _ref_exists(repo, ref: str) -> bool:
    """Whether a git ref resolves in the repository.

    Search: does a git ref exist, check ref before merge base
    """
    return subprocess.run(
        ['git', '-C', str(repo), 'rev-parse', '--quiet', '--verify', ref],
        capture_output=True, text=True).returncode == 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Check a change against its tests: changed lines run, reverts fall.')
    parser.add_argument('repo', nargs='?', default='.',
                        help='git repository (default: current directory)')
    parser.add_argument('--base', default=None,
                        help='base ref; default: merge base with the default branch')
    parser.add_argument('--head', default='HEAD', help='head ref (default: HEAD)')
    parser.add_argument('--command', default=None,
                        help='test command (default: pytest -q -p no:cacheprovider)')
    parser.add_argument('--only', default=None,
                        help='comma-separated checks to run: lines, revert, '
                             'weakened, cannot_fail, fix, stub')
    parser.add_argument('--fix', action='store_true',
                        help='run the fix check even when the commit does not say fix')
    parser.add_argument('--json', action='store_true', help='print the result as JSON')
    args = parser.parse_args()

    repo = str(Path(args.repo).resolve())
    base = args.base or tests_proof_default_base(repo)
    head = args.head
    command = args.command or ' '.join(tests_proof_default_command())
    only = args.only.split(',') if args.only else None
    result = tests_proof_run({'repo': repo, 'base': base, 'head': head,
                              'command': command, 'fix': args.fix}, only=only)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(tests_proof_format(result, {'repo': repo, 'base': base, 'head': head}))
    raise SystemExit(1 if result['findings'] else 0)
