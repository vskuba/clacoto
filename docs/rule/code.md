# Code Rules — naming, placement and constants

> A public function's name starts with the namespace of its file, a file name carries
> objects and never an action, and a folder is named by its subject. The rules apply to new
> files and to edits of existing ones alike.

Search: name a function after its file, object then action naming, file name carries no action, constants with a namespace prefix, look at the neighbours before a new file

Before writing a name, look for something ready — [code reuse](code_reuse.md). Splitting and
placement — [code structure](code_structure.md); folders — [code folders](code_folders.md);
Latin names — [code Latin](code_latin.md); order and privates — [code layout](code_layout.md);
docstrings — [code docstring](code_docstring.md); automatic checks — [code checks](code_checks.md).

## 1. Before creating a new file — look at the neighbors

**Always open the target folder and repeat its naming template.** Once nothing ready was found, this is the first action, before writing any code.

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

A file's name carries only objects; the action appears in the function's name (§2). The reason: a reader looking for the task area finds all its files under one prefix, and a neighbour that already does the job is seen before a second one is written.

Typical mistakes — the reverse word order and an action in the file's name:

- `bug_task.py` ❌ — does not continue the existing `task_*` template
- `task_bug_create.py` ❌ — an action in the file's name
- `task_bug.py` ✅ → `task_bug_create()`

```bash
ls <dir>/*.py                                              # which files already exist
grep -oP '^async def \K[a-z_0-9]+' <dir>/*.py | sort -u    # which prefixes are already in use
```

### 1.1 The folder: a namespace is named by its subject

Before looking at the neighbors' templates, answer in one line **what** this module is
about — the folder is named by that subject. "I call it by hand from the CLI" is not a
subject: by that feature everything around looks like a tool, and by it you can dump
anything anywhere. In `tool_` live tools that speak about the layer itself: the inventory
`tool_find`, the proofreader `tool_typo`, the order `code_order`. A file-integrity check
speaks about the file — so its place is `clacoto_tools/file_/file_check.py`, not
`src/clacoto/tool_/tool_intact.py`.

The feature of a mistake: the folder was chosen by who calls, not by what the function returns (`{'intact', 'bytes'}` with words about the file means the subject is "file").

## 2. Name: a chain of objects, then an action; the prefix = the file's namespace

### 2.1 The name grammar — one for files, functions and folders

A name is built from two parts, **strictly in this order**:

```
object [_object …] [_action]
```

**An object** is a namespace: a short name of the functional area the file's code belongs
to. Almost always one word: `tool`, `http`, `log`, `mysql`. By a single object word it is
already clear which area is meant.

**The chain can hold many objects** — namespaces nest into each other, from general to
specific. The first word is the main area, each next one narrows it into a sub-area, a
group inside it:

| Name | Reads as |
|------|----------|
| `log_json`, `log_xml` | log → in json / xml format |
| `http_log` | http → its log |
| `http_log_json` | http → log → in json |

**An action** is a verb performed on an object: `get`, `set`, `copy`, `save`, `write`,
`open`. It stands **only at the end** of the chain:

| Name | Object | Action |
|------|--------|--------|
| `log_save` | `log` | `save` |
| `http_open` | `http` | `open` |
| `http_log_json_open` | `http` → `log` → `json` | `open` |

Rules:

1. **The chain of objects is of any length**, ending with an action or with just an object:
   `http_log_json` (a file, a module about an object) and `http_log_json_open` (an action
   function) — both are correct.
2. **An action before an object is forbidden.** A verb as the first word breaks the
   namespace: the name stops telling which area the code belongs to, and neighbors by area
   scatter along the alphabet.

   | ❌ | ✅ |
   |----|----|
   | `save_log` | `log_save` |
   | `open_http` | `http_open` |
   | `get_user_by_id` | `user_get_by_id` |

3. **Object order — from general to specific**: the main area first. `http_log` — the http
   client's log in the `http` area; `log_http` — an http format in the `log` area. These are
   different things, and the choice is made by the area the file lies in (§1.1), not by
   euphony.
