"""Замер задержки «bin/cai find» на печатном пути CaiFind: холодный первый вызов, затем тёплые.

Прогоняет DEV-запросы twice-режима (блок выключен/включён) тем же путём, что и печатная
выдача (capture_print), но таймер — вокруг всего вызова main. Только чтение, acmes
файлы не правит.
"""
import io
import json
import os
import statistics
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

os.environ.setdefault('TOOL_USAGE_OFF', '1')
WT = Path('~/projects/py_modules/.claude/worktrees/dsh-semantic-block-for-project-sea-1207-065637-61d0')
DEV = Path('/tmp/claude/-var-www-acme-service-payment-gateway/'
           'c0adac9d-6090-4461-b577-321e76656e7b/scratchpad/goal-blind/blind-dev.json')

sys.path.insert(0, '/var/www/acme-service-ai/src')
sys.path.insert(0, str(WT))
from cai_.cai_find import CaiFind  # noqa: E402


def timed(query: str) -> float:
    """Миллисекунды на полный печатный путь поиска одного запроса."""
    t0 = time.perf_counter()
    with redirect_stdout(io.StringIO()):
        CaiFind().main(query.split())
    return (time.perf_counter() - t0) * 1000


def run(mode: str) -> None:
    os.environ['TOOL_FIND_SEMANTIC'] = '0' if mode == 'lexical' else '1'
    lat = [timed(row['query']) for row in json.loads(DEV.read_text(encoding='utf-8'))['acme']]
    warm = lat[1:]
    print(f'{mode}: первый {lat[0]:.0f}мс · медиана {statistics.median(warm):.0f}мс · '
          f'p90 {sorted(warm)[int(len(warm) * 0.9)]:.0f}мс')


if __name__ == '__main__':
    run('semantic')   # тёплый индекс строится на первом запросе режима
    run('semantic')   # второй прогон — совсем тёплый
    run('lexical')
