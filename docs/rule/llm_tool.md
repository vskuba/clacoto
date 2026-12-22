# Tool Rules — auto-discoverable tools for an LLM

> A tool is an ordinary function in a special branch of code. Its **docstring is a contract for
> the LLM**, not a comment for a human. Errors are returned, not thrown.
>
> There are two layers of reusable code: tools know the project and are visible to the LLM, common libraries
> are portable and invisible. **The universal is written into a library, not into the tools' branch**
> (§1) — otherwise a neighboring project will write the same thing anew.
>
> ⚠ This page is the contract of **DB-registry tools** — functions the scenario engine discovers
> and calls. The module tools of `src/clacoto/**` and `.clacoto/tools/**` — the synchronous modules
> run by `cct` / `python -m` — follow the one pattern in `docs/rule/tool_pattern.md`, checked by
> `cct code_.code_lint`; nothing here asks those modules to be async or dict-returning.

## 1. Where to write: two layers of reusable code

Before writing a function, decide which layer it goes into. There are two layers, and in conversation
both are called tools — but they are built differently, and a layer mistake is expensive.

| | Tools | Common libraries |
|---|---|---|
| Where | the tools' branch (`<root>/tool/**`) | the projects' common module (here — `.clacoto/core/`) |
| Tied to the project | **yes**: they know its tables, roles, logic | **no**: they know nothing about a project |
| Does the LLM see it | **yes**, it chooses by the docstring | **no**, it is an ordinary import |
| A registry in the DB | is built automatically | is not built |
| Who calls it | the scenario engine and agents | the project's code, tools included |
| Git | part of the project's repository | usually a separate repository (a submodule) |

Below, "a tool" means the first one — what the LLM sees: the other sections are about
the contract, the docstring, and the registry and apply only to it. What already lies in the common layer and how to
handle it — `guide/clacoto.md`.

**Before writing into either layer — list what exists.** An `ls` over the common library's packages
and the candidates' docstrings are cheaper than a self-made analog: half of the code people
write by hand (walking devices, snapshots, waking the screen, a search over a dump) already lies
in the library, works, and has a CLI.

**The dependency is one-way: tools use libraries, the reverse — never.**
By an ordinary import, without wrappers:

```python
from mysql_.mysql_ import mysql_get_db_async     # a common library
from logging_.logging_ import logger_info


async def fact_collection_add(name: str) -> dict:
    """A project's tool — knows its tables, uses the common access to the database."""
    async with mysql_get_db_async() as db:
        ...
```

### The universal — into the common library

**The rule: you wrote code another project would find useful — it belongs in the common
library, not in the tools' branch.** The signs of such code:

- it does not mention the tables, roles, states, and concepts of a specific project;
- it solves a task entirely on its own: parsing a format, working with a storage, time,
  a queue, a wrapper over an external API;
- it is explainable without the project's context — "a Redis client", not "the pipeline's task queue".

A mixed case is split: the common part leaves into the library, the project part stays
a tool and imports it. A tool thereby thins down to its meaning — what exactly
it does **in this** project.

The reverse rule is stricter: **the common library must have no knowledge of a project.** It
leaves into all the projects that connect it, and one project detail makes it
unportable for all the rest.

### What the layers cannot do

- **A function in the common library will not become a tool.** The auto-discovery scans only
  the tools' branch; a function put into a library will not get into the registry and the LLM will not
  see it, however correct a docstring you write for it.
- **An edit of a library is an edit of someone else's repository.** It will arrive into all the projects at once, and
  their suites are not run here. Changing signatures and names — carefully: the neighbors will break
  silently. A commit into the library is separate, the submodule pointer is updated deliberately.
- **Project logic in the tools' branch is the norm, ordinary business logic — is not.** Everything
  that lies in the branch becomes a tool automatically and gets into the LLM's choice.

## 2. Requirements to a function

1. **Place** — only in the tools' branch (`<root>/tool/**`). Everything put there
  becomes a tool automatically; ordinary business logic cannot be kept there.
2. **Asynchronous** — the engine calls tools in a common event loop.
3. **The name is unique globally**, not inside a file or a category (see section 4).
4. **Type annotations on all parameters** — the schema the LLM sees is built by them.
   A parameter without an annotation turns into "a string of unknown purpose".
5. **Default values** on all optional parameters.
6. **Returns a `dict`** — always a dictionary, even if the result is one value.
7. **Does not throw exceptions outward.** An error is part of the result:
   ```python
   return {"success": False, "error": "a clear description"}
   ```
   The reason: an exception cuts the scenario's execution, and the LLM must have the chance
   to read the error and try differently.
8. **Idempotency where possible.** An LLM repeats calls: on a timeout, on an
   unclear answer, just "just in case".
9. **No side effects that are not described in the docstring.** If a function deletes something
   or sends something outward — that is the description's first line.

