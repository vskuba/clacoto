# Retro-out gate — append the retro contract to a configured subagent call

> When the main agent sends a task over a channel from `retro.channels` or an extension, this `PreToolUse`
> gate appends the one retro instruction to the tool input. The channel settings decide
> which tool, pattern and field are watched; nothing is hard-coded.

Search: retro OUT hook, append retro contract, configured subagent channel, updatedInput retro

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_retro_out.py` puts the retro contract on the way
out. A subagent receiving a task through a configured channel is asked to end its answer
with the fenced `retro` JSON block. For a prompt-carrying tool the instruction joins the
channel's `out_field` (default `prompt`); for a shell command it is exported as
`CLACOTO_RETRO_OUT`, and the receiving program appends that value through
`clacoto_retro_out_instruction`. The contract text is `CLACOTO_RETRO_ASK` in
`src/clacoto/clacoto/clacoto_retro.py`.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_retro_out_test.py
PYTHONPATH=src:hooks:. python3 -c "from clacoto.clacoto.clacoto_retro import CLACOTO_RETRO_ASK; print(CLACOTO_RETRO_ASK.splitlines()[0])"
```

The module declares `PreToolUse` (empty matcher), 100 ms, valve
`CLAUDE_GATE_RETRO_OUT_PASS`.

## 3. How it works

### 3.1 Channels

`retro.channels` is a list of channel objects with `name`, `tool`, `out`, `in` and
`out_field` (default `prompt`). The validator `config_retro_channels_error` requires a
non-empty `tool`, unique names when a name is given, string regular expressions for `out`
and `in`, and a non-empty `out_field`; an empty name is accepted and the normalizer gives
the row a fallback name. Matching is done by `config_retro_channel_match`: the tool name is
compared case-insensitively, an empty pattern matches every subject, and a non-empty pattern
is a regex search over the subject. For a shell command the subject is the command head from
`tool_stats_time_cls_head`; for another tool it is the value of the channel's `out_field`.

### 3.2 What is changed

For a prompt-carrying tool, if the field is absent the channel is skipped (it is an IN-only
channel). If the field already contains `CLACOTO_RETRO_ASK`, it is left alone. Otherwise the
contract is appended after a blank line, or replaces an empty field. For a shell command
the gate prepends
`export CLACOTO_RETRO_OUT=<quoted CLACOTO_RETRO_ASK>; <command>`; `export` is deliberate
because an assignment before `cd … && task` would reach only the shell builtin. A command
that already contains `CLACOTO_RETRO_OUT=` is skipped.

The answer is `{'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'updatedInput':
updated}}`. With no matching channel, no change, a missing field or a read error, the gate
returns `{}`. A missing tool name or a non-dict `tool_input` also passes.

## 4. Known problems

- The gate only edits the input; the receiving program must still call
  `clacoto_retro_out_instruction` for a shell channel.
- A prompt field that already contains the contract is trusted as done; a stale or partial
  copy is not detected.
- Channel validation errors make the setting unusable; the gate itself stays failure-soft.
- The shared valve rules are in [`claude_hook_gate.md`](claude_hook_gate.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          83289288
claude_hook_gate_retro_out 2ae86185
-->
