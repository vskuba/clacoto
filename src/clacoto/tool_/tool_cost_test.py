"""Checks for `tool_cost`: transcript parsing, graph and coverage, fit, report arithmetic.

Transcripts are synthetic (stream-json lines as Claude Code writes them), the repository —
a tmp with a pair of modules; git for traps is real, with one fix commit.
"""
import json
import sqlite3
import subprocess
import zlib
from pathlib import Path

from clacoto.tool_ import tool_cost as tc


# ------------------------------------------------------------------ command parsing


def test_detect_ai_and_new_layout():
    repo = '/unused'
    assert ('clacoto.tool_.tool_find', {''}) in tc.tool_cost_detect('bin/project_ai find logs', repo)
    assert ('clacoto.tool_.tool_find', {''}) in tc.tool_cost_detect(
        'cct find what', repo)
    # a dispatcher call without a module address is a tool step, not a repository module.
    assert ('bin:db', {''}) in tc.tool_cost_detect('bin/project_ai db --sql "select 1"', repo)


def test_detect_python_m_and_from_import_with_repo(tmp_path):
    repo = _mini_repo(tmp_path)
    cmd = 'PYTHONPATH=clacoto python3 -m ns_.mod --env dev'
    assert tc.tool_cost_detect(cmd, str(repo)) == [('ns_.mod', {''})]
    # stdlib skipped: the module file is searched in the repository.
    assert tc.tool_cost_detect('python3 -m json.tool f.json', str(repo)) == []
    # the `python -c` body is cut by separators — the import is caught even in a piece without the word python.
    cmd = ("python3 -c \"import sys; sys.path.insert(0,'clacoto'); "
           "from ns_.mod import helper; print(helper())\"")
    assert tc.tool_cost_detect(cmd, str(repo)) == [('ns_.mod', {'helper'})]
    # `git commit -m ...` is not a tool.
    assert tc.tool_cost_detect('git commit -m project_fix', str(repo)) == []


def test_detect_step_with_two_tools_shares_step():
    calls = tc.tool_cost_detect('bin/project_ai find a && bin/project_ai find b', '')
    assert calls == [('clacoto.tool_.tool_find', {''})]


# ------------------------------------------------------------------ transcript


