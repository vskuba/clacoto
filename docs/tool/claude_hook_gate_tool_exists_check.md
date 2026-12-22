# The code-writing gate — first look whether this is already in the common layer

> It works as a Claude Code hook on `Write`/`Edit`, shared across all projects. It sees the text
> that is about to be written, looks for craft signs in it (`tool_instead`) and, if it
> found any, **cancels the write once**, showing what already does this.

Search: code writing gate, duplicate check before writing, tool instead checkpoint, layer already has a tool

## 1. Why a gate when there is search

Search by intention has existed long, stands as the first rule in `CLAUDE.md` and works
for a second and a half. Still, in one session five own wrappers were written over ready
ones — each was found by search as the first line. The rule did not work not because
it is unclear, but because **calling the search must be remembered**, and the one writing code is busy
with something else at that moment. Hence the gate: it does not ask to remember, it stands in the path.

## 2. It cancels once, does not hold

     first attempt  → cancel + the list of candidates
     second attempt → let through

A gate that always cancels is a gate that will be removed: one does have to write. Its task is
not to forbid one's own, but not to let it be written **without looking**. Looked and decided it is not
the one (half of the "not the ones" turn out to be the ones — but not all) — write.
The memory of what was shown lives a day and lies outside the projects (`~/.cache/claude_hook_gate_tool_exists_check_seen.json`);
forgetting to write a nitpick inside the check itself — means standing to the death.

## 3. What the gate does not do

- **does not look at the common layer or at its own home** — there the signs are listed as a sign
  list, and the gate would cancel its own repair (verified at a dear price: the very
  first write of this file in the new place was cancelled by itself). Blindness to home is taken
  from `__file__`, not as a string: wherever the gate is put, it must be blind to itself;
- **does not look at prose** — `.md`, `.txt`, `.json`, `.html`: a sign in a documentation
  text means nothing, and gives as much noise;
- **does not decide whether it is duplication** — `tool_instead` gives **candidates**;
  a person or an agent looks, the gate only ensures that they do look;
- **at `Edit` it looks at the new piece**, not the whole file: a sign from existing code
  would cancel an edit of any line in a file written long ago.

## 4. Rakes

1. **The memory's path is taken at call time, not declaration**: a file bound as an argument
   cannot be substituted in a test, and the check would run into the owner's live memory
2. **An episode closed — the memory is cleaned out** (`forget` at "no signs"): if the signs
   return tomorrow — the gate will cancel once again, not stay silent by yesterday's memory
3. **Under a foreign harness cancellation also works**: `PreToolUse` with code `2` quells the call
   there and there; only the tool name differs — `write`/`edit` lowercase, caught by
   `claude_hook_is_tool`, the search over the repository stays the same

## 5. How to check

```bash
python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_tool_exists_check_test.py
```