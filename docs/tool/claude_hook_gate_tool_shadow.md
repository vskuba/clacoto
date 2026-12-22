# claude_hook_gate_tool_shadow — the hidden twin of a same-named file

> Checkpoint on the same-named files: what a merge of packages cannot decide. A `PreToolUse` hook on
> `Write`/`Edit`/`MultiEdit`/`NotebookEdit`, standing in front of the write of exactly such a file.

Search: hidden twin file, same-named package merge, tool shadow checkpoint, shadowed module never imported

Same-named packages of the project and the common layer merge into one — the modules of both floors
become visible. But the merge never decides **which copy of the same-named file wins**: the earlier
floor simply wins, and the second copy is never imported. The checkpoint shows the hidden twin and
**cancels the write once** — like its siblings, `claude_hook_gate_tool_exists_check` above all.

## 1. The two facts it reports, and only these

1. The same-named `.py` already lives in a same-named package of another floor — one of the two
   copies will never run;
2. The package's `__init__.py` is being created where another floor has a **living** `__init__.py`
   with code — after this write that code never runs again.

## 2. ⚠ It cancels once, it does not hold

Same law as everywhere: the first attempt is cancelled with the twins shown, the second passes. The
check often has a right answer (rename, fold the code into the visible copy, move the package into
its own namespace), but the one writing sees more than the file tree — and a checkpoint that stops a
deliberate person forever gets switched off by the deliberate person. The valve —
`CLAUDE_GATE_TOOL_SHADOW_PASS`.

## 3. What the checkpoint does not do

⚠ It does not look at prose (`.md`, `.json`): a same-named file there shadows nothing.

⚠⚠ It is blind to the common layer's own directories — same as the siblings: there the merge is by
design, and a gate on every layer edit is noise. The project floors and the project's own tools are
not blind — this is exactly where the checkpoint is meant to stand.

⚠ It does not look at the file's content — the fact is the file tree, not the text: a write of one
line into a twin's package already hides the twin. `Edit` of an existing twin is not asked about
either: only the moment of creation matters.

## 4. How to check

```bash
python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_tool_shadow_test.py
```