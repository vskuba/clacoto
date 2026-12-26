"""Tests of the creation hook: project-only candidates, maturity, throttle, quiet hours, cap.

Search: creation hook tests, project tool candidate nudge tests, stop hook throttle tests,
loop verdict journaling tests, checked-and-empty stamp tests.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from clacoto.clacoto.clacoto_retro import clacoto_retro_parse
from clacoto.widget_.widget import Break, Span, Topic
from clacoto.widget_ import widget_terminal as draw
from clacoto_tools.config_.config_setting import config_setting_get, config_setting_set
from clacoto.tool_ import tool_loop_creation as L
from clacoto.tool_ import tool_loop_verdict as V
from clacoto.tool_ import tool_retro_signal as S








def test_disabled_or_active_or_synthetic_returns_silently(monkeypatch):
    """The hook respects loop.enabled, stop_hook_active and a synthetic card session."""
    _wire(monkeypatch, [_decision()])
    assert config_setting_set({'loop.enabled': False})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}
    assert config_setting_set({'loop.enabled': True})['ok']
    assert L.tool_loop_creation_nudge(_event(stop_hook_active=True)) == {}
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: 'dsh-subagent')
    assert L.tool_loop_creation_nudge(_event()) == {}


def test_quiet_hours_and_empty_candidates_return_silently(monkeypatch):
    """Quiet hours silence the ask; no candidates or none matured silence it too."""
    _wire(monkeypatch, [])
    assert config_setting_set({'loop.quiet_hours': '00:00-24:00'})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}
    assert config_setting_set({'loop.quiet_hours': ''})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}
    _wire(monkeypatch, [_decision(suggest={'name': 'toy_tool', 'scope': 'universal'})])
    assert L.tool_loop_creation_nudge(_event()) == {}
    _wire(monkeypatch, [_decision(occurrences=2, sessions=1, days=1)])
    assert L.tool_loop_creation_nudge(_event()) == {}
    _wire(monkeypatch, [_decision(weight=0.1)])
    assert config_setting_set({'loop.min_weight': 1.0})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}


def test_project_candidate_blocks_once_with_question_task_and_skill(monkeypatch):
    """In explicit ask mode a matured PROJECT create blocks with yes/later/never and the task."""
    _wire(monkeypatch, [_decision(), _decision(id='create-2')])
    _create_mode_setting(monkeypatch, 'ask')
    answer = L.tool_loop_creation_nudge(_event())
    assert answer['decision'] == 'block'
    assert '2 project tool candidates ready' in answer['reason']
    assert 'create a project tool for toy_tool? yes / later / never' in answer['reason']
    assert 'tool-new skill' in answer['reason']
    assert 'TASK-TEXT' in answer['reason']
    assert 'cct-loop-answer create-1 yes|later|never' in answer['reason']
    assert str(L._tool_loop_answer_runner()) in answer['reason']


def test_creation_mode_setting_registration_declares_two_independent_switches():
    """The core settings file declares project auto by default and universal ask by default."""
    from clacoto.settings_.settings import settings_registration
    registration = settings_registration()
    assert registration['contract'] == 1
    rows = {row['key']: row for row in registration['settings']}
    assert {'loop.create_mode', 'loop.universal_create_mode',
            'loop.answer_later_days'} <= set(rows)
    project = rows['loop.create_mode']
    assert project['key'] == L.TOOL_LOOP_CREATE_MODE_SETTING == 'loop.create_mode'
    assert project['kind'] == 'enum' and project['default'] == 'auto'
    assert project['choices'] == ['ask', 'auto']
    assert project['label'] == 'Create tools automatically, without asking'
    assert 'project tools' in project['help']
    assert 'the default' in project['help']
    assert 'own switch' in project['help']
    assert project['order'] < 70
    universal = rows['loop.universal_create_mode']
    assert universal['key'] == L.TOOL_LOOP_UNIVERSAL_CREATE_MODE_SETTING == (
        'loop.universal_create_mode')
    assert universal['kind'] == 'enum' and universal['default'] == 'ask'
    assert universal['choices'] == ['ask', 'auto']
    assert universal['label'] == 'Create universal tools automatically, without asking'
    assert 'maintainer mode' in universal['help'].lower()
    assert 'loop.universal_checkout' in universal['help']
    assert 'Defaults to ask' in universal['help']
    assert 'never pushes or publishes' in universal['help']
    assert 'publishing the public repository stays a manual step' in universal['help']
    assert universal['order'] > 120
    answer = rows['loop.answer_later_days']
    assert answer['kind'] == 'int' and answer['default'] == 7
    assert answer['bounds'] == [1, 365]
    assert 'never' in answer['help'] and 'yes' in answer['help']


def test_creation_mode_setting_round_trips_through_the_store():
    """Project defaults auto, universal defaults ask, and both round-trip through the store."""
    expected = {'loop.create_mode': 'auto', 'loop.universal_create_mode': 'ask'}
    for key, default in expected.items():
        assert config_setting_get(key) == default
        assert config_setting_set({key: 'auto'})['ok']
        assert config_setting_get(key) == 'auto'
        assert config_setting_set({key: 'ask'})['ok']
        assert config_setting_get(key) == 'ask'


def test_creation_mode_defaults_to_auto_and_reads_ask(monkeypatch):
    """The hook creates projects directly by default and still accepts explicit ask."""
    assert config_setting_get('loop.create_mode') == 'auto'
    assert L._tool_loop_creation_mode() == 'auto'
    _create_mode_setting(monkeypatch, 'ask')
    assert L._tool_loop_creation_mode() == 'ask'
    _create_mode_setting(monkeypatch, 'auto')
    assert L._tool_loop_creation_mode() == 'auto'
    _create_mode_setting(monkeypatch, 'unexpected')
    assert L._tool_loop_creation_mode() == 'ask'


def test_improve_candidate_auto_improves_the_existing_tool_without_asking(monkeypatch):
    """A matured IMPROVE in the default auto mode names the existing module, never a new tool."""
    decision = _decision(kind='improve_description', key='clacoto.deploy_.deploy_precheck',
                         title='clacoto.deploy_.deploy_precheck: deploy_precheck has no --base',
                         improve_from_create=True, improve_tool='clacoto.deploy_.deploy_precheck',
                         missing='deploy_precheck has no --base', suggest={})
    _wire(monkeypatch, [decision])
    answer = L.tool_loop_creation_nudge(_event())
    reason = answer['reason']
    assert answer['decision'] == 'block'
    assert 'project tool improvement ready' in reason
    assert 'improve clacoto.deploy_.deploy_precheck directly, without asking' in reason
    assert 'do not create a separate tool' in reason
    assert 'create a project tool' not in reason
    assert 'TASK-TEXT' in reason


def test_improve_candidate_in_ask_mode_tells_the_agent_to_record_the_answer(monkeypatch):
    """An explicit ask offers yes/later/never and the answer CLI line for the decision id."""
    decision = _decision(kind='improve_description', key='toy_tool',
                         improve_from_create=True, improve_tool='toy_tool', suggest={})
    _wire(monkeypatch, [decision])
    _create_mode_setting(monkeypatch, 'ask')
    answer = L.tool_loop_creation_nudge(_event())
    assert 'project tool improvement ready — improve toy_tool? yes / later / never' in (
        answer['reason'])
    assert 'cct-loop-answer create-1 yes|later|never' in answer['reason']
    assert str(L._tool_loop_answer_runner()) in answer['reason']


def test_human_message_is_short_coloured_and_agent_gets_the_task(monkeypatch):
    """The human sees the header, every distinct search text and the answer; agent keeps the task."""
    monkeypatch.delenv('CLAUDE_RECIPE_SHOW_COLOR', raising=False)
    decision = _decision(
        kind='improve_description', key='clacoto.deploy_.deploy_precheck',
        title='clacoto.deploy_.deploy_precheck: deploy_precheck has no --base',
        improve_from_create=True, improve_tool='clacoto.deploy_.deploy_precheck',
        missing='base branch flag', occurrences=6, sessions=3, suggest={},
        evidence={'search_journal': [{
            'count': 6, 'sessions': 3, 'first': '2026-12-01', 'last': '2026-12-20',
            'best': {'hit': 'deploy_precheck', 'score': 0.82},
            'search_queries': [
                {'query': 'old base branch question', 't': 100,
                 'best': {'hit': 'deploy_precheck', 'score': 0.4}},
                {'query': 'base branch flag', 't': 300,
                 'best': {'hit': 'deploy_precheck', 'score': 0.82}},
                {'query': 'middle base flag', 't': 200,
                 'best': {'hit': 'deploy_precheck', 'score': 0.6}},
                {'query': 'base branch flag', 't': 250,
                 'best': {'hit': 'deploy_precheck', 'score': 0.82}}]}]})
    _wire(monkeypatch, [decision])
    _create_mode_setting(monkeypatch, 'ask')
    answer = L.tool_loop_creation_nudge(_event())
    human = answer['systemMessage']
    plain = _ANSI_CODE_RE.sub('', human)
    lines = plain.splitlines()
    assert len(lines) == 5
    assert lines[0] == 'Tool loop: improve deploy_precheck ← "base branch flag"'
    assert lines[1] == '  "base branch flag"  → deploy_precheck 82%'
    assert lines[2] == '  "middle base flag"  → deploy_precheck 60%'
    assert lines[3] == '  "old base branch question"  → deploy_precheck 40%'
    assert lines[4].startswith('↳ answer: yes / later / never')
    assert 'cct-loop-answer create-1 yes|later|never' in lines[4]
    assert all(len(line) <= 120 for line in lines)
    assert '(0.82)' not in human and '(82%)' not in human
    assert re.search(r'\d{4}-\d{2}-\d{2}', human) is None
    for absent in ('signals', 'sessions', 'weak searches', '↳ evidence:'):
        assert absent not in human
    segments = [_painted_segments(line) for line in human.splitlines()]
    assert all(len({code for code, text in line if text.strip()}) > 1
               for line in segments)
    widget = L.tool_loop_creation_widget(
        {'decision': decision, 'improve': True,
         'name': 'clacoto.deploy_.deploy_precheck', 'ask': True, 'warnings': []})
    header, first, second, third, answer_line = _widget_lines(widget)
    assert _part_tone(header, 'Tool loop: ') == ''                # base, not a tone
    assert _part_tone(header, 'improve') == 'good'
    assert _part_tone(header, 'deploy_precheck') == 'good'
    assert _part_tone(header, '←') == 'accent'
    assert _line_has_topic(header, 'base branch flag')            # quoted, in the base colour
    for query_line, text, percent in (
            (first, 'base branch flag', '82%'),
            (second, 'middle base flag', '60%'),
            (third, 'old base branch question', '40%')):
        assert _line_has_topic(query_line, text)
        assert _part_tone(query_line, '→') == 'accent'
        assert _part_tone(query_line, 'deploy_precheck') == 'good'
        assert _part_tone(query_line, percent) == ''
    assert _part_tone(answer_line, '↳ answer: ') == 'quiet'       # dim over the base
    assert _part_tone(answer_line, 'yes') == 'good'
    assert _part_tone(answer_line, 'later') == 'warn'
    assert _part_tone(answer_line, 'never') == 'bad'
    assert _part_tone(answer_line, 'cct-loop-answer create-1 yes|later|never') == ''
    drawn = draw.widget_terminal(widget, color=True)
    assert draw.BASE + 'Tool loop: ' in drawn
    assert draw.TONE_COLOURS['good'] + 'improve' in drawn
    assert draw.TONE_COLOURS['good'] + 'deploy_precheck' in drawn
    assert draw.TONE_COLOURS['accent'] + '←' in drawn
    assert draw.DIM_BLUE + '↳ answer: ' in drawn
    assert draw.TONE_COLOURS['good'] + 'yes' in drawn
    assert draw.TONE_COLOURS['warn'] + 'later' in drawn
    assert draw.TONE_COLOURS['bad'] + 'never' in drawn
    assert 'Layer rules' not in human and 'Task:' not in human
    assert 'TASK-TEXT' in answer['reason']
    assert "Record the owner's answer:" in answer['reason']
    assert str(L._tool_loop_answer_runner()) in answer['reason']


def test_stop_merge_keeps_the_short_human_line_and_the_agent_task(monkeypatch):
    """The dispatcher keeps `systemMessage` for the human and `reason` for the agent."""
    monkeypatch.delenv('CLAUDE_RECIPE_SHOW_COLOR', raising=False)
    from clacoto.clacoto.clacoto_hook import clacoto_hook_answer_merge
    _wire(monkeypatch, [_decision()])
    answer = L.tool_loop_creation_nudge(_event())
    merged = clacoto_hook_answer_merge('Stop', [answer])
    assert merged['systemMessage'] == answer['systemMessage']
    assert merged['reason'] == answer['reason']
    assert merged['decision'] == 'block'


def test_human_message_lists_every_distinct_query_newest_first_and_caps_at_ten(monkeypatch):
    """The human query column dedupes, orders newest first, shows ten and dim `+N more`."""
    monkeypatch.delenv('CLAUDE_RECIPE_SHOW_COLOR', raising=False)
    queries = []
    for index in range(12):
        queries.append({'query': f'need {index:02d}', 't': 100 + index,
                        'best': {'hit': 'toy_tool', 'score': 0.5}})
    queries.append({'query': 'need 05', 't': 50,
                    'best': {'hit': 'toy_tool', 'score': 0.9}})
    decision = _decision(evidence={'search_journal': [{
        'best': {'hit': 'toy_tool', 'score': 0.5}, 'search_queries': queries}]})
    _wire(monkeypatch, [decision])
    answer = L.tool_loop_creation_nudge(_event())
    human = answer['systemMessage']
    plain = _ANSI_CODE_RE.sub('', human)
    lines = plain.splitlines()
    assert len(lines) == 13
    assert lines[0] == 'Tool loop: create toy_tool ← "toy"'
    assert lines[1] == '  "need 11"  → toy_tool 50%'
    assert lines[10] == '  "need 02"  → toy_tool 50%'
    assert lines[11] == '  +2 more'
    assert lines[12].startswith('↳ auto: create the tool now')
    assert human.count('"need 05"') == 1
    assert 'need 00' not in human and 'need 01' not in human
    assert all(len(line) <= 120 for line in lines)
    assert re.search(r'\d{4}-\d{2}-\d{2}', human) is None
    for absent in ('signals', 'sessions', 'weak searches', '↳ evidence:'):
        assert absent not in human
    widget = L.tool_loop_creation_widget(
        {'decision': decision, 'improve': False, 'name': 'toy_tool',
         'ask': False, 'warnings': []})
    lines = _widget_lines(widget)
    assert _line_has_topic(lines[1], 'need 11')
    assert _part_tone(lines[1], '→') == 'accent'
    assert _part_tone(lines[1], 'toy_tool') == 'good'
    assert _part_tone(lines[1], '50%') == ''
    assert _part_tone(lines[11], '  +2 more') == 'quiet'
    drawn = draw.widget_terminal(widget, color=True)
    assert draw.TONE_COLOURS['accent'] + '→' in drawn
    assert draw.TONE_COLOURS['good'] + 'toy_tool' in drawn
    assert draw.DIM_BLUE + '  +2 more' in drawn


def test_human_message_honours_color_off(monkeypatch):
    """`CLAUDE_RECIPE_SHOW_COLOR=0` leaves the same short lines without ANSI."""
    monkeypatch.setenv('CLAUDE_RECIPE_SHOW_COLOR', '0')
    decision = _decision(evidence={'search_journal': [{
        'best': {'hit': 'toy_tool', 'score': 0.82},
        'search_queries': [
            {'query': 'older need', 't': 1,
             'best': {'hit': 'toy_tool', 'score': 0.5}},
            {'query': 'base branch flag', 't': 2,
             'best': {'hit': 'toy_tool', 'score': 0.82}}]}]})
    _wire(monkeypatch, [decision])
    answer = L.tool_loop_creation_nudge(_event())
    human = answer['systemMessage']
    assert draw.RESET[0] not in human
    assert human.splitlines()[0].startswith('Tool loop: create toy_tool')
    assert human.splitlines()[1] == '  "base branch flag"  → toy_tool 82%'
    assert 'older need' in human and '82%' in human
    assert re.search(r'\d{4}-\d{2}-\d{2}', human) is None
    for absent in ('signals', 'sessions', 'weak searches', '↳ evidence:'):
        assert absent not in human


def test_answer_command_uses_plugin_runner_not_project_cct(monkeypatch, tmp_path):
    """The printed command resolves to the plugin root, never the project's pinned cct."""
    runner = L._tool_loop_answer_runner()
    plugin_root = Path(L.__file__).resolve().parents[3]
    assert runner.is_file() and os.access(runner, os.X_OK)
    assert runner.resolve().is_relative_to(plugin_root)
    assert shutil.which(L.TOOL_LOOP_ANSWER_RUNNER_NAME,
                        path=str(runner.parent)) == str(runner)
    project = tmp_path / 'proj'
    (project / '.venv' / 'bin').mkdir(parents=True)
    fake = project / '.venv' / 'bin' / 'cct'
    fake.write_text('#!/bin/sh\necho PROJECT_CCT_USED >&2\nexit 99\n', encoding='utf-8')
    fake.chmod(0o755)
    command = L._tool_loop_answer_command('create-1')
    argv = shlex.split(command)
    assert Path(argv[0]).resolve() == runner.resolve()
    assert 'cct tool_.tool_loop_answer' not in command
    env = {**os.environ, 'CLACOTO_PYTHON': sys.executable,
           'HOME': str(tmp_path / 'home'), 'CLACOTO_PATH_ROOT': str(plugin_root),
           'PATH': str(project / '.venv' / 'bin') + os.pathsep + os.environ.get('PATH', '')}
    done = subprocess.run([argv[0], 'create-1', 'maybe'], cwd=project, env=env,
                          text=True, capture_output=True, timeout=30)
    assert done.returncode == 2
    assert 'usage:' in done.stderr
    assert 'PROJECT_CCT_USED' not in done.stderr



