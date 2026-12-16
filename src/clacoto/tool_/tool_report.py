"""Report data → a finished HTML page from a single layout: tiles, tables, bars, list.

Search: report html, html page from data, report layout, kpi tiles.

Any report — a dict on input, a self-contained `<!doctype html>` on output. The layout (CSS,
header, cards, print rules) lives in one file `project_/report/tool_report.html`; here only the
filling from data is built. The first consumer is the tool statistics
(`tool_.tool_stats.tool_stats_html`); the layout does not care what the rows are about, so your
own topic is your own `dict`, not your own renderer. `--example` prints the shape of `data`.
The layout file itself: `src/clacoto/project/report/tool_report.html`.

⚠ All values from `data` are escaped: HTML markup in a data string will not work — it needs its
own layout, not a tag pasted into a cell.
⚠ Double curly braces in the layout are tokens only: `{{` in your own CSS/JS gives a `ValueError`
as an unfilled token (see `tool_report_fill`).
⚠ The text of the title line is a layout string: it is edited in the layout itself or in its copy
set by `layout`/`--layout`; it is not in the data.
"""
import argparse
import json
import re
import sys
from datetime import datetime
from html import escape
from pathlib import Path

# The default layout: <clacoto>/project/report/tool_report.html, counted from this file —
# the same relative place in a checkout (`src/clacoto/`) and in an installed wheel.
TOOL_REPORT_LAYOUT = str(Path(__file__).resolve().parents[1] / 'project' / 'report' / 'tool_report.html')
TOOL_REPORT_TIME_FORMAT = '%d.%m.%Y %H:%M'
TOOL_REPORT_FOOTER_DEFAULT = 'Built by clacoto.tool_.tool_report from the shared layout.'

# The shape of `data` in the example — `--example` prints the same; put your own values in and run through `--data`.
TOOL_REPORT_EXAMPLE = {
    'project': 'acme-shop',
    'days': 30,
    'root': '/srv/acme',
    'generated': '09.12.2026 23:40',
    'kpis': [('1 248', 'orders'), ('12', 'returns'), ('98.4%', 'accepted')],
    'cards': [
        {'title': 'How to read', 'items': ['Numbers as tiles on top.',
                                           'The rest as cards: table, bars, list.']},
        {'title': 'Top products', 'head': ['Product', 'Orders', 'Sum'],
         'rows': [['Grinder', 420, '1 020 000'], ['Frother', 318, '780 000']]},
        {'title': 'By days', 'bars': [{'date': '2026-12-07', 'value': 41, 'label': '41+2'},
                                      {'date': '2026-12-08', 'value': 57, 'label': '57+1'}]},
    ],
    'footer': 'Source: an export of the orders table.',
}


def tool_report_html(data: dict, layout: str = '') -> str:
    """
    A report from data as a self-contained HTML page: indicator tiles, table cards,
    bars by days and lists — laid out by the shared layout, without external libraries and CDNs.

    Search: report from data as self contained html, indicator tiles and table cards, build an html report page

    Args:
        data: the shape of the report, keys besides `project`/`days`/`root` are optional:

            {'project': str, 'days': int|str, 'root': str,
             'generated': str,                      # the stamp; empty — "now"
             'kpis': [(value, label), …],
             'cards': [{'title': str, 'head': [...], 'rows': [[…], …]} |   # table
                       {'title': str, 'bars': [{'date': str, 'value': number, 'label': str}, …]} |
                       {'title': str, 'items': [str, …]}],                 # bullet list
             'footer': str}

            A card takes the first content in the order `rows` → `bars` → `items`; an empty one
            (or empty rows/bars/items inside) does not get into the page. Bars scale by the
            maximum `value`; the width — a percentage of it, the label on the right — `label`.
        layout: the layout file instead of `project_/report/tool_report.html` (your own title or theme).

    Returns:
        str: the full document `<!doctype html>…` — open as a file or print to PDF.

    ⚠ Every cell, label and item is escaped — markup from the data does not pass.
    ⚠ The layout is missing or a `{{` survived the fill — a `ValueError` with a clear line,
    not a traceback: a layout edit is then seen at once, not by an empty page.
    """
    return tool_report_fill(_tool_report_layout_read(layout), _tool_report_tokens(data or {}))


