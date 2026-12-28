"""The catalogue of the 35 Claude Code hook events, their outcomes, and their badges.

Search: hook event catalogue, hook_event_outcome, hook_event_badge, hook events outcomes.
Documentation: widget

The event names and the outcome ids are the reference's own words
(the reference hook lifecycle table): an outcome is one answer a
hook can give at that event, in the order the owner set. `when` is one short
own-words line, at most 60 characters. `hook_event_outcome` reads an answer —
flat or under `hookSpecificOutput`, with an exit code when the dispatcher
knows it — and gives the first outcome of the event's list that the answer
holds; nothing of them gives `no answer`. `hook_event_badge` gives the start badge
of an outcome (word and colour name), overridden by `hooks.badges`. The two
hooks with badges of their own, `recipe_show` and `loop`, keep them through
`hook_event_own_badge`; their ids live in `hooks.badges` the same way and
switch off through `hooks.outcomes_off` the same way.
"""
import re
from dataclasses import dataclass

from clacoto.hook_.hook_event_guide import hook_event_guide
from clacoto.widget_.widget import WIDGET_BADGE_COLOURS


@dataclass(frozen=True)
class HookEvent:
    """One hook event of the reference: its name, when it fires, its outcomes.

    Search: hook event record, catalogue event, event outcomes list.

    `outcomes` is a tuple of outcome ids in the fixed order; the outcome of
    an answer is the first id of the list that the answer holds.
    """
    name: str
    when: str
    outcomes: tuple


HOOK_EVENTS = (
    HookEvent('SessionStart', 'When a session begins or resumes',
              ('additionalContext', 'no answer')),
    HookEvent('Setup', 'When starting with init-only or maintenance flags',
              ('no answer',)),
    HookEvent('UserPromptSubmit', 'When a prompt is submitted before processing',
              ('decision: block', 'additionalContext', 'no answer')),
    HookEvent('UserPromptExpansion', 'When a typed command expands into a prompt',
              ('decision: block', 'additionalContext', 'no answer')),
    HookEvent('PreSkillShellCommand', 'Before an injected shell command in a skill runs',
              ('permissionDecision: deny', 'no answer')),
    HookEvent('PreToolUse', 'Before a tool call executes',
              ('permissionDecision: deny', 'permissionDecision: ask',
               'permissionDecision: allow', 'permissionDecision: defer',
               'updatedInput', 'additionalContext', 'no answer')),
    HookEvent('PermissionRequest', 'When a tool call needs a permission decision',
              ('behavior: deny', 'behavior: allow', 'updatedInput', 'no answer')),
    HookEvent('PermissionDenied', 'When auto mode denies a tool call',
              ('retry: true', 'no answer')),
    HookEvent('PostToolUse', 'After a tool call succeeds',
              ('decision: block', 'updatedToolOutput', 'additionalContext', 'no answer')),
    HookEvent('PostToolUseFailure', 'After a tool call fails',
              ('decision: block', 'additionalContext', 'no answer')),
    HookEvent('PostToolBatch', 'After a batch of parallel tool calls resolves',
              ('decision: block', 'additionalContext', 'no answer')),
    HookEvent('Notification', 'When Claude Code sends a notification',
              ('no answer',)),
    HookEvent('MessageDisplay', 'While assistant message text is displayed',
              ('displayContent', 'no answer')),
    HookEvent('SubagentStart', 'When a subagent is spawned',
              ('additionalContext', 'no answer')),
    HookEvent('SubagentStop', 'When a subagent finishes',
              ('decision: block', 'additionalContext', 'no answer')),
    HookEvent('TaskCreated', 'When a task is being created',
              ('decision: block', 'no answer')),
    HookEvent('TaskCompleted', 'When a task is being marked completed',
              ('decision: block', 'no answer')),
    HookEvent('Stop', 'When Claude finishes responding',
              ('decision: block', 'additionalContext', 'no answer')),
    HookEvent('StopFailure', 'When a turn ends due to an API error',
              ('no answer',)),
    HookEvent('Interrupt', 'When an interrupt ends the conversation turn',
              ('no answer',)),
    HookEvent('TeammateIdle', 'When a teammate is about to go idle',
              ('decision: block', 'no answer')),
    HookEvent('InstructionsLoaded', 'When an instruction file is loaded into context',
              ('no answer',)),
    HookEvent('ConfigChange', 'When a configuration file changes',
              ('decision: block', 'no answer')),
    HookEvent('CwdChanged', 'When the working directory changes',
              ('no answer',)),
    HookEvent('DirectoryAdded', 'When a working directory is added mid-session',
              ('no answer',)),
    HookEvent('FileChanged', 'When a watched file changes on disk',
              ('no answer',)),
    HookEvent('WorktreeCreate', 'When a worktree is being created',
              ('worktreePath', 'hook failed')),
    HookEvent('WorktreeRemove', 'When a hook-created worktree is removed',
              ('hook failed', 'no answer')),
    HookEvent('PreCompact', 'Before context compaction runs',
              ('decision: block', 'no answer')),
    HookEvent('PostCompact', 'After context compaction completes',
              ('no answer',)),
    HookEvent('PreModelSwitch', 'Before a requested model switch applies',
              ('permissionDecision: deny', 'permissionDecision: ask',
               'permissionDecision: allow', 'no answer')),
    HookEvent('PostModelSwitch', 'After the session model changes',
              ('additionalContext', 'no answer')),
    HookEvent('Elicitation', 'When an MCP server requests user input',
              ('action: decline', 'action: cancel', 'action: accept', 'no answer')),
    HookEvent('ElicitationResult', 'After a user responds to an MCP elicitation',
              ('action: decline', 'action: cancel', 'action: accept', 'no answer')),
    HookEvent('SessionEnd', 'When a session terminates',
              ('no answer',)),
)