def test_parse_timing_measured_and_fallback(tmp_path):
    p = tmp_path / 'run.jsonl'
    _write_transcript(p, [
        json.dumps({'type': 'system', 'subtype': 'init', 'cwd': str(tmp_path),
                    'session_id': 's1', 'timestamp': _ts(100)}),
        # a tool_use without a timestamp — the step starts at the last visible timestamp.
        _assistant(None, 'c1', 'bin/project_ai find one'),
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
    p.write_text('not json\n\n' + json.dumps({'type': 'result', 'duration_ms': 500}) + '\n',
                 encoding='utf-8')
    runs = tc.tool_cost_parse([str(p)])
    assert runs[0]['measured_s'] == 0.5 and runs[0]['steps'] == []


# ------------------------------------------------------------------ executed code


def test_graph_static_skips_optional_import(tmp_path):
    repo = _mini_repo(tmp_path)
    cx = tc.tool_cost_complexity('ns_.mod', str(repo), [''], None, blame=False)
    files = set(cx['files'])
    assert files == {'ns_/mod.py', 'ns_/dep.py'}  # heavy_ under try/ImportError — skipped
    assert cx['source'] == 'static'
    assert cx['points'] == (tc.TOOL_COST_W_LINE * cx['lines']
                            + tc.TOOL_COST_W_BRANCH * cx['branches']
                            + tc.TOOL_COST_W_INTEGRATION * len(cx['integrations']))
    # entry by a named function: without main the main body does not enter the graph.
    cx2 = tc.tool_cost_complexity('ns_.mod', str(repo), ['helper'], None, blame=False)
    assert cx2['lines'] < cx['lines']


def test_coverage_json_and_sqlite(tmp_path):
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'coverage.json').write_text(json.dumps(
        {'files': {'/opt/clacoto/ns_/mod.py': {'executed_lines': [1, 2, 3, 8, 9]}}}),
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
    assert ex['files'].get('ns_/dep.py') == [1, 2, 4]  # coverage outranks statics


# ------------------------------------------------------------------ traps by blame


def test_pitfalls_from_fix_commit(tmp_path):
    repo = _mini_repo(tmp_path)
    git = lambda *a: subprocess.run(('git', '-C', str(repo)) + a, capture_output=True,
                                    check=True)
    git('init', '-q', '-b', 'main')
    git('add', '-A')
    git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'починили падение на пустом входе')  # cyrillic-key: Russian fix-word regex under test (tool_cost.py)
    cx = tc.tool_cost_complexity('ns_.mod', str(repo), [''], None, blame=True)
    assert cx['pitfalls'] > 0
    # without blame there are no traps, and points is smaller by exactly their contribution.
    cx2 = tc.tool_cost_complexity('ns_.mod', str(repo), [''], None, blame=False)
    assert cx['points'] - cx2['points'] == tc.TOOL_COST_W_PITFALL * cx['pitfalls']


# ------------------------------------------------------------------ calibration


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
    assert tc.tool_cost_load_calibration(str(tmp_path / 'missing.json')) == {}


# ------------------------------------------------------------------ report


def test_report_arithmetic_and_text(tmp_path):
    repo = _mini_repo(tmp_path)
    run = tmp_path / 'r'
    run.mkdir()
    p = run / 'run.jsonl'
    _write_transcript(p, [
        json.dumps({'type': 'system', 'subtype': 'init', 'cwd': str(run), 'timestamp': _ts(100)}),
        _assistant(_ts(100), 'c1', 'python3 -m ns_.mod'),
        _user_result(_ts(106), 'c1'),
        _assistant(_ts(110), 'c2', 'echo not-a-tool'),
        _user_result(_ts(120), 'c2'),
        json.dumps({'type': 'result', 'duration_ms': 130000}),
    ])
    uncal = tc.tool_cost_run_report([str(p)], str(repo), {}, blame=False)
    assert not uncal['calibrated']
    assert 'coefficient not calibrated' in tc.tool_cost_text(uncal)
    row = uncal['runs'][0]['tools'][0]
    assert row['tool'] == 'ns_.mod' and row['seconds'] == 6.0

    rep = tc.tool_cost_run_report([str(p)], str(repo), {'k': 0.5}, blame=False)
    r0 = rep['runs'][0]
    # 130 s measured − 6 s of the tool step + creation minutes (k·points) in seconds.
    assert r0['without_tools_s'] == round(130.0 - 6.0 + 0.5 * row['points'] * 60, 1)
    assert 'creation ≈' in tc.tool_cost_text(rep)


def test_main_cli_fit_and_report(tmp_path, capsys):
    repo = _mini_repo(tmp_path)
    cal = tmp_path / 'cal.json'
    cal.write_text(json.dumps([{'tool': 'ns_.mod', 'complexity': 10, 'minutes': 2}]),
                   encoding='utf-8')
    assert tc._main(['fit', str(cal)]) == 0
    assert 'k = 0.2' in capsys.readouterr().out
    assert tc._main(['fit', str(tmp_path / 'missing')]) == 2
    capsys.readouterr()

    p = tmp_path / 'run.jsonl'
    _write_transcript(p, [
        _assistant(_ts(100), 'c1', 'python3 -m ns_.mod'),
        _user_result(_ts(101), 'c1'),
        json.dumps({'type': 'result', 'duration_ms': 1000}),
    ])
    assert tc._main([str(p), '--repo', str(repo), '--no-blame', '--json']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['calibrated'] is False and report['runs'][0]['tools'][0]['tool'] == 'ns_.mod'


# ------------------------------------------------------------------ the default repo

def test_main_without_a_checkout_says_so_and_reports_without_repo(tmp_path, monkeypatch, capsys):
    """A wheel install has no checkout: the default repo is empty and the warning names --repo,
    never a path into `lib/pythonX`."""
    transcript = tmp_path / 'run.jsonl'
    _write_transcript(transcript, [_user_result(_ts(10), 'c1')])
    monkeypatch.setattr(tc, 'config_root_layer_checkout', lambda path=None: None)
    assert tc._main([str(transcript)]) == 0
    captured = capsys.readouterr()
    assert '--repo' in captured.err
    assert 'repository: —' in captured.out


def test_main_with_explicit_repo_needs_no_checkout(tmp_path, monkeypatch, capsys):
    transcript = tmp_path / 'run.jsonl'
    _write_transcript(transcript, [_user_result(_ts(10), 'c1')])
    monkeypatch.setattr(tc, 'config_root_layer_checkout', lambda path=None: None)
    assert tc._main([str(transcript), '--repo', str(tmp_path)]) == 0
    assert '--repo' not in capsys.readouterr().err


def test_main_default_repo_is_the_checkout(tmp_path, monkeypatch, capsys):
    transcript = tmp_path / 'run.jsonl'
    _write_transcript(transcript, [_user_result(_ts(10), 'c1')])
    monkeypatch.setattr(tc, 'config_root_layer_checkout', lambda path=None: tmp_path)
    assert tc._main([str(transcript)]) == 0
    captured = capsys.readouterr()
    assert '--repo' not in captured.err
    assert f'repository: {tmp_path}' in captured.out


def _ts(sec: int) -> str:
    """An ISO-timestamp like `2026-12-09T00:01:23.000Z` from epoch seconds."""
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
    """A repository with the tool `ns_.mod`: the entry calls functions of its own and foreign modules."""
    (tmp_path / 'ns_').mkdir()
    (tmp_path / 'ns_' / 'mod.py').write_text(
        '"""Tool."""\n'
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
        '"""Dependency."""\n'
        'import os\n'
        '\n'
        'def dep_work(value):\n'
        '    return os.sep and value\n',
        encoding='utf-8')
    return tmp_path
