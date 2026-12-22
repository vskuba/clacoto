# Claude Hook — the Claude Code hook contract in one place for all gates

> A hook receives JSON on stdin with the tool's name and its arguments, and answers with a return
> code. The contract is short, but it has three places where it is easy to do harm, and all three
> are the same for any gate — therefore they are here, and not in every gate separately.

Search: hook contract return codes, hook stdin and exit code, stop hook transcript tail, foreign harness hook names, hook gate let through

The plugin hook launcher (`scripts/claude_plugin/claude_plugin_launcher.py`) chooses the
interpreter and whether a hook stays silent before this contract runs.

## 1. What it is for

Take this page when you write or debug a Claude Code hook: the return codes, the three
places a gate must let through, the Stop point, and the transcript window are one contract
for every gate. The plugin hook launcher chooses the interpreter before this contract runs.

## 2. Commands

```bash
echo '{}' | python3 .clacoto/core/hooks/claude_hook/claude_hook.py    # no live input — silent
python3 -m pytest hooks/claude_hook/claude_hook_test.py               # the hook contract
```

## 3. How the answer is built

| Code | Meaning |
|-----|----------|
| `0` | lets through: the call goes, the agent noticed nothing |
| `2` | cancels the call, `stderr` goes to the agent as a remark |

⚠ Do not use `1` for a gate verdict: that code means the hook broke, and Claude Code lets
the call through without showing the remark.

⚠ On `PostToolUse` a two **cancels nothing** — the tool already ran, and `stderr`
comes to the agent as a remark to the already-made call. For a checker this changes one wording:
not "I will not let through" but "do not undo the edit, it must be looked at"; that is how
`claude_hook_gate_code_review` works.

The check function receives parsed input and returns **the remark's text**; an empty
line means "let through". It touches neither return codes, nor `stderr`, nor JSON parsing —
this module occupies itself with all of that.

## 4. The three places where a gate is obliged to let through

     broken input     → let through, not fall
     one's own error   → let through, not forbid everything
     another tool     → exit instantly

A broken hook that forbids everything stops the work entirely and inexplicably for
a person; an unchecked write is a lesser trouble, and it is visible. For the same reason input
that did not parse is not a "suspicious call" but a broken pipe: it is let through
silently. An exception inside the check turns into a line in `stderr` and code `0` —
the text is printed meanwhile: a silent broken gate is worse than a visible one.

## 5. The `Stop` point: there is no tool, and the contract is the same

A gate at the turn's closing comes without `tool_name` and `tool_input`: there is nothing
to cancel, the turn's end itself is in question. For it there is `claude_hook_stop_run(look)`;
the same shape fits any event without a tool name (`UserPromptSubmit`). Both runners accept
an optional `data=` — the already parsed input: a hook standing on several events reads the
pipe once itself, learns the event from `hook_event_name`, and hands the parsed dict over
(`claude_hook_gate_stray_file` does exactly this).

⚠ `Stop` is called at **every** end of turn, and a returned turn goes with the same gate
anew — it calls itself. The input carries `stop_hook_active: true` on returned
turns; the nitpick policy is read by the gate by its own mark, not by the flag: the flag means
only "the turn was already returned", while the limit is — how many times we managed to ask.

## 6. The transcript — the tail only

A gate at `Stop` has nothing to look at except the transcript: `claude_hook_transcript_rows`
reads the last kilobytes of the `.jsonl` and gives parsed lines from old to new.
Live transcripts are worked up to 154 MB: read whole, one such would stand for
tens of seconds at every turn end. The window is measured in **bytes**, not lines: a line
with a tool's output weighs megabytes. A line cut on the left the module drops
silently — this is not a file breakage.

Over the lines — `claude_hook_tool_calls(rows)`: the tool calls from these records,
`{'name', 'input', 'at'}`, in the turn's order. The walk over `message.content[]` picking `tool_use`
is the only job that two gates (`claude_hook_gate_design_review_live`,
`claude_hook_gate_code_review`) did separately, and a third has no reason to add the parsing.

⚠ The `at` mark is the record's `timestamp` string, not a number: the order is left
for the gate to judge, it knows exactly what it compares (for markup — "an edit after a frame").

## 7. The harness is not always the only one

Gates are written once and work in any harness that calls them with the same commands.
The module closes the difference between harnesses itself — a gate does not know where it ended up:

- **tool names**: a foreign harness may write them in lowercase (`edit`, `bash`),
  Claude Code — with a capital. Comparison goes through `claude_hook_is_tool(name, tools)` — case-insensitive;
  `claude_hook_wanted` relies on it, so the `settings.json` matcher is obliged
  to list both forms (the matcher takes each name whole, knows no case).
- **the journal**: a harness whose bridge does not show paths at the persistence seam gives
  `transcript_path` as an empty string, and its journal is compressed. The file is found by `session_id`;
  `claude_hook_journal_path(data)` gives it — a ready Claude Code path or a found
  journal of another harness. Where and in what form the specific harness's journal lives is its bridge's
  concern: for an add-on plugin (an example is `clacoto-dsh`) this is its repository's documentation.
- **the form of records**: in a foreign journal a call may be written as a line with `type` and `data`
  (the arguments as a JSON string). `claude_hook_tool_calls(rows)` parses the known forms,
  the gate sees the same `{'name', 'input', 'at'}`.
- **the tail of a compressed journal** is read with `zstd -dc | tail -c`: decompressing the journal whole
  at every call is the same waste as reading a transcript without a window.
- **around the hook the file system is tighter than the working one**: under a sandbox the home directory
  is given to the hook's process read-only, and `/tmp` is own per call; only the working directory
  truly writes. The gates' memory is taken from there through `claude_hook_gate_spot` —
  it looks for a writable place (`tool/claude_hook_gate.md`, §2).
- **under a bridge a gate's answer may come instead of the edit's result**: the gate holds
  (`exit 2`) — its stderr becomes the tool's content, and the real error of the editing itself
  under it is not visible. An edit after which only the gate's text came
  must be verified against the file.

⚠ There is no journal, no `zstd` in the machine, `session_id` not found — an empty list, the gate
is silent. The silence here is deliberate: a broken gate must let through, not hold
(`docs/tool/claude_hook_gate.md`).

## 8. Known problems

1. **A gate's valve has two forms, and the environment one is not reachable by a prefix**:
   `CLAUDE_GATE_*_PASS` set in the hook process environment removes the gate from everything
   launched in it — but the hook inherits the Claude Code process environment, not the
   command's, so an agent's `CLAUDE_GATE_*_PASS=1 cmd` prefix never arrives there. A gate on
   `Bash` therefore also reads the valve from the command text: a leading `NAME=value` on the
   segment it woke on (`claude_hook_gate_off(name, command=…)`, `tool/claude_hook_gate.md`)
2. **`limit` zero or smaller gives an empty list**, not "all": a negative slice in
   Python would have given the whole tail, and the gate would have parsed megabytes instead of nothing
3. **An empty tool name is not our case**: that is how unparsed input looks, and the
   wrapper, not the check, makes the letting-through decision
4. **a foreign harness's `session_id` may already be a directory name**: the harness names the session
   `session-<uuid>` and signs it with the same id. Looking for a directory by `session-{id}` —
   get `session-session-<uuid>` and be silent instead of working; both forms are looked for
5. **The `settings.json` matcher is not Python**: bridges split the list by `|` and compare
   each name whole, without case; a lowercase `edit` from a foreign harness will not get into
   the group while the list lacks the lowercase form too

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0ff62a7a
claude_plugin_launcher fea25b6b  unverified
-->
