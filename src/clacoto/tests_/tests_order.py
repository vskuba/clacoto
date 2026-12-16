"""Failure from order, not from the change: each fallen test — separately.

Search: failure from order not from the change, rerun each fallen test alone, change culprit or order victim

Editing the common skeleton (rounds, delegates, hooks), it is easy to get a "red group"
unrelated to the change: tests share module state —
a tempo mark in process memory, a feed ring — and in the common run someone
comes second to where the first was green. Measured in one session:
two false waves of runs, both cured by "isolated restart green —
do not blame the change", and each time they were manual calls.

## What it does

`tests_order(report)` — takes `FAILED ...::test_x` lines from
`pytest` output, restarts each fallen node **alone** with the same interpreter and
splits into two lists: "falls alone too" (the change is to blame) and "green alone"
(drifts from order or shared state).

## ⚠ This is run analysis, not a new guard

It does not fix or change the test environment: the environment is the one it was launched in —
a project with `.env` must be launched with it already. And "green alone" does not mean "the test
is bad": it means "this is not your change, look for a state neighbour".
"""
import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — itself lays out hooks/, scripts/ and src/ along the path

TESTS_ORDER_FAILED_RE = re.compile(r'^FAILED (\S+::\S+)', re.M)


def tests_order(report: str, extra: tuple = ()) -> list:
    """Each fallen test — isolated: the change is to blame or order.

    Search: rerun fallen tests in isolation, tell order failures from change failures, isolate each failing test

    Args:
        report: run output with `FAILED ...` lines (usually `pytest -q`).
        extra: additional pytest arguments (`('-m', 'chat')`).

    Returns:
        A list of `{'nodeid', 'alone_ok'}`: `alone_ok=True` — green alone,
        the failure came from order/shared state; `False` — falls alone too.

    Raises:
        RuntimeError: no fallen node in the output — nothing to analyze.
    """
    nodeids = TESTS_ORDER_FAILED_RE.findall(report)

    if not nodeids:
        raise RuntimeError('no FAILED line in the output — nothing to analyze')

    out = []

    for nodeid in dict.fromkeys(nodeids):  # order without repeats
        proc = subprocess.run(
            [sys.executable, '-m', 'pytest', nodeid, '-q', '--no-header', '-p', 'no:cacheprovider', *extra],
            capture_output=True, text=True, timeout=300)
        out.append({'nodeid': nodeid, 'alone_ok': proc.returncode == 0})

    return out


def tests_order_format(rows: list) -> str:
    """Report in words: first the change culprits, then the order victims.

    Search: report first culprits then victims, order failures in words, render the isolation results
    """
    blame = [r for r in rows if not r['alone_ok']]
    order = [r for r in rows if r['alone_ok']]

    lines = ['fail alone too — blame the change:' if blame else 'no solo failures, the change is clean']
    lines += [f"   {r['nodeid']}" for r in blame]
    lines.append('')
    lines.append('green alone — the failure came from order/shared state:'
                 if order else 'no order victims')
    lines += [f"   {r['nodeid']}" for r in order]
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='What of the fallen falls alone too — and what crawled in from order.')
    parser.add_argument('report', help='file with run output; "-" — from stdin')
    parser.add_argument('-m', dest='marks', action='append', default=[],
                        help='markers, as in the main run (repeatable)')
    args = parser.parse_args()

    try:
        text = sys.stdin.read() if args.report == '-' else Path(args.report).read_text(encoding='utf-8')
        extra = tuple(x for m in args.marks for x in ('-m', m))
        print(tests_order_format(tests_order(text, extra)))
    except (RuntimeError, OSError) as err:
        raise SystemExit(f'error: {err}')

    raise SystemExit(0)
