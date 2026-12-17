"""Tests of the "data → HTML" engine: token substitution, the report model and the legacy card
adapter, safe JSON embedding, layout failures and a CLI round trip over a temporary JSON.

The page is an app shell: the model is embedded as JSON and the widgets are drawn client-side,
so these tests pin the embedding and the adapter shape; the rendered DOM is accepted in the
browser against `docs/frontend_check_rules.md` (numbers, geometry, frames)."""
import json
import re

import pytest

from clacoto.tool_.tool_report import (TOOL_REPORT_EXAMPLE, TOOL_REPORT_LAYOUT,
                               TOOL_REPORT_MODEL_EXAMPLE, _main, _tool_report_model_from_cards,
                               tool_report_external_urls, tool_report_fill, tool_report_html,
                               tool_report_model_html)

# Mini layout: the same tokens the engine knows, and nothing extra.
MINI_LAYOUT = ('<html><body><h1>{{PROJECT}}: {{DAYS}}</h1><p>{{ROOT}} · {{GENERATED}}</p>'
               '<div id="app">{{MODEL_JSON}}</div><footer>{{FOOTER}}</footer></body></html>')


def test_fill_replaces_tokens():
    assert tool_report_fill('a {{X}} b {{Y}}', {'X': 'c', 'Y': 1}) == 'a c b 1'


def test_fill_leftover_token_raises():
    with pytest.raises(ValueError, match='UNKNOWN'):
        tool_report_fill('a {{X}} b {{UNKNOWN}}', {'X': 'c'})


def test_html_renders_repo_layout():
    page = tool_report_html(_data())
    assert page.lstrip().startswith('<!doctype html>')
    assert '{{' not in page and 'acme' in page and '/srv/acme' in page
    assert 'prefers-color-scheme: dark' in page and '@media print' in page
    assert 'class="kpi"' in page and 'const MODEL =' in page  # the renderers and the embedded model
    assert tool_report_external_urls(page) == []  # self-contained: only the local server may be named


def test_html_embeds_the_model_as_json():
    """The page embeds the static model as parseable JSON with the card titles inside."""
    page = tool_report_html(_data())
    start = page.index('const MODEL = ') + len('const MODEL = ')
    end = page.index(';\n', start)
    model = json.loads(page[start:end])
    assert model['meta']['mode'] == 'static' and model['meta']['project'] == 'acme'
    titles = [w.get('title') for s in model['sections'] for w in s['widgets']]
    assert 'Table' in titles


def test_html_escapes_tokens_and_neutralizes_json():
    """Header tokens are escaped server-side and a data closing-script tag is neutralized in the JSON."""
    page = tool_report_html(_data(
        project='<b>project</b>', root='a&b',
        cards=[{'title': 'T', 'head': ['<i>'], 'rows': [['<script>x</script>', '«&»']]},
               {'title': 'S', 'items': ['<li>nested</li>']}]))
    # the header tokens are escaped server-side
    assert '&lt;b&gt;project&lt;/b&gt;' in page and 'a&amp;b' in page
    # the card data rides as JSON: a closing script tag from the data is neutralized so it
    # cannot end the script block; the renderers escape every text node at draw time
    assert '<script>x</script>' not in page and '<\\/script>' in page


def test_html_skips_empty_cards():
    page = tool_report_html(_data(cards=[
        {'title': 'No rows', 'head': ['A'], 'rows': []},
        {'title': 'No bars', 'bars': []},
        {'title': 'No items', 'items': []},
        {'title': 'Live', 'rows': [['1']]}]))
    assert 'No rows' not in page and 'No bars' not in page and 'No items' not in page
    assert 'Live' in page


