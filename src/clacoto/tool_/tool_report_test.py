"""Tests of the "data → HTML" engine: token substitution, escaping, skipping empty cards,
bar scaling, layout failures and a CLI round trip over a temporary JSON (no live HTTP needed)."""
import json
import re

import pytest

from clacoto.tool_.tool_report import (TOOL_REPORT_EXAMPLE, TOOL_REPORT_LAYOUT, _main,
                               tool_report_fill, tool_report_html)

# Mini layout: the same tokens the engine knows, and nothing extra.
MINI_LAYOUT = ('<html><body><h1>{{PROJECT}}: {{DAYS}}</h1><p>{{ROOT}} · {{GENERATED}}</p>'
               '<div>{{KPI_TILES}}</div>{{CARDS}}<footer>{{FOOTER}}</footer></body></html>')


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
    assert 'class="kpi"' in page and '<h2>Таблица</h2>' in page
    assert 'http://' not in page and 'https://' not in page  # the page is self-contained


def test_html_escapes_every_cell():
    page = tool_report_html(_data(
        project='<b>проект</b>', root='a&b',
        cards=[{'title': 'Т', 'head': ['<i>'], 'rows': [['<script>x</script>', '«&»']]},
               {'title': 'С', 'items': ['<li>вложенный</li>']}]))
    assert '<script>' not in page and '<i>' not in page
    assert '&lt;script&gt;x&lt;/script&gt;' in page and '&lt;b&gt;проект&lt;/b&gt;' in page
    assert '&amp;' in page


def test_html_skips_empty_cards():
    page = tool_report_html(_data(cards=[
        {'title': 'Без строк', 'head': ['А'], 'rows': []},
        {'title': 'Без полос', 'bars': []},
        {'title': 'Без пунктов', 'items': []},
        {'title': 'Живая', 'rows': [['1']]}]))
    assert 'Без строк' not in page and 'Без полос' not in page and 'Без пунктов' not in page
    assert '<h2>Живая</h2>' in page


def test_html_bars_scaled_to_max():
    page = tool_report_html(_data(cards=[{'title': 'По дням', 'bars': [
        {'date': '2026-12-01', 'value': 10, 'label': '7+3'},
        {'date': '2026-12-02', 'value': 5, 'label': '5+0'},
        {'date': '2026-12-03', 'value': 0, 'label': '0'}]}]))
    assert re.findall(r'style="width:(\d+)%', page) == ['100', '50', '0']
    assert '2026-12-02' in page and '7+3' in page


def test_html_zero_bars_do_not_divide_by_zero():
    assert 'width:0%' in tool_report_html(_data(cards=[{'title': 'Тишина',
                                                        'bars': [{'date': 'д', 'value': 0}]}]))


def test_html_missing_layout_raises(tmp_path):
    with pytest.raises(ValueError, match='no report layout at'):
        tool_report_html(_data(), layout=str(tmp_path / 'нет-такого.html'))


def test_html_custom_layout(tmp_path):
    page = tool_report_html(_data(), layout=_mini_layout(tmp_path))
    assert page.startswith('<html>') and 'acme: 7' in page and '/srv/acme' in page


def test_html_defaults_generated_and_footer():
    page = tool_report_html({'project': 'p', 'days': 1, 'root': '/'})
    assert re.search(r'gathered \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}', page)
    assert 'clacoto.tool_.tool_report' in page and 'class="card"' not in page


def test_html_bad_card_raises():
    with pytest.raises(ValueError, match='rows/bars/items'):
        tool_report_html(_data(cards=[{'title': 'Пусто'}]))
    with pytest.raises(ValueError, match='without a number'):
        tool_report_html(_data(cards=[{'title': 'Полосы',
                                       'bars': [{'date': 'д', 'value': 'много'}]}]))


def test_cli_roundtrip(tmp_path, capsys):
    data_path, out_path = tmp_path / 'data.json', tmp_path / 'report.html'
    data_path.write_text(json.dumps(_data(), ensure_ascii=False), encoding='utf-8')

    assert _main(['--data', str(data_path), '--out', str(out_path)]) == 0
    assert f'HTML: {out_path}' in capsys.readouterr().out
    assert '{{' not in out_path.read_text(encoding='utf-8')

    assert _main(['--data', str(data_path), '--layout', _mini_layout(tmp_path)]) == 0
    assert '<h2>Таблица</h2>' in capsys.readouterr().out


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

    assert _main(['--data', str(tmp_path / 'нет-файла.json')]) == 2
    assert 'not read' in capsys.readouterr().err


def test_cli_example_renders(capsys):
    assert _main(['--example']) == 0
    data = json.loads(capsys.readouterr().out)
    assert {'project', 'days', 'root', 'kpis', 'cards', 'footer'} <= set(data)
    assert [c['title'] for c in data['cards']] == [c['title'] for c in TOOL_REPORT_EXAMPLE['cards']]
    kinds = {key for card in data['cards'] for key in ('rows', 'bars', 'items') if key in card}
    assert kinds == {'rows', 'bars', 'items'}  # the example shows all three kinds of card
    assert '{{' not in tool_report_html(data)
    assert TOOL_REPORT_LAYOUT.endswith('project_/report/tool_report.html')


# ── implementation details ──

def _mini_layout(tmp_path, text: str = MINI_LAYOUT) -> str:
    """A custom layout on the task's disk — checking the explicit `layout`/`--layout` override."""
    path = tmp_path / 'mini.html'
    path.write_text(text, encoding='utf-8')
    return str(path)


def _data(**kwargs) -> dict:
    """A small report of all three kinds of cards; overrides — by named arguments."""
    data = {'project': 'acme', 'days': 7, 'root': '/srv/acme',
            'kpis': [('12', 'поисков')],
            'cards': [{'title': 'Таблица', 'head': ['А', 'Б'], 'rows': [['1', '2']]}]}
    return {**data, **kwargs}
