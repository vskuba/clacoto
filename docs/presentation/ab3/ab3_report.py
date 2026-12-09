"""Сводка замеров A/B: из `ab3-results.jsonl` — строки для слайдов и числа для README.

Ничего не додумывает: метрики считаются только по парам «в одном и том же повторе
у обеих сторон вывод совпал с эталоном». Отдельно — успешность (сколько прогонов
из всех дали верный вывод) и сколько денег ушло.

    AB3_SCRATCH=/tmp/claude-1000/ab3 ../../../../.venv/bin/python ab3_report.py --emit rows
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import ab3_run
import stand
import tasks

FIELDS = ('wall', 'cost', 'turns', 'calls', 'tokens', 'helper')


def load(path, usable_only: bool = True) -> list[dict]:
    """Строки прогонов. Отброшенные — помеченные `superseded` и попавшие в окно лимита.

    Первые заменены более поздними (условию задачи не хватало точности), вторые вообще
    ничего не делали: Claude ответил «session limit» и задачу никто не решал.
    """
    rows = []
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if line.strip():
            rows.append(json.loads(line))
    for row in rows:
        _from_transcript(row)                                     # метрики — из транскрипта
        row['exact'] = all(a['exact'] for a in row['artifacts'])   # считаем из артефактов
        row['wall'] = row['wall_s']
        row['cost'] = row.get('cost_usd') or 0
        row['tokens'] = row.get('out_tokens') or 0
        row['turns'] = row.get('turns') or 0
        row['calls'] = row.get('calls') or 0
        row['helper'] = row.get('helper_lines') or 0
    return [r for r in rows if not _dropped(r)] if usable_only else rows


def _dropped(row: dict) -> bool:
    return bool(row.get('superseded') or row.get('limited'))


def _from_transcript(row: dict) -> None:
    """Метрики кода пересчитываем по транскрипту: правило меняется, прогоны — нет."""
    path = ab3_run.TRANSCRIPTS / f"{row['task']}-{row['variant']}-{row['n']}.jsonl"
    if path.exists():
        fresh = ab3_run.read_transcript(path.read_text(encoding='utf-8'))
        for field in ('calls', 'helper_lines', 'prod_writes', 'turns', 'limited'):
            row[field.replace('_lines', '')] = fresh[field]


def paired(rows: list[dict]) -> list[dict]:
    """Пара прогонов: та же задача, тот же повтор, обе стороны совпали с эталоном."""
    index = {(r['task'], r['variant'], r['n']): r for r in rows}
    pairs = []
    for task in sorted({r['task'] for r in rows}):
        for n in sorted({r['n'] for r in rows if r['task'] == task}):
            a, b = index.get((task, 'A', n)), index.get((task, 'B', n))
            if a and b and a['match'] and b['match']:
                pairs.append({'task': task, 'n': n, 'A': a, 'B': b})
    return pairs


def summary(rows: list[dict], raw: list[dict] = None) -> dict:
    by = defaultdict(list)
    for row in rows:
        by[(row['task'], row['variant'])].append(row)
    per_task = {}
    for (task, variant), group in by.items():
        per_task.setdefault(task, {})[variant] = {
            'runs': len(group), 'matched': sum(1 for r in group if r['match']),
            'exact': sum(1 for r in group if r['exact']),
            'prod_writes': sum(r['prod_writes'] for r in group),
            'notes': [a['note'] for r in group for a in r['artifacts']
                      if not a['exact'] and r['match']],
            'misses': [f"{a['path']}: {a['note']}" for r in group for a in r['artifacts']
                       if a['canonical'] is False]}
    pairs = paired(rows)
    means = {}
    for field in FIELDS:
        means[field] = {v: statistics.fmean(p[v][field] for p in pairs) for v in ('A', 'B')} if pairs else {}
    totals = {'runs': len(rows), 'cost': sum(r['cost'] for r in rows),
              'paired': len(pairs),
              'matched': {v: sum(1 for r in rows if r['variant'] == v and r['match'])
                         for v in ('A', 'B')},
              'prod_writes': {v: sum(r['prod_writes'] for r in rows if r['variant'] == v)
                              for v in ('A', 'B')},
              'spent_total': sum(r['cost'] for r in (raw or rows)),
              'dropped': len(raw) - len(rows) if raw is not None else 0}
    return {'per_task': per_task, 'means': means, 'totals': totals,
            'parity': [r['parity'] for r in rows][:1] and rows[0]['parity'],
            'pair_list': [{'task': p['task'], 'n': p['n'],
                           **{v: {f: round(p[v][f], 3) for f in FIELDS} for v in ('A', 'B')}}
                          for p in pairs]}


def js_rows(rows: list[dict], raw: list[dict] = None) -> str:
    """Массив для слайда: по строке на прогон, всё остальное считает страница."""
    out = []
    for row in sorted(rows, key=lambda r: (r['task'], r['n'], r['variant'])):
        out.append({'set': tasks.by_id(row['task']).set_no, 'task': row['task'],
                    'title': row['title'], 'variant': row['variant'], 'n': row['n'],
                    'wall': round(row['wall'], 1), 'cost': round(row['cost'], 4),
                    'turns': row['turns'], 'calls': row['calls'], 'tokens': row['tokens'],
                    'helper': row['helper'], 'match': row['match'], 'exact': row['exact'],
                    'prod_writes': row['prod_writes']})
    line = 'const AB = ' + json.dumps(out, ensure_ascii=False, separators=(',', ':')) + ';'
    if raw is not None:                       # деньги считаем по всем прогонам, и по выброшенным
        meta = {'spent': round(sum(r['cost'] for r in raw), 2), 'dropped': len(raw) - len(rows)}
        line += '\nconst AB_META = ' + json.dumps(meta, ensure_ascii=False,
                                                   separators=(',', ':')) + ';'
    return line


def md_table(rows: list[dict]) -> str:
    """Строки для README: успех по сторонам, время и деньги — только по совпавшим парам."""
    pairs = paired(rows)
    out = []
    for task in tasks.TASKS:
        group = {v: [r for r in rows if r['task'] == task.tid and r['variant'] == v]
                 for v in ('A', 'B')}
        if not group['A'] and not group['B']:
            continue
        cells = [f"{sum(1 for r in group[v] if r['match'])}/{len(group[v])}"
                 f' (точные {sum(1 for r in group[v] if r["exact"])})' for v in ('A', 'B')]
        def mean_of(variant: str, field: str) -> float:
            xs = [p[variant][field] for p in pairs if p['task'] == task.tid]
            return statistics.fmean(xs) if xs else float('nan')
        has_pair = any(p['task'] == task.tid for p in pairs)
        wall = (f'{mean_of("A", "wall"):.0f} / {mean_of("B", "wall"):.0f}' if has_pair
                else '— / —')
        cost = (f'{mean_of("A", "cost"):.2f} / {mean_of("B", "cost"):.2f}' if has_pair
                else '— / —')
        out.append(f"| {task.set_no} · {task.tid} — {task.title} | {cells[0]} | {cells[1]} | "
                   f'{wall} | {cost} |')
    return '\n'.join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--emit', choices=('rows', 'summary', 'table'), default='summary')
    ap.add_argument('--results', default=str(stand.SCRATCH / 'ab3-results.jsonl'))
    args = ap.parse_args(argv)
    rows = load(args.results)
    if args.emit == 'rows':
        print(js_rows(rows, load(args.results, usable_only=False)))
    elif args.emit == 'table':
        print(md_table(rows))
    else:
        print(json.dumps(summary(rows, load(args.results, usable_only=False)),
                         ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
