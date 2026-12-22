"""
Whether prod shows the rules are new: change markers in the live loop.

Search: prove the new code runs on prod, change markers from the diff in the live loop, is the loop working after deploy
Documentation: deploy_sha

`deploy_wait` answers "did the code arrive". This is the next question — "does
the behaviour work": a commit on prod does not yet mean the loop calls the new
code (a feature behind a switch, the loop asleep, the container restarted only
halfway). Check it by the **signs of the loop itself**: a new request is running
— its signature is visible in the worker log; its own response tempo — the same
lines show what the loop uses to pick the pool.

What the tool does with the operator's hands as six ssh runs, it does at once:

    1. takes markers from the diff — string literals of the departing lines (SQL
       of the new query, names of new symbols) — nobody reads those by hand;
    2. asks the prod log with one command (which one is up to the stand:
       `ssh … docker logs …` is better known to the operator);
    3. answers per marker: running ×N (the first line) or **not visible at all**
       — meaning the code is still old or the job is silent.

⚠ The difference from `deploy_wait` is the same as between "enabled" and
"working": that one is the fact of the deploy, this one is the business after it.
"""
import argparse
import subprocess
import os
import sys
from pathlib import Path

# How short a marker may be before it stops being a sign: "SELECT" is short,
# while the whole fragment of the new query is not.
DEPLOY_PROOF_MIN = 12


def deploy_proof_markers(root: str = '.', base: str = 'origin/master') -> list[str]:
    """Change markers: string literals of the departing code lines.

    Search: change markers from the diff, string literals of new code lines, markers to look for in the prod log

    Taken from the **added** lines: literals longer than `DEPLOY_PROOF_MIN` —
    the signature of the new query, the name of a new symbol — that is what
    gets checked: whether the loop has started speaking with a new voice.

    ⚠ Do not trust the list blindly: a change also touches literals unrelated to
    the loop. The list is candidates; hands shorten it (`--marker`) if there are
    too many markers.
    """
    root = str(Path(root).resolve())
    out, seen = [], set()

    for args in (['diff', '-U0', f'{base}...HEAD'], ['diff', '-U0', 'HEAD'],
                 ['diff', '-U0', '--cached']):
        got = subprocess.run(['git', '-C', root, *args], capture_output=True,
                             text=True, check=False)
        for line in got.stdout.split('\n'):
            if not line.startswith('+') or line.startswith('+++'):
                continue
            for lit in _literals(line[1:]):
                if lit not in seen and len(lit) >= DEPLOY_PROOF_MIN:
                    seen.add(lit)
                    out.append(lit)
    return out


def deploy_proof_seen(marker: str, logs: str) -> dict:
    """Whether the marker runs in the log: how many times and as the first line.

    Search: marker appears in the log how many times, is the marker visible in prod log output, count marker occurrences in logs
    """
    hits = [one.strip() for one in logs.splitlines() if marker in one]
    return {'marker': marker, 'hits': len(hits), 'sample': hits[0][:160] if hits else ''}


def deploy_proof_verify(markers, logs_command: str) -> list[dict]:
    """Per marker — whether it is visible in the command output.

    Search: check markers against prod log output, per marker visibility in command output, verify new code in the worker log

    Args:
        markers: the markers (`deploy_proof_markers` or your own `--marker`).
        logs_command: the command printing the prod log/output. Which stand,
            so the command too — the tool knows neither ssh nor container names:
            `ssh host 'docker logs container --since 30m 2>&1'` whole,
            the way a human would write it.

    ⚠ `shell=True` is deliberate (the same contract as `deploy_wait._shell`):
    the operator's command comes here with three layers of quotes.
    """
    got = subprocess.run(logs_command, shell=True, capture_output=True,
                         text=True, timeout=300)
    logs = got.stdout + got.stderr
    return [deploy_proof_seen(one, logs) for one in markers]


def deploy_proof_format(report: list[dict]) -> str:
    """Report in words: the marker runs or it is not visible.

    Search: proof report in words, marker running or not visible report, format the proof check results
    """
    if not report:
        return 'no markers — did the change touch no literals? compare with the diff'

    lines = []
    for one in report:
        mark = '✓' if one['hits'] else '✗'
        state = f'running ×{one["hits"]}' if one['hits'] else 'NOT VISIBLE — loops still run the old way'
        lines.append(f"{mark} {one['marker'][:70]} — {state}")
        if one['hits']:
            lines.append(f"    {one['sample'][:140]}")

    missed = sum(1 for one in report if not one['hits'])
    lines.append(f"\nmarkers: {len(report)}, not visible: {missed}"
                 + ('' if missed else ' — the new rules walk live'))
    return '\n'.join(lines)


def _literals(line: str) -> list[str]:
    """String literals of a line — naive parsing, without ast: a change line
    need not be valid python (half an expression)."""
    out, rest = [], line
    while True:
        q = min((i for i in (rest.find("'"), rest.find('"')) if i >= 0),
                default=-1)
        if q < 0:
            return out
        quote, rest2 = rest[q], rest[q + 1:]
        end = rest2.find(quote)
        if end < 0:
            return out
        out.append(rest2[:end])
        rest = rest2[end + 1:]


if __name__ == '__main__':
    if __package__ in (None, ''):                     # run by file, not as a package
        _root = str(Path(__file__).resolve().parents[3])
        sys.path.insert(0, _root)
        for _floor in ('src', 'hooks', 'scripts'):
            _spot = os.path.join(_root, _floor)
            if os.path.isdir(_spot) and _spot not in sys.path:
                sys.path.insert(0, _spot)
        import clacoto_tools.path  # noqa: F401,E402  — the tools bootstrap; the floors are explicit

    ap = argparse.ArgumentParser(
        description='Whether prod shows the rules are new: change markers in the log.')
    ap.add_argument('--logs', required=True,
                    help='the command printing the prod log (ssh … docker logs …)')
    ap.add_argument('--marker', action='append', default=[],
                    help='a marker; several allowed. Empty — from the departing diff')
    ap.add_argument('--root', default='.', help='repository directory')
    ap.add_argument('--base', default='origin/master', help='diff base')
    args = ap.parse_args()

    try:
        markers = args.marker or deploy_proof_markers(args.root, args.base)
        if not markers:
            raise SystemExit('no markers: neither --marker nor literals in the diff')
        report = deploy_proof_verify(markers, args.logs)
        print(deploy_proof_format(report))
        raise SystemExit(0 if all(one['hits'] for one in report) else 1)
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
