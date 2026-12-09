"""Вся картинка по инструментам проекта за N дней — одним нажатием: CLI и хук-команда.

Собирает в один словарь, что запускали, как закончились поиски, какие рецепты показывали
и сохраняли, что не находилось — из трёх журналов (`~/.cache/tool_usage/usage.jsonl`,
журнал рецептов `tool_find_journal`, реестр промахов `tool_missing`) и описи `tool_catalog`.
Отчёт печатается в терминал (markdown), в файл HTML (свой CSS, без внешних библиотек)
или в PDF (печать Chrome из `pdf_.pdf_`). Та же картинка доступна из Claude Code хук-
командой `/tool-stats` без единого токена модели — см. `claude_/hook/claude_hook_tool_stats`.

⚠ Привязка события к проекту идёт по `cwd` (явное поле события или карта сессия→папка из
журнала рецептов и слагов транскриптов), а не по метке `project`: у событий поиска метка
бывает именем модуля (`tool_find_steps`), а не проекта. Старые записи без `cwd` причисляются
только по метке или сессии — это documented ограничение, см. `docs/tool_report.md`.
"""
import argparse
import html as _html
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime

from claude_.hook.claude_hook_recipe_show import claude_hook_recipe_show_step_parts
from claude_.session.claude_session_transcript import claude_session_transcript_cwd
from project_.project_ import PROJECT_AI_DIR
from tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog
from tool_.tool_find_journal import tool_find_journal_load
from tool_.tool_missing import tool_missing_load
from tool_.tool_usage import tool_usage_load, tool_usage_stats

# Сколько дней по умолчанию и строк в таблицах отчёта.
TOOL_STATS_DEFAULT_DAYS = 7
TOOL_STATS_TOP = 25

# Куда хук кладёт файлы отчётов (`--html`/`--pdf` в команде `/tool-stats`).
TOOL_STATS_REPORTS_DIR = f'{PROJECT_AI_DIR}/report'  # относительно корня проекта; видимый каталог
TOOL_STATS_REPORTS_ENV = 'TOOL_STATS_REPORTS_DIR'  # переопределение из окружения или .env.local проекта


