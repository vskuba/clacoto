"""Проверки `tool_cost`: разбор транскриптов, граф и покрытие, фит, арифметика отчета.

Транскрипты синтетические (строки stream-json как их пишет Claude Code), репозиторий —
tmp с парой модулей; git для ловушек заводится настоящий, с одним коммитом-исправлением.
"""
import json
import sqlite3
import subprocess
import zlib
from pathlib import Path

from tool_ import tool_cost as tc


def _ts(sec: int) -> str:
    """ISO-timestamp вида `2026-12-09T00:01:23.000Z` из секунд эпохи."""
    import datetime
    return datetime.datetime.fromtimestamp(sec, datetime.timezone.utc) \
        .strftime('%Y-%m-%dT%H:%M:%S.000Z')


def _assistant(ts, call_id, command) -> str:
    return json.dumps({'type': 'assistant', 'timestamp': ts,
                       'message': {'content': [{'type': 'tool_use', 'id': call_id,
                                                'name': 'Bash',
                                                'input': {'command': command}}]}})


def _user_result(ts, call_id) -> str:
    return json.dumps({'type': 'user', 'timestamp': ts,
                       'message': {'content': [{'type': 'tool_result', 'tool_use_id': call_id,
                                                'content': 'ok'}]}})


def _write_transcript(path: Path, lines: list):
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def _mini_repo(tmp_path: Path) -> Path:
    """Репозиторий с инструментом `ns_.mod`: вход зовет функцию своей и чужой модулей."""
    (tmp_path / 'ns_').mkdir()
    (tmp_path / 'ns_' / 'mod.py').write_text(
        '"""Инструмент."""\n'
        'import json\n'
        'from ns_ import dep\n'
        'try:\n'
        '    import heavy_\n'
        'except ImportError:\n'
        '    heavy_ = None\n'
        '\n'
        'def main():\n'
        '    if json.dumps({}):\n'
        '        return helper()\n'
        '\n'
        'def helper():\n'
        '    for i in range(2):\n'
        '        x = 1 if i else 0\n'
        '    return dep.dep_work(x)\n',
        encoding='utf-8')
    (tmp_path / 'ns_' / 'dep.py').write_text(
        '"""Зависимость."""\n'
        'import os\n'
        '\n'
        'def dep_work(value):\n'
        '    return os.sep and value\n',
        encoding='utf-8')
    return tmp_path


# ------------------------------------------------------------------ разбор команды


def test_detect_ai_and_new_layout():
    repo = '/unused'
    assert ('tool_.tool_find', {''}) in tc.tool_cost_detect('bin/project_ai find логир', repo)
    assert ('tool_.tool_find', {''}) in tc.tool_cost_detect(
        'project_ai/bin/project_ai find что', repo)
    # диспетчерский вызов без адреса модуля — шаг-инструмент, а не модуль репозитория.
    assert ('bin:db', {''}) in tc.tool_cost_detect('bin/project_ai db --sql "select 1"', repo)


def test_detect_python_m_and_from_import_with_repo(tmp_path):
    repo = _mini_repo(tmp_path)
    cmd = 'PYTHONPATH=py_modules python3 -m ns_.mod --env dev'
    assert tc.tool_cost_detect(cmd, str(repo)) == [('ns_.mod', {''})]
    # stdlib мимо: файл модуля ищется в репозитории.
    assert tc.tool_cost_detect('python3 -m json.tool f.json', str(repo)) == []
    # тело `python -c` режется разделителями — импорт ловится и в куске без слова python.
    cmd = ("python3 -c \"import sys; sys.path.insert(0,'py_modules'); "
           "from ns_.mod import helper; print(helper())\"")
    assert tc.tool_cost_detect(cmd, str(repo)) == [('ns_.mod', {'helper'})]
    # `git commit -m ...` не инструмент.
    assert tc.tool_cost_detect('git commit -m project_fix', str(repo)) == []


def test_detect_step_with_two_tools_shares_step():
    calls = tc.tool_cost_detect('bin/project_ai find а && bin/project_ai find б', '')
    assert calls == [('tool_.tool_find', {''})]