# The same catalogue under its other name, for readers that ask for the catalogue.
HOOK_EVENT_CATALOGUE = HOOK_EVENTS
HOOK_EVENT_NAMES = tuple(one.name for one in HOOK_EVENTS)

# The closed list of badge colour names; `widget_terminal` owns their numbers.
HOOK_BADGE_COLOUR_NAMES = WIDGET_BADGE_COLOURS

# The badges of the two hooks that keep badges of their own, by event and badge
# id: (word, colour name). The record declaration (`badges=`) mirrors this.
HOOK_OWN_BADGE_DEFAULTS = {
    'PostToolUse': {
        'confident': ('FOUND', 'green'),
        'weak': ('NOT SURE', 'yellow'),
        'none': ('NOT FOUND', 'pink'),
    },
    'Stop': {
        'create': ('CREATE', 'yellow'),
        'improve': ('IMPROVE', 'yellow'),
        'question': ('QUESTION', 'yellow'),
    },
}

_BADGE_WORD_RE = re.compile(r'^[A-Z0-9 ]{1,16}$')
_BLOCKING_EXIT_EVENTS = frozenset((
    'PreToolUse', 'UserPromptSubmit', 'UserPromptExpansion', 'PreSkillShellCommand',
    'Stop', 'SubagentStop', 'TeammateIdle', 'TaskCreated', 'TaskCompleted',
    'ConfigChange', 'PostToolBatch', 'PreCompact', 'PreModelSwitch', 'Elicitation',
    'ElicitationResult', 'WorktreeCreate', 'WorktreeRemove'))

def hook_event(name: str) -> HookEvent | None:
    """The catalogue record of one event, or None when the name is unknown.

    Search: hook event by name, catalogue record lookup.
    """
    for one in HOOK_EVENTS:
        if one.name == str(name or ''):
            return one
    return None


def hook_event_outcomes(name: str) -> tuple:
    """The outcome ids of one event in order; () when the event is unknown.

    Search: outcomes of one hook event, outcome list by event.
    """
    record = hook_event(name)
    return record.outcomes if record else ()


def hook_event_outcome(event: str, answer) -> str:
    """The outcome of one answer at one event: the first of its list that the answer holds.

    Search: hook answer outcome, first outcome of the event list, exit code 2 outcome.

    Reads flat fields and the `hookSpecificOutput` ones the same; an exit code
    is read from `exit_code` / `exitCode` when the caller knows it. Equal
    spellings are one outcome: exit code 2 where it blocks and a top-level
    `decision: block` on `PreToolUse` or `PreModelSwitch` count as
    `permissionDecision: deny`, and on `Elicitation`/`ElicitationResult` as
    `action: decline`. Nothing of the list gives `no answer` — except
    `WorktreeCreate`, whose missing path is `hook failed`. An unknown event
    reads the answer the same way and never errors.
    """
    if not isinstance(answer, dict):
        answer = {}
    event = str(event or '')
    record = hook_event(event)
    if record is None:
        return _hook_event_outcome_generic(answer)
    outcome = _hook_event_outcome_for(record, answer)
    return outcome or _hook_event_fallback(record, answer)