def test_nudge_offers_only_candidates_with_evidence_in_this_project(monkeypatch):
    """A candidate whose marks name another project is not offered in this project's nudge."""
    own = _decision(id='own-1', marks=[[1, 'proj', 1]])
    foreign = _decision(id='foreign-1', suggest={'name': 'other_tool', 'scope': 'project'},
                        marks=[[1, 'clacoto', 1]])
    _wire(monkeypatch, [own, foreign])
    answer = L.tool_loop_creation_nudge(_event())
    assert answer['decision'] == 'block'
    assert 'toy_tool' in answer['reason'] and 'other_tool' not in answer['reason']


def test_creation_mode_falls_back_to_auto_when_the_setting_row_is_not_declared(monkeypatch):
    """Plugin mode may not discover the core settings row; the default still has to be auto."""
    real = L.config_setting_get
    monkeypatch.setattr(L, 'config_setting_get',
                        lambda key, default=None, env=None: default
                        if key == L.TOOL_LOOP_CREATE_MODE_SETTING else real(key, default, env))
    assert L._tool_loop_creation_mode() == 'auto'


def test_foreign_repeated_signals_do_not_offer_a_candidate_in_this_project(
        monkeypatch, tmp_path):
    """A repeated signal from another project's cards stays out of this project's nudge."""
    root = tmp_path / 'proj'
    (root / '.clacoto').mkdir(parents=True)
    monkeypatch.chdir(root)
    monkeypatch.setattr(L, 'tool_find_roots_git_toplevel', lambda p: str(root))
    monkeypatch.setattr(L, 'tool_usage_bash_owner', lambda p: 'proj')
    monkeypatch.setattr(L, 'tool_usage_journal_load', lambda *a, **k: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_inventory', lambda path: [])
    now = time.time()
    signals = [{'source': 'retro', 'ts': now - day * 86400, 'session': f's{day}',
                'project': 'clacoto', 'kind': 'searched_not_found',
                'what': 'export the invoice pdf', 'note': '', 'minutes': 0.0,
                'card': f'card:{day}'} for day in range(3)]
    monkeypatch.setattr(L, 'tool_usage_decisions_signals', lambda: signals)
    monkeypatch.setattr(L, 'tool_usage_decisions_state_load', lambda: {})
    import clacoto.tool_.tool_usage_decisions as D
    monkeypatch.setattr(D, '_nearest_tools', lambda *a, **k: [])
    monkeypatch.setattr(D, '_memory_decisions', lambda *a, **k: [])
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: '')
    monkeypatch.setattr(L, '_synthetic_origin_env', lambda: '')
    assert config_setting_set({'loop.quiet_hours': ''})['ok']
    assert L.tool_loop_creation_nudge(_event(cwd=str(root), session_id='s1'),
                                      compute=True) == {}


