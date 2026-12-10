"""Замер видимости tool_find на DEV-наборе: только лексика vs со смысловым добором «по смыслу:».

Видимость шага = ожидаемое имя (или его альтернатива) встретилось где-то в топ-`--top`
находках этого шага — в лексической голове или в блоке добора; видимость строки = видны
все шаги и нарезка совпала с эталоном. Строки гоняются в двух режимах: `TOOL_FIND_SEMANTIC=0`
(только лексика) и с добором — разница и есть вклад добора. Порядок внутри топ-`--top`
не важен, важен «попал или нет» — метрика не зависит от того, что выберет голосование.

    PYTHONPATH=. .venv/bin/python3 -m tool_.tool_find_semantic_measure --project py_modules
    PYTHONPATH=. .venv/bin/python3 -m tool_.tool_find_semantic_measure --project acme
"""
import argparse
import json
import os
import statistics
import time
from pathlib import Path

from tool_.tool_find_semantic import TOOL_FIND_SEMANTIC_ENV, tool_find_semantic_hits
from tool_.tool_find_steps import tool_find_steps

# Эталон DEV-строк и корни проектов — свои у каждой машины: задаются в окружении
# (`TOOL_FIND_MEASURE_DEV`, `TOOL_FIND_MEASURE_ROOT`), в репозитории пути не живут.
_DEFAULT_DEV = Path(os.path.expanduser(os.environ.get('TOOL_FIND_MEASURE_DEV',
                                                      '~/.cache/tool-find/blind-dev.json')))
_DEFAULT_ROOTS = {'py_modules': None,
                  'acme': os.environ.get('TOOL_FIND_MEASURE_ROOT', '') or None}
_MODES = ('lexical', 'semantic')


def measure(rows, roots, top):
    """Прогнать все DEV-строки в двух режимах; вернуть счётчики и задержки по режимам.

    `steps_visible` — видно каждый ожидаемый инструмент своего шага; `rows_visible` — то же
    плюс совпала нарезка; `rows_union` — слабее: ожидаемое имя встретилось где-то в выдаче
    запроса, на каком шаге — не важно. `first_ms` — цена первого запроса: в семантическом
    режиме на нём строится индекс добора (разово на процесс).
    """
    old = os.environ.get(TOOL_FIND_SEMANTIC_ENV)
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
    return out


def _step_names(step, roots):
    """Имена, видимые для шага: лексическая голова плюс блок добора — тот же запрос и те же исключения, что у рендера."""
    found = [hit['name'] for hit in step['found']]
    variant = (step.get('variants') or [step['text']])[0]
    block = tool_find_semantic_hits(variant, shown=set(found), roots=roots)
    return set(found) | {hit['name'] for hit in block}


def _main(argv=None):
    parser = argparse.ArgumentParser(description='Замер видимости tool_find с добором и без.')
    parser.add_argument('--project', default='py_modules', choices=tuple(_DEFAULT_ROOTS))
    parser.add_argument('--dev', default=str(_DEFAULT_DEV), help='путь к blind-dev.json')
    parser.add_argument('--root', default=None, help='корень проекта; пусто — стандартный для проекта')
    parser.add_argument('--top', type=int, default=10, help='находок на шаг в замере')
    args = parser.parse_args(argv)
    root = args.root if args.root is not None else _DEFAULT_ROOTS[args.project]
    roots = [root] if root else None
    rows = json.loads(Path(args.dev).read_text(encoding='utf-8'))[args.project]
    out = measure(rows, roots, args.top)
    print(f'{args.project}: {len(rows)} строк DEV, топ-{args.top}')
    for mode in _MODES:
        m = out[mode]
        pct = round(100 * m['steps_visible'] / m['steps_total']) if m['steps_total'] else 0
        print(f'  {mode}: шаги {m["steps_visible"]}/{m["steps_total"]} ({pct}%) · '
              f'строки {m["rows_visible"]}/{m["rows"]} · союз {m["rows_union"]}/{m["rows"]} · '
              f'нарезка мимо {m["step_mismatch"]} · первый {m["first_ms"]}мс · '
              f'медиана {m["median_ms"]}мс · p90 {m["p90_ms"]}мс')


if __name__ == '__main__':
    _main()