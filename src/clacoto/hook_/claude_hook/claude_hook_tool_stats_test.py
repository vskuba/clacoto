"""Tests for the stats hook command: a command — a report through the block channel; anything else — silence.

The hook itself is a function of the event; the pipe, the printed answer and the exit code are
the plumbing's business — `claude_hook_test.py`. The report core stands in: real journals and
report builders are not touched.
"""
import json
import os
import subprocess
import sys

import clacoto.hook_.claude_hook.claude_hook_tool_stats as hook
from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli
from clacoto.tool_ import tool_stats as core


def test_command_parsing():
    """Command parsing."""
    assert hook.claude_hook_tool_stats_command('/tool-stats') == {'days': 7, 'fmt': ''}
    assert hook.claude_hook_tool_stats_command('/TOOL-STATS 30 html') == {'days': 30, 'fmt': 'html'}
    assert hook.claude_hook_tool_stats_command('  статистика инструментов 14  ') == {'days': 14, 'fmt': ''}
    assert hook.claude_hook_tool_stats_command('stats pdf 9999') == {'days': 365, 'fmt': 'pdf'}
    assert hook.claude_hook_tool_stats_command('statistics of tools') is None
    assert hook.claude_hook_tool_stats_command('show me the stats') is None  # not at the start — not a command


def test_trigger_reports_through_the_block_channel(monkeypatch, capsys, tmp_path):
    """Trigger reports through the block channel."""
    _stub(monkeypatch)
    answer = _say('/tool-stats 30', cwd=str(tmp_path))
    assert answer['decision'] == 'block'
    assert '# Tools' in answer['reason'] and '30 d' in answer['reason']

    assert claude_hook_cli(hook.claude_hook_tool_stats, hook.HOOK,
                           {'prompt': '/tool-stats 30', 'cwd': str(tmp_path)}) == 2
    caught = capsys.readouterr()
    assert '# Tools' in caught.err
    assert json.loads(caught.out)['decision'] == 'block'


def test_non_trigger_reads_nothing(monkeypatch):
    """Non trigger reads nothing."""
    calls = []
    _stub(monkeypatch, collect=lambda **kw: calls.append(kw) or {})
    assert _say('hello') == {}                                    # journals are not read at all


def test_an_ordinary_message_does_not_load_the_report_code():
    """The hook runs on every message: the statistics module is imported only for its own command."""
    code = ("import sys; import clacoto.hook_.claude_hook.claude_hook_tool_stats as hook; "
            "assert hook.claude_hook_tool_stats({'prompt': 'hello', 'cwd': '/nowhere'}) == {}; "
            "print('clacoto.tool_.tool_stats' in sys.modules)")
    done = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=False,
                          env=dict(os.environ, PYTHONPATH=os.pathsep.join(one for one in sys.path if one)))
    assert (done.returncode, done.stdout.strip()) == (0, 'False'), done.stderr


def test_broken_event_answers_silently(capsys):
    """Broken event answers silently."""
    assert claude_hook_cli(hook.claude_hook_tool_stats, hook.HOOK, {}) == 0
    caught = capsys.readouterr()
    assert (caught.out, caught.err) == ('', '')


def test_own_breakage_lets_the_prompt_through(monkeypatch, capsys):
    """A broken report builder is no reason to drop the human's input: the pass with a line in stderr."""
    def boom(**kw):
        raise ValueError('broken journal')

    _stub(monkeypatch, collect=boom)

    assert claude_hook_cli(hook.claude_hook_tool_stats, hook.HOOK,
                           {'prompt': 'stats', 'cwd': '/demo'}) == 0
    assert 'hook failed, call allowed' in capsys.readouterr().err


def test_html_file_written(monkeypatch, tmp_path):
    """Html file written."""
    _stub(monkeypatch)
    monkeypatch.setattr(core, 'TOOL_STATS_REPORTS_DIR', str(tmp_path / 'reports'))

    reason = _say('/tool-stats html')['reason']
    assert 'Report saved:' in reason
    path = reason.strip().splitlines()[-1].split(': ', 1)[1]
    assert path.endswith('.html') and '<!doctype html>' in open(path, encoding='utf-8').read()


def test_pdf_file_written(monkeypatch, tmp_path):
    """Pdf file written."""
    _stub(monkeypatch)
    monkeypatch.setattr(core, 'TOOL_STATS_REPORTS_DIR', str(tmp_path / 'reports'))
    monkeypatch.setattr(core, '_tool_stats_pdf',
                        lambda html_path, out_pdf, chrome=None, timeout_s=30:
                        open(out_pdf, 'w').write('%PDF-1.4 fake'))

    reason = _say('/tool-stats 7 pdf')['reason']
    assert 'Report saved:' in reason
    path = reason.strip().splitlines()[-1].split(': ', 1)[1]
    assert path.endswith('.pdf') and open(path).read().startswith('%PDF')


def test_write_failure_degrades_gracefully(monkeypatch):
    # an unwritable home: the file is not written, but the report is shown anyway
    """Write failure degrades gracefully."""
    _stub(monkeypatch)
    monkeypatch.setattr(core, 'TOOL_STATS_REPORTS_DIR', '/proc/definitely-not-writable/reports')

    reason = _say('/tool-stats html')['reason']
    assert '# Tools' in reason and 'Report saved:' not in reason


def test_no_renderer_shows_the_hint(monkeypatch):
    """Without a renderer the text report still shows, plus one plain hint — no file."""
    _stub(monkeypatch, html=lambda stats: '')   # the legacy seam returns '' when no renderer is discovered

    reason = _say('/tool-stats html')['reason']
    assert '# Tools' in reason and 'Report saved:' not in reason
    assert 'clacoto.stats_renderer' in reason and 'renderer' in reason


def test_the_card_says_what_the_wiring_says():
    """The card says what the wiring says."""
    assert hook.HOOK['event'] == 'UserPromptSubmit'
    assert hook.HOOK['kind'] == 'show'


def _fake_stats(**kw):
    return {'days': kw.get('days', 7), 'project': 'demo', 'root': kw.get('root', '/demo')}


def _fake_report(stats):
    return (f"# Tools — {stats['project']} — {stats['days']} d\n\n"
            '## Total\n- Inventory: 3 functions, 1 launched\n')


def _fake_html(stats):
    return f'<!doctype html><html><body>{stats["project"]} {stats["days"]} d</body></html>'


def _stub(monkeypatch, collect=None, report=None, html=None):
    monkeypatch.setattr(core, 'tool_stats_collect', collect or _fake_stats)
    monkeypatch.setattr(core, 'tool_stats_report', report or _fake_report)
    monkeypatch.setattr(core, 'tool_stats_render_legacy_html', html or _fake_html)


def _say(prompt, cwd='/demo'):
    return hook.claude_hook_tool_stats({'prompt': prompt, 'cwd': cwd})

