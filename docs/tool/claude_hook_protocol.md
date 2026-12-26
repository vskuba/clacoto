# Claude Hook — the hook protocol, transcript reader and harness bridge

> Every checkpoint is one process that reads JSON from stdin and answers with a return code.
> This module owns that contract — parsing, the exit codes, the transcript tail and the
> `Stop` path — so no gate repeats it.

Search: Claude hook protocol, hook stdin and exit code, hook transcript tail, Stop hook contract, hook harness bridge

## 1. Purpose

`src/clacoto/hook_/claude_hook/claude_hook.py` is the shared plumbing of the hook layer. A gate or a
show hook supplies one function `<stem>(event) -> dict`; this module turns its answer into
Claude Code's protocol: a denial goes to stderr with code `2`, every other answer is JSON on
stdout with code `0`. It also parses the input, decides whether the tool name is the gate's,
finds the session journal in a foreign harness, and reads the last bytes of the transcript.
The command-line helper `claude_hook_cli` adds the card's environment valve and the
pass-on-own-breakage rule. The plugin hook launcher
(`scripts/claude_plugin/claude_plugin_launcher.py`) chooses the interpreter and whether a
hook stays silent before this contract runs; its rules are in
[`claude_plugin_runtime.md`](claude_plugin_runtime.md).

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -c 'import clacoto.hook_.claude_hook.claude_hook'
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_test.py
```

The module has no CLI of its own: the command above only imports it and reads no stdin.
A real hook is invoked through its own module shim, which feeds its JSON event to
`claude_hook_cli`.

## 3. How it works

### 3.1 Return codes

| Code | Meaning |
|-----|---------|
| `0` | the call goes through; a non-empty answer is printed as JSON on stdout |
| `2` | the call or the turn is cancelled; the reason is printed on stderr |

`1` is not a decision: it means the hook itself broke, and Claude Code lets the call pass
without showing the remark. On
`PostToolUse` code `2` cancels nothing because the tool already ran; the text is a remark
about the result.

### 3.2 The three pass cases

Broken stdin, an exception inside the check, and another tool's event all let the call
through. Broken input becomes an empty dict (`claude_hook_input`); `claude_hook_run`
prints `gate failed, call allowed: ...` and returns code `0` when the check throws, while
`claude_hook_cli` prints `hook failed, call allowed: ...` and returns code `0`; a foreign
tool is filtered before the check runs (`claude_hook_wanted`). A broken gate that forbade
everything would stop the work for a reason the human cannot see, while an unchecked call
is a smaller, visible loss.

### 3.3 Input, tool names and the journal

`claude_hook_is_tool` compares names case-insensitively, so `Edit` and `edit` are the same
tool; an empty name never matches. `claude_hook_journal_path` returns `transcript_path` when
the harness supplies it; otherwise it asks the hook extension family for `journal(session_id)`.
A missing journal is not an error: a gate that needs history stays silent. The transcript
reader keeps a byte tail (`CLAUDE_HOOK_TAIL_BYTES`, 2 MB by default), drops a line cut on the
left, and parses JSONL rows. `claude_hook_transcript_rows(path, limit, tail=None)` returns
rows from old to new; `claude_hook_tool_calls(rows)` extracts `{'name', 'input', 'at'}` from
Claude `message.content[]` records and from bridge `tool/call` records. The `at` value is the
record's timestamp string (the bridge row's `time`).

A compressed `.jsonl.zstd` journal is read through
`zstd -dc | tail -c` with a 20-second timeout (`CLAUDE_HOOK_ZSTD_TIMEOUT`). Decompressing the
whole journal for a tail would cost more than the check itself.

### 3.4 The `Stop` path and the CLI

`claude_hook_stop_run` is the same shape for events without a tool name: the check returns
the remark text, an empty string releases the turn. `claude_hook_cli(run, hook=None,
event=None)` is the whole command line of a hook. It reads stdin, honours a gate card's
environment valve before calling the check, prints a denial on stderr with code `2`,
otherwise prints the JSON answer on stdout with code `0`, and catches the check's own
failure. The `Stop` event carries `stop_hook_active` on a returned turn; each gate decides
what that flag means for its own budget.

### 3.5 The harness is not always the same

Tool names may be lowercase, `transcript_path` may be empty, and a foreign journal may
store a call as `type` plus `data` with arguments as a JSON string. `claude_hook_is_tool`
and `claude_hook_tool_calls` absorb those differences. `claude_hook_claude_pid` finds the
Claude process that owns the session; `_row_args` normalises the argument field. The bridge
may deliver a gate's refusal instead of the edit result: when only the gate's text came
back, verify the file before continuing.

### 3.6 Shared policy

The release valves, the nitpick budget and the shared memory are described once in
[`claude_hook_gate.md`](claude_hook_gate.md). The dispatcher, argument parser and widget
state table are in [`claude_hook_plumbing.md`](claude_hook_plumbing.md).

Every gate answers through `claude_hook_gate_answer`, which splits its three-line
message and its agent text by the event, so the person and the agent each see their part.
The three-line look itself is described in [`widget.md`](widget.md).

## 4. Known problems

- The matcher in `settings.json` is not Python: it compares each tool name whole and
  case-sensitively, so a lowercase harness name needs its own entry in the matcher list.
- A foreign session id may already contain a directory name; both the plain id and the
  `session-<id>` form are tried.
- A transcript line cut on the left is dropped silently. A very short tail can therefore
  lose the only tool call a gate wanted to see.
- Without a journal, without `zstd`, or with an unknown `session_id`, the reader returns an
  empty list and the dependent gate stays silent by design.
- Under a bridge, a gate's stderr can replace the edit result; the real error of the edit
  is not visible in that answer.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9f4a924f
claude_hook   415ea7d8
claude_hook_gate_answer 867e8948  unverified
-->
