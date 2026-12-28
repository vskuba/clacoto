"""The hook event catalogue: every event, its outcomes in order, outcome reading, badges.

Search: hook event catalogue tests, hook_event_outcome, hook_event_badge, hooks.badges
"""
import json
from pathlib import Path

import pytest

from clacoto.widget_.widget_terminal import widget_terminal

from clacoto.hook_.hook_event import (
    HOOK_EVENTS, HookEvent, hook_event, hook_event_outcome, hook_event_badge,
    hook_event_badges_error, hook_event_outcomes_off_error,
    hook_event_outcomes_off, hook_event_own_badge,
)



def test_catalogue_has_all_35_events_in_lifecycle_order():
    """The 35 events of the reference, in lifecycle order, no more, no fewer."""
    assert len(HOOK_EVENTS) == 35
    assert [one.name for one in HOOK_EVENTS] == [
        'SessionStart', 'Setup', 'UserPromptSubmit', 'UserPromptExpansion',
        'PreSkillShellCommand', 'PreToolUse', 'PermissionRequest', 'PermissionDenied',
        'PostToolUse', 'PostToolUseFailure', 'PostToolBatch', 'Notification',
        'MessageDisplay', 'SubagentStart', 'SubagentStop', 'TaskCreated',
        'TaskCompleted', 'Stop', 'StopFailure', 'Interrupt', 'TeammateIdle',
        'InstructionsLoaded', 'ConfigChange', 'CwdChanged', 'DirectoryAdded',
        'FileChanged', 'WorktreeCreate', 'WorktreeRemove', 'PreCompact',
        'PostCompact', 'PreModelSwitch', 'PostModelSwitch', 'Elicitation',
        'ElicitationResult', 'SessionEnd']
    assert all(isinstance(one, HookEvent) for one in HOOK_EVENTS)


def test_every_when_is_short_own_words():
    """`when` is one short own-words line, at most 60 characters."""
    for one in HOOK_EVENTS:
        assert one.when and len(one.when) <= 60, one.name


def test_outcome_lists_match_the_reference_words():
    """Outcome ids are the reference's own words, in the order the owner set."""
    assert _outcomes('PreToolUse') == [
        'permissionDecision: deny', 'permissionDecision: ask',
        'permissionDecision: allow', 'permissionDecision: defer',
        'updatedInput', 'additionalContext', 'no answer']
    assert _outcomes('PostToolUse') == [
        'decision: block', 'updatedToolOutput', 'additionalContext', 'no answer']
    assert _outcomes('PermissionRequest') == [
        'behavior: deny', 'behavior: allow', 'updatedInput', 'no answer']
    assert _outcomes('PreModelSwitch') == [
        'permissionDecision: deny', 'permissionDecision: ask',
        'permissionDecision: allow', 'no answer']
    assert _outcomes('Elicitation') == [
        'action: decline', 'action: cancel', 'action: accept', 'no answer']
    assert _outcomes('ElicitationResult') == [
        'action: decline', 'action: cancel', 'action: accept', 'no answer']
    for name in ('UserPromptSubmit', 'UserPromptExpansion', 'PostToolUseFailure',
                 'PostToolBatch', 'Stop', 'SubagentStop'):
        assert _outcomes(name) == ['decision: block', 'additionalContext', 'no answer'], name
    for name in ('SessionStart', 'SubagentStart', 'PostModelSwitch'):
        assert _outcomes(name) == ['additionalContext', 'no answer'], name
    assert _outcomes('PermissionDenied') == ['retry: true', 'no answer']
    assert _outcomes('PreSkillShellCommand') == ['permissionDecision: deny', 'no answer']
    for name in ('TaskCreated', 'TaskCompleted', 'TeammateIdle', 'ConfigChange',
                 'PreCompact'):
        assert _outcomes(name) == ['decision: block', 'no answer'], name
    assert _outcomes('MessageDisplay') == ['displayContent', 'no answer']
    assert _outcomes('WorktreeCreate') == ['worktreePath', 'hook failed']
    assert _outcomes('WorktreeRemove') == ['hook failed', 'no answer']
    for name in ('Setup', 'Notification', 'StopFailure', 'Interrupt',
                 'InstructionsLoaded', 'CwdChanged', 'DirectoryAdded', 'FileChanged',
                 'PostCompact', 'SessionEnd'):
        assert _outcomes(name) == ['no answer'], name


