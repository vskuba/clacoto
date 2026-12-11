"""Данные отчёта → готовая HTML-страница по единому макету: плитки, таблицы, полосы, список.

Любой отчёт — словарь на входе, самодостаточный `<!doctype html>` на выходе. Вёрстка (CSS,
шапка, карточки, правила печати) живёт в одном файле `project_/report/tool_report.html`, здесь
собирается только начинка из данных. Первый потребитель — статистика инструментов
(`tool_.tool_stats.tool_stats_html`); макету всё равно, о чём строки, поэтому своя тема — это
свой `dict`, а не свой рендерер. Форму `data` печатает `--example`.

⚠ Все значения из `data` экранируются: HTML-разметка в строке данных не сработает — для неё
нужен свой макет, а не вставка тега в ячейку.
⚠ Двойные фигурные скобки в макете — только токены: `{{` в своих CSS/JS дают `ValueError`
как незаполненный токен (см. `tool_report_fill`).
⚠ Текст строки заголовка («Инструменты — … — за N дн.») — строка макета: правится в нём самом
или в его копии, заданной `layout`/`--layout`; в данных её нет.
"""
import argparse
import json
import re
import sys
from datetime import datetime
from html import escape
from pathlib import Path

from claude_.hook.claude_hook_recipe_show import claude_hook_recipe_show_step_parts

# Макет по умолчанию: <Clacoto>/project_/report/tool_report.html, считается от этого файла.
TOOL_REPORT_LAYOUT = str(Path(__file__).resolve().parents[3] / 'tools' / 'dev'
                                   / 'project_' / 'report' / 'tool_report.html')
TOOL_REPORT_TIME_FORMAT = '%d.%m.%Y %H:%M'
TOOL_REPORT_FOOTER_DEFAULT = 'Собрано tool_.tool_report по единому макету.'

# Форма `data` на примере — то же печатает `--example`; подставить свои значения и прогнать через `--data`.
TOOL_REPORT_EXAMPLE = {
    'project': 'acme-shop',
    'days': 30,
    'root': '/srv/acme',
    'generated': '09.12.2026 23:40',
    'kpis': [('1 248', 'заказов'), ('12', 'возвратов'), ('98,4%', 'принятых')],
    'cards': [
        {'title': 'Как читать', 'items': ['Числа — плитками сверху.',
                                          'Остальное — карточками: таблица, полосы, список.']},
        {'title': 'Топ товаров', 'head': ['Товар', 'Заказов', 'Сумма'],
         'rows': [['Кофемолка', 420, '1 020 000'], ['Капучинатор', 318, '780 000']]},
        {'title': 'По дням', 'bars': [{'date': '2026-12-07', 'value': 41, 'label': '41+2'},
                                      {'date': '2026-12-08', 'value': 57, 'label': '57+1'}]},
    ],
    'footer': 'Источник: выгрузка из таблицы orders.',
}


def tool_report_html(data: dict, layout: str = '') -> str:
    """
    Отчёт по данным как самодостаточная HTML-страница: плитки-показатели, карточки-таблицы,
    полосы по дням и списки — свёрстанные общим макетом, без внешних библиотек и CDN.

    Args:
        data: форма отчёта, ключи кроме `project`/`days`/`root` необязательны:

            {'project': str, 'days': int|str, 'root': str,
             'generated': str,                      # штамп; пусто — «сейчас»
             'kpis': [(значение, подпись), …],
             'cards': [{'title': str, 'head': [...], 'rows': [[…], …]} |   # таблица
                       {'title': str, 'bars': [{'date': str, 'value': число, 'label': str}, …]} |
                       {'title': str, 'items': [str, …]}],                 # маркированный список
             'footer': str}

            У карточки берётся первое содержимое по порядку `rows` → `bars` → `items`; пустая
            (или пустые строки/полосы/пункты внутри) в страницу не попадает. Полосы масштабируются
            по максимальной `value`; ширина — процент от неё, подпись справа — `label`.
        layout: файл макета вместо `project_/report/tool_report.html` (свои заголовок или тема).

    Returns:
        str: полный документ `<!doctype html>…` — открыть файлом или напечатать в PDF.

    ⚠ Каждая ячейка, подпись и пункт экранируются — разметка из данных не проходит.
    ⚠ Макета нет на месте или после подстановки остался `{{` — `ValueError` внятной строкой,
    а не трейсбек: так правку макета видно сразу, а не по пустой странице.
    """
    return tool_report_fill(_tool_report_layout_read(layout), _tool_report_tokens(data or {}))


