"""Сколько агент делал бы инструменты сам, если бы готовых не было.

Считает по транскрипту запуска С инструментами (Claude Code stream-json, файл или папка
`.jsonl`), сколько времени занял бы тот же запуск БЕЗ них: агент шел бы тем же путем,
но каждый вызванный инструмент пришлось бы сочинять под задачу заново.

    python3 -m tool_.tool_cost <транскрипт|папка> [--repo PATH] [--calibration cal.json] [--json]
    python3 -m tool_.tool_cost fit <calibration.json>

Модель, вшитая в формулу: разовый инструмент — не «наколяка за шаг» и не «полноценный
общий инструмент»: он под статью задачи годится и непригоден для следующих, а общий слой
при этом продолжает допиливаться. Поэтому цена инструмента — не весь его объем, а
**сложность той части, которую задача реально выполнила**, умноженная на коэффициент.

Формула (подробнее — `docs/tool_cost.md`):

    points(инструмент)  = строки + 2·ветвления + 8·интеграции + 2·ловушки
    минуты(инструмент)  = k · points,  k — минут на пункт сложности
    без инструментов    = замер − время_на_шаги_инструментов + Σ минуты_создания

где
* `строки`     — логические строки выполненного кода (пустые и комментарии не в счет);
* `ветвления`  — цикломатика выполненных функций: `if`/`for`/`while`/`except`/тернарник/
                 comprehension по 1, `and`/`or` по (членов − 1), плюс 1 на функцию;
* `интеграции` — сколько разнородных внешних миров трогает выполненный код (ssh, база,
                 http, браузер, pdf, картинка, git, docker…) — по импортам и вызовам;
* `ловушки`    — выполненные строки, чей последний коммит — исправление (`fix`, «исправ…»,
                 «почин…», «не падает», «регресс»…): их знание куплено прежними ошибками;
* `k`          — из калибровки: прогоны шаг-в-шаг без инструментов дают пары
                 (сложность, минуты), по ним фитится `k = Σ c·m / Σ c²` (МК через ноль).

Без файла калибровки коэффициент не выдуман: отчет печатает «коэффициент не откалиброван»
и только сложность по инструментам.

Выполненный код берется из покрытия, если рядом с запуском лежат его данные (`.coverage*`
или экспорт `coverage json` — их рождает `COVERAGE_PROCESS_START` в стенде); иначе —
статический транзитивный граф вызовов внутри репозитория от вызванной функции входа
(в отчете поле `source`: `coverage`, `static` или `mixed`).

Ищут словами: цена инструментов; сколько без инструментов; оценка времени агента;
сколько стоит сделать инструмент с нуля.
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
import zlib
from datetime import datetime
from pathlib import Path

# ------------------------------------------------------------------ разбор транскрипта

# Шаги-инструменты в bash-команде: диспетчер проекта, модуль общего слоя, вызов его
# функции. Новый layout (`.clacoto/bin/cct …`) накрывается префиксом пути к `bin/`.
TOOL_COST_AI_RE = re.compile(
    r'(?:^|[\s;|&(])(?:\S*/)?(?:bin/cct|bin/project_ai)\s+([A-Za-z0-9_.-]+)')
TOOL_COST_PY_M_RE = re.compile(r'-m\s+([A-Za-z_][A-Za-z0-9_.]*)')
TOOL_COST_FROM_RE = re.compile(
    r'from\s+([A-Za-z_][A-Za-z0-9_.]*)\s+import\s+([A-Za-z_][A-Za-z0-9_]*)')
# Подкоманды диспетчера, ведущие в общий слой: поиск — в `tool_find`, список — в опись.
TOOL_COST_AI_SUBS = {'find': 'tool_.tool_find', 'list': 'tool_.tool_catalog'}
# Разделители команд в одной строке bash'а: шаг с `&&` разбирается по частям.
TOOL_COST_SEP_RE = re.compile(r'&&|\|\||[;\n|]')

# ------------------------------------------------------------------ формула сложности

# Веса пунктов формулы: строка, ветвление, интеграция, ловушка.
TOOL_COST_W_LINE = 1
TOOL_COST_W_BRANCH = 2
TOOL_COST_W_INTEGRATION = 8
TOOL_COST_W_PITFALL = 2

# Интеграции по корню импорта — какой внешний мир трогает выполненный код. `git`
# добавляется отдельно: по строковой константе команды (`git …`) в теле модуля.
TOOL_COST_INTEGRATIONS = {
    'ssh_': 'ssh', 'mysql_': 'база', 'sql_': 'база', 'sqllite3': 'база', 'redis_': 'база',
    'qdrant_': 'база', 'opensearch_': 'база', 'rabbitmq_': 'база',
    'http_': 'http', 'net_': 'http', 'socketio_': 'http', 'uvicorn_': 'http',
    'browser_': 'браузер', 'web_': 'браузер',
    'pdf_': 'pdf', 'docx_': 'документ',
    'image_': 'картинка', 'video_': 'картинка', 'font_': 'картинка',
    'docker_': 'docker', 'adb_': 'телефон', 'apk_': 'телефон',
    'telegram_': 'мессенджер', 'whatsapp_': 'мессенджер', 'slack_': 'мессенджер',
    'email_': 'почта', 'mail_': 'почта',
    'deploy_': 'выкладка', 'circleci_': 'ci',
}
# Паттерн коммита-исправления: строка, тронутая таким, — ловушка (знание куплено ошибкой).
TOOL_COST_FIX_RE = re.compile(
    r'(?i)\bfix(es|ed|ing)?\b|hotfix|исправ|почин|чинит|не пада|не падает|падает пр|'
    r'регресс|обход|костыл|краш|откат|вылеч')

# Потолки статического графа: цикл по импортам слоя без них обошел бы весь репозиторий.
TOOL_COST_MAX_FUNCS = 500
TOOL_COST_MAX_FILES = 80

# Имена функций входа при запуске модуля как CLI.
TOOL_COST_MAINS = ('main', 'cli', '_main')


def tool_cost_detect(command: str, repo: str = '') -> list:
    """Инструменты, вызванные одной bash-командой: [(модуль, {функции-входы}), …].

    Ищут словами: какие инструменты вызвала команда; чем запущен инструмент.

    Видит `bin/project_ai <mod|find>` (и новый layout `.clacoto/bin/cct …`),
    `python3 -m ns_.mod`, `from ns_.mod import func` внутри `python -c`. С `repo` чужие
    импорты отсекаются: инструмент — только тот модуль, файл которого лежит в репозитории.
    """
    found = []
    for part in TOOL_COST_SEP_RE.split(command or ''):
        if TOOL_COST_AI_RE.search(part):
            for m in TOOL_COST_AI_RE.finditer(part):
                sub = m.group(1)
                found.append((TOOL_COST_AI_SUBS.get(sub, sub if '.' in sub else f'bin:{sub}'),
                              ''))
            continue
        if 'python' in part:
            for m in TOOL_COST_PY_M_RE.finditer(part):
                found.append((m.group(1), ''))
        # `from …` ловим и в кусках без слова python: тело `python -c` режется
        # разделителями на строки, импорт оказывается в куске, где python уже не видно.
        for m in TOOL_COST_FROM_RE.finditer(part):
            mod, func = m.group(1), m.group(2)
            if '.' in mod and _tool_cost_file(repo, mod):
                found.append((mod, func))
            elif _tool_cost_file(repo, f'{mod}.{func}'):
                found.append((f'{mod}.{func}', ''))
    uniq = {}
    for tool, func in found:
        if tool.startswith('bin:') or tool in TOOL_COST_AI_SUBS.values():
            pass
        elif not _tool_cost_file(repo, tool):
            continue
        uniq.setdefault(tool, set()).add(func)
    return [(tool, funcs) for tool, funcs in uniq.items()]


def tool_cost_parse(paths, repo: str = '') -> list:
    """Запуски из транскриптов Claude Code (файл или папка `*.jsonl`), по файлу на запуск.

    Ищут словами: разобрать транскрипт; время шагов инструмента; что запускал агент.

    Каждый шаг — вызов инструмента с временем: `t_end` — timestamp строки `tool_result`;
    `t_start` — timestamp строки `tool_use`, а в версиях лога без него — последний
    timestamp до `tool_use` (шаги, отданные одним сообщением, стартуют от него). Замер
    запуска — `duration_ms` строки `result`, без нее — крайний разрыв timestamps.
    """
    runs = []
    for path in _tool_cost_expand(paths):
        steps, pending = [], {}
        first_ts, last_ts, measured, cwd, session = None, None, 0.0, '', ''
        with open(path, encoding='utf-8', errors='replace') as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                ts = _tool_cost_ts(d.get('timestamp'))
                if ts:
                    first_ts = first_ts or ts
                    last_ts = ts
                kind = d.get('type')
                if kind == 'system' and d.get('subtype') == 'init':
                    cwd, session = d.get('cwd', ''), d.get('session_id', '')
                elif kind == 'result':
                    measured = max(measured, float(d.get('duration_ms') or 0) / 1000)
                elif kind == 'assistant':
                    for c in _tool_cost_content(d):
                        if c.get('type') != 'tool_use' or c.get('name') != 'Bash':
                            continue
                        cmd = (c.get('input') or {}).get('command', '')
                        step = {'id': c.get('id'), 'command': cmd,
                                'calls': tool_cost_detect(cmd, repo),
                                't_start': ts or last_ts, 't_end': None, 'seconds': 0.0}
                        pending[c.get('id')] = step
                        steps.append(step)
                elif kind == 'user':
                    for c in _tool_cost_content(d):
                        if c.get('type') != 'tool_result':
                            continue
                        step = pending.get(c.get('tool_use_id'))
                        if step is not None and step['t_end'] is None:
                            step['t_end'] = ts or last_ts
        for step in steps:
            if step['t_start'] and step['t_end'] and step['t_end'] > step['t_start']:
                step['seconds'] = step['t_end'] - step['t_start']
        measured = measured or (last_ts - first_ts if first_ts and last_ts else 0.0)
        runs.append({'file': str(path), 'session': session, 'cwd': cwd,
                     'measured_s': round(measured, 1), 'steps': steps})
    return runs


def tool_cost_exercised(tool: str, repo: str, funcs=('',), coverage=None) -> dict:
    """Код, который задача реально выполнила в инструменте: строки по файлам и функции.

    Покрытие (`coverage` — карта из `tool_cost_coverage`) важнее статики: файлы, закрытые
    им, берутся из него; остальное добирается статическим графом вызовов от `funcs`
    (пустое имя — вход CLI модуля). `source`: `coverage`, `static` или `mixed`.
    """
    starts = [f for f in (funcs or ('',)) if f]
    graph = _tool_cost_graph(tool, repo, starts)
    files, cov_used = {}, False
    for rel, lines in graph['files'].items():
        cov = (coverage or {}).get(rel)
        if cov:
            lines = set(lines) & set(cov)
            cov_used = cov_used or bool(lines)
        if lines:
            files[rel] = sorted(lines)
    for rel, lines in (coverage or {}).items():
        if rel not in files and lines and rel == tool.replace('.', '/') + '.py':
            files[rel] = sorted(lines)
            cov_used = True
    source = 'static' if not cov_used else ('coverage' if not graph['files'] else 'mixed')
    return {'tool': tool, 'source': source, 'files': files, 'funcs': sorted(graph['funcs'])}


def tool_cost_complexity(tool: str, repo: str, funcs=('',), coverage=None,
                         blame: bool = True) -> dict:
    """Сложность выполненной части инструмента: `points` и состав формулы.

    `points = строки + 2·ветвления + 8·интеграции + 2·ловушки` — веса константами
    `TOOL_COST_W_*` файла; логические строки — без пустых и чистых комментариев.
    """
    ex = tool_cost_exercised(tool, repo, funcs, coverage)
    loc = branches = pitfalls = 0
    integrations = set()
    for rel, lines in ex['files'].items():
        path = os.path.join(repo, rel)
        loc += _tool_cost_logical(path, lines)
        tree = _tool_cost_tree(path)
        if tree is not None:
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                        any(node.lineno <= ln <= node.end_lineno for ln in lines):
                    branches += _tool_cost_branches(node)
            integrations |= _tool_cost_integrations(tree)
        if blame:
            pitfalls += _tool_cost_pitfalls(repo, rel, lines)
    points = (TOOL_COST_W_LINE * loc + TOOL_COST_W_BRANCH * branches
              + TOOL_COST_W_INTEGRATION * len(integrations) + TOOL_COST_W_PITFALL * pitfalls)
    return {'tool': tool, 'source': ex['source'], 'lines': loc, 'branches': branches,
            'integrations': sorted(integrations), 'pitfalls': pitfalls, 'points': points,
            'files': {r: len(l) for r, l in ex['files'].items()}, 'funcs': ex['funcs']}


def tool_cost_coverage(dirs) -> dict:
    """Карта покрытия «файл репозитория → выполненные строки» из `.coverage*` и json-экспорта.

    Форматы: экспорт `coverage json` (`files` → `executed_lines`) и sqlite `.coverage`
    от `COVERAGE_PROCESS_START` (таблица `context`, колонка `line_bits`: префикс `CTR_` —
    zlib-сжатый текст интервалов). Пути покрытий сопоставляются репозиторию хвостом
    `папка/модуль.py`.
    """
    out = {}
    for root in [str(d) for d in (dirs or []) if d and os.path.isdir(d)]:
        for path in _tool_cost_coverage_files(root):
            for rel, lines in _tool_cost_coverage_read(path).items():
                out.setdefault(rel, set()).update(lines)
    return {k: sorted(v) for k, v in out.items()}


def tool_cost_fit(rows: list) -> dict:
    """Коэффициент k (минут на пункт) наименьшими квадратами через ноль: `k = Σ c·m / Σ c²`.

    Ищут словами: откалибровать коэффициент; фит по замерам; минут на пункт сложности.

    Args:
        rows: `[{'tool', 'complexity', 'minutes'}, …]` — прогоны шаг-в-шаг без инструментов.

    Returns:
        `{'k', 'rms', 'n', 'rows'}`; в `rows` у каждой строки — поле `residual`; при
        пустом входе или нулевых сложностях `k = 0`.
    """
    rows = [dict(r) for r in rows]
    num = sum(float(r['complexity']) * float(r['minutes']) for r in rows)
    den = sum(float(r['complexity']) ** 2 for r in rows)
    k = num / den if den else 0.0
    for r in rows:
        r['residual'] = round(float(r['minutes']) - k * float(r['complexity']), 2)
    rms = (sum(r['residual'] ** 2 for r in rows) / len(rows)) ** 0.5 if rows else 0.0
    return {'k': round(k, 4), 'rms': round(rms, 2), 'n': len(rows), 'rows': rows}


def tool_cost_load_calibration(path: str) -> dict:
    """Калибровка из файла: готовые строки фитятся на месте, готовый `k` берется как есть."""
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict) and data.get('k'):
        return {'k': float(data['k']), 'rms': float(data.get('rms') or 0.0), 'n': 0, 'rows': []}
    rows = data.get('rows', []) if isinstance(data, dict) else data
    return tool_cost_fit(rows) if isinstance(rows, list) else {}


def tool_cost_run_report(paths, repo: str = '', calibration: dict | None = None,
                         coverage_dirs=None, blame: bool = True) -> dict:
    """Отчет по запускам: замер, время на шаги инструментов, цена создания, путь без них.

    «Без инструментов» = замер − время шагов инструментов + Σ минуты создания; по каждому
    инструменту — сложность выполненной части и (при калибровке с `k`) оценка создания.
    Покрытие по умолчанию ищется в рабочей папке запуска (его `cwd` из транскрипта) и
    рядом с файлом транскрипта.
    """
    calibration = calibration or {}
    k = float(calibration.get('k') or 0.0)
    report = {'repo': repo, 'calibrated': bool(k), 'k': k, 'rms': calibration.get('rms', 0.0),
              'runs': [], 'tools': {}}
    cache = {}
    for run in tool_cost_parse(paths, repo):
        cov = tool_cost_coverage(coverage_dirs if coverage_dirs is not None
                                 else [run['cwd'], os.path.dirname(run['file'])])
        tools = {}
        for step in run['steps']:
            share = step['seconds'] / max(1, len(step['calls']))
            for tool, funcs in step['calls']:
                slot = tools.setdefault(tool, {'calls': 0, 'seconds': 0.0, 'funcs': set()})
                slot['calls'] += 1
                slot['seconds'] += share
                slot['funcs'] |= {f or '' for f in funcs}
        rows = []
        for tool, slot in sorted(tools.items()):
            key = (tool, frozenset(slot['funcs']))
            if key not in cache:
                cache[key] = tool_cost_complexity(tool, repo, sorted(slot['funcs']), cov, blame)
            cx = cache[key]
            rows.append({'tool': tool, 'calls': slot['calls'],
                         'seconds': round(slot['seconds'], 1), 'source': cx['source'],
                         'points': cx['points'], 'lines': cx['lines'],
                         'branches': cx['branches'], 'integrations': cx['integrations'],
                         'pitfalls': cx['pitfalls'], 'creation_min': round(k * cx['points'], 1)})
        tool_seconds = sum(s['seconds'] for s in run['steps'] if s['calls'])
        creation_min = sum(r['creation_min'] for r in rows)
        run.update({'measured_s': run['measured_s'], 'tool_seconds': round(tool_seconds, 1),
                    'creation_min': round(creation_min, 1),
                    'without_tools_s': round(run['measured_s'] - tool_seconds
                                             + creation_min * 60, 1),
                    'tools': rows})
        del run['steps']
        for row in rows:
            agg = report['tools'].setdefault(
                row['tool'], dict(row, calls=0, seconds=0.0, creation_min=0.0))
            agg['calls'] += row['calls']
            agg['seconds'] = round(agg['seconds'] + row['seconds'], 1)
            agg['creation_min'] = round(agg['creation_min'] + row['creation_min'], 1)
        report['runs'].append(run)
    return report


def tool_cost_text(report: dict) -> str:
    """Человеческий отчет: по запуску — заголовок и таблица инструментов, сверху — сводка."""
    out = [f'репозиторий: {report["repo"]}' if report.get('repo') else 'репозиторий: —',
           f'коэффициент: {report["k"]} мин/пункт' if report['calibrated']
           else 'коэффициент не откалиброван']
    for run in report['runs']:
        out.append('')
        out.append(f'=== {os.path.basename(run["file"])}: замер {run["measured_s"]} с, '
                   f'шаги инструментов {run["tool_seconds"]} с'
                   + (f', создание ≈ {run["creation_min"]} мин, '
                      f'без инструментов ≈ {run["without_tools_s"]} с'
                      if report['calibrated'] else ''))
        out.append(f'{"инструмент":<32}{"выз.":>5}{"шаг,с":>8}{"пункты":>8}'
                   f'{"строк":>7}{"ветвл":>6}{"ловуш":>6}  источник')
        for row in sorted(run['tools'], key=lambda r: -r['points']):
            out.append(f'{row["tool"]:<32}{row["calls"]:>5}{row["seconds"]:>8.1f}'
                       f'{row["points"]:>8}{row["lines"]:>7}{row["branches"]:>6}'
                       f'{row["pitfalls"]:>6}  {row["source"]}'
                       + (f' → {row["creation_min"]} мин' if report['calibrated'] else ''))
    if len(report['runs']) > 1:
        out.append('')
        out.append('=== сверху: все запуски, инструменты по сложности')
        for tool, agg in sorted(report['tools'].items(), key=lambda kv: -kv[1]['points'])[:15]:
            out.append(f'  {tool:<32}{agg["points"]:>7} пунктов  {agg["calls"]} вызовов')
    return '\n'.join(out)


def main(argv=None) -> int:
    """CLI: отчет по транскриптам или фит коэффициента по файлу калибровки."""
    ap = argparse.ArgumentParser(prog='tool_cost', description=__doc__.splitlines()[0])
    ap.add_argument('paths', nargs='+', help='транскрипты .jsonl или папка с ними; '
                                            'для `fit` — calibration.json')
    ap.add_argument('--repo', default='', help='репозиторий инструментов; '
                                               'пусто — этот Clacoto')
    ap.add_argument('--calibration', default='', help='калибровка json: строки '
                                                      '(tool, complexity, minutes) или k')
    ap.add_argument('--coverage', nargs='*', default=None,
                    help='папки с .coverage*/coverage.json; пусто —cwd запуска и рядом')
    ap.add_argument('--no-blame', action='store_true', help='не считать ловушки по git blame')
    ap.add_argument('--json', action='store_true', help='машинный вывод')
    args = ap.parse_args(argv)
    if args.paths[0] == 'fit':
        cal = tool_cost_load_calibration(args.paths[1] if len(args.paths) > 1 else '')
        if not cal:
            print('нет файла калибровки или он пуст')
            return 2
        print(f'k = {cal["k"]} мин/пункт, rms = {cal["rms"]} мин, строк {cal["n"]}')
        for r in cal['rows']:
            print(f'  {r.get("tool", "?"):<32} {r["complexity"]:>7} пунктов '
                  f'{r["minutes"]:>7} мин  невязка {r["residual"]:+}')
        return 0
    repo = args.repo or str(Path(__file__).resolve().parents[1])
    report = tool_cost_run_report(args.paths, repo=repo,
                                  calibration=tool_cost_load_calibration(args.calibration),
                                  coverage_dirs=args.coverage, blame=not args.no_blame)
    print(json.dumps(report, ensure_ascii=False) if args.json else tool_cost_text(report))
    return 0


# --------------------------------------------------------------------------- приватное


def _tool_cost_expand(paths) -> list:
    """Транскрипты из аргументов: файлы как есть, папки — `*.jsonl` в алфавитном порядке."""
    out = []
    for p in paths or []:
        p = str(p)
        if os.path.isdir(p):
            out += sorted(str(x) for x in Path(p).glob('*.jsonl'))
        elif os.path.isfile(p):
            out.append(p)
    return out


def _tool_cost_content(d: dict) -> list:
    """Блоки сообщения строки транскрипта: списком, чем бы они ни были свернуты."""
    content = (d.get('message') or {}).get('content')
    return content if isinstance(content, list) else []


def _tool_cost_ts(value) -> float:
    """ISO-timestamp строки транскрипта в секунды; без него — 0."""
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return 0.0


def _tool_cost_file(repo: str, tool: str) -> str:
    """Файл инструмента в репозитории: `ns_.mod` → `repo/ns_/mod.py`; нет — пусто."""
    if not repo or not tool or '.' not in tool:
        return ''
    path = os.path.join(repo, *tool.split('.')) + '.py'
    return path if os.path.isfile(path) else ''


def _tool_cost_tree(path: str):
    """AST файла репозитория: кэш на процесс, битый файл — None."""
    cache = _tool_cost_tree.__dict__.setdefault('cache', {})
    if path not in cache:
        try:
            cache[path] = ast.parse(Path(path).read_text(encoding='utf-8'))
        except (OSError, SyntaxError):
            cache[path] = None
    return cache[path]


def _tool_cost_module(path: str) -> dict:
    """Разбор модуля для графа: defs (функции и классы), импорты, строки верха файла.

    Импорт внутри `try:` с обработкой `ImportError` — факультативный: граф в него не
    идет (там, где библиотека не стоит, код не исполнялся), но строки верха остаются —
    сам try исполняется при import.
    """
    tree = _tool_cost_tree(path)
    imports, defs, top = {}, {}, set()
    if tree is None:
        return {'imports': imports, 'defs': defs, 'top': []}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs[node.name] = node
            top.add(node.lineno)
            continue
        skip = _tool_cost_optional(node)
        for sub in ast.walk(node):
            if isinstance(sub, ast.ImportFrom):
                for a in sub.names:
                    if id(sub) not in skip:
                        imports[a.asname or a.name] = (sub.module or '', a.name)
            elif isinstance(sub, ast.Import):
                for a in sub.names:
                    if id(sub) not in skip:
                        imports[a.asname or a.name.split('.')[0]] = (a.name, '')
            if hasattr(sub, 'lineno'):
                top.update(range(sub.lineno, getattr(sub, 'end_lineno', sub.lineno) + 1))
    return {'imports': imports, 'defs': defs, 'top': sorted(top)}


def _tool_cost_optional(node) -> set:
    """Идентичеры import-узлов под `try:` с обработкой ImportError — факультативные."""
    out = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Try) and any(
                h.type is not None and 'ImportError' in ast.dump(h.type) for h in sub.handlers):
            for inner in ast.walk(sub):
                if isinstance(inner, (ast.Import, ast.ImportFrom)):
                    out.add(id(inner))
    return out


def _tool_cost_def_lines(node) -> set:
    """Строки определения: у функции — все тело, у класса — шапка и поля, не методы."""
    if not isinstance(node, ast.ClassDef):
        return set(range(node.lineno, getattr(node, 'end_lineno', node.lineno) + 1))
    out = {node.lineno}
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        out.update(range(item.lineno, getattr(item, 'end_lineno', item.lineno) + 1))
    return out


def _tool_cost_graph(tool: str, repo: str, funcs: list) -> dict:
    """Статический транзитивный граф вызовов внутри репозитория от входов инструмента.

    Вход — названная функция, а при пустом списке — CLI-вход модуля (`main`), а если и
    его нет — все публичные функции модуля. Строки верха каждого затронутого файла
    считаются выполненными: import исполняет модуль. Чужие модули в граф не идут.
    """
    files, funcs_seen, queue = {}, set(), []
    entry_file = _tool_cost_file(repo, tool)
    if not entry_file:
        return {'files': files, 'funcs': funcs_seen}
    mod = _tool_cost_module(entry_file)
    stem = tool.rsplit('.', 1)[-1]
    starts = [f for f in funcs if f in mod['defs']] \
        or [f for f in TOOL_COST_MAINS if f in mod['defs']] \
        or [n for n in mod['defs'] if n == stem or n.startswith(stem + '_')]
    rel0 = os.path.relpath(entry_file, repo).replace(os.sep, '/')
    files.setdefault(rel0, set()).update(mod['top'])
    queue.append((rel0, entry_file, set(starts)))
    while queue and len(funcs_seen) < TOOL_COST_MAX_FUNCS and len(files) <= TOOL_COST_MAX_FILES:
        rel, path, wanted = queue.pop()
        m = _tool_cost_module(path)
        for name in sorted(wanted):
            node = m['defs'].get(name)
            if node is None or f'{rel}:{name}' in funcs_seen:
                continue
            funcs_seen.add(f'{rel}:{name}')
            files.setdefault(rel, set()).update(_tool_cost_def_lines(node))
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                target = _tool_cost_resolve(call, m)
                if not target:
                    continue
                t_mod, t_name = target
                if not t_mod:
                    queue.append((rel, path, {t_name}))
                    continue
                t_path = _tool_cost_file(repo, t_mod)
                t_func = t_name
                if not t_path and t_name and _tool_cost_file(repo, f'{t_mod}.{t_name}'):
                    # `from pkg import obj`, obj — модуль или функция пакета.
                    t_path, t_func = _tool_cost_file(repo, f'{t_mod}.{t_name}'), ''
                if not t_path:
                    continue
                t_rel = os.path.relpath(t_path, repo).replace(os.sep, '/')
                files.setdefault(t_rel, set()).update(_tool_cost_module(t_path)['top'])
                if t_func:
                    queue.append((t_rel, t_path, {t_func}))
    return {'files': files, 'funcs': funcs_seen}


def _tool_cost_resolve(call: ast.Call, mod: dict):
    """Куда указывает вызов: (`модуль`, `функция`) — локальная defs или импорт; нет — None."""
    fn = call.func
    if isinstance(fn, ast.Name):
        if fn.id in mod['defs']:
            return ('', fn.id)
        return mod['imports'].get(fn.id)
    if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
        base = mod['imports'].get(fn.value.id)
        if base and not base[1]:
            return (base[0], fn.attr)  # `import ns_.mod` → `ns_.mod.func()`
        if base and base[1]:
            return (f'{base[0]}.{base[1]}', fn.attr)  # `from pkg import obj` → `obj.func()`
        return None
    return None


def _tool_cost_logical(path: str, lines) -> int:
    """Логические строки из набора физических: без пустых и чисто комментных."""
    try:
        text = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return 0
    return sum(1 for ln in set(lines) if 0 < ln <= len(text)
               and text[ln - 1].strip() and not text[ln - 1].lstrip().startswith('#'))


def _tool_cost_branches(node) -> int:
    """Цикломатика определения: 1 + решения; `and`/`or` — по (членов − 1)."""
    n = 1
    decision_types = tuple(t for t in (getattr(ast, name, None) for name in
                                       ('If', 'IfExp', 'For', 'AsyncFor', 'While',
                                        'ExceptHandler', 'comprehension', 'match')) if t)
    for sub in ast.walk(node):
        if isinstance(sub, decision_types):
            n += 1
        elif isinstance(sub, ast.BoolOp):
            n += len(sub.values) - 1
    return n


def _tool_cost_integrations(tree) -> set:
    """Внешние миры модуля: по корням импортов и по строковой константе команды git."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.add(TOOL_COST_INTEGRATIONS.get(node.module.split('.')[0], ''))
        elif isinstance(node, ast.Import):
            for a in node.names:
                out.add(TOOL_COST_INTEGRATIONS.get(a.name.split('.')[0], ''))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value == 'git' or node.value.startswith('git '):
                out.add('git')
    return {x for x in out if x}