def test_outcome_reads_nested_and_flat_spellings():
    """hookSpecificOutput and flat answers read the same; exit code 2 blocks."""
    nested = {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                     'permissionDecision': 'deny'}}
    assert hook_event_outcome('PreToolUse', nested) == 'permissionDecision: deny'
    assert hook_event_outcome('PreToolUse', {'permissionDecision': 'deny'}) \
        == 'permissionDecision: deny'
    assert hook_event_outcome('PreToolUse', {'exit_code': 2}) == 'permissionDecision: deny'
    assert hook_event_outcome('PreToolUse', {'decision': 'block'}) \
        == 'permissionDecision: deny'
    assert hook_event_outcome('PreModelSwitch', {'decision': 'block'}) \
        == 'permissionDecision: deny'
    assert hook_event_outcome('PreModelSwitch', {'exit_code': 2}) \
        == 'permissionDecision: deny'
    assert hook_event_outcome('Stop', {'decision': 'block'}) == 'decision: block'
    assert hook_event_outcome('Stop', {'exit_code': 2}) == 'decision: block'
    assert hook_event_outcome('Stop', {'hookSpecificOutput': {'additionalContext': 'x'}}) \
        == 'additionalContext'
    assert hook_event_outcome('Stop', {'additionalContext': 'x'}) == 'additionalContext'
    assert hook_event_outcome('PermissionRequest',
                              {'hookSpecificOutput': {'decision': {'behavior': 'allow',
                                                                   'updatedInput': {'a': 1}}}}) \
        == 'behavior: allow'
    assert hook_event_outcome('PermissionRequest', {'behavior': 'deny'}) == 'behavior: deny'
    assert hook_event_outcome('PermissionDenied', {'hookSpecificOutput': {'retry': True}}) \
        == 'retry: true'
    assert hook_event_outcome('PermissionDenied', {'retry': False}) == 'no answer'
    assert hook_event_outcome('Elicitation', {'hookSpecificOutput': {'action': 'accept'}}) \
        == 'action: accept'
    assert hook_event_outcome('Elicitation', {'exit_code': 2}) == 'action: decline'
    assert hook_event_outcome('Elicitation', {'decision': 'block'}) == 'action: decline'
    assert hook_event_outcome('MessageDisplay',
                              {'hookSpecificOutput': {'displayContent': 'x'}}) \
        == 'displayContent'
    assert hook_event_outcome('WorktreeCreate', {'worktreePath': '/tmp/w'}) == 'worktreePath'
    assert hook_event_outcome('WorktreeCreate', {'exit_code': 1}) == 'hook failed'
    assert hook_event_outcome('WorktreeRemove', {'exit_code': 1}) == 'hook failed'
    assert hook_event_outcome('WorktreeRemove', {'exit_code': 0}) == 'no answer'


def test_outcome_takes_the_first_in_the_event_order():
    """Several signals at once: the first in the event's list wins."""
    assert hook_event_outcome('PreToolUse', {
        'hookSpecificOutput': {'permissionDecision': 'allow', 'updatedInput': {'a': 1},
                               'additionalContext': 'x'}}) == 'permissionDecision: allow'
    assert hook_event_outcome('PreToolUse', {
        'hookSpecificOutput': {'permissionDecision': 'defer', 'updatedInput': {'a': 1}}}) \
        == 'permissionDecision: defer'
    assert hook_event_outcome('PreToolUse', {
        'hookSpecificOutput': {'updatedInput': {'a': 1}, 'additionalContext': 'x'}}) \
        == 'updatedInput'
    assert hook_event_outcome('PostToolUse', {
        'decision': 'block',
        'hookSpecificOutput': {'updatedToolOutput': {'x': 1}}}) == 'decision: block'
    assert hook_event_outcome('Elicitation', {
        'hookSpecificOutput': {'action': 'accept'}}) == 'action: accept'
    assert hook_event_outcome('Elicitation', {
        'hookSpecificOutput': {'action': 'cancel'}}) == 'action: cancel'
    assert hook_event_outcome('Elicitation', {
        'hookSpecificOutput': {'action': 'decline'}}) == 'action: decline'


def test_outcome_nothing_gives_no_answer_and_unknown_never_errors():
    """An empty answer is `no answer` (except WorktreeCreate); unknown events read too."""
    for one in HOOK_EVENTS:
        if one.name == 'WorktreeCreate':
            continue
        assert hook_event_outcome(one.name, {}) == 'no answer', one.name
        assert hook_event_outcome(one.name, None) == 'no answer', one.name
    assert hook_event_outcome('WorktreeCreate', {}) == 'hook failed'
    assert hook_event_outcome('NotAnEvent', {'decision': 'block'}) == 'decision: block'
    assert hook_event_outcome('NotAnEvent', {}) == 'no answer'
    assert hook_event_outcome('', {'additionalContext': 'x'}) == 'additionalContext'


