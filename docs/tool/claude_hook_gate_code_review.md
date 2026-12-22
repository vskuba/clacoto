# The code-review gate after an edit — the code is cut across three files, compare with the rules

> The rules it guards are `docs/rule/code.md`: the same functionality does not live in
> two files, DDD / SOLID / GRASP and names by the prefix rule, Latin in identifiers,
> private below public, dead code removed, no wrapper that outlived its cause
> (overengineering, `code_structure.md` §6), documentation current. While an edit lies
> in one file, it is visible by eye together with the edit; at three files the change stops
> reading as a whole — and exactly at this size "I will glance later" never comes.

## 1. The `PostToolUse` point: an edit cannot be cancelled

`PreToolUse` on `Write`/`Edit`/`NotebookEdit` is taken by the
`claude_hook_gate_tool_exists_check` gate, therefore this one stands **after** the write. Hence two rules
that cancellation gates do not have:

* the remark comes to the agent as an answer to a **successful** call — the text says
  straight: "do not undo the edit, it succeeded, it must be looked at";
* the gate is called at **every** edit, dozens of times per session; the threshold and the memory are
  built so that out of dozens of calls the voice sounds once per batch of edits.

A torn edit does not come here at all: an `Edit` that did not find its line goes into
`PostToolUseFailure`. So the batch is counted by writes that took place, not by attempts.

```json
"PostToolUse": [{"matcher": "Write|Edit|MultiEdit|NotebookEdit",
  "hooks": [{"type": "command",
    "command": "/usr/bin/python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_code_review.py",
    "timeout": 60}]}]
```

⚠ The neighborhood with `claude_hook_gate_tool_exists_check` is not a duplicate but two different questions: that one
cancels the **first** touch of a file, before it is shown what already does this; this one
looks at the **result** of the batch, when the files are already written. On one turn both work.

## 2. A batch = three files not yet talked about

The count goes by **files, not by keypresses**: ten edits in one file are one edit
by eye, three files are already a change. The gate collects code files from the transcript's
start (`claude_hook_tool_calls` over the `.jsonl` tail), plus the current call's file — it has not
reached the transcript lines yet — and subtracts the files it already talked about. Not
three gathered — silent; gathered — it asks and appends the batch to memory under the session
id, so the next call asks about new files, not chews over this one.

    CLAUDE_HOOK_GATE_CODE_REVIEW_SEEN → ~/.cache/claude_hook_gate_code_review_seen.json
    {session: {'asks': N, 'seen': [batch files], 'at': epoch}}        # lives a day

Three asks per day (`CLAUDE_HOOK_GATE_CODE_REVIEW_ASKS`), further — silence. Without subtraction
the gate would shout at every edit after the third; with only a nitpick counter
it would be silent until the end of the day after the first ask.

⚠ The transcript is read by tail (`…_ROWS = 800` records), therefore **the batch's composition is held
in memory, not derived from the window**: in a long session the first files fall out of the tail,
and without `seen` the gate would recount them at every call.

⚠ Files that are not code (`.md`, `.json`, `.html`) deliberately do not enter the batch:
a text edit and a page edit are not a functionality edit, they have their own gates
(`claude_hook_gate_tool_exists_check`, `claude_hook_gate_design_review_live`). `.ipynb` is code:
a notebook is edited with `NotebookEdit`, and it drifts across files no better than a module.

## 3. What the gate counts itself

Three of eight items have a machine formulation — the gate counts them **before**
opening its mouth, and puts the finds into the text: `tool_typo_cyrillic` (`code_latin.md` §1, Cyrillic in names and
keys), `code_lint` (`code_layout.md` §1, definition order) and `code_overengineering` (`code_structure.md` §6,
a wrapper that outlived its cause) over the batch's `.py` files. The price is one `ast` per file;
without them the agent spends a round on what is already counted.

### ⚠⚠ Item 8 (overengineering) looks at the whole file, not the edit

Code is made overcomplicated by **edits**, not the first version: an abstraction outlived two of
three implementations, an option nobody passes anymore, an old name stayed as a wrapper. Therefore
`code_overengineering` parses the **whole** batch file — an agent who came into legacy for
one line sees the wrapper of past edits around it. The mechanic catches only exact
signs (`passthrough`, `fixed_param` at privates, `single_impl`, `class_as_function`);
"an extra layer", "a flag that never changes", a fallback for a removed mode — the judging
part of the item, in words.

