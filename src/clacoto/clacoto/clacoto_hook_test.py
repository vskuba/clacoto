


"""Checks for the core hook dispatcher: order and kinds, the first deny, one merged JSON.

The checks themselves are replaced by stubs registered under fake module names — here the
wiring of the dispatcher is verified (whom it calls, in what order, what it prints), not the
subject of every check; those have their own tests. The end of the file runs the migrated
events live, through `hooks/hook.sh`, on a fake project and a temporary HOME.

Search: core dispatcher tests, checks order kinds deny merge
"""

import importlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from clacoto.clacoto import clacoto_hook as ch


ROOT = Path(__file__).resolve().parents[3]     # the checkout root: hooks/hook.sh lives there


def test_parse_target_splits_event_and_matcher():
    """`Event[:matcher]` becomes the table's key; anything that is not a target — None."""
    assert ch.clacoto_hook_parse_target('Stop') == ('Stop', '')
    assert ch.clacoto_hook_parse_target('PostToolUse:Write|Edit|MultiEdit') \
        == ('PostToolUse', 'Write|Edit|MultiEdit')
    for foreign in ('', 'pre-bash', 'src/clacoto/hook_/claude_hook/x.py', 'A:b:c', 'Bash!'):   # 'session' fits the shape, the table rejects it — see `is_target`
        assert ch.clacoto_hook_parse_target(foreign) is None, foreign


def test_is_target_answers_only_for_registered_rows():
    """A row of the events table is a wiring argument; an unregistered event — not."""
    assert ch.clacoto_hook_is_target('Stop')
    assert ch.clacoto_hook_is_target('PostToolUse:Write|Edit|MultiEdit')
    assert not ch.clacoto_hook_is_target('SessionEnd')          # the shape fits, the row is absent
    assert not ch.clacoto_hook_is_target('pre-bash')


def test_target_checks_and_names():
    """The checks of a target come in the table's order; the names are the wiring strings."""
    # The Stop row runs `loop` FIRST (the audit of 2026-12-21: a slow sibling must never
    # starve the only hook that can grow the toolbox — see the wiring comment).
    assert ch.clacoto_hook_target_checks('Stop') == ('loop', 'outcome_draft', 'outcome')
    assert ch.clacoto_hook_target_checks('SessionEnd') == ()
    assert set(ch.clacoto_hook_target_names()) == \
        {f'{event}:{matcher}' if matcher else event for event, matcher in ch.CLACOTO_HOOK_EVENTS}


def test_merge_joins_context_and_message_first_deny_wins():
    """Contexts and messages join with \\n; the second deny is dropped with its reason."""
    merged = ch.clacoto_hook_answer_merge('UserPromptSubmit', [
        {'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': 'one'}},
        {'additionalContext': 'two', 'systemMessage': 'say this'},
        {'decision': 'block', 'reason': 'the first stop'},
        {'decision': 'block', 'reason': 'the second stop'},
        {'systemMessage': 'and this'}])

    assert merged['hookSpecificOutput']['additionalContext'] == 'one\ntwo'
    assert merged['systemMessage'] == 'say this\nand this'
    assert merged['decision'] == 'block' and merged['reason'] == 'the first stop'


def test_merge_drops_a_later_deny_message_with_its_reason():
    """Two denies: the later one drops its systemMessage with its reason; the rest stay."""
    merged = ch.clacoto_hook_answer_merge('PreToolUse', [
        {'permissionDecision': 'deny', 'permissionDecisionReason': 'first',
         'systemMessage': 'first message'},
        {'permissionDecision': 'deny', 'permissionDecisionReason': 'second',
         'systemMessage': 'second message'},
        {'systemMessage': 'a show that stopped nothing'}])

    assert merged['hookSpecificOutput']['permissionDecisionReason'] == 'first'
    assert merged['systemMessage'] == 'first message\na show that stopped nothing'


def test_merge_keeps_one_form_pretooluse_denies_inside():
    """One output form per call (#31658): `PreToolUse` carries its deny inside hookSpecificOutput.

    Search: one output form hookSpecificOutput, pretooluse deny shape
    """
    merged = ch.clacoto_hook_answer_merge('PreToolUse', [
        {'permissionDecision': 'deny', 'permissionDecisionReason': 'search first'}])

    assert merged == {'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': 'search first'}}


def test_merge_carries_the_updated_input_and_deny_wins():
    """A PreToolUse check's updatedInput reaches the merged answer; a deny drops it."""
    merged = ch.clacoto_hook_answer_merge('PreToolUse', [
        {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                'updatedInput': {'prompt': 'x', 'model': 'm'}}},
        {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                'updatedInput': {'prompt': 'y'}}}])
    assert merged['hookSpecificOutput']['updatedInput'] == {'prompt': 'y', 'model': 'm'}
    denied = ch.clacoto_hook_answer_merge('PreToolUse', [
        {'hookSpecificOutput': {'updatedInput': {'prompt': 'x'}}},
        {'permissionDecision': 'deny', 'permissionDecisionReason': 'no'}])
    assert 'updatedInput' not in denied['hookSpecificOutput']
    assert denied['hookSpecificOutput']['permissionDecision'] == 'deny'


def test_merge_other_events_carry_the_top_level_decision():
    """The events whose docs keep the top-level form keep it — no flat context ever leaves."""
    merged = ch.clacoto_hook_answer_merge('PostToolUse', [
        {'decision': 'block', 'reason': 'look at the batch'}])

    assert merged == {'decision': 'block', 'reason': 'look at the batch'}
    assert 'hookSpecificOutput' not in merged
    assert ch.clacoto_hook_answer_merge('Stop', [{}]) == {}


def test_widgets_off_hides_only_the_person_text_and_keeps_the_agent_fields(fake, monkeypatch):
    """Off hides `systemMessage`; decision, reason and context stay byte for byte."""
    _widgets_off(monkeypatch, ['clacoto/speaker'])
    fake.add('speaker', kind='show', module='clacoto.fake_speaker',
             answers={'permissionDecision': 'deny', 'permissionDecisionReason': 'agent reason',
                      'systemMessage': 'human line',
                      'hookSpecificOutput': {'additionalContext': 'agent context'}}) \
        .event('PreToolUse', '', 'speaker')

    outcome = ch.clacoto_hook_run('PreToolUse', '', {'hook_event_name': 'PreToolUse'})

    assert outcome['answer'] == {'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': 'agent reason', 'additionalContext': 'agent context'}}


def test_widgets_off_shows_everything_when_the_list_is_empty(fake, monkeypatch):
    """On (an empty off list) the person text reaches the merged answer unchanged."""
    _widgets_off(monkeypatch, [])
    fake.add('speaker', kind='show', module='clacoto.fake_speaker',
             answers={'systemMessage': 'human line'}) \
        .event('PostToolUse', 'Write', 'speaker')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Write',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Write'})

    assert outcome['answer'] == {'systemMessage': 'human line'}


def test_widgets_off_failure_message_always_stays(fake, monkeypatch):
    """A broken hook's `[BROKEN]` line is shown even while its widget is off."""
    _widgets_off(monkeypatch, ['clacoto/speaker'])
    fake.add('speaker', kind='show', module='clacoto.fake_speaker',
             answers={'systemMessage': 'HOOK  [BROKEN]  "speaker"\nthe check was skipped: boom'}) \
        .event('PostToolUse', 'Write', 'speaker')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Write',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Write'})

    assert outcome['answer']['systemMessage'].startswith('HOOK  [BROKEN]')


def test_widgets_off_one_of_several_hooks_in_one_event(fake, monkeypatch):
    """In one event only the off hook's person text goes; its neighbours speak as usual."""
    _widgets_off(monkeypatch, ['clacoto/quiet_one'])
    fake.add('quiet_one', kind='show', module='clacoto.fake_quiet',
             answers={'systemMessage': 'quiet line'}) \
        .add('loud_one', kind='show', module='clacoto.fake_loud',
             answers={'systemMessage': 'loud line'}) \
        .event('PostToolUse', 'Write', 'quiet_one', 'loud_one')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Write',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Write'})

    assert outcome['answer'] == {'systemMessage': 'loud line'}


def test_widgets_off_default_hides_retro_and_keeps_the_contract(fake, monkeypatch):
    """The declared default is an empty list; `retro_out` stays off by its declaration."""
    from clacoto.settings_.settings import SETTINGS
    default = next(row.default for row in SETTINGS if row.key == 'hooks.widgets_off')
    assert default == []
    _widgets_off(monkeypatch, default)
    fake.add('retro_out', kind='gate', widget_on=False,
             module='clacoto.hook_.claude_hook.claude_hook_retro_out',
             answers={'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                             'updatedInput': {'prompt': 'run it with the contract'}},
                      'systemMessage': 'RETRO  [APPENDED]  "Bash"'}) \
        .event('PreToolUse', 'Bash', 'retro_out')

    outcome = ch.clacoto_hook_run('PreToolUse', 'Bash', {'hook_event_name': 'PreToolUse',
                                                         'tool_name': 'Bash'})

    assert outcome['answer'] == {'hookSpecificOutput': {
        'hookEventName': 'PreToolUse',
        'updatedInput': {'prompt': 'run it with the contract'}}}


def test_widgets_off_hidden_message_is_not_recorded(tmp_path, monkeypatch):
    """A hidden person text writes no store entry; an on one writes it."""
    from clacoto.clacoto import clacoto_hook_widgets as widgets
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    _widgets_off(monkeypatch, ['clacoto/speaker'])
    fake = _Fake(monkeypatch)
    fake.add('speaker', kind='show', module='clacoto.fake_speaker',
             answers={'systemMessage': 'hidden line'}) \
        .event('PostToolUse', 'Write', 'speaker')
    ch.clacoto_hook_run('PostToolUse', 'Write',
                        {'hook_event_name': 'PostToolUse', 'tool_name': 'Write'})
    assert list(tmp_path.glob('*.json')) == []
    _widgets_off(monkeypatch, [])
    ch.clacoto_hook_run('PostToolUse', 'Write',
                        {'hook_event_name': 'PostToolUse', 'tool_name': 'Write'})
    assert [row['texts'] for row in widgets._clacoto_hook_widgets_read(
        widgets._clacoto_hook_widgets_path('clacoto.fake_speaker'))] == [
            [{'field': 'systemMessage', 'text': 'hidden line'}]]


