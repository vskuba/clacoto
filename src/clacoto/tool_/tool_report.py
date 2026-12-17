"""Report data → a finished HTML page from a single layout: one template, six widget renderers.

Search: report html, html page from data, report layout, kpi tiles, extensible report model,
widget renderers kpi timeseries bar table list funnel.

Any report — a dict on input, a self-contained `<!doctype html>` on output. The layout (CSS,
JS, header, menu, widgets, print rules) lives in one file `project_/report/tool_report.html`;
here only the filling from data is built. Two data shapes reach the same template:

* the report model `{version, meta, days, sections}` (`tool_report_model_html`): sections of
  widgets over per-day buckets — the template's JS switches the interval, the comparison with
  the previous interval and the project filter client-side, routes `#section` off the left menu.
  A section is data + a widget spec (`kpi`, `timeseries`, `bar`, `table`, `list`, `funnel`),
  never template code. The first consumer is `tool_.tool_stats.tool_stats_model`.
* the legacy card shape (`tool_report_html`): kpis + cards (table/bars/list) — adapted onto a
  static model of the same widgets, so old consumers keep working through the one template.

`--example` prints the legacy shape; `--example-model` prints the model shape.
The layout file itself: `src/clacoto/project/report/tool_report.html`.

⚠ All values from `data` are escaped: HTML markup in a data string will not work — the model is
embedded as JSON (with `</` and `{{` neutralized) and the renderers escape every text node; a
static table cell `{'html': fragment}` is the one documented pass-through, the caller owns it.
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


# The model shape in the example — `--example-model` prints it; the live consumer is tool_stats.
TOOL_REPORT_MODEL_EXAMPLE = {
    'version': 1,
    'meta': {'title': 'Clacoto dashboard', 'mode': 'live', 'project': 'acme-shop', 'root': '/srv/acme',
             'generated_text': '09.12.2026 23:40', 'window_days': 90, 'interval': '30d',
             'projects': ['acme-shop', 'blog'], 'footer': 'Source: the usage journal.'},
    'days': ['2026-12-07', '2026-12-08', '2026-12-09'],
    'sections': [
        {'id': 'overview', 'title': 'Overview', 'group': 'General', 'order': 1,
         'data': {'2026-12-07': {'acme-shop': {'runs': 41, 'searches': 12}},
                  '2026-12-08': {'acme-shop': {'runs': 57, 'searches': 9},
                                 'blog': {'runs': 3, 'searches': 1}}},
         'items': {},
         'widgets': [
             {'type': 'kpi', 'id': 'runs', 'label': 'Tool runs', 'metric': 'runs'},
             {'type': 'timeseries', 'id': 'activity', 'title': 'Activity per day',
              'series': [{'label': 'Runs', 'metric': 'runs'},
                         {'label': 'Searches', 'metric': 'searches'}]},
         ]},
    ],
}


def tool_report_model_html(model: dict, layout: str = '') -> str:
    """
    The report model as a self-contained HTML page: one layout, client-side intervals and filters.

    Search: render the report model as html, extensible report page from sections and widgets,
    build the model html report

    Args:
        model: `{version, meta, days, sections}` — `meta` carries the title/project/root/stamp,
            `mode` ('live' — per-day buckets with the interval switcher, 'static' — stacked cards),
            `interval` (the initial selection), `projects` (the filter options); `days` — the
            ordered day labels; a section — `{id, title, group, order, data, items, widgets}`.
        layout: the layout file instead of `project_/report/tool_report.html`.

    Returns:
        str: the full document `<!doctype html>…` — open as a file, share, or print to PDF.

    ⚠ The model is embedded as JSON with `</` and `{{` neutralized; the template's renderers
    escape every text node, so query texts and labels cannot break out of the page.
    """
    model = model or {}
    if not isinstance(model.get('sections'), list):
        raise ValueError('the report model wants a sections list: {version, meta, days, sections}')
    return _tool_report_page(model, layout)


def tool_report_html(data: dict, layout: str = '') -> str:
    """
    A report from the legacy card data as a self-contained HTML page — through the same one layout.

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
            The cards become static widgets of the one template (`tool_report_model_html`).
        layout: the layout file instead of `project_/report/tool_report.html` (your own title or theme).

    Returns:
        str: the full document `<!doctype html>…` — open as a file or print to PDF.

    ⚠ Every cell, label and item is escaped — markup from the data does not pass (the one
    exception: a table cell `{'html': fragment}`, the caller owns its safety).
    ⚠ The layout is missing or a `{{` survived the fill — a `ValueError` with a clear line,
    not a traceback: a layout edit is then seen at once, not by an empty page.
    """
    return _tool_report_page(_tool_report_model_from_cards(data or {}), layout)


# Self-containment of a report page: it renders offline from a file:// page — no CDN, no fonts,
# no libraries from the net. The one address the page may name is the session server on this
# machine: the candidate buttons act through it, and while the server is down the page degrades
# to the manual command and still works offline. A URL whose host is not this machine is the
# violation the check below reports.
TOOL_REPORT_LOCAL_HOSTS = ('127.0.0.1', 'localhost', '[::1]')


def tool_report_external_urls(page: str) -> list:
    """The addresses of the page that live off this machine — the self-containment check.

    Search: report is self contained, no external links in report html, forbid cdn in report page

    Args:
        page: the rendered report text.

    Returns:
        list: every `http(s)://…` URL whose host is not this machine; empty — the page opens
        and works with the network unplugged.
    """
    def host_of(url: str) -> str:
        rest = url.split('://', 1)[1]
        return rest.split('/', 1)[0].split(':', 1)[0]

    return [url for url in re.findall(r'https?://[^\s"\'<>()]+', page)
            if host_of(url) not in TOOL_REPORT_LOCAL_HOSTS]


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
            elif kind == 'nothing':
                parts.append(f'<span class="nothing">{escape(text)}</span>')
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


def _tool_report_page(model: dict, layout: str = '') -> str:
    """Fill the one layout from a model: the meta tokens plus the embedded JSON (brace-safe)."""
    from clacoto.clacoto.clacoto_stats_cache import CLACOTO_STATS_PAGE_REFRESH_S  # noqa: PLC0415
    meta = model.get('meta') or {}
    stamp = (meta.get('generated_text') or meta.get('generated')
             or datetime.now().strftime(TOOL_REPORT_TIME_FORMAT))
    # The header reads "updated HH:MM (date)" from the collection epoch; a legacy static model
    # carries a ready string instead — it passes through as is.
    gen = meta.get('generated')
    updated = (datetime.fromtimestamp(float(gen)).strftime('%H:%M (%d.%m.%Y)')
               if isinstance(gen, (int, float)) and gen else str(stamp))
    # A live page re-reads itself on the cache period so a background refresh shows without a
    # manual reload; a static page (the legacy card shape) has nothing to refresh.
    refresh = (f'<meta http-equiv="refresh" content="{CLACOTO_STATS_PAGE_REFRESH_S}">'
               if meta.get('mode') != 'static' else '')
    json_text = json.dumps(model, ensure_ascii=False, separators=(',', ':'))
    # `</` would close the script tag early; `{{` would read as an unfilled layout token —
    # both neutralized inside JSON strings without changing the parsed values.
    json_text = json_text.replace('</', '<\\/').replace('{{', '{\\u007b')
    tokens = {
        'TITLE': _tool_report_text(meta.get('title') or 'Report'),
        'PROJECT': _tool_report_text(meta.get('project')),
        'DAYS': _tool_report_text(meta.get('window_days', meta.get('days', ''))),
        'ROOT': _tool_report_text(meta.get('root')),
        'GENERATED': _tool_report_text(stamp),
        'UPDATED': _tool_report_text(updated),
        'REFRESH_META': refresh,
        'PERIOD': _tool_report_text(meta.get('period')),
        'FOOTER': _tool_report_text(meta.get('footer') or TOOL_REPORT_FOOTER_DEFAULT),
        'MODEL_JSON': json_text,
    }
    return tool_report_fill(_tool_report_layout_read(layout), tokens)


def _tool_report_model_from_cards(data: dict) -> dict:
    """The legacy kpis/cards shape as a static model of the same widgets — one template for both."""
    meta = {'title': data.get('title') or 'Report', 'mode': 'static',
            'project': data.get('project', ''), 'root': data.get('root', ''),
            'days': data.get('days', ''), 'generated': data.get('generated', ''),
            'period': data.get('period', ''),
            'footer': data.get('footer') or TOOL_REPORT_FOOTER_DEFAULT}
    sections = []
    kpis = data.get('kpis') or []
    if kpis:
        widgets = []
        for i, kpi in enumerate(kpis):
            value, label = (list(kpi) + [''])[:2] if isinstance(kpi, (list, tuple)) else (kpi, '')
            widgets.append({'type': 'kpi', 'id': f'kpi{i}', 'label': label, 'value': value})
        sections.append({'id': 'summary', 'title': 'Summary', 'group': '', 'order': 0,
                         'data': {}, 'items': {}, 'widgets': widgets})
    for i, card in enumerate(data.get('cards') or []):
        if not isinstance(card, dict):
            raise ValueError(f'a card must be a dict, not {type(card).__name__}: {card!r}')
        title = card.get('title')
        if card.get('rows') or card.get('head'):
            if not card.get('rows'):
                continue  # a head without rows draws nothing — the section is skipped entirely
            widget = {'type': 'table', 'title': title, 'head': card.get('head') or [],
                      'rows': card.get('rows') or []}
        elif card.get('bars'):
            for bar in card['bars']:
                _tool_report_bar_value(bar)
            widget = {'type': 'timeseries', 'title': title, 'bars': card['bars']}
        elif card.get('items'):
            widget = {'type': 'list', 'title': title, 'lines': card['items']}
        elif any(k in card for k in ('rows', 'bars', 'items')):
            continue  # the content is named but empty — the section is skipped entirely
        else:
            raise ValueError(f'card «{card.get("title", "")}» has no content: '
                             f'rows/bars/items are required')
        widget['id'] = f'card{i}'
        sections.append({'id': f'card{i}', 'title': title, 'group': '', 'order': i + 1,
                         'data': {}, 'items': {}, 'widgets': [widget]})
    return {'version': 1, 'meta': meta, 'days': [], 'sections': sections}


def _tool_report_layout_read(layout: str = '') -> str:
    """The layout text: your own file or the shared one from the repository; missing — `ValueError` with the path."""
    path = Path(layout or TOOL_REPORT_LAYOUT)
    if not path.is_file():
        raise ValueError(f'no report layout at: {path} — set your own with `--layout FILE`')
    return path.read_text(encoding='utf-8')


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
    ap.add_argument('--example', action='store_true', help='print an example of the legacy card data and exit')
    ap.add_argument('--example-model', action='store_true', help='print an example of the report model and exit')
    a = ap.parse_args(argv)
    if a.example:
        print(json.dumps(TOOL_REPORT_EXAMPLE, ensure_ascii=False, indent=1))
        return 0
    if a.example_model:
        print(json.dumps(TOOL_REPORT_MODEL_EXAMPLE, ensure_ascii=False, indent=1))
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
        page = (tool_report_model_html(data, layout=a.layout) if 'sections' in data
                else tool_report_html(data, layout=a.layout))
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
