# Code Rules — naming, placement, splitting, docstringing

> Mandatory rules for all code: a public function's name starts with the namespace
> of its file, private functions stand at the end of the file, files are split by responsibility.
> They apply to new files and to edits of existing ones alike.
>
> The splitting approach — **GRASP + DDD**: boundaries are cut along the subject, responsibility is put
> where the data for it lie, the same thing lives by one pattern, and mechanics do not stick out
> outward (§4).

## Core code-architecture rules

- Do not smear code, do not allow the same functionality in essence in different files.
  Functionality responsible for specific logic must be encapsulated.
- The main principles when writing code:
    - DDD (domain-driven design)
    - SOLID
    - GRASP (General Responsibility Assignment Software Patterns)

## First of all — look for something ready

**Before writing a function, a file or a namespace — ask in words whether the common layer already
has such a thing.** Everything below is about how to name and place new code; this step
decides whether it will appear at all.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "take a phone screenshot"    # from clacoto
PYTHONPATH=.clacoto/core python3 -m clacoto.tool_.tool_find "parse json" # from a project: the layer sits as a submodule
```

A second and a half: the inventory is built by walking the tree, there is no index on disk — there is
nothing to go stale. The answer comes in two kinds: 🔧 a function says "what does this", 📄 a documentation topic —
"how it is arranged and what people already tripped over". People usually go looking for the second, but call up the first.

The search is **lexical**, and this dictates how to ask: one short intent with a word from the
inventory ("commit-message", not "check the commit message") — two noisy words already
smear the ranking. Words gave nothing — `--map` shows a map of namespaces and
topics, then follow the map. Details — `tool/tool_find.md`.

The second variant of an already existing function is written usually not out of laziness, but because the first one
was **not found**: the layer has no registry and no entry point.

### ⚠⚠ The rule is backed by a gate — from memory it did not work

This rule stood here and in each project's `CLAUDE.md`. The measured outcome: in one
session, on top of ready code people wrote their own wrapper over `ssh` to prod (`clacoto_tools/ssh_/ssh_x.py`),
their own one-off database query (`clacoto_tools/mysql_/mysql_query.py`), their own search of Cyrillic in names
(`src/clacoto/code_/code_cyrillic.py`), their own migration rehearsal (`clacoto_tools/mysql_/mysql_rehearse.py`)
and their own page snapshot (`clacoto_tools/web_/web_drive_page.py`). Meanwhile the search found each of them
**on the first line** under any phrasing — it simply was not called.

The reason is not that the rule is unclear, but in its device: **you must remember to call the search**, and
the one writing code is at that moment busy with something else. A reminder that depends on the memory of the person
it addresses does not work — and will not start working, however many times you repeat it.

That is why the check moved from memory to mechanics, via two entrances:

| Entrance | When | What it does |
|------|-------|------------|
| `src/clacoto/tool_/tool_instead.py` | by hand, on finished text | searches by **craft marks** (`docker exec … mysqldump`, `playwright`, `ssh … bash -s`), not by the task's words |
| `claude_hook_gate_tool_exists_check.py` | `PreToolUse` hook on `Write`/`Edit` | **cancels the write once**, showing the candidates |

The difference from `tool_find` is fundamental: to it you must say in words what you want — that is,
you must already have decided what you are searching for. `tool_instead` takes **the code itself**: there are no task words
in the script, there are commands and calls, and by them the topic is recognized without any intent involved.

⚠ The gate cancels the write **once**: the second attempt at the same file passes. Its
task is not to forbid the new one, but to keep it from being written without looking. A gate that always cancels — will be
switched off by lunchtime, since writing has to happen.

⚠ Something similar was found but is "not it" — **read the docstring in full** before writing
a second one next to it: half of the "not its" turn out to be the very ones.

⚠⚠ An empty `tool_instead` answer does not mean "there is nothing ready" — it means the mark is not in the list.
The list is extended exactly when `tool_find` found something by words and the gate stayed silent:
`python3 -m clacoto.tool_.tool_instead --marks` shows where each mark leads.

## 0. Before creating a new file — look at the neighbors

**Always open the target folder and repeat its naming template.** Once nothing ready was found —
this is the first action, before writing any code.

```
<domain>/
    task_agent.py
    task_claim.py
    task_pipeline.py
    task_state.py