# ------------------------------------------------------------------ транскрипт


def test_parse_timing_measured_and_fallback(tmp_path):
    p = tmp_path / 'run.jsonl'
    _write_transcript(p, [
        json.dumps({'type': 'system', 'subtype': 'init', 'cwd': str(tmp_path),
                    'session_id': 's1', 'timestamp': _ts(100)}),
        # tool_use без timestamp — началом шага служит последний видимый timestamp.
        _assistant(None, 'c1', 'bin/project_ai find раз'),
        _user_result(_ts(105), 'c1'),
        _assistant(_ts(110), 'c2', 'python3 -m json.tool'),
        _user_result(_ts(112), 'c2'),
        json.dumps({'type': 'result', 'duration_ms': 176097, 'timestamp': _ts(200)}),
    ])
    runs = tc.tool_cost_parse([str(p)])
    assert runs[0]['measured_s'] == 176.1 and runs[0]['session'] == 's1'
    assert runs[0]['cwd'] == str(tmp_path)
    assert [s['seconds'] for s in runs[0]['steps']] == [5.0, 2.0]


def test_parse_empty_and_junk(tmp_path):
    p = tmp_path / 'w2.jsonl'
    p.write_text('не json\n\n' + json.dumps({'type': 'result', 'duration_ms': 500}) + '\n',
                 encoding='utf-8')
    runs = tc.tool_cost_parse([str(p)])
    assert runs[0]['measured_s'] == 0.5 and runs[0]['steps'] == []


# ------------------------------------------------------------------ выполненный код


def test_graph_static_skips_optional_import(tmp_path):
    repo = _mini_repo(tmp_path)
    cx = tc.tool_cost_complexity('ns_.mod', str(repo), [''], None, blame=False)
    files = set(cx['files'])
    assert files == {'ns_/mod.py', 'ns_/dep.py'}  # heavy_ под try/ImportError — мимо
    assert cx['source'] == 'static'
    assert cx['points'] == (tc.TOOL_COST_W_LINE * cx['lines']
                            + tc.TOOL_COST_W_BRANCH * cx['branches']
                            + tc.TOOL_COST_W_INTEGRATION * len(cx['integrations']))
    # вход по названной функции: без main тело main в граф не идет.
    cx2 = tc.tool_cost_complexity('ns_.mod', str(repo), ['helper'], None, blame=False)
    assert cx2['lines'] < cx['lines']


def test_coverage_json_and_sqlite(tmp_path):
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'coverage.json').write_text(json.dumps(
        {'files': {'/opt/py_modules/ns_/mod.py': {'executed_lines': [1, 2, 3, 8, 9]}}}),
        encoding='utf-8')
    con = sqlite3.connect(run / '.coverage')
    con.execute('CREATE TABLE file (id INTEGER PRIMARY KEY, path TEXT)')
    con.execute('CREATE TABLE context (file_id INTEGER, line_bits BLOB)')
    con.execute('INSERT INTO file VALUES (1, ?)', ('/x/ns_/dep.py',))
    con.execute('INSERT INTO context VALUES (1, ?)',
                (b'CTR_' + zlib.compress(b'1-2,4'),))
    con.commit()
    con.close()
    cov = tc.tool_cost_coverage([str(run)])
    assert cov == {'ns_/mod.py': [1, 2, 3, 8, 9], 'ns_/dep.py': [1, 2, 4]}
    repo = _mini_repo(tmp_path)
    ex = tc.tool_cost_exercised('ns_.mod', str(repo), [''], cov)
    assert ex['source'] in ('mixed', 'coverage')
    assert ex['files'].get('ns_/dep.py') == [1, 2, 4]  # покрытие важнее статики


# ------------------------------------------------------------------ ловушки по blame


