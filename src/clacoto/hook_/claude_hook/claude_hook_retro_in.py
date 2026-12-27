"""PostToolUse IN hook: parse retro blocks that reach the main agent and store them as signals.

Search: retro IN hook, ingest retro block, content hash dedupe, retro signals to decisions.
Documentation: claude_hook_side_hooks

For every configured channel whose IN pattern matches the call, the tool response is scanned for a
fenced ```retro block. The block is parsed by the one core contract module and stored once by its
content hash as decision SIGNALS — never as trusted memory — attributed to this session's project.
A failure is silent: a hook that cannot read a response never breaks the turn.
"""
HOOK = {'event': 'PostToolUse', 'matcher': '', 'kind': 'show', 'budget_ms': 100}
# The instruction's own example block is not a real retro: a response that echoes the contract
# must not be ingested as placeholder signals. Filled lazily so the module imports without the
# layer being on the path.
_RETRO_EXAMPLE = None


def claude_hook_retro_in(event: dict) -> dict:
    """Ingest the first retro block of a configured channel response; always `{}` (a record).

    Search: retro IN hook entry, ingest a retro block from a configured channel response.
    """
    global _RETRO_EXAMPLE
    event = event or {}
    try:
        from clacoto.clacoto.clacoto_retro import (CLACOTO_RETRO_ASK, _clacoto_retro_channels_get,
                                                   clacoto_retro_parse)
        from clacoto_tools.config_.config_retro import config_retro_channel_match
        from clacoto.tool_.tool_retro_signal import tool_retro_signal_add
        from clacoto.tool_.tool_usage import tool_usage_event_project
        if _RETRO_EXAMPLE is None:
            _RETRO_EXAMPLE = clacoto_retro_parse(CLACOTO_RETRO_ASK)
        tool = str(event.get('tool_name') or '')
        tool_input = event.get('tool_input') if isinstance(event.get('tool_input'), dict) else {}
        command = str(tool_input.get('command') or '')
        path = str(tool_input.get('file_path') or tool_input.get('path') or '')
        if command:
            from clacoto.tool_.tool_stats_time import tool_stats_time_cls_head
            command = tool_stats_time_cls_head({'command': command})
        subject = command or path
        channels = _clacoto_retro_channels_get()
        matched = any(config_retro_channel_match(channel, 'in', tool, subject)
                      for channel in channels)
        if not matched:
            return {}
        texts = _retro_response_texts(event.get('tool_response'))
        if not texts:
            return {}
        session = str(event.get('session_id') or '')
        cwd = str(event.get('cwd') or '')
        project = tool_usage_event_project({'cwd': cwd}) if cwd else ''
        noted = 0
        for text in texts:
            parsed = clacoto_retro_parse(str(text).replace(CLACOTO_RETRO_ASK, ''))
            if not parsed or parsed == _RETRO_EXAMPLE:
                continue
            if tool_retro_signal_add(parsed, session=session, project=project):
                noted += 1
        if noted:
            try:
                from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widget_stage
                clacoto_hook_widget_stage(
                    'clacoto.hook_.claude_hook.claude_hook_retro_in',
                    f'{noted} retro note{"s" if noted != 1 else ""} noted')
            except Exception:
                pass
    except Exception:  # noqa: BLE001 — the answer is safe; the signal is extra
        return {}
    return {}


def _retro_response_texts(value, depth: int = 0) -> list:
    """Every string value of a tool response, depth-capped; the block may hide in a structured result."""
    if depth > 8:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_retro_response_texts(item, depth + 1))
        return out
    if isinstance(value, dict):
        out = []
        for key, item in value.items():
            if str(key) in ('tool_use_id', 'id', 'session_id'):
                continue
            out.extend(_retro_response_texts(item, depth + 1))
        return out
    return []


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    import os                                                      # noqa: E402 — stdlib, and only for the shim
    if __package__ in (None, ''):         # started by its path: lay the floors of the checkout
        layer_root = str(Path(__file__).resolve().parents[4])
        sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
        sys.path.insert(0, layer_root + '/src')    # the core package floor
        sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
        os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_retro_in, HOOK))