def hook_event_badge(event: str, outcome: str) -> dict:
    """The badge in force for one outcome: `{'word': ..., 'colour': ...}`.

    Search: hook badge by outcome, start badge, hooks.badges override.

    The start set is by outcome, with one exception: `decision: block` on
    `PostToolUse` and `PostToolUseFailure` stops nothing, so it tells the
    agent. `hooks.badges` overrides word and colour per event and outcome; a
    broken entry is ignored and the start badge shows. An unknown outcome
    shows the `no answer` badge.
    """
    word, colour = _hook_event_start_badge(str(event or ''), str(outcome or ''))
    override = _hook_event_badges_setting().get(str(event or ''), {})
    if isinstance(override, dict):
        entry = override.get(str(outcome or ''))
        if isinstance(entry, dict):
            if 'word' in entry and not _hook_event_badge_word_ok(entry.get('word')):
                start = _hook_event_start_badge(str(event or ''), str(outcome or ''))
                return {'word': start[0], 'colour': start[1]}
            if 'colour' in entry and entry.get('colour') not in HOOK_BADGE_COLOUR_NAMES:
                start = _hook_event_start_badge(str(event or ''), str(outcome or ''))
                return {'word': start[0], 'colour': start[1]}
            if 'word' in entry:
                word = str(entry['word'])
            if 'colour' in entry:
                colour = str(entry['colour'])
    return {'word': word, 'colour': colour}




def hook_event_own_badge(event: str, badge_id: str) -> tuple:
    """The badge of an own-badge hook: (word, colour), from `hooks.badges` or the start.

    Search: own hook badge, recipe_show badge, loop badge.

    The own badges are declared in the hook record (`badges=`) and mirrored
    in `HOOK_OWN_BADGE_DEFAULTS`; `hooks.badges` rewords them under the
    badge id (for example `{"PostToolUse": {"confident": {...}}}`).
    Unknown event or id gives ('', '').
    """
    default = HOOK_OWN_BADGE_DEFAULTS.get(str(event or ''), {}).get(str(badge_id or ''))
    if not default:
        return '', ''
    word, colour = default
    entry = _hook_event_badges_setting().get(str(event or ''), {})
    if isinstance(entry, dict):
        one = entry.get(str(badge_id or ''))
        if isinstance(one, dict):
            if 'word' in one and _hook_event_badge_word_ok(one.get('word')):
                word = str(one['word'])
            if one.get('colour') in HOOK_BADGE_COLOUR_NAMES:
                colour = str(one['colour'])
    return word, colour


def hook_event_own_badge_is_off(hook: str, event: str, badge_id: str) -> bool:
    """Whether one own badge is switched off in `hooks.outcomes_off`.

    Search: own badge switched off, outcomes_off own badge.
    """
    return (str(hook or ''), str(event or ''), str(badge_id or '')) in hook_event_outcomes_off()


def hook_event_outcomes_off() -> set:
    """The `(hook, event, outcome)` triples of `hooks.outcomes_off`; empty when unreadable.

    Search: outcomes off set, per outcome switch, hooks.outcomes_off reader.

    Read the way `hooks.widgets_on` is read — the same store, one
    `config_setting_get` call. Entries are objects; a malformed entry is
    ignored, never an error.
    """
    try:
        from clacoto_tools.config_.config_setting import config_setting_get
        value = config_setting_get('hooks.outcomes_off')
    except Exception:                                         # noqa: BLE001 — the declared default
        return set()
    if not isinstance(value, (list, tuple)):
        return set()
    out = set()
    for entry in value:
        if not isinstance(entry, dict):
            continue
        hook, event, outcome = entry.get('hook'), entry.get('event'), entry.get('outcome')
        if isinstance(hook, str) and isinstance(event, str) and isinstance(outcome, str) \
                and hook and event and outcome:
            out.add((hook, event, outcome))
    return out


def hook_event_outcome_is_off(hook: str, event: str, outcome: str) -> bool:
    """Whether one hook's outcome prints nothing in `hooks.outcomes_off`.

    Search: outcome prints nothing, outcomes_off check.
    """
    return (str(hook or ''), str(event or ''), str(outcome or '')) in hook_event_outcomes_off()


