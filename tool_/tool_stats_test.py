"""Тесты движка статистики: сбор по вымышленным журналам, области видимости и трёх форм отчёта."""
import json
import os
import time

from tool_.tool_stats import (_main, tool_stats_collect, tool_stats_html, tool_stats_report)

# «Сейчас» тестов: фиксированное, чтобы даты в отчёте не зависели от минуты прогона.
NOW = time.time()


def _write(tmp_path, name, rows):
    path = str(tmp_path / name)
    with open(path, 'w', encoding='utf-8') as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
    return path


def _journals(tmp_path):
    """Три журнала одного маленького проекта: два события в области видимости и два чужих."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'find', 'project': 'tool_find_steps', 'session': 's1',
         'cwd': '', 'query': 'статистика инструментов',
         'hits': ['tool_.tool_stats', 'tool_.tool_usage'], 'n': 2, 'weak': False},
        {'t': NOW - 3500, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'tool_.tool_stats', 'rc': 0, 'sec': 1.2},
        {'t': NOW - 7200, 'kind': 'find', 'project': 'tool_find', 'session': 's2',
         'cwd': str(tmp_path / 'proj'), 'query': 'нет такого модуля xyz',
         'hits': [], 'n': 0, 'weak': True},
        {'t': NOW - 86400 * 3, 'kind': 'run', 'project': 'другой', 'session': 's9',
         'cwd': '/home/x/other', 'name': 'other_.thing', 'rc': 0},
    ])
    recipes = _write(tmp_path, 'recipes.jsonl', [
        {'t': NOW - 3600, 'session': 's1', 'cwd': str(tmp_path / 'proj'), 'kind': 'chain',
         'query': 'статистика инструментов',
         'steps': [{'text': 'статистика инструментов', 'lexical': 'tool_.tool_stats'}],
         'saved_recipe': {'title': 'Отчёт по инструментам', 'similarity': 0.9}},
    ])
    missing = _write(tmp_path, 'missing.jsonl', [
        {'t': NOW - 7200, 'session': 's2', 'project': 'proj', 'cwd': str(tmp_path / 'proj'),
         'query': 'нет такого модуля xyz', 'step': 'Нет такого модуля XYZ',
         'lexical': 'tool_.tool_find', 'reranker': None, 'reranker_score': None,
         'context': 'а что тут есть?'},
    ])
    return usage, recipes, missing


CATALOG = [
    {'kind': 'func', 'where': 'tool_/tool_stats.py', 'name': 'tool_stats_collect', 'summary': 'сбор'},
    {'kind': 'func', 'where': 'tool_/tool_usage.py', 'name': 'tool_usage_load', 'summary': 'чтение'},
    {'kind': 'func', 'where': 'tool_/tool_stats_test.py', 'name': 'test_x', 'summary': 'тест'},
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
    # чужая пара find/run (другой cwd и другая метка) в область видимости не попала
    assert totals['searches'] == 2 and totals['runs'] == 1 and totals['sessions'] == 2
    assert totals['catalog'] == 2 and totals['catalog_used'] == 1  # tool_stats запущен, tool_usage — нет
    assert totals['recipes_shown'] == 1 and totals['miss_events'] == 1 and totals['miss_groups'] == 1
    assert totals['searches_followed'] == 1  # после поиска tool_.tool_stats запущен в окне


def test_collect_scoping_by_session(tmp_path):
    # событие поиска без cwd и без сессии-папки причисляется только меткой; с сессией — картой
    data = _collect(tmp_path)
    assert data['project'] == 'proj'
    names = {r['name'] for r in data['tools']}
    assert 'tool_.tool_stats' in names and 'other_.thing' not in names


def test_collect_tools_shown_not_run(tmp_path):
    data = _collect(tmp_path)
    rows = {r['name']: r for r in data['tools']}
    assert rows['tool_.tool_stats']['shown_not_run'] is False
    assert rows['tool_.tool_usage']['shown_not_run'] is True  # показан в поиске, но не запущен
    assert rows['tool_.tool_stats']['last']  # дата последнего запуска проставлена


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
    for header in ('## Статистика', '## Инструменты', '## Рецепты', '## Не найдено', '## По дням'):
        assert header in report, header
    assert 'Опись: 2 функций' in report


def test_html_selfcontained(tmp_path):
    page = tool_stats_html(_collect(tmp_path))
    assert page.startswith('<!doctype html>') and 'prefers-color-scheme: dark' in page
    assert 'http://' not in page and 'https://' not in page  # никаких внешних библиотек и CDN
    assert 'tool_.tool_stats' in page


def test_html_layout_template(tmp_path):
    """Вёрстка берётся из макета в репозитории: файл на месте, токены заполнены, разделы целы."""
    import os
    from tool_ import tool_stats as module
    layout = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(module.__file__))),
                          'project_', 'report', 'tool_report.html')
    assert os.path.isfile(layout), layout
    page = tool_stats_html(_collect(tmp_path))
    assert '{{' not in page  # незаполненных токенов не бывает
    for title in ('Статистика', 'Инструменты', 'По дням'):
        assert f'<h2>{title}</h2>' in page, title
    assert 'class="kpi"' in page and '@media print' in page
    assert 'Статистика использования инструментов на проекте' in page
    assert page.count('href="#sec-') == page.count('<section class="card"')  # меню ведёт на каждый раздел
    import re
    assert re.search(r'\d{2}\.\d{2}\.\d{4} – \d{2}\.\d{2}\.\d{4}', page)  # период окна в строке заголовка


def test_html_escapes_queries(tmp_path):
    data = _collect(tmp_path)
    data['weak'].append({'count': 1, 'query': '<script>alert(1)</script>', 'offered': ''})
    page = tool_stats_html(data)
    assert '<script>alert(1)</script>' not in page and '&lt;script&gt;' in page


def test_main_json_and_files(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr('tool_.tool_stats.tool_stats_collect',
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

    monkeypatch.setattr('tool_.tool_stats.tool_stats_collect',
                        lambda **kw: _collect(tmp_path, days=kw.get('days', 7)))
    monkeypatch.setattr('tool_.tool_stats._tool_stats_pdf', fake_pdf)
    out_pdf = str(tmp_path / 'out.pdf')
    assert _main(['--pdf', out_pdf]) == 0
    printed = capsys.readouterr().out
    assert f'PDF: {out_pdf}' in printed and calls and os.path.isfile(out_pdf)


def test_session_cwds_transcript_fallback(tmp_path, monkeypatch):
    # сессия без записи в журнале рецептов докартовывается слагами транскриптов
    monkeypatch.setattr('tool_.tool_stats.claude_session_transcript_cwd',
                        lambda sid: str(tmp_path / 'proj') if sid == 'sX' else '')
    import tool_.tool_stats as mod
    mod._tool_stats_session_cache.clear()
    cwds = mod._tool_stats_session_cwds({'session': 'sX', 'kind': 'run'}, str(tmp_path / 'r.jsonl'))
    assert cwds['sX'] == str(tmp_path / 'proj')
    mod._tool_stats_session_cache.clear()


def test_reports_dir_env_local_and_default(tmp_path, monkeypatch):
    # без переменной — .clacoto/report внутри корня; .env.local и окружение переопределяют
    from tool_.tool_stats import tool_stats_reports_dir
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('TOOL_STATS_REPORTS_DIR', raising=False)
    # репозиторий без `.clacoto` — в ~/.cache, папку раскладки не заводим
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
    """Цепочка инструментов рядом с рецептом: расцветка хука в HTML и знаки в markdown."""
    data = _collect(tmp_path)
    data['recipes'][0]['chain'] = [{'text': 'шаг', 'lexical': 'aaa', 'reranker': 'bbb',
                                    'reranker_score': 0.9}]
    page = tool_stats_html(data)
    assert 'class="chain"' in page and 'tool-y' in page and 'ck-y' in page and 'tool-g' in page
    report = tool_stats_report(data)
    assert 'Цепочка инструментов' in report and 'aaa ✓ → bbb ✓' in report