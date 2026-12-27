"""Stop / UserPromptSubmit record hook — the cheap outcome-draft capture after a search.

Search: outcome draft record hook, capture the search outcome on stop, the memory record check.
Documentation: claude_hook_side_hooks

The record half of the search memory (design §7, `docs/guide/search_memory.md`): on Stop (and on a new
user prompt, which closes the open windows) it calls `outcome_draft_refresh` — incremental from a
per-session watermark, heavy transcript parsing only for the finds not yet closed. It writes drafts
to the project's local store and never blocks: the entry always returns ``{}``, the capture is
failure-soft, and `TOOL_USAGE_OFF=1` turns it off. Registered `kind='record'` in the base
dispatcher (`clacoto_hook.CLACOTO_HOOK_CHECKS`); the card's own kind is `show` (a record check is
never blocked, the dispatcher's record lane runs it within `CLACOTO_HOOK_RECORD_CAP_MS`).
"""

HOOK = {'event': 'Stop', 'matcher': '', 'kind': 'show', 'budget_ms': 100}


def claude_hook_outcome_draft(event: dict) -> dict:
    """Refresh the outcome drafts of the closed search windows — always ``{}``, never blocks.

    Search: outcome draft hook entry, the stop record check, capture drafts after a find.

    Reads the event's cwd (the project root) and session id; a UserPromptSubmit closes this
    session's open windows. Everything heavy is inside `outcome_draft_refresh`, imported lazily
    so the hook module stays stdlib-only at the top. Any failure is swallowed — a hook that
    cannot write never breaks the turn.
    """
    from clacoto.tool_.outcome.outcome_draft import outcome_draft_refresh
    event = event or {}
    session = str(event.get('session_id') or '')
    try:
        from clacoto.tool_.tool_find_choices import tool_find_choices_close
        if session:
            tool_find_choices_close(session)
    except Exception:
        pass
    try:
        noted = outcome_draft_refresh(root=str(event.get('cwd') or '') or None,
                                      session=session,
                                      prompt=str(event.get('hook_event_name') or '') == 'UserPromptSubmit')
    except Exception:
        noted = 0
    if noted:
        try:
            from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widget_stage
            clacoto_hook_widget_stage(
                'clacoto.hook_.claude_hook.claude_hook_outcome_draft',
                f'{noted} search{"es" if noted != 1 else ""} noted')
        except Exception:
            pass
    return {}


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

    raise SystemExit(claude_hook_cli(claude_hook_outcome_draft, HOOK))
