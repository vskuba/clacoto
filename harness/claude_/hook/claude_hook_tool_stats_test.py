"""Тесты хук-команды статистики: команда — отчёт в stderr и выход 2; прочее — выход 0 тихо."""
import io
import json
import sys

import claude_.hook.claude_hook_tool_stats as hook


def _run_main(monkeypatch, capsys, stdin_text):
    monkeypatch.setattr(sys, 'stdin', io.StringIO(stdin_text))
    return hook.main()


def _fake_stats(**kw):
    return {'days': kw.get('days', 7), 'project': 'demo', 'root': kw.get('root', '/demo')}


def _fake_report(stats):
    return (f"# Инструменты — {stats['project']} — за {stats['days']} дн.\n\n"
            '## Итого\n- Опись: 3 функций, запущено 1\n')


def _fake_html(stats):
    return f'<!doctype html><html><body>{stats["project"]} {stats["days"]} дн.</body></html>'


def _stub(monkeypatch, collect=None, report=None, html=None):
    monkeypatch.setattr(hook, 'tool_stats_collect', collect or _fake_stats)
    monkeypatch.setattr(hook, 'tool_stats_report', report or _fake_report)
    monkeypatch.setattr(hook, 'tool_stats_html', html or _fake_html)


def test_command_parsing():
    assert hook.claude_hook_tool_stats_command('/tool-stats') == {'days': 7, 'fmt': ''}
    assert hook.claude_hook_tool_stats_command('/TOOL-STATS 30 html') == {'days': 30, 'fmt': 'html'}
    assert hook.claude_hook_tool_stats_command('  статистика инструментов 14  ') == {'days': 14, 'fmt': ''}
    assert hook.claude_hook_tool_stats_command('stats pdf 9999') == {'days': 365, 'fmt': 'pdf'}
    assert hook.claude_hook_tool_stats_command('statistics of tools') is None
    assert hook.claude_hook_tool_stats_command('покажи статистику') is None  # не в начале — не команда


def test_trigger_prints_report_exit_2(monkeypatch, capsys, tmp_path):
    _stub(monkeypatch)
    rc = _run_main(monkeypatch, capsys,
                   json.dumps({'prompt': '/tool-stats 30', 'cwd': str(tmp_path)}))
    assert rc == 2
    out = capsys.readouterr()
    assert '# Инструменты' in out.err and 'за 30 дн.' in out.err and out.out == ''


def test_non_trigger_exit_0_silent(monkeypatch, capsys):
    calls = []
    _stub(monkeypatch, collect=lambda **kw: calls.append(kw) or {})
    rc = _run_main(monkeypatch, capsys, json.dumps({'prompt': 'привет', 'cwd': '/demo'}))
    assert rc == 0 and calls == []  # журналы не читаются вовсе
    assert capsys.readouterr().err == ''


def test_broken_input_exit_0_silent(monkeypatch, capsys):
    _stub(monkeypatch)
    rc = _run_main(monkeypatch, capsys, 'не json вовсе')
    assert rc == 0 and capsys.readouterr().err == ''


def test_broken_journal_exit_0_silent(monkeypatch, capsys):
    def boom(**kw):
        raise ValueError('битый журнал')

    _stub(monkeypatch, collect=boom)
    rc = _run_main(monkeypatch, capsys, json.dumps({'prompt': 'stats', 'cwd': '/demo'}))
    assert rc == 0 and capsys.readouterr().err == ''  # сбой глотается, ввод человека не роняем


def test_html_file_written(monkeypatch, capsys, tmp_path):
    _stub(monkeypatch)
    monkeypatch.setattr('tool_.tool_stats.TOOL_STATS_REPORTS_DIR',str(tmp_path / 'reports'))
    rc = _run_main(monkeypatch, capsys, json.dumps({'prompt': '/tool-stats html', 'cwd': '/demo'}))
    out = capsys.readouterr()
    assert rc == 2 and 'Отчёт записан:' in out.err
    path = out.err.strip().splitlines()[-1].split(': ', 1)[1]
    assert path.endswith('.html') and '<!doctype html>' in open(path, encoding='utf-8').read()


def test_pdf_file_written(monkeypatch, capsys, tmp_path):
    _stub(monkeypatch)
    monkeypatch.setattr('tool_.tool_stats.TOOL_STATS_REPORTS_DIR',str(tmp_path / 'reports'))
    monkeypatch.setattr('tool_.tool_stats._tool_stats_pdf',
                        lambda html_path, out_pdf, chrome=None, timeout_s=30:
                        open(out_pdf, 'w').write('%PDF-1.4 fake'))
    rc = _run_main(monkeypatch, capsys, json.dumps({'prompt': '/tool-stats 7 pdf', 'cwd': '/demo'}))
    out = capsys.readouterr()
    assert rc == 2 and 'Отчёт записан:' in out.err
    path = out.err.strip().splitlines()[-1].split(': ', 1)[1]
    assert path.endswith('.pdf') and open(path).read().startswith('%PDF')


def test_write_failure_degrades_gracefully(monkeypatch, capsys):
    # нечитаемый дом: файл не пишется, но отчёт всё равно печатается
    _stub(monkeypatch)
    monkeypatch.setattr('tool_.tool_stats.TOOL_STATS_REPORTS_DIR','/proc/definitely-not-writable/reports')
    rc = _run_main(monkeypatch, capsys, json.dumps({'prompt': '/tool-stats html', 'cwd': '/demo'}))
    out = capsys.readouterr()
    assert rc == 2 and '# Инструменты' in out.err and 'Отчёт записан:' not in out.err