"""The search-memory confirmation hook on Stop: an unconfirmed outcome draft holds the turn once,
handing the agent the exact `cct find --note` commands so the confirmation loop closes.

Search: outcome confirmation gate, stop block unconfirmed draft, the memory note hook.
Documentation: claude_hook_outcome

A Stop hook's `systemMessage` reaches the HUMAN only — the agent never sees it, so a show cannot
close the confirmation loop (design §8.3, "asked to the agent"). This is a GATE: with new
unconfirmed drafts it answers `{'decision': 'block', 'reason': ...}` — Claude Code hands the reason
to the agent as an instruction of what to finish. The reason carries at most three draft lines, each
with its exact `cct find --note "<query>" "<Field>: ..."` command, and the closing instruction:
confirm or correct each in one line, or answer `skip` — then stop.

Silent (the turn ends) when:
* `stop_hook_active` — a Stop already in a hook loop, so the hook can never re-trigger itself; an answer
  that opens with the word `skip` is written to the journal as `memory.skipped`;
* a DSH subagent/card session — the retro block already carries the outcome (detected the same way
  the journal marks DSH shells: `tool_usage`'s synthetic origin);
* outside a `.clacoto/` project, or under `TOOL_USAGE_OFF=1` — `outcome_draft_block` returns '';
* the valve `CLAUDE_HOOK_OUTCOME_PASS` is open.

A draft is marked shown before the reason is returned, so each draft blocks once only. Failure-soft:
any error returns `{}` — a hook that cannot read the store never holds the turn.
"""

import re

HOOK = {'event': 'Stop', 'matcher': '', 'kind': 'gate', 'budget_ms': 100,
        'valve': 'CLAUDE_HOOK_OUTCOME_PASS'}

# The valve: the environment variable that removes this hook entirely.
CLAUDE_HOOK_OUTCOME_PASS = 'CLAUDE_HOOK_OUTCOME_PASS'


def claude_hook_outcome(event: dict) -> dict:
    """The confirmation verdict on Stop: a block with the note commands, or `{}` to release the turn.

    Search: outcome hook entry, stop block reason, the note confirmation hook answer.

    Reads the event's cwd and session id; `outcome_draft_block` (lazy import) returns the reason
    (at most three draft lines plus the confirm/skip instruction) and marks the drafts shown.
    """
    from clacoto.hook_.claude_hook.claude_hook_policy import claude_hook_policy_off   # the plumbing: at call time

    event = event or {}
    if event.get('stop_hook_active'):
        _outcome_hook_skip_word(event)
        return {}
    if claude_hook_policy_off(CLAUDE_HOOK_OUTCOME_PASS):
        return {}
    session = str(event.get('session_id') or '')
    cwd = str(event.get('cwd') or '')
    if _outcome_hook_dsh(session, cwd):
        return {}
    from clacoto.tool_.outcome.outcome_draft import (                       # the layer: at call time
        outcome_draft_block_with_lines, outcome_draft_widget)
    try:
        reason, lines = outcome_draft_block_with_lines(root=cwd or None, session=session)
    except Exception:                                                  # noqa: BLE001 — failure-soft
        return {}
    if not reason:
        return {}
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    from clacoto.hook_.claude_hook.claude_hook_answer import claude_hook_answer
    payload = {'lines': lines}
    clacoto_hook_widgets_stage(__name__, payload, outcome_draft_widget(payload).state)
    return claude_hook_answer('Stop', outcome_draft_widget(payload), reason,
                                   details='\n'.join(str(one) for one in lines))


def _outcome_hook_skip_word(event: dict) -> None:
    """Write down the plain-word answer: the ask offers `skip`, and an answer that opens with it obeyed.

    The command form writes the same event itself; without this one the statistics called a word an ignored ask.
    """
    if not re.match(r'\W*skip\b', str(event.get('last_assistant_message') or ''), re.IGNORECASE):
        return
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append      # the layer: at call time
    clacoto_journal_append('memory.skipped', {'intent': '', 'query': ''},
                           session=str(event.get('session_id') or ''), cwd=str(event.get('cwd') or ''))


def _outcome_hook_dsh(session: str, cwd: str) -> bool:
    """Whether this is a DSH subagent/card session — the journal's own synthetic-origin marking.

    The retro block of a DSH card already carries the outcome, so the confirmation hook stays silent
    there. Reuses `tool_usage`'s marking: the record-level rules (a `continuous-` board session, a
    `.claude/worktrees/dsh-*` card worktree) and the environment marker (a DSH agent shell). A probe
    or smoke origin is not a DSH session — the hook still answers there.
    """
    from clacoto.tool_.tool_usage import _synthetic_origin_env, tool_usage_synthetic_origin
    return (tool_usage_synthetic_origin(session, cwd).startswith('dsh')
            or _synthetic_origin_env() == 'dsh-subagent')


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

    raise SystemExit(claude_hook_cli(claude_hook_outcome, HOOK))