def hook_event_badges_error(value, all_values=None) -> str:
    """Why a `hooks.badges` value is refused, or '' when every entry is well formed.

    Search: validate hooks.badges, badge word validation, hooks.badges schema.
    """
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value)
        except ValueError:
            return 'hooks.badges must be a JSON object'
    if not isinstance(value, dict):
        return 'hooks.badges must be a JSON object of event to outcome to badge'
    for event, per_event in value.items():
        if not isinstance(event, str) or hook_event(event) is None:
            return f'{event!r}: unknown hook event, expected one of the catalogue events'
        if not isinstance(per_event, dict):
            return f'{event}: an object of outcome to badge expected'
        allowed = set(hook_event(event).outcomes) | set(HOOK_OWN_BADGE_DEFAULTS.get(event, {}))
        for outcome, entry in per_event.items():
            where = f'{event}/{outcome}'
            if outcome not in allowed:
                return f'{where}: unknown outcome of {event}'
            if not isinstance(entry, dict) or not entry:
                return f'{where}: a badge object with word and/or colour expected'
            for key in entry:
                if key not in ('word', 'colour'):
                    return f'{where}: unknown badge key {key!r}, expected word or colour'
            if 'word' in entry and not _hook_event_badge_word_ok(entry.get('word')):
                return (f'{where}: word must be 1-16 capital letters, digits or '
                        f'spaces, got {entry.get("word")!r}')
            if 'colour' in entry and entry.get('colour') not in HOOK_BADGE_COLOUR_NAMES:
                return (f'{where}: colour must be one of '
                        f'{", ".join(HOOK_BADGE_COLOUR_NAMES)}, got {entry.get("colour")!r}')
    return ''


def hook_event_outcomes_off_error(value, all_values=None) -> str:
    """Why a `hooks.outcomes_off` value is refused, or '' when every entry is well formed.

    Search: validate hooks.outcomes_off, outcomes_off schema.
    """
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value)
        except ValueError:
            return 'hooks.outcomes_off must be a JSON array'
    if not isinstance(value, list):
        return 'hooks.outcomes_off must be a JSON array of hook/event/outcome objects'
    for index, entry in enumerate(value):
        where = f'entry {index + 1}'
        if not isinstance(entry, dict):
            return f'{where}: an object with hook, event and outcome expected'
        for key in entry:
            if key not in ('hook', 'event', 'outcome'):
                return f'{where}: unknown key {key!r}, expected hook, event or outcome'
        hook, event, outcome = entry.get('hook'), entry.get('event'), entry.get('outcome')
        if not isinstance(hook, str) or not hook or '/' not in hook:
            return f'{where}: hook must be written as package/name, got {hook!r}'
        if not isinstance(event, str) or hook_event(event) is None:
            return f'{where}: unknown hook event {event!r}'
        allowed = set(hook_event(event).outcomes) | set(HOOK_OWN_BADGE_DEFAULTS.get(event, {}))
        if outcome not in allowed:
            return f'{where}: unknown outcome {outcome!r} of {event}'
    return ''


def clacoto_hook_events() -> dict:
    """Every event with its `when`, outcomes and badges in force, hooks, and own badges.

    Search: hook events API, clacoto_hook_events, events outcomes badges page.

    Returns:
        dict: `events` — one row per catalogue event with `name`, `when`,
            `outcomes` (one row per outcome: `id`, `badge` in force, `own`
            when the person changed it) and `hooks` (the registered hooks
            answering the event); `hooks` — one row per registered hook with
            the outcomes seen in its approved looks, by event; `own` — the
            own badges of `recipe_show` and `loop`, with the badge in force
            and `own` when the person changed it.
    """
    try:
        from clacoto.hook_.hook_record import hook_record_discover
    except ImportError:
        records = []
    else:
        try:
            records = (hook_record_discover() or {}).get('records') or []
        except Exception:                                     # noqa: BLE001 — the page stays useful
            records = []
    rows = []
    for record in records:
        rows.append({
            'package': str(_hook_event_record_value(record, 'package') or '')
            .split('.')[0].replace('_', '-'),
            'name': str(_hook_event_record_value(record, 'name') or ''),
            'events': tuple(_hook_event_record_value(record, 'events') or ()),
            'kind': str(_hook_event_record_value(record, 'kind') or ''),
            'badges': tuple(_hook_event_record_value(record, 'badges') or ()),
            'outcomes': tuple(_hook_event_record_value(record, 'outcomes') or ()),
            'widget_on': bool(_hook_event_record_value(record, 'widget_on')),
            'does': str(_hook_event_record_value(record, 'does') or ''),
        })
    rows = [row for row in rows if row['package'] and row['name']]
    badges_setting = _hook_event_badges_setting()
    events = []
    for one in HOOK_EVENTS:
        outcome_rows = []
        for outcome in one.outcomes:
            override = badges_setting.get(one.name, {})
            outcome_rows.append({
                'id': outcome,
                'badge': hook_event_badge(one.name, outcome),
                'own': isinstance(override, dict) and outcome in override,
            })
        events.append({
            'name': one.name,
            'when': one.when,
            'guide': hook_event_guide(one.name),
            'outcomes': outcome_rows,
            'hooks': [{'package': row['package'], 'name': row['name']}
                      for row in rows if one.name in row['events']],
        })
    own = []
    for row in rows:
        for event in row['events']:
            for badge in row['badges']:
                if not (isinstance(badge, (list, tuple)) and len(badge) == 3):
                    continue
                badge_id = str(badge[0])
                word, colour = hook_event_own_badge(event, badge_id)
                override = badges_setting.get(event, {})
                own.append({
                    'package': row['package'], 'name': row['name'], 'event': event,
                    'id': badge_id,
                    'badge': {'word': word, 'colour': colour},
                    'own': isinstance(override, dict) and badge_id in override,
                })
    hooks = _hook_event_hooks_with_badges(rows)
    return {'events': events, 'hooks': hooks,
            'samples': _hook_event_samples(rows, hooks), 'own': own}