def _tool_cost_pitfalls(repo: str, rel: str, lines) -> int:
    """Выполненные строки, чей последний коммит — исправление: знание, купленное ошибкой."""
    blame = _tool_cost_blame(repo, rel)
    if not blame:
        return 0
    subjects = _tool_cost_subjects(repo)
    resolved = {}

    def subject(sha: str) -> str:
        if sha not in resolved:
            # поле sha в blame строго 40 колонок: у границы истории занят «^»,
            # и хвост отрезан — несуществующий ключ добирается префиксом.
            resolved[sha] = '' if sha == '0' * 40 else (
                subjects.get(sha) or next(
                    (s for k, s in subjects.items() if k.startswith(sha)), ''))
        return resolved[sha]

    return sum(1 for ln in set(lines) if ln in blame
               and TOOL_COST_FIX_RE.search(subject(blame[ln])))


def _tool_cost_blame(repo: str, rel: str) -> dict:
    """Строка → sha последнего коммита строки; нечитаемый/неотслеживаемый файл — пусто."""
    cache = _tool_cost_blame.__dict__.setdefault('cache', {})
    if (repo, rel) not in cache:
        rows = {}
        try:
            proc = subprocess.run(['git', '-C', repo, 'blame', '-l', '-w', '--', rel],
                                  capture_output=True, text=True, timeout=60)
            for i, line in enumerate(proc.stdout.splitlines(), start=1):
                sha = line.lstrip('^').split(' ', 1)[0]  # «^» — коммит-граница истории.
                if re.fullmatch(r'[0-9a-f]{7,40}', sha):
                    rows[i] = sha
        except (OSError, subprocess.TimeoutExpired):
            pass
        cache[repo, rel] = rows
    return cache[repo, rel]