def test_project_candidate_auto_creates_without_asking(monkeypatch):
    """The default auto mode turns a matured PROJECT candidate into a direct create task."""
    _wire(monkeypatch, [_decision()])
    answer = L.tool_loop_creation_nudge(_event())
    reason = answer['reason']
    assert answer['decision'] == 'block'
    assert 'create a project tool for toy_tool directly, without asking' in reason
    assert 'Create the project tool directly' in reason
    assert 'do not ask the user first' in reason
    assert 'tool-new skill' in reason and 'probe' in reason and 'report after' in reason
    assert 'commit in the project checkout' in reason
    assert 'Project mode does not create universal (layer) tools' in reason
    assert 'yes / later / never' not in reason


def test_universal_candidate_asks_by_default_even_when_project_mode_is_auto(monkeypatch):
    """Project auto never reaches universal scope: the universal switch defaults to ask."""
    _wire(monkeypatch, [_decision(suggest={'name': 'toy_universal', 'scope': 'universal'})])
    monkeypatch.setattr(L, 'tool_loop_universal_mode', lambda: {
        'enabled': True, 'valid': True, 'checkout': '/tmp/universal', 'warning': ''})
    assert L._tool_loop_creation_mode() == 'auto'
    answer = L.tool_loop_creation_nudge(_event())
    reason = answer['reason']
    assert answer['decision'] == 'block'
    assert 'create a universal tool toy_universal in /tmp/universal? yes / later / never' in reason
    assert 'Ask the user first' in reason
    assert 'commit in the universal-tools checkout on a new branch' in reason
    assert 'never push or publish' in reason
    assert 'publishing the public repository stays a manual step' in reason
    assert 'Create the universal (layer) tool directly' not in reason
    assert 'Create the project tool directly' not in reason