def _hook_event_hooks_with_badges(rows: list) -> list:
    """The seen-outcomes rows, each with the badge in force per event and outcome.

    `badges` follows the order of the hook's events and their declared
    outcomes; `on` is false when `hooks.outcomes_off` holds the outcome.
    `no answer` is a badge of a `record` only: other kinds print nothing then.
    Hooks with own badges (`badges=` on the record) give their badge ids
    with `own_badge` true instead of the catalogue outcomes.
    """
    out = []
    for row in rows:
        seen = {}
        badges = []
        full_name = row['package'] + '/' + row['name']
        for event in row['events']:
            if row.get('badges'):
                outcomes = []
                for badge in row['badges']:
                    if not (isinstance(badge, (list, tuple)) and len(badge) == 3):
                        continue
                    badge_id = str(badge[0])
                    outcomes.append(badge_id)
                    word, colour = hook_event_own_badge(event, badge_id)
                    badges.append({
                        'event': event, 'outcome': badge_id,
                        'word': word, 'colour': colour,
                        'on': not hook_event_own_badge_is_off(full_name, event, badge_id),
                        'own_badge': True})
                seen[event] = outcomes
                continue
            declared = [outcome for outcome in row.get('outcomes') or ()
                        if outcome in hook_event_outcomes(event)]
            if not declared:
                fallback = _hook_event_kind_fallback(event, row.get('kind', ''))
                declared = [fallback] if fallback else []
            seen[event] = declared
            for outcome in declared:
                if outcome == 'no answer' and row.get('kind') != 'record':
                    continue                        # a gate that lets through and a silent show print nothing
                in_force = hook_event_badge(event, outcome)
                badges.append({
                    'event': event, 'outcome': outcome,
                    'word': in_force['word'], 'colour': in_force['colour'],
                    'on': not hook_event_outcome_is_off(full_name, event, outcome),
                    'own_badge': False})
        out.append({'package': row['package'], 'name': row['name'],
                    'events': seen, 'badges': badges})
    return out


def _hook_event_samples(rows: list, hooks: list) -> list:
    """One drawn sample per (outcome, badge in force), default-widget hooks only.

    The text is the common widget with the example line of the hook's kind,
    drawn for a representative answer of the outcome. The same outcome with
    another badge on another event is a row of its own; rows follow the
    catalogue order of events and outcomes.
    """
    try:
        from clacoto.clacoto.clacoto_hook_widgets import (  # noqa: PLC0415
            _CLACOTO_HOOK_WIDGETS_COMMON_EXAMPLES, clacoto_hook_widgets_looks)
        own_looks = {(str(look.get('package')), str(look.get('name')))
                     for look in (clacoto_hook_widgets_looks() or [])
                     if isinstance(look, dict) and look.get('state') != 'common'}
    except Exception:                                         # noqa: BLE001 — no looks, every hook is default
        _CLACOTO_HOOK_WIDGETS_COMMON_EXAMPLES = {}
        own_looks = set()
    by_key = {}
    order = []
    for row in rows:
        if (row['package'], row['name']) in own_looks:
            continue
        hook_row = next((one for one in hooks
                         if one['package'] == row['package'] and one['name'] == row['name']), None)
        if not hook_row:
            continue
        for event in row['events']:
            for outcome in hook_row.get('events', {}).get(event, []):
                badge = next((one for one in hook_row.get('badges', [])
                              if one['event'] == event and one['outcome'] == outcome), None)
                if not badge or not badge.get('on'):
                    continue
                key = (outcome, badge['word'], badge['colour'])
                if key not in by_key:
                    by_key[key] = {'outcome': outcome, 'word': badge['word'],
                                   'colour': badge['colour'], 'events': [], 'hooks': [],
                                   '_first': (row, event, outcome)}
                    order.append(key)
                entry = by_key[key]
                if event not in entry['events']:
                    entry['events'].append(event)
                if {'package': row['package'], 'name': row['name']} not in entry['hooks']:
                    entry['hooks'].append({'package': row['package'], 'name': row['name']})
    from clacoto.hook_.hook_widget import hook_widget_common  # noqa: PLC0415
    from clacoto.widget_.widget_terminal import widget_terminal  # noqa: PLC0415
    out = []
    for key in order:
        entry = by_key[key]
        row, event, outcome = entry.pop('_first')
        answer = _hook_event_sample_answer(event, outcome)
        example = _CLACOTO_HOOK_WIDGETS_COMMON_EXAMPLES.get(row.get('kind', ''), 'example')
        entry['text'] = widget_terminal(hook_widget_common(
            row['name'], row.get('kind', ''), row.get('does', ''), example,
            event=event, answer=answer), color=True)
        out.append(entry)
    return out


