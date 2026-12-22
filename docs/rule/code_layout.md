# Code Layout — privates at the bottom, the hook at the very end

> A private function is named by meaning, not by the file's prefix, and all privates stand
> below all publics. The `__main__` guard is the very last line of the file.

Search: private functions below public ones, where to put a private helper, __main__ hook last line, move privates to the bottom

## 1. Private functions: a name by meaning, a place at the end of the file

The prefix rule ([code](code.md) §2.2) **does not apply** to private functions (`_prefix`) —
they are named by meaning:

```python
def _where_build(table_name: str, criteria: dict) -> tuple:
    ...

def _row_json_safe(row: dict) -> dict:
    ...
```

A prefix on a private function is not a mistake, but not a requirement either.

**The place is strictly fixed: all privates — below all publics, at the end of the file.**
The `__main__` guard, when the module is runnable, is the very last line — and the whole
layout is what `code_lint --fix` moves for you ([tool pattern](pattern_tool.md)).

```python
# ── public API of the module ──

async def task_state_get(task_id: int) -> dict:
    ...

async def task_state_plan_save(task_id: int, plan_json: str) -> None:
    ...


# ── implementation details ──

def _where_build(table_name: str, criteria: dict) -> tuple:
    ...
```

The reason is the reading order: a file is opened to understand **what** the module can do,
not how it does it. The rule extends to edits too: you see a private above a public — move
it down, even if you changed something else in the file.

## 2. The `__main__` hook — the very last line of the file

```python
if __name__ == "__main__":
    main()
```

Someone who clicked through the CLI reads the file already assembled in full, and the hook
must stand **below the private functions, at the end**: put in the middle (right after
`main`, before the private part) it gives a module that imports fine, and tests in the same
process pass, while a call through the CLI falls on `NameError` — at launch time `main()`
does not yet have the definitions of the lower privates.

Both this and the order of definitions are checked by `code_.code_lint`:

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_lint .clacoto/
```

⚠ It sees what a `grep` recipe does not: classes, methods inside a class and a hook out of
place. The last one is exactly what costs a `NameError` when launched through the CLI —
while the tests stay green, because the module imports fine.

Order findings: run `code_lint --fix` — it moves the offending private definitions below
the last public one and the `__main__` hook to the very end, whole blocks with their leading
comments and decorators (`--fix --dry` shows the diff without writing). A private needed at
definition time of something above its new place — a decorator, a default argument, a base
class, a class attribute, a module-level call — is refused with `manual: <reason>` and left
untouched: that move is a human decision.

⚠ A private **constant** in the header is not considered a violation: it is declared before
whoever reads it, and its place is there. The private part is opened only by a definition —
`def` or `class`. Without this caveat the check would flag every private constant in a
header.

## 3. Why

A reader opens the file for its public surface; privates below it and the guard last keep the entry point visible.

## 4. Example

❌ `if __name__ == '__main__':` above `_helper()`.
✅ Public function first, then `_helper()`, then the `__main__` guard as the last block.