def test_adapter_keeps_bars_for_client_scaling():
    """The adapter keeps bar values intact; scaling to the maximum happens in the renderer."""
    model = _tool_report_model_from_cards(_data(kpis=[], cards=[{'title': 'By days', 'bars': [
        {'date': '2026-12-01', 'value': 10, 'label': '7+3'},
        {'date': '2026-12-02', 'value': 5, 'label': '5+0'},
        {'date': '2026-12-03', 'value': 0, 'label': '0'}]}]))
    widget = model['sections'][0]['widgets'][0]
    assert widget['type'] == 'timeseries'
    assert [b['value'] for b in widget['bars']] == [10, 5, 0]  # scaling happens in the renderer
    assert '2026-12-02' in tool_report_html(_data(cards=[{'title': 'By days', 'bars': [
        {'date': '2026-12-02', 'value': 5, 'label': '5+0'}]}]))


def test_adapter_accepts_zero_bars():
    """A zero-value bar builds without a divide-by-zero at adapter time."""
    model = _tool_report_model_from_cards(_data(kpis=[], cards=[{'title': 'Silence',
                                                        'bars': [{'date': 'd', 'value': 0}]}]))
    assert model['sections'][0]['widgets'][0]['bars'][0]['value'] == 0  # no divide-by-zero at build


def test_html_missing_layout_raises(tmp_path):
    with pytest.raises(ValueError, match='no report layout at'):
        tool_report_html(_data(), layout=str(tmp_path / 'no-such.html'))


def test_html_custom_layout(tmp_path):
    page = tool_report_html(_data(), layout=_mini_layout(tmp_path))
    assert page.startswith('<html>') and 'acme: 7' in page and '/srv/acme' in page
    assert '{{' not in page


def test_html_defaults_generated_and_footer():
    page = tool_report_html({'project': 'p', 'days': 1, 'root': '/'})
    assert re.search(r'updated \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}', page)
    assert 'clacoto.tool_.tool_report' in page
    assert '"sections":[]' in page  # no kpis and no cards — an empty static model
    assert 'http-equiv="refresh"' not in page  # a static page has nothing to refresh


def test_html_bad_card_raises():
    with pytest.raises(ValueError, match='rows/bars/items'):
        tool_report_html(_data(cards=[{'title': 'Empty'}]))
    with pytest.raises(ValueError, match='without a number'):
        tool_report_html(_data(cards=[{'title': 'Bars',
                                       'bars': [{'date': 'd', 'value': 'many'}]}]))
    with pytest.raises(ValueError, match='must be a dict'):
        tool_report_html(_data(cards=['not a dict']))


def test_model_html_embeds_and_renders():
    """The live model page carries the interval controls, the embedded section and the renderers."""
    page = tool_report_model_html(TOOL_REPORT_MODEL_EXAMPLE)
    assert page.lstrip().startswith('<!doctype html>') and '{{' not in page
    assert tool_report_external_urls(page) == []
    assert 'data-interval="30d"' in page and 'id="compare"' in page and 'id="project"' in page
    assert '"id":"overview"' in page and 'function renderTimeseries' in page


def test_model_html_requires_sections():
    """A model without a sections list is rejected with a clear ValueError."""
    with pytest.raises(ValueError, match='sections list'):
        tool_report_model_html({'meta': {}, 'days': []})


def test_model_html_live_refreshes_and_shows_updated_time():
    """A live page re-reads itself (meta refresh) and the header reads 'updated HH:MM (date)'."""
    model = {'version': 2, 'meta': {'title': 'T', 'mode': 'live', 'generated': 1765000000.0},
             'days': [], 'sections': []}
    page = tool_report_model_html(model)
    assert '<meta http-equiv="refresh" content="900">' in page
    assert re.search(r'updated \d{2}:\d{2} \(\d{2}\.\d{2}\.\d{4}\)', page)


