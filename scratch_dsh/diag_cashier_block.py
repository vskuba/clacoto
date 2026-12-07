"""Diagnostic: per missed Acme DEV step — what the «по смыслу» block shows and
the rank of the expected tool in the pure embedding list of the project's own tree.

Runs the real CaiFind path (chain if the splitter cuts, flat otherwise) from
/var/www/acme-service-ai with PYTHONPATH=src:<worktree>.

    cd /var/www/acme-service-ai
    TOOL_USAGE_OFF=1 PYTHONPATH=src:<WT> <py> -x scratch ...
"""
import json
import os
import sys
from pathlib import Path

os.environ.setdefault('TOOL_USAGE_OFF', '1')

DEV = Path('/tmp/claude/-var-www-acme-service-payment-gateway/'
           'c0adac9d-6090-4461-b577-321e76656e7b/scratchpad/goal-blind/blind-dev.json')

from cai_.cai_find import CaiFind
import numpy as np
from tool_.tool_find_semantic import (ToolFindSemanticIndex, tool_find_semantic_hits,
                                      TOOL_FIND_SEMANTIC_TOP, TOOL_FIND_SEMANTIC_MIN)

rows = json.loads(DEV.read_text(encoding='utf-8'))['acme']
cai = CaiFind()
roots = cai._roots_all()
src = Path(cai.roots()[0])
own = ToolFindSemanticIndex([src])          # pure embedding list of the project's own tree
own_matrix = own._matrix
own_names = [u['record']['name'] for u in own._units]
own_spans = [(u['record']['name'], u['start'], u['count']) for u in own._units]
encoder = own._encoder
print(f'own-tree units: {len(own._units)} functions, {len(own_names)} vectors; '
      f'roots={roots}')


def own_rank(text, want):
    """Rank of `want` in the FULL embedding ranking of the own tree (no threshold, no shown)."""
    q = np.asarray(encoder([text.strip()])[0], dtype=np.float32)
    n = float(np.linalg.norm(q))
    if n:
        q = q / n
    sims = own_matrix @ q
    best = {}
    for name, start, count in own_spans:
        s = float(sims[start:start + count].max())
        if s > best.get(name, -2.0):
            best[name] = s
    ranked = sorted(best.items(), key=lambda p: -p[1])
    names = [p[0] for p in ranked]
    if want in names:
        rank = names.index(want) + 1
        return f'#{rank} sim={ranked[rank - 1][1]:.3f}', ranked
    return 'ABSENT', ranked


for number, row in enumerate(rows):
    chain = cai._chain(row['query'])
    steps = []
    if chain is not None:
        for i, step in enumerate(chain['steps']):
            variant = (step.get('variants') or [step['text']])[0]
            names = [h.get('name', '') for h in step['found']]
            wants = row['steps'][i] if i < len(row['steps']) else ()
            steps.append((variant, names, wants, len(chain['steps'])))
        mode = f'chain({len(chain["steps"])})'
    else:
        found = cai.search(row['query'])
        steps.append((row['query'], [h.get('name', '') for h in found],
                      [w for s in row['steps'] for w in s if w], 1))
        mode = 'flat'
    print(f'\n=== row {number} [{mode}] {row["query"]}')
    for variant, names, wants, _ in steps:
        block = tool_find_semantic_hits(variant, shown=set(names), roots=roots,
                                        limit=TOOL_FIND_SEMANTIC_TOP)
        shown_want = [w for w in wants if w and w in names]
        missed = [w for w in wants if w and w not in names]
        print(f'  step «{variant[:70]}»')
        print(f'    lexical shown: {names[:12]}')
        print('    block: ' + (' | '.join(
            f"{h['name']}[{h['root'][:12]}]{h['coverage']:.2f}" for h in block) or 'EMPTY'))
        for want in wants:
            if not want:
                continue
            in_block = [h for h in block if h['name'] == want]
            rank_txt, ranked = own_rank(variant, want)
            top5 = ', '.join(f'{nm}({s:.2f})' for nm, s in ranked[:5])
            status = 'VISIBLE' if (want in names or in_block) else 'MISSED'
            print(f'    {status} {want}: own-tree rank {rank_txt}; '
                  f'own top5: {top5}')
print()
print(f'params: top={TOOL_FIND_SEMANTIC_TOP} min={TOOL_FIND_SEMANTIC_MIN}')