def test_universal_candidate_auto_creates_without_asking(monkeypatch):
    """Universal auto is its own switch: direct creation in the checkout, commit, no publish."""
    _wire(monkeypatch, [_decision(suggest={'name': 'toy_universal', 'scope': 'universal'})])
    monkeypatch.setattr(L, 'tool_loop_universal_mode', lambda: {
        'enabled': True, 'valid': True, 'checkout': '/tmp/universal', 'warning': ''})
    _universal_create_mode_setting(monkeypatch, 'auto')
    answer = L.tool_loop_creation_nudge(_event())
    reason = answer['reason']
    assert answer['decision'] == 'block'
    assert 'create a universal tool toy_universal in /tmp/universal directly, without asking' in reason
    assert 'Create the universal (layer) tool directly' in reason
    assert 'do not ask the user first' in reason
    assert 'tool-new skill' in reason and 'probe' in reason and 'report after' in reason
    assert 'commit in the universal-tools checkout on a new branch' in reason
    assert 'Never push or publish' in reason
    assert 'publishing the public repository stays a manual step' in reason
    assert 'yes / later / never' not in reason
    assert 'Create the project tool directly' not in reason


def test_universal_auto_does_not_auto_create_a_project_candidate(monkeypatch):
    """Universal auto never changes project scope: an explicitly asking project still asks."""
    _wire(monkeypatch, [_decision()])
    _universal_create_mode_setting(monkeypatch, 'auto')
    _create_mode_setting(monkeypatch, 'ask')
    answer = L.tool_loop_creation_nudge(_event())
    reason = answer['reason']
    assert answer['decision'] == 'block'
    assert 'create a project tool for toy_tool? yes / later / never' in reason
    assert 'Create the universal (layer) tool directly' not in reason


