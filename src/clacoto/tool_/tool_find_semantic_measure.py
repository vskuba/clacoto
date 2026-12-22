"""A visibility measurement of tool_find on the DEV set: lexical only vs with the semantic pick-up "by meaning:".

Search: search visibility measure, semantic pickup measurement, find quality benchmark.
Documentation: tool_find_semantic

Step visibility = the expected name (or its alternative) appears somewhere in the top-`--top`
findings of this step — in the lexical head or in the pick-up block; row visibility = all steps
visible and the split matched the reference. Rows are run in two modes: `TOOL_FIND_SEMANTIC=0`
(lexical only) and with the pick-up — the difference is the pick-up's contribution. The order
inside the top-`--top` does not matter, "hit or not" does — the metric does not depend on what
the voting will choose.

    PYTHONPATH=. .venv/bin/python3 -m tool_.tool_find_semantic_measure --project clacoto
    PYTHONPATH=. .venv/bin/python3 -m tool_.tool_find_semantic_measure --project acme
"""
import argparse
import json
import os
import statistics
import time
from pathlib import Path

from clacoto.tool_.tool_find_semantic import TOOL_FIND_SEMANTIC_ENV, tool_find_semantic_hits
from clacoto.tool_.tool_find_steps import tool_find_steps

# The reference of DEV rows and the project roots are machine-specific: set in the environment
# (`TOOL_FIND_MEASURE_DEV`, `TOOL_FIND_MEASURE_ROOT`), the paths do not live in the repository.
_DEFAULT_DEV = Path(os.path.expanduser(os.environ.get('TOOL_FIND_MEASURE_DEV',
                                                      '~/.cache/tool-find/blind-dev.json')))
_DEFAULT_ROOTS = {'clacoto': None,
                  'acme': os.environ.get('TOOL_FIND_MEASURE_ROOT', '') or None}
_MODES = ('lexical', 'semantic')


def measure(rows, roots, top):
    """Run all DEV rows in two modes; return counters and latencies per mode.

    Search: run all dev rows in two modes, counters and latencies per mode, measure semantic search modes

    `steps_visible` — every expected tool of its step is visible; `rows_visible` — the same
    plus the split matched; `rows_union` — weaker: the expected name appeared somewhere in the
    query's output, on which step does not matter. `first_ms` — the price of the first query:
    in the semantic mode the pick-up index is built on it (once per process).
    """
    old = os.environ.get(TOOL_FIND_SEMANTIC_ENV)
    # The DEV rows are measurement probes, not a person's intent: mark their journal events
    # synthetic so the tool-decisions report does not read them as missing-tool evidence.
    from clacoto.tool_.tool_usage import TOOL_USAGE_SYNTHETIC_ENV
    old_synthetic = os.environ.get(TOOL_USAGE_SYNTHETIC_ENV)
    os.environ[TOOL_USAGE_SYNTHETIC_ENV] = '1'
    out = {}
    try:
        for mode in _MODES:
            os.environ[TOOL_FIND_SEMANTIC_ENV] = '0' if mode == 'lexical' else '1'
            lat, steps_all, steps_vis = [], 0, 0
            rows_vis = rows_union = mismatch = 0
            for row in rows:
                t0 = time.perf_counter()
                got = tool_find_steps(row['query'], per_step=top, roots=roots)['steps']
                lat.append((time.perf_counter() - t0) * 1000)
                everywhere, ok = set(), []
                for number, step in enumerate(got):
                    names = _step_names(step, roots)
                    everywhere |= names
                    want = row['steps'][number] if number < len(row['steps']) else ()
                    ok.append(any(name and name in names for name in want))
                steps_all += len(row['steps'])
                steps_vis += sum(ok)
                mismatch += len(got) != len(row['steps'])
                rows_vis += all(ok) and len(got) == len(row['steps'])
                rows_union += all(any(name and name in everywhere for name in want)
                                  for want in row['steps'])
            out[mode] = {'steps_visible': steps_vis, 'steps_total': steps_all,
                         'rows_visible': rows_vis, 'rows_union': rows_union,
                         'step_mismatch': mismatch, 'rows': len(rows),
                         'first_ms': round(lat[0], 1),
                         'median_ms': round(statistics.median(lat), 1),
                         'p90_ms': round(sorted(lat)[int(len(lat) * 0.9)], 1)}
    finally:
        if old is None:
            os.environ.pop(TOOL_FIND_SEMANTIC_ENV, None)
        else:
            os.environ[TOOL_FIND_SEMANTIC_ENV] = old
        if old_synthetic is None:
            os.environ.pop(TOOL_USAGE_SYNTHETIC_ENV, None)
        else:
            os.environ[TOOL_USAGE_SYNTHETIC_ENV] = old_synthetic
    return out


def _step_names(step, roots):
    """Names visible for a step: the lexical head plus the pick-up block — the same query and the same exclusions as in the render."""
    found = [hit['name'] for hit in step['found']]
    variant = (step.get('variants') or [step['text']])[0]
    block = tool_find_semantic_hits(variant, shown=set(found), roots=roots)
    return set(found) | {hit['name'] for hit in block}


def _main(argv=None):
    parser = argparse.ArgumentParser(description='Measure tool_find visibility with the pick-up and without.')
    parser.add_argument('--project', default='clacoto', choices=tuple(_DEFAULT_ROOTS))
    parser.add_argument('--dev', default=str(_DEFAULT_DEV), help='path to blind-dev.json')
    parser.add_argument('--root', default=None, help='project root; empty — the standard one for the project')
    parser.add_argument('--top', type=int, default=10, help='findings per step in the measurement')
    args = parser.parse_args(argv)
    root = args.root if args.root is not None else _DEFAULT_ROOTS[args.project]
    roots = [root] if root else None
    rows = json.loads(Path(args.dev).read_text(encoding='utf-8'))[args.project]
    out = measure(rows, roots, args.top)
    print(f'{args.project}: {len(rows)} DEV rows, top-{args.top}')
    for mode in _MODES:
        m = out[mode]
        pct = round(100 * m['steps_visible'] / m['steps_total']) if m['steps_total'] else 0
        print(f'  {mode}: steps {m["steps_visible"]}/{m["steps_total"]} ({pct}%) · '
              f'rows {m["rows_visible"]}/{m["rows"]} · union {m["rows_union"]}/{m["rows"]} · '
              f'split miss {m["step_mismatch"]} · first {m["first_ms"]}ms · '
              f'median {m["median_ms"]}ms · p90 {m["p90_ms"]}ms')


if __name__ == '__main__':
    _main()