def tool_report_fill(page: str, tokens: dict) -> str:
    """
    Substitute values into the `{{NAME}}` token of an HTML page — the shared mechanism of the layout and the report.

    Search: substitute values into html tokens, fill the template placeholders, shared html value substitution

    Args:
        page: the layout text with `{{NAME}}` tokens.
        tokens: `{'NAME': value}`; cast to a string, extra keys are simply not found.

    Returns:
        str: the layout without tokens.

    ⚠ Values are substituted as they are, without escaping: a ready HTML fragment passes into
    the page, which means the caller is responsible for text safety (`tool_report_html`
    escapes everything that came from data).
    ⚠ A surviving `{{` is a build bug (the layout asks for something not in the data), so a
    `ValueError` with the list of names, not a page with a hole in the middle.
    """
    filled = page
    for name, value in (tokens or {}).items():
        filled = filled.replace('{{' + str(name) + '}}', '' if value is None else str(value))
    if '{{' in filled:
        left = sorted(set(re.findall(r'\{\{([^{}]*)\}\}', filled)))
        names = ', '.join('{{%s}}' % name for name in left) or '{{…}}'
        raise ValueError(f'the layout asks for tokens missing from the data: {names}')
    return filled


def tool_report_chain_html(steps: list) -> str:
    """
    The step's tool chain in the show hook's colours: the arrow orange, the first pick yellow
    when the reranker changed it, the final one green, a weak final — yellow `⚠`; the marks come
    from `claude_hook_recipe_show_step_parts` so the terminal and the page do not drift apart.

    Search: tool chain in the show hook colours, arrow orange first pick yellow, render the chain as html

    Args:
        steps: the show-journal steps (`text`, `lexical`, `reranker`, `reranker_none`, …).

    Returns:
        str: the HTML fragment `<div class="chain">…` for a `{'html': …}` cell; no steps — empty.
    """
    lines = []
    for step in steps or []:
        parts = []
        for kind, text in _tool_report_step_parts(step):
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
            elif kind == 'check_weak':
                parts.append(f'<span class="ck-y">{escape(text)}</span>')
            else:
                parts.append(escape(text))
        lines.append(f'<div class="chain-line">«{escape(str(step.get("text") or ""))}» '
                     + ''.join(parts) + '</div>')
    return '<div class="chain">' + ''.join(lines) + '</div>' if lines else ''


def tool_report_chain_plain(steps: list) -> str:
    """The step chain as plain text (markdown report): «step text» and the choice marks without colour.

    Search: step chain as plain markdown text, choice marks without colour, render the chain as text
    """
    out = []
    for step in steps or []:
        marks = ''.join(text for _kind, text in _tool_report_step_parts(step))
        out.append(f'«{step.get("text") or ""}» {marks}'.strip())
    return '; '.join(out) or '—'


def _tool_report_step_parts(step):
    """The show hook's step marks; without the hooks floor (a wheel) — the plain step text.

    The import is lazy: `claude_hook` lives in `hooks/`, outside the wheel; importing
    this module must not need it.
    """
    try:
        from claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_step_parts
    except ImportError:
        return [('plain', str(step.get('text') or ''))]
    return claude_hook_recipe_show_step_parts(step)


def _tool_report_tokens(data: dict) -> dict:
    """The layout token dict from `data`: the layout knows only these names."""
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
    """The layout text: your own file or the shared one from the repository; missing — `ValueError` with the path."""
    path = Path(layout or TOOL_REPORT_LAYOUT)
    if not path.is_file():
        raise ValueError(f'no report layout at: {path} — set your own with `--layout FILE`')
    return path.read_text(encoding='utf-8')


def _tool_report_kpis(kpis) -> str:
    """Indicator tiles: `[(value, label), …]`; an item without a label — only the number."""
    tiles = []
    for kpi in kpis or []:
        value, label = (list(kpi) + [''])[:2] if isinstance(kpi, (list, tuple)) else (kpi, '')
        tiles.append(f'<div class="kpi"><b>{_tool_report_text(value)}</b>'
                     f'<span>{_tool_report_text(label)}</span></div>')
    return ''.join(tiles)