def _tool_cost_subjects(repo: str) -> dict:
    """sha → тема коммита по всей истории репозитория — один `git log` на отчет."""
    cache = _tool_cost_subjects.__dict__.setdefault('cache', {})
    if repo not in cache:
        rows = {}
        try:
            proc = subprocess.run(['git', '-C', repo, 'log', '--pretty=%H\t%s'],
                                  capture_output=True, text=True, timeout=60)
            for line in proc.stdout.splitlines():
                sha, _, subj = line.partition('\t')
                rows[sha] = subj
        except (OSError, subprocess.TimeoutExpired):
            pass
        cache[repo] = rows
    return cache[repo]


def _tool_cost_coverage_files(root: str) -> list:
    """Файлы покрытия под папкой запуска: `.coverage*` и `*coverage.json`, без чужих деревьев."""
    found, walk = set(), [root]
    while walk:
        cur = walk.pop()
        try:
            entries = list(os.scandir(cur))
        except OSError:
            continue
        for e in entries:
            if e.is_dir(follow_symlinks=False):
                if e.name not in ('.git', 'node_modules', '.venv', 'venv', '__pycache__',
                                  'clacoto', 'site-packages'):
                    walk.append(e.path)
            elif e.name == '.coverage' or e.name.startswith('.coverage.') \
                    or (e.name.endswith('.json') and 'coverage' in e.name):
                found.add(e.path)
    return sorted(found)


