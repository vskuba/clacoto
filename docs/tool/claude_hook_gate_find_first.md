# claude_hook_gate_find_first — search first, or no code

> The "search first" gate: code is not written and prod is not visited until the session asked
> the search. A `PreToolUse` hook on `Write`/`Edit`/`MultiEdit`/`NotebookEdit`/`Bash`, common for
> all projects.

Search: search first gate, code without search, hook cancels write until search, foreign machine command gate

The gate sees that the move **writes code** (a `.py`/`.sh`/`.sql`/`.js`/… file) or **picks a command
to a foreign machine** (`ssh`, `docker exec`, `gh run`), and, if in the last hour the session did not
call `tool_find` (or `cct find` of its own project, or the `clacoto-first` skill), cancels the call —
until the search happens.

## 1. How it decides

1. Does the move write code or touch a foreign machine?
2. Did the last hour see a search? The mark is the **transcript, not the `tool_usage` journal**: the
   journal is written only by the layer copy that has `tool_usage` — in a project with a lagging
   submodule the search works but the record silently does not happen. The transcript sees the call
   itself, whatever the copy.
3. No — cancel, until the search happens.

## 2. ⚠ Holds until asked, not "once"

Unlike the neighbouring gates, the second attempt does **not** pass: "cancel once" would make it a
reminder, and a reminder here would not work. The price of a pass — one search per hour,
one and a half seconds. The valve — `CLAUDE_GATE_FIND_FIRST_PASS`, in the environment or prefixed on
the Bash command itself (`claude_hook_gate_off`).

## 3. Why, when `claude_hook_gate_tool_exists_check` exists

That gate stands on `Write`/`Edit` and looks at **marks** in the text — a session can edit code
through a Bash heredoc and query prod with a bare `ssh … docker exec mysql` and pass it with zero
searches. Marks are too little: `tool_instead` on `ssh … mysql` suggests `mysql_query`, but
`mysql_remote` is needed. A question in words finds it as the first line — so the gate requires not
"look at the candidates", but **the search itself**.

## 4. What the gate does not do

⚠ Does not look at prose (`.md`, `.json`, `.html`) or drafts (`scratchpad/`, `/tmp/`, `.venv/`,
`node_modules/`): there is nothing to search there.

⚠ No transcript or it does not read — passes: a silent gate is better than broken work
(`claude_hook_run`).

## 5. Check

```bash
python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_find_first_test.py
```