def test_universal_creation_mode_defaults_to_ask_and_reads_auto(monkeypatch):
    """The universal switch asks by default, accepts auto and falls back to ask."""
    _universal_create_mode_setting(monkeypatch, 'ask')
    assert L._tool_loop_universal_create_mode() == 'ask'
    _universal_create_mode_setting(monkeypatch, 'auto')
    assert L._tool_loop_universal_create_mode() == 'auto'
    _universal_create_mode_setting(monkeypatch, 'unexpected')
    assert L._tool_loop_universal_create_mode() == 'ask'


def test_creation_threshold_defaults_to_three_and_clamps_low_values(monkeypatch):
    """The threshold defaults to 3; a stored 2 is clamped to 3 with a warning."""
    assert config_setting_get('loop.create_min_occurrences') == 3
    assert L.tool_loop_creation_threshold(7) == {'value': 7, 'warning': ''}
    clamped = L.tool_loop_creation_threshold(2)
    assert clamped['value'] == 3
    assert 'below the minimum 3' in clamped['warning']
    assert 'clamped to 3' in clamped['warning']

    _wire(monkeypatch, [_decision(occurrences=2, sessions=2, days=2)])
    assert config_setting_set({'loop.create_min_occurrences': 2})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}
    _wire(monkeypatch, [_decision(occurrences=3, sessions=2, days=2)])
    answer = L.tool_loop_creation_nudge(_event())
    assert answer['decision'] == 'block'
    assert 'clamped to 3' in answer['reason']
    assert 'below the minimum 3' in answer['reason']


def test_threshold_seven_waits_for_seven_misses(monkeypatch):
    """With threshold 7 six occurrences do not hook; the seventh does."""
    assert config_setting_set({'loop.create_min_occurrences': 7})['ok']
    _wire(monkeypatch, [_decision(occurrences=6, sessions=2, days=2)])
    assert L.tool_loop_creation_nudge(_event()) == {}
    _wire(monkeypatch, [_decision(occurrences=7, sessions=2, days=2)])
    answer = L.tool_loop_creation_nudge(_event())
    assert answer['decision'] == 'block'
    assert '1 project tool candidate ready' in answer['reason']


def test_ask_throttle_and_daily_cap(monkeypatch):
    """The hook asks once per session interval and stops after loop.daily_max in a day."""
    _wire(monkeypatch, [_decision()])
    assert config_setting_set({'loop.ask_every': 60, 'loop.daily_max': 2})['ok']
    now = time.mktime((time.localtime().tm_year, time.localtime().tm_mon,
                       time.localtime().tm_mday, 10, 0, 0, 0, 0, -1))
    monkeypatch.setattr(L.time, 'time', lambda: now)
    first = L.tool_loop_creation_nudge(_event())
    assert first['decision'] == 'block'
    assert L.tool_loop_creation_nudge(_event()) == {}
    monkeypatch.setattr(L.time, 'time', lambda: now + 61 * 60)
    second = L.tool_loop_creation_nudge(_event())
    assert second['decision'] == 'block'
    monkeypatch.setattr(L.time, 'time', lambda: now + 122 * 60)
    assert L.tool_loop_creation_nudge(_event()) == {}


def test_ask_state_keeps_history_and_limits_per_session(monkeypatch):
    """The stored state names the asked decision ids and a second session has its own row."""
    _wire(monkeypatch, [_decision()])
    assert config_setting_set({'loop.ask_every': 60, 'loop.daily_max': 2})['ok']
    now = time.mktime((time.localtime().tm_year, time.localtime().tm_mon,
                       time.localtime().tm_mday, 10, 0, 0, 0, 0, -1))
    monkeypatch.setattr(L.time, 'time', lambda: now)
    assert L.tool_loop_creation_nudge(_event(session_id='s1'))['decision'] == 'block'
    state = L._tool_loop_ask_state_load()
    assert 's1' in state and state['s1']['decisions'] == ['create-1']
    assert L.tool_loop_creation_nudge(_event(session_id='s1')) == {}




def test_retro_signals_mature_into_a_project_candidate(monkeypatch, tmp_path):
    """Three matching retro signals across two sessions mature and reach the Stop verdict."""
    root = tmp_path / 'proj'
    (root / '.clacoto').mkdir(parents=True)
    retro = clacoto_retro_parse('```retro\n'
                                '{"searched_not_found": [{"query": "export invoice pdf", '
                                '"what_i_did_instead": "wrote a script"}]}\n```')
    now = time.time()
    for index, session in enumerate(('s1', 's1', 's2')):
        signal = {**retro, 'suggestions': [f'idea {index}']}
        assert S.tool_retro_signal_add(signal, session=session, project='proj',
                                       ts=now - index * 86400) is True
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: '')
    monkeypatch.setattr(L, '_synthetic_origin_env', lambda: '')
    monkeypatch.setattr(L, 'tool_find_roots_git_toplevel', lambda cwd: str(root))
    monkeypatch.setattr(L, 'tool_usage_bash_owner', lambda path: 'proj')
    monkeypatch.setattr(L, 'tool_usage_journal_load', lambda *a, **k: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_inventory', lambda path: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_signals', S.tool_retro_signal_rows)
    monkeypatch.setattr(L, 'tool_usage_decisions_state_load', lambda: {})
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions._memory_decisions',
                        lambda *a, **k: [])
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions._nearest_tools',
                        lambda *a, **k: [])
    assert config_setting_set({'loop.quiet_hours': ''})['ok']
    answer = L.tool_loop_creation_nudge(_event(cwd=str(root), session_id='s1'), compute=True)
    assert answer['decision'] == 'block'
    assert 'export_invoice_pdf' in answer['reason']