def _tool_cost_coverage_read(path: str) -> dict:
    """Выполненные строки одного файла покрытия: json-экспорт или sqlite `.coverage`."""
    try:
        with open(path, 'rb') as fh:
            blob = fh.read()
    except OSError:
        return {}
    raw = {}
    if blob[:16] == b'SQLite format 3\x00':
        import sqlite3
        try:
            con = sqlite3.connect(f'file:{path}?mode=ro&immutable=1', uri=True)
            names = {row[0]: row[1] for row in con.execute('SELECT id, path FROM file')}
            for file_id, bits in con.execute('SELECT file_id, line_bits FROM context'):
                if file_id in names and bits is not None:
                    raw.setdefault(names[file_id], set()).update(_tool_cost_ranges(bits))
            con.close()
        except sqlite3.Error:
            return {}
    else:
        try:
            data = json.loads(blob.decode('utf-8', 'replace'))
        except ValueError:
            return {}
        chunks = data.get('data', [data]) if isinstance(data, dict) else []
        for chunk in chunks:
            files = (chunk.get('files') or (data.get('files') if isinstance(data, dict) else {}))
            for fname, info in (files or {}).items():
                raw.setdefault(fname, set()).update(info.get('executed_lines') or [])
    out = {}
    for fname, lines in raw.items():
        rel = _tool_cost_cov_rel(fname)
        if rel:
            out.setdefault(rel, set()).update(lines)
    return out


