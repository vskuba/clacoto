"""One launch per event: an add-on joins by its declaration and cannot break the others.

Search: tests of one process per event, add-on hook declaration tests
"""
import io
import json
import os
import sys
import time

import pytest

from clacoto.clacoto import clacoto_hook as engine
from clacoto.clacoto import clacoto_hook_event as every

BODY = '''
import os, time
def deny(data): return {{'permissionDecision': 'deny', 'permissionDecisionReason': '{name} says no'}}
def tell(data): return {{'additionalContext': '{name} ' + os.environ.get('CLAUDE_PLUGIN_ROOT', 'no root')}}
def slow(data): time.sleep(5); return {{'additionalContext': 'late'}}
def leave(data): raise SystemExit(3)
def declare():
    checks = {{one: {{'module': '{name}_hooks', 'func': one, 'tools': (), 'kind': 'gate', 'budget_ms': 100}}
              for one in ('deny', 'tell', 'slow', 'leave')}}
    return {{'checks': checks, 'events': {{('PreToolUse', 'Read|Bash'): ({row!r},)}},
            'timeouts': {{'PreToolUse': {wait}}}}}
'''


@pytest.fixture
def addon(tmp_path, monkeypatch):
    """Make an add-on with one check of its own and switch it on; the core has no checks here."""
    monkeypatch.setattr(engine, 'CLACOTO_HOOK_EVENTS', {})
    monkeypatch.setattr(engine, '_clacoto_hook_journal_timing', lambda *_: None)
    monkeypatch.setattr(sys, 'path', list(sys.path))
    roots = []

    def make(name, row='tell', wait=5, declared=None, body=BODY):
        root = tmp_path / name
        (root / 'hooks').mkdir(parents=True)
        (root / 'hooks' / f'{name}_hooks.py').write_text(body.format(name=name, row=row, wait=wait))
        (root / 'hooks' / 'registry.json').write_text(
            json.dumps(declared or {'contract': 1, 'declare': f'{name}_hooks:declare'}))
        roots.append(str(root))
        monkeypatch.setenv(every.CLACOTO_HOOK_EVENT_PLUGINS_ENV, os.pathsep.join(roots))
        return root
    return make


def test_every_stop_keeps_its_reason_and_the_context_of_the_others(addon):
    """Two add-ons stop the call: both reasons are shown, and the context of the third one stays."""
    addon('evone', 'deny')
    addon('evtwo', 'tell')
    addon('evthree', 'deny')
    said = _ask()['hookSpecificOutput']
    assert said['permissionDecision'] == 'deny'
    assert said['permissionDecisionReason'] == 'evone says no\n\nevthree says no'
    assert said['additionalContext'].startswith('evtwo ')


def test_an_add_on_is_asked_only_about_its_tools(addon):
    """The matcher of an add-on row still decides which tools it sees."""
    addon('evtools')
    assert _ask('Write') == {}
    assert _ask('Read')


def test_the_plugin_variables_of_the_core_are_not_shown_to_an_add_on(addon, monkeypatch):
    """An add-on must not take the folder of the core for its own."""
    addon('evenv')
    monkeypatch.setenv('CLAUDE_PLUGIN_ROOT', '/the/core')
    assert _ask()['hookSpecificOutput']['additionalContext'] == 'evenv no root'
    assert os.environ['CLAUDE_PLUGIN_ROOT'] == '/the/core'


@pytest.mark.parametrize('broken, word', [
    ({'row': 'slow', 'wait': 0.05}, 'stopped over the 50 ms ceiling'),
    ({'row': 'leave'}, 'SystemExit'),
    ({'declared': {'contract': 7}}, 'expected contract 1'),
    ({'declared': {'contract': 1, 'declare': 'no_such_module:declare'}}, 'ModuleNotFoundError'),
])
def test_a_broken_add_on_is_named_and_the_next_one_answers(addon, capsys, broken, word):
    """A slow, leaving or badly declared add-on costs only its own answer."""
    addon('evbroken', **broken)
    addon('evalive')
    said = _ask()
    assert said['hookSpecificOutput']['additionalContext'].startswith('evalive')
    err = capsys.readouterr().err
    assert 'evbroken' in err and word in err


def test_only_switched_on_plugins_with_a_declaration_join(tmp_path, monkeypatch):
    """A switched-off plugin is not asked, one without a declaration starts itself."""
    home = tmp_path / 'home'
    roots = {name: tmp_path / name for name in ('joined', 'off', 'former')}
    for name, root in roots.items():
        (root / 'hooks').mkdir(parents=True)
        if name != 'former':
            (root / 'hooks' / 'registry.json').write_text('{"contract": 1}')
    (home / '.claude' / 'plugins').mkdir(parents=True)
    (home / '.claude' / 'plugins' / 'installed_plugins.json').write_text(json.dumps(
        {'plugins': {f'{name}@m': [{'installPath': str(root)}] for name, root in roots.items()}}))
    (home / '.claude' / 'settings.json').write_text(json.dumps(
        {'enabledPlugins': {'joined@m': True, 'off@m': False, 'former@m': True}}))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.delenv(every.CLACOTO_HOOK_EVENT_PLUGINS_ENV, raising=False)
    found = every.clacoto_hook_event_plugins(cwd=str(tmp_path), home=str(home))
    assert [name for name, *_ in found] == ['joined']


def test_the_core_runs_every_row_the_call_fits_once(monkeypatch):
    """The rows with and without a matcher are one run, and a check named twice runs once."""
    seen = []
    monkeypatch.setattr(engine, 'clacoto_hook_run',
                        lambda event, matcher, data, checks, events: seen.append(events) or {'answer': {}})
    monkeypatch.setattr(engine, 'clacoto_hook_report', lambda label, *_: seen.append(label))
    monkeypatch.setattr(engine, 'CLACOTO_HOOK_EVENTS', {
        ('PreToolUse', 'Write'): ('a',), ('PreToolUse', 'Bash'): ('b', 'c'), ('PreToolUse', ''): ('c', 'd')})
    monkeypatch.setenv(every.CLACOTO_HOOK_EVENT_PLUGINS_ENV, os.pathsep)
    _ask()
    assert seen == [{('PreToolUse', ''): ('b', 'c', 'd')}, 'PreToolUse:Bash']


def test_the_command_line_answers_for_the_whole_event(addon, monkeypatch, capsys):
    """`every:<Event>` on the command line reaches the add-ons."""
    addon('evcli')
    data = json.dumps({'hook_event_name': 'PreToolUse', 'tool_name': 'Bash'}).encode()
    monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(data)))
    assert engine.clacoto_hook_main(['every:PreToolUse']) == 0
    assert 'evcli' in capsys.readouterr().out


def test_an_inner_ceiling_gives_the_outer_one_its_time_back():
    """A finished inner ceiling must not switch the outer one off."""
    with pytest.raises(engine.ClacotoHookCut):
        with engine.clacoto_hook_ceiling(150):
            with engine.clacoto_hook_ceiling(5000):
                pass
            time.sleep(3)


def _ask(tool='Bash'):
    return every.clacoto_hook_event_run('PreToolUse', {'hook_event_name': 'PreToolUse', 'tool_name': tool})