def test_pitfalls_from_fix_commit(tmp_path):
    repo = _mini_repo(tmp_path)
    git = lambda *a: subprocess.run(('git', '-C', str(repo)) + a, capture_output=True,
                                    check=True)
    git('init', '-q', '-b', 'main')
    git('add', '-A')
    git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'починили падение на пустом входе')
    cx = tc.tool_cost_complexity('ns_.mod', str(repo), [''], None, blame=True)
    assert cx['pitfalls'] > 0
    # без blame ловушек нет, и points меньше ровно на их вклад.
    cx2 = tc.tool_cost_complexity('ns_.mod', str(repo), [''], None, blame=False)
    assert cx['points'] - cx2['points'] == tc.TOOL_COST_W_PITFALL * cx['pitfalls']


# ------------------------------------------------------------------ калибровка


def test_fit_through_origin_and_load(tmp_path):
    fit = tc.tool_cost_fit([{'tool': 'a', 'complexity': 10, 'minutes': 4},
                            {'tool': 'b', 'complexity': 5, 'minutes': 1.5}])
    assert fit['k'] == round((10 * 4 + 5 * 1.5) / (100 + 25), 4)  # Σ c·m / Σ c²
    assert all(abs(r['minutes'] - fit['k'] * r['complexity'] - r['residual']) < 1e-9
               for r in fit['rows'])
    assert tc.tool_cost_fit([])['k'] == 0.0
    p = tmp_path / 'cal.json'
    p.write_text(json.dumps({'k': 0.4, 'rms': 0.1}), encoding='utf-8')
    assert tc.tool_cost_load_calibration(str(p))['k'] == 0.4
    assert tc.tool_cost_load_calibration(str(tmp_path / 'нет.json')) == {}


# ------------------------------------------------------------------ отчет


def test_report_arithmetic_and_text(tmp_path):
    repo = _mini_repo(tmp_path)
    run = tmp_path / 'r'
    run.mkdir()
    p = run / 'run.jsonl'
    _write_transcript(p, [
        json.dumps({'type': 'system', 'subtype': 'init', 'cwd': str(run), 'timestamp': _ts(100)}),
        _assistant(_ts(100), 'c1', 'python3 -m ns_.mod'),
        _user_result(_ts(106), 'c1'),
        _assistant(_ts(110), 'c2', 'echo не-инструмент'),
        _user_result(_ts(120), 'c2'),
        json.dumps({'type': 'result', 'duration_ms': 130000}),
    ])
    uncal = tc.tool_cost_run_report([str(p)], str(repo), {}, blame=False)
    assert not uncal['calibrated']
    assert 'коэффициент не откалиброван' in tc.tool_cost_text(uncal)
    row = uncal['runs'][0]['tools'][0]
    assert row['tool'] == 'ns_.mod' and row['seconds'] == 6.0

    rep = tc.tool_cost_run_report([str(p)], str(repo), {'k': 0.5}, blame=False)
    r0 = rep['runs'][0]
    # 130 с замера − 6 с шага инструмента + минуты создания (k·пункты) в секундах.
    assert r0['without_tools_s'] == round(130.0 - 6.0 + 0.5 * row['points'] * 60, 1)
    assert 'создание ≈' in tc.tool_cost_text(rep)


def test_main_cli_fit_and_report(tmp_path, capsys):
    repo = _mini_repo(tmp_path)
    cal = tmp_path / 'cal.json'
    cal.write_text(json.dumps([{'tool': 'ns_.mod', 'complexity': 10, 'minutes': 2}]),
                   encoding='utf-8')
    assert tc.main(['fit', str(cal)]) == 0
    assert 'k = 0.2' in capsys.readouterr().out
    assert tc.main(['fit', str(tmp_path / 'нет')]) == 2
    capsys.readouterr()

    p = tmp_path / 'run.jsonl'
    _write_transcript(p, [
        _assistant(_ts(100), 'c1', 'python3 -m ns_.mod'),
        _user_result(_ts(101), 'c1'),
        json.dumps({'type': 'result', 'duration_ms': 1000}),
    ])
    assert tc.main([str(p), '--repo', str(repo), '--no-blame', '--json']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['calibrated'] is False and report['runs'][0]['tools'][0]['tool'] == 'ns_.mod'
