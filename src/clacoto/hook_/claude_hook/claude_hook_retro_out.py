"""PreToolUse OUT hook: append the one retro contract to a configured subagent channel.

Search: retro OUT hook, append retro instruction, updatedInput contract, configured subagent channel.
Documentation: claude_hook_gate_retro_out

When the main agent sends a task over a channel from `retro.channels`, the contract instruction
is appended to the tool input: for a prompt-carrying tool it joins the channel's `out_field`
(default `prompt`); for a shell command it rides the command's environment as
`CLACOTO_RETRO_OUT`, which the receiving program appends to the prompt. Nothing is hard-coded
here — which tool, command pattern and field is watched comes from settings.
"""
import copy
import shlex

HOOK = {'event': 'PreToolUse', 'matcher': '', 'kind': 'gate', 'budget_ms': 100,
        'valve': 'CLAUDE_GATE_RETRO_OUT_PASS'}


def claude_hook_gate_retro_out(event: dict) -> dict:
    """Append the retro instruction to a configured channel call's input; `updatedInput` or `{}`.

    Search: retro OUT hook entry, append retro contract to a configured subagent task.
    """
    from clacoto.clacoto.clacoto_retro import (CLACOTO_RETRO_ASK, _clacoto_retro_channels_get)
    from clacoto_tools.config_.config_retro import CONFIG_RETRO_OUT_ENV, config_retro_channel_match
    event = event or {}
    tool = str(event.get('tool_name') or '')
    original = event.get('tool_input')
    if not tool or not isinstance(original, dict):
        return {}
    try:
        channels = _clacoto_retro_channels_get()
    except Exception:  # noqa: BLE001 — a hook that cannot read settings leaves the call as it was
        return {}
    command = original.get('command') if isinstance(original.get('command'), str) else ''
    marked = bool(command) and f'{CONFIG_RETRO_OUT_ENV}=' in command
    changed = False
    updated = copy.deepcopy(original)
    for channel in channels:
        if command:
            from clacoto.tool_.tool_stats_time import tool_stats_time_cls_head
            subject = tool_stats_time_cls_head({'command': command})
        else:
            subject = str(original.get(channel.get('out_field') or 'prompt') or '')
        if not config_retro_channel_match(channel, 'out', tool, subject):
            continue
        if command:
            if marked:
                continue
            # `export` is deliberate: an assignment before `cd … && task` would apply only to
            # the shell builtin, and the receiving command would never see the marker.
            updated['command'] = (f'export {CONFIG_RETRO_OUT_ENV}={shlex.quote(CLACOTO_RETRO_ASK)}; '
                                  f'{command}')
            marked = True
        else:
            field = str(channel.get('out_field') or 'prompt')
            if field not in original:
                continue                  # no task field on this call — an IN-only channel
            current = updated.get(field)
            current = current if isinstance(current, str) else ''
            if CLACOTO_RETRO_ASK in current:
                continue
            joined = current.rstrip()
            updated[field] = (joined + '\n\n' + CLACOTO_RETRO_ASK) if joined else CLACOTO_RETRO_ASK
        changed = True
    if not changed:
        return {}
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    from clacoto.widget_.widget_terminal import widget_terminal
    staged = {'changed': True, 'tool': tool}
    clacoto_hook_widgets_stage(__name__, staged, claude_hook_gate_retro_out_widget(staged).state)
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'updatedInput': updated},
            'systemMessage': widget_terminal(claude_hook_gate_retro_out_widget(staged))}


def claude_hook_gate_retro_out_widget(payload) -> 'Widget':
    """The appended contract as the three-line message: `RETRO [APPENDED] "<tool>"`.

    Search: retro out widget, three-line message, appended contract look

    The widget modules are imported here, not at the top, so an unchanged
    call imports no more than before.
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer_failure_widget
    from clacoto.widget_.widget import Widget
    from clacoto.widget_.widget_message import widget_message

    payload = payload or {}
    if payload.get('func'):
        return claude_hook_gate_answer_failure_widget(payload)
    if not payload.get('changed'):
        return Widget(state='silent', parts=())
    return widget_message('RETRO', 'APPENDED', 'good', str(payload.get('tool') or 'a channel'),
                          'the retro contract is appended to the subagent task', state='appended')


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    import os                                                      # noqa: E402 — stdlib, and only for the shim
    if __package__ in (None, ''):         # started by its path: lay the floors of the checkout
        layer_root = str(Path(__file__).resolve().parents[5])
        sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
        sys.path.insert(0, layer_root + '/src')    # the core package floor
        sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
        os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_gate_retro_out, HOOK))
