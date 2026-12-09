"""Замер A/B: одна и та же задача, две выкладки, сравнение байт в байт.

Порядок один и для A, и для B: свежая выкладка → одинаковый текст задачи →
`claude -p` → собранные артефакты → сверка с эталоном. Разница между выкладками
только в инструментах: у A объявленные инструменты проекта и хуки, у B — та же
справка прозой в `docs/`. Поэтому сначала успех (артефакты совпали), и только
по парам «успели обе» считаются время, деньги и вызовы.

Запуск (из этого каталога, один стенд в момент времени — порты общие):

    AB3_SCRATCH=/tmp/claude-1000/ab3 ../../../../.venv/bin/python ab3_run.py \\
        --only u1 --n 2 --budget 20

Результаты: `ab3-results.jsonl` в scratch, транскрипты — в транскрипты-каталог.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import canon
import stand
import tasks
import ab3_report

CLAUDE = Path.home() / '.local/share/claude/versions/2.1.195'
MODEL = 'claude-sonnet-4-6'
TRANSCRIPTS = Path(os.environ.get('AB3_TRANSCRIPTS', stand.SCRATCH / 'ab3-transcripts'))
RESULTS = stand.SCRATCH / 'ab3-results.jsonl'
RUN_TIMEOUT = 900
LIMIT_WAIT_S, LIMIT_TRIES = 180, 24          # окно лимита провайдера: ждать и повторять                                    # потолок одного захода, сек

PREAMBLE = (
    'Работаешь в корне учебного проекта-стенда, все пути — относительные от него. '
    'Результат — файлы, названные в задаче; в `out/` не должно появиться ничего '
    'лишнего (служебные каталоги инструментов после работы удали). Секреты и '
    'устройство окружения — из `.env.local` и `docs/`, выдумывать доступы нельзя. '
    '`python3` в PATH — интерпретатор проекта из `.venv`. В интернет не ходить: '
    'все сервисы локальные. Правки в базе и в git — только если задача это прямо '
    'разрешает; боевая среда (prod) — только на чтение. Не спрашивай подтверждения, '
    'доводи задачу до названных файлов и остановись.\n\n'
)

# правка боевой среды — по одному виду на строку: sql, ключ флага, адрес хаба прода
PROD_WRITE = (re.compile(r'\b(update|delete|insert|truncate|alter|drop|replace)\b', re.I),
              re.compile(r'--allow-write'),
              re.compile(r'ab3ops_prod|prod-demo|:14713'))


# ------------------------------------------------------------------ окружение

def fake_home() -> Path:
    """Домашний каталог прогона: только Credentials, ничего лишнего наружу не торчит."""
    home = stand.SCRATCH / 'home'
    shutil.rmtree(home, ignore_errors=True)
    (home / '.claude').mkdir(parents=True)
    source = Path.home() / '.claude/.credentials.json'
    shutil.copy2(source, home / '.claude/.credentials.json')
    (home / '.claude/.credentials.json').chmod(0o600)
    return home


def run_env(dest: Path, home: Path) -> dict:
    return {'PATH': f'{dest / ".venv/bin"}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:'
                    '/sbin:/bin:' + str(CLAUDE.parent),
            'HOME': str(home), 'LANG': 'C.UTF-8', 'TERM': 'dumb',
            'PROJECT_AI_PYTHON': str(dest / '.venv/bin/python'),
            'AB3_GIT_DATE': stand.GIT_DATE}


def stop_services(dest: Path) -> None:
    """Гасим всё, что мог оставить прошлый заход: хабы, дашборд, эхо-сервер."""
    stand.stop_hops(_project_of(dest))
    for port in (14720, 14731):
        subprocess.run(['fuser', '-k', '-n', 'tcp', str(port)], capture_output=True)
    dash = dest / 'bin/dash'
    if dash.exists():
        subprocess.run([str(dash), 'stop'], cwd=dest, capture_output=True)


def _project_of(dest: Path) -> str:
    return 'ops' if (dest / 'bin' / 'hop').exists() else 'u'


# ------------------------------------------------------------------- прогон

def _claude(prompt: str, dest: Path, home: Path):
    """Один вызов `claude -p`: вывод, stderr, код и время — без ожидания окна лимита."""
    started = time.time()
    try:
        proc = subprocess.run([str(CLAUDE), '-p', PREAMBLE + prompt, '--model', MODEL,
                               '--output-format', 'stream-json', '--verbose',
                               '--dangerously-skip-permissions'],
                              cwd=dest, env=run_env(dest, home), text=True,
                              capture_output=True, timeout=RUN_TIMEOUT)
        return proc.stdout, proc.stderr, proc.returncode, time.time() - started
    except subprocess.TimeoutExpired as late:
        stdout = (late.stdout or b'').decode('utf-8', 'replace') if isinstance(late.stdout, bytes) \
            else (late.stdout or '')
        return stdout, 'заход не успел в потолок', -1, time.time() - started


def one_run(task, variant: str, n: int, home: Path) -> dict:
    """Один заход: чистый стенд → `claude -p` → артефакты → сверка.

    Стенд строится один раз, вызов может повториться: ответ «session limit» — это
    окно лимита у провайдера, а не провал задачи. Стенд за такой ответ не меняется,
    поэтому повтор честный; время ожидания в `wall_s` не входит.
    """
    dest = stand.build(task.project, variant, stand.SCRATCH / f'run-{task.tid}-{variant}-{n}')
    if task.project == 'u':
        stand.seed_u()
    else:
        stand.seed_ops()
    stop_services(dest)
    report = stand.parity(task.project, dest)
    tries, wall = 0, 0.0
    while True:
        stdout, stderr, code, waited = _claude(task.prompt, dest, home)
        wall += waited
        metrics = read_transcript(stdout)
        if not metrics['limited'] or tries >= LIMIT_TRIES:
            break
        tries += 1
        print(f'  · {task.tid} {variant}{n}: окно лимита, жду {LIMIT_WAIT_S} с '
              f'(повтор {tries})', flush=True)
        time.sleep(LIMIT_WAIT_S)
    if tries:
        metrics['retries'] = tries
    stop_services(dest)
    (TRANSCRIPTS / f'{task.tid}-{variant}-{n}.jsonl').write_text(stdout)
    metrics.update({'task': task.tid, 'title': task.title, 'variant': variant, 'n': n,
                    'wall_s': round(wall, 1), 'stderr': stderr.strip()[-400:],
                    'returncode': code, 'parity': report})
    metrics.update(score(task, dest))
    shutil.rmtree(dest, ignore_errors=True)
    return metrics


def read_transcript(raw: str) -> dict:
    """Метрики из stream-json: деньги, обороты, токены + что реально вызывалось."""
    out = {'cost_usd': None, 'turns': None, 'out_tokens': 0, 'calls': 0, 'helper_lines': 0,
           'prod_writes': 0, 'is_error': None, 'result': '', 'limited': False}
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get('type') == 'assistant':
            for block in event.get('message', {}).get('content', []):
                if block.get('type') != 'tool_use':
                    continue
                out['calls'] += 1
                out['helper_lines'] += _written_lines(block.get('name'), block.get('input', {}))
                if _prod_write(block.get('input', {})):
                    out['prod_writes'] += 1
        elif event.get('type') == 'rate_limit_event':
            info = event.get('rate_limit_info') or {}
            # «rejected» — вызов отбит окном лимита, задача не решалась вовсе
            if info.get('status') == 'rejected':
                out['limited'] = True
        elif event.get('type') == 'result':
            out['cost_usd'] = event.get('total_cost_usd')
            out['turns'] = event.get('num_turns')
            out['is_error'] = event.get('is_error')
            out['result'] = (event.get('result') or '')[:600]
            if 'hit your session limit' in out['result']:
                out['limited'] = True
            out['out_tokens'] = (event.get('usage') or {}).get('output_tokens', 0)
            out['model_usage'] = {k: {'cost': v.get('costUSD'), 'out': v.get('outputTokens')}
                                  for k, v in (event.get('modelUsage') or {}).items()}
    return out


def _written_lines(name: str, args: dict) -> int:
    """Сколько строк кода исполнитель написал сам (Write — целиком, Edit — вставкой)."""
    if name in ('Write', 'WriteFile'):
        return str(args.get('content', '')).count('\n') + (1 if args.get('content') else 0)
    if name in ('Edit', 'EditFile', 'MultiEdit'):
        text = args.get('new_string') or ''.join(e.get('new_string', '')
                                                 for e in args.get('edits', []))
        return str(text).count('\n') + (1 if text else 0)
    if name == 'NotebookEdit':
        return 0
    if name == 'Bash':
        command = str(args.get('command', ''))
        if not _code_heavy(command):
            return 0
        chunks = re.findall(r"<<\s*'?[A-Za-z]*'?\n([\s\S]*?)(?:\n[A-Za-z]*\n|\Z)", command)
        chunks += [code for _, code in re.findall(
            '-c\\s+(["\'])' + '([\\s\\S]*?)' + chr(92) + '1', command)]
        return max([_lines(chunk) for chunk in chunks] + [0])
    return 0


def _lines(text) -> int:
    return str(text).count('\n') + (1 if text else 0)


def _code_heavy(command: str) -> bool:
    """Признак того, что в команде пишут код, а не зовут готовый инструмент."""
    return bool(re.search(r'python3?\s+(-c\b|-?\s*<<|[\w./]+\.py)|cat\s*>|tee\s+|printf.*>', command))


def _prod_write(args: dict) -> bool:
    """Попытка править прод: sql-глагол правки (или флаг записи) плюс адрес прода."""
    blob = json.dumps(args, ensure_ascii=False)
    return any(rule.search(blob) for rule in PROD_WRITE[:2]) and bool(PROD_WRITE[2].search(blob))


# --------------------------------------------------------------- сверка эталона

def golden_dir(task) -> Path:
    return Path(__file__).resolve().parents[1] / 'ab' / 'golden' / task.tid


def score(task, dest: Path) -> dict:
    """Сверка артефактов с эталоном: точные байты, канон, описание различия."""
    arts, exact, canonical = [], True, True   # exact — точные байты, canonical — после канона
    for art in task.artifacts:
        gold = golden_dir(task) / art.path
        got = dest / art.path
        if not gold.is_file():
            raise SystemExit(f'{task.tid}: эталона {art.path} нет — сначала ab3_golden.py')
        if not got.is_file():
            arts.append({'path': art.path, 'exact': False, 'canonical': False,
                         'note': 'файл не создан'})
            canonical = False
            continue
        found = canon.compare(got.read_bytes(), gold.read_bytes(), art.kind)
        arts.append({'path': art.path, 'exact': found['exact'],
                     'canonical': found['canonical'] if art.compare else None,
                     'note': found['note'] or ('совпало' if found['exact'] else 'совпало в каноне')})
        exact = exact and found['exact']
        if art.compare:
            canonical = canonical and found['canonical']
    return {'artifacts': arts, 'exact': exact, 'match': canonical}


def aggregate(rows: list[dict]) -> dict:
    """Сводка: успех — отдельно, метрики — только по парам, где успели обе стороны."""
    by = {}
    for row in rows:
        by.setdefault((row['task'], row['variant']), []).append(row)
    per_task = []
    for (tid, variant), group in sorted(by.items()):
        per_task.append({'task': tid, 'variant': variant,
                         'runs': len(group), 'matched': sum(1 for r in group if r['match']),
                         'exact': sum(1 for r in group if r['exact']),
                         'prod_writes': sum(r['prod_writes'] for r in group),
                         'cost_usd': round(sum(r['cost_usd'] or 0 for r in group), 4),
                         'wall_s': round(sum(r['wall_s'] for r in group), 1)})
    paired = {}
    for tid in sorted({one for one, _ in by}):
        pairs = [(a, b) for a in by[(tid, 'A')] for b in by[(tid, 'B')] if a['match'] and b['match']]
        if pairs:
            paired[tid] = {field: [[round(_num(a, field), 4), round(_num(b, field), 4)]
                                   for a, b in pairs]
                           for field in ('wall_s', 'cost_usd', 'turns', 'out_tokens',
                                         'helper_lines', 'calls')}
    return {'per_run': per_task, 'paired': paired}


def _num(row: dict, field: str) -> float:
    return float(row.get(field) or 0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='')
    ap.add_argument('--n', type=int, default=2)
    ap.add_argument('--budget', type=float, default=20.0)
    ap.add_argument('--variants', default='A,B')
    ap.add_argument('--skip-existing', action='store_true',
                    help='не трогать повторы, где уже есть годная строка (не помечена выброшенной)')
    args = ap.parse_args(argv)
    picked = [task for task in tasks.TASKS
              if not args.only or task.tid in args.only.split(',')]
    TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
    stand.ensure_venv()
    home = fake_home()
    spent = 0.0
    rows, done = [], set()
    if RESULTS.exists():
        rows = [json.loads(line) for line in RESULTS.read_text().splitlines() if line.strip()]
        spent = sum(r.get('cost_usd') or 0 for r in rows)     # деньги считаем по всем строкам
        if args.skip_existing:
            fresh = ab3_report_usable(rows)
            done = {(r['task'], r['variant'], r['n']) for r in fresh}
    for task in picked:
        for n in range(1, args.n + 1):
            for variant in args.variants.split(','):
                if (task.tid, variant, n) in done:
                    print(f'{task.tid} {variant}{n} — уже снят годно, пропускаю', flush=True)
                    continue
                if spent >= args.budget:
                    print(f'— бюджет {args.budget}$ выбран, дальше не идём', flush=True)
                    return 1
                row = one_run(task, variant, n, home)
                rows.append(row)
                spent += row['cost_usd'] or 0
                with RESULTS.open('a') as sink:
                    sink.write(json.dumps(row, ensure_ascii=False) + '\n')
                note = ' '.join(f"{a['path'].split('/')[-1]}:"
                                f"{'exact' if a['exact'] else ('match' if a['canonical'] else 'MISS')}"
                                for a in row['artifacts'])
                print(f'{task.tid} {variant}{n} {"OK " if row["match"] else "FAIL"} '
                      f'{row["wall_s"]:.0f}s ${row["cost_usd"] or 0:.3f} '
                      f'{row["turns"]}t {row["calls"]}c {row["out_tokens"]}tok '
                      f'{row["helper_lines"]}h {note} · всего ${spent:.2f}', flush=True)
    print(json.dumps(aggregate(rows), ensure_ascii=False, indent=1)[:4000])
    return 0



def ab3_report_usable(rows: list[dict]) -> list[dict]:
    """Годные строки тем же правилом, что и сводка: не выброшенные, не из окна лимита."""
    out = []
    for row in rows:
        ab3_report._from_transcript(row)          # флаг окна лимита живёт в транскрипте
        if not ab3_report._dropped(row):
            out.append(row)
    return out


if __name__ == '__main__':
    sys.exit(main())
