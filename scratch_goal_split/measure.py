"""Замер ВИДИМОСТИ ожидаемого инструмента на шаге цепочки, по способам поиска.

Методы (что реально видит человек/агент на шаге):
  chain_pick    — только выбор шага (top-1 цепочки, строка `→ …`);
  chain_shown   — top-4 цепочки: «выбор + ещё:», ровно как печатает CLI (per_step=4);
  chain_deep    — то же, но per_step=6 (насколько глубже надо заглянуть в тот же голос);
  flat_step     — `tool_find` формулировкой шага из цепочки, top-6 («не то — ищи шаг отдельно»);
  flat_human    — `tool_find` человеческой формулировкой действия, top-6 (верхняя граница:
                  нарезка не при чём, только ранжировщик);
  whole         — один мешок слов: `tool_find` всем запросом, top-6 (наивный путь);
  shown+flat    — union chain_shown и flat_step: путь, который советует сама заставка цепочки.

Эталон шага — множество допустимых инструментов; видно = хотя бы один попал в вывод.
Шаг цепочки сопоставляется действию по пересечению слов (когда нарезка не совпала с
эталоном числа шагов, два действия могут попасть на один шаг — так и считается).
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, '~/projects/py_modules/.claude/worktrees/dsh-keep-strong-hit-when-moved-1207-043138-ef63')

from corpus import GOALS  # noqa: E402

from tool_.tool_find import tool_find  # noqa: E402
from tool_.tool_find_steps import tool_find_steps  # noqa: E402

TOP = 6
WORD = re.compile(r'[a-zа-яё]+')
METHODS = ('chain_pick', 'chain_shown', 'chain_deep', 'flat_step', 'flat_human', 'whole', 'shown_flat')


def _names(hits):
    return [h['name'] for h in hits]


def _seen(names, want):
    return any(n in want for n in names)


def _tokens(text):
    return set(WORD.findall(text.lower().replace('ё', 'е')))


def _align(phrases, steps):
    """Номер шага цепочки для каждого действия: максимум общих слов, при равных — ближайший."""
    got = [_tokens(s['text']) for s in steps]
    order = list(range(len(steps)))
    return [max(order, key=lambda j: (len(_tokens(p) & got[j]), -abs(j - i)))
            for i, p in enumerate(phrases)]


def measure():
    rows = []
    for goal in GOALS:
        query = goal['query']
        whole = _names(tool_find(query, limit=TOP))
        chain2 = tool_find_steps(query, per_step=4)['steps']
        chain6 = tool_find_steps(query, per_step=6)['steps']
        align = _align(goal['phrases'], chain2)

        step_rows = []
        for i, want in enumerate(goal['want']):
            j = align[i]
            step = chain2[j]
            shown = _names(step['found'])
            deep = _names(chain6[j]['found'])
            flat = _names(tool_find(step['text'], limit=TOP))
            human = _names(tool_find(goal['phrases'][i], limit=TOP))
            step_rows.append({
                'goal': goal['id'], 'step': i + 1, 'phrase': goal['phrases'][i],
                'step_text': step['text'], 'chain_step': j + 1, 'merged': j != i,
                'want': sorted(want),
                'chain_pick': shown[:1], 'chain_shown': shown, 'chain_deep': deep,
                'flat_step': flat, 'flat_human': human, 'whole': whole,
                'v_chain_pick': _seen(shown[:1], want),
                'v_chain_shown': _seen(shown, want),
                'v_chain_deep': _seen(deep, want),
                'v_flat_step': _seen(flat, want),
                'v_flat_human': _seen(human, want),
                'v_whole': _seen(whole, want),
                'v_shown_flat': _seen(shown + flat, want),
            })
        rows.append({
            'id': goal['id'], 'query': query, 'want_steps': goal['steps'],
            'got_steps': len(chain2), 'count_ok': len(chain2) == goal['steps'],
            'steps': step_rows,
        })
    return rows


def summarize(rows):
    steps = [s for g in rows for s in g['steps']]
    out = {'goals': len(rows), 'steps': len(steps), 'methods': {}}
    for m in METHODS:
        key = 'v_' + m
        out['methods'][m] = {
            'step_vis': f"{sum(1 for s in steps if s[key])}/{len(steps)}",
            'goal_all': f"{sum(1 for g in rows if all(s[key] for s in g['steps']))}/{len(rows)}",
        }
    out['count_ok'] = f"{sum(1 for g in rows if g['count_ok'])}/{len(rows)}"
    out['over'] = sum(1 for g in rows if g['got_steps'] > g['want_steps'])
    out['under'] = sum(1 for g in rows if g['got_steps'] < g['want_steps'])
    return out


if __name__ == '__main__':
    rows = measure()
    (HERE / 'result.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summarize(rows), ensure_ascii=False, indent=1))
    for g in rows:
        flag = '' if g['count_ok'] else f"   ⚑ нарезка {g['got_steps']} ≠ эталон {g['want_steps']}"
        print(f"\n{g['id']} [{g['want_steps']}] {g['query']}{flag}")
        for s in g['steps']:
            marks = ' '.join(f"{m}={'+' if s['v_' + m] else '-'}" for m in METHODS)
            merge = ' (шаг совмещён)' if s['merged'] else ''
            print(f"   {s['step']}. «{s['phrase']}» → шаг {s['chain_step']} «{s['step_text']}»{merge}")
            print(f"      ждём {','.join(s['want'])}: {marks}")
            for label, key, field in (('цепочка', 'v_chain_shown', 'chain_shown'),
                                      ('flat6-шаг', 'v_flat_step', 'flat_step'),
                                      ('flat6-чел', 'v_flat_human', 'flat_human'),
                                      ('whole6', 'v_whole', 'whole')):
                if not s[key]:
                    print(f"      ✗ {label}: {', '.join(s[field])}")