The tool looks for the abstraction's heirs by text over **each file's git repository root**:
a batch can be in two projects at once (a PHP service and `clacoto`), and a common
root of two files would turn out to be the home directory. The measurement on layer files — 0.7 s for three
files.

The batch's PHP files are parsed by the same tool (nikic/php-parser from the project's vendor) —
only item 8: for PHP the mechanic does not count Cyrillic and order. JS — "by eye".

⚠ Cyrillic is judged by `tool_typo_cyrillic`, not `code_cyrillic`: the first sees **the name
itself** of a function or a dictionary key, the second looks at names inside the body — a file with
`def ai_лицо()` and a Latin body would have passed by.

Finds in `.js`, `.php` and other non-`.py` are not visible to the tree — there stay the grep templates
of `code_latin.md` §1, the gate names them in words.

## 4. What the gate does not decide

Whether functionality is smeared, whether the domain is in place, whether code left by an edit is alive,
whether the doc does not promise something removed — the gate **does not judge**: it has no edit
context, and a false
verdict "smeared" costs more than silence. It lists the files and the checks
(`code_.code_impact`, `tool_.tool_find`, `code_.code_import`, `code_.code_dead`,
`commit_.commit_scope`); the one who edited looks.

### ⚠⚠ Spelling (item 7) is named as a command although it is mechanical

`dictionary_spell_check_ru` catches typos exactly in the layer these same
calls edit — in docstrings and comments. Counting it here is still impossible, and there are
two reasons:

1. **It works over a corpus, not over a file.** A typo is told from a term by a substitution
   that is frequent in the repository; on one file there are no frequencies, and the check does not err, it
   **is silent**. Calling it "over the batch's files", like `tool_typo_cyrillic`, is senseless by
   its build.
2. **The full run is 5.7 s** against fractions of a second for the `ast` checks, and the gate
   fires at every batch of edits.

Therefore the item stands in one row with the judging ones: the command is named, the one who edited looks.
One's own craft word that is not in the dictionary is put into the root's `.spell-allow` — otherwise it
will pop up as a find for everyone.

## Rakes

1. **One's own breakage and unparsed input release the call** (the contract is `tool/claude_hook.md`):
   at `PostToolUse` there is nothing to hold, the tool already ran
2. **Unwritten memory = a repeated ask.** A writing failure is swallowed (`tool/claude_hook_gate.md`), and
   in an environment with a write-inaccessible `~/.cache` the gate holds every new batch anew.
   The place for memory is looked for by `claude_hook_gate_spot`, and after writing the gate compares the counter with
   the previous one: did not grow — it releases the call, a shout without memory is worse than silence
3. **The `PostToolUse` point is called at every edit** — the threshold is by files, not by calls,
   otherwise the voice would sound at every keypress
4. **The valve is for one call**: `CLAUDE_GATE_CODE_REVIEW_PASS=1`, without a config edit
5. **An edit in `clacoto` without moving the submodule pointer desynchronizes live sessions with
   the suite** — the gate executes by the path from `~/.claude/settings.json`
6. **Under a foreign harness the batch is counted by the harness's journal**, not by
   `transcript_path`: the bridge gives it empty (`tool/claude_hook.md`, §5). Without a mounted
   bridge the gate is silent, and it looks like "fewer than three files"

## How to check

```bash
# two code files in the transcript + a third in the current call → holds (code 2);
# remove one of the two → silent (code 0)
python3 -c "import json, pathlib; pathlib.Path('/tmp/t.jsonl').write_text('\n'.join(
  json.dumps({'message': {'content': [{'type': 'tool_use', 'name': 'Edit',
    'input': {'file_path': p}}]}}) for p in ('/project/a.py', '/project/b.py')))"
printf '{"tool_name":"Edit","tool_input":{"file_path":"/project/c.py"},
        "session_id":"s","transcript_path":"/tmp/t.jsonl"}' \
  | python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_code_review.py; echo $?
```