def tool_report_fill(page: str, tokens: dict) -> str:
    """
    Подставить значения в токен `{{ИМЯ}}` HTML-страницы — общий механизм макета и отчёта.

    Args:
        page: текст макета с токенами `{{ИМЯ}}`.
        tokens: `{'ИМЯ': значение}`; приведётся к строке, лишние ключи просто не найдутся.

    Returns:
        str: макет без токенов.

    ⚠ Значения подставляются как есть, без экранирования: готовый HTML-фрагмент проходит в
    страницу, а значит за безопасность текста отвечает вызывающий (`tool_report_html`
    экранирует всё, что пришло из данных).
    ⚠ Оставшийся `{{` — баг сборки (макет требует то, чего в данных нет), поэтому `ValueError`
    со списком имён, а не страница с дырой посередине.
    """
    filled = page
    for name, value in (tokens or {}).items():
        filled = filled.replace('{{' + str(name) + '}}', '' if value is None else str(value))
    if '{{' in filled:
        left = sorted(set(re.findall(r'\{\{([^{}]*)\}\}', filled)))
        names = ', '.join('{{%s}}' % name for name in left) or '{{…}}'
        raise ValueError(f'макет просит токены, которых нет в данных: {names}')
    return filled


def tool_report_chain_html(steps: list) -> str:
    """
    Цепочка инструментов шага в расцветке хука показа: стрелка оранжевая, первый выбор
    жёлтый при смене реранкером, окончательный зелёный; знаки берёт
    `claude_hook_recipe_show_step_parts`, чтобы терминал и страница не разъехались.

    Args:
        steps: шаги журнала показов (`text`, `lexical`, `reranker`, `reranker_none`, …).

    Returns:
        str: HTML-фрагмент `<div class="chain">…` для ячейки `{'html': …}`; шагов нет — пусто.
    """
    lines = []
    for step in steps or []:
        parts = []
        for kind, text in claude_hook_recipe_show_step_parts(step):
            if kind == 'arrow':
                parts.append(f'<span class="arw">{escape(text)}</span>')
            elif kind == 'tool_rejected':
                parts.append(f'<span class="tool-y">{escape(text)}</span>')
            elif kind == 'tool_final':
                parts.append(f'<span class="tool-g">{escape(text)}</span>')
            elif kind == 'check_first':
                parts.append(f'<span class="ck-y">{escape(text)}</span>')
            elif kind == 'check_final':
                parts.append(f'<span class="ck-g">{escape(text)}</span>')
            else:
                parts.append(escape(text))
        lines.append(f'<div class="chain-line">«{escape(str(step.get("text") or ""))}» '
                     + ''.join(parts) + '</div>')
    return '<div class="chain">' + ''.join(lines) + '</div>' if lines else ''


def tool_report_chain_plain(steps: list) -> str:
    """Цепочка шагов обычным текстом (markdown-отчёт): «текст шага» и знаки выбора без цвета."""
    out = []
    for step in steps or []:
        marks = ''.join(text for _kind, text in claude_hook_recipe_show_step_parts(step))
        out.append(f'«{step.get("text") or ""}» {marks}'.strip())
    return '; '.join(out) or '—'


def _tool_report_tokens(data: dict) -> dict:
    """Словарь токенов макета из `data`: вёрстка знает только эти имена."""
    stamp = data.get('generated') or datetime.now().strftime(TOOL_REPORT_TIME_FORMAT)
    cards, menu = _tool_report_cards(data.get('cards'))
    return {
        'PROJECT': _tool_report_text(data.get('project')),
        'DAYS': _tool_report_text(data.get('days')),
        'ROOT': _tool_report_text(data.get('root')),
        'GENERATED': _tool_report_text(stamp),
        'KPI_TILES': _tool_report_kpis(data.get('kpis')),
        'CARDS': cards,
        'MENU': menu,
        'PERIOD': _tool_report_text(data.get('period')),
        'FOOTER': _tool_report_text(data.get('footer') or TOOL_REPORT_FOOTER_DEFAULT),
    }


def _tool_report_layout_read(layout: str = '') -> str:
    """Текст макета: свой файл или общий из репозитория; нет на месте — `ValueError` с путём."""
    path = Path(layout or TOOL_REPORT_LAYOUT)
    if not path.is_file():
        raise ValueError(f'макета отчёта нет на месте: {path} — задай свой `--layout ФАЙЛ`')
    return path.read_text(encoding='utf-8')


def _tool_report_kpis(kpis) -> str:
    """Плитки-показатели: `[(значение, подпись), …]`; пункт без подписи — только число."""
    tiles = []
    for kpi in kpis or []:
        value, label = (list(kpi) + [''])[:2] if isinstance(kpi, (list, tuple)) else (kpi, '')
        tiles.append(f'<div class="kpi"><b>{_tool_report_text(value)}</b>'
                     f'<span>{_tool_report_text(label)}</span></div>')
    return ''.join(tiles)


