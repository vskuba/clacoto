# Code-review gate — review a batch of three edited code files

> The edit already happened. This `PostToolUse` checkpoint counts distinct code files in the
> session, and when three unseen files gather it asks the agent to review them against the
> code rules. It cannot cancel the edit, and it says so.

Search: code review gate, three code files checkpoint, PostToolUse review batch, review items mechanical checks

## 1. Purpose

`hooks/claude_hook/gate/claude_hook_gate_code_review.py` guards the code rules of
`docs/rule/code.md`: one functionality in one place, DDD/SOLID/GRASP and prefix names, Latin
in names, privates below publics, dead code removed, overengineering removed, documentation
current. One file is visible together with the edit; three files are more than one edit shows.
The gate speaks once per batch of three unseen code files, at most three times per session
per day. It stands after the write, so its answer is a remark, not a cancellation.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_code_review_test.py
CLAUDE_GATE_CODE_REVIEW_PASS=1 python3 hooks/claude_hook/gate/claude_hook_gate_code_review.py < event.json
```

Its card declares `PostToolUse` with matcher `Write|Edit|MultiEdit`, a 100 ms budget
and valve `CLAUDE_GATE_CODE_REVIEW_PASS`.

## 3. How it works

### 3.1 When it speaks

An `Edit` that does not find its line goes to `PostToolUseFailure`, so the batch counts
writes that took place, not attempts. The gate reads the session transcript tail (800
rows), extracts code files touched by the edit tools in order, adds the current call's
file, and subtracts the files already in the session's memory. Fewer than three unseen files: silent. Three or more: it raises the
`asks` counter, records the batch in `seen`, and returns a block with the review text. The
memory is the module constant `CLAUDE_HOOK_GATE_CODE_REVIEW_SEEN`
(`~/.cache/claude_hook_gate_code_review_seen.json`), found through
`claude_hook_gate_spot`, keyed by session id, with `{asks, seen, at}` living one day.
Three questions per day
(`CLAUDE_HOOK_GATE_CODE_REVIEW_ASKS`); after that it is silent.

Code suffixes are `.py`, `.pyi`, `.ipynb`, `.js`, `.mjs`, `.cjs`, `.jsx`, `.tsx`, `.ts`,
`.vue`, `.svelte`, `.php`, `.sql` and `.sh`. Prose and markup (`.md`, `.json`, `.html`) are
not code for this gate. A path with a directory component named `node_modules`, `.git`,
`dist`, `build`, `.next`, `vendor`, `.venv`, `venv`, `__pycache__` or `.mypy_cache` is
skipped. A missing transcript,
session id or file path makes it silent. If the memory write does not raise the counter,
the gate releases itself rather than repeat on every edit.

### 3.2 What the remark says

The text starts:

`CHECKPOINT (code review): the edit touched N code files — one file`

`is seen together with the edit, three no longer read as a whole`

It names the rules file, then says `Do not cancel the edit — it succeeded,` and
`it must be looked at:`, lists up to six files (`CLAUDE_HOOK_GATE_CODE_REVIEW_SHOWN`, then
`… and N more`), and asks what to check for the touched functionality. Items 1–9 cover:
1. smeared functionality; 2. DDD/SOLID/GRASP and names; 3. Cyrillic in names; 4. tool
pattern and order; 5. the core/tools boundary; 6. dead code left by the edit; 7. current
documentation; 8. spelling; 9. overengineering. The remark ends with the instruction to give
a verdict on every item and the line `release: CLAUDE_GATE_CODE_REVIEW_PASS=1.`

Four items have mechanical checks, counted by the gate before speaking: item 3
`tool_typo_cyrillic`, item 4 `code_lint(cyrillic=False)`, item 5 `code_deps_layers`, and
item 9 `code_overengineering`. The first three run on `.py` files; overengineering also
parses `.php` through the project's PHP parser. `tool_typo_cyrillic` looks at the function
or key name itself; `code_cyrillic` looks inside the body, so a Cyrillic name over a Latin
body passes the latter. Findings are capped at five for items 3, 5 and 9
(`CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND`); item 4 prints the whole `code_lint_format` report
without a cap. Spelling is not counted: it needs a corpus and costs
seconds per run, so the remark names the command and leaves the judgment to the editor.
Overengineering is judged on the whole batch file, not only the edit, because wrapping grows
through edits. The gate does not judge whether functionality is smeared or dead; it lists
files and commands, and the editor decides. JavaScript is judged by eye. The remark names
commands such as `code_.code_impact`, `code_.code_import`, `code_.code_dead`,
`commit_.commit_scope`, `dictionary_spell_check_ru`, `tool_typo --cyrillic` and
`code_overengineering`.

## 4. Known problems

- The `HOOK` matcher and the dispatcher row cover `Write|Edit|MultiEdit`; the gate's tool
  tuple also contains `NotebookEdit`, but a notebook edit does not wake it through that row.
- The gate is called after every edit; the threshold is by distinct files, not by calls.
- If the memory cannot be written, the gate releases itself; a silent environment with a
  read-only home therefore shows no review questions.
- The transcript tail holds 800 records. The `seen` list preserves earlier batches when the
  first files fall out of the window.
- The valve is `CLAUDE_GATE_CODE_REVIEW_PASS`; the shared valve and memory rules are in
  [`claude_hook_gate.md`](claude_hook_gate.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          91f60a50
claude_hook_gate_code_review aaafd33c
-->