def _tool_report_cards(cards) -> tuple:
    """The section cards and the menu to them: table, bars or list; empty ones do not go inside.

    Returns:
        tuple: `(cards html, menu html)`; every card has the anchor `sec-N`, the menu leads to it.
    """
    out, menu = [], []
    for card in cards or []:
        if not isinstance(card, dict):
            raise ValueError(f'a card must be a dict, not {type(card).__name__}: {card!r}')
        if card.get('rows') or card.get('head'):
            inner = _tool_report_table(card.get('head'), card.get('rows'))
        elif card.get('bars'):
            inner = _tool_report_bars(card['bars'])
        elif card.get('items'):
            inner = _tool_report_items(card['items'])
        elif any(k in card for k in ('rows', 'bars', 'items')):
            inner = ''  # the content is named but empty — the section is skipped entirely
        else:
            raise ValueError(f'card «{card.get("title", "")}» has no content: '
                             f'rows/bars/items are required')
        if inner:
            sid = f'sec-{len(out)}'
            head = f'<h2>{_tool_report_text(card.get("title"))}</h2>'
            out.append(f'<section class="card" id="{sid}">{head}{inner}</section>')
            menu.append(f'<a href="#{sid}">{_tool_report_text(card.get("title"))}</a>')
    return ''.join(out), ''.join(menu)


def _tool_report_table(head, rows) -> str:
    """The section table: every cell is escaped; without rows there is no table."""
    if not rows:
        return ''
    cells = ''.join(f'<th>{_tool_report_text(c)}</th>' for c in head or [])
    body = ''.join('<tr>' + ''.join(f'<td>{_tool_report_cell(c)}</td>' for c in row) + '</tr>'
                   for row in rows)
    return f'<table><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table>'


def _tool_report_cell(value) -> str:
    """A cell: text is escaped; the dict `{'html': fragment}` passes as it is —
    this is how tool chains are drawn, and the caller is responsible for the fragment's safety."""
    if isinstance(value, dict) and 'html' in value:
        return str(value['html'])
    return _tool_report_text(value)


def _tool_report_bars(bars) -> str:
    """Bars by days (or anything with a date): the scale — a share of the maximum `value`."""
    top = max((_tool_report_bar_value(b) for b in bars), default=1) or 1
    return ''.join(
        f'<div class="row"><span class="day">{_tool_report_text(b.get("date"))}</span>'
        f'<span class="bar"><span class="fill" style="width:'
        f'{round(100 * _tool_report_bar_value(b) / top)}%"></span></span>'
        f'<span class="num">{_tool_report_text(b.get("label"))}</span></div>' for b in bars)


def _tool_report_items(items) -> str:
    """The section bullet list (the "how to read" section, explanations, notes)."""
    return '<ul>' + ''.join(f'<li>{_tool_report_text(i)}</li>' for i in items) + '</ul>'


def _tool_report_bar_value(bar) -> float:
    """The bar number: `value` must be a number, otherwise the bar does not scale at all."""
    try:
        return float(bar.get('value') or 0)
    except (TypeError, ValueError):
        raise ValueError(f'a bar without a number in `value`: {bar!r}') from None


def _tool_report_text(value) -> str:
    """The data value as safe text: `None` — empty, the rest is escaped."""
    return escape('' if value is None else str(value))


def _main(argv=None) -> int:
    """CLI: `python3 -m tool_.tool_report --data data.json [--layout FILE] [--out FILE]`, `--example` — the shape of the data."""
    ap = argparse.ArgumentParser(
        prog='python3 -m tool_.tool_report',
        description='Report from data: JSON → HTML by a single layout (project_/report/tool_report.html).')
    ap.add_argument('--data', default='', help='JSON with the report data — see --example for the shape')
    ap.add_argument('--layout', default='', help='your own layout instead of the shared one from the repository')
    ap.add_argument('--out', default='', help='file for the page; empty — print to stdout')
    ap.add_argument('--example', action='store_true', help='print an example of the data and exit')
    a = ap.parse_args(argv)
    if a.example:
        print(json.dumps(TOOL_REPORT_EXAMPLE, ensure_ascii=False, indent=1))
        return 0
    if not a.data:
        print('--data FILE with the report JSON is required; --example shows the shape', file=sys.stderr)
        return 2
    try:
        data = json.loads(Path(a.data).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        print(f'data not read: {error}', file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print(f'data must be an object {{...}}, not {type(data).__name__}', file=sys.stderr)
        return 2
    try:
        page = tool_report_html(data, layout=a.layout)
    except ValueError as error:
        print(f'report not built: {error}', file=sys.stderr)
        return 1
    if a.out:
        Path(a.out).write_text(page, encoding='utf-8')
        print(f'HTML: {a.out}')
    else:
        print(page)
    return 0


if __name__ == '__main__':
    sys.exit(_main())