4. **⚠⚠ A file's name never carries actions — only objects.** An action is written only in
   a function's name. The file names the subject, and the file's functions continue its
   name with their actions: `http/http_log_json.py` → `http_log_json_open()`,
   `http_log_json_write()`. A module about exactly one action is still named by an object:
   `mysql_seed.py` → `mysql_seed_up()`, not `mysql_seed_up.py`.

   | ❌ file | ✅ file → function |
   |---------|-------------------|
   | `task_bug_create.py` | `task_bug.py` → `task_bug_create()` |
   | `mysql_migration_up.py` | `mysql_migration.py` → `mysql_migration_up()` |
   | `log_save.py` | `log.py` → `log_save()` |

   Words that can be both a subject and a verb (`record`, `query`, `scan`, `watch`,
   `trace`, `mask`) are settled by the question **"what is the file about — or what does it
   do?"**: a scenario's recording, a query, a scan report — a subject, fit for a file's
   name; "run", "check", "apply" (`run`, `check`, `up`) — actions, their place is in a
   function.
5. **A folder is also only an object**, a folder name never carries an action
   (`http/log/`, not `http/log_save/`). When an object becomes a folder — [code
   folders](code_folders.md) §1.
6. An action can carry its own qualifier — it is part of the action, not a new object:
   `fact_collection_remove_by()`, `mysql_find_by()`.

Private functions ([code layout](code_layout.md) §1) do not have to repeat the prefix, but
they keep the "object → action" order too: `_where_build`, `_row_json_safe`, not
`_build_where`.

### 2.2 Public-function prefix = the file's namespace

Namespace — the "folder + file name" path. All public functions of the file start with it. The reason: the prefix tells the area and the file, and a name unique enough to search by is the one that repeats its namespace.

```
<root>/tool/fact/fact_collection_.py  ->  fact_collection_add()
                                           fact_collection_remove_by()

<root>/ai/ai_llm.py                   ->  ai_llm_node_get()
                                           ai_llm_image_generate()
```

**A trailing underscore in a file's name is not part of the prefix** — it is placed only so as not to clash with a package or a built-in module's name:

| File | Prefix |
|------|--------|
| `fact_collection_.py` | `fact_collection_` |
| `mysql_.py` | `mysql_` → `mysql_find_by()` |
| `queue_.py` | `queue_` → `queue_get()` |

**One function named by the file's name already observes the rule**, if the file's name is
an object: the chain may end with an object (the grammar above), and the function repeats
the file's name without a suffix:

| File | Function | Why it is allowed |
|------|----------|-------------------|
| `web_screenshot.py` | `web_screenshot()` | a screenshot is the subject, the function returns it |
| ❌ `mysql_seed_up.py` | `mysql_seed_up()` | `up` is an action: the file is `mysql_seed.py` |

A module for **a single action** is named by an object, and the action moves into the function: `mysql_seed.py` → `mysql_seed_up()`, `task_bug.py` → `task_bug_create()`. The condition "function = file name" has exactly one clause: **the public function in the file is one**. Once a second appears — the prefix is mandatory for both, the first included.

⚠ The layer still has files with an action in their name (`mysql_migration_up.py`,
`browser_scenario_run.py`, `deploy_wait.py`, …) — they get renamed when they are being
edited anyway, not in a separate pass: renaming a module breaks imports in every project.
The validator stops only a file the change makes new and lists the old names as debt with
`--full` (`code_lint`, [tool pattern](pattern_tool.md)).

Separately about tools (`<root>/tool/**`): there a function's name is also a key in the tools registry, and workflow steps call them by it. Renaming such a function changes the contract and requires re-synchronizing the registry on all installations, including prod — a reason not to touch them without need, not merely a style question.

The second exception — **scheduler entry points**: a script launched as a process names its function `main()`. The logic still lives in the domain module and obeys the rule completely.

## 3. Constants: UPPER_CASE with a namespace prefix

The namespace for a constant — the path from the code root to the file, separators `/` → `_`.

```python
# ❌ — without a prefix, can clash when imported from another module
MAX_ATTEMPTS = 3
BUG_SCAN_ENABLED = True

# ✅ — with a namespace prefix
PROJECT_TASK_BUG_SCAN_ENABLED = True   # from <root>/project/task/task_pipeline.py
AI_LLM_TIMEOUT = 120.0                 # from <root>/ai/ai_llm.py
```

Name breakdown: `<NAMESPACE>_<SUBSYSTEM>_<TYPE>` — the module's namespace, then the
subsystem, then the switch type (`ENABLED`, `LIMIT`, `TIMEOUT`, `MAX`).

Constants living inside a single file only are allowed without a prefix. **When in doubt the prefix is added:** an overlong name is cheaper than a name clash.