def tool_stats_collect(days: int = TOOL_STATS_DEFAULT_DAYS, project: str = '', root: str = '',
                       now: float = 0.0, usage_path: str = '', recipes_path: str = '',
                       missing_path: str = '', catalog: list | None = None) -> dict:
    """
    Свести журналы и опись в одну статистику проекта: итог, инструменты, слабые поиски,
    рецепты, промахи, разбивка по дням.

    Args:
        days: окно в днях от `now`; 0 — весь журнал.
        project: имя проекта или путь: путь (есть `/` или каталог существует) задаёт корень,
            имя переопределяет только метку журнала. Пусто — имя берётся из корня.
        root: корень проекта; пусто — git-вершина текущей папки (для worktree — главная
            папка проекта), ещё пусто — сама текущая папка.
        now: «сейчас» в секундах; 0 — `time.time()` (тесты подставляют своё).
        usage_path, recipes_path, missing_path: файлы журналов для тестов; пусто — умолчания
            из окружения.
        catalog: готовая опись `tool_catalog`; пусто — строится сама.

    Returns:
        dict: `{'days', 'project', 'root', 'since', 'generated', 'totals', 'tools', 'weak',
        'recipes', 'misses', 'daily'}` — см. `tool_stats_report` (читает эти же ключи).
    """
    now = float(now or time.time())
    root = _tool_stats_root(root, project) or os.getcwd()
    short = project if project and _tool_stats_is_name(project) else os.path.basename(root)
    events = [e for e in tool_usage_load(usage_path, days=int(days))
              if _tool_stats_in_scope(e, root, short, _tool_stats_session_cwds(e, recipes_path))]
    recipes = [r for r in tool_find_journal_load(recipes_path, since=now - days * 86400 if days else 0.0)
               if _tool_stats_is_dir(r.get('cwd', ''), root)
               or str(r.get('cwd', '')).rstrip(os.sep).rsplit(os.sep, 1)[-1] == short]
    stats = tool_usage_stats(events)
    catalog = tool_catalog(TOOL_CATALOG_ROOT) if catalog is None else catalog
    funcs = _tool_stats_funcs(catalog)
    runs = [name for name, _n in stats['runs']]
    run_names = set(runs)
    miss_rows = [r for r in tool_missing_load(days=int(days), path=missing_path)
                 if _tool_stats_is_dir(r.get('cwd', ''), root) or r.get('project') == short]
    used = sum(1 for f in funcs if any(n == f or n.startswith(f + '.') or f.startswith(n + '.')
                                       for n in run_names))
    return {
        'days': int(days), 'project': short, 'root': root,
        'since': now - days * 86400 if days else 0.0, 'generated': now,
        'totals': {
            'catalog': len(funcs), 'catalog_used': used,
            'catalog_used_pct': round(100 * used / len(funcs), 1) if funcs else 0.0,
            'searches': stats['finds']['total'], 'searches_zero': stats['finds']['zero'],
            'searches_weak': stats['finds']['weak'], 'searches_followed': stats['finds']['followed'],
            'followed_pct': round(100 * stats['finds']['followed'] / stats['finds']['total'], 1)
            if stats['finds']['total'] else 0.0,
            'runs': sum(c for _n, c in stats['runs']),
            'sessions': len({e.get('session') for e in events if e.get('session')}),
            'recipes_shown': len(recipes),
            'recipes_run': sum(1 for e in events if e.get('kind') == 'recipe'),
            'miss_events': len(miss_rows), 'miss_groups': len(_tool_stats_miss_groups(miss_rows)),
        },
        'tools': _tool_stats_tools(stats, _tool_stats_last_runs(events), limit=TOOL_STATS_TOP),
        'weak': _tool_stats_weak(events, recipes),
        'recipes': _tool_stats_recipes(recipes, events),
        'misses': _tool_stats_miss_groups(miss_rows),
        'daily': _tool_stats_daily(events, miss_rows, now, int(days)),
    }


def tool_stats_report(data: dict) -> str:
    """
    Отчёт статистики словами и таблицами для терминала: итог, инструменты, слабые поиски,
    рецепты, промахи, разбивка по дням — markdown.

    Args:
        data: словарь `tool_stats_collect`.

    Returns:
        str: готовый к печати текст; пустые секции опускаются (кроме итога и таблиц-заголовков).
    """
    t = data['totals']
    lines = [f"# Инструменты — {data['project']} — за {data['days']} дн.",
             f"Корень: `{data['root']}`", '',
             '## Статистика',
             f"- Опись: {t['catalog']} функций, запущено {t['catalog_used']} ({t['catalog_used_pct']}%)",
             f"- Поисков: {t['searches']}; пустых {t['searches_zero']}, слабых {t['searches_weak']}, "
             f"закончились запуском {t['searches_followed']} ({t['followed_pct']}%)",
             f"- Запусков: {t['runs']}; сессий: {t['sessions']}",
             f"- Рецептов показано: {t['recipes_shown']}; запусков рецептов: {t['recipes_run']}",
             f"- Не найдено: {t['miss_events']} событий, {t['miss_groups']} разных запросов", '']
    if data['tools']:
        lines += ['## Инструменты (топ по запускам)', '| Инструмент | Запусков | Показан в поиске '
                  '| Показан, но не запущен | Последний запуск |', '|---|---|---|---|---|']
        lines += [f"| {r['name']} | {r['runs']} | {r['shown']} | "
                  f"{'да' if r['shown_not_run'] else '—'} | {r['last']} |" for r in data['tools']]
        lines.append('')
    if data['weak']:
        lines += ['## Слабые и пустые поиски', '| Раз | Запрос | Что лексика предлагала |', '|---|---|---|']
        lines += [f"| {r['count']} | «{r['query']}» | {r['offered'] or '—'} |" for r in data['weak']]
        lines.append('')
    if data['recipes']:
        lines += ['## Рецепты', '| Запрос | Показан | Сохранён | Запущен | Последний | Зачем | Цепочка инструментов |',
                  '|---|---|---|---|---|---|---|']
        lines += [f"| {r['query']} | {r['shown']} | {r['saved']} | {r['runs']} | {r['last']} "
                  f"| {r['why'] or '—'} | {_tool_stats_chain_plain(r['chain'])} |" for r in data['recipes']]
        lines.append('')
    if data['misses']:
        lines += ['## Не найдено / затребовано', '| Раз | Проект | Запрос | Сессий | Последний '
                  '| Контекст |', '|---|---|---|---|---|---|']
        lines += [f"| {r['count']} | {r['project']} | «{r['step']}» | {r['sessions']} | {r['last']} "
                  f"| {r['context'][:60]} |" for r in data['misses']]
        lines.append('')
    if data['daily']:
        lines += ['## По дням', '| Дата | Поисков | Запусков | Промахов |', '|---|---|---|---|']
        lines += [f"| {r['date']} | {r['searches']} | {r['runs']} | {r['misses']} |" for r in data['daily']]
    return '\n'.join(lines)


