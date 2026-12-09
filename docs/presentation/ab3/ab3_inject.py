"""Вклеить строки замеров в слайд: вывод `ab3_report.py --emit rows` между маркерами.

Слайд не хранит числа — он их рисует из массива `AB`; чтобы картинка и README
считались из одного места, строки генерирует `ab3_report.py`, а этот скрипт только
раскладывает их по разметке `/*ab-rows*/ … /*end-ab-rows*/`.

    AB3_SCRATCH=/tmp/claude-1000/ab3 python ab3_inject.py [--check]

`--check` — ничего не писать, только сказать, совпадает ли уже вклеенное со сводкой.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import ab3_report
import stand

HERE = Path(__file__).resolve().parent
SLIDES, README = HERE.parent / 'slides.html', HERE.parent / 'README.md'
BEGIN, END = '/*ab-rows*/', '/*end-ab-rows*/'
TBEGIN, TEND = '<!--ab-table-->', '<!--end-ab-table-->'


def emit(results: Path) -> tuple[str, int]:
    """Тот же код, что у `--emit rows`, только текстом для вклейки."""
    rows = ab3_report.load(results)
    text = ab3_report.js_rows(rows, ab3_report.load(results, usable_only=False)).strip()
    return text, len(rows)


def splice(path: Path, begin: str, end: str, body: str) -> bool:
    """Заменить участок между маркерами; True — если там уже стояло то же самое."""
    text = path.read_text(encoding='utf-8')
    i, j = text.index(begin) + len(begin), text.index(end)
    if text[i:j].strip() == body.strip():
        return True
    path.write_text(text[:i] + body + text[j:], encoding='utf-8')
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--results', default=str(stand.SCRATCH / 'ab3-results.jsonl'))
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args(argv)
    rows = ab3_report.load(Path(args.results))
    parts = [('\n' + emit(Path(args.results))[0] + '\n', SLIDES, BEGIN, END),
             ('\n' + ab3_report.md_table(rows) + '\n', README, TBEGIN, TEND)]
    moved = []
    for body, path, begin, end in parts:
        if args.check:                      # проверка на прочтённом, файл не трогаем
            same = path.read_text(encoding='utf-8').split(begin)[1].split(end)[0].strip() \
                == body.strip()
        else:
            same = splice(path, begin, end, body)
        if not same:
            moved.append(path.name)
    print(f'сводка: прогонов {len(rows)}'
          + (' — устарело: ' + ', '.join(moved) if args.check and moved
             else (' — вклеено в ' + ', '.join(moved) if moved else ' — везде по сводке')))
    return 1 if (args.check and moved) else 0


if __name__ == '__main__':
    sys.exit(main())