## 3. The docstring is a contract

A docstring lands in the prompt. It is documentation and a specification at once:

```python
async def <domain>_<action>(target: str, limit: int = 10) -> dict:
    """
    One line: what the tool does and when to choose it.

    Args:
        target: what is processed — in terms understandable without reading the code
        limit: how many elements to return at most (10 by default)

    Returns:
        success: whether it was possible to execute
        items: the found elements
        error: an error's description, if success = false
    """
```

- **The first line is the choice criterion.** An LLM chooses a tool by it. "Processes
  data" does not help choose; "Searches a user by email" helps.
- **`Args:` is not a retelling of a parameter's name**, but its meaning and allowed values.
- **`Returns:` is parsed into a list of output keys** — what is listed there
  becomes available further in the scenario. A key that is not in the docstring is invisible,
  even if the function returns it.
- Describe **limits**: limits, formats, what will happen when data are absent.

## 4. Auto-discovery

A typical mechanism: walking the files of the tools' branch, parsing the syntax tree
(without an import — an import executes code and demands all dependencies), extracting public
functions, their signatures, and docstrings, synchronizing into the registry (a DB table).

The practical consequences:

- the registry is **a derivative of the code**, it is not edited by hand (edits get overwritten)
- the registry does not get into a seed (see `rule/backup.md`)
- a function deleted from the code must **disappear or be marked inactive** at synchronization,
  otherwise the LLM keeps calling something nonexistent
- synchronization starts at boot and/or manually; after an edit of a tool it must be
  run, otherwise the changes are not visible to the engine

## 5. A name's uniqueness

> ⚠️ If a tool's name is stored in a column with a unique index and a length limit,
> **two tools with a matching prefix will collapse** — and synchronization may
> trim/overwrite the records. The symptom is disproportionately scary: part of the registry
> disappears.

The rule: names shorter than the column's limit and differing at the beginning, not at the end.
The prefix rule from `rule/code.md` works here too — and it is what gives the distinctness.

## 6. Coercion of types

Parameters arrive from an LLM and from a scenario's definition **as strings**. The engine coerces them to
the annotated types. Hence:

- a `bool` from a string — a comparison with a set of true values, not `bool("false")`
  (a non-empty string is always true)
- an empty string for a number — that is "not set", not `0`
- **a "the value is set" check through "truthiness" breaks on `0`, `""`, `False`, `[]`.**
  You must tell "not passed" from "passed empty" explicitly (`is None`)
- pass complex structures as a JSON string with an explicit parse inside the function

## 7. A new tool's checklist

1. **The layer is chosen deliberately** (§1): the universal part — into the common library, the project part —
   into the tools' branch. The mixed one is split.
2. The file — in the tools' branch, a name by the prefix rule.
3. The function is asynchronous, all parameters are annotated, the optional ones — with defaults.
4. The docstring: the first line = a choice criterion; `Args:` with meaning; `Returns:` with all the
   keys that are needed further.
5. The return — a `dict`; errors — `{"success": False, "error": ...}` without exceptions.
6. The registry's synchronization was done; the tool appeared and the parameters were parsed correctly.
7. The call was verified manually with a valid and with a knowingly bad input.
8. Dangerous actions (deletion, sending outward, spending money) — are named explicitly in the docstring
   and where possible demand confirmation.

## Pitfalls

1. **Business logic in the tools' branch** — becomes a tool and is offered to the LLM
2. **A key is not described in `Returns:`** — unavailable in a scenario, "the tool returned nothing"
3. **An exception instead of a `{"success": False}`** — a scenario's break instead of handling
4. **The synchronization is forgotten** — the edit is not visible to the engine
5. **A name collision** — part of the registry disappears
6. **A "is set" check through truthiness** — a `0` and a `""` count as absent
7. **A docstring's blurred first line** — the LLM chooses the wrong tool
8. **Universal code settled in the tools' branch** — a neighboring project writes it anew
9. **A function is put into the common library counting on the LLM** — it will not get into the registry, nobody
   searches it there
10. **A project detail leaked into the common library** — it stopped being
   portable, and the other projects are the ones to learn about it
11. **A self-made analog of a function that already exists in the common layer** — the same thing lies
   in two places and lives its own life in both; before an edit — an `ls` of packages and docstrings

## Renaming a tool touches the database

A tool's function name is a key in the registry (`tool` in the DB) and in the workflow steps
that call it by name. You renamed the function — the `tool_name` changed, and everything that called
the old name will stop working.

An edit of code is thereby reversible, an edit of the database is not, and the database is common to all the deployments.
Therefore: we put SQL as **a migration** and do not apply it in the course of work — it will arrive
together with the branch and apply itself at start. The details — `rule/database.md`, the section
"Changing data from a task".
