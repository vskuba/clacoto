"""Stop hook: offer matured tool candidates at a turn end, at most hourly.

Search: creation hook Stop gate, project tool candidate ask, universal tool candidate ask,
automatic project tool creation, universal automatic tool creation, tool-new nudge hook.
Documentation: claude_hook_gate_loop

The work is `tool_loop_creation_nudge` (settings-driven, failure-soft); this module is the thin
hook floor and the `HOOK` card. It blocks the stop with a short yes / later / never question, or
in `loop.create_mode=auto` (the project default) / `loop.universal_create_mode=auto` with a
direct create-tool instruction and the ready task, never mid-task. The two settings are
independent; universal auto commits in the universal-tools checkout and never pushes or publishes
(publishing stays a manual step). For a public user only project candidates are offered; in
maintainer mode a matured universal candidate is also offered, naming the universal-tools
checkout. The threshold stored below 3 is clamped to 3 with a warning. The Stop row runs this
check FIRST (live audit 2026-12-21: a slow sibling must never starve it), and every evaluation
journals one `loop.verdict` line — the counts, thresholds, mode and suppression reason — so the
hook is diagnosable from the journal.
"""
HOOK = {'event': 'Stop', 'matcher': '', 'kind': 'gate', 'budget_ms': 200,
        'valve': 'CLAUDE_GATE_LOOP_PASS'}


def claude_hook_gate_loop(event: dict) -> dict:
    """The creation hook's Stop answer: a block with the ask, or `{}`.

    Search: creation hook Stop entry, ask about project or universal tool candidates at turn
    end, automatic project and universal tool creation.
    """
    from clacoto.tool_.tool_loop_creation import tool_loop_creation_nudge
    return tool_loop_creation_nudge(event, stage_module=__name__)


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

    raise SystemExit(claude_hook_cli(claude_hook_gate_loop, HOOK))
