# Tool-exists gate — look in the common layer before writing a new tool

> Before a code write, the gate runs the duplication search over the text about to be
> written. When candidates exist it cancels the write once, shows them, and lets the
> second attempt pass.

Search: tool exists gate, layer candidates before write, one-time write cancel, duplication checkpoint

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_tool_exists_check.py` makes the agent look at
the common layer before adding a tool or wrapper. It sees the code about to be written,
asks `tool_instead` for candidates, and if there are any, cancels the write once with the
candidate list. It does not decide whether the code is duplication; the human or the agent
decides. The second write to the same file passes. The candidate remark is a widget
(`claude_hook_gate_tool_exists_check_widget`) drawn plain by `widget_plain`.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_tool_exists_check_test.py
echo '{"tool_name":"Write","tool_input":{"file_path":"/project/a.py","content":"def x(): pass"}}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_tool_exists_check.py
```

The gate is wired for `PreToolUse` on
`Write|Edit|MultiEdit|NotebookEdit`; its 100 ms budget and valve
`CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS` sit in the card.

## 3. How it works

### 3.1 What is looked at

Only `.py`, `.sh`, `.sql` and `.js` files. Blind paths are those containing `scratchpad/`,
`/.venv/`, `node_modules/` or `migrations/`, the layer's own `src/clacoto/hook_/claude_hook/gate/`
directory, and paths whose components include the layer submodule directories. For `Edit`
the gate looks at `new_string` (or the new pieces of a `MultiEdit`), not the whole file;
a mark from existing code would cancel any later edit. The text is passed to `tool_instead`,
which returns candidates; the gate does not judge whether they are the right ones.

### 3.2 Cancel once

Per target path, the shown set sits in
`~/.cache/claude_hook_gate_tool_exists_check_seen.json` (located through
`claude_hook_gate_spot`) and expires after a day. One ask per file
(`CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_ASKS`). If the text has no marks, the episode is
forgotten, so a mark returning later cancels again. A blind path, a non-code suffix, an
already shown file and a valve all pass silently. The gate itself does not check `tool_name`
and reads the write fields from any event; the dispatcher's `claude_hook_wanted` filter
compares names case-insensitively, so lowercase writes from a foreign harness still reach it.

The refusal starts:

`The write is cancelled by the checkpoint of the common layer — one time only.`

It then prints the candidates in the `tool_instead` format, followed by:

`What to do: read the docstring of a fitting candidate in full (half of the`

`"wrong ones" turn out to be the right ones) and either take it or repeat the write — the second`

`attempt passes. Nothing fitting — ask in words:`

and two commands, the project find command and the project exec of
`clacoto.tool_.tool_find_steps`. The answer is
`{'permissionDecision': 'deny', 'permissionDecisionReason': ...}`. Valve and memory
policy: [`claude_hook_gate.md`](claude_hook_gate.md).

## 4. Known problems

- The suffix check is case-sensitive; `.PY` or `.SQL` is not looked at.
- The blind list is substring-based except for the layer submodule components; a project
  path containing `scratchpad/` is skipped even when it is real code.
- The gate shows candidates, not a verdict; a wrong candidate can still be dismissed by
  repeating the write.
- If the memory file cannot be written, every attempt can look like the first; the spot
  directory selection is the fallback.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f50b83ab
claude_hook_gate_tool_exists_check a0123038
-->
