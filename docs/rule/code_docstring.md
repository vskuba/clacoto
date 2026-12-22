# Code Docstring — the search index over public functions

> A docstring is the only index over the public functions: its first line carries the
> words a caller searches by, its volume follows the function's complexity, and a rake gets
> a `⚠` block right there.

Search: what goes in a public docstring, first line of a docstring, warning block in a docstring, docstring length by complexity

## 1. Public function docstring

A docstring here is **the only index over four hundred-plus public functions**: there is
no shared registry and no entry point, a neighbor namespace is invisible until you look
into it. A duplicate appears when the description of the first function does not lead to it.

**A public function must have a docstring**; a private gets by with a comment when
non-obvious. And the docstring carries a `Search:` line — in every public function **and**
in the module docstring, both trees alike; the form is [English style](english_style.md) §3,
the rule and its check — [tool pattern](pattern_tool.md).

### 1.1 The first line — why to call it, not what is inside

It is read in place of the code and gets into the functions' catalog, so it carries the
words by which the function is **searched for** — the intent, not a retelling of the
signature.

```python
# ❌ — nobody searches by such words
"""Returns a Redis connection."""

# ✅ — the intent and the difference from the neighbor
"""Connect to Redis — one client per process, the address from settings."""
"""One request without a browser — the whole response as is."""
```

One sentence, without "This function" and "Returns an object of type". For `main` the first
line describes the CLI: `"""CLI: python3 -m clacoto_tools.image_.image_tone rows|band …"""`.

A CLI with subcommands is built on `ToolArgumentParser` (`from
clacoto_tools.cli_.cli_argparse import ToolArgumentParser`) — instead of argparse's dry
refusals it says `did you mean: <closest>` and itself accepts a name variant with `_`
instead of `-`; details — [cli argparse](../../clacoto-tools/docs/tool/cli_argparse.md).

### 1.2 Volume — by complexity, not by a single template

| Function | Is enough |
|---------|-----------|
| a trivial wrapper | the first line alone |
| with non-obvious parameters | + `Args:` |
| a tool with modes and formats | + `Returns:`, units of measure, defaults |

A mandatory `Args:` on a function without arguments produces water, and water in an index
is worse than emptiness: it matches any query.

### 1.3 The `⚠` block is mandatory when there are rakes

Rakes are recorded where you step on them — in the function's docstring, not only in
`docs/`:

| Rake | What to say |
|--------|-------------|
| a module singleton | state is shared across the whole process and outlives the call |
| an event-loop binding | the object does not survive a loop change |
| a lazy import of something heavy | `ModuleNotFoundError` will fly from the call, not from the import |
| a historical name outside [code](code.md) §2 | renaming will break neighbor projects |

```python
async def mysql_pool_get() -> Pool:
    """The shared database connection pool — one per process, created on first access.

    Returns:
        An aiomysql pool: 5–10 connections, autocommit, DictCursor.

    ⚠ The pool lives in a module variable and is bound to the event loop it was created in.
    Importing by the long form (`clacoto_tools.mysql_.mysql_`) will load the module a second time —
    and there will be two pools.
    """
```

A module as a whole is described not by a docstring but by a page in `docs/` —
[pattern docs text](pattern_docs_text.md) §4.

## 2. Example

❌ A public function with a one-line `"""Does the thing."""` and no warning for its rake.
✅ First line says why to call it, volume matches complexity, and a `⚠` block names the rake.