def _tool_report_cards(cards) -> tuple:
    """Карточки разделов и меню к ним: таблица, полосы или список; пустые внутрь не идут.

    Returns:
        tuple: `(html карточек, html меню)`; у каждой карточки якорь `sec-N`, меню ведёт на неё.
    """
    out, menu = [], []
    for card in cards or []:
        if not isinstance(card, dict):
            raise ValueError(f'карточка должна быть словарём, а не {type(card).__name__}: {card!r}')
        if card.get('rows') or card.get('head'):
            inner = _tool_report_table(card.get('head'), card.get('rows'))
        elif card.get('bars'):
            inner = _tool_report_bars(card['bars'])
        elif card.get('items'):
            inner = _tool_report_items(card['items'])
        elif any(k in card for k in ('rows', 'bars', 'items')):
            inner = ''  # содержимое названо, но пустое — раздел пропускается целиком
        else:
            raise ValueError(f'карточка «{card.get("title", "")}» без содержимого: '
                             f'нужны rows/bars/items')
        if inner:
            sid = f'sec-{len(out)}'
            head = f'<h2>{_tool_report_text(card.get("title"))}</h2>'
            out.append(f'<section class="card" id="{sid}">{head}{inner}</section>')
            menu.append(f'<a href="#{sid}">{_tool_report_text(card.get("title"))}</a>')
    return ''.join(out), ''.join(menu)


def _tool_report_table(head, rows) -> str:
    """Таблица раздела: каждая ячейка экранирована; без строк таблицы нет."""
    if not rows:
        return ''
    cells = ''.join(f'<th>{_tool_report_text(c)}</th>' for c in head or [])
    body = ''.join('<tr>' + ''.join(f'<td>{_tool_report_cell(c)}</td>' for c in row) + '</tr>'
                   for row in rows)
    return f'<table><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table>'


def _tool_report_cell(value) -> str:
    """Ячейка: текст экранируется; словарь `{'html': фрагмент}` проходит как есть —
    так рисуются цепочки инструментов, и за безопасность фрагмента отвечает вызывающий."""
    if isinstance(value, dict) and 'html' in value:
        return str(value['html'])
    return _tool_report_text(value)


def _tool_report_bars(bars) -> str:
    """Полосы по дням (или чему угодно с датой): масштаб — доля от максимальной `value`."""
    top = max((_tool_report_bar_value(b) for b in bars), default=1) or 1
    return ''.join(
        f'<div class="row"><span class="day">{_tool_report_text(b.get("date"))}</span>'
        f'<span class="bar"><span class="fill" style="width:'
        f'{round(100 * _tool_report_bar_value(b) / top)}%"></span></span>'
        f'<span class="num">{_tool_report_text(b.get("label"))}</span></div>' for b in bars)


def _tool_report_items(items) -> str:
    """Маркированный список раздела (раздел «как читать», пояснения, замечания)."""
    return '<ul>' + ''.join(f'<li>{_tool_report_text(i)}</li>' for i in items) + '</ul>'


def _tool_report_bar_value(bar) -> float:
    """Число полосы: `value` обязана быть числом, иначе полоса не масштабируется вовсе."""
    try:
        return float(bar.get('value') or 0)
    except (TypeError, ValueError):
        raise ValueError(f'полоса без числа в `value`: {bar!r}') from None


def _tool_report_text(value) -> str:
    """Значение данных как безопасный текст: `None` — пусто, остальное экранировано."""
    return escape('' if value is None else str(value))


def _main(argv=None) -> int:
    """CLI: `python3 -m tool_.tool_report --data data.json [--layout ФАЙЛ] [--out ФАЙЛ]`, `--example` — форма данных."""
    ap = argparse.ArgumentParser(
        prog='python3 -m tool_.tool_report',
        description='Отчёт по данным: JSON → HTML по единому макету (project_/report/tool_report.html).')
    ap.add_argument('--data', default='', help='JSON с данными отчёта — форма см. --example')
    ap.add_argument('--layout', default='', help='свой макет вместо общего из репозитория')
    ap.add_argument('--out', default='', help='файл для страницы; пусто — печать в stdout')
    ap.add_argument('--example', action='store_true', help='печатать пример данных и выйти')
    a = ap.parse_args(argv)
    if a.example:
        print(json.dumps(TOOL_REPORT_EXAMPLE, ensure_ascii=False, indent=1))
        return 0
    if not a.data:
        print('нужен --data ФАЙЛ с JSON отчёта; форму подскажет --example', file=sys.stderr)
        return 2
    try:
        data = json.loads(Path(a.data).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        print(f'данные не прочитаны: {error}', file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print(f'данные должны быть объектом {{...}}, а не {type(data).__name__}', file=sys.stderr)
        return 2
    try:
        page = tool_report_html(data, layout=a.layout)
    except ValueError as error:
        print(f'отчёт не собран: {error}', file=sys.stderr)
        return 1
    if a.out:
        Path(a.out).write_text(page, encoding='utf-8')
        print(f'HTML: {a.out}')
    else:
        print(page)
    return 0


if __name__ == '__main__':
    sys.exit(_main())