# ── fix 3: every verdict journaled as `loop.verdict`, plus the checked-and-empty stamp ──


def test_every_silent_path_journals_its_verdict_reason(tmp_path, monkeypatch):
    """Synthetic, quiet hours, disabled, stop-active, none-matured, error: each writes its line.

    Search: loop verdict suppression reasons journaling
    """
    journal = _journal(monkeypatch, tmp_path)
    _wire(monkeypatch, [])                        # a real-shaped report with no decisions
    assert config_setting_set({'loop.quiet_hours': ''})['ok']
    assert L.tool_loop_creation_nudge(_event(session_id='s-empty')) == {}
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: 'probe')
    assert L.tool_loop_creation_nudge(_event(session_id='s-syn')) == {}
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: '')
    assert config_setting_set({'loop.quiet_hours': '00:00-24:00'})['ok']
    assert L.tool_loop_creation_nudge(_event(session_id='s-quiet')) == {}
    assert config_setting_set({'loop.quiet_hours': ''})['ok']
    assert config_setting_set({'loop.enabled': False})['ok']
    assert L.tool_loop_creation_nudge(_event(session_id='s-off')) == {}
    assert config_setting_set({'loop.enabled': True})['ok']
    assert L.tool_loop_creation_nudge(_event(session_id='s-act', stop_hook_active=True)) == {}

    def boom(*a, **k):
        raise RuntimeError('decisions exploded')

    monkeypatch.setattr(L, 'tool_usage_decisions', boom)
    assert L.tool_loop_creation_nudge(_event(session_id='s-err')) == {}

    rows = _verdicts(journal)
    assert {one['reason'] for one in rows} == \
        {'none-matured', 'synthetic', 'quiet-hours', 'disabled', 'stop-hook-active', 'error'}
    empty = next(one for one in rows if one['reason'] == 'none-matured')
    assert empty['seen'] == 0 and empty['matured'] == 0 and empty['fired'] is False
    err = next(one for one in rows if one['reason'] == 'error')
    assert 'RuntimeError' in err['detail'] and 'decisions exploded' in err['detail']
    # the checked-and-empty stamp: the throttle state proves the loop woke and found nothing
    state = L._tool_loop_ask_state_load()
    assert state['s-empty']['empty_t'] and state['s-empty']['empty_seen'] == 0


def test_fired_rate_and_daily_verdicts_carry_counts_and_mode(tmp_path, monkeypatch):
    """The fire journals name/mode/thresholds; the same clock journals rate-limit, then daily-max.

    Search: loop verdict fired counts mode thresholds
    """
    journal = _journal(monkeypatch, tmp_path)
    _wire(monkeypatch, [_decision()])
    assert config_setting_set({'loop.quiet_hours': '', 'loop.ask_every': 60,
                               'loop.daily_max': 1})['ok']
    now = time.mktime((time.localtime().tm_year, time.localtime().tm_mon,
                       time.localtime().tm_mday, 10, 0, 0, 0, 0, -1))
    monkeypatch.setattr(L.time, 'time', lambda: now)
    assert L.tool_loop_creation_nudge(_event(session_id='s1'))['decision'] == 'block'
    assert L.tool_loop_creation_nudge(_event(session_id='s1')) == {}        # inside ask_every
    monkeypatch.setattr(L.time, 'time', lambda: now + 61 * 60)              # past the interval
    assert L.tool_loop_creation_nudge(_event(session_id='s1')) == {}        # daily_max reached

    rows = _verdicts(journal)
    assert [one['reason'] for one in rows] == ['fired', 'rate-limit', 'daily-max']
    fired = rows[0]
    assert fired['fired'] is True and fired['name'] == 'toy_tool'
    assert fired['scope'] == 'project' and fired['mode'] == 'auto'
    assert fired['seen'] == 1 and fired['matured'] == 1
    assert fired['threshold_occurrences'] == 3 and fired['threshold_sessions'] == 2
    assert fired['threshold_days'] == 2
    assert rows[1]['fired'] is False and rows[2]['fired'] is False


def test_full_chain_three_misses_over_two_sessions_mature_nudge_and_journal(tmp_path, monkeypatch):
    """Fix 2+3 end to end: 3 retro misses over 2 sessions → matured → auto nudge → verdict line.

    The live audit's missing chain, reproduced on fixtures: memory statements are the only
    create pipeline that runs, and the maturity law needs a real spread over sessions or days.
    Here a hand-solved intent is stated three times by two cards on two days; the Stop hook in
    the default auto mode must block with a direct create task, and `loop.verdict` must carry
    the numbers an auditor would otherwise reconstruct from silence.

    Search: full chain memory create maturity stop nudge verdict journal
    """
    import clacoto.tool_.outcome.outcome_base as B
    from clacoto.tool_.outcome.outcome import outcome_draft_explicit

    root = tmp_path / 'proj'
    (root / '.clacoto').mkdir(parents=True)
    monkeypatch.chdir(root)
    journal = _journal(monkeypatch, tmp_path)
    day0 = time.mktime((time.localtime().tm_year, time.localtime().tm_mon,
                        time.localtime().tm_mday, 10, 0, 0, 0, 0, -1))
    clock = [day0]
    monkeypatch.setattr(B.time, 'time', lambda: clock[0])
    record = {'outcome': 'Export the invoice as a PDF', 'kind': 'own-code', 'do': [],
              'look': [], 'avoid': '', 'guard': ''}
    for statement, (session, offset) in enumerate((('card-a', 0), ('card-a', 600),
                                                   ('card-b', 86400))):
        clock[0] = day0 + offset
        assert outcome_draft_explicit(root, 'export the invoice pdf', record,
                                      source='retro', session=session)
    assert statement == 2                             # three statements ran

    # the hook's surroundings stay test-owned: empty journal/signals/state, real decisions engine
    monkeypatch.setattr(L, 'tool_find_roots_git_toplevel', lambda p: str(root))
    monkeypatch.setattr(L, 'tool_usage_bash_owner', lambda p: 'proj')
    monkeypatch.setattr(L, 'tool_usage_journal_load', lambda *a, **k: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_inventory', lambda path: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_signals', lambda: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_state_load', lambda: {})
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: '')
    monkeypatch.setattr(L, '_synthetic_origin_env', lambda: '')
    assert config_setting_set({'loop.quiet_hours': ''})['ok']

    answer = L.tool_loop_creation_nudge(_event(cwd=str(root), session_id='main-sess'),
                                         compute=True)

    assert answer['decision'] == 'block'
    assert '1 project tool candidate ready' in answer['reason']
    assert 'Create the project tool directly' in answer['reason']
    rows = _verdicts(journal)
    fired = [one for one in rows if one['fired']]
    assert len(fired) == 1, rows
    verdict = fired[0]
    assert verdict['reason'] == 'fired' and verdict['mode'] == 'auto'
    assert verdict['seen'] >= 1 and verdict['matured'] >= 1
    assert verdict['scope'] == 'project' and verdict['name']
    assert verdict['name'] in answer['reason']



