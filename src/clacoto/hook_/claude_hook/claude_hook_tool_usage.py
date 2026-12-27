"""`PostToolUse` hook on Bash: tool launches from the agent's command — into the statistics journal.

Without it the `tool_usage` journal saw only `cct` and search: a shared-layer module via
`python -m`, an import in a script, and a console script from venv did not make it into the statistics.
Command parsing and recording — `tool_/tool_usage_bash.py`; the hook never holds the turn: a recording
failure stays silent, statistics are a hint, not a check.

The recording is asked of the core as a detached one — the journal lesson (recon 2026-12-18):
a cold `HOME` made the journal write cost a third of a second (median 286 ms, worst 3.3 s),
which ate the event budget and starved the show sharing the event (`recipe_show` was skipped
on 29 % of the calls). The detach itself — guards and child — belongs to `tool_usage_bash`;
here is only the ask, and the fallback the core refuses it to: record here, the old way.

    echo '{"session_id":"s","cwd":".","tool_name":"Bash","tool_input":{"command":"python3 -m code_.code_import a.py"}}' \
        | PYTHONPATH=. python3 src/clacoto/hook_/claude_hook/claude_hook_tool_usage.py

Search: journal a bash tool run, record a tool from a command line, tool_usage hook event
Documentation: claude_hook_side_hooks
"""

HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 400}


def claude_hook_tool_usage(event: dict) -> dict:
    """Record the launches the command text holds; the answer is always silent.

    Statistics are a hint, not a check: whatever the recording runs into, the call goes through
    with an empty answer — a record check has nothing to refuse with, and now nothing to wait
    for: the journal is either the child's errand or, when the core declines it, this call's.

    Search: write tool runs to the stats journal, answer of a record check, tool_usage hook event
    """
    from clacoto.tool_.tool_usage_bash import (tool_usage_bash_detached,   # the layer: at call time, not at import
                                               tool_usage_bash_log)

    if tool_usage_bash_detached(event):
        noted = 1
    else:
        noted = tool_usage_bash_log(event)
    if noted:
        try:
            from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widget_stage
            clacoto_hook_widget_stage(
                'clacoto.hook_.claude_hook.claude_hook_tool_usage',
                f'{noted} tool{"s" if noted != 1 else ""} noted', min_gap_s=60)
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

    raise SystemExit(claude_hook_cli(claude_hook_tool_usage, HOOK))