def tool_stats_html(data: dict) -> str:
    """
    Тот же отчёт как самодостаточная HTML-страница по макету `project_/report/tool_report.html`:
    вёрстка (CSS, шапка, плитки, карточки, печать) живёт в макете, здесь — только начинка.
    Читается на светлом и на тёмном фоне, печатается в PDF тем же файлом.

    Args:
        data: словарь `tool_stats_collect`.

    Returns:
        str: полный документ `<!doctype html>…` — открыть файлом или напечатать в PDF.
    """
    e = _html.escape
    t = data['totals']

    def table(head, rows):
        if not rows:
            return ''
        cells = ''.join(f'<th>{e(str(c))}</th>' for c in head)
        body = ''.join('<tr>' + ''.join(f'<td>{e(str(c))}</td>' for c in row) + '</tr>' for row in rows)
        return f'<table><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table>'

    bars_max = max((d['searches'] + d['runs'] + d['misses'] for d in data['daily']), default=1) or 1
    bars = ''.join(
        f'<div class="row"><span class="day">{e(d["date"])}</span>'
        f'<span class="bar"><span class="fill" style="width:'
        f'{round(100 * (d["searches"] + d["runs"] + d["misses"]) / bars_max)}%"></span></span>'
        f'<span class="num">{d["searches"]}+{d["runs"]}+{d["misses"]}</span></div>'
        for d in data['daily'])
    kpis = ''.join(f'<div class="kpi"><b>{e(str(value))}</b><span>{e(label)}</span></div>'
                   for value, label in (
                       (t['catalog'], 'инструментов в описи'),
                       (f'{t["catalog_used"]} ({t["catalog_used_pct"]}%)', 'использовано'),
                       (t['searches'], 'поисков'),
                       (t['runs'], 'запусков'),
                       (t['recipes_shown'], 'рецептов показано'),
                       (t['miss_events'], 'не найдено')))
    sections = [
        ('Статистика', f'<ul>'
         f'<li>Опись: {t["catalog"]} функций, запущено {t["catalog_used"]} ({t["catalog_used_pct"]}%)</li>'
         f'<li>Поисков: {t["searches"]}; пустых {t["searches_zero"]}, слабых {t["searches_weak"]}, '
         f'закончились запуском {t["searches_followed"]} ({t["followed_pct"]}%)</li>'
         f'<li>Запусков: {t["runs"]}; сессий: {t["sessions"]}</li>'
         f'<li>Рецептов показано: {t["recipes_shown"]}; запусков рецептов: {t["recipes_run"]}</li>'
         f'<li>Не найдено: {t["miss_events"]} событий, {t["miss_groups"]} разных запросов</li></ul>'),
        ('Инструменты', table(['Инструмент', 'Запусков', 'Показан в поиске', 'Показан, но не запущен',
                               'Последний запуск'],
                              [(r['name'], r['runs'], r['shown'], 'да' if r['shown_not_run'] else '—',
                                r['last']) for r in data['tools']])),
        ('Слабые и пустые поиски', table(['Раз', 'Запрос', 'Что лексика предлагала'],
                                         [(r['count'], f'«{r["query"]}»', r['offered'] or '—')
                                          for r in data['weak']])),
        ('Рецепты', _tool_stats_recipes_table(data['recipes'])),
        ('Не найдено / затребовано', table(['Раз', 'Проект', 'Запрос', 'Сессий', 'Последний', 'Контекст'],
                                           [(r['count'], r['project'], f'«{r["step"]}»', r['sessions'],
                                             r['last'], r['context'][:60]) for r in data['misses']])),
        ('По дням', bars),
    ]
    days_rows = data.get('daily') or []
    period = ''
    if days_rows:  # период окна датами: первый и последний день разбивки по дням
        fmt = lambda s: datetime.strptime(s, '%Y-%m-%d').strftime('%d.%m.%Y')
        period = f'{fmt(days_rows[0]["date"])} – {fmt(days_rows[-1]["date"])}'
    cards, menu = [], []
    for i, (name, inner) in enumerate(s for s in sections if s[1]):
        sid = f'sec-{i}'  # якорь раздела: меню слева ведёт на карточку
        cards.append(f'<section class="card" id="{sid}"><h2>{e(name)}</h2>{inner}</section>')
        menu.append(f'<a href="#{sid}">{e(name)}</a>')
    cards, menu = ''.join(cards), ''.join(menu)
    # Вёрстка живёт только в макете: здесь собираются строки, плитки и карточки-начинка.
    layout = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          'project_', 'report', 'tool_report.html')
    with open(layout, encoding='utf-8') as fh:
        page = fh.read()
    for token, value in (
            ('PROJECT', e(data['project'])), ('DAYS', str(data['days'])),
            ('ROOT', e(data['root'])), ('GENERATED', datetime.now().strftime('%d.%m.%Y %H:%M')),
            ('KPI_TILES', kpis), ('CARDS', cards), ('MENU', menu), ('PERIOD', period),
            ('FOOTER', 'Источники: журнал поисков и запусков, журнал показов рецептов, '
                       'реестр промахов. «Не найдено» — ответ реранкера «нет подходящего»; '
                       'контекст — последнее сообщение человека сессии.')):
        page = page.replace('{{' + token + '}}', value)
    return page