def test_hook_only_starts_one_worker_and_never_runs_the_slow_report(monkeypatch, tmp_path):
    """The Stop hook only starts a detached worker; it never calls the slow report in the hook."""
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.delenv('CLACOTO_STATS_REFRESH', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    _wire(monkeypatch, [], sync=False)

    def never_run(*args, **kwargs):
        raise AssertionError('the hook ran the slow report')

    monkeypatch.setattr(L, 'tool_usage_decisions', never_run)
    spawned = []

    class FakeChild:
        pid = 4242

    def fake_popen(argv, **kwargs):
        spawned.append(argv)
        return FakeChild()

    monkeypatch.setattr(subprocess, 'Popen', fake_popen)
    assert L.tool_loop_creation_nudge(_event(session_id='slow')) == {}
    assert len(spawned) == 1
    assert any('tool_loop_worker' in str(arg) for arg in spawned[0])


def test_two_stops_with_empty_result_compute_once_per_project(monkeypatch, tmp_path):
    """An empty worker result is still attempted at most once per ask_every minutes."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.delenv('CLACOTO_STATS_REFRESH', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    _wire(monkeypatch, [], sync=False)
    spawned = []

    class FakeChild:
        pid = 4343

    monkeypatch.setattr(subprocess, 'Popen',
                        lambda argv, **kwargs: (spawned.append(argv), FakeChild())[1])
    root = Path('/tmp/proj')
    assert config_setting_set({'loop.ask_every': 60, 'loop.quiet_hours': ''})['ok']
    first = L.tool_loop_creation_nudge(_event(session_id='empty-1'))
    assert first == {} and len(spawned) == 1
    V.tool_loop_verdict_save(root, {
        'schema': 1, 'root': str(root.resolve()), 'project': 'proj', 'computed_t': time.time(),
        'ok': True, 'error': '', 'seen': 0, 'threshold': {}, 'threshold_warning': '',
        'candidates': []})
    second = L.tool_loop_creation_nudge(_event(session_id='empty-1'))
    assert second == {} and len(spawned) == 1
    assert L._tool_loop_ask_state_load()['empty-1']['empty_t']


def test_a_verdict_of_the_previous_release_is_computed_again(monkeypatch):
    """A young verdict computed before the running environment was released is not used."""
    record = {'ok': True, 'computed_t': 1000.0}
    monkeypatch.setattr(V, 'clacoto_stats_cache_released_t', lambda: 999.0)
    assert V.tool_loop_verdict_fresh(record, now=1010.0) is True
    monkeypatch.setattr(V, 'clacoto_stats_cache_released_t', lambda: 1001.0)
    assert V.tool_loop_verdict_fresh(record, now=1010.0) is False


def test_stale_verdict_is_not_offered_and_ready_verdict_is_offered_once(monkeypatch, tmp_path):
    """A ready verdict is offered on the next Stop; an old one waits for a refresh."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'decisions.json'))
    _wire(monkeypatch, [_decision()], sync=False)
    monkeypatch.setattr(L, '_tool_loop_worker_start', lambda *a, **k: False)
    assert config_setting_set({'loop.ask_every': 60, 'loop.quiet_hours': '',
                               'loop.create_min_occurrences': 3})['ok']
    root = Path('/tmp/proj')
    now = time.time()
    V.tool_loop_verdict_compute(root, 'proj', now=now)
    first = L.tool_loop_creation_nudge(_event(session_id='offer-1'))
    assert first['decision'] == 'block'
    second = L.tool_loop_creation_nudge(_event(session_id='offer-1'))
    assert second == {}
    V.tool_loop_verdict_compute(root, 'proj', now=now - V.TOOL_LOOP_VERDICT_MAX_AGE_S - 1)
    stale = L.tool_loop_creation_nudge(_event(session_id='stale-1'))
    assert stale == {}


def test_decided_or_created_candidate_is_dropped_after_computation(monkeypatch, tmp_path):
    """A candidate settled since the verdict, or whose created file now exists, is not offered."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    state_path = tmp_path / 'decisions.json'
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(state_path))
    root = tmp_path / 'proj'
    root.mkdir()
    monkeypatch.setattr(L, 'tool_find_roots_git_toplevel', lambda cwd: str(root))
    monkeypatch.setattr(L, 'tool_usage_bash_owner', lambda owner: 'proj')
    _wire(monkeypatch, [_decision(suggest={
        'name': 'toy_tool', 'scope': 'project', 'place': '.clacoto/tools/toy_/toy_tool.py'})],
          sync=False)
    monkeypatch.setattr(L, '_tool_loop_worker_start', lambda *a, **k: False)
    assert config_setting_set({'loop.ask_every': 60, 'loop.quiet_hours': '',
                               'loop.create_min_occurrences': 3})['ok']
    now = time.time()
    V.tool_loop_verdict_compute(root, 'proj', now=now)
    state_path.write_text(json.dumps({'create-1': {'action': 'later', 'ts': now + 1}}),
                          encoding='utf-8')
    decided = L.tool_loop_creation_nudge(_event(cwd=str(root), session_id='decided-1'))
    assert decided == {}
    state_path.write_text('{}', encoding='utf-8')
    place = root / '.clacoto' / 'tools' / 'toy_' / 'toy_tool.py'
    place.parent.mkdir(parents=True)
    place.write_text('# toy\n', encoding='utf-8')
    created = L.tool_loop_creation_nudge(_event(cwd=str(root), session_id='created-1'))
    assert created == {}


def test_dead_worker_lock_is_recovered_for_a_new_start(monkeypatch, tmp_path):
    """A lock naming a dead pid is stale immediately and the next due tick starts a worker."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.delenv('CLACOTO_STATS_REFRESH', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    _wire(monkeypatch, [], sync=False)
    assert config_setting_set({'loop.ask_every': 60, 'loop.quiet_hours': ''})['ok']
    root = Path('/tmp/proj')
    lock = V.tool_loop_verdict_lock_path(root)
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text('999999 ' + str(time.time()) + '\n', encoding='utf-8')
    spawned = []

    class FakeChild:
        pid = 4444

    monkeypatch.setattr(subprocess, 'Popen',
                        lambda argv, **kwargs: (spawned.append(argv), FakeChild())[1])
    assert L.tool_loop_creation_nudge(_event(session_id='dead-1')) == {}
    assert len(spawned) == 1


def test_a_tool_of_an_installed_add_on_is_not_improved_from_this_project():
    """Only a tool of this very project is its own; the core and every add-on live in their repositories."""
    from clacoto.tool_.tool_loop_creation import _tool_loop_improve_scope
    rows = [{'module': 'mine', 'project_owned': True, 'same_project': True},
            {'module': 'addon', 'project_owned': True, 'same_project': False},
            {'module': 'core', 'project_owned': False, 'same_project': False}]
    assert [_tool_loop_improve_scope({'improve_tool': one['module']}, rows) for one in rows] == [
        'project', 'universal', 'universal']


def _journal(monkeypatch, tmp_path):
    """Point the unified journal at a temp file and answer with its path."""
    path = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(path))
    return path