def test_every_outcome_is_within_its_event_list_for_sample_answers():
    """The outcome of any answer lands in the event's own list."""
    samples = [
        ('PreToolUse', {'hookSpecificOutput': {'permissionDecision': 'ask'}}),
        ('PreToolUse', {'hookSpecificOutput': {'updatedInput': {}}}),
        ('PostToolUse', {'hookSpecificOutput': {'updatedToolOutput': {}}}),
        ('SessionStart', {'hookSpecificOutput': {'additionalContext': 'x'}}),
        ('Setup', {'hookSpecificOutput': {'additionalContext': 'x'}}),
        ('WorktreeCreate', {'hookSpecificOutput': {'worktreePath': '/x'}}),
    ]
    for event, answer in samples:
        assert hook_event_outcome(event, answer) in _outcomes(event), event


def test_start_badges_by_outcome():
    """The start set: the word of the outcome itself; what changes is CHANGED, what tells is TOLD AGENT."""
    assert hook_event_badge('PreToolUse', 'permissionDecision: deny') \
        == {'word': 'DENY', 'colour': 'pink'}
    assert hook_event_badge('PermissionRequest', 'behavior: deny') == {'word': 'DENY', 'colour': 'pink'}
    assert hook_event_badge('Stop', 'decision: block') == {'word': 'BLOCK', 'colour': 'pink'}
    # decision: block stops nothing after the tool ran: the agent is told.
    assert hook_event_badge('PostToolUse', 'decision: block') \
        == {'word': 'BLOCK', 'colour': 'yellow'}
    assert hook_event_badge('PostToolUseFailure', 'decision: block') \
        == {'word': 'BLOCK', 'colour': 'yellow'}
    assert hook_event_badge('PreToolUse', 'permissionDecision: ask') \
        == {'word': 'ASK', 'colour': 'violet'}
    assert hook_event_badge('PreToolUse', 'permissionDecision: allow') \
        == {'word': 'ALLOW', 'colour': 'green'}
    assert hook_event_badge('PermissionRequest', 'behavior: allow') \
        == {'word': 'ALLOW', 'colour': 'green'}
    assert hook_event_badge('Elicitation', 'action: accept') == {'word': 'ACCEPT', 'colour': 'green'}
    assert hook_event_badge('PreToolUse', 'permissionDecision: defer') \
        == {'word': 'DEFER', 'colour': 'gray'}
    assert hook_event_badge('Elicitation', 'action: decline') == {'word': 'DECLINE', 'colour': 'pink'}
    assert hook_event_badge('Elicitation', 'action: cancel') == {'word': 'CANCEL', 'colour': 'gray'}
    assert hook_event_badge('PreToolUse', 'updatedInput') == {'word': 'CHANGED', 'colour': 'blue'}
    assert hook_event_badge('PostToolUse', 'updatedToolOutput') == {'word': 'CHANGED', 'colour': 'blue'}
    assert hook_event_badge('MessageDisplay', 'displayContent') == {'word': 'CHANGED', 'colour': 'blue'}
    assert hook_event_badge('WorktreeCreate', 'worktreePath') == {'word': 'CHANGED', 'colour': 'blue'}
    assert hook_event_badge('Stop', 'additionalContext') == {'word': 'TOLD AGENT', 'colour': 'yellow'}
    assert hook_event_badge('PermissionDenied', 'retry: true') \
        == {'word': 'RETRY', 'colour': 'yellow'}
    assert hook_event_badge('WorktreeCreate', 'hook failed') == {'word': 'HOOK FAILED', 'colour': 'pink'}
    assert hook_event_badge('Setup', 'no answer') == {'word': 'NO ANSWER', 'colour': 'green'}


def test_badge_setting_overrides_and_broken_entries_fall_back(monkeypatch):
    """hooks.badges changes word and colour; a broken entry shows the start badge."""
    import clacoto_tools.config_.config_setting as cfg
    monkeypatch.setattr(cfg, 'config_setting_get',
                        lambda key, default=None: {'Stop': {'decision: block': {
                            'word': 'HELD', 'colour': 'orange'}}})
    assert hook_event_badge('Stop', 'decision: block') == {'word': 'HELD', 'colour': 'orange'}
    monkeypatch.setattr(cfg, 'config_setting_get',
                        lambda key, default=None: {'Stop': {'decision: block': {
                            'word': 'held', 'colour': 'orange'}}})
    assert hook_event_badge('Stop', 'decision: block') == {'word': 'BLOCK', 'colour': 'pink'}
    monkeypatch.setattr(cfg, 'config_setting_get',
                        lambda key, default=None: {'Stop': {'decision: block': {
                            'word': 'HELD', 'colour': 'red'}}})
    assert hook_event_badge('Stop', 'decision: block') == {'word': 'BLOCK', 'colour': 'pink'}