def test_widgets_hidden_widget_still_records_the_agents_text(tmp_path, monkeypatch):
    """Off hides the person text, but the agent's deny reason is recorded with `texts: []`."""
    from clacoto.clacoto import clacoto_hook_widgets as widgets
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    _widgets_off(monkeypatch, ['clacoto/speaker'])
    fake = _Fake(monkeypatch)
    fake.add('speaker', kind='show', module='clacoto.fake_speaker',
             answers={'systemMessage': 'hidden line', 'permissionDecision': 'deny',
                      'permissionDecisionReason': 'agent reason'}) \
        .event('PreToolUse', '', 'speaker')
    ch.clacoto_hook_run('PreToolUse', '', {'hook_event_name': 'PreToolUse'})

    rows = widgets._clacoto_hook_widgets_read(
        widgets._clacoto_hook_widgets_path('clacoto.fake_speaker'))
    assert [row['texts'] for row in rows] == [[]]
    assert [row['agent'] for row in rows] == [
        [{'field': 'permissionDecisionReason', 'text': 'agent reason'}]]


def test_widgets_silent_answer_writes_nothing(tmp_path, monkeypatch):
    """An answer with no text at all costs no file write."""
    from clacoto.clacoto import clacoto_hook_widgets as widgets
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    _widgets_off(monkeypatch, [])
    fake = _Fake(monkeypatch)
    fake.add('quiet', kind='show', module='clacoto.fake_quiet',
             answers={'hookSpecificOutput': {'additionalContext': ''}}) \
        .event('PostToolUse', 'Bash', 'quiet')
    ch.clacoto_hook_run('PostToolUse', 'Bash',
                        {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash'})
    assert list(tmp_path.glob('*.json')) == []


def test_widgets_off_stop_reason_becomes_one_line_and_agent_keeps_the_full_text(fake, monkeypatch):
    """A Stop block in the off list shows the look header; the full reason goes to context first."""
    _widgets_off(monkeypatch, ['clacoto/stopper'])
    reason = 'STOP  [BLOCK]  "subject"\nwhy line\n→ command\n\ndetails line'
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason,
                      'additionalContext': 'agent context'}) \
        .event('Stop', '', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert outcome['answer'] == {
        'decision': 'block',
        'reason': 'STOP  [BLOCK]  "subject"',
        'hookSpecificOutput': {'hookEventName': 'Stop',
                               'additionalContext': reason + '\nagent context'}}


def test_widgets_off_stop_reason_keeps_colours_in_the_line_and_strips_them_from_the_context(
        fake, monkeypatch):
    """The one line keeps the look's colours; the full reason for the agent is colour-free."""
    from clacoto.widget_.widget_message import widget_message
    from clacoto.widget_.widget_terminal import widget_terminal
    _widgets_off(monkeypatch, ['clacoto/stopper'])
    widget = widget_message('STOP', 'BLOCK', 'bad', 'subject', 'why line', 'command')
    reason = widget_terminal(widget, color=True) + '\n\ndetails line'
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason}) \
        .event('Stop', '', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    short = outcome['answer']['reason']
    full = outcome['answer']['hookSpecificOutput']['additionalContext']
    assert short == reason.split('\n', 1)[0]
    assert chr(27) in short and chr(27) not in full
    assert full == widget_terminal(widget, color=False) + '\n\ndetails line'


def test_widgets_off_stop_plain_reason_keeps_the_first_sentence(fake, monkeypatch):
    """A plain-text reason becomes its first sentence, not the three-line look header."""
    _widgets_off(monkeypatch, ['clacoto/stopper'])
    reason = 'First sentence. Second sentence.'
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason}) \
        .event('Stop', '', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert outcome['answer']['reason'] == 'First sentence.'
    assert outcome['answer']['hookSpecificOutput']['additionalContext'] == reason


def test_widgets_off_stop_plain_reason_is_cut_at_a_word_to_100(fake, monkeypatch):
    """A plain first sentence over 100 characters ends at a word with an ellipsis."""
    _widgets_off(monkeypatch, ['clacoto/stopper'])
    reason = 'word ' * 30 + 'last.'
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason}) \
        .event('Stop', '', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    short = outcome['answer']['reason']
    assert len(short) <= 100 and short.endswith('…')
    assert short[:-1].endswith('word') and '  ' not in short


def test_widgets_off_post_tool_use_block_gets_the_short_line(fake, monkeypatch):
    """PostToolUse also delivers context with the block, so its reason is shortened too."""
    _widgets_off(monkeypatch, ['clacoto/checker'])
    reason = 'First sentence. Second sentence.'
    fake.add('checker', module='clacoto.fake_checker',
             answers={'decision': 'block', 'reason': reason,
                      'hookSpecificOutput': {'additionalContext': 'existing'}}) \
        .event('PostToolUse', 'Write', 'checker')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Write',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Write'})

    assert outcome['answer'] == {
        'decision': 'block', 'reason': 'First sentence.',
        'hookSpecificOutput': {'hookEventName': 'PostToolUse',
                               'additionalContext': reason + '\nexisting'}}


def test_widgets_off_subagent_stop_block_gets_the_short_line(fake, monkeypatch):
    """SubagentStop shares the Stop shape: the header stays, the full reason goes to context."""
    _widgets_off(monkeypatch, ['clacoto/sub'])
    reason = 'WAIT  [BLOCK]  "subject"\nwhy line'
    fake.add('sub', module='clacoto.fake_sub',
             answers={'decision': 'block', 'reason': reason}) \
        .event('SubagentStop', '', 'sub')

    outcome = ch.clacoto_hook_run('SubagentStop', '', {'hook_event_name': 'SubagentStop'})

    assert outcome['answer'] == {
        'decision': 'block', 'reason': 'WAIT  [BLOCK]  "subject"',
        'hookSpecificOutput': {'hookEventName': 'SubagentStop',
                               'additionalContext': reason}}


def test_widgets_off_user_prompt_submit_block_stays_byte_for_byte(fake, monkeypatch):
    """A blocked prompt does not deliver context to the agent, so its answer is unchanged."""
    _widgets_off(monkeypatch, ['clacoto/prompter'])
    reason = 'PROMPT  [BLOCK]  "subject"\nwhy line\n→ command'
    fake.add('prompter', module='clacoto.fake_prompter',
             answers={'decision': 'block', 'reason': reason,
                      'additionalContext': 'agent context'}) \
        .event('UserPromptSubmit', '', 'prompter')

    outcome = ch.clacoto_hook_run('UserPromptSubmit', '',
                                  {'hook_event_name': 'UserPromptSubmit'})

    assert outcome['answer'] == {
        'decision': 'block', 'reason': reason,
        'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit',
                               'additionalContext': 'agent context'}}


def test_widgets_off_block_outside_the_list_stays_byte_for_byte(fake, monkeypatch):
    """A hook not named in `hooks.widgets_off` keeps its full block reason."""
    _widgets_off(monkeypatch, [])
    reason = 'STOP  [BLOCK]  "subject"\nwhy line\n→ command\n\ndetails'
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason,
                      'additionalContext': 'agent context'}) \
        .event('Stop', '', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert outcome['answer'] == {
        'decision': 'block', 'reason': reason,
        'hookSpecificOutput': {'hookEventName': 'Stop',
                               'additionalContext': 'agent context'}}


def test_widgets_off_broken_block_reason_stays(fake, monkeypatch):
    """A `[BROKEN]` reason is a failure and always shows whole."""
    _widgets_off(monkeypatch, ['clacoto/stopper'])
    reason = 'HOOK  [BROKEN]  "stopper"\nthe check was skipped: boom'
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason}) \
        .event('Stop', '', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert outcome['answer'] == {'decision': 'block', 'reason': reason}


def test_widgets_off_staged_failure_block_reason_stays(fake, monkeypatch):
    """A staged failure variant is a failure too, even when the text has no `[BROKEN]`."""
    from clacoto.clacoto import clacoto_hook_widgets as widgets
    _widgets_off(monkeypatch, ['clacoto/stopper'])
    reason = 'STOP  [BLOCK]  "subject"\nwhy line'
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason}) \
        .event('Stop', '', 'stopper')
    monkeypatch.setitem(widgets._CLACOTO_HOOK_WIDGETS_PENDING, 'clacoto.fake_stopper',
                        {'variant': 'failure'})

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert outcome['answer'] == {'decision': 'block', 'reason': reason}


def test_widgets_off_stop_block_hides_the_system_message_and_shows_only_the_short_line(
        fake, monkeypatch):
    """The person sees one short line: an extra systemMessage goes out with the hook off."""
    _widgets_off(monkeypatch, ['clacoto/stopper'])
    reason = 'STOP  [BLOCK]  "subject"\nwhy line'
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason,
                      'systemMessage': 'other message',
                      'additionalContext': 'agent context'}) \
        .event('Stop', '', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert 'systemMessage' not in outcome['answer']
    assert outcome['answer']['reason'] == 'STOP  [BLOCK]  "subject"'
    assert outcome['answer']['hookSpecificOutput']['additionalContext'] == \
        reason + '\nagent context'


def test_widgets_off_block_records_the_short_line_not_the_full_reason(tmp_path, monkeypatch):
    """The store keeps what the person saw: the short line, never the full reason."""
    from clacoto.clacoto import clacoto_hook_widgets as widgets
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    _widgets_off(monkeypatch, ['clacoto/stopper'])
    reason = 'STOP  [BLOCK]  "subject"\nwhy line\n→ command\n\ndetails'
    fake = _Fake(monkeypatch)
    fake.add('stopper', module='clacoto.fake_stopper',
             answers={'decision': 'block', 'reason': reason}).event('Stop', '', 'stopper')

    ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    rows = widgets._clacoto_hook_widgets_read(
        widgets._clacoto_hook_widgets_path('clacoto.fake_stopper'))
    assert [row['texts'] for row in rows] == [
        [{'field': 'reason', 'text': 'STOP  [BLOCK]  "subject"'}]]


def test_common_widget_off_is_byte_for_byte_for_gate_show_and_record(fake, monkeypatch):
    """Widget off: the answer is exactly today's, for a gate, a show and a record."""
    _widgets_off(monkeypatch, [])
    fake.add('gate_one', widget_on=False, does='holds the call',
             answers={'permissionDecision': 'deny',
                      'permissionDecisionReason': 'the call is held. More detail here.'}) \
        .add('record_one', kind='record', widget_on=False, does='notes the run',
             answers={}) \
        .event('PreToolUse', '', 'gate_one', 'record_one')

    outcome = ch.clacoto_hook_run('PreToolUse', '', {'hook_event_name': 'PreToolUse'})

    assert outcome['answer'] == {'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': 'the call is held. More detail here.'}}
    # A show hook off: its agent text reaches the merged answer, nothing is added.
    fake.add('show_one', kind='show', widget_on=False, does='tells the agent',
             answers={'hookSpecificOutput': {'additionalContext': 'the agent text. Extra.'}}) \
        .event('PostToolUse', 'Bash', 'show_one')
    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash'})
    assert outcome['answer'] == {'hookSpecificOutput': {
        'hookEventName': 'PostToolUse', 'additionalContext': 'the agent text. Extra.'}}