_ANSI_CODE_RE = re.compile(re.escape(draw.RESET[0]) + r'\[([0-9;]*)m')


def _painted_segments(line):
    """The `(code, text)` segments of one painted line, with the active role code."""
    segments = []
    active = ''
    dim = False
    pos = 0
    for match in _ANSI_CODE_RE.finditer(line):
        if match.start() > pos:
            code = draw.DIM_BLUE if dim and active == draw.BASE else active
            segments.append((code, line[pos:match.start()]))
        params = match.group(1)
        if params == '0':
            active = ''
            dim = False
        elif params == '2':
            dim = True
        else:
            active = match.group(0)
        pos = match.end()
    if pos < len(line):
        code = draw.DIM_BLUE if dim and active == draw.BASE else active
        segments.append((code, line[pos:]))
    return segments


def _widget_lines(widget):
    """The widget's parts split on Break into one part list per drawn line."""
    lines, current = [], []
    for part in widget.parts:
        if isinstance(part, Break):
            lines.append(current)
            current = []
        else:
            current.append(part)
    if current:
        lines.append(current)
    return lines


def _part_tone(line, text):
    """The tone of the Span with exactly this text on the line; None when absent or a Topic."""
    return next((part.tone for part in line if isinstance(part, Span) and part.text == text),
                None)


def _line_has_topic(line, text):
    """Whether the line carries a Topic with exactly this unquoted text."""
    return any(isinstance(part, Topic) and part.text == text for part in line)


def _verdicts(path):
    """The `loop.verdict` payloads written so far, payload keys spread into the row."""
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
    return [dict(one['payload'], kind=one['kind'], session=one.get('session', ''))
            for one in rows if one.get('kind') == 'loop.verdict']


def _decision(**overrides):
    row = {'id': 'create-1', 'kind': 'create', 'key': 'toy', 'title': 'toy',
           'weight': 9.0, 'occurrences': 3, 'sessions': 2, 'days': 2,
           'suggest': {'name': 'toy_tool', 'scope': 'project'}}
    row.update(overrides)
    return row


def _event(**overrides):
    row = {'session_id': 's1', 'cwd': '/tmp/proj', 'stop_hook_active': False}
    row.update(overrides)
    return row


def _wire(monkeypatch, report, sync=True):
    """Stub the event/inventory/signal/state and report calls the hook reads.

    By default the background start is replaced by an in-process synchronous compute, so the
    hook's offer logic is exercised from the report fixture; the background tests pass
    `sync=False` and stub the spawn instead.
    """
    monkeypatch.setattr(L, 'tool_find_roots_git_toplevel', lambda cwd: str(cwd))
    monkeypatch.setattr(L, 'tool_usage_bash_owner', lambda root: 'proj')
    monkeypatch.setattr(L, 'tool_usage_journal_load', lambda *a, **k: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_inventory', lambda root: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_signals', lambda: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_state_load', lambda: {})
    monkeypatch.setattr(L, 'tool_usage_decisions', lambda *a, **k: {'decisions': report})
    monkeypatch.setattr(L, 'tool_usage_decisions_task', lambda decision: 'TASK-TEXT')
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: '')
    monkeypatch.setattr(L, '_synthetic_origin_env', lambda: '')
    if sync:
        def _sync_start(root, project, now, ask_every):
            L.tool_loop_verdict_compute(root, project, now=now)
            return False

        monkeypatch.setattr(L, '_tool_loop_worker_start', _sync_start)


def _create_mode_setting(monkeypatch, value):
    """Point the hook's project mode reader at one value for this test."""
    _setting_value(monkeypatch, L.TOOL_LOOP_CREATE_MODE_SETTING, value)


def _universal_create_mode_setting(monkeypatch, value):
    """Point the hook's universal mode reader at one value for this test."""
    _setting_value(monkeypatch, L.TOOL_LOOP_UNIVERSAL_CREATE_MODE_SETTING, value)


def _setting_value(monkeypatch, setting, value):
    real = L.config_setting_get
    monkeypatch.setattr(L, 'config_setting_get',
                        lambda key, default=None, env=None: value
                        if key == setting else real(key, default, env))
