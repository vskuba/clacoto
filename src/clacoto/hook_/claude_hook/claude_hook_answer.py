"""The hook answer of one look: the event, the three-line widget, the text for the agent.

Search: hook answer by event, claude_hook_answer, PreToolUse deny, PostToolUse additionalContext, Stop reason.
Documentation: claude_hook_protocol

One function builds the answer of a gate out of the event, the three-line
widget (`widget_message`) and the text for the agent, by what Claude Code
2.1.354 shows to whom:

* `PreToolUse` deny — the person sees `systemMessage` only (the deny reason is
  folded away), the agent sees `permissionDecisionReason`: the full text in the
  reason, the three lines in `systemMessage`.
* `PostToolUse` — the person sees `systemMessage` (and the reason too, with a
  `decision: block`), the agent sees `additionalContext`: no `decision: block`,
  the full text in `additionalContext`, the three lines in `systemMessage`.
* `Stop` — `reason` AND `additionalContext` reach both, so the split is
  impossible: `reason` is the three lines, a blank line, then the details in the
  dim gray, kept as short as the agent needs; `additionalContext` carries the
  full text.

`color=None` follows the NO_COLOR rule: no colours at all, the badge written as
`[BADGE]`. No hook repeats this logic.

The widget modules are imported inside the functions, not at the top, so a gate
run by path without PYTHONPATH imports no more than before.
"""


def claude_hook_answer(event: str, widget: 'Widget', agent_text: str,
                            details: str = '') -> dict:
    """The hook answer out of the event, the three-line widget and the agent text.

    Search: build the hook answer, PreToolUse deny answer, PostToolUse answer, Stop answer reason

    The widget modules are imported here, not at the top, so a gate run by path
    without PYTHONPATH imports no more than before.

    Args:
        event: `PreToolUse`, `PostToolUse` or `Stop` (the last is the default
            shape: a block with the three lines and the details in `reason`).
        widget: the three-line message of the gate (`widget_message`).
        agent_text: the full text for the agent, word for word as before.
        details: the dim-gray details of a `Stop` reason, after a blank line;
            ignored on the other events.

    Returns:
        dict: the answer object of the event's shape (see the module docstring).
    """
    from clacoto.widget_.widget import Gap, Note, Widget
    from clacoto.widget_.widget_terminal import widget_terminal

    if event == 'PreToolUse':
        return {'permissionDecision': 'deny',
                'permissionDecisionReason': agent_text,
                'systemMessage': widget_terminal(widget)}
    if event == 'PostToolUse':
        return {'additionalContext': agent_text,
                'systemMessage': widget_terminal(widget)}
    shown = widget
    if details:
        shown = Widget(state=widget.state,
                       parts=[*widget.parts, Gap(), Note(text=details)])
    return {'decision': 'block',
            'reason': widget_terminal(shown),
            'additionalContext': agent_text}


def claude_hook_answer_failure_widget(verdict) -> 'Widget':
    """The broken-hook message: `HOOK [BROKEN] "short name"` / the check was skipped.

    Search: hook failure message, broken hook widget, check was skipped

    The widget module is imported here, not at the top, so a gate run by path
    without PYTHONPATH imports no more than before.

    Args:
        verdict: the failure payload — `func` (the check's function name) and
            `error` (the `Type: message` line the dispatcher caught).

    Returns:
        Widget: the three-line message, state `failure`. The subject is the
        short hook name (`claude_hook_deploy` → `deploy`).
    """
    from clacoto.widget_.widget_message import widget_message

    verdict = verdict or {}
    short = str(verdict.get('func') or '')
    for prefix in ('claude_hook_policy_', 'claude_hook_'):
        if short.startswith(prefix):
            short = short[len(prefix):]
            break
    error = str(verdict.get('error') or '')
    kind = error.split(':', 1)[0].strip() if error else 'error'
    return widget_message('HOOK', 'BROKEN', 'warn', short,
                          f'the check was skipped: {kind}', state='failure')


# Old names for released add-ons, until the next release: the alias finder answers the
# old `gate.claude_hook_gate_answer` address with this module.
claude_hook_gate_answer = claude_hook_answer
claude_hook_gate_answer_failure_widget = claude_hook_answer_failure_widget