def test_common_widget_on_gate_adds_three_lines_and_keeps_context(fake, monkeypatch):
    """Widget on: `systemMessage` is the three lines; the agent text is unchanged."""
    _widgets_off(monkeypatch, [])
    fake.add('gate_one', widget_on=True, does='holds the call',
             answers={'permissionDecision': 'deny',
                      'permissionDecisionReason': 'the call is held. More detail here.',
                      'hookSpecificOutput': {'additionalContext': 'agent only'}}) \
        .event('PreToolUse', '', 'gate_one')

    outcome = ch.clacoto_hook_run('PreToolUse', '', {'hook_event_name': 'PreToolUse'})

    answer = outcome['answer']
    assert answer['hookSpecificOutput']['additionalContext'] == 'agent only'
    plain = _plain(answer['systemMessage'])
    lines = plain.split('\n')
    assert 'GATE ONE' in lines[0] and '[DENY]' in lines[0] and '"holds the call"' in lines[0]
    assert lines[1] == 'the call is held.'


def test_common_widget_on_show_uses_first_sentence_of_agent_text(fake, monkeypatch):
    """A show hook's happened line is the first sentence of its `additionalContext`."""
    _widgets_off(monkeypatch, [])
    fake.add('show_one', kind='show', widget_on=True, does='tells the agent',
             answers={'hookSpecificOutput': {'additionalContext':
                 'Search first before writing code. The rest is for the agent.'}}) \
        .event('PostToolUse', 'Bash', 'show_one')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash'})

    answer = outcome['answer']
    assert answer['hookSpecificOutput']['additionalContext'] == \
        'Search first before writing code. The rest is for the agent.'
    plain = _plain(answer['systemMessage'])
    assert '[TOLD AGENT]' in plain.split('\n')[0]
    assert plain.split('\n')[1] == 'Search first before writing code.'


def test_common_widget_nothing_said_prints_nothing(fake, monkeypatch):
    """A show hook that told nothing prints nothing, even with the widget on."""
    _widgets_off(monkeypatch, [])
    fake.add('quiet_show', kind='show', widget_on=True, does='tells the agent',
             answers={'hookSpecificOutput': {'additionalContext': ''}}) \
        .event('PostToolUse', 'Bash', 'quiet_show')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash'})

    assert outcome['answer'] == {}


def test_common_widget_hook_that_failed_prints_nothing(fake, monkeypatch):
    """A hook that broke answers None: no widget, the event goes on."""
    _widgets_off(monkeypatch, [])
    fake.add('broken_one', widget_on=True, does='holds the call', raises=RuntimeError('boom')) \
        .event('PreToolUse', '', 'broken_one')

    outcome = ch.clacoto_hook_run('PreToolUse', '', {'hook_event_name': 'PreToolUse'})

    assert outcome['answer'] == {}
    assert 'broken_one' in outcome['skipped']


def test_common_widget_merged_answer_of_several_hooks(fake, monkeypatch):
    """Two shows in one event each get their own common widget in the merge."""
    _widgets_off(monkeypatch, [])
    fake.add('show_one', kind='show', widget_on=True, does='tells the agent',
             answers={'hookSpecificOutput': {'additionalContext': 'first told here.'}}) \
        .add('show_two', kind='show', widget_on=True, does='tells the agent too',
             answers={'hookSpecificOutput': {'additionalContext': 'second told here.'}}) \
        .event('PostToolUse', 'Bash', 'show_one', 'show_two')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash'})

    answer = outcome['answer']
    assert answer['hookSpecificOutput']['additionalContext'] == \
        'first told here.\nsecond told here.'
    plain = _plain(answer['systemMessage'])
    assert '[TOLD AGENT]' in plain
    assert 'first told here.' in plain and 'second told here.' in plain


def test_common_widget_record_uses_the_staged_line(fake, monkeypatch):
    """A record hook's happened line is the one it staged; unstaged — nothing."""
    from clacoto.clacoto import clacoto_hook_widgets as widgets
    _widgets_off(monkeypatch, [])

    def note(data):
        widgets.clacoto_hook_widget_stage('fake_check_note', '2 searches noted')
        return {}

    module = types.ModuleType('fake_check_note')
    setattr(module, 'check_note', note)
    monkeypatch.setitem(sys.modules, 'fake_check_note', module)
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'note',
                        {'file': 'x.py', 'module': 'fake_check_note', 'func': 'check_note',
                         'tools': (), 'kind': 'record', 'budget_ms': 100,
                         'does': 'notes how a search ended', 'widget_on': True})
    monkeypatch.setitem(ch.CLACOTO_HOOK_EVENTS, ('Stop', ''), ('note',))

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    plain = _plain(outcome['answer']['systemMessage'])
    assert '[NO ANSWER]' in plain.split('\n')[0] and '"notes how a search ended"' in plain
    assert plain.split('\n')[1] == '2 searches noted'


@pytest.fixture
def fake(monkeypatch):
    """A sandbox for the tables: fake checks registered under fake module names.

    `fake.add(name, kind=..., calls=..., answer=..., raises=..., budget=..., tools=...,
    valve=...)` and `fake.event(event, matcher, *names)` — the tables say everything.
    """
    return _Fake(monkeypatch)


def test_records_and_blocking_hooks_in_table_order_shows_last(fake):
    """Shows answer after everything else — they speak about what the checks decided.

    Search: dispatcher order records gates first shows last
    """
    fake.add('late_record', kind='record').add('quiet_hook').add('speaker', kind='show') \
        .event('UserPromptSubmit', '', 'speaker', 'quiet_hook', 'late_record')

    outcome = ch.clacoto_hook_run('UserPromptSubmit', '', {'hook_event_name': 'UserPromptSubmit'})

    assert fake.calls == ['quiet_hook', 'late_record', 'speaker']
    assert outcome['skipped'] == {} and outcome['answer'] == {}


def test_a_registered_name_missing_from_the_checks_names_itself_once(fake, capsys):
    """Registry drift — the wiring outlives the installed version: a connected name that is
    absent used to fall out of the run in silence (`test_sandbox` judged no event for days,
    journal recon 2026-12-18). One stderr line, the run goes on without it.

    Search: registry drift missing check name stderr line dispatcher
    """
    fake.add('speaks', kind='record').event('UserPromptSubmit', '', 'speaks', 'gone_missing')

    outcome = ch.clacoto_hook_run('UserPromptSubmit', '', {'hook_event_name': 'UserPromptSubmit'})

    err = capsys.readouterr().err
    assert 'gone_missing' in err and 'not run' in err
    assert fake.calls == ['speaks'] and outcome['skipped'] == {}      # the run went on without it


def test_a_whole_table_says_nothing_about_drift(fake, capsys):
    """No silence line when nothing is missing — the drift note must not become wallpaper."""
    fake.add('speaks', kind='record').event('UserPromptSubmit', '', 'speaks')

    ch.clacoto_hook_run('UserPromptSubmit', '', {'hook_event_name': 'UserPromptSubmit'})

    assert capsys.readouterr().err == ''


def test_hook_answer_speaks_and_record_silent(fake):
    """A hook's block reason reaches the merged answer; a silent record adds nothing."""
    fake.add('journal', kind='record', widget_on=False).add('stopper', widget_on=False,
                                           answers={'decision': 'block', 'reason': 'stop here'}) \
        .event('Stop', '', 'journal', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    # A turned-off gate keeps today's behaviour: the short line in `reason`, the
    # full reason first in `additionalContext` (spec 7).
    assert outcome['answer'] == {'decision': 'block', 'reason': 'stop here',
                                 'hookSpecificOutput': {'hookEventName': 'Stop',
                                                        'additionalContext': 'stop here'}}
    assert fake.calls == ['journal', 'stopper']


def test_stop_runs_loop_before_a_slow_sibling(monkeypatch):
    """Loop-first on Stop: a sibling blowing its record ceiling cannot starve the loop's answer.

    The live audit of 2026-12-21: the Stop row ran `loop` last while its siblings routinely
    blew their wall-time ceilings (median total ≈ 2 377 ms) — the only hook that can grow the
    toolbox must be evaluated FIRST, so even a sibling that dies over its cap cannot delay it.

    Search: stop row loop first slow sibling, record ceiling starvation loop hook
    """
    calls = []
    armed, cut = _fake_signal_timing(monkeypatch)

    def _stub(module_name, func_name, body):
        module = types.ModuleType(module_name)
        setattr(module, func_name, body)
        monkeypatch.setitem(sys.modules, module_name, module)

    def loop_hook(data):
        calls.append('loop')
        return {'decision': 'block', 'reason': 'loop spoke'}

    def slow_record(data):
        calls.append('slow')
        cut()                                # the 20 ms ceiling fires inside the record
        return {'systemMessage': 'never lands'}

    _stub('fake_stop_loop', 'loop_hook', loop_hook)
    _stub('fake_stop_slow', 'slow_record', slow_record)
    checks = {'loop': {'file': 'hooks/x.py', 'module': 'fake_stop_loop', 'func': 'loop_hook',
                       'tools': (), 'kind': 'gate', 'budget_ms': 100},
              'slow': {'file': 'hooks/y.py', 'module': 'fake_stop_slow', 'func': 'slow_record',
                       'tools': (), 'kind': 'record', 'budget_ms': 100, 'widget_on': True}}
    events = {('Stop', ''): ('loop', 'slow')}
    monkeypatch.setenv(ch.CLACOTO_HOOK_RECORD_CAP_ENV, '20')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'},
                                  checks=checks, events=events)

    assert calls == ['loop', 'slow']                       # the table order is the run order
    assert armed == [0.02, 0.0]                            # armed for 20 ms, cleared after the cut
    # A turned-off gate keeps today's behaviour: the short line in `reason`, the
    # full reason first in `additionalContext`.
    assert outcome['answer'] == {'decision': 'block', 'reason': 'loop spoke',
                                 'hookSpecificOutput': {'hookEventName': 'Stop',
                                                        'additionalContext': 'loop spoke'}}
    assert 'ceiling' in outcome['skipped']['slow']         # the slow sibling was cut, the loop kept


