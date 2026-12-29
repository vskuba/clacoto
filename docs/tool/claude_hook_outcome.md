# Outcome hook — ask the agent to confirm an outcome draft before Stop

> A `Stop` hook's `systemMessage` reaches only the human. To close the search-memory loop,
> this hook blocks the turn with a `decision: block` reason that hands the agent the exact
> `cct find --note` commands for unconfirmed outcome drafts.

Search: outcome confirmation gate, Stop block unconfirmed draft, search memory note hook

## 1. Purpose

`src/clacoto/hook_/claude_hook/claude_hook_outcome.py` is the confirmation half of the
search memory. After a search that ended without a settled outcome, an outcome draft waits
in the project's local store. This hook returns the draft lines to the agent and asks it to
confirm or correct them, or to answer `skip`. A draft is marked shown before the reason is
returned, so each draft blocks once only.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_outcome_test.py
echo '{"hook_event_name":"Stop","cwd":".","session_id":"s"}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/claude_hook_outcome.py
```

Card: event `Stop` with empty matcher, budget 100 ms, valve
`CLAUDE_HOOK_OUTCOME_PASS`.

## 3. How it works

### 3.1 When it speaks

The hook is silent when `stop_hook_active` is true, when `CLAUDE_HOOK_OUTCOME_PASS` is set,
when the session is a DSH subagent or card session, when the store has no unconfirmed
draft, or when `outcome_draft_block_with_lines` returns an empty reason. The DSH check uses
the synthetic-origin marking of `tool_usage`: a `dsh` origin or the environment marker
`dsh-subagent`; a probe or smoke origin still answers. Outside a `.clacoto/` project, or
with `TOOL_USAGE_OFF=1`, the draft reader returns no lines. Any error in the store read
returns `{}`: a hook that cannot read never holds the turn.

### 3.2 What the refusal prints

It asks at most three questions (`OUTCOME_DRAFT_SHOW_MAX`), each with the exact command that answers it:

```
Which tool solved "<query>"? Ran after the search: <tools>. Name it:
  cct find --note '<query>' "Kind: tool" "Do: cct <tool>"
No tool: "Kind: own-code" (or shell, web, subagent) "Do: <file or command>". Never solved: `skip` in place of the fields.
```

When the draft already holds a guess, the question names it (`Probably: <command> (<kind>). If so:`) and the
command only confirms it.

A trusted intent, a `tool` draft, a draft already shown, and a session-less legacy retro
draft are not offered. The hook stages the `draft` widget state for the recorded input and
returns `{'decision': 'block', 'reason': reason}`.

## 4. Known problems

- Both forms of `skip` leave a `memory.skipped` event: the command writes it with its query, and at
  the next Stop the hook writes it for an answer that opens with the word. The dashboard counts a
  stop as obeyed when a `memory.trusted` or `memory.skipped` of the session follows within ten minutes.
- The hook blocks once per draft; a draft dismissed with `skip` is marked seen and is never
  shown again.
- The draft reader is failure-soft, so a broken store looks like "nothing to confirm".
- A retro statement belongs to the card that stated it and is shown only under that card's
  own session.
- The shared valve and memory rules are in [`claude_hook_policy.md`](claude_hook_policy.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f389893c
claude_hook_outcome 7a772aac
-->