def _tool_cost_cov_rel(fname: str) -> str:
    """Путь покрытия → относительный путь в репозитории: хвост `папка/модуль.py`."""
    parts = str(fname).replace(os.sep, '/').rstrip('/').split('/')
    for i in range(len(parts) - 1, 0, -1):
        if parts[i].endswith('.py') and re.fullmatch(r'[A-Za-z0-9_]+', parts[i - 1] or ''):
            return '/'.join(parts[i - 1:i + 1])
    return ''


def _tool_cost_ranges(bits) -> list:
    """Колонка `line_bits` sqlite-покрытия: `CTR_` + zlib текст `1,3-7,…` либо просто текст."""
    if isinstance(bits, memoryview):
        bits = bits.tobytes()
    text = ''
    if isinstance(bits, bytes):
        if bits.startswith(b'CTR_'):
            try:
                text = zlib.decompress(bits[4:]).decode('ascii')
            except zlib.error:
                return []
        else:
            text = bits.decode('ascii', 'ignore')
    elif isinstance(bits, str):
        text = bits
    out = []
    for piece in text.replace('\n', ',').split(','):
        piece = piece.strip()
        if not piece:
            continue
        if '-' in piece:
            a, _, b = piece.partition('-')
            try:
                out += range(int(a), int(b) + 1)
            except ValueError:
                pass
        elif piece.isdigit():
            out.append(int(piece))
    return out


if __name__ == '__main__':
    sys.exit(main())