def test_badges_setting_validation():
    """The schema check: clear messages, own badge ids allowed, bad words refused."""
    assert hook_event_badges_error({}) == ''
    assert hook_event_badges_error({'Stop': {'decision: block': {
        'word': 'HELD', 'colour': 'orange'}}}) == ''
    assert hook_event_badges_error({'PostToolUse': {'confident': {
        'word': 'HIT', 'colour': 'blue'}}}) == ''
    err = hook_event_badges_error({'Stop': {'decision: block': {'word': 'held'}}})
    assert 'Stop' in err and 'decision: block' in err and 'capital' in err
    err = hook_event_badges_error({'Stop': {'decision: block': {'word': 'A' * 17}}})
    assert 'Stop' in err and '16' in err
    err = hook_event_badges_error({'Stop': {'decision: block': {'colour': 'red'}}})
    assert 'Stop' in err and 'pink' in err and 'red' in err
    assert hook_event_badges_error({'NoEvent': {'no answer': {}}})
    assert hook_event_badges_error({'Stop': {'nope': {}}})
    assert hook_event_badges_error([])


def test_outcomes_off_setting_validation_and_reading(monkeypatch):
    """Entries are objects with hook/event/outcome; the reader returns a set of triples."""
    assert hook_event_outcomes_off_error([]) == ''
    assert hook_event_outcomes_off_error(
        [{'hook': 'clacoto/loop', 'event': 'Stop', 'outcome': 'decision: block'}]) == ''
    err = hook_event_outcomes_off_error(
        [{'hook': 'clacoto/loop', 'event': 'Stop', 'outcome': 'nope'}])
    assert 'Stop' in err and 'nope' in err
    err = hook_event_outcomes_off_error([{'hook': 'loop', 'event': 'Stop',
                                          'outcome': 'decision: block'}])
    assert 'hook' in err
    assert hook_event_outcomes_off_error(['clacoto/loop:Stop:decision: block'])
    import clacoto_tools.config_.config_setting as cfg
    monkeypatch.setattr(cfg, 'config_setting_get',
                        lambda key, default=None: [
                            {'hook': 'clacoto/loop', 'event': 'Stop',
                             'outcome': 'decision: block'},
                            {'hook': 'clacoto/recipe_show', 'event': 'PostToolUse',
                             'outcome': 'confident'},
                            'junk', {'hook': 'x'}])
    assert hook_event_outcomes_off() == {
        ('clacoto/loop', 'Stop', 'decision: block'),
        ('clacoto/recipe_show', 'PostToolUse', 'confident')}


def test_own_badges_defaults_and_override(monkeypatch):
    """recipe_show and loop keep their own badges; hooks.badges can reword them."""
    assert hook_event_own_badge('PostToolUse', 'confident') == ('FOUND', 'green')
    assert hook_event_own_badge('PostToolUse', 'weak') == ('NOT SURE', 'yellow')
    assert hook_event_own_badge('PostToolUse', 'none') == ('NOT FOUND', 'pink')
    assert hook_event_own_badge('Stop', 'question') == ('QUESTION', 'yellow')
    assert hook_event_own_badge('Stop', 'create') == ('CREATE', 'yellow')
    assert hook_event_own_badge('Stop', 'improve') == ('IMPROVE', 'yellow')
    import clacoto_tools.config_.config_setting as cfg
    monkeypatch.setattr(cfg, 'config_setting_get',
                        lambda key, default=None: {'Stop': {'create': {
                            'word': 'MAKE IT', 'colour': 'blue'}}})
    assert hook_event_own_badge('Stop', 'create') == ('MAKE IT', 'blue')
    assert hook_event_own_badge('Stop', 'question') == ('QUESTION', 'yellow')