def tool_stats_reports_dir() -> str:
    """
    Куда класть файлы отчётов: `TOOL_STATS_REPORTS_DIR` из окружения, затем из `.env.local`
    и `.env` корня проекта (так переменную задаёт развёртывание проекта); без переменной —
    `project_ai/report/` внутри корня текущего проекта. Относительное значение считается
    от корня проекта, `~` раскрывается.

    Returns:
        str: раскрытый путь к каталогу отчётов; каталог может ещё не существовать.

    ⚠ Каталог обязан быть видимым: snap-браузеры (Firefox) не открывают файлы из скрытых
    `~/.cache` — «Access to the file was denied». Значение из `.env` берётся как есть,
    кавычки по краям снимаются.
    """
    value = os.environ.get(TOOL_STATS_REPORTS_ENV, '')
    root = _tool_stats_root()
    if not value:
        for name in ('.env.local', '.env'):
            try:
                with open(os.path.join(root, name), encoding='utf-8') as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith(TOOL_STATS_REPORTS_ENV + '='):
                            value = line.split('=', 1)[1].strip().strip('"\'')
                            break
            except OSError:
                continue
            if value:
                break
    value = os.path.expanduser(value or TOOL_STATS_REPORTS_DIR)
    return value if os.path.isabs(value) else os.path.join(root, value)