def _hook_event_sample_answer(event: str, outcome: str) -> dict:
    """A representative answer that `hook_event_outcome` reads as the outcome."""
    if outcome.startswith('permissionDecision: '):
        return {'hookSpecificOutput': {'permissionDecision': outcome.split(': ', 1)[1]}}
    if outcome.startswith('behavior: '):
        return {'hookSpecificOutput': {'decision': {'behavior': outcome.split(': ', 1)[1]}}}
    if outcome.startswith('action: '):
        return {'hookSpecificOutput': {'action': outcome.split(': ', 1)[1]}}
    if outcome == 'decision: block':
        return {'decision': 'block'}
    if outcome in ('updatedInput', 'updatedToolOutput', 'additionalContext',
                   'displayContent', 'worktreePath'):
        return {'hookSpecificOutput': {outcome: 'x'}}
    if outcome == 'retry: true':
        return {'hookSpecificOutput': {'retry': True}}
    if outcome == 'hook failed':
        return {'exit_code': 1}
    return {}


def _hook_event_outcome_for(record: HookEvent, answer: dict) -> str:
    """The first outcome of the record's list the answer holds, or ''."""
    event, outcomes = record.name, record.outcomes
    if 'permissionDecision: deny' in outcomes \
            and _hook_event_permission_decision(answer) == 'deny':
        return 'permissionDecision: deny'
    if 'permissionDecision: deny' in outcomes \
            and event in ('PreToolUse', 'PreModelSwitch', 'PreSkillShellCommand') \
            and _hook_event_decision_block(answer, event):
        return 'permissionDecision: deny'
    if 'action: decline' in outcomes and event in ('Elicitation', 'ElicitationResult') \
            and _hook_event_decision_block(answer, event):
        return 'action: decline'
    if 'decision: block' in outcomes and _hook_event_decision_block(answer, event):
        return 'decision: block'
    if 'behavior: deny' in outcomes and _hook_event_behavior(answer) == 'deny':
        return 'behavior: deny'
    if 'action: decline' in outcomes and _hook_event_action(answer) == 'decline':
        return 'action: decline'
    if 'permissionDecision: ask' in outcomes \
            and _hook_event_permission_decision(answer) == 'ask':
        return 'permissionDecision: ask'
    if 'behavior: allow' in outcomes and _hook_event_behavior(answer) == 'allow':
        return 'behavior: allow'
    if 'permissionDecision: allow' in outcomes \
            and _hook_event_permission_decision(answer) == 'allow':
        return 'permissionDecision: allow'
    if 'action: accept' in outcomes and _hook_event_action(answer) == 'accept':
        return 'action: accept'
    if 'permissionDecision: defer' in outcomes \
            and _hook_event_permission_decision(answer) == 'defer':
        return 'permissionDecision: defer'
    if 'action: cancel' in outcomes and _hook_event_action(answer) == 'cancel':
        return 'action: cancel'
    if 'updatedInput' in outcomes and _hook_event_has(answer, 'updatedInput'):
        return 'updatedInput'
    if 'updatedToolOutput' in outcomes and _hook_event_has(answer, 'updatedToolOutput'):
        return 'updatedToolOutput'
    if 'displayContent' in outcomes and _hook_event_has(answer, 'displayContent'):
        return 'displayContent'
    if 'worktreePath' in outcomes and _hook_event_has(answer, 'worktreePath'):
        return 'worktreePath'
    if 'additionalContext' in outcomes and _hook_event_has(answer, 'additionalContext'):
        return 'additionalContext'
    if 'retry: true' in outcomes and _hook_event_retry(answer):
        return 'retry: true'
    if 'hook failed' in outcomes and _hook_event_failed(answer):
        return 'hook failed'
    # PreSkillShellCommand: ask, defer and updatedInput block the command the
    # same way as deny, so they are the deny outcome.
    if event == 'PreSkillShellCommand' and (
            _hook_event_permission_decision(answer) in ('ask', 'defer')
            or _hook_event_has(answer, 'updatedInput')):
        return 'permissionDecision: deny'
    return ''