def test_model_html_about_is_embedded_not_a_sibling_link():
    """About rides inside the report (an iframe srcdoc), never a link to a sibling about.html.

    The page must open self-contained where only stats.html is exposed (a document portal, the
    /stats endpoint): the about content is embedded in the meta and drawn in an iframe, and no
    href points at a sibling file. The item is drawn client-side (accepted in the browser); here
    the embedding and the absence of a sibling link are pinned.
    """
    base = {'version': 2, 'meta': {'title': 'T', 'mode': 'live'}, 'days': [], 'sections': []}
    page = tool_report_model_html(base)
    assert 'href="about.html"' not in page          # no link depends on a sibling file
    assert 'META.about_html' in page                # the menu gates on the embedded content
    about = '<html><body><h1>ABOUT-EMBED-MARKER</h1><section id="glance">x</section></body></html>'
    embedded = tool_report_model_html({**base, 'meta': {**base['meta'], 'about_html': about}})
    assert 'ABOUT-EMBED-MARKER' in embedded         # the about content rides in the page
    assert 'ABOUT-EMBED-MARKER' not in page         # ...only when it is embedded
    assert 'href="about.html"' not in embedded
    assert 'aboutFrame' in embedded and 'srcdoc' in embedded   # rendered in an iframe


def test_model_html_about_view_locks_the_viewport():
    """The About view locks the app to the viewport so the page never scrolls or shifts under the
    sticky header: the iframe takes the remaining height, the generation footer hides, and render
    toggles the about-view mode. The geometry itself is accepted in the browser; the markers pin it.
    """
    base = {'version': 2, 'meta': {'title': 'T', 'mode': 'live'}, 'days': [], 'sections': []}
    page = tool_report_model_html(base)
    assert '.app.about-view' in page                          # the viewport-locked layout mode
    assert 'height:100vh' in page and 'overflow:hidden' in page
    assert '.app.about-view footer' in page and 'display:none' in page   # footer yields the room
    assert "classList.toggle('about-view'" in page            # render switches the mode


def test_model_html_layout_balances_chart_to_the_right_stack():
    """chart-left-stack-right leaves no void under the chart: the left card stretches to the right
    stack's height and the plot is re-rendered at that height (viewBox = pixels, so axis text is not
    stretched). The geometry is accepted in the browser; the balancing mechanism is pinned here.
    """
    base = {'version': 2, 'meta': {'title': 'T', 'mode': 'live'}, 'days': [], 'sections': []}
    page = tool_report_model_html(base)
    assert 'function balanceLayouts()' in page                # the post-render balancing pass
    assert 'align-items:stretch' in page                      # both columns share the row height
    assert 'preserveAspectRatio="none"' in page               # the plot fills its box 1:1 vertically
    assert 'data-left=' in page and 'grid.dataset.fill' in page   # re-render only when the height changes
    assert 'balanceLayouts();' in page                        # render() runs the pass


def test_model_html_right_stack_bars_show_top_five_with_show_all():
    """A bar list in the layout's right stack shows the top 5 with a show-all toggle that expands in
    place, so the stack stays short enough for the chart beside it to balance (no half-screen void).
    """
    base = {'version': 2, 'meta': {'title': 'T', 'mode': 'live'}, 'days': [], 'sections': []}
    page = tool_report_model_html(base)
    assert 'const cap = stacked ? (w.cap || 5) : (w.top || 10);' in page   # top 5 in the stack
    assert 'renderBar(w, sec, days, stacked)' in page         # the stack flag reaches the bar renderer
    assert 'renderWidget(w, sec, days, false, true, prev)' in page  # right-stack widgets render stacked


def test_model_html_narrow_drops_median_and_scrolls_the_table():
    """At narrow width a bar count never wraps (the median suffix hides) and a wide table scrolls
    inside its card instead of clipping a header. The wrapping/scrolling is accepted in the browser.
    """
    base = {'version': 2, 'meta': {'title': 'T', 'mode': 'live'}, 'days': [], 'sections': []}
    page = tool_report_model_html(base)
    assert '<span class="med">' in page                       # the median suffix is its own span
    assert '.med{display:none}' in page                       # ...dropped on narrow widths
    assert '.twrap table{min-width:560px}' in page            # the table keeps columns and scrolls


def test_model_html_neutralizes_double_braces():
    """A double brace in the data is neutralized so it cannot read as an unfilled layout token."""
    model = {'version': 1, 'meta': {'title': 'T', 'mode': 'live'}, 'days': [],
             'sections': [{'id': 's', 'title': '{{weird}}', 'group': '', 'order': 1,
                           'data': {}, 'items': {}, 'widgets': []}]}
    page = tool_report_model_html(model)  # a `{{` in the data must not read as an unfilled token
    assert '{{' not in page and '{\\u007b' in page


