"""One launch per event: an add-on joins by its declaration and cannot break the others.

Search: tests of one process per event, add-on hook declaration tests
"""
import io
import json
import types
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
    monkeypatch.setattr(engine, '_clacoto_hook_journal_timing', lambda *_: None)
    monkeypatch.setattr(every, 'hook_record_discover', lambda: {'records': [], 'errors': []})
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


def test_records_run_once_in_order_with_the_canonical_tool_spelling(monkeypatch):
    """Fitting records of one package are one run, in discovery order, with `Bash` spelled as declared."""
    from clacoto.hook_.hook_record import HookRecord

    records = [
        HookRecord(name='bashy', events=('PreToolUse',), kind='gate',
                   run='demo_hooks:deny', tools=('Bash',), package='demo'),
        HookRecord(name='anyway', events=('PreToolUse',), kind='record',
                   run='demo_hooks:tell', tools=(), package='demo'),
        HookRecord(name='writer', events=('PreToolUse',), kind='gate',
                   run='demo_hooks:deny', tools=('Write',), package='demo'),
    ]
    monkeypatch.setattr(every, 'hook_record_discover',
                        lambda: {'records': records, 'errors': []})
    monkeypatch.setattr(every, 'clacoto_hook_event_plugins', lambda **_: [])
    seen = []
    monkeypatch.setattr(engine, 'clacoto_hook_run',
                        lambda event, matcher, data, checks, events: seen.append((data, checks, events))
                        or {'answer': {}})
    monkeypatch.setattr(engine, 'clacoto_hook_report', lambda label, *_: seen.append(label))
    every.clacoto_hook_event_run(
        'PreToolUse', {'hook_event_name': 'PreToolUse', 'tool_name': 'bash'}, host='dsh')
    data, checks, events = seen[0]
    assert data['tool_name'] == 'Bash'                       # the canonical spelling, not `bash`
    assert events == {('PreToolUse', ''): ('bashy', 'anyway')}  # the Write record does not fit
    assert checks['bashy']['tools'] == ('Bash',) and checks['anyway']['kind'] == 'record'
    assert seen[1] == 'PreToolUse'


def test_an_add_on_hook_gets_the_common_widget_through_the_registry(monkeypatch):
    """The DSH host's own way: a record carries `does`/`widget_on` into the engine's checks."""
    from clacoto.hook_.hook_record import HookRecord
    import clacoto_tools.config_.config_setting as _cfg
    monkeypatch.setattr(_cfg, 'config_setting_get', lambda key, default=None: [])
    records = [
        HookRecord(name='alive', events=('PreToolUse',), kind='show',
                   run='demo_hooks:tell', tools=('Read',), package='demo',
                   does='no second look at what a working subagent reads', widget_on=True),
    ]
    monkeypatch.setattr(every, 'hook_record_discover',
                        lambda: {'records': records, 'errors': []})
    monkeypatch.setattr(every, 'clacoto_hook_event_plugins', lambda **_: [])
    def tell(data):
        return {'hookSpecificOutput': {'additionalContext':
            'Wait for the working card. The rest is detail.'}}
    module = types.ModuleType('demo_hooks')
    setattr(module, 'tell', tell)
    monkeypatch.setitem(sys.modules, 'demo_hooks', module)

    answer = every.clacoto_hook_event_run(
        'PreToolUse', {'hook_event_name': 'PreToolUse', 'tool_name': 'Read'}, host='dsh')

    assert answer['hookSpecificOutput']['additionalContext'] == \
        'Wait for the working card. The rest is detail.'
    from clacoto.widget_.widget_terminal import _widget_terminal_plain
    plain = _widget_terminal_plain(answer['systemMessage'])
    assert '[TOLD AGENT]' in plain.split('\n')[0]
    assert plain.split('\n')[1] == 'Wait for the working card.'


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


def test_a_record_stands_only_at_its_hosts(monkeypatch):
    """A record with `hosts` runs for that host and not for `claude`, even switched on."""
    from clacoto.hook_.hook_record import HookRecord

    records = [HookRecord(name='dsh_only', events=('Stop',), kind='gate',
                          run='demo_hooks:deny', hosts=('dsh',), package='demo')]
    monkeypatch.setattr(every, 'hook_record_discover', lambda: {'records': records, 'errors': []})
    monkeypatch.setattr(every, 'clacoto_hook_event_plugins', lambda **_: [])
    ran = []
    monkeypatch.setattr(engine, 'clacoto_hook_run', lambda *a, **k: ran.append(a[0]) or {'answer': {}})
    data = {'hook_event_name': 'Stop'}
    every.clacoto_hook_event_run('Stop', data, host='claude')
    assert ran == []
    every.clacoto_hook_event_run('Stop', data, host='dsh')
    assert ran == ['Stop']


