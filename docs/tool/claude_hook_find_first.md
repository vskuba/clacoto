# Find-first gate — search the layer before writing code or touching a foreign machine

> The gate holds a code write or a foreign-machine command until the session has asked the
> tool search in the last hour. It holds until the search happens, not once.

Search: find first gate, search before code write, foreign machine command gate, one hour search window

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_find_first.py` makes the "search first" rule
mechanical. It stands before `Write`, `Edit`, `NotebookEdit` and `Bash` (the matcher also
lists `MultiEdit`). It cancels a code write or a command to a foreign machine when the
session transcript shows no `tool_find`, `cct find`, project `bin/… find`, or
`clacoto-first` / `py-modules-first` skill call in the last hour. The search mark comes
from the transcript, not from the usage journal, so a lagging project copy cannot hide a
search that actually happened. The neighbour `claude_hook_gate_tool_exists_check` looks at
marks in the text; this gate requires the search itself, because a session can write code
through a Bash heredoc or run `ssh … docker exec mysql` with zero searches. The note is a
widget (`claude_hook_gate_find_first_widget`) drawn plain by `widget_plain`, so the gate
carries no escape sequences of its own.

## 2. Commands

```bash
echo '{"tool_name":"Edit","tool_input":{"file_path":"/project/a.py"},"transcript_path":"/tmp/t.jsonl","session_id":"s"}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_find_first.py
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_find_first_test.py
```

The module card asks `PreToolUse` on
`Write|Edit|MultiEdit|NotebookEdit|Bash`; budget 100 ms; valve
`CLAUDE_GATE_FIND_FIRST_PASS`.

## 3. How it works

### 3.1 What counts as a gate event

A `Write`, `Edit` or `NotebookEdit` whose path has a code suffix (`py`, `sh`, `sql`, `js`,
`ts`, `php`) and is not under `scratchpad/`, `/tmp/`, `/.venv/` or `node_modules/` is a
code write. Prose and markup (`.md`, `.json`, `.html`) are not code writes. A `Bash` command is a code write when it names such a path and a write mark
(`open(..., 'w')`, `write_text`, `write_bytes`, `sed -i`, `tee`, a redirect into a code
file). It is a foreign-machine command when it runs `ssh`, `scp`, `docker exec` or
`gh run`. A command whose every segment starts with a read-only head (`cd`, `pgrep`, `ps`,
`ls`, `cat`, `grep`, `head`, `tail`, `wc`, `sort`, `uniq`, or `git status/log/diff` and
the words an add-on declares for its command in `console_reads`) is skipped unless it carries a write mark.

### 3.2 The one-hour window

The gate reads tool calls from the session journal, growing the tail from 2 MB by a factor
of four until the oldest visible call is older than one hour (up to 64 MB and 1500 rows per
2 MB). A search call with no timestamp counts as fresh. If the transcript is absent, does
not read, or the window edge is not visible, the gate passes: holding what was not seen
would be a false stop. `MultiEdit` is in the matcher, but `kind()` handles only `Write`,
`Edit`, `NotebookEdit` and `Bash`, so a `MultiEdit` event is not judged as a code write.

### 3.3 What the refusal says

A refusal starts:

`Cancelled by the "search first" gate: the move touches <why>, and in the last hour`

`the session did not ask the tool search (the CLAUDE.md rule, "0 searches").`

For a foreign-machine command with a known replacement it adds
`The layer has a ready one for this — without going to a foreign machine:` and the
command, for example `cct project_db "SELECT …" --env <env>` for a MySQL command. It then
says `Ask in words what you do, — and repeat the call:`, gives the project find command
and the steps instruction, and ends with the valve line. A `Write`/`Edit` call has no
command to prefix, so only the environment form of the valve reaches it. The shared valve
rules are in [`claude_hook_gate.md`](claude_hook_gate.md).

## 4. Known problems

- The search is recognised by command text and skill name, not by the tool that actually
  answered; an unusual alias of the finder is not seen.
- A command that mentions `ssh` or a code path in a string can be denied when its
  read-only shape is not recognised.
- If the window cannot be read whole, the gate passes rather than guess.
- A missing transcript means silence, not a refusal.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bbb26af9
claude_hook_gate_find_first f74e62a6
-->