def test_the_table_of_events_shows_the_own_badge_in_force(monkeypatch):
    """A word the owner typed for a badge of `recipe_show` stands in the row, not the declared one."""
    from clacoto.hook_.hook_event import clacoto_hook_events
    import clacoto.hook_.hook_event as events_module
    monkeypatch.setattr(events_module, 'hook_event_own_badge',
                        lambda event, badge_id: ('GOT IT', 'blue') if badge_id == 'confident' else ('OTHER', 'gray'))
    words = {(row['name'], row['id']): row['badge'] for row in clacoto_hook_events()['own']}
    assert words['recipe_show', 'confident'] == {'word': 'GOT IT', 'colour': 'blue'}
    assert words['recipe_show', 'none'] == {'word': 'OTHER', 'colour': 'gray'}


def test_loop_badge_rewords_and_switches_off(monkeypatch):
    """hooks.badges rewords CREATE; hooks.outcomes_off silences the nudge."""
    from clacoto.tool_.tool_loop_creation import tool_loop_creation_widget
    payload = _load('loop_auto-create.json')
    assert '[CREATE]' in _plain(tool_loop_creation_widget(payload))
    _set(monkeypatch, {'Stop': {'create': {'word': 'MAKE IT', 'colour': 'blue'}}})
    text = _plain(tool_loop_creation_widget(payload))
    assert '[MAKE IT]' in text and '[CREATE]' not in text
    _set(monkeypatch, [{'hook': 'clacoto/loop', 'event': 'Stop', 'outcome': 'create'}])
    assert tool_loop_creation_widget(payload).state == 'silent'


def test_recipe_show_badge_rewords_and_switches_off(monkeypatch):
    """hooks.badges rewords FOUND; outcomes_off hides only that verdict's blocks."""
    from clacoto.hook_.claude_hook.claude_hook_recipe_show import \
        claude_hook_recipe_show_widget
    payload = _load('recipe_show_found.json')
    assert '[FOUND]' in _plain(claude_hook_recipe_show_widget(payload))
    _set(monkeypatch, {'PostToolUse': {'confident': {'word': 'HIT', 'colour': 'blue'}}})
    text = _plain(claude_hook_recipe_show_widget(payload))
    assert '[HIT]' in text and '[FOUND]' not in text
    _set(monkeypatch, [{'hook': 'clacoto/recipe_show', 'event': 'PostToolUse',
                        'outcome': 'confident'}])
    assert claude_hook_recipe_show_widget(payload).state == 'silent'
    assert _plain(claude_hook_recipe_show_widget(payload)) == ''


def test_declared_outcomes_cover_every_approved_look():
    """Every approved look of a core hook gives an answer of a declared outcome.

    The look payloads are renderer inputs, so the representative answer is
    read from their signals: a block/stopped verdict denies, a decision
    blocks, a shown recipe tells the agent, a stats report blocks, a
    changed retro_out updates the input, and nothing else gives `no answer`.
    """
    from clacoto.hook_.hook import HOOKS
    declared = {}
    for record in HOOKS:
        if record.outcomes:
            declared.setdefault((record.name, record.events[0]), set()).update(record.outcomes)
    widgets = Path(__file__).resolve().parent / 'claude_hook' / 'widgets'
    checked = 0
    for sample in sorted(widgets.glob('*.json')):
        hook, _, state = sample.name[:-5].rpartition('_')
        if state in ('silent', 'failure', 'common'):
            continue
        payload = json.loads(sample.read_text(encoding='utf-8'))
        event = next((ev for (name, ev), _ in declared.items() if name == hook), None)
        if not event or (hook, event) not in declared:
            continue
        answer = _representative_answer(event, payload)
        outcome = hook_event_outcome(event, answer)
        assert outcome in declared[(hook, event)], (
            f'{sample.name}: {outcome!r} is not one of {sorted(declared[(hook, event)])}')
        checked += 1
    assert checked >= 25


def test_chosen_word_rebadges_deploy_and_keeps_the_agent_field(monkeypatch):
    """A word chosen on the tab reaches DEPLOY's message; the agent field is untouched."""
    from clacoto.clacoto.clacoto_hook import _clacoto_hook_widget_rebadge
    from clacoto.hook_.claude_hook.claude_hook_deploy import claude_hook_deploy_widget
    _set(monkeypatch, {'PreToolUse': {'permissionDecision: deny': {'word': 'HELD', 'colour': 'orange'}}})
    verdict = {'deploy': True, 'stopped': 1, 'why': 'checks failed',
               'report': 'lint: 1', 'checked': True, 'root': '/tmp/x', 'valve': '', 'report': ''}
    from clacoto.hook_.claude_hook.claude_hook_answer import claude_hook_answer
    from clacoto.hook_.claude_hook.claude_hook_deploy import claude_hook_deploy_format
    answer = claude_hook_answer('PreToolUse', claude_hook_deploy_widget(verdict),
                                claude_hook_deploy_format(verdict))
    before = answer.get('permissionDecisionReason')
    _clacoto_hook_widget_rebadge('deploy', {'badges': False}, 'PreToolUse', answer)
    assert '[HELD]' in answer['systemMessage']
    assert '\x1b[48;5;208m' in answer['systemMessage']
    assert answer.get('permissionDecisionReason') == before
    assert '[HELD]' not in str(answer.get('permissionDecisionReason'))