def test_stop_row_loop_runs_first_in_the_real_wiring():
    """The real Stop row evaluates `loop` before every sibling (fix 4, the starvation audit).

    Search: stop row wiring loop first real table

    Order is the whole point: any check standing before `loop` — with its own wall-time ceiling —
    can eat the time the Stop dispatch may spend before `loop` is reached (live audit 2026-12-21:
    median Stop total ≈ 2 377 ms with `loop` last). `loop` heads the row, so no sibling can
    starve the only hook that can grow the toolbox.
    """
    row = ch.clacoto_hook_target_checks('Stop')
    assert row[0] == 'loop'
    assert set(row) == {'loop', 'outcome_draft', 'outcome'}


def test_first_deny_stops_blocking_hooks_and_shows_records_still_run(fake):
    """The first deny wins: later hooks and shows are skipped, the bookkeeping still goes.

    Search: first deny wins hooks skipped records still run
    """
    fake.add('before_record', kind='record') \
        .add('denier', widget_on=False, answers={'decision': 'block', 'reason': 'the first'}) \
        .add('after_record', kind='record') \
        .add('later_hook', answers={'decision': 'block', 'reason': 'too late'}) \
        .add('explainer', kind='show', answers={'systemMessage': 'why it stopped'}) \
        .event('UserPromptSubmit', '', 'before_record', 'denier', 'after_record',
               'later_hook', 'explainer')

    outcome = ch.clacoto_hook_run('UserPromptSubmit', '', {'hook_event_name': 'UserPromptSubmit'})

    assert fake.calls == ['before_record', 'denier', 'after_record']       # no hook, no show after the deny
    assert outcome['answer'] == {'decision': 'block', 'reason': 'the first'}
    assert outcome['skipped']['later_hook'] == 'the event is already stopped'
    assert outcome['skipped']['explainer'] == 'the event is already stopped'


def test_record_never_skipped_even_when_the_budget_is_spent(fake):
    """An overspent event may lose its show — a record is not skipped: journals stay complete.

    Search: record never skipped budget spent show skipped
    """
    clock = {'now': 0.0}

    def tick():
        clock['now'] += 1.0
        return clock['now']

    def slow(data):
        fake.calls.append('slow')
        return {}

    slow_module = types.ModuleType('fake_check_slow')
    setattr(slow_module, 'check_slow', slow)
    fake._monkeypatch.setitem(sys.modules, 'fake_check_slow', slow_module)
    fake._monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'slow',
                              {'file': 'src/clacoto/hook_/claude_hook/fake/slow.py', 'module': 'fake_check_slow',
                               'func': 'check_slow', 'tools': ('Write',), 'kind': 'gate', 'budget_ms': 0})
    fake.add('journal', kind='record', budget_ms=0, tools=('Write',)) \
        .add('speaker', kind='show', answers={'systemMessage': 'late wisdom'}, budget_ms=0,
             tools=('Write',)) \
        .event('PostToolUse', 'Write', 'slow', 'journal', 'speaker')
    fake._monkeypatch.setattr(ch, 'time', types.SimpleNamespace(monotonic=tick))

    outcome = ch.clacoto_hook_run('PostToolUse', 'Write',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Write',
                                   'tool_input': {'file_path': 'a.py'}})

    assert fake.calls == ['slow', 'journal']
    assert outcome['skipped']['speaker'] == 'the event budget is spent'


def test_tool_events_filter_by_the_check_tools(fake):
    """PostToolUse carries a tool — a check of other tools is not imported at all."""
    fake.add('write_only', tools=('Write',), answers={'systemMessage': 'written'}) \
        .event('PostToolUse', 'Write|Edit', 'write_only')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Write|Edit',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Read',
                                   'tool_input': {}})

    assert fake.calls == [] and outcome['answer'] == {}
    assert outcome['skipped']['write_only'] == 'not its tool'


def test_event_mismatch_passes_in_silence(fake):
    """The row of the table is a statement of wiring; wrong stdin means the wiring is not about it."""
    fake.add('any_check', answers={'decision': 'block', 'reason': 'should not speak'}) \
        .event('Stop', '', 'any_check')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'PostToolUse'})

    assert fake.calls == [] and outcome['answer'] == {}


def test_check_crash_is_one_line_and_the_event_goes_on(fake, capsys):
    """A broken check stumbles alone: one line in stderr, the checks after it answer.

    Search: check crash isolation stderr one line dispatcher
    """
    fake.add('broken', raises=RuntimeError('check fell over')) \
        .add('sound', answers={'systemMessage': 'the sound one'}) \
        .event('Stop', '', 'broken', 'sound')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})
    err = capsys.readouterr().err

    assert err.count('check fell over') == 1 and err.count('\n') >= 1
    assert outcome['answer'] == {'systemMessage': 'the sound one'}
    assert outcome['skipped']['broken'].startswith('RuntimeError')


def test_valve_releases_the_check_before_import(monkeypatch, fake, capsys):
    """An open valve means the module is not imported: a released check costs nothing.

    Search: valve before import released check costs nothing
    """
    entry = {'file': 'src/clacoto/hook_/claude_hook/fake/valved.py', 'module': 'no_such_module_zz9',
             'func': 'check_valved', 'tools': (), 'kind': 'gate', 'budget_ms': 100,
             'valve': 'CLAUDE_GATE_VALVED_FAKE_PASS'}
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'valved', entry)
    fake.event('Stop', '', 'valved')
    monkeypatch.setenv(entry['valve'], '1')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert outcome['skipped']['valved'] == 'valve CLAUDE_GATE_VALVED_FAKE_PASS is open'
    assert capsys.readouterr().err == ''            # the crash line would mean it imported anyway


def test_command_valve_form_releases_too(monkeypatch, fake):
    """The `NAME=1 command` prefix releases the check — the same valve, the command form."""
    entry = {'file': 'src/clacoto/hook_/claude_hook/fake/valved.py', 'module': 'no_such_module_zz9',
             'func': 'check_valved', 'tools': ('Bash',), 'kind': 'gate', 'budget_ms': 100,
             'valve': 'CLAUDE_GATE_VALVED_FAKE_PASS'}
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'valved', entry)
    fake.event('PostToolUse', 'Bash', 'valved')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
                                   'tool_input': {'command': 'CLAUDE_GATE_VALVED_FAKE_PASS=1 make test'}})

    assert 'is open' in outcome['skipped']['valved']


def test_valve_declared_old_is_released_by_new_spelling(monkeypatch, fake):
    """An entry declaring the old valve spelling is released by the new env and command spellings."""
    entry = {'file': 'src/clacoto/hook_/claude_hook/fake/valved.py', 'module': 'no_such_module_zz9',
             'func': 'check_valved', 'tools': ('Bash',), 'kind': 'gate', 'budget_ms': 100,
             'valve': 'CLAUDE_GATE_VALVED_FAKE_PASS'}
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'valved', entry)
    fake.event('PostToolUse', 'Bash', 'valved')
    monkeypatch.setenv('CLAUDE_HOOK_VALVED_FAKE_PASS', '1')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
                                   'tool_input': {'command': 'make test'}})

    assert 'is open' in outcome['skipped']['valved']

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
                                   'tool_input': {'command': 'CLAUDE_HOOK_VALVED_FAKE_PASS=1 make test'}})

    assert 'is open' in outcome['skipped']['valved']


def test_main_prints_one_json_and_exits_zero(fake, monkeypatch, capsys):
    """The whole contract on stdout: one JSON object, code 0 — the decision rides inside.

    Search: dispatcher main one json stdout exit code
    """
    fake.add('journal', kind='record').add('stopper', widget_on=False,
                                          answers={'decision': 'block', 'reason': 'prompt eaten'}) \
        .event('UserPromptSubmit', '', 'journal', 'stopper')
    _feed(monkeypatch, {'hook_event_name': 'UserPromptSubmit', 'prompt': '/tool-stats'})

    assert ch.clacoto_hook_main(['UserPromptSubmit']) == 0

    out = capsys.readouterr().out

    assert out.count('\n') == 1
    assert json.loads(out) == {'decision': 'block', 'reason': 'prompt eaten'}


def test_main_silent_events_print_nothing(fake, monkeypatch, capsys):
    """Nothing to say — not even an empty object: hooks pay for stdout too."""
    fake.add('journal', kind='record').event('Stop', '', 'journal')
    _feed(monkeypatch, {'hook_event_name': 'Stop'})

    assert ch.clacoto_hook_main(['Stop']) == 0
    assert capsys.readouterr().out == ''
    assert fake.calls == ['journal']


def test_main_unknown_target_and_broken_pipe_are_quiet_zero(monkeypatch, capsys):
    """Not our target, an unparsable pipe, a dispatcher that crashed — all silent zeros."""
    for argv, raw in ((['pre-bash'], b''), (['Stop'], b'{broken'), (['Stop'], b'["not a dict"]')):
        monkeypatch.setattr(sys, 'stdin', _Pipe(raw))

        assert ch.clacoto_hook_main(argv) == 0
        assert capsys.readouterr().out == ''


def test_main_timing_env_prints_the_line(fake, monkeypatch, capsys):
    """`CLACOTO_HOOK_TIMING=1` — one stderr line with the per-check and total milliseconds.

    Search: dispatcher timing line stderr CLACOTO_HOOK_TIMING
    """
    fake.add('journal', kind='record').event('Stop', '', 'journal')
    _feed(monkeypatch, {'hook_event_name': 'Stop'})
    monkeypatch.setenv(ch.CLACOTO_HOOK_TIMING_ENV, '1')

    assert ch.clacoto_hook_main(['Stop']) == 0

    err = capsys.readouterr().err

    assert 'clacoto_hook Stop:' in err and 'journal=' in err and 'total=' in err


def test_main_target_env_names_the_target_when_argv_is_empty(fake, monkeypatch, capsys):
    """`target_env=` — the extension's wiring bakes no event into the command: the env names it.

    Search: dispatcher target from env extension wiring
    """
    fake.add('journal', kind='record').event('Stop', '', 'journal')
    _feed(monkeypatch, {'hook_event_name': 'Stop'})
    monkeypatch.setenv('FAKE_EXT_HOOK_TARGET', 'Stop')

    assert ch.clacoto_hook_main([], target_env='FAKE_EXT_HOOK_TARGET') == 0

    assert fake.calls == ['journal']
    assert capsys.readouterr().out == ''


def test_main_payload_picks_the_row_when_no_target_is_named(fake, monkeypatch, capsys):
    """No argv, no env value — the payload's own `hook_event_name` chooses the row.

    Search: dispatcher derive target from payload event json
    """
    fake.add('stopper', widget_on=False, answers={'decision': 'block', 'reason': 'eaten'}) \
        .event('UserPromptSubmit', '', 'stopper')
    _feed(monkeypatch, {'hook_event_name': 'UserPromptSubmit', 'prompt': 'go'})
    monkeypatch.delenv('FAKE_EXT_HOOK_TARGET', raising=False)

    assert ch.clacoto_hook_main([], target_env='FAKE_EXT_HOOK_TARGET') == 0

    assert json.loads(capsys.readouterr().out) == {'decision': 'block', 'reason': 'eaten'}


