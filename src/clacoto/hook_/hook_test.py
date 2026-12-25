"""Tests for the core HOOKS declaration and the tables derived from it.

Search: core hook records test, derive CLACOTO_HOOK_CHECKS from HOOKS, stray_file kind by event.
"""
import pytest

from clacoto.clacoto import clacoto_hook as ch
from clacoto.hook_.hook import HOOKS
from clacoto.hook_.hook_record import HookRecord


def test_hooks_are_valid_records_with_unique_name_event():
    """Every HOOKS entry is a HookRecord and no (name, event) repeats in the core list."""
    assert HOOKS and all(isinstance(one, HookRecord) for one in HOOKS)
    seen = [(one.name, event) for one in HOOKS for event in one.events]
    assert len(seen) == len(set(seen))


def test_hooks_keep_the_run_order_of_the_old_rows():
    """Records run in the old rows' order: `loop` first at Stop, the write gates first at PreToolUse."""
    pre = [one.name for one in HOOKS if 'PreToolUse' in one.events]
    assert pre[:3] == ['find_first', 'tool_exists', 'tool_shadow']
    assert pre.index('shared_tmp') < pre.index('test_sandbox') < pre.index('deploy')
    stop = [one.name for one in HOOKS if 'Stop' in one.events]
    assert stop[0] == 'loop'


def test_a_kind_by_event_check_is_several_records():
    """`stray_file` is a gate at PreToolUse and a record at UserPromptSubmit and Stop."""
    stray = [one for one in HOOKS if one.name == 'stray_file']
    assert {one.events[0]: one.kind for one in stray} == {
        'PreToolUse': 'gate', 'UserPromptSubmit': 'record', 'Stop': 'record'}
    assert all(one.tools == ('Bash',) for one in stray if one.events == ('PreToolUse',))
    assert all(one.tools == () for one in stray if one.events != ('PreToolUse',))


def test_derived_checks_match_the_old_shape():
    """The derived CLACOTO_HOOK_CHECKS keeps file, tools, kind, budgets and valves."""
    checks = ch.CLACOTO_HOOK_CHECKS
    assert checks['stray_file']['kind'] == 'record'
    assert checks['stray_file']['kind_by_event'] == {'PreToolUse': 'gate'}
    assert checks['stray_file']['file'] == 'src/clacoto/hook_/claude_hook/gate/claude_hook_gate_stray_file.py'
    assert checks['find_first']['tools'] == ('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash')
    assert checks['tool_usage']['budget_ms'] == 400
    assert checks['loop']['budget_ms'] == 200
    assert checks['code_review']['valve'] == 'CLAUDE_GATE_CODE_REVIEW_PASS'
    assert checks['tool_stats']['tools'] == ()
    assert 'kind_by_event' not in checks['find_first']


def test_derived_events_group_records_on_event_and_tools():
    """The derived wiring groups records by (event, tools); UserPromptSubmit and Stop stay one row."""
    events = ch.CLACOTO_HOOK_EVENTS
    assert events[('UserPromptSubmit', '')] == \
        ('stray_file', 'tool_stats', 'stats_refresh', 'outcome_draft')
    assert events[('Stop', '')] == ('loop', 'stray_file', 'outcome_draft', 'outcome')
    assert events[('PreToolUse', 'Bash')] == ('shared_tmp', 'test_sandbox', 'deploy', 'stray_file')
    assert events[('PreToolUse', 'Write|Edit|MultiEdit|NotebookEdit')] == ('tool_exists', 'tool_shadow')
    assert events[('PostToolUse', 'Bash')] == ('recipe_show', 'tool_usage')
    assert events[('PostToolUse', '')] == ('retro_in',)


def test_derivation_of_synthetic_records():
    """Tools union, the majority kind and the per-event kind split come from the records."""
    hooks = [
        HookRecord(name='demo', events=('Stop',), kind='record', run='demo:demo', tools=('Bash',)),
        HookRecord(name='demo', events=('PreToolUse',), kind='gate', run='demo:demo',
                   tools=('Write',), valve='DEMO_PASS'),
        HookRecord(name='other', events=('Stop',), kind='gate', run='other:other', tools=()),
    ]
    checks = ch._clacoto_hook_checks_from_hooks(hooks)
    assert checks['demo']['kind'] == 'record'          # one record kind wins on the first record
    assert checks['demo']['kind_by_event'] == {'PreToolUse': 'gate'}
    assert checks['demo']['tools'] == ('Bash', 'Write')
    assert checks['demo']['valve'] == 'DEMO_PASS'
    assert ch._clacoto_hook_events_from_hooks(hooks) == {
        ('Stop', 'Bash'): ('demo',), ('PreToolUse', 'Write'): ('demo',), ('Stop', ''): ('other',)}


def test_every_record_run_points_at_a_real_file():
    """A record's run module is a file under hooks/ — the registration string the wiring reads."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    for record in HOOKS:
        module = record.run.partition(':')[0]
        assert (root / 'src' / (module.replace('.', '/') + '.py')).is_file(), record.run
