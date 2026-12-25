# Code Reuse — look for something ready first

> Before writing a function, a file or a namespace, ask in words whether the common layer
> already has such a thing. A reminder that depends on memory does not work; a gate and a
> code-mark search back the rule.

Search: search before writing a function, reuse a tool from the common layer, tool_instead marks, gate cancels the write once

## 1. Look for something ready

**Before writing a function, a file or a namespace — ask in words whether the common layer
already has such a thing.** Everything else is about how to name and place new code; this
step decides whether it will appear at all.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "take a phone screenshot"    # from clacoto
PYTHONPATH=.clacoto/core python3 -m clacoto.tool_.tool_find "parse json" # from a project: the layer sits as a submodule
```

A second and a half: the inventory is built by walking the tree, there is no index on disk —
there is nothing to go stale. The answer comes in two kinds: 🔧 a function says "what does
this", 📄 a documentation topic — "how it is arranged and what people already tripped
over". People usually go looking for the second, but call up the first.

The search is **lexical**, and this dictates how to ask: one short intent with a word from
the inventory ("commit-message", not "check the commit message") — two noisy words already
smear the ranking. Words gave nothing — `--map` shows a map of namespaces and topics, then
follow the map. Details — [tool find](../tool/tool_find.md).

The second variant of an already existing function is written usually not out of laziness,
but because the first one was **not found**: the layer has no registry and no entry point.

### 1.1 The rule is backed by a gate — from memory it did not work

The rule lives in this page and in each project's `CLAUDE.md`, and memory does not hold it:
without the gate people write their own wrapper over `ssh` to prod
(`clacoto_tools/ssh_/ssh_x.py`), their own one-off database query
(`clacoto_tools/mysql_/mysql_query.py`), their own search of Cyrillic in names
(`src/clacoto/code_/code_cyrillic.py`), their own migration rehearsal
(`clacoto_tools/mysql_/mysql_rehearse.py`) and their own page snapshot
(`clacoto_tools/web_/web_drive_page.py`). Meanwhile the search finds each of them **on the
first line** under any phrasing — it simply is not called.

The reason is not that the rule is unclear, but in its device: **you must remember to call
the search**, and the one writing code is at that moment busy with something else. A
reminder that depends on the memory of the person it addresses does not work — and will not
start working, however many times you repeat it.

That is why the check sits in mechanics, not in memory, via two entrances:

| Entrance | When | What it does |
|------|-------|------------|
| `src/clacoto/tool_/tool_instead.py` | by hand, on finished text | searches by **craft marks** (`docker exec … mysqldump`, `playwright`, `ssh … bash -s`), not by the task's words |
| `src/clacoto/hook_/claude_hook/gate/claude_hook_gate_tool_exists_check.py` | `PreToolUse` hook on `Write`/`Edit` | **cancels the write once**, showing the candidates |

The difference from `tool_find` is fundamental: to it you must say in words what you want —
that is, you must already have decided what you are searching for. `tool_instead` takes
**the code itself**: there are no task words in the script, there are commands and calls,
and by them the topic is recognized without any intent involved.

⚠ The gate cancels the write **once**: the second attempt at the same file passes. Its task
is not to forbid the new one, but to keep it from being written without looking. A gate that
always cancels would be switched off by lunchtime, since writing has to happen.

⚠ Something similar was found but is "not it" — **read the docstring in full** before
writing a second one next to it: half of the "not its" turn out to be the very ones.

⚠⚠ An empty `tool_instead` answer does not mean "there is nothing ready" — it means the mark
is not in the list. The list is extended exactly when `tool_find` found something by words
and the gate stayed silent: `python3 -m clacoto.tool_.tool_instead --marks` shows where each
mark leads.

## 2. Why

A duplicate in a project drifts from the shared layer; a search and a gate stop the copy before it is written.

## 3. Example

❌ Writing a new `text_cyrillic_has` helper in a project.
✅ `cct find "check cyrillic"` finds the layer tool, and the gate cancels the write.