def test_main_payload_without_a_row_and_tool_outside_the_matcher_are_quiet(fake, monkeypatch,
                                                                           capsys):
    """The payload names an event the table does not carry — or a tool the matcher excludes."""
    fake.add('loud', answers={'systemMessage': 'x'}).event('PostToolUse', 'Write|Edit', 'loud')
    for payload in ({'hook_event_name': 'SessionStart'},
                    {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash'}):
        _feed(monkeypatch, payload)
        monkeypatch.delenv('FAKE_EXT_HOOK_TARGET', raising=False)

        assert ch.clacoto_hook_main([], target_env='FAKE_EXT_HOOK_TARGET') == 0

        assert capsys.readouterr().out == ''
    assert fake.calls == []


def test_main_timeouts_cap_the_budget_the_timing_shows(fake, monkeypatch, capsys):
    """`timeouts=` — the row's shown budget is the smaller of the table budgets and the wait.

    Search: dispatcher timeouts cap shown budget extension wait
    """
    fake.add('journal', kind='record', budget_ms=1000).event('Stop', '', 'journal')
    _feed(monkeypatch, {'hook_event_name': 'Stop'})
    monkeypatch.setenv(ch.CLACOTO_HOOK_TIMING_ENV, '1')

    assert ch.clacoto_hook_main(['Stop'], timeouts={('Stop', ''): 0.12}) == 0

    assert 'budget=120 ms' in capsys.readouterr().err      # 120 ms wait, not the table's 1000


def test_main_extension_target_without_a_row_is_quiet(fake, monkeypatch, capsys, tmp_path):
    """An extension's table with no row for the named event: silent 0, no base check runs.

    Search: extension tables no row silent pass membership
    """
    dispatch = _extension_tables_module(tmp_path, monkeypatch)

    fake.add('base_loud').event('Stop', '', 'base_loud')
    _feed(monkeypatch, {'hook_event_name': 'Stop'})

    assert ch.clacoto_hook_main(
        ['Stop'], checks=dispatch.CLACOTO_EXT_HOOK_CHECKS,
        events=dispatch.CLACOTO_EXT_HOOK_EVENTS, target_env='FAKE_EXT_HOOK_TARGET') == 0

    assert fake.calls == []
    assert capsys.readouterr().out == ''


def test_a_record_over_its_ceiling_is_stopped_and_said(fake, monkeypatch, capsys):
    """A record past `CLACOTO_HOOK_RECORD_CAP_MS` is cut: the answer is dropped, the tool is free.

    Search: record wall time ceiling cut dropped CLACOTO_HOOK_RECORD_CAP_MS
    """
    armed, cut = _fake_signal_timing(monkeypatch)

    def sleepy(data):
        fake.calls.append('sleepy')
        cut()                                           # a record that forgot its place
        return {'systemMessage': 'too late'}

    module = types.ModuleType('fake_check_sleepy')
    setattr(module, 'check_sleepy', sleepy)
    monkeypatch.setitem(sys.modules, 'fake_check_sleepy', module)
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'sleepy',
                        {'file': 'src/clacoto/hook_/claude_hook/fake/sleepy.py', 'module': 'fake_check_sleepy',
                         'func': 'check_sleepy', 'tools': ('Bash',), 'kind': 'record', 'budget_ms': 100})
    monkeypatch.setenv(ch.CLACOTO_HOOK_RECORD_CAP_ENV, '50')
    fake.event('PostToolUse', 'Bash', 'sleepy')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                 {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
                                  'tool_input': {'command': 'ls'}, 'session_id': 't'})

    assert armed == [0.05, 0.0]
    assert outcome['answer'] == {} and outcome['ran'] == []
    assert outcome['skipped']['sleepy'] == 'stopped over the 50 ms ceiling'
    assert 'ran over its 50 ms ceiling' in capsys.readouterr().err


def test_a_record_under_an_off_ceiling_runs_to_its_end(fake, monkeypatch):
    """`CLACOTO_HOOK_RECORD_CAP_MS=0` — no ceiling: a slow record still writes its journal.

    Search: record ceiling off zero journal complete
    """
    armed, _cut = _fake_signal_timing(monkeypatch)

    def slowish(data):
        fake.calls.append('slowish')
        return {'systemMessage': 'slow and complete'}

    module = types.ModuleType('fake_check_slowish')
    setattr(module, 'check_slowish', slowish)
    monkeypatch.setitem(sys.modules, 'fake_check_slowish', module)
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'slowish',
                        {'file': 'src/clacoto/hook_/claude_hook/fake/slowish.py', 'module': 'fake_check_slowish',
                         'func': 'check_slowish', 'tools': ('Bash',), 'kind': 'record', 'budget_ms': 1000,
                         'widget_on': True})
    monkeypatch.setenv(ch.CLACOTO_HOOK_RECORD_CAP_ENV, '0')
    fake.event('PostToolUse', 'Bash', 'slowish')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                 {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
                                  'tool_input': {'command': 'ls'}, 'session_id': 't'})

    assert armed == []
    assert outcome['answer'] == {'systemMessage': 'slow and complete'}
    assert 'slowish' not in outcome['skipped']


def test_the_ceiling_of_a_record_never_cuts_a_hook(fake, monkeypatch):
    """Gates wait to their end: a deny is worth the wait, only a record is expendable.

    Search: hook never cut record ceiling deny worth waiting
    """
    armed, _cut = _fake_signal_timing(monkeypatch)

    def thoughtful(data):
        fake.calls.append('thoughtful')
        return {'permissionDecision': 'deny', 'permissionDecisionReason': 'held'}

    module = types.ModuleType('fake_check_thoughtful')
    setattr(module, 'check_thoughtful', thoughtful)
    monkeypatch.setitem(sys.modules, 'fake_check_thoughtful', module)
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'thoughtful',
                        {'file': 'src/clacoto/hook_/claude_hook/fake/thoughtful.py', 'module': 'fake_check_thoughtful',
                         'func': 'check_thoughtful', 'tools': ('Bash',), 'kind': 'gate', 'budget_ms': 1000})
    monkeypatch.setenv(ch.CLACOTO_HOOK_RECORD_CAP_ENV, '20')
    fake.event('PreToolUse', 'Bash', 'thoughtful')

    outcome = ch.clacoto_hook_run('PreToolUse', 'Bash',
                                 {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
                                  'tool_input': {'command': 'ls'}, 'session_id': 't'})

    assert armed == []
    assert outcome['answer']['hookSpecificOutput']['permissionDecision'] == 'deny'
    assert 'thoughtful' not in outcome['skipped']


def test_a_cut_record_check_leaves_a_journal_record(monkeypatch, tmp_path):
    """A record over `CLACOTO_HOOK_RECORD_CAP_MS` is cut; `hook.timing` records the drop.

    `CLACOTO_HOOK_TIMING=0` is set to prove the dropped-answer record is unconditional: the
    normal timing event is off, but the lost answer still leaves its journal entry.
    """
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    monkeypatch.setenv(ch.CLACOTO_HOOK_RECORD_CAP_ENV, '20')
    monkeypatch.setenv(ch.CLACOTO_HOOK_TIMING_ENV, '0')
    armed, cut = _fake_signal_timing(monkeypatch)

    def sleepy(data):
        cut()                                        # the 20 ms ceiling fires
        return {'systemMessage': 'the answer that is dropped'}

    module = types.ModuleType('fake_check_dropped')
    setattr(module, 'check_dropped', sleepy)
    monkeypatch.setitem(sys.modules, 'fake_check_dropped', module)
    checks = {'dropped': {'file': 'src/clacoto/hook_/claude_hook/fake/dropped.py',
                          'module': 'fake_check_dropped', 'func': 'check_dropped',
                          'tools': (), 'kind': 'record', 'budget_ms': 100, 'widget_on': True}}
    events = {('Stop', ''): ('dropped',)}
    raw = json.dumps({'hook_event_name': 'Stop', 'session_id': 's-drop'}).encode('utf-8')
    monkeypatch.setattr(sys, 'stdin', _Pipe(raw))
    assert ch.clacoto_hook_main(['Stop'], checks=checks, events=events) == 0

    rows = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
    timing = [row for row in rows if row['kind'] == 'hook.timing']
    assert len(timing) == 1
    assert timing[0]['session'] == 's-drop'
    why = timing[0]['payload']['skipped']['dropped']
    assert armed == [0.02, 0.0]
    assert 'ceiling' in why and 'stopped over the' in why
    assert 'answer that is dropped' not in journal.read_text(encoding='utf-8')


def test_record_cap_default_is_declared_and_the_env_is_registered():
    """The ceiling is a declared variable: a value in the environment is obeyed, a typo — not.

    Search: record cap env registry declared default parse typo
    """
    assert ch._clacoto_hook_record_cap('gate') == 0, 'a gate has no ceiling at all'

    for given, expected in (('120', 120), ('0', 0), ('2.5', 2), ('', ch.CLACOTO_HOOK_RECORD_CAP_MS),
                            ('soon', ch.CLACOTO_HOOK_RECORD_CAP_MS), ('-5', 0)):
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv(ch.CLACOTO_HOOK_RECORD_CAP_ENV, given)
            assert ch._clacoto_hook_record_cap('record') == expected, given

    from clacoto_tools.config_.config_env import CONFIG_ENV_VARS

    assert ch.CLACOTO_HOOK_RECORD_CAP_ENV in {one.name for one in CONFIG_ENV_VARS}, \
        'an env the dispatcher reads must be in the registry, and so in clacoto-tools/docs/reference/env_registry.md'


def test_checks_table_is_self_consistent():
    """Files exist, functions are the stems, modules follow the paths, kinds and valves are shaped.

    Search: checks table consistency files stems modules kinds kind_by_event
    """
    wired = {(event, one) for (event, _m), names in ch.CLACOTO_HOOK_EVENTS.items() for one in names}

    for name, entry in ch.CLACOTO_HOOK_CHECKS.items():
        assert name in entry['func'], (name, entry['func'])
        assert entry['module'].endswith(entry['func']), name
        assert (ROOT / entry['file']).is_file(), entry['file']
        assert entry['kind'] in ('gate', 'record', 'show'), name
        for event, one in (entry.get('kind_by_event') or {}).items():
            assert one in ('gate', 'record', 'show'), (name, event, one)
            assert (event, name) in wired, (name, event)      # an event the check is not wired to
        assert entry['budget_ms'] > 0, name
        card = _card_of(entry['file'])
        assert entry['budget_ms'] == card['budget_ms'], (name, 'budget mirrors the HOOK card')
        assert entry.get('valve', '') == card.get('valve', ''), (name, 'valve mirrors the card')


