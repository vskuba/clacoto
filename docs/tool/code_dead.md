# Tool dead — names that are defined but nobody reads them

> `src/clacoto/code_/code_dead.py`: walks the tree, takes module-level definitions and asks
> each one — does the name occur anywhere besides its own definition. Three verdicts,
> and only one of them is about deletion.

    PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_dead .clacoto
    PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_dead . --private   # common-layer mode
    PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_dead .clacoto --only dead

The exit code — the number of names with the `dead` verdict.

## 1. Why

Dead code does not stop work — it stops **reading**. A function with a docstring
promising "one name spelling for three places" looks part of the device, and the
next reader builds a reasoning on it; and it has no callers at all.

Two cases in one session, both found by hand and by accident:

| Name | What the docstring promised | How it really was |
|-----|----------------------|------------------------|
| `_history_text` | chat assembly for the prompt | a remnant of a removed history mechanism |
| `mail_agent_name` | one agent-name spelling for three places | `_agent_id` nearby built the name itself |

You do not look for this by eye: there are hundreds of names in a project. `grep` answers, but you must ask it
about each name separately.

## 2. ⚠⚠ Usage is searched by text, not by a call graph

A call graph would be more exact and would turn out unusable. In a live project:

- **476** references through `getattr` / `setattr`;
- tests substitute even private names with a string —
  `monkeypatch.setattr(answer, '_agent_ask', _ask)`.

A graph would call such things dead, and that is exactly the place where the name is obliged to match.
So the question is phrased differently: **does the name occur anywhere besides its own
definition** — across all layers, as in `code_impact`.

## 3. ⚠⚠ We judge a subdirectory, we search the whole repository

The main thing in the device, and its price is measured. When searching inside `src` (the old layout; now it is `.clacoto/tools/`), out of 206 finds
**48 turned out false**: the callers lay in `tests/`, in `main_uvicorn.py` and in docs —
where the walk did not go.

    judge   →  what you named (`.clacoto`, a file, a directory)
    search  →  the whole repository it lies in

⚠ The repository root is searched by `.git` up the tree, and its **existence**
is checked, not "is it a directory": a submodule's `.git` is a file with a link.
Otherwise the walk would go into the parent project, and the library would be judged together with it.

## 4. ⚠⚠ Comments and docstrings are struck out, prose is not

Otherwise dead hides behind mentioning itself: `_number_check` in the same file had a
comment "the server decides (`_number_check`)" — that alone would have sufficed for the name
to pass as alive. Striking out is handled by the ready `tests_guard_code` (python, by parsing) and
`tests_guard_text` (everything else, by striking out).

⚠⚠ But `.md` and `.txt` are not struck out **at all**, and this is no concession: in markdown `#`
is a heading, i.e. content, and a stripper takes it for a comment and removes the
line entirely. A name standing in a topic's heading vanished from sight, and the "doc
only" verdict could not happen in principle.

## 5. ⚠⚠ What a framework calls itself is not dead

A `@router.get` handler, a fixture, a test, `main`, `__init__` are called **not by name**:
FastAPI, pytest, the shell take them. A live project has 176 such handlers.

⚠⚠ The signs are compared with `ast.unparse`, i.e. with the **source form** of the decorator, not with
`ast.dump`. In a dump `@router.get('/x')` looks like
`Attribute(value=Name(id='router'…), attr='get'…)` — the substring `router.` is not there at all,
and the first version filtered out not a single handler, although the list of signs was right.

## 6. ⚠⚠ In the common layer public names cannot be judged

`clacoto` is connected by submodule into several projects, and its functions are called
**from there**. "No call here" for a layer's public name means nothing.

Hence `--private`: in a project judge everything, in a library — only private ones. The mode
is chosen by a word, not guessed: to err means to suggest deleting someone else's
working entry.

## 7. Three verdicts

| Verdict | What it means | What to do |
|---------|------------|------------|
| `dead` | occurs nowhere else | delete |
| `tests only` | the code lives for its own test | decide whether it is needed together with the test |
| `docs only` | the doc mentions it, the code does not call it | doc and code diverged |

⚠ These are **candidates**. A name can arrive from the database, from a neighbor's workflow or from a template
outside the tree — a human decides.

## 8. What the tool does not see

- **class methods** — only module-level names are judged: a method implementing a
  protocol is called through the base, and by name you will not find it;
- **a name defined twice** (an override, a `try/except ImportError` branch) —
  which of the two is dead is not a counter's question;
- module state (`pool`, `logger`) — of assignments only `UPPER_CASE` are taken.

## 9. Measurements

| Tree | Time | Found |
|--------|-------|---------|
| ExampleAi, `.clacoto` | 0.5 s | 159 `dead`, 38 other verdicts |
| Clacoto, `--private` | 0.6 s | 2 |

⚠ 159 finds in a live project is an accumulated debt, not one day's breakage, and you cannot dump
it on every deploy. So in `deploy_precheck` the selection is **double**:

    defined in a departing file  →  the edit brought in dead code
    mentioned in removed lines   →  the edit removed the last caller

The second half resolves that objection because of which the check was at first not turned
on: removing the last call in file `A`, you make a function in file `B` dead — a file the edit
did not touch — and that is the most frequent way to bring in dead code. The words of removed lines
are taken from `git diff -U0`, the words of added ones are subtracted (a function's move within a file
is not a find).

⚠ The level — `glance`: it does not hold a deploy. A one-off walk of the whole debt —
`python3 -m clacoto.code_.code_dead .clacoto`.

## 10. Adjacent

- `code_impact.md` — the reverse question: where does **one** named name occur
- `tool/tool_find.md` — searching a tool by intention
- `tool/deploy_integrate.md` § 14 — the gates before a commit and a deploy
- `rule/code.md` — the rule about searching for a ready one before writing your own