```

Templates are read from what already exists:

- `task_<object>.py` → functions `task_<object>_<action>()`
- `task_<object>_<object>.py` → functions `task_<object>_<object>_<action>()`

A file's name carries only objects; the action appears in the function's name (§1).

Typical mistakes — the reverse word order and an action in the file's name:

- `bug_task.py` ❌ — does not continue the existing `task_*` template
- `task_bug_create.py` ❌ — an action in the file's name
- `task_bug.py` ✅ → `task_bug_create()`

```bash
ls <dir>/*.py                                              # which files already exist
grep -oP '^async def \K[a-z_0-9]+' <dir>/*.py | sort -u    # which prefixes are already in use
```

### 0.1 Before the neighbors' template — the folder: a namespace is named by its subject

Before looking at the neighbors' templates, answer in one line **what** this module is about —
the folder is named by that subject. "I call it by hand from the CLI" is not a subject: by that feature
everything around looks like a tool, and by it you can dump anything anywhere. In `tool_` live
tools that speak about the layer itself: the inventory `tool_find`, the proofreader `tool_typo`, the order `code_order`.
A file-integrity check speaks about the file — so its place is
`clacoto_tools/file_/file_check.py`, not `src/clacoto/tool_/tool_intact.py`.

The feature of a mistake: the folder was chosen by who calls, not by what the function
returns (`{'intact', 'bytes'}` with words about the file — means the subject is "file").

## 1. Name: a chain of objects, then an action; the prefix = the file's namespace

### Name grammar — one for files, functions and folders

A name is built from two parts, **strictly in this order**:

```
object [_object …] [_action]
```

**An object** is a namespace: a short name of the functional area the file's code belongs
to. Almost always one word: `tool`, `http`, `log`, `mysql`. By a single object word it is already
clear which area is meant.

**The chain can hold many objects** — namespaces nest into each other, from general to specific.
The first word is the main area, each next one narrows it into a sub-area, a group inside it:

| Name | Reads as |
|-----|--------------|
| `log_json`, `log_xml` | log → in json / xml format |
| `http_log` | http → its log |
| `http_log_json` | http → log → in json |

**An action** is a verb performed on an object: `get`, `set`, `copy`, `save`, `write`,
`open`. It stands **only at the end** of the chain:

| Name | Object | Action |
|-----|--------|----------|
| `log_save` | `log` | `save` |
| `http_open` | `http` | `open` |
| `http_log_json_open` | `http` → `log` → `json` | `open` |

Rules:

1. **The chain of objects is of any length**, ending with an action or with just an object:
   `http_log_json` (a file, a module about an object) and `http_log_json_open` (an action function)
   — both are correct.
2. **An action before an object is forbidden.** A verb as the first word breaks the namespace:
   the name stops telling which area the code belongs to, and neighbors by area
   scatter along the alphabet.

   | ❌ | ✅ |
   |----|----|
   | `save_log` | `log_save` |
   | `open_http` | `http_open` |
   | `get_user_by_id` | `user_get_by_id` |

3. **Object order — from general to specific**: the main area first. `http_log` —
   the http client's log in the `http` area; `log_http` — an http format in the `log` area. These are
   different things, and the choice is made by the area the file lies in (§0.1), not by euphony.
4. **⚠⚠ A file's name never carries actions — only objects.** An action is written
   only in a function's name. The file names the subject, and the file's functions continue its name
   with their actions: `http/http_log_json.py` → `http_log_json_open()`,
   `http_log_json_write()`. A module about exactly one action is still named by an object:
   `mysql_seed.py` → `mysql_seed_up()`, not `mysql_seed_up.py`.

   | ❌ file | ✅ file → function |
   |---------|-------------------|
   | `task_bug_create.py` | `task_bug.py` → `task_bug_create()` |
   | `mysql_migration_up.py` | `mysql_migration.py` → `mysql_migration_up()` |
   | `log_save.py` | `log.py` → `log_save()` |

   Words that can be both a subject and a verb (`record`, `query`, `scan`, `watch`,
   `trace`, `mask`) are settled by the question **"what is the file about — or what does it do?"**:
   a scenario's recording, a query, a scan report — a subject, fit for a file's name; "run",
   "check", "apply" (`run`, `check`, `up`) — actions, their place is in a function.
5. **A folder is also only an object**, a folder name never carries an action (`http/log/`, not
   `http/log_save/`). When an object becomes a folder — §1.1.
6. An action can carry its own qualifier — it is part of the action, not a new object:
   `fact_collection_remove_by()`, `mysql_find_by()`.

Private functions (§3) do not have to repeat the prefix, but they keep the "object → action"
order too: `_where_build`, `_row_json_safe`, not `_build_where`.

### Public-function prefix = the file's namespace

Namespace — the "folder + file name" path. All public functions of the file start with it.

```
<root>/tool/fact/fact_collection_.py  ->  fact_collection_add()
                                           fact_collection_remove_by()

<root>/ai/ai_llm.py                   ->  ai_llm_node_get()
                                           ai_llm_image_generate()
```

**A trailing underscore in a file's name is not part of the prefix** — it is placed only
so as not to clash with a package or a built-in module's name:

| File | Prefix |
|------|---------|
| `fact_collection_.py` | `fact_collection_` |
| `mysql_.py` | `mysql_` → `mysql_find_by()` |
| `queue_.py` | `queue_` → `queue_get()` |

**One function named by the file's name already observes the rule**, if the file's name is an
object: the chain may end with an object (the grammar above), and the function repeats the file's
name without a suffix:

| File | Function | Why it is allowed |
|------|---------|------------------|
| `web_screenshot.py` | `web_screenshot()` | a screenshot is the subject, the function returns it |
| ❌ `mysql_seed_up.py` | `mysql_seed_up()` | `up` is an action: the file is `mysql_seed.py` |

A module for **a single action** is named by an object, and the action moves into the function:
`mysql_seed.py` → `mysql_seed_up()`, `task_bug.py` → `task_bug_create()`. The condition
"function = file name" has exactly one clause: **the public function in the file is one**. Once a
second appears — the prefix is mandatory for both, the first included.

⚠ The layer still has files with an action in their name (`mysql_migration_up.py`,
`browser_scenario_run.py`, `deploy_wait.py`, …) — they get renamed when they are being edited
anyway (§1.1, "What it costs"), not in a separate pass: renaming a module
breaks imports in every project. The validator keeps that promise literally: the name rules stop
only a file the change makes new, and list the old names as debt with `--full`
(`code_lint`, `docs/rule/pattern_tool.md`).

Separately about tools (`<root>/tool/**`): there a function's name is also a key in the tools
registry, and workflow steps call them by it. Renaming such a function changes
the contract and requires re-synchronizing the registry on all installations, including prod —
a reason not to touch them without need, not merely a style question.

The second exception — **scheduler entry points**: a script launched as a process
names its function `main()`. The logic still lives in the domain module and
obeys the rule completely.

### 1.1 Folders are chain objects; a subfolder when there are more than two leaf objects

**A folder is named by an object** — the same word standing in the name's chain. The root
object — a top-level folder (in `clacoto` with a trailing `_`, so as not to fight with
a package or a built-in module: `clacoto_tools/http_/`, `clacoto_tools/mysql_/`, §1).

**When a sub-object's folder is introduced** — two conditions at once:

1. the chain holds **three or more objects** (the action does not count):
   `http_log_json_open` — objects `http` → `log` → `json`, action `open`;
2. the sub-object has **more than two leaf objects** — three or more neighbors:
   `http_log_json`, `http_log_xml`, `http_log_csv`.

Then the sub-object gets a folder inside the root object's folder:

```
http/log/http_log_json.py   ->  http_log_json_open()
http/log/http_log_xml.py    ->  http_log_xml_open()
http/log/http_log_csv.py    ->  http_log_csv_open()
```

If at least one condition is not met — the file lies right in the root object's folder:

```
http/http_log_json.py       ->  http_log_json_open()     # log has only one leaf object so far
```

**⚠⚠ A file's name in a subfolder keeps the whole chain of objects** — `http/log/http_log_json.py`,
not `http/log/log_json.py`. The path adds a folder but does not shorten the name: the file's name and
the functions are self-sufficient. By the import, the traceback and `grep http_log_` the area is visible without
the path, and the function `http_log_json_open()` is named the same wherever the file lies —
moving into a subfolder does not change public function names.

The layer is already arranged this way:

```
clacoto_tools/comfyui_/trainer/comfyui_trainer_lora.py     clacoto_tools/comfyui_/trainer/comfyui_trainer_toolkit.py
clacoto_tools/mysql_/migration/mysql_migration_up.py       clacoto_tools/mysql_/migration/mysql_migration_seed.py
clacoto_tools/ai_/vision/ai_vision_json.py                  clacoto_tools/ai_/framework/ai_framework_manager.py
```

**The rule works at any level.** If an object inside a subfolder again has three or
more leaf objects with a chain of three or more — the next folder is introduced:
`http/log/json/http_log_json_stream.py`, `…_batch.py`, `…_line.py`.

⚠ Earlier this section prescribed the opposite — to hoist the common word into the path and **remove** it from the
name (`app/favorite/favorite_mail.py`). The rule was replaced: code laid out the
old way is renamed when it is being edited anyway (below), not in a separate pass.

#### Why "more than two", not "when it becomes many"

Two files with a common start are still a pair; a folder of two names nothing. A third
leaf object is already a group: the neighbors' names differ in the last word, and the eye looks for
the difference at the tail, having read the identical start for the third time. The threshold is stated as a number
on purpose: "when it becomes many" seems like the fifth file to the author, the third to the reader, and
in code review it seems so to nobody — there they discuss the edit, not the folder.

#### What it costs and when to pay

Moving a file into a subfolder changes the **import path** (function names — not, see ⚠⚠ above),
that is, it still touches the callers. In a shared library this is an edit to every project
at once (see "Edits here — edits for everyone"); in a project — imports across the code.

Hence the order:

- **a new group of files** — a subfolder right away, if it is already visible that there
  will be more than two leaf objects;
- **an existing group** — moves when it is being edited anyway, not in a separate
  pass "to tidy up": renaming for style costs conflicts in others' branches more than it delivers.

⚠ **One long file does not require a folder.** The feature is exactly **a group**: three or more
leaf objects of one sub-object. A lonely `http_log_json.py` has nowhere to move.

### 1.2 Names — Latin letters and English words only

**There is no Cyrillic in any name — nowhere, in any project.** A name is written with
Latin letters and English words, there are no other options:

| Where | Examples of names the rule covers |
|-----|---------------------------------------------------|
| Python | variables, functions, classes, methods, attributes, file and folder names, test names |
| MySQL | tables, columns, aliases, indexes, names in migrations, value-states (`status = 'new'`) |
| Data | dict and JSON keys, API fields, request parameters, `.env` and settings keys, artifact names on disk |

**There is one exception: explanations addressed to a human.** Docstrings, comments and
message text (log, error, CLI output) — in Russian, like all documentation here.
The rule is about names, not about the language of explanations: `raise ValueError("Данные пусты")` is the norm,
`данные_пусты = True` is not.

Python permits Cyrillic in names, so the ban rests not on syntax but on the fact that a name must be typed by hand:

- `pytest -k "приватные"` requires switching the keyboard layout mid-command, and the familiar
  selection by a Latin substring will not find such a name at all;
- `grep`, `git log -S` and editor search stop working from a single layout;
- in tracebacks and CI output mixed alphabets read worse, and look-alike glyphs
  (`с`/`c`, `р`/`p`, `о`/`o`) yield names distinguishable only byte-wise.

#### A database query is the same code

**A MySQL query obeys the rule in full**: the schema, the query and the values the code branches on.

```sql
-- ❌ the name needs quotes always, and `статус = 'новый'` arrives into the code as a comparison with Cyrillic
SELECT `имя`, `статус` FROM `заказы` WHERE `статус` = 'новый';

-- ✅
SELECT name, status FROM orders WHERE status = 'new';
```

The reasons are the same as for Python names, plus two of their own:

- **a column is a key in the code**: a query row returns `row["статус"]`, and
  Cyrillic from the schema spreads across the project's code, where nobody wrote it;
- **backticks stop being optional**: a name without them breaks in a dump,
  in `mysql_query`, in a migration and in any third-party client — and people forget them regularly.

⚠ **The rule does not touch string contents.** A user's name, an ad's text,
a comment in data — in any language: those are data, not names. The ban is on the schema,
the query and service values that have an `if` on them.

Transliteration does not bypass the ban: `test_nezakrytuyu_schit_ne_derzhit` reads as neither
Russian nor English. **A name is translated into words**, and the prefix comes from
the module under test — by which the selection also works:

```
test_подзадача_в_планировании_меняет_тип  ->  test_task_state_type_to_plan_covers_subtask
test_ответ_не_режется                     ->  test_task_log_shell_answer_kept_whole
test_всегда_думающей_ставим_минимум       ->  test_llm_reasoning_disable_falls_back_to_minimal
```

The rule did not appear out of thin air: over two days the tests accumulated 111 Cyrillic
names, and three files turned out mixed — both styles at once in one file.

## 2. Constants: UPPER_CASE with a namespace prefix

The namespace for a constant — the path from the code root to the file, separators `/` → `_`.

```python
# ❌ — without a prefix, can clash when imported from another module
MAX_ATTEMPTS = 3
BUG_SCAN_ENABLED = True

# ✅ — with a namespace prefix
PROJECT_TASK_BUG_SCAN_ENABLED = True   # from <root>/project/task/task_pipeline.py
AI_LLM_TIMEOUT = 120.0                 # from <root>/ai/ai_llm.py
```

Name breakdown: `<NAMESPACE>_<SUBSYSTEM>_<TYPE>` — the module's namespace, then the subsystem,
then the switch type (`ENABLED`, `LIMIT`, `TIMEOUT`, `MAX`).

Constants living inside a single file only are allowed without a prefix. **When in doubt the prefix is added:** an
overlong name is cheaper than a name clash.

## 3. Private functions: a name by meaning, a place at the end of the file

The prefix rule **does not apply** to private functions (`_prefix`) — they are named
by meaning:

```python
def _where_build(table_name: str, criteria: dict) -> tuple:
    ...

def _row_json_safe(row: dict) -> dict:
    ...
```

A prefix on a private function is not a mistake, but not a requirement either.

**The place is strictly fixed: all privates — below all publics, at the end of the file.**
The `__main__` guard, when the module is runnable, is the very last line — and the whole
layout is what `code_lint --fix` moves for you (`docs/rule/pattern_tool.md`).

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

The reason is the reading order: a file is opened to understand **what** the module can do, not how
it does it. The rule extends to edits too: you see a private above a public —
move it down, even if you changed something else in the file.

### The `__main__` hook — the very last line of the file

```python
if __name__ == "__main__":
    main()
```

Someone who clicked through the CLI reads the file already assembled in full, and the hook must stand
**below the private functions, at the end**: put in the middle (right after `main`, before
the private part) it gives a module that imports fine, and tests in the same process
pass, while a call through the CLI falls on `NameError` — at launch time `main()`
does not yet have the definitions of the lower privates.

Both this and the order of definitions are checked by `code_.code_lint`:

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_lint .clacoto/
```

⚠ It sees what the `grep` recipe from the "Quick checks" section does not: classes, methods
inside a class and a hook out of place. The last one is exactly what costs a `NameError` when
launched through the CLI — while the tests stay green, because the module imports fine.

Order findings: run `code_lint --fix` — it moves the offending private definitions below
the last public one and the `__main__` hook to the very end, whole blocks with their leading
comments and decorators (`--fix --dry` shows the diff without writing). A private needed at
definition time of something above its new place — a decorator, a default argument, a base
class, a class attribute, a module-level call — is refused with `manual: <reason>` and left
untouched: that move is a human decision.

⚠ A private **constant** in the header is not considered a violation: it is declared before
whoever reads it, and its place is there. The private part is opened only by a
definition — `def` or `class`. Without this caveat the check gave 43 files on the common layer, almost
all of them false.

## 4. One responsibility: split files, do not smear knowledge

One file — one responsibility. Instead of a fat module — a namespace directory with
several small files.

The guideline — **up to ~150–200 lines**. Exceeding it is not a crime in itself, but it is a signal
to check whether the file combines several responsibilities.

### The feature that it is time to split

The file does several different things. A typical breakdown of one module of ~370 lines:

| File | Responsibility |
|------|-----------------|
| `<domain>_pipeline.py` | the state machine |
| `<domain>_claim.py` | work capture, lock reclaiming |
| `<domain>_state.py` | writing states and history to the DB |
| `<domain>_plan.py` | data format (serialization) |
| `<domain>_agent.py` | executor roles |

Each file after the split gets **its own function prefix** per rule 1. The same goes for
HTTP routers: an entity's CRUD in one file, the pipeline/operations in a separate one.

### 4.1 The approach — GRASP + DDD

Splitting is not the goal in itself, otherwise instead of one fat file you get five thin ones with the
same confused knowledge. **The cut follows the subject (DDD), and responsibility goes where the data for it
already lie (GRASP).** What this means in edits here:

| Principle | How it looks in this code |
|---------|--------------------------|
| DDD: a module is named by its subject | the folder is named by what it is about, not by who calls it (§0.1) |
| DDD: one language | a word in a function's name — the same one by which the subject is named in the docstring and in conversation |
| DDD: a context boundary | project knowledge (tables, roles, states) does not move into the common layer — `rule/llm_tool.md`, §1 |
| GRASP: Information Expert | the one who has the data decides; dragging in others' innards to decide is the feature that responsibility lies in the wrong place |
| GRASP: High Cohesion | the file does one thing — §4 above |
| GRASP: Low Coupling | outward sticks the action, not the device — §4.3 |
| GRASP: Polymorphism / Indirection | a family of cases — a "name → class" registry, not an `if` branch (`rule/llm.md`, §1) |
| GRASP: Protected Variations | someone else's format, protocol, driver is closed by its own function: when they change — one place is edited |

The principle names are needed not for beauty but as a shared vocabulary in an argument about an edit:
"Information Expert is violated here" is shorter than "the function visits three other modules to
compute what one of them knows in full".

### 4.2 The same thing is done once — by a pattern

**Three places doing the same thing is not three functions, but one pattern with a point of difference.**
Code smeared over copies is not "slightly duplicated": an edit goes into one copy of three, and
from then on that is three different behaviors under one meaning. Copies drift silently — that is what makes
them dangerous.

```python
# ❌ — three almost identical functions, differing in one line
async def report_daily_send(chat_id: int) -> dict: ...     # collect → render → send
async def report_weekly_send(chat_id: int) -> dict: ...    # the same
async def report_monthly_send(chat_id: int) -> dict: ...   # the same

# ✅ — one skeleton, the difference as a parameter
async def report_send(chat_id: int, period: str = "daily") -> dict: ...
```

The threshold is the **rule of three**: two similar places are still a coincidence, the third — already a pattern. The number
is named for the same reason as "more than two" in §1.1: "when it looks similar" is not a feature —
to the author it looks similar at the fifth copy, to the reader at the second, and in an edit discussion — to nobody.

The rake we already stepped on: the ban on LLM reasoning lived as an `if` branch in a shared
function. The branch knew two services of three, and for models behind OpenRouter the setting
never arrived. The cure is not a fourth branch but a "prefix → class" registry, where a new
service = a file + a registry line (`rule/llm.md`, §1).

⚠ **Similar in shape is not always one in meaning.** The feature of a false merge: inside a common function an
`if mode == ...` appears, and the branches share not a single line. That means two
different responsibilities were glued, and now every edit to one touches the other. A false generalization is worse
than a duplicate: a duplicate is visible to the eye, while a glue pretends to be a pattern.

⚠ **A deliberate duplicate is explained right in the docstring** — otherwise the next reader will
"tidy it up" and get coupling where there was none. This is how it was done at `_image_stats`
in the font tools: the copy of statistics from `pdf_` was left deliberately so the two modules do
not know about each other, and the reason was recorded next to the code; the copy travelled out
with the package when it graduated into an extension plugin (`guide/ecosystem.md`).

⚠ The cost of merging **here** — an edit to all projects at once: deleting one of three public
functions means breaking whoever called exactly that one. The order is the same as in §1.1 — new
code is written as a pattern right away, existing code is merged when it is being edited anyway; extending
by a defaulted parameter is safe, removing a public name — is not.

### 4.3 The cell hides its mechanics

A module offers **actions** outward, not its device. Everything else is private at the end of
the file (§3), and this is not a matter of line order: every name sticking out
someone will import, and it stops being a detail that can be changed.

| What is not handed outward | Why |
|------------------|--------|
| a connection, a cursor, a session, a raw driver response | the caller starts closing, reopening and fixing them — the mechanics spread across the code |
| the order of steps ("first X, then Y") | the order is the module's knowledge; handed outward, it will be repeated by every caller in its own way |
| the format of someone else's API or file | it changes — N places get edited instead of one |
| a dictionary of internal state | editing a field breaks readers the module does not know about |

```python
# ❌ — the sequence is known by every caller, each in its own way
conn = <domain>_connect(); <domain>_auth(conn)
rows = <domain>_fetch(conn, query); <domain>_close(conn)

# ✅ — the sequence inside, outward — an action
rows = <domain>_fetch(query)
```

A check in one phrase: **the caller must be enough with the docstring's first line** (§7.1).
If reading the body was needed — mechanics stick out, not an action.

### 4.4 Features of smeared knowledge

| Symptom | What it means |
|---------|-----------------|
| one change requires edits in three files | the knowledge has no owner, it is smeared |
| a function pulls data from three other modules to decide | responsibility does not lie where the data are (Information Expert) |
| an `if` on a service name, type or mode in a shared function | instead of a branch — a registry or a strategy (§4.2) |
| copypaste with two words replaced | a missed parameter |
| callers repeat the same call chain | the order should live inside (§4.3) |
| the module has a dozen public names, and three actions | details were exposed outward |

The mechanical part of this is caught by the "functions with matching bodies" check in the
"Automatic checks" section.

### 4.5 Wrapping that outlived its reason (overengineering)

New code is rarely written "for growth" — its **edits** make it overcomplicated. There were
three implementations, two were removed — the abstraction stayed over one. There were two modes, nobody
turns the second one on anymore — the parameter and the branch under it live. The function was
renamed — the old name was left as a wrapper "just in case". Separately each trace is harmless and looks like
part of the design: the reader builds a reasoning on it ("there are apparently several
implementations here") and spends time on mechanics that are long gone.

That is why they look at **the file, not the diff**: you came into an old file for one line — look
around, whether wrapping from past edits stayed nearby.

| Symptom | What to do |
|---------|-------------|
| an abstraction (ABC, interface, factory, registry) with one implementation | remove the layer, call the implementation directly; when the second case comes — the abstraction will appear by the rule of three (§4.2) |
| a parameter with a default no call ever changes | an option without a user — remove the parameter and the branch under it |
| a parameter every call passes the same value to | it distinguishes nothing — make the value part of the function |
| a function that only passes its parameters to another | the second name of one action — leave one |
| a class of `__init__` and one method | state for a single call — a function |
| a `try`/fallback/check for a case that no longer happens | protection against a removed mode — remove it together with the mode |
| a setting, flag or config key that never changes anywhere | a constant disguised as a choice |

⚠ **An abstraction stays when it closes something foreign** — an API format, a driver, a protocol
(Protected Variations, §4.1), or when the second case is already known from the task. Then
the reason goes into the docstring: otherwise the next revisor will take it down.

⚠ **A public name in the common layer is removed carefully**: "nobody passes it here" does not mean
"nowhere" — projects call it. The order is the same as in §4.2: it goes when the code is being edited anyway.

⚠ Symmetry with §4.2: there the rule of three forbids **not** generalizing the third copy, here it forbids generalizing the
**first**. An abstraction over one case is not foresight
but a guess about the future that someone then has to maintain.

The mechanical part (wrappers, dead options of private functions, abstractions with one
heir, class-as-function) — `python3 -m clacoto.code_.code_overengineering <files|directory>`;
the revision gate calls it over the batch's files itself.

## 5. Three branches of code placement

Putting a file in the wrong branch is not a stylistic slip but a **functional
error**: the tools branch and the scheduler branch have special behavior.

| Branch | Purpose | Special behavior |
|-------|-----------|------------------|
| `<root>/**` | business logic by namespace | none |
| `<root>/tool/**` | tools of the workflow engine | auto-discovered, land in the DB and are offered to the LLM |
| `<root>/cronjob/**` | scheduler entry points | run as a process, need `__main__` |

- **Do not put ordinary business logic into the tools branch** — it will automatically
  become a tool. Details — `rule/llm_tool.md`.
- **A file in the scheduler branch is thin:** argument parsing, a call to a domain function,
  printing the result, closing the pool in `finally`. The feature of a violation — a file without `__main__`.
- **Asyncio runners living in the application process** (launched from lifespan) are not
  cronjobs. Their place is in the domain folder.

## 6. Bringing existing code up to standard

You are editing a file whose names do not match its namespace — bring them to the rule in passing. This
is an expected part of the work, not a scope violation.

When renaming, check that the name is not used as a string anywhere:

```bash
grep -rn "old_name" <code_dirs> <template_dirs> tests/
```

If what got renamed/moved is a tool, the tools registry must be re-synchronized after
the edit: the paths live in the DB.

## 7. Public function docstring

A docstring here is **the only index over four hundred-plus public functions**:
there is no shared registry and no entry point, a neighbor namespace is invisible until you look into it.
The second variant of an existing function is written not out of laziness, but because the first one
was not found by its description.

**A public function must have a docstring**; a private gets by with a comment when non-obvious.
And the docstring carries a `Search:` line — in every public function **and** in the module
docstring, both trees alike; the form is `rule/english_style.md` §3, the rule and its check —
`docs/rule/pattern_tool.md`.

### 7.1 The first line — why to call it, not what is inside

It is read in place of the code and gets into the functions' catalog, so it carries the words by which the function is
**searched for** — the intent, not a retelling of the signature.

```python
# ❌ — nobody searches by such words
"""Returns a Redis connection."""

# ✅ — the intent and the difference from the neighbor
"""Connect to Redis — one client per process, the address from settings."""
"""One request without a browser — the whole response as is."""
```

One sentence, without "This function" and "Returns an object of type". For `main` the first line
describes the CLI: `"""CLI: python3 -m clacoto_tools.image_.image_tone rows|band …"""`.

A CLI with subcommands is built on `ToolArgumentParser` (`from clacoto_tools.cli_.cli_argparse import
ToolArgumentParser`) — instead of argparse's dry refusals it says `did you mean:
<closest>` and itself accepts a name variant with `_` instead of `-`; details — `clacoto-tools/docs/tool/cli_argparse.md`.

### 7.2 Volume — by complexity, not by a single template

| Function | Is enough |
|---------|-----------|
| a trivial wrapper | the first line alone |
| with non-obvious parameters | + `Args:` |
| a tool with modes and formats | + `Returns:`, units of measure, defaults |

A mandatory `Args:` on a function without arguments produces water, and water in an index is worse than emptiness:
it matches any query.

### 7.3 The `⚠` block is mandatory when there are rakes

Rakes are recorded where you step on them — in the function's docstring, not only in
`docs/`:

| Rake | What to say |
|--------|-------------|
| a module singleton | state is shared across the whole process and outlives the call |
| an event-loop binding | the object does not survive a loop change |
| a lazy import of something heavy | `ModuleNotFoundError` will fly from the call, not from the import |
| a historical name outside §1 | renaming will break neighbor projects |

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

A module as a whole is described not by a docstring but by a page in `docs/` — `rule/pattern_docs.md`, §7.

## Automatic checks

One machine check covers everything in this section — `code_lint`, `cct code_.code_lint <dir>`
(`docs/rule/pattern_tool.md`); the shell recipes below stay for a tree without the layer at hand.

Functions violating the prefix rule, in a specific directory:

```bash
for f in <dir>/*.py; do
  base=$(basename "$f" .py); base=${base%_}   # strip the trailing underscore
  pub=$(grep -oP '^(async )?def \K[a-z_0-9]+' "$f" | grep -v "^_" || true)
  # One public function named after the file is an exception to the rule:
  # the module is already visible from the name, there is no verb to add.
  [ "$(echo "$pub" | grep -c .)" = "1" ] && [ "$pub" = "$base" ] && continue
  bad=$(echo "$pub" | grep -v "^${base}_" || true)
  [ -n "$bad" ] && echo "$f: $(echo $bad)"
done
```

The only allowed match in the output is `main` at a scheduler entry point.

Groups of files that outgrew a subfolder (§1.1) — three or more neighbors with a common start
(sub-object) whose chain stretches to three or more objects:

```bash
for d in $(find <code_dirs> -type d -not -path '*/__pycache__/*'); do
  base=$(basename "$d"); base=${base%_}          # the folder is already named by the sub-object — do not count
  ls "$d"/*.py 2>/dev/null | xargs -rn1 basename | sed 's/\.py$//; s/_$//' \
    | awk -F_ -v base="$base" 'NF>=3 && $2!=base && $1"_"$2!=base {print $1"_"$2"\t"$3}' \
    | sort -u \
    | awk -F'\t' -v d="$d" '{n[$1]++} END {for (k in n) if (n[k] >= 3)
               print d": "k"_* — "n[k]" leaf objects, time for a folder "k}'
done
```

⚠ Leaf objects are counted **distinctly** (`http_log_json` and `http_log_json_open` —
one object `json`): a group is made by the number of neighbor objects, not files.

⚠ A folder already named by the sub-object (`http/log/` with `http_log_*` files) is
not counted: its files must repeat the chain (§1.1, ⚠⚠).

⚠ **This is a hint, not a ban.** The output here need not be empty: a move breaks the
callers, and a group moves when it is being edited anyway (see §1.1). A line in the output
means "look here", not "broken".

Files whose name carries an action (§1, rule 4). The output — candidates: twin words
(`record`, `query`, `scan`, `watch`) can be a subject, the question "what the file is about" decides:

```bash
V='get|set|create|make|load|save|open|read|write|run|check|build|parse|send|fetch|update|delete|add|remove|copy|find|start|stop|close|generate|process|handle|convert|format|render|show|list|count|wait|apply|ensure|validate|up|down|fix|sync|import|export|edit|extract|merge|split|upload|download|install|push|pull'
find <code_dirs> -name '*.py' -not -name '__init__.py' -not -name '*_test.py' \
  | awk -F/ '{print $NF}' | sed 's/\.py$//; s/_$//' | grep -E "(^|_)(${V})(_|$)"
```

Public functions whose action stands before the object (§1, rule 2). The output must
be empty — except the entry point's `main` and names the framework calls by name
(router handlers, fixtures):

```bash
V='get|set|create|make|load|save|open|read|write|run|check|build|parse|send|fetch|update|delete|add|remove|copy|find|start|stop|close|generate|process|handle|convert|format|render|show|list|count|wait|apply|ensure|validate'
grep -rnP "^(async )?def (${V})_[a-z0-9_]+" --include='*.py' <code_dirs>
```

Function names and dictionary keys in Cyrillic — across all code at once. The output must
be empty. The tool looks — it parses `*.py` as a tree and therefore does not guess by layout, and it catches
mixed names too (`test_metadata_строкой_из_mysql`):

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo --cyrillic
```

The same Cyrillic in **prose** — docstrings, comments, strings — is guarded not by a grep
but by the test `src/clacoto/tool_/tool_find_cyrillic_test.py`: a whole-repo scan against the
allowlist `tool_find_cyrillic_allow.txt`, where Cyrillic stays on purpose as data. The test
does not look at names — `tool_typo --cyrillic` above stays the name check.

⚠ The tree does not see classes — the pattern catches them (`\w*` — so that mixed names do
not slip away):

```bash
grep -rnP '^\s*class\s+\w*[а-яА-ЯёЁ]' --include=*.py . | grep -v "\.venv\|__pycache__"
```

Variables — by assignment. The pattern does not catch strings and comments: the name must
stand as the first word in the line, and a comment starts with `#`:

```bash
grep -rnP '^\s*\w*[а-яА-ЯёЁ][\w]*\s*=[^=]' --include=*.py . \
  | grep -v "\.venv\|__pycache__"
```

Names in SQL — in code and in migrations at once. `\b` before the keyword is mandatory:
without it `probe_table обязателен` from an error text counts as a table:

```bash
grep -rnP '\b(FROM|JOIN|INTO|UPDATE|TABLE|SELECT|WHERE|GROUP BY|ORDER BY)\s+`?\w*[а-яА-ЯёЁ]' \
  --include=*.py --include=*.sql . | grep -v "\.venv\|__pycache__"
```

Files where a private function stands above a public one. ⚠ The recipe is crude and kept
as a fallback: it does not see classes, methods inside classes and the `__main__` hook — the check
for that is `code_.code_lint` (§3).

```bash
find <code_dirs> -name '*.py' -not -path '*/__pycache__/*' | while read -r f; do
  last_pub=$(grep -nP '^(async )?def [a-z]' "$f" | tail -1 | cut -d: -f1)
  first_priv=$(grep -nP '^(async )?def _' "$f" | head -1 | cut -d: -f1)
  [ -n "$last_pub" ] && [ -n "$first_priv" ] && [ "$first_priv" -lt "$last_pub" ] && echo "$f"
done
```

Files in the scheduler branch that are not entry points:

```bash
find <root>/cronjob -name '*.py' -not -path '*__pycache__*' \
  | while read -r f; do grep -q "__main__" "$f" || echo "not an entry point: $f"; done
```

Files where the `__main__` hook does not stand at the end (check: the `if` exactly one line above the last,
the file ending with a newline):

```bash
for f in $(git ls-files '*.py'); do
  ln=$(grep -n '^if __name__ == "__main__":' "$f" | cut -d: -f1)
  [ -n "$ln" ] && [ "$ln" -ne $(( $(wc -l < "$f") - 1 )) ] && echo "$f"
done
```

Traces of a failed edit in prose — a letter substituted from another alphabet, glued-together words,
a repetition. Goes before a commit together with the other checks (`rule/pattern_docs.md`, §6.0):

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo
```

⚠ This does not check spelling and cannot: there is no dictionary. A clean output means "no mechanical
traces" — the boundaries and proofreading by a model are described in `tool/tool_typo.md`.

Public functions without a docstring (§7). A docstring cannot be reliably seen by a text pattern — the check
parses the syntax tree:

```bash
python - <<'PY'
import ast, pathlib
for p in sorted(pathlib.Path('.').rglob('*.py')):
    if '.venv' in p.parts or '__pycache__' in p.parts: continue
    try: tree = ast.parse(p.read_text(encoding='utf-8'))
    except SyntaxError: continue
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and not n.name.startswith('_') and not ast.get_docstring(n):
            print(f'{p}:{n.lineno} {n.name}')
PY
```

**Module-level** functions are checked — those visible by import and subject to the prefix rule §1. Class methods
are deliberately excluded: the class describes them.

Candidates for splitting:

```bash
find <code_dirs> -name '*.py' -exec wc -l {} + | sort -rn | head -20
```

Functions with matching bodies — candidates into one pattern (§4.2). The trees are compared,
not the text, so indentation and the docstring do not interfere:

```bash
python - <<'PY'
import ast, pathlib, collections
seen = collections.defaultdict(list)
for p in sorted(pathlib.Path('.').rglob('*.py')):
    if '.venv' in p.parts or '__pycache__' in p.parts: continue
    try: tree = ast.parse(p.read_text(encoding='utf-8'))
    except SyntaxError: continue
    for n in ast.walk(tree):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
        body = n.body[1:] if ast.get_docstring(n) else n.body
        if len(body) < 5: continue          # short matches are noise, not a copy
        seen[ast.dump(ast.Module(body=body, type_ignores=[]))].append(f'{p}:{n.lineno} {n.name}')
for places in seen.values():
    if len(places) > 1: print(' == '.join(places))
PY
```

⚠ **This is a hint, not a ban** — like the group check in §1.1. The known deliberate copy of
`pdf_`'s pixel statistics travelled out with the font tools into an extension plugin, so now the
base reports only pairs of small helpers — on every found line either merge it into a pattern or
explain it in the docstring (§4.2); do not merge across the base boundary.

⚠ Only a literal copy is caught: bodies with renamed variables the trees
tell apart, and "similar with two other words" the check will miss. The features of such —
by eye, per the table in §4.4.

**The checks' output must be empty** — except the two hinted ones: file groups for a subfolder
(§1.1) and functions with matching bodies (§4.2); there a line means "look
here". What is found is fixed as those files are edited (rule 6) — **no list of "agreed
exceptions" exists.**