def test_events_rows_match_the_hooks_json():
    """The events table is the one registration: hooks.json carries one line per event of it.

    Search: events table matches hooks.json migrated targets
    """
    wired = json.loads((ROOT / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))

    targets = {one.split('/')[-1] if '/' in one else one
               for groups in wired['hooks'].values() for group in groups
               for hook in group['hooks'] for one in hook.get('args', [])}

    assert targets == {f'every:{event}' for event, _ in ch.CLACOTO_HOOK_EVENTS} | {'every:SessionStart'}
    # A check may stand under two matchers of one event — `find_first` guards both the write
    # matcher and `Bash`. So the rule is per event: a row that names none of the check's tools
    # never fires, and the rows of an event together must name every tool the check handles.
    reach: dict = {}
    for (event, matcher), names in ch.CLACOTO_HOOK_EVENTS.items():
        assert names, (event, matcher)
        for name in names:
            tools = set(ch.CLACOTO_HOOK_CHECKS[name]['tools'])
            row = tools if not matcher else tools & set(matcher.split('|'))
            assert not matcher or row, (name, matcher)
            reach.setdefault((event, name), set()).update(row)

    for (event, name), covered in reach.items():
        tools = set(ch.CLACOTO_HOOK_CHECKS[name]['tools'])
        if tools and event in ch.CLACOTO_HOOK_TOOL_EVENTS:
            assert covered == tools, (name, event)


# --- parity: what the group route decided, the core dispatcher decides the same ---


