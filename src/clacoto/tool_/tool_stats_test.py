"""Tests for the statistics engine: collection from synthetic journals, scopes and the three report forms."""
import json
import os
import time

from clacoto.tool_.tool_stats import (_main, tool_stats_collect, tool_stats_html, tool_stats_report)

# The tests' "now": fixed, so report dates do not depend on the minute of the run.
NOW = time.time()


def _write(tmp_path, name, rows):
    path = str(tmp_path / name)
    with open(path, 'w', encoding='utf-8') as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
    return path


def _journals(tmp_path):
    """Three journals of one small project: two events in scope and two foreign ones."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'find', 'project': 'tool_find_steps', 'session': 's1',
         'cwd': '', 'query': 'статистика инструментов',
         'hits': ['clacoto.tool_.tool_stats', 'clacoto.tool_.tool_usage'], 'n': 2, 'weak': False},
        {'t': NOW - 3500, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_stats', 'rc': 0, 'sec': 1.2},
        {'t': NOW - 7200, 'kind': 'find', 'project': 'tool_find', 'session': 's2',
         'cwd': str(tmp_path / 'proj'), 'query': 'нет такого модуля xyz',
         'hits': [], 'n': 0, 'weak': True},
        {'t': NOW - 86400 * 3, 'kind': 'run', 'project': 'другой', 'session': 's9',
         'cwd': '/home/x/other', 'name': 'other_.thing', 'rc': 0},
    ])
    recipes = _write(tmp_path, 'recipes.jsonl', [
        {'t': NOW - 3600, 'session': 's1', 'cwd': str(tmp_path / 'proj'), 'kind': 'chain',
         'query': 'статистика инструментов',
         'steps': [{'text': 'статистика инструментов', 'lexical': 'clacoto.tool_.tool_stats'}],
         'saved_recipe': {'title': 'Отчёт по инструментам', 'similarity': 0.9}},
    ])
    missing = _write(tmp_path, 'missing.jsonl', [
        {'t': NOW - 7200, 'session': 's2', 'project': 'proj', 'cwd': str(tmp_path / 'proj'),
         'query': 'нет такого модуля xyz', 'step': 'Нет такого модуля XYZ',
         'lexical': 'clacoto.tool_.tool_find', 'reranker': None, 'reranker_score': None,
         'context': 'а что тут есть?'},
    ])
    return usage, recipes, missing


CATALOG = [
    {'kind': 'func', 'where': 'src/clacoto/tool_/tool_stats.py', 'name': 'tool_stats_collect', 'summary': 'сбор'},
    {'kind': 'func', 'where': 'src/clacoto/tool_/tool_usage.py', 'name': 'tool_usage_load', 'summary': 'чтение'},
    {'kind': 'func', 'where': 'src/clacoto/tool_/tool_stats_test.py', 'name': 'test_x', 'summary': 'тест'},
    {'kind': 'topic', 'where': 't.md', 'name': 'x', 'summary': ''},
]


def _collect(tmp_path, **kwargs):
    usage, recipes, missing = _journals(tmp_path)
    kwargs.setdefault('days', 7)
    kwargs.setdefault('root', str(tmp_path / 'proj'))
    kwargs.setdefault('now', NOW)
    kwargs.setdefault('usage_path', usage)
    kwargs.setdefault('recipes_path', recipes)
    kwargs.setdefault('missing_path', missing)
    kwargs.setdefault('catalog', CATALOG)
    return tool_stats_collect(**kwargs)


def test_collect_totals(tmp_path):
    data = _collect(tmp_path)
    totals = data['totals']
    # the foreign find/run pair (different cwd and label) does not get into scope
    assert totals['searches'] == 2 and totals['runs'] == 1 and totals['sessions'] == 2
    assert totals['catalog'] == 2 and totals['catalog_used'] == 1  # tool_stats launched, tool_usage — not
    assert totals['recipes_shown'] == 1 and totals['miss_events'] == 1 and totals['miss_groups'] == 1
    assert totals['searches_followed'] == 1  # after the search tool_.tool_stats was launched in the window


def test_collect_scoping_by_session(tmp_path):
    # a search event without cwd and without a session folder is attributed by label only; with a session — by the map
    data = _collect(tmp_path)
    assert data['project'] == 'proj'
    names = {r['name'] for r in data['tools']}
    assert 'clacoto.tool_.tool_stats' in names and 'other_.thing' not in names


def test_collect_tools_shown_not_run(tmp_path):
    data = _collect(tmp_path)
    rows = {r['name']: r for r in data['tools']}
    assert rows['clacoto.tool_.tool_stats']['shown_not_run'] is False
    assert rows['clacoto.tool_.tool_usage']['shown_not_run'] is True  # shown in search, but not launched
    assert rows['clacoto.tool_.tool_stats']['last']  # last-run date is set


def test_collect_weak_and_recipes_and_misses(tmp_path):
    data = _collect(tmp_path)
    assert any(r['query'] == 'нет такого модуля xyz' for r in data['weak'])
    recipe = data['recipes'][0]
    assert recipe['shown'] == 1 and recipe['saved'] == 1 and recipe['why'] == 'Отчёт по инструментам'
    miss = data['misses'][0]
    assert miss['count'] == 1 and miss['project'] == 'proj' and miss['sessions'] == 1
    assert len(data['daily']) == 7 and sum(d['searches'] for d in data['daily']) == 2


def test_report_headers(tmp_path):
    report = tool_stats_report(_collect(tmp_path))
    for header in ('## Statistics', '## Tools', '## Recipes', '## Not found', '## By day'):
        assert header in report, header
    assert 'Catalog: 2 functions' in report


def test_html_selfcontained(tmp_path):
    page = tool_stats_html(_collect(tmp_path))
    assert page.startswith('<!doctype html>') and 'prefers-color-scheme: dark' in page
    assert 'http://' not in page and 'https://' not in page  # no external libraries and CDN
    assert 'clacoto.tool_.tool_stats' in page


def test_html_layout_template(tmp_path):
    """Layout comes from the in-repository template: file in place, tokens filled, sections intact."""
    import os
    from clacoto.tool_ import tool_stats as module
    layout = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(module.__file__))),
                          'project_', 'report', 'tool_report.html')
    assert os.path.isfile(layout), layout
    page = tool_stats_html(_collect(tmp_path))
    assert '{{' not in page  # there are no unfilled tokens
    for title in ('Statistics', 'Tools', 'By day'):
        assert f'<h2>{title}</h2>' in page, title
    assert 'class="kpi"' in page and '@media print' in page
    assert 'Tool usage stats for the project' in page
    assert page.count('href="#sec-') == page.count('<section class="card"')  # the menu leads to every section
    import re
    assert re.search(r'\d{2}\.\d{2}\.\d{4} – \d{2}\.\d{2}\.\d{4}', page)  # window period in the title line


def test_html_escapes_queries(tmp_path):
    data = _collect(tmp_path)
    data['weak'].append({'count': 1, 'query': '<script>alert(1)</script>', 'offered': ''})
    page = tool_stats_html(data)
    assert '<script>alert(1)</script>' not in page and '&lt;script&gt;' in page


def test_main_json_and_files(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_collect',
                        lambda **kw: _collect(tmp_path, days=kw.get('days', 7)))
    assert _main(['--days', '3', '--json']) == 0
    data = json.loads(capsys.readouterr().out)
    assert data['days'] == 3 and data['totals']['catalog'] == 2
    html_path = str(tmp_path / 'out.html')
    assert _main(['--html', html_path]) == 0
    assert '<!doctype html>' in open(html_path, encoding='utf-8').read()


def test_main_pdf_prints(tmp_path, monkeypatch, capsys):
    calls = []

    def fake_pdf(html_path, out_pdf, chrome=None, timeout_s=30):
        calls.append((html_path, out_pdf))
        with open(out_pdf, 'w') as out:
            out.write('%PDF-1.4 fake')

    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_collect',
                        lambda **kw: _collect(tmp_path, days=kw.get('days', 7)))
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_pdf', fake_pdf)
    out_pdf = str(tmp_path / 'out.pdf')
    assert _main(['--pdf', out_pdf]) == 0
    printed = capsys.readouterr().out
    assert f'PDF: {out_pdf}' in printed and calls and os.path.isfile(out_pdf)


def test_session_cwds_transcript_fallback(tmp_path, monkeypatch):
    # a session without a recipe-journal record is filled by transcript slugs
    monkeypatch.setattr('clacoto.tool_.tool_stats.claude_session_transcript_cwd',
                        lambda sid: str(tmp_path / 'proj') if sid == 'sX' else '')
    import clacoto.tool_.tool_stats as mod
    mod._tool_stats_session_cache.clear()
    cwds = mod._tool_stats_session_cwds({'session': 'sX', 'kind': 'run'}, str(tmp_path / 'r.jsonl'))
    assert cwds['sX'] == str(tmp_path / 'proj')
    mod._tool_stats_session_cache.clear()


def test_reports_dir_env_local_and_default(tmp_path, monkeypatch):
    # without the variable — .clacoto/report inside the root; .env.local and the environment override
    from clacoto.tool_.tool_stats import tool_stats_reports_dir
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('TOOL_STATS_REPORTS_DIR', raising=False)
    # a repository without `.clacoto` — goes to ~/.cache, no layout folder is created
    assert tool_stats_reports_dir().startswith(os.path.expanduser(f'~{os.sep}.cache'
                                                                  f'{os.sep}clacoto{os.sep}report'))
    assert not (tmp_path / '.clacoto').exists()
    (tmp_path / '.clacoto').mkdir()
    assert tool_stats_reports_dir() == os.path.join(str(tmp_path), '.clacoto', 'report')
    (tmp_path / '.env.local').write_text('TOOL_STATS_REPORTS_DIR="reports/hist"\n', encoding='utf-8')
    assert tool_stats_reports_dir() == os.path.join(str(tmp_path), 'reports', 'hist')
    monkeypatch.setenv('TOOL_STATS_REPORTS_DIR', str(tmp_path / 'envdir'))
    assert tool_stats_reports_dir() == str(tmp_path / 'envdir')


def test_recipes_chain_marks(tmp_path):
    """Tool chain next to the recipe: hook colors in HTML and marks in markdown."""
    data = _collect(tmp_path)
    data['recipes'][0]['chain'] = [{'text': 'шаг', 'lexical': 'aaa', 'reranker': 'bbb',
                                    'reranker_score': 0.9}]
    page = tool_stats_html(data)
    assert 'class="chain"' in page and 'tool-y' in page and 'ck-y' in page and 'tool-g' in page
    report = tool_stats_report(data)
    assert 'Tool chain' in report and 'aaa ✓ → bbb ✓' in report