def _hook_event_fallback(record: HookEvent, answer: dict) -> str:
    """The outcome when no signal of the list is held: `no answer`, or `hook failed`."""
    if record.name == 'WorktreeCreate':
        return 'hook failed'
    return 'no answer' if 'no answer' in record.outcomes else record.outcomes[-1]


def _hook_event_outcome_generic(answer: dict) -> str:
    """An unknown event reads the answer the same way; `no answer` when it holds nothing."""
    if _hook_event_permission_decision(answer) == 'deny':
        return 'permissionDecision: deny'
    if answer.get('decision') == 'block':
        return 'decision: block'
    if _hook_event_behavior(answer) == 'deny':
        return 'behavior: deny'
    if _hook_event_action(answer) == 'decline':
        return 'action: decline'
    if _hook_event_permission_decision(answer) == 'ask':
        return 'permissionDecision: ask'
    if _hook_event_behavior(answer) == 'allow':
        return 'behavior: allow'
    if _hook_event_permission_decision(answer) == 'allow':
        return 'permissionDecision: allow'
    if _hook_event_action(answer) == 'accept':
        return 'action: accept'
    if _hook_event_permission_decision(answer) == 'defer':
        return 'permissionDecision: defer'
    if _hook_event_action(answer) == 'cancel':
        return 'action: cancel'
    if _hook_event_has(answer, 'updatedInput'):
        return 'updatedInput'
    if _hook_event_has(answer, 'updatedToolOutput'):
        return 'updatedToolOutput'
    if _hook_event_has(answer, 'displayContent'):
        return 'displayContent'
    if _hook_event_has(answer, 'worktreePath'):
        return 'worktreePath'
    if _hook_event_has(answer, 'additionalContext'):
        return 'additionalContext'
    if _hook_event_retry(answer):
        return 'retry: true'
    if _hook_event_failed(answer):
        return 'hook failed'
    return 'no answer'


def _hook_event_specific(answer: dict) -> dict:
    """The `hookSpecificOutput` dict of an answer, {} when it is not one."""
    specific = answer.get('hookSpecificOutput')
    return specific if isinstance(specific, dict) else {}


def _hook_event_has(answer: dict, field: str) -> bool:
    """Whether a non-empty value of `field` is held flat or nested."""
    value = answer.get(field)
    if value in (None, '', {}, []):
        value = _hook_event_specific(answer).get(field)
    return bool(value) or value is True


def _hook_event_exit_code(answer: dict):
    """The exit code the caller knows, from `exit_code` / `exitCode`, else None."""
    for key in ('exit_code', 'exitCode'):
        if key in answer:
            try:
                return int(answer[key])
            except (TypeError, ValueError):
                return None
    return None


def _hook_event_permission_decision(answer: dict) -> str:
    """The `permissionDecision` value, flat or nested; '' when absent."""
    value = answer.get('permissionDecision')
    if value in (None, ''):
        value = _hook_event_specific(answer).get('permissionDecision')
    return str(value or '')


def _hook_event_behavior(answer: dict) -> str:
    """The `decision.behavior` value, nested or flat; '' when absent."""
    specific = _hook_event_specific(answer)
    decision = specific.get('decision')
    if isinstance(decision, dict) and decision.get('behavior'):
        return str(decision['behavior'])
    value = answer.get('behavior')
    if value in (None, ''):
        value = specific.get('behavior')
    if value in (None, ''):
        flat = answer.get('decision')
        if isinstance(flat, dict) and flat.get('behavior'):
            value = flat['behavior']
    return str(value or '')


def _hook_event_action(answer: dict) -> str:
    """The `action` value, flat or nested; '' when absent."""
    value = answer.get('action')
    if value in (None, ''):
        value = _hook_event_specific(answer).get('action')
    return str(value or '')


def _hook_event_retry(answer: dict) -> bool:
    """Whether `retry` is true, flat or nested."""
    if answer.get('retry') is True:
        return True
    return _hook_event_specific(answer).get('retry') is True


def _hook_event_decision_block(answer: dict, event: str) -> bool:
    """Whether the answer blocks: exit code 2 where it blocks, or `decision: block`.

    A top-level `decision: block` on `PreToolUse`/`PreModelSwitch` is the
    `permissionDecision: deny` spelling and is read by the caller; on
    `Elicitation`/`ElicitationResult` it is the `action: decline` spelling.
    """
    if answer.get('decision') == 'block' or _hook_event_specific(answer).get('decision') == 'block':
        return True
    code = _hook_event_exit_code(answer)
    if code is None or code != 2:
        return False
    if event in ('PostToolUse', 'PostToolUseFailure'):
        return True
    return event in _BLOCKING_EXIT_EVENTS