def _tool_stats_root(root: str = '', project: str = '') -> str:
    """Корень проекта: явный, или git-вершина текущей папки; worktree поднимает до главной папки."""
    if root:
        return os.path.realpath(os.path.expanduser(root))
    if project and (os.sep in project or os.path.isdir(os.path.expanduser(project))):
        return os.path.realpath(os.path.expanduser(project))
    cwd = os.getcwd()
    try:
        top = subprocess.run(['git', '-C', cwd, 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        if top and os.path.isdir(top):
            cwd = top
    except (OSError, subprocess.SubprocessError):
        pass
    parts = cwd.split(os.sep)  # worktree: …/<проект>/.claude/worktrees/<имя> → …/<проект>
    if '.claude' in parts and 'worktrees' in parts:
        cut = max(i for i, p in enumerate(parts) if p == '.claude')
        cwd = os.sep.join(parts[:cut]) or os.sep
    return os.path.realpath(cwd)


def _tool_stats_is_name(value) -> bool:
    """Строка ли это-короткое имя проекта (не путь): метка журнала переопределяется только именем."""
    text = str(value or '')
    return bool(text) and os.sep not in text and not text.startswith('~') and not os.path.isdir(text)


def _tool_stats_is_dir(cwd, root: str) -> bool:
    """Лежит ли папка события в корне проекта (сам корень тоже считается)."""
    cwd = str(cwd or '')
    return bool(cwd) and (cwd == root or cwd.startswith(root.rstrip(os.sep) + os.sep))


def _tool_stats_session_cwds(event, recipes_path: str = '') -> dict:
    """
    Карта сессия→рабочая папка: журнал рецептов (continuous-сессии DSH пишут туда свою папку),
    для оставшихся — слаг транскрипта Claude Code. Карта на всё окно строится один раз.

    Args:
        event: одно событие журнала — по его `session` докартовываются пропуски карты.
        recipes_path: файл журнала рецептов; пусто — умолчание из окружения.

    Returns:
        dict: `{session: cwd}`; сессий без папки в карте нет.
    """
    global _tool_stats_session_cache
    key = recipes_path
    if key not in _tool_stats_session_cache:
        cwds = {}
        for rec in tool_find_journal_load(recipes_path):
            session, cwd = str(rec.get('session') or ''), str(rec.get('cwd') or '')
            if session and cwd:
                cwds.setdefault(session, cwd)
        _tool_stats_session_cache[key] = cwds
    cwds = _tool_stats_session_cache[key]
    session = str(event.get('session') or '')
    if session and session not in cwds:
        try:
            cwds[session] = claude_session_transcript_cwd(session)
        except Exception:  # сбой слагов не должен ронять статистику: сессия просто без папки
            cwds[session] = ''
    return cwds


_tool_stats_session_cache: dict = {}  # {recipes_path: {session: cwd}} — между вызовами collect


def _tool_stats_in_scope(event: dict, root: str, short: str, cwds: dict) -> bool:
    """Принадлежит ли событие проекту: метка запуска, `cwd` события или карта сессии.

    У запуска метка журнала — владелец `cwd` в момент запуска, ей верим первой: исторические
    записи запусков `cwd` не несут вовсе. У поиска метка ненадёжна (имя под-пакета), там
    сначала `cwd`, потом карта сессии, и только потом метка.
    """
    if str(event.get('kind') or '') == 'run' and str(event.get('project') or '') == short:
        return True
    cwd = str(event.get('cwd') or '') or cwds.get(str(event.get('session') or ''), '')
    if cwd:
        if _tool_stats_is_dir(cwd, root):
            return True
        return str(cwd).rstrip(os.sep).rsplit(os.sep, 1)[-1] == short
    return str(event.get('project') or '') == short


def _tool_stats_funcs(catalog: list) -> list:
    """Ключи описи на уровне функций (`путь.имя`) публичных функций с описанием; дублей нет."""
    keys = set()
    for row in catalog or []:
        where, name = str(row.get('where') or ''), str(row.get('name') or '')
        if (row.get('kind') == 'func' and row.get('summary') and name
                and not name.startswith(('test_', '_')) and name != 'main'
                and not where.endswith('_test.py')):
            keys.add((where[:-3].replace('/', '.') + '.' + name) if where else name)
    return sorted(keys)


def _tool_stats_tools(stats: dict, last_at: dict, limit: int = TOOL_STATS_TOP) -> list:
    """Строки таблицы инструментов: запуски, показы, «показан, но не запущен», последний запуск."""
    shown = stats.get('shown') or {}
    run_names = [name for name, _n in stats['runs']]
    rows = []
    for name, runs_n in stats['runs'][:limit]:
        shown_n = sum(c for k, c in shown.items()
                      if k == name or k.startswith(name + '.') or name.startswith(k + '.'))
        last = last_at.get(name, 0.0)
        rows.append({'name': name, 'runs': runs_n, 'shown': shown_n, 'shown_not_run': False,
                     'last': datetime.fromtimestamp(last).strftime('%Y-%m-%d') if last else ''})
    for key, shown_n in sorted(shown.items(), key=lambda kv: -kv[1]):
        if len(rows) >= limit:
            break
        if any(k == key or k.startswith(key + '.') or key.startswith(k + '.') for k in run_names):
            continue
        rows.append({'name': key, 'runs': 0, 'shown': shown_n, 'shown_not_run': True, 'last': ''})
    return rows


def _tool_stats_last_runs(events: list) -> dict:
    """Время последнего запуска каждого имени: для колонки «Последний запуск» таблицы инструментов."""
    out = {}
    for event in events:
        if event.get('kind') != 'run':
            continue
        name = str(event.get('name') or '')
        if name:
            out[name] = max(out.get(name, 0.0), float(event.get('t') or 0))
    return out


def _tool_stats_norm(text) -> str:
    """Норма текста для группировки запросов: регистр, пробелы, хвостовая пунктуация."""
    return ' '.join(str(text or '').lower().split()).rstrip('.!?«»"\'')


def _tool_stats_weak(events: list, recipes: list) -> list:
    """Слабые и пустые поиски: повторы запросов и что лексика на них предлагала."""
    offered_by_step = {}
    for rec in recipes:
        for step in rec.get('steps') or []:
            if isinstance(step, dict) and step.get('lexical'):
                offered_by_step.setdefault(_tool_stats_norm(step.get('text')), str(step['lexical']))
    groups = Counter()
    offered = {}
    for event in events:
        if event.get('kind') != 'find':
            continue
        hits = list(event.get('hits') or [])
        if not event.get('weak') and hits:
            continue
        query = str(event.get('query') or '').strip()
        if not query:
            continue
        key = _tool_stats_norm(query)
        groups[key] += 1
        if key not in offered:
            offered[key] = (str(hits[0]) if hits else offered_by_step.get(key, ''))
    return [{'count': n, 'query': q, 'offered': offered.get(_tool_stats_norm(q), '')}
            for q, n in groups.most_common(15)]


def _tool_stats_chain_plain(steps: list) -> str:
    """Цепочка шагов обычным текстом для markdown: «текст шага» и знаки выбора без цвета."""
    out = []
    for step in steps or []:
        marks = ''.join(text for _kind, text in claude_hook_recipe_show_step_parts(step))
        out.append(f'«{step.get("text") or ""}» {marks}'.strip())
    return '; '.join(out) or '—'


def _tool_stats_chain_html(steps: list) -> str:
    """Цепочка инструментов в расцветке хука: стрелки оранжевые, первый выбор жёлтый,
    окончательный зелёный; знак ищется в `claude_hook_recipe_show_step_parts`, не дублируется."""
    e = _html.escape
    lines = []
    for step in steps or []:
        parts = []
        for kind, text in claude_hook_recipe_show_step_parts(step):
            if kind == 'arrow':
                parts.append(f'<span class="arw">{e(text)}</span>')
            elif kind == 'tool_rejected':
                parts.append(f'<span class="tool-y">{e(text)}</span>')
            elif kind == 'tool_final':
                parts.append(f'<span class="tool-g">{e(text)}</span>')
            elif kind == 'check_first':
                parts.append(f'<span class="ck-y">{e(text)}</span>')
            elif kind == 'check_final':
                parts.append(f'<span class="ck-g">{e(text)}</span>')
            else:
                parts.append(e(text))
        lines.append(f'<div class="chain-line">«{e(str(step.get("text") or ""))}» '
                     + ''.join(parts) + '</div>')
    return '<div class="chain">' + ''.join(lines) + '</div>' if lines else ''


def _tool_stats_recipes_table(rows: list) -> str:
    """Таблица рецептов: запрос и цепочка инструментов в первой ячейке, дальше числа и зачем."""
    e = _html.escape
    if not rows:
        return ''
    head = ''.join(f'<th>{e(c)}</th>' for c in
                   ('Запрос и цепочка', 'Показан', 'Сохранён', 'Запущен', 'Последний', 'Зачем'))
    body = ''
    for r in rows:
        first = e(r['query']) + _tool_stats_chain_html(r.get('chain'))
        cells = ''.join(f'<td>{e(str(c))}</td>' for c in
                        (r['shown'], r['saved'], r['runs'], r['last'], r['why'] or '—'))
        body += f'<tr><td>{first}</td>{cells}</tr>'
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _tool_stats_recipes(recipes: list, events: list) -> list:
    """Рецепты по цепочкам: показан, сохранён, запущен (события `recipe` по папке или заголовку)."""
    groups = {}
    for rec in recipes:
        key = _tool_stats_norm(rec.get('query'))
        if not key:
            continue
        group = groups.setdefault(key, {'query': str(rec.get('query') or ''), 'shown': 0, 'saved': 0,
                                        'runs': 0, 'why': '', 'last': 0.0, 'cwd': str(rec.get('cwd') or '')})
        group['shown'] += 1
        t = float(rec.get('t') or 0)
        if t >= group['last']:  # цепочка инструментов — из самой свежей записи группы
            group['steps'] = rec.get('steps') or []
        group['last'] = max(group['last'], t)
        saved = rec.get('saved_recipe') or {}
        if saved.get('title'):
            group['saved'] += 1
            group['why'] = str(saved['title'])
    for event in events:
        if event.get('kind') != 'recipe':
            continue
        title = str(event.get('recipe') or '')
        for group in groups.values():
            if (title and title in group['why']) or (group['cwd'] and group['cwd'] == str(event.get('root') or '')):
                group['runs'] += 1
                break
    out = []
    for group in groups.values():
        out.append({'query': group['query'][:80], 'shown': group['shown'], 'saved': group['saved'],
                    'runs': group['runs'], 'why': group['why'], 'last_t': group['last'],
                    'chain': group.get('steps') or [],
                    'last': datetime.fromtimestamp(group['last']).strftime('%Y-%m-%d') if group['last'] else ''})
    return sorted(out, key=lambda r: (-r['shown'], -r['last_t']))[:TOOL_STATS_TOP]


def _tool_stats_miss_groups(rows: list) -> list:
    """Группировка промахов как в `tool_missing_report`, но по своим строкам (фильтр по папке)."""
    groups = {}
    for row in rows:
        stamp = float(row.get('t') or 0)
        key = (str(row.get('project') or ''), _tool_stats_norm(row.get('step')))
        group = groups.setdefault(key, {'count': 0, 'sessions': set(), 'last_t': stamp, 'last': row})
        group['count'] += 1
        group['sessions'].add(str(row.get('session') or ''))
        group['last_t'] = max(group['last_t'], stamp)
        if stamp >= group['last_t']:
            group['last'] = row
    out = []
    for group in groups.values():
        last = group['last']
        out.append({'count': group['count'], 'project': str(last.get('project') or ''),
                    'step': str(last.get('step') or ''), 'sessions': len(group['sessions']),
                    'last_t': group['last_t'],
                    'last': datetime.fromtimestamp(group['last_t']).strftime('%Y-%m-%d'),
                    'context': str(last.get('context') or '')})
    return sorted(out, key=lambda r: (-r['count'], -r['last_t']))[:TOOL_STATS_TOP]


def _tool_stats_daily(events: list, miss_rows: list, now: float, days: int) -> list:
    """Разбивка по дням: поиски, запуски, промахи; от сегодня назад, пустые дни нулями."""
    by_day = {}
    for event in events:
        if event.get('kind') not in ('find', 'run'):
            continue
        day = datetime.fromtimestamp(float(event.get('t') or 0)).strftime('%Y-%m-%d')
        slot = by_day.setdefault(day, {'searches': 0, 'runs': 0, 'misses': 0})
        slot['searches' if event['kind'] == 'find' else 'runs'] += 1
    for row in miss_rows:
        day = datetime.fromtimestamp(float(row.get('t') or 0)).strftime('%Y-%m-%d')
        by_day.setdefault(day, {'searches': 0, 'runs': 0, 'misses': 0})['misses'] += 1
    out = []
    for i in range(max(days, 1)):
        day = datetime.fromtimestamp(now - i * 86400).strftime('%Y-%m-%d')
        slot = by_day.get(day, {'searches': 0, 'runs': 0, 'misses': 0})
        out.append({'date': day, **slot})
    return list(reversed(out))


def _tool_stats_pdf(html_path: str, out_pdf: str) -> None:
    """Печать HTML в PDF через Chrome из `pdf_.pdf_`; импорт ленивый — слой не тянет pdf_ просто так."""
    from pdf_.pdf_ import pdf_print_html
    pdf_print_html(html_path, out_pdf)


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='tool_stats', description=__doc__.split('\n')[1])
    ap.add_argument('--days', type=int, default=TOOL_STATS_DEFAULT_DAYS, help='за сколько дней')
    ap.add_argument('--project', default='', help='имя проекта или путь к его папке')
    ap.add_argument('--root', default='', help='корень проекта вместо вывода из текущей папки')
    ap.add_argument('--json', action='store_true', help='печать JSON вместо markdown')
    ap.add_argument('--limit', type=int, default=TOOL_STATS_TOP, help='строк в таблицах')
    ap.add_argument('--html', default='', help='записать HTML-отчёт в файл')
    ap.add_argument('--pdf', default='', help='напечатать PDF-отчёт в файл')
    a = ap.parse_args(argv)
    data = tool_stats_collect(days=a.days, project=a.project, root=a.root)
    if a.limit and a.limit != TOOL_STATS_TOP:  # таблица режется при сборе; пересчёт только для таблиц
        data['tools'] = data['tools'][:a.limit]
    if a.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return 0
    if a.html or a.pdf:
        html_path = a.html or os.path.join(os.path.dirname(os.path.abspath(a.pdf)), 'tool-stats.html')
        for path in (html_path, a.pdf):  # каталога может не быть: project_ai/report создаётся сам
            if path:
                os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(html_path, 'w', encoding='utf-8') as out:
            out.write(tool_stats_html(data))
        print(f'HTML: {html_path}')
        if a.pdf:
            import tempfile
            with tempfile.NamedTemporaryFile('w', suffix='.html', delete=False, encoding='utf-8') as tmp:
                tmp.write(tool_stats_html(data))
                tmp_name = tmp.name
            try:
                _tool_stats_pdf(tmp_name, a.pdf)
                print(f'PDF: {a.pdf}')
            finally:
                os.unlink(tmp_name)
        return 0
    print(tool_stats_report(data))
    return 0


if __name__ == '__main__':
    sys.exit(_main())