def test_an_add_on_record_needs_the_claude_switch_but_not_for_another_host(monkeypatch):
    """For `claude` a package must be switched on; for `dsh` an installed package is enough."""
    from clacoto.hook_.hook_record import HookRecord

    records = [HookRecord(name='demo_hook', events=('Stop',), kind='gate',
                          run='demo_hooks:deny', package='demo')]
    monkeypatch.setattr(every, 'hook_record_discover', lambda: {'records': records, 'errors': []})
    monkeypatch.setattr(every, 'clacoto_hook_event_plugins', lambda **_: [])
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_plugin_enabled',
                        lambda name, cwd=None, home=None: False)
    ran = []
    monkeypatch.setattr(engine, 'clacoto_hook_run', lambda *a, **k: ran.append(a[0]) or {'answer': {}})
    every.clacoto_hook_event_run('Stop', {'hook_event_name': 'Stop'}, host='claude')
    assert ran == []
    every.clacoto_hook_event_run('Stop', {'hook_event_name': 'Stop'}, host='dsh')
    assert ran == ['Stop']


def test_the_package_ceiling_is_the_largest_timeout_of_its_chosen_records(tmp_path, monkeypatch, capsys):
    """A slow record is cut at the largest timeout of the package, not its own smaller one."""
    from clacoto.hook_.hook_record import HookRecord

    module = tmp_path / 'demo_hooks.py'
    module.write_text("import time\ndef slow(data):\n    time.sleep(1)\n    return {'additionalContext': 'late'}\n"
                      "def quick(data):\n    return {}\n")
    sys.path.insert(0, str(tmp_path))
    records = [
        HookRecord(name='quick', events=('PreToolUse',), kind='record',
                   run='demo_hooks:quick', tools=('Bash',), timeout=0.05, package='demo'),
        HookRecord(name='slow', events=('PreToolUse',), kind='gate',
                   run='demo_hooks:slow', tools=('Bash',), timeout=0.3, package='demo'),
    ]
    monkeypatch.setattr(every, 'hook_record_discover', lambda: {'records': records, 'errors': []})
    monkeypatch.setattr(every, 'clacoto_hook_event_plugins', lambda **_: [])
    monkeypatch.setattr(engine, '_clacoto_hook_journal_timing', lambda *_: None)
    monkeypatch.setenv(every.CLACOTO_HOOK_EVENT_HOST_ENV, 'dsh')
    answer = every.clacoto_hook_event_run(
        'PreToolUse', {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash'})
    assert answer == {}                                       # the slow one was cut, the quick one silent
    assert 'stopped over the 300 ms ceiling' in capsys.readouterr().err


def test_a_discovery_error_is_one_line_and_the_next_package_answers(monkeypatch, capsys):
    """A broken package from discovery costs one line; the core still answers."""
    from clacoto.hook_.hook_record import HookRecord

    records = [HookRecord(name='core_hook', events=('Stop',), kind='gate',
                          run='demo_hooks:deny', package='clacoto')]
    monkeypatch.setattr(every, 'hook_record_discover', lambda: {
        'records': records, 'errors': [{'package': 'broken', 'reason': 'its HOOKS do not import'}]})
    monkeypatch.setattr(every, 'clacoto_hook_event_plugins', lambda **_: [])
    monkeypatch.setattr(engine, 'clacoto_hook_run',
                        lambda *a, **k: {'answer': {'decision': 'block', 'reason': 'core says'}})
    assert every.clacoto_hook_event_run('Stop', {'hook_event_name': 'Stop'})['reason'] == 'core says'
    err = capsys.readouterr().err
    assert 'broken' in err and 'its HOOKS do not import' in err


def test_an_add_on_in_both_paths_runs_once_through_the_group(addon, monkeypatch):
    """An add-on with a group record and a registry.json is asked through the group only."""
    from clacoto.hook_.hook_record import HookRecord

    root = addon('evboth', 'tell')                            # the old path would say `evboth ...`
    sys.path.insert(0, str(root / 'hooks'))                   # the uninstalled add-on's floor
    records = [HookRecord(name='evboth_hook', events=('PreToolUse',), kind='gate',
                          run='evboth_hooks:deny', tools=('Bash',), package='evboth')]
    monkeypatch.setattr(every, 'hook_record_discover', lambda: {'records': records, 'errors': []})
    monkeypatch.setenv(every.CLACOTO_HOOK_EVENT_HOST_ENV, 'dsh')
    said = _ask()
    assert said['hookSpecificOutput']['permissionDecisionReason'] == 'evboth says no'
    assert 'additionalContext' not in said['hookSpecificOutput']



def test_an_add_on_of_the_group_is_not_asked_by_its_old_file(addon, monkeypatch):
    """Its records stand at another event: the old `registry.json` of the add-on still stays silent."""
    from clacoto.hook_.hook_record import HookRecord

    addon('evother', 'tell')
    records = [HookRecord(name='evother_stop', events=('Stop',), kind='show', run='x:y', package='evother')]
    monkeypatch.setattr(every, 'hook_record_discover', lambda: {'records': records, 'errors': []})
    assert _ask() == {}


def _ask(tool='Bash'):
    return every.clacoto_hook_event_run('PreToolUse', {'hook_event_name': 'PreToolUse', 'tool_name': tool})