# What the retired group dispatcher called, frozen here at the retirement. The parity below is
# against this table and not against a memory of it: if a row of `CLACOTO_HOOK_CHECKS` starts
# calling another function, or answers a tool the group never answered, the move changed a hook.
RETIRED_ROUTE_CALLS = {
    'find_first': ('clacoto.hook_.claude_hook.claude_hook_find_first',
                   'claude_hook_find_first', ('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash')),
    'tool_exists': ('clacoto.hook_.claude_hook.claude_hook_tool_exists_check',
                    'claude_hook_tool_exists_check', ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')),
    'tool_shadow': ('clacoto.hook_.claude_hook.claude_hook_tool_shadow',
                    'claude_hook_tool_shadow', ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')),
    'deploy': ('clacoto.hook_.claude_hook.claude_hook_deploy', 'claude_hook_deploy', ('Bash',)),
    'recipe_show': ('clacoto.hook_.claude_hook.claude_hook_recipe_show', 'claude_hook_recipe_show', ('Bash', 'bash')),
    'tool_usage': ('clacoto.hook_.claude_hook.claude_hook_tool_usage', 'claude_hook_tool_usage', ('Bash', 'bash')),
}


def test_parity_the_moved_checks_are_the_same_functions_on_the_same_tools():
    """The move wired the same functions: the same module, the same name, no narrower a tool set.

    Search: parity retired group route same check function tools table frozen
    """
    for name, (module, func, tools) in RETIRED_ROUTE_CALLS.items():
        entry = ch.CLACOTO_HOOK_CHECKS[name]
        assert (entry['module'], entry['func']) == (module, func), name
        # The retired table spelled the journal tools `Bash` and `bash`; `Bash` is the tool
        # name Claude Code writes, so one name of the two covers the same calls.
        assert {one.lower() for one in tools} <= {one.lower() for one in entry['tools']}, (name, entry['tools'])


def test_parity_find_first_holds_the_write_the_group_route_held(tmp_path, monkeypatch):
    """The payload `pre-write` cancelled with code 2: the dispatcher denies it in the same words.

    Search: parity search first hook write deny same words code 2
    """
    from clacoto.hook_.claude_hook.claude_hook_find_first import CLAUDE_HOOK_FIND_FIRST_PASS

    monkeypatch.delenv(CLAUDE_HOOK_FIND_FIRST_PASS, raising=False)
    payload = {'hook_event_name': 'PreToolUse', 'tool_name': 'Write',
               'tool_input': {'file_path': '/p/src/a.py', 'content': 'x = 1\n'},
               'session_id': 't', 'transcript_path': _transcript(tmp_path, [('Bash', {'command': 'ls'}, 30)])}

    said = _old_route('clacoto.hook_.claude_hook.claude_hook_find_first',
                      'claude_hook_find_first', payload)
    # The derived wiring stands `find_first` in its own row of all its tools.
    answer = ch.clacoto_hook_run('PreToolUse', 'Write|Edit|MultiEdit|NotebookEdit|Bash',
                                 payload)['answer']

    assert said, 'the retired route held this call — the payload lost its power to hold'
    assert answer['hookSpecificOutput']['permissionDecision'] == 'deny'
    assert answer['hookSpecificOutput']['permissionDecisionReason'] == said


def test_parity_find_first_holds_a_write_through_bash_as_the_route_held(tmp_path, monkeypatch):
    """Code written by a heredoc — `pre-bash` held it, so the Bash row of the dispatcher holds it.

    Search: parity search first bash heredoc write code deny order first deny
    """
    from clacoto.hook_.claude_hook.claude_hook_find_first import CLAUDE_HOOK_FIND_FIRST_PASS

    monkeypatch.delenv(CLAUDE_HOOK_FIND_FIRST_PASS, raising=False)
    payload = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
               'tool_input': {'command': "python3 - <<'EOF'\np='src/app/send.py'; s=open(p).read()\n"
                                         "open(p,'w').write(s)\nEOF"},
               'session_id': 't', 'cwd': str(tmp_path),
               'transcript_path': _transcript(tmp_path, [('Bash', {'command': 'ls'}, 30)])}

    said = _old_route('clacoto.hook_.claude_hook.claude_hook_find_first',
                      'claude_hook_find_first', payload)
    # The derived wiring stands `find_first` in its own row of all its tools; the
    # every: run keeps it ahead of the Bash hooks, as the group route held it.
    outcome = ch.clacoto_hook_run('PreToolUse', 'Write|Edit|MultiEdit|NotebookEdit|Bash',
                                  payload)

    assert said, 'the retired route held this call — the payload lost its power to hold'
    assert outcome['answer']['hookSpecificOutput']['permissionDecision'] == 'deny'
    assert outcome['answer']['hookSpecificOutput']['permissionDecisionReason'] == said
    assert outcome['ran'] == ['find_first']


def test_parity_the_deploy_segment_valve_releases_only_the_deploy_hook(monkeypatch, tmp_path):
    """The valve written before the command — `CLAUDE_GATE_DEPLOY_PASS=1 git push` — frees one hook.

    Search: parity deploy command prefix valve segment releases one hook bash
    """
    from clacoto.hook_.claude_hook.claude_hook_policy import CLAUDE_HOOK_POLICY_SPOT_DIR

    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv(CLAUDE_HOOK_POLICY_SPOT_DIR, str(tmp_path / 'hooks'))

    held = ch.clacoto_hook_run('PreToolUse', 'Bash',
                               {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
                                'tool_input': {'command': 'git push origin main'},
                                'cwd': str(tmp_path), 'session_id': 't'})
    released = ch.clacoto_hook_run('PreToolUse', 'Bash',
                                   {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
                                    'tool_input': {'command': 'CLAUDE_GATE_DEPLOY_PASS=1 git push origin main'},
                                    'cwd': str(tmp_path), 'session_id': 't'})

    assert 'deploy' not in held['skipped'], 'without the valve the hook ran its own verdict'
    assert released['skipped']['deploy'] == 'valve CLAUDE_HOOK_DEPLOY_PASS is open'
    assert released['answer'] == {}, 'a released hook adds nothing — the route answered code 0 and silence'


# --- live: the migrated events through `hooks/hook.sh`, a fake project, a temp HOME ---


def test_live_user_prompt_submit_answers_with_one_json(tmp_path):
    """`/tool-stats` on the prompt: one process, one JSON, the prompt is eaten as a block.

    Search: hook.sh user prompt submit live dispatcher one json tool stats
    """
    payload = {'hook_event_name': 'UserPromptSubmit', 'prompt': '/tool-stats',
               'session_id': 't', 'transcript_path': str(tmp_path / 't.jsonl')}
    got, _ = _live(tmp_path, 'UserPromptSubmit', payload)
    out = got.stdout.decode()

    assert out.count('\n') <= 1, 'one process — at most one JSON'
    answer = json.loads(out or '{}')
    assert answer.get('decision') == 'block', 'the command never reaches the session'
    assert 'hookSpecificOutput' in answer or 'reason' in answer


def test_live_plain_prompt_and_stop_pass_in_silence(tmp_path):
    """A plain prompt and a Stop: the records ran, nothing to say — silence and code 0."""
    got, _ = _live(tmp_path, 'UserPromptSubmit',
                   {'hook_event_name': 'UserPromptSubmit', 'prompt': 'hello',
                    'session_id': 't', 'transcript_path': str(tmp_path / 't.jsonl')})
    assert got.stdout.decode().strip() == ''

    got, _ = _live(tmp_path, 'Stop', {'hook_event_name': 'Stop', 'stop_hook_active': False,
                                      'session_id': 't', 'transcript_path': str(tmp_path / 't.jsonl')})
    assert got.stdout.decode().strip() == ''


def test_live_post_tool_use_write_answers_for_its_matcher(tmp_path):
    """The `Write|Edit|MultiEdit` target answers for every tool its matcher names.

    Search: hook.sh post tool use multiedit live dispatcher
    """
    for tool in ('Write', 'Edit', 'MultiEdit'):
        got, _ = _live(tmp_path, 'PostToolUse:Write|Edit|MultiEdit',
                       {'hook_event_name': 'PostToolUse', 'tool_name': tool,
                        'tool_input': {'file_path': str(tmp_path / 'one.py'),
                                       'content': 'print(1)\n', 'edits': []},
                        'session_id': 't', 'transcript_path': str(tmp_path / 't.jsonl')})
        assert got.returncode == 0
        json.loads(got.stdout.decode() or '{}')       # stdout, if any, is one JSON object


def test_live_timing_env_prints_the_line(tmp_path):
    """The timing switch works through the whole route — hook.sh passes the environment."""
    got, _ = _live(tmp_path, 'Stop', {'hook_event_name': 'Stop', 'session_id': 't'},
                   env={'CLACOTO_HOOK_TIMING': '1'})
    assert 'clacoto_hook Stop:' in got.stderr.decode()


def test_live_valve_releases_the_whole_event(tmp_path):
    """The old valve spelling opens its check — the Bash event stays silent and imports nothing."""
    got, _ = _live(tmp_path, 'PreToolUse:Bash',
                   {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
                    'tool_input': {'command': 'python -m pytest tests/test_x.py'},
                    'cwd': str(tmp_path / 'project'), 'session_id': 't'},
                   env={'CLAUDE_GATE_TEST_SANDBOX_PASS': '1'})
    assert got.stdout.decode().strip() == '' and got.returncode == 0


# ————— the journal: the dispatcher's own events (event journal, step 2) —————


class TestJournaling:
    """`hook.decision` beside every decision, `hook.timing` on by default for a CLI run.

    Without `CLACOTO_JOURNAL_FILE` the pytest guard keeps these tests silent about the real
    `~/.cache/`; here the file is named, so the body can assert both what lands and what
    must never land — a prompt, a command body beyond its first token, a credential.
    """

    def test_deny_and_cancel_once_land_as_the_verdicts_they_are(self, fake, tmp_path, monkeypatch):
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))

        fake.add('stopper', cancel_once=True, tools=('Bash',),
                 answers={'permissionDecision': 'deny',
                          'permissionDecisionReason': 'the reason text with BODYTEXT never leaves'}) \
            .event('PreToolUse', 'Bash', 'stopper')

        ch.clacoto_hook_run('PreToolUse', 'Bash', {
            'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'session_id': 'sess-1',
            'tool_input': {'command': 'FOO=bar git push origin HEAD && echo BODYTEXT'}})

        event = _journal_one(journal)
        assert event['kind'] == 'hook.decision' and event['session'] == 'sess-1'
        assert event['payload'] == {'hook': 'stopper', 'verdict': 'cancel_once',
                                    'event': 'PreToolUse', 'key': 'git', 'valve_used': ''}
        assert 'BODYTEXT' not in journal.read_text(encoding='utf-8')   # not the rest, not the reason

    def test_plain_deny_allow_and_a_valve_are_all_decisions(self, fake, tmp_path, monkeypatch):
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))

        fake.add('write_hook', tools=('Write',),
                 answers={'permissionDecision': 'deny', 'permissionDecisionReason': 'search first'}) \
            .event('PreToolUse', 'Write', 'write_hook')
        ch.clacoto_hook_run('PreToolUse', 'Write', {
            'hook_event_name': 'PreToolUse', 'tool_name': 'Write', 'cwd': '/x',
            'tool_input': {'file_path': '/x/y.py', 'content': 'the whole file BODYTEXT'}})

        fake.add('open_hook', tools=('Bash',), valve='FAKE_OPEN_VALVE').event(
            'PreToolUse', 'Bash', 'open_hook')
        monkeypatch.setenv('FAKE_OPEN_VALVE', '1')
        ch.clacoto_hook_run('PreToolUse', 'Bash', {
            'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
            'tool_input': {'command': 'git push'}})

        fake.add('yes_hook', tools=('Bash',), valve='FAKE_HOOK_VALVE',
                 answers={'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                                 'permissionDecision': 'allow',
                                                 'permissionDecisionReason':
                                                     'released by FAKE_HOOK_VALVE'}}).event(
            'PostToolUse', 'Bash', 'yes_hook')
        ch.clacoto_hook_run('PostToolUse', 'Bash', {
            'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
            'tool_input': {'command': 'git push'}})

        got = [(one['payload']['hook'], one['payload']['verdict'], one['payload']['key'],
                one['payload']['valve_used']) for one in _journal_rows(journal)]
        assert got == [('write_hook', 'deny', '/x/y.py', ''),
                       ('open_hook', 'allow', 'git', 'FAKE_OPEN_VALVE'),
                       ('yes_hook', 'allow', 'git', 'FAKE_HOOK_VALVE')]
        assert 'BODYTEXT' not in journal.read_text(encoding='utf-8')   # a file body is not a key

    def test_silent_passes_crashes_and_speech_write_no_decision(self, fake, tmp_path, monkeypatch):
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))

        fake.add('quiet', tools=('Bash',)).add('broken', tools=('Bash',),
                                               raises=RuntimeError('BODYTEXT')) \
            .add('murmur', kind='record', tools=('Bash',),
                 answers={'systemMessage': 'a note BODYTEXT'}) \
            .add('revealer', kind='show', tools=('Bash',),
                 answers={'systemMessage': 'a report BODYTEXT'}) \
            .event('PreToolUse', 'Bash', 'quiet', 'broken', 'murmur', 'revealer')

        outcome = ch.clacoto_hook_run('PreToolUse', 'Bash', {
            'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
            'tool_input': {'command': 'echo BODYTEXT'}})

        assert outcome['answer']                                  # the answer goes on, unbothered
        assert _journal_rows(journal) == []                       # nothing of this is a verdict

    def test_cancel_once_second_try_journals_as_second_try(self, fake, tmp_path, monkeypatch):
        """The silent pass after a cancel-once of the same call lands as `second_try`, and a
        third silent pass (state spent) writes nothing again."""
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
        monkeypatch.setenv(ch.CLACOTO_HOOK_CANCEL_FILE, str(tmp_path / 'cancel.json'))
        fake.add('stopper', cancel_once=True, tools=('Bash',),
                 answers={'permissionDecision': 'deny', 'permissionDecisionReason': 'once'}) \
            .event('PreToolUse', 'Bash', 'stopper')
        data = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'session_id': 'sess-1',
                'tool_input': {'command': 'git push'}}
        ch.clacoto_hook_run('PreToolUse', 'Bash', data)
        fake.add('stopper', cancel_once=True, tools=('Bash',), answers={})  # second try: silent
        other = {**data, 'tool_input': {'command': 'git status'}}
        ch.clacoto_hook_run('PreToolUse', 'Bash', other)              # another command is no retry
        assert len(_journal_rows(journal)) == 1
        ch.clacoto_hook_run('PreToolUse', 'Bash', data)
        ch.clacoto_hook_run('PreToolUse', 'Bash', data)
        got = [(one['payload']['verdict'], one['payload']['key']) for one in _journal_rows(journal)]
        assert got == [('cancel_once', 'git'), ('second_try', 'git')]

    def test_the_timing_switch_journals_what_the_line_prints(self, fake, tmp_path, monkeypatch):
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
        monkeypatch.setenv(ch.CLACOTO_HOOK_TIMING_ENV, '1')

        fake.add('stopper', answers={'permissionDecision': 'deny',
                                        'permissionDecisionReason': 'no'}, tools=('Bash',)) \
            .add('seconder', tools=('Bash',)) \
            .add('whisperer', kind='record', tools=('Bash',)) \
            .event('PreToolUse', 'Bash', 'stopper', 'seconder', 'whisperer')
        _feed(monkeypatch, {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
                            'session_id': 'sess-2',
                            'tool_input': {'command': 'echo BODYTEXT git'}})

        assert ch.clacoto_hook_main(['PreToolUse:Bash']) == 0

        timing = [one for one in _journal_rows(journal) if one['kind'] == 'hook.timing']

        assert len(timing) == 1
        payload = timing[0]['payload']
        assert payload['event'] == 'PreToolUse:Bash' and timing[0]['session'] == 'sess-2'
        assert set(payload['timings']) == {'stopper', 'whisperer'}
        assert all(one >= 0 for one in payload['timings'].values())
        assert payload['total_ms'] >= 0 and payload['budget_ms'] == 300.0
        assert payload['skipped'] == {'seconder': 'the event is already stopped'}
        assert 'BODYTEXT' not in journal.read_text(encoding='utf-8')

    def test_the_timing_event_lands_by_default_no_line_unasked(self, fake, tmp_path, monkeypatch,
                                                              capsys):
        """No `CLACOTO_HOOK_TIMING` in the environment — the `hook.timing` event is written anyway.

        Search: hook.timing journal event default on no flag CLACOTO_HOOK_TIMING unset
        """
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
        monkeypatch.delenv(ch.CLACOTO_HOOK_TIMING_ENV, raising=False)

        fake.add('journal', kind='record').event('Stop', '', 'journal')
        _feed(monkeypatch, {'hook_event_name': 'Stop', 'session_id': 's'})

        assert ch.clacoto_hook_main(['Stop']) == 0

        err = capsys.readouterr().err
        timing = [one for one in _journal_rows(journal) if one['kind'] == 'hook.timing']

        assert 'clacoto_hook Stop:' not in err                     # the line stays the opt-in half
        assert len(timing) == 1 and timing[0]['session'] == 's'
        assert timing[0]['payload']['event'] == 'Stop'
        assert set(timing[0]['payload']['timings']) == {'journal'}

    def test_timing_zero_silences_the_line_and_the_journal_alike(self, fake, tmp_path, monkeypatch,
                                                                 capsys):
        """`CLACOTO_HOOK_TIMING=0` — off entirely: no stderr line, no `hook.timing` event.

        Search: hook timing zero turns off journal stderr CLACOTO_HOOK_TIMING
        """
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
        monkeypatch.setenv(ch.CLACOTO_HOOK_TIMING_ENV, '0')

        fake.add('journal', kind='record').event('Stop', '', 'journal')
        _feed(monkeypatch, {'hook_event_name': 'Stop'})

        assert ch.clacoto_hook_main(['Stop']) == 0

        assert 'clacoto_hook Stop:' not in capsys.readouterr().err
        assert _journal_rows(journal) == []

    def test_the_live_timing_line_and_the_journal_agree(self, tmp_path):
        """Through the whole route: the stderr line and the journal event are the same numbers."""
        journal = tmp_path / 'events.jsonl'
        got, _ = _live(tmp_path, 'PreToolUse:Bash',
                       {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
                        'session_id': 'live-1',
                        'tool_input': {'command': 'git push https://user:S3CRET@host x && '
                                                  'echo BODYTEXT'}},
                       env={ch.CLACOTO_HOOK_TIMING_ENV: '1', 'CLACOTO_JOURNAL_FILE': str(journal)})

        assert 'total=' in got.stderr.decode()
        timing = [one for one in _journal_rows(journal) if one['kind'] == 'hook.timing']

        assert len(timing) == 1 and timing[0]['session'] == 'live-1'
        assert timing[0]['payload']['total_ms'] > 0
        text = journal.read_text(encoding='utf-8')
        assert 'S3CRET' not in text and 'BODYTEXT' not in text   # neither a credential nor a body


# ————— the tables as parameters: an extension answers for its own table —————


