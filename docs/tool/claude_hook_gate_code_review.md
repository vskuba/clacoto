# Code-review gate — review a batch of three edited code files

> The edit already happened. This `PostToolUse` checkpoint counts distinct code files in the
> session, and when three unseen files gather it asks the agent to review them against the
> code rules. It cannot cancel the edit, and it says so.

Search: code review gate, three code files checkpoint, PostToolUse review batch, review questions after an edit

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_code_review.py` guards the code rules of
`docs/rule/code.md`: one functionality in one place, DDD/SOLID/GRASP and prefix names, Latin
in names, privates below publics, dead code removed, overengineering removed, documentation
current. One file is visible together with the edit; three files are more than one edit shows.
The gate speaks once per batch of three unseen code files, at most three times per session
per day. It stands after the write, so its answer is a remark, not a cancellation. The
remark is a widget (`claude_hook_gate_code_review_widget`) drawn plain by `widget_plain`,
so the gate carries no escape sequences of its own.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_code_review_test.py
CLAUDE_GATE_CODE_REVIEW_PASS=1 python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_code_review.py < event.json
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
`… and N more`), and asks what to check for the touched functionality. Items 1–6 cover:
1. smeared functionality; 2. DDD/SOLID/GRASP and names; 3. dead code left by the edit;
4. current documentation; 5. spelling; 6. overengineering. The remark ends with the instruction to give
a verdict on every item and the line `release: CLAUDE_GATE_CODE_REVIEW_PASS=1.`

⚠ The gate runs no checks. The mechanical rules (lekalo14, names, layers, Cyrillic) are
checked once, before the tests of a landing ([`deploy_ship.md`](../guide/deploy_ship.md)); a
hook that repeated them would slow every edit down and answer twice. The gate does not judge
either: it lists the files, the questions and the commands `code_.code_impact`,
`code_.code_import`, `code_.code_dead`, `commit_.commit_scope` and
`dictionary_spell_check_ru`, and the editor decides.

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
page          6b4c8bf5
claude_hook_gate_code_review b69671eb
-->
