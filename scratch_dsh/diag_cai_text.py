"""Diagnostic: visibility per DEV row through the REAL `bin/cai find` print path
(`CaiFind.main` stdout captured), with the semantic block off and on.

    cd /var/www/acme-service-ai
    TOOL_USAGE_OFF=1 PYTHONPATH=src:<WT> <py> scratch_dsh/diag_cai_text.py
"""
import contextlib
import io
import json
import os
import re
import sys
from pathlib import Path

os.environ.setdefault('TOOL_USAGE_OFF', '1')

DEV = Path('/tmp/claude/-var-www-acme-service-payment-gateway/'
           'c0adac9d-6090-4461-b577-321e76656e7b/scratchpad/goal-blind/blind-dev.json')

from cai_.cai_find import CaiFind

rows = json.loads(DEV.read_text(encoding='utf-8'))['acme']


def render(row):
    cai = CaiFind()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cai.main(row['query'].split())
    return buf.getvalue()


for mode in ('0', '1'):
    os.environ['TOOL_FIND_SEMANTIC'] = mode
    vis = tot = rows_ok = 0
    misses = []
    for i, row in enumerate(rows):
        text = render(row)
        ok = [any(n and re.search(r'\b%s\b' % re.escape(n), text) for n in st)
              for st in row['steps']]
        vis += sum(ok)
        tot += len(ok)
        rows_ok += all(ok)
        if not all(ok):
            misses.append((i, [st for st, k in zip(row['steps'], ok) if not k]))
    label = 'lexical only' if mode == '0' else 'with block'
    print(f'{label}: steps {vis}/{tot} ({round(100 * vis / tot)}%) rows {rows_ok}/{len(rows)}')
    for i, m in misses:
        print(f'  row {i} missed {m}')
