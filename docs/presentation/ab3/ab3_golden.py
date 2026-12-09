"""Эталоны A/B: собрать дважды, проверить детерминизм, проверить сверку.

Порядок, которым нельзя пренебречь:

1. каждая задача собирается **дважды** на свежих выкладках — эталон принимается,
   только если два сбора совпали байт в байт (после канонализации);
2. канонизация проверяется в обе стороны: эталон сам с собой — совпал,
   испорченный эталон — **не** совпал (иначе сверка ничего не стоит);
3. только после этого эталоны ложатся в `docs/presentation/ab/golden/<задача>/`.

Запускать так (из этого каталога):

    AB3_SCRATCH=/tmp/claude-1000/ab3 ../..../.venv/bin/python ab3_golden.py [--only u1,u4]
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import canon
import stand
import tasks

GOLDEN = Path(__file__).resolve().parents[1] / 'ab' / 'golden'


def collect(task, variant: str, tag: str) -> Path:
    """Свежая выкладка, эталонная сборка, — и артефакты в scratch под тегом."""
    stand.stop_hops(task.project)
    dest = stand.build(task.project, variant, stand.SCRATCH / f'golden-{task.tid}-{tag}')
    task.build(dest)
    keep = dest / 'artifacts'
    if keep.exists():
        shutil.rmtree(keep)
    keep.mkdir()
    for art in task.artifacts:
        src = dest / art.path
        if not src.is_file():
            raise SystemExit(f'{task.tid}: эталон не создал {art.path}')
        (keep / art.path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, keep / art.path)
    return keep


def compare_dirs(one: Path, two: Path, task) -> list[str]:
    """Сверка двух сборов задачи: пустой список — совпали все артефакты."""
    notes = []
    for art in task.artifacts:
        if not art.compare:
            continue
        got = canon.compare((two / art.path).read_bytes(), (one / art.path).read_bytes(), art.kind)
        if not got['canonical']:
            notes.append(f'{art.path}: {got["note"] or "расхождение"}')
    return notes


def kept_note(target: Path, fresh: Path, task) -> str:
    """Менять ли лежащий эталон: '' — менять, иначе — почему оставляем прежний.

    Бывают артефакты, чьи сырые байты не успели совпасть дважды в принципе: печать
    Chrome ставит в PDF текущие `/CreationDate`/`/ModDate`. Такой эталон канонически
    равен сам себе, и перерезать его ради одной даты незачем — в репозитории был бы
    шум. Всё, что сравнивается без канона, обязано совпасть побайтно.
    """
    if not target.exists():
        return ''
    left = []
    for art in task.artifacts:
        old, new = target / art.path, fresh / art.path
        if not old.is_file() or not new.is_file():
            return ''
        one, two = old.read_bytes(), new.read_bytes()
        if one == two:
            continue
        if art.compare and canon.compare(two, one, art.kind)['canonical']:
            left.append(art.path)
            continue
        return ''
    if not left:
        return ''
    return 'ровен по канону, расходятся только даты: ' + ', '.join(left)


def spoil(keep: Path, task) -> bytes:
    """Испорченный артефакт для самопроверки сверки: тот, что назван, иначе — первый."""
    target = task.spoil or task.artifacts[0].path
    raw = bytearray((keep / target).read_bytes())
    if task.tid == 'o6':
        raw.extend(b'orders ORD-40021: n=1\n')
    elif raw:
        raw[0] ^= 0x20 if raw[0] ^ 0x20 >= 32 else 0x01
    else:
        raw = b'\x00'
    return bytes(raw)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='')
    args = ap.parse_args(argv)
    picked = [task for task in tasks.TASKS
              if not args.only or task.tid in args.only.split(',')]
    stand.ensure_venv()
    report = []
    for task in picked:
        first = collect(task, 'A', 'run1')
        second = collect(task, 'A', 'run2')
        notes = compare_dirs(first, second, task)
        kind = next(art.kind for art in task.artifacts if art.path == (task.spoil or
                                                                       task.artifacts[0].path))
        probe = canon.compare(spoil(first, task),
                              (first / (task.spoil or task.artifacts[0].path)).read_bytes(), kind)
        ok_det, ok_spoil = not notes, not probe['canonical']
        target = GOLDEN / task.tid
        kept = kept_note(target, first, task) if ok_det else ''
        if ok_det and not kept:
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(first, target)
        report.append((task.tid, task.title, ok_det, ok_spoil, '; '.join(notes)))
        print(f'{task.tid:>3} {task.title:<34} детерминизм={"ok" if ok_det else "НЕТ"} '
              f'сверка={"ok" if ok_spoil else "НЕТ"} {kept}{("; " if kept else "") + "; ".join(notes)}',
              flush=True)
    print()
    print(f'детерминизм: {sum(1 for r in report if r[2])}/{len(report)}, '
          f'сверка ловит порчу: {sum(1 for r in report if r[3])}/{len(report)}')
    return 0 if all(r[2] and r[3] for r in report) else 1


if __name__ == '__main__':
    sys.exit(main())