def test_extension_module_tables_run_through_the_public_entry(tmp_path, monkeypatch, capsys, fake):
    """A temp extension module with its own tables: the public entry runs them, one merged JSON.

    Search: extension tables public entry merged json own checks dispatcher

    The module below stands for a real extension: its `CLACOTO_EXT_HOOK_CHECKS`/`_EVENTS`
    have the base's shape but name the extension's own checks. The base's registration must
    stand aside — `fake` wires a loud hook under the same `(event, matcher)` of the base's
    globals, and the run must never reach it.
    """
    dispatch = _extension_tables_module(tmp_path, monkeypatch)

    fake.add('base_loud').event('UserPromptSubmit', '', 'base_loud')
    _feed(monkeypatch, {'hook_event_name': 'UserPromptSubmit', 'prompt': 'go'})

    assert ch.clacoto_hook_main(
        ['UserPromptSubmit'], checks=dispatch.CLACOTO_EXT_HOOK_CHECKS,
        events=dispatch.CLACOTO_EXT_HOOK_EVENTS) == 0

    out = json.loads(capsys.readouterr().out)
    assert fake.calls == []                                       # no check of the base ran
    assert out['hookSpecificOutput'] == {
        'hookEventName': 'UserPromptSubmit',
        'additionalContext': 'the extension marked\nthe extension greets'}


def test_run_with_passed_tables_names_only_the_caller_s_checks(tmp_path, monkeypatch, fake):
    """`clacoto_hook_run(..., checks=…, events=…)` — the caller's table is the only registration.

    Search: dispatcher run checks events parameters caller tables outcome ran
    """
    dispatch = _extension_tables_module(tmp_path, monkeypatch)

    fake.add('base_loud').event('UserPromptSubmit', '', 'base_loud')

    outcome = ch.clacoto_hook_run('UserPromptSubmit', '', {'hook_event_name': 'UserPromptSubmit'},
                                  checks=dispatch.CLACOTO_EXT_HOOK_CHECKS,
                                  events=dispatch.CLACOTO_EXT_HOOK_EVENTS)

    assert fake.calls == []
    assert outcome['ran'] == ['marker', 'greeter']
    assert set(outcome['timings']) == {'marker', 'greeter'}


def _plain(text):
    """The terminal text without colours, for widget assertions."""
    from clacoto.widget_.widget_terminal import _widget_terminal_plain
    return _widget_terminal_plain(text)


def _widgets_off(monkeypatch, value, on_value=None):
    """Point the dispatcher's `hooks.widgets_off` (and `widgets_on`) reads at fixed lists."""
    import clacoto_tools.config_.config_setting as _cfg
    table = {'hooks.widgets_off': value, 'hooks.widgets_on': on_value or []}
    monkeypatch.setattr(_cfg, 'config_setting_get',
                        lambda key, default=None: table.get(key, default))


class _Fake:
    def __init__(self, monkeypatch):
        self.calls = []
        self._monkeypatch = monkeypatch

    def add(self, name, kind='gate', answers=None, raises=None, budget_ms=100, tools=(), valve='',
            cancel_once=False, module=None, does='', widget_on=True):
        entry = {'file': f'src/clacoto/hook_/claude_hook/fake/{name}.py',
                 'module': module or f'fake_check_{name}',
                 'func': f'check_{name}', 'tools': tuple(tools), 'kind': kind,
                 'budget_ms': budget_ms, 'does': does, 'widget_on': widget_on}
        if valve:
            entry['valve'] = valve
        if cancel_once:
            entry['cancel_once'] = True
        module = types.ModuleType(entry['module'])

        def run(data, name=name, answers=answers, raises=raises):
            self.calls.append(name)
            if raises is not None:
                raise raises
            return dict(answers or {})

        setattr(module, entry['func'], run)
        self._monkeypatch.setitem(sys.modules, entry['module'], module)
        self._monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, name, entry)
        return self

    def event(self, event, matcher='', *names):
        self._monkeypatch.setitem(ch.CLACOTO_HOOK_EVENTS, (event, matcher), tuple(names))
        return self


def _fake_signal_timing(monkeypatch):
    """Record ceiling timer arms and return the installed SIGALRM handler as a cut."""
    armed = []

    def fake_setitimer(which, seconds):
        armed.append(seconds)
        return (0.0, 0.0)

    monkeypatch.setattr(ch.signal, 'setitimer', fake_setitimer)

    def cut():
        handler = ch.signal.getsignal(ch.signal.SIGALRM)
        handler(ch.signal.SIGALRM, None)

    return armed, cut


def _old_route(module_name: str, func_name: str, payload: dict) -> str:
    """What the retired group route answered to this payload, as the text of its stop.

    `claude_hook_dispatch.claude_hook_dispatch_run` imported the check module, called this very
    function with this very payload, and a non-empty `claude_hook_said` of the answer went to
    `stderr` with code `2` — so the text is the decision, word for word. Empty means code `0`.

    Search: old group route decision rule said stderr code 2
    """
    from clacoto.hook_.claude_hook.claude_hook import claude_hook_said

    return claude_hook_said(getattr(importlib.import_module(module_name), func_name)(payload))


def _transcript(tmp_path, calls: list) -> str:
    """A session transcript of `[(tool, input, seconds ago)]`, the shape Claude Code writes."""
    from datetime import datetime, timezone

    now = time.time()        # the real now: the hook measures the window against it
    path = tmp_path / 'session.jsonl'
    rows = [{'type': 'user', 'message': {'content': 'hello'},
             'timestamp': datetime.fromtimestamp(now - 9999, tz=timezone.utc).isoformat().replace('+00:00', 'Z')}]

    for name, given, ago in calls:
        rows.append({'type': 'assistant',
                     'timestamp': datetime.fromtimestamp(now - ago, tz=timezone.utc).isoformat().replace('+00:00', 'Z'),
                     'message': {'content': [{'type': 'tool_use', 'name': name, 'input': given}]}})
    path.write_text('\n'.join(json.dumps(one, ensure_ascii=False) for one in rows) + '\n', encoding='utf-8')

    return str(path)


def _feed(monkeypatch, data: dict):
    monkeypatch.setattr(sys, 'stdin', _Pipe(json.dumps(data).encode('utf-8')))


class _Pipe:
    """A stdin that only answers `buffer.read()` — the shape `clacoto_hook_main` uses."""

    def __init__(self, raw: bytes):
        self.buffer = io.BytesIO(raw)


def _extension_tables_module(tmp_path, monkeypatch):
    """A temp extension module with its own tables and its own checks, laid for a run.

    Two files in a temp dir: the dispatch module (a `CLACOTO_<NAME>_HOOK_CHECKS`/`_EVENTS`
    pair, the shape a real extension owns) and the check functions it names. The modules are
    registered through `monkeypatch`, so nothing of them outlives the test.

    Returns:
        module: the dispatch module, `CLACOTO_EXT_HOOK_CHECKS`/`_EVENTS` ready to pass.
    """
    (tmp_path / 'fake_ext_checks.py').write_text(
        'def marker(event):\n'
        '    return {"additionalContext": "the extension marked"}\n'
        '\n'
        'def greeter(event):\n'
        '    return {"additionalContext": "the extension greets"}\n', encoding='utf-8')
    (tmp_path / 'fake_ext_dispatch.py').write_text(
        'CLACOTO_EXT_HOOK_CHECKS = {\n'
        "    'marker': {'module': 'fake_ext_checks', 'func': 'marker', 'kind': 'record',\n"
        "               'tools': (), 'budget_ms': 100},\n"
        "    'greeter': {'module': 'fake_ext_checks', 'func': 'greeter', 'kind': 'show',\n"
        "                'tools': (), 'budget_ms': 100},\n"
        '}\n'
        'CLACOTO_EXT_HOOK_EVENTS = {("UserPromptSubmit", ""): ("marker", "greeter")}\n',
        encoding='utf-8')
    monkeypatch.syspath_prepend(str(tmp_path))

    out = None
    for name in ('fake_ext_checks', 'fake_ext_dispatch'):
        module = importlib.util.module_from_spec(importlib.util.spec_from_file_location(
            name, tmp_path / f'{name}.py'))
        monkeypatch.setitem(sys.modules, name, module)      # undone when the test ends
        module.__spec__.loader.exec_module(module)
        out = module
    return out


def _card_of(rel: str) -> dict:
    """The `HOOK` card of a check file, read by ast — importing the whole floor here is too dear."""
    import ast

    tree = ast.parse((ROOT / rel).read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                getattr(one, 'id', '') == 'HOOK' for one in node.targets):
            return ast.literal_eval(node.value)

    raise AssertionError(f'{rel} has no HOOK card')


def _live(tmp_path, target, payload, env=None):
    """One real call: `bash hooks/hook.sh <target>` from a fake project, a private HOME."""
    home = tmp_path / 'home'
    project = tmp_path / 'project'
    (home / '.claude').mkdir(parents=True, exist_ok=True)
    (project / '.clacoto').mkdir(parents=True, exist_ok=True)
    (project / '.git').mkdir(exist_ok=True)                # a git root of its own, not this checkout's
    # The entry point a real install carries: discovery reads `clacoto.hooks` from metadata,
    # and the shared .venv's editable install of the main checkout predates the group.
    dist = tmp_path / 'dist' / 'clacoto-0.1.147.dist-info'
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'entry_points.txt').write_text(
        '[clacoto.hooks]\nclacoto = clacoto.hook_.hook:HOOKS\n', encoding='utf-8')
    full = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'PYTHONPATH': str(tmp_path / 'dist'),
            'CLAUDE_PLUGIN_OPTION_PYTHON': sys.executable, 'TMPDIR': str(tmp_path),
            # a test route, not a person's prompt: the stats self-refresh must not spawn a detached
            # child here (the env is cleared of the pytest/probe marks the tick otherwise reads).
            'CLACOTO_STATS_REFRESH': '0'}
    full.update(env or {})
    base = dict(os.environ)
    base.clear()
    base.update(full)

    got = subprocess.run(['bash', str(ROOT / 'hooks' / 'hook.sh'), target],
                         input=json.dumps(payload).encode(), capture_output=True,
                         cwd=str(project), env=base, timeout=120)

    assert b'Traceback' not in got.stderr, got.stderr
    assert got.returncode == 0, got.stderr
    return got, project


def _journal_rows(path: Path) -> list:
    """Every event of the journal file, in order; [] when nothing was written."""
    if not path.is_file():
        return []

    return [json.loads(one) for one in path.read_text(encoding='utf-8').splitlines() if one]


def _journal_one(path: Path) -> dict:
    rows = _journal_rows(path)

    assert len(rows) == 1, rows

    return rows[0]