def _hook_event_failed(answer: dict) -> bool:
    """Whether a worktree hook failed: a non-zero exit code, or an explicit `failed`."""
    if answer.get('failed') is True:
        return True
    code = _hook_event_exit_code(answer)
    return code is not None and code != 0


# The start badge of an outcome: its own word, so that the table of the page and the
# terminal say the same. Two families share a word: what changes something, what only tells.
_START_BADGES = {
    'permissionDecision: deny': ('DENY', 'pink'),
    'permissionDecision: ask': ('ASK', 'violet'),
    'permissionDecision: allow': ('ALLOW', 'green'),
    'permissionDecision: defer': ('DEFER', 'gray'),
    'behavior: deny': ('DENY', 'pink'),
    'behavior: allow': ('ALLOW', 'green'),
    'decision: block': ('BLOCK', 'pink'),
    'action: accept': ('ACCEPT', 'green'),
    'action: decline': ('DECLINE', 'pink'),
    'action: cancel': ('CANCEL', 'gray'),
    'hook failed': ('HOOK FAILED', 'pink'),
    'retry: true': ('RETRY', 'yellow'),
    'updatedInput': ('CHANGED', 'blue'),
    'updatedToolOutput': ('CHANGED', 'blue'),
    'displayContent': ('CHANGED', 'blue'),
    'worktreePath': ('CHANGED', 'blue'),
    'additionalContext': ('TOLD AGENT', 'yellow'),
}


def _hook_event_start_badge(event: str, outcome: str) -> tuple:
    """The start (word, colour) of an outcome; the `no answer` badge when unknown."""
    if outcome == 'decision: block' and event in ('PostToolUse', 'PostToolUseFailure'):
        # after the tool ran a block stops nothing, the agent is told: the colour says so
        return 'BLOCK', 'yellow'
    return _START_BADGES.get(outcome, ('NO ANSWER', 'green'))


def _hook_event_badges_setting() -> dict:
    """The `hooks.badges` dict as stored; {} when unreadable or not a dict."""
    try:
        from clacoto_tools.config_.config_setting import config_setting_get
        value = config_setting_get('hooks.badges')
    except Exception:                                         # noqa: BLE001 — the declared default
        return {}
    return value if isinstance(value, dict) else {}


def _hook_event_badge_word_ok(word) -> bool:
    """A badge word: 1–16 characters, capital letters, digits or spaces."""
    return isinstance(word, str) and bool(_BADGE_WORD_RE.match(word)) and bool(word.strip())


def _hook_event_hooks_seen(rows: list) -> list:
    """One row per registered hook: its declared outcomes, by event.

    A record that declares `outcomes` gives them as written; a record without
    one falls back to its kind: `gate` — the first stopping outcome, `show` —
    `additionalContext` when the event has it, else its first, `record` —
    `no answer`.
    """
    out = []
    for row in rows:
        seen = {}
        for event in row['events']:
            declared = [outcome for outcome in row.get('outcomes') or ()
                        if outcome in hook_event_outcomes(event)]
            if declared:
                seen[event] = declared
            else:
                fallback = _hook_event_kind_fallback(event, row.get('kind', ''))
                seen[event] = [fallback] if fallback else []
        out.append({'package': row['package'], 'name': row['name'], 'events': seen})
    return out


def _hook_event_kind_fallback(event: str, kind: str) -> str:
    """The one outcome a record without a declaration stands for, by its kind."""
    outcomes = hook_event_outcomes(event)
    if not outcomes:
        return ''
    if kind == 'gate':
        return _hook_event_stopped_like(event)
    if kind == 'show':
        return 'additionalContext' if 'additionalContext' in outcomes else outcomes[0]
    return 'no answer' if 'no answer' in outcomes else outcomes[-1]


def _hook_event_stopped_like(event: str) -> str:
    """The first outcome of the event that stops something, by its pink start badge, else its first."""
    outcomes = hook_event_outcomes(event)
    for outcome in outcomes:
        if _hook_event_start_badge(event, outcome)[1] == 'pink':
            return outcome
    return outcomes[0] if outcomes else 'no answer'


def _hook_event_record_value(record, key: str):
    """One field of a registry record, whether it is a dict or a HookRecord."""
    return record.get(key, '') if isinstance(record, dict) else getattr(record, key, '')