def test_cli_roundtrip(tmp_path, capsys):
    data_path, out_path = tmp_path / 'data.json', tmp_path / 'report.html'
    data_path.write_text(json.dumps(_data(), ensure_ascii=False), encoding='utf-8')

    assert _main(['--data', str(data_path), '--out', str(out_path)]) == 0
    assert f'HTML: {out_path}' in capsys.readouterr().out
    assert '{{' not in out_path.read_text(encoding='utf-8')

    assert _main(['--data', str(data_path), '--layout', _mini_layout(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert 'Table' in out and '{{' not in out


def test_cli_model_shape_detected(tmp_path, capsys):
    """The CLI detects a sections-bearing JSON and renders it through the model path."""
    data_path = tmp_path / 'model.json'
    data_path.write_text(json.dumps(TOOL_REPORT_MODEL_EXAMPLE, ensure_ascii=False), encoding='utf-8')
    assert _main(['--data', str(data_path)]) == 0
    out = capsys.readouterr().out
    assert 'data-interval="30d"' in out and '"id":"overview"' in out


def test_cli_bad_input_explained(tmp_path, capsys):
    data_path = tmp_path / 'data.json'
    data_path.write_text(json.dumps(_data(), ensure_ascii=False), encoding='utf-8')

    assert _main([]) == 2
    assert '--data' in capsys.readouterr().err

    broken = tmp_path / 'broken.json'
    broken.write_text('[1, 2]', encoding='utf-8')
    assert _main(['--data', str(broken)]) == 2
    assert 'object' in capsys.readouterr().err

    greedy = tmp_path / 'greedy.html'
    greedy.write_text('{{PROJECT}} {{TAMBOUR}}', encoding='utf-8')
    assert _main(['--data', str(data_path), '--layout', str(greedy)]) == 1
    assert 'TAMBOUR' in capsys.readouterr().err

    assert _main(['--data', str(tmp_path / 'no-file.json')]) == 2
    assert 'not read' in capsys.readouterr().err


def test_cli_example_renders(capsys):
    assert _main(['--example']) == 0
    data = json.loads(capsys.readouterr().out)
    assert {'project', 'days', 'root', 'kpis', 'cards', 'footer'} <= set(data)
    assert [c['title'] for c in data['cards']] == [c['title'] for c in TOOL_REPORT_EXAMPLE['cards']]
    kinds = {key for card in data['cards'] for key in ('rows', 'bars', 'items') if key in card}
    assert kinds == {'rows', 'bars', 'items'}  # the example shows all three kinds of card
    assert '{{' not in tool_report_html(data)
    assert TOOL_REPORT_LAYOUT.endswith('project/report/tool_report.html')


def test_cli_example_model_renders(capsys):
    """--example-model prints the model shape and it renders without unfilled tokens."""
    assert _main(['--example-model']) == 0
    model = json.loads(capsys.readouterr().out)
    assert {'version', 'meta', 'days', 'sections'} <= set(model)
    assert model['sections'][0]['id'] == 'overview'
    assert '{{' not in tool_report_model_html(model)


# ── implementation details ──

def _mini_layout(tmp_path, text: str = MINI_LAYOUT) -> str:
    """A custom layout on the task's disk — checking the explicit `layout`/`--layout` override."""
    path = tmp_path / 'mini.html'
    path.write_text(text, encoding='utf-8')
    return str(path)


def _data(**kwargs) -> dict:
    """A small report of all three kinds of cards; overrides — by named arguments."""
    data = {'project': 'acme', 'days': 7, 'root': '/srv/acme',
            'kpis': [('12', 'searches')],
            'cards': [{'title': 'Table', 'head': ['A', 'B'], 'rows': [['1', '2']]}]}
    return {**data, **kwargs}