def test_rebadge_skips_own_badges_and_broken(monkeypatch):
    """recipe_show, loop and a BROKEN message keep their own word."""
    from clacoto.clacoto.clacoto_hook import _clacoto_hook_widget_rebadge
    _set(monkeypatch, {'PreToolUse': {'permissionDecision: deny': {'word': 'HELD', 'colour': 'orange'}}})
    answer = {'hookSpecificOutput': {'permissionDecision': 'deny'},
              'systemMessage': 'TOOL SEARCH  [FOUND]  "recipe"'}
    _clacoto_hook_widget_rebadge('recipe_show', {'badges': True}, 'PreToolUse', answer)
    assert '[FOUND]' in answer['systemMessage']
    broken = {'decision': 'block', 'systemMessage': 'DEPLOY  [BROKEN]  "deploy"'}
    _clacoto_hook_widget_rebadge('deploy', {'badges': False}, 'Stop', broken)
    assert '[BROKEN]' in broken['systemMessage']


def test_default_widget_chosen_word_shows(monkeypatch):
    """The default widget draws with the badge in force for the outcome."""
    from clacoto.hook_.hook_widget import hook_widget_common
    from clacoto.widget_.widget_terminal import widget_terminal
    _set(monkeypatch, {'PreToolUse': {'permissionDecision: deny': {'word': 'HELD', 'colour': 'orange'}}})
    widget = hook_widget_common('demo', 'gate', 'does a thing', 'it happened',
                                event='PreToolUse',
                                answer={'hookSpecificOutput': {'permissionDecision': 'deny'}})
    drawn = widget_terminal(widget, color=True)
    assert '[HELD]' in drawn and '\x1b[48;5;208m' in drawn


def test_a_hook_that_prints_nothing_without_an_answer_has_no_badge_for_it():
    """A gate that lets the call through is silent, so only a record keeps the badge of `no answer`."""
    from clacoto.hook_.hook_event import clacoto_hook_events
    from clacoto.hook_.hook import HOOKS
    kinds = {(one.name, event): one.kind for one in HOOKS for event in one.events}
    rows = [row for row in clacoto_hook_events()['hooks'] if row['package'] == 'clacoto']
    silent = [(row['name'], badge['event']) for row in rows for badge in row['badges']
              if badge['outcome'] == 'no answer']
    assert ('tool_usage', 'PostToolUse') in silent
    assert {kinds[one] for one in silent} == {'record'}
    deploy = next(row for row in rows if row['name'] == 'deploy')
    assert 'no answer' in deploy['events']['PreToolUse'], 'the outcome itself stays declared'



def _outcomes(name):
    return list(hook_event(name).outcomes)


def _load(name):
    here = Path(__file__).resolve().parent / 'claude_hook' / 'widgets'
    return json.loads((here / name).read_text(encoding='utf-8'))


def _plain(widget, color=True):
    return widget_terminal(widget, color=color)


def _set(monkeypatch, value):
    import clacoto_tools.config_.config_setting as cfg
    monkeypatch.setattr(cfg, 'config_setting_get', lambda key, default=None: value)


def _representative_answer(event, payload):
    """The answer a look payload stands for, from its decision signals only."""
    if payload.get('block') is True or payload.get('stopped'):
        if event == 'PreToolUse':
            return {'hookSpecificOutput': {'permissionDecision': 'deny'}}
        if event == 'PostToolUse':          # claude_hook_answer: additionalContext, no block
            return {'hookSpecificOutput': {'additionalContext': 'x'}}
        return {'decision': 'block'}
    if isinstance(payload.get('decision'), dict):
        return {'decision': 'block'}
    if 'shown' in payload:
        return {'hookSpecificOutput': {'additionalContext': 'x'}}
    if 'stats' in payload:
        return {'decision': 'block'}
    if payload.get('changed'):
        return {'hookSpecificOutput': {'updatedInput': {}}}
    return {}
