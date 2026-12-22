# Project tools: `cct` on top of clacoto

The mechanics of one entry point over your own tools: how `cct`, `.clacoto/tools/<ns>_/`
and the search class are arranged, how to set up a tool from scratch and move scripts into it.

> A consumer project of clacoto lives in two layers: the common one — in `.clacoto/core/`, its own — in
> `.clacoto/tools/` (in non-migrated projects — also in `.clacoto/` and `src/`, see "The move" below).
> The difference between them for the user should wear down to zero: one command
> `cct`, one word search, one log. The entry name is common across all projects —
> the same in Clacoto's self-hosting too, so any hint written in one
> project works in another. This document is about the second half: how
> the dispatcher `project.project_tools` is arranged, what `init` sets up, what `setup` complements it
> with, and by what rules project tools live. Connecting the layer —
> `docs/guide/getting_started.md`, §1.

## 0. Unpack with one command

The project — one that has just connected the `clacoto` submodule. One command is enough to
both set up the files and show what is still left:

```bash
git submodule add https://github.com/vskuba/clacoto .clacoto/core
.clacoto/core/src/clacoto/project/bin/cct_setup
```

First off `setup` sets up the environment: no own `.venv` — it creates one itself and
installs `.clacoto/core/requirements-tools.txt` into it (`uv`, if it is in PATH, otherwise
`python3 -m venv` + pip) — the starting system `python3` is sufficient for this, and
an own `.venv` or `CLACOTO_PYTHON` setup never touches (a `.venv` symlink —
it only reports); it continues the work already in the new venv. `--no-venv` — diagnosis
only, without installation. Then `setup` runs `init` (§4) — marking files with `+` (created),
`~` (appended/replaced), `=` (untouched), — and then prints the readiness checklist:
✅ — done, ❌ — needs fixing, ➖ — an optional thing not done yet. Under each non-✅
line a pointer `↳` — the exact command or file. The exit code: 0 if there is no ❌
(a not-brought `.venv` is also ❌, although the files are laid out by that moment). The checklist
looks at the deed, not at the files:

- `cct` — callable from PATH (the plugin places it; outside the plugin — a symlink `~/.local/bin/cct`
  to the plugin's entry; gone or missing — `--force-bin` sets it up anew, it will not touch someone else's file);
  in non-migrated projects the old entry is marked ➖ and waits for `migrate`;
  under a pip install (`guide/clacoto.md`, §3) the same entry is the console script `<venv>/bin/cct` —
  it finds the project by cwd the same way and puts the project root first on `sys.path`;
  the plugin's `bin/cct` in a pip project simply execs it;
- `.clacoto/` in the project root — the layout folder: tools in `.clacoto/tools/`, the layer
  in `.clacoto/core/`; the common layer's artifacts — reports
  (`.clacoto/report/`), scripts, data the layer creates for the project — live with it.
  The folder names are the constants `CLACOTO_DIR` and `CLACOTO_TOOLS_NAME`; artifacts are not tools,
  they do not get into the inventory and search.
  The statistics report catalog is overridden by the `TOOL_STATS_REPORTS_DIR` variable
  (environment, `.env.local`, `.env`);
- which python really stands behind it (`CLACOTO_PYTHON`, `.venv`, `python3`);
- the declarations in `.clacoto/tools/clacoto_/` — what is declared, what is left as a commented example;
- search — the project's search class is really called with a probe query (roots + the number of finds);
- keys — the `<PREFIX>_<ENV>_<FIELD>` names from the environment registry (§7) plus the log keys (§10);
  they are compared against the `.env` / `.env.local` layers, only names are printed, `.env.local` rights
  wider than 0600 — a separate note;
- the Claude Code hooks — in the project's `settings.json` or the user's (§14);
- the optional universal reranker — ➖ by default; search never calls it (the agent chooses, `tool/tool_find.md` §6.5).

Flags (the same in `python3 -m clacoto.project.project_tools setup [--root .]`):

| Flag | Why |
|------|-------|
| `--claude-hooks[=project\|user]` | append the missing Claude Code hooks (§14) to the project's `.claude/settings.local.json` (not in git: the commands carry this machine's absolute paths), with `=user` — to `~/.claude/settings.json`; the commands are written with the project's interpreter (`.venv/bin/python`), your own stale entries are refreshed by a rerun, not duplicated; foreign keys and hooks are preserved, the file is copied with a timestamp before the edit |
| `--force-bin` | overwrite `cct` if it diverged from the layer's template |
| `--with-rerank` | install the universal reranker into the chosen interpreter (`requirements-rerank.txt`, into a venv only) and make its check mandatory |
| `--no-venv` | do not create `.venv` and install nothing: the checklist only (what the environment lacks — a red line will say) |
| `--json` | for scripts: `{ok, root, init, venv, hooks, checks}` instead of text |

Idempotency — across the whole circle: the second run changes not a byte and shows the same
picture. Uncommented the environment registry — `setup` will right away name the missing keys;
entered the keys into `.env.local` — the same run turns green. The "Tools"
section in `CLAUDE.md` is part of the layout: the section's text is stale — setup will replace it, everything
else in the file stays byte for byte.

## 0.1. The move from the old layout (`src/` → `.clacoto/tools/`)

This is how it was: `bin/project_ai` in the project root, the tools — in `src/` (a bit later — in
`.clacoto/`). Now: both the entry and the tools — under `.clacoto/`: the entry in `bin/`, the layer in
`core/`, your own topics in `src/`; the layer's artifacts (`report/`) live with `.clacoto/` and no longer
pretend to be namespaces. **All layouts work**: while the project still has the old roots — topics under `.clacoto/` or
`src/` with the old entry — the dispatcher, search, doctor and hooks read all of them at once
(their own first, the legacy after them), and `setup` and `doctor` print one
reminder line. The move — with one command, kindly, via `git mv`:

```bash
cct project.project_tools migrate           # the plan only, touches nothing
python3 -m clacoto.project.project_tools migrate --root . --apply          # move: git mv of src/ and the entry
```

`--apply` moves the old tool roots into `.clacoto/tools/`, and `bin/project_ai` —
into `cct` (the entry byte for byte from the layer's template), fixes the paths in `conftest.py`,
`pytest.ini` and the search class's `roots()`, corrects the root of the moved tools computed
as `parents[N]` (the level grew; whatever is not recognized by the simple form —
it prints `file:line` for a manual fix), — all in one commit, the files' history
is preserved. For a core-only project (no tools at all) it sets up `cct` and
the search declaration `.clacoto/tools/clacoto_/`. Without `--apply` — the plan: what will go where.
Idempotent: what was moved is not moved again.

## 1. Two layers, one entry point

`cct` — a thin bash script (~10 lines), **byte for byte identical in all
projects**: it finds the root next to itself, takes the interpreter (`CLACOTO_PYTHON`,
`.venv/bin/python`, `python3`), sets `PYTHONPATH` from `.clacoto/tools`, `.clacoto`,
`.clacoto/core`, `project_ai` and `src` (while they still exist) and the old `clacoto`, `py_modules`
and hands control to the dispatcher:

```bash
cct find "one-off database query"   # search by words: yours first, the layer below
cct db_query "select 1"            # launch by a short name
cct list                           # all project tools with a description
cct usage                          # the log: what is launched, what is not found
python3 -m clacoto.project.project_tools init [--root .]         # set all this up from scratch (§4)
```

The whole mechanics is in `src/clacoto/project/project_tools.py`: name resolution, launching through
`tool_.tool_run`, delegating search, the log. There is no reason to keep logic in `bin/`: there
is only the Python environment, and that is exactly why the script does not distinguish projects — there is neither
a project name in it nor substitutions.

## 2. The arrangement of `.clacoto/tools/`: namespace and prefix

Your own tools live in `.clacoto/tools/<ns>_/` — the same rules as Clacoto's, only a smaller
scale: one topic — one namespace, one file — one topic.

```
.clacoto/tools/
  db_/db_query.py         # one-off queries to the project's database
  billing_/billing_invoice.py
  clacoto_/            # an infrastructure name: search (§6), registries (§7), checks and logs (§9–10), report and release (§17–18)
```

The function name starts with the file's namespace, the file name starts with the folder's namespace:
`db_/db_query.py` → `db_query(...)`. Repeating the prefix is not a formality: in search output,
in the trace and in `import` the name exists one across both layers, and by it you can tell whose tool it is.
The package wrapper `__init__.py` is empty; the tests — `NAME_test.py` next to the module (§3).
The only namespace with a fixed name is `clacoto_`: the dispatcher looks up its files
by fixed paths, and does not guess them by the project's name.

**The adapter stands on the core side of the layer boundary.** `clacoto_` is the
project's adapter to Clacoto — the env registry, the services registry, the find
wrapper — so the boundary check (`code_deps`, the `layers` precheck) lets it read the
layer's core (`clacoto.clacoto.*` and, during the transition, `tool_`, `project`,
`code_`, `deploy_`, `cct`). Every other project package is a tool: a reference into
the core is a finding — `stop` on a new/changed line, `look` on old debt — and that
includes a reference into the adapter itself (`db_` → `clacoto_` is a tool → core
edge, reported like any other). Rule 4 draws the one exception the namespace cannot show:
a tool importing only **frozen public names** of the core (`clacoto_api.CLACOTO_API_NAMES`,
the list `code_surface` guards) crosses its public face and is not a finding; a bare module
import, an unfrozen name, or a line mixing the two stays one. The adapter is core-side only in a project; the layer
has no `clacoto_` package and its own boundary is unchanged.

If a package name coincides with clacoto's (in the project `.clacoto/tools/db_/`, in the layer `db_/`) — `init` stitches into
the project's wrapper the line `pkgutil.extend_path`: an ordinary package with `__init__.py` wins
the `PYTHONPATH` entirely, and without this line half of the modules — now the layer, now the project — simply
stop importing. The edit touches only the collision and only the wrapper: `created`
into an empty wrapper, `appended` — an addition to the end of a filled one, someone else's code is not overwritten.

## 3. The module contract

A tool is an ordinary python module; for `cct` to find and launch it, three
things are needed.

**The module docstring: the first line is the search text.** `find` catches it, `list` shows
it. It should carry the words with which one would ask for the task: "One-off SQL query to the project's
database with table output", not "A module for working with a database". Further — `Args`/`Returns` on
the public functions, as `docs/rule/code_docstring.md` requires. Below the first line stands the `Search:` line
of synonyms — required here **and** in every public function (`docs/rule/english_style.md` §3); the whole
contract, assembled into one shape and checked by `cct code_.code_lint`, is `docs/rule/pattern_tool.md`.

**CLI: `argparse` and the `__main__` guard.** The dispatcher executes the module through
`runpy.run_module`, so the module declares itself runnable itself:

```python
def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='db_query', description='One-off query to the database')
    ap.add_argument('sql')
    ...
    return 0


if __name__ == '__main__':
    sys.exit(_main())
```

The guard must be top-level: without it the module is marked non-runnable in `list` and is not
called by a short name. The exit code — from `_main`, not from a `sys.exit` in the middle of the code.

**A test next door: `db_query_test.py`.** The `db_.db_query` import works in tests through
a `conftest.py` from the scaffold (§4) — `pytest .clacoto/tools` runs without installing a package.

## 4. `init`: setting the tools up from scratch

```bash
python3 -m clacoto.project.project_tools init [--root .]
```

`init` has no name — the entry point is called the same everywhere, there is nothing to substitute.
In a bare project `src/clacoto/project/bin/cct_setup` (§0) is called instead: it runs `init` and
complements it with the readiness checklist.
Idempotent: a created file stays as is (`=` in the report), only these get appended:
`CLAUDE.md` (the "Tools: search first" section) and `.gitignore` (`.env.local`,
`.recipe/`, `.venv`) — and only if the marker is not there yet. It deploys:

| File | What it is |
|------|---------|
| `cct` | the entry point (§1), the executable bit already set |
| `.clacoto/tools/clacoto_/__init__.py`, `clacoto_find.py` | the project's search class (§6) |
| `.clacoto/tools/clacoto_/clacoto_env.py`, `clacoto_services.py` | the environment and service registries — examples commented out, uncomment and put your own in (§7) |
| `.clacoto/tools/clacoto_/clacoto_doctor.py`, `clacoto_logs.py` | declarations: the doctor's checks and log sources — examples commented out (§9, §10) |
| `.clacoto/tools/clacoto_/clacoto_report.py`, `clacoto_release.py` | declarations: the report publisher and kind rules, the release flow — examples commented out (§17, §18) |
| `.clacoto/tools/hello_/hello_world.py` | a tool example: a docstring, `_main`, a call of a layer function |
| `.clacoto/tools/hello_/hello_world_test.py` | a test example next to the module |
| `.env.example` | the project's keys with comments (§7) |
| `conftest.py` | the paths `.clacoto/tools`, `.clacoto` and `.clacoto/core` for `pytest`, the layer in collect_ignore |

The templates — `src/clacoto/project/template/*.tmpl` (the suffix so that pytest and walkers do not confuse
the blanks with live code). The templates carry no substitutions: the same entry name for everyone — and one file
for all projects.

## 5. Launch: a short name, a full name, a typo

The dispatcher looks a short name up by file: `.clacoto/tools/*/<name>.py`, then `.clacoto/tools/*/<name>_.py`
(in non-migrated ones — the same in the old directories, all roots in one pass); a hyphen equals an underscore
(`hello-world` == `hello_world`). A full `ns_.module` passes as is — the common layer's
modules are called by it too (`cct text_.text_cyrillic "Hello"`).
A name that was not found is not a traceback but a hint (`difflib` over the live inventory of the tool
directories and Clacoto) and code 2; before the hint the dispatcher asks the rename hook
(§6). The same mechanism as in `clacoto-tools/docs/tool/cli_argparse.md`.

If stems match in two packages — the short name refuses to guess and asks for the full one;
`list` in that case prints the full launch lines right away.

All this — public layer functions, the project does not override them: `project_tools_index(root)`
(the inventory; accepts both the project root and the tools directory itself) and
`project_tools_resolve(name, records=…)` work over a ready inventory,
not touching someone else's files. A copy of the indexer or resolver in the project is not needed — from the project in
the search only the search subclass (§6) and an optional rename hook remain. The local scorer
stands on the tool_ floor as `tool_find_project_local_find` (`tool_/tool_find_project.py` — it
ranks with the shared query groups, so it belongs beside them; the core floors, `project` < `tool_`).
The old names `project_tools_local_find` and `project_tools_find_local` keep answering from
`project_tools` as lazy doors to the same object for callers outside the layer (the alias registry);
new code imports the tool_ name.

## 6. Search and renames: the fixed `clacoto_` files

`cct find` delegates to the search class — a descendant of `ToolFindProject`
(`src/clacoto/tool_/tool_find_project.py`), which the dispatcher loads from the fixed file
`.clacoto/tools/clacoto_/clacoto_find.py`. The class is obliged to answer one question — where
the tools live; the entry name is common, everything else the base holds:

```python
class ClacotoFind(ToolFindProject):
    """The project's word search: the clacoto layer plus the module docstrings of .clacoto/tools/."""

    def roots(self) -> list:        # where the tools lie: subdirectories are namespaces
        return clacoto_tool_dirs(ROOT)   # .clacoto/tools (and the old ones, while they exist)

    def local(self, query, limit):  # your own finds on top (optional)
        return tool_find_project_local_find(query, records=project_tools_index(ROOT), limit=limit)
```

`local` is needed because the common layer ranks the **function** docstrings, while a project
module's intention lives in the **module** docstring; `tool_find_project_local_find` ranks by
it (the name weighs more than the description, the stop words are common with the layer). A Cyrillic
query is expanded by the same `tool_find_query_groups` the shared path scores by: every form of a
word group (the original and its `tool_find_ru_en.txt` translations) scores, and coverage counts
concepts, not word forms — an English docstring answers a Russian query, and an English query scores
as before. The base puts
strong finds first, and your own root in the output is always ahead of the common layer — "yours first" is not
something to configure, it is the arrangement. Your own search file is the only place where the project knows about itself
in the search: the registries, docs tables of contents, special weights — they are edited there.

⚠ "Yours first" concerns the finds, not the common layer's weights: a common base (`project_db`,
`project_logs`, `project_report`, `project_release`) can stand above your own tool
of the same purpose. If the project
has its own tool and the common one will not work for it (a different key scheme, its own tunnel, its own
report ground), —
list the common one in `shadowed()`: `return ['clacoto.project.project_db']`, and its finds will leave the
output. Otherwise the agent will take the non-working one first.

Without a search file `find` works with the default class (`roots` = the existing tool
directories, `.clacoto/tools` and, while they exist, the old ones), the same module docstrings — `init` sets the file up not because the search does not work without it, but
because a project almost always has something of its own to tell the search.

The second, optional file — the rename hook `.clacoto/tools/clacoto_/clacoto_resolve.py`
with the function

```python
def clacoto_resolve(name: str) -> str | None:
    """The tool moved: return the new name (a short one or `ns_.module`), or None."""
```

The dispatcher calls it when the name was not found — before the "did you mean" hint: the hook named
the new name — the module launches, and the note about the rename is printed by the hook itself
(with its own `print` to stderr). No file, returned `None`, raised — a note to stderr and the ordinary
hint; the dispatcher does not crash. The file is needed when the project had a name under which people and cron
remember the module — a rename must not look like a breakage.

Six more fixed files of the same name — the registries `clacoto_env.py` and
`clacoto_services.py` (§7), the declarations `clacoto_doctor.py` and `clacoto_logs.py`
(§9, §10), `clacoto_report.py` and `clacoto_release.py` (§17, §18): the names are fixed for
the same reason as the search one's — the layer's tools load them by path, without guessing
the project.

## 7. Keys, environments and services

The layer's rule (`docs/rule/env_config.md`, getting_started §7): `.env` is committed,
`.env.local` — a local overlay, it does not get into git; `config_.config_get` reads it all.
Your own set of keys is described in `.env.example`. The entry point's own variables:

| Variable | What it does |
|------------|------------|
| `CLACOTO_PYTHON` | the interpreter for `cct` (otherwise `.venv/bin/python`, otherwise `python3`) |
| `CLACOTO_NAME` | the project name for the log and signatures (§13); by default — the root directory's name |
| `TOOL_FIND_ROOTS` | extra search roots (on top of the tool directories) |
| `TOOL_USAGE_FILE` | your own log file; empty — `~/.cache/tool_usage/usage.jsonl` |
| `TOOL_USAGE_OFF` | `1` — puts the whole log out |

The project name is read after the `clacoto_tools/config_/config.py` layers — so writing `CLACOTO_NAME`
into `.env` is enough, there is nowhere to set it in the bin script and no need.

The environment tools' keys (databases, search engines, brokers) are named by the convention
`<PREFIX>_<ENV>_<FIELD>`: `SHOP_STAGE_MYSQL_PASSWORD`, `SHOP_PROD_TOKEN`. One name
template for all environments — a typo in it falls with the words "the key is missing", not a silent empty
value. `project.project_keys` (`project_key('shop', 'stage', 'mysql_user')`) reads them
from the **main deployment's** `.env`/`.env.local` — from an agent's worktree the keys are asked in the
same place as in the main checkout, because a second copy of the file would go stale after the first
rotation. The error names the key and the root, the value is never printed.

Where the facts about the environments themselves are — in `EnvRegistry` from `project.project_env`: the project declares it
once in `.clacoto/tools/clacoto_/clacoto_env.py` (`init` lays a commented example), and the
tools only ask: `project_env_host` (role + environment → host, `scheme=True` —
with the protocol), `project_env_database` (service → database), `project_env_key` (a key of the same
convention, the prefix — from the registry), `project_env_check` (the whole environment: hosts, databases,
the prod flag), `project_env_is_prod`. A host is a template with `{env}`: the environment's prefix is
substituted (`dev-`, `stage-`, for prod — empty; the rule is edited by the `env_prefix` dictionary), `{name}` —
the environment name in full (databases like `orders_{name}`). A wrong environment falls with the words "there is no such environment,
there are these": a wrong environment is more dangerous than a missing one. The `prod_read_only` flag lives in
the registry — the tools put edits on prod out by it, not by comparing the string with `'prod'`.

A role — where the service lives in this environment; a service — by itself, with its own code, database
and domain. `ServiceRegistry` from `project.project_services` describes each service
once with one canonical name and fields (`repo`, `database`, `vhost`, `kind`, `log_filter`),
declared in `.clacoto/tools/clacoto_/clacoto_services.py` (a commented example — from `init`).
`project_service` unfolds any of its names back — `orders`,
`shop-service-orders`, `orders_db`, `api.shop.example` — into one entry (the repository
prefix — `repo_prefix`), `project_service_field` takes one field right away. So
`db "orders_db"` and `db "orders"` land in one database, and not in two different checkmarks in
two lists.

## 8. One-off queries to the database

`cct project.project_db "select…" --env stage --service orders` — the address
is assembled from the two registries (§7): the host — the role `db` in the environment, the database — by the service (first
the environment registry, where it differs per environment, then the service's field), the account — from the keys
`<PREFIX>_<ENV>_MYSQL_USER/PASSWORD`; port 3306 is overridden by `_MYSQL_PORT`, the tunnel —
by `_WIREGUARD`. They call it by the full name — there will be no short one: the dispatcher looks by file only
in the tool directories (`.clacoto/tools/`, in non-migrated ones — and in the old ones), and this tool lives in the layer.

Exit codes: 0 — there is an answer, 1 — the registry did not let it through (an edit on prod is not bypassed
by any `--allow-write` if the registry asks for `prod_read_only`), 2 — the environment, service or
key was named wrongly, 70 — a defect. Without `--allow-write` the tool does not make an edit:
the query is checked with `mysql_query_read_only` before execution, not after. `--save` lays
a trace of the query into runs: sql, environments, sizes — the row values are not there.

The same module can be used from code too: `project_db_query(sql, env, service, ...)` — it will
load the registries from `.clacoto/tools/clacoto_` (or `src/...`), and without them — a `ValueError` with the file name: the tool guesses neither addresses
nor accounts.

The layer puts the run traces into `~/.cache/<project>/runs` (`project_run_save`,
`src/clacoto/project/project_run_artifact.py`): a file per launch, a name with a timestamp, rights 0600
in a 0700 directory, a name collision — a suffix, there is never an overwrite. Project
tools owe for the ready part — only the metadata dictionary; secret values must not
get in there.

## 9. The project doctor: is each access alive

With one command it answers "what died right now" — keys, hosts, the database, utilities — without CI
and before a release:

```bash
cct project.project_doctor                  # everything the project declared
cct project.project_doctor --env stage --only db
```

The project declares its checks in `.clacoto/tools/clacoto_/clacoto_doctor.py` with the function
`clacoto_doctor_checks()` (it may accept a named `env` — the doctor will substitute `--env`).
A check is `DoctorCheck(name, run, hint, group)`: `run()` with no arguments answers
`(ok, detail)`; an exception becomes an ❌ with a reason, `hint` is printed only under a fallen
line. The key values never appear in the report — only key names, hosts and failure
reasons. For the typical ones — factories: `project_doctor_key` (a key in `.env`), `project_doctor_host`
(the host resolves, with `port=` — also accepts connects), `project_doctor_database`
(`select 1` through `project.project_db`), `project_doctor_command` (a command in PATH),
`project_doctor_file` (a file in place).

No declared checks — the common ones from the environment registry run: the hosts of each role resolve,
and where there are `databases` — the keys `mysql_user`/`mysql_password` are declared (§7). Exit codes:
0 — everything alive is alive, 1 — there is an ❌, 2 — nothing to check (neither a declaration nor an environment registry).

## 10. Logs: where to look — the source, the backend — someone else's

```bash
cct project.project_logs "order AND timeout" --env stage --service orders
cct project.project_logs "500" --env prod --since 2h --limit 20 --json
```

Where an environment's logs lie, the project declares once in `.clacoto/tools/clacoto_/clacoto_logs.py`
with `LogSource` instances: `kind` — `'file'` (the layer reads the file itself) or `'opensearch'`
(the search delegates wholly to `opensearch_.opensearch_hits` — the layer does not set up its own Dashboards
client). `index_template`/`path` carry the `{env}` and `{name}` (service) templates, `auth_key`
— a field of the key `<PREFIX>_<ENV>_<field>` (§7): the cookie is taken from `.env.local` and not
printed outward; `service_filter` — the same `log_filter` from the service registry. The environment is not
declared in any source — a `ValueError` with the list of declared ones.

The session behind SSO is refreshed without hands: `project_logs_curl_cookie(curl_text)` parses
"F12 → Network → Copy as cURL" into `{url, headers, cookies}` — the quotes `'`, `"`, `$'…'`
and backslash line continuations; a jar file under `-b` is not readable.

`kind='command'` — an extension point: there is no executor in the layer, the project's declaration
file itself declares one.

## 11. What goes where: clacoto or `.clacoto/tools/`

Tied to this project (its database, its API, its files) — into `.clacoto/tools/`. Universal and without
a domain tie — into clacoto: there this project will find it, and the next one. The boundary
is decided by one question: "will the function move to another repository without edits?".

A project tool calls the layer with an ordinary import — the entry point's `PYTHONPATH` for this
is already configured:

```python
from text_.text_cyrillic import text_cyrillic_has   # we do not write our own `re`
```

The reverse dependency (the layer imports `.clacoto/tools/`) — an error, there is nothing to express it with except
the `PYTHONPATH` accident: the layer does not know the project names.

## 12. Recipes: saved chains

A chain of commands you run for the second time is worth saving into `.recipe/` (getting_started
§4) — the agent picks it up earlier than it assembles a new one. The directory is in `.gitignore`: a recipe is
a personal sequence, not a team's contract; a common recipe belongs to docs.

## 13. The log: `usage`

Every launch through `cct` is written into the common log `tool_usage`
(`project=<project name>`, a `run` with `rc`, seconds, a session id), every `find` — as a `find`
with finds; the arguments are never written. The project name — `CLACOTO_NAME`, not the entry's
name: the entry is common for all, there would be nothing to distinguish projects by without it. `cct
usage` folds the log by its own project: what is launched, what was shown and not needed,
`--probe` asks each tool a question with its description and finds "does not find" — a docstring
defect (§8 getting_started). The hook `claude_hook_tool_usage` skips the `bin/*` commands' launches:
the launch was already recorded by the dispatcher, it is not counted twice.

The log is **one machine-wide file** (`~/.cache/tool_usage/usage.jsonl`), not a file per project:
every record carries the `project` label and (since the `cwd` field was added) the working directory.
Searches of subagent consoles (DSH) land in the same file: the search writes the record itself
(`ToolFindProject.search`, the `tool_find` and `tool_find_steps` CLIs), and the session number comes
from `DSH_SESSION_ID` exactly as Claude Code's comes from `CLAUDE_CODE_SESSION_ID`.

### 13.1. Missing tools — candidates

A weak search (`weak`: the shared verdict of `tool_find_score`, below the one confidence floor
`search.found_min_percent` and the coverage/lead rules, the search did not trust its own output)
used to be printed as a raw query list. Now `src/clacoto/tool_/tool_usage_weak.py` counts
and clusters them, and `cct usage` prints a **"Missing tools — candidates"** table instead:

- normalization is the search's own folding: case, punctuation, Russian and English stop words
  (`tool_find`), stemming (`_stem`), the synonym table (`tool_find_synonyms.txt` + the learned
  cache) and the Russian→English map (`tool_find_ru_en.txt`) — "скриншот страницы" and
  "screenshot page" become one token set;
- near-duplicates group by token overlap (Jaccard) against the cluster's first query; the threshold
  is configurable (`--jaccard`, default 0.6); queries that normalize to no tokens group by text;
- per cluster: times, distinct days, distinct sessions, distinct projects, first/last seen,
  up to 3 example phrasings, and the best hit the search ever offered (top hit + score);
- ranking: `count × max(sessions, 1) × 2^(−age_days / 14)` — repeated and recent first;
- class: `no_tool` — the best score stays below 0.3 (or nothing was shown): write a new tool;
  `described_with_other_words` — a decent hit exists but nobody ran it: fix that tool's
  docstring / "Search:" line instead of creating a new one. A `followed` mark means a shown hit
  was run within the outcome window after all — such a cluster is not a gap.

```bash
cct usage                          # summary + the top candidate clusters + a short "Tool decisions" top list
cct usage --weak                   # all clusters, no top cap
cct usage --decisions              # the full unified tool-decisions report (§13.3)
cct usage --json                   # the machine contract: the whole decisions report (§13.3)
cct usage --pending                # one cheap line "N new tool decisions (…)" for a hook
cct usage --decide <id> accept|reject|later|done [--note …]   # settle one decision (§13.3)
cct usage --with-synthetic         # include the synthetic records (probes, card searches)
cct usage --all-projects           # the whole machine journal, projects column added
cct usage --all-projects --roots /path/one /path/two   # only events whose cwd lies under the roots
cct usage --jaccard 0.8            # a stricter grouping threshold
```

The candidate clusters are one input to the unified **tool decisions** report (§13.3): the
retrospective and `cct usage` are one system, and every signal — weak clusters, crashes, untouched
tools, contributed signals — is weighed together there. A short top list of those decisions rides
along with the default `cct usage` output.

There is no project registry on the machine: the journal itself is the source of the projects
(the `project` labels, the `cwd` for old records without a label). `--roots` is the way to name
the projects explicitly when the label is not enough; an old record without `cwd` cannot be
placed and does not pass the `--roots` filter. The same flags exist on the layer CLI
(`python3 -m clacoto.tool_.tool_usage`).

### 13.2. The weak-cluster contract (`tool_usage_weak_contract`)

This is the versioned shape of the candidate clusters — the building block the decisions report
(§13.3) folds in, returned by `tool_usage_weak_contract`. Since the unified report landed,
`cct usage --json` emits the **whole decisions report** (§13.3), not this cluster list alone.
It is versioned: a reader must check `version` before trusting the fields; a breaking change of
the shape raises the number.

```json
{
  "version": 1,
  "generated": 1760000000,
  "days": 30,
  "scope": "project",
  "jaccard": 0.6,
  "finds": {"total": 100, "weak": 12, "zero": 3},
  "projects": ["acme"],
  "clusters": [
    {
      "key": "capture page",
      "count": 5, "days": 3, "sessions": 2,
      "projects": ["acme"],
      "first_t": 1759000000, "last_t": 1759900000,
      "first": "2026-10-02", "last": "2026-10-12",
      "examples": ["screenshot page", "take a screenshot of the page"],
      "marks": [[1759900000, "acme", 0], [1759000000, "acme", 0]],
      "session_ids": ["s-1", "s-2"],
      "best": {"score": 0.42, "hit": "clacoto_tools.web_.web_shot"},
      "class": "described_with_other_words",
      "followed": false,
      "rank": 8.57
    }
  ]
}
```

| Field | Meaning |
|-------|---------|
| `version` | the contract version (currently 1) |
| `generated` | unix time of the report |
| `days` | the window the journal was loaded for (0 — all time) |
| `scope` | `project` or `all-projects` — how the events were selected |
| `jaccard` | the grouping threshold used |
| `finds` | search totals of the loaded events: all, weak, without hits |
| `projects` | the distinct project labels of the loaded search events |
| `clusters` | ranked cluster rows (below); an empty journal gives `[]` |
| `clusters[].key` | the canonical tokens sorted and joined (`raw:<text>` for stop-word-only queries) |
| `clusters[].count/days/sessions` | times; distinct local dates; distinct non-empty session ids |
| `clusters[].projects` | sorted distinct project labels of the cluster (cwd basename when absent) |
| `clusters[].first_t/last_t` | unix times of the first and last search of the cluster |
| `clusters[].first/last` | the same as local `YYYY-MM-DD` dates |
| `clusters[].examples` | up to 3 most frequent phrasings (ties — the freshest) |
| `clusters[].marks` | one `[t, project, who]` per event of the cluster (`who` 0 — the journal; the decisions report appends `1` rows for contributed signals): the stamps a renderer buckets per day×project without regrouping |
| `clusters[].session_ids` | up to 256 distinct session ids behind `sessions` — the decisions merge unions them with the signal sessions, so a merged row counts distinct sessions truly |
| `clusters[].best` | the top hit and the coverage score of the best-covered search of the cluster |
| `clusters[].class` | `no_tool` or `described_with_other_words` (the remedy is in the name) |
| `clusters[].followed` | a shown hit was run within the outcome window after a cluster search |
| `clusters[].rank` | `count × max(sessions, 1) × 2^(−age_days / 14)`, rounded to 2 |

⚠ The phrases in `examples` are people's queries: a report shown to a human outside the project
must not quote them (counts and cluster sizes are safe). The journal stays read-only for this
whole path — nothing is written by `usage`.

### 13.3. The unified tool decisions (`--decisions`, `--json`)

`src/clacoto/tool_/tool_usage_decisions.py` folds **every** signal into one ranked list of
decisions — the retrospective and `cct usage` are one system. Four kinds, each a different remedy:

| Kind | Source | Remedy |
|------|--------|--------|
| `create` | a weak cluster with no same-project target (including class `no_tool`, and a `described_with_other_words` hit that belongs to the shared layer or another project); contributed `searched_not_found` / `hand_written` / `gate_block` / `suggestion` (§13.4: a standalone one must be repeated or this project's own); a `time_sink` only adds minutes to a matching row | write a new tool |
| `improve_description` | a weak cluster of class `described_with_other_words` whose best hit is the SAME project's own tool and whose namespace or summary shares a concept token with the query; a tool the search shows but nobody runs **and** whose package siblings do not convert shows to runs (and not rare by design); or a `create` intent that names an existing tool whose nearest match clears the search's found threshold **and** is the same project's tool covering the need (the tool lacks an option or behaviour — extend that tool, do not create another) | fix the docstring / "Search:" line, or extend the existing tool |
| `fix` | a tool that crashes — return code 70 (`tool_run`'s unhandled exception), a signal (negative rc or the shell 128+N convention), or a code the tool declares a crash; every other non-zero code is a working refusal, not a crash | fix the crash; counts, distinct days, the last error line when a contributed signal carries it |
| `remove_merge` | a tool never shown **and** never run over a long window (`--remove-days`, default 60); never a bench / test / fixture; a tool younger than the window (its first git commit date, or the file mtime when untracked) is not a candidate until it is older than `remove_days` | retire or merge — low priority, only listed |

Each decision carries:

- `id` — a stable 12-hex hash of `kind + normalized key`: the same intent keeps its id across runs;
- `weight` — a configurable formula:
  `occurrences × max(sessions, 1) × (1 + project_bonus × max(projects − 1, 0)) × 2^(−age_days / half_life) + minutes_weight × minutes_lost`
  (defaults `half_life 14`, `project_bonus 0.5`, `minutes_weight 0.1`; override with `--weights '{"half_life":…}'`);
- `evidence` grouped by source — `search_journal`, `run_journal`, `inventory`, `contributed`
  (each contributed item names its source, card/session id and date); a `search_journal` item
  carries `search_queries` — every distinct search text behind the cluster, newest first,
  each with its best hit and score (the human nudge quotes them; `examples` keeps the top three
  most frequent phrasings);
- `nearest` — the nearest existing tools, found by running the layer search on the cluster's
  representative query (a diagnostic lookup: it is guarded with `TOOL_USAGE_OFF=1` so it writes
  nothing to the journal); each row carries `key`, `summary`, `weight` and the search `confidence`;
- `improve_from_create`, `improve_tool`, `missing`, `intent_key` — when a `create` intent is
  reclassified as `improve_description` because it literally names its nearest same-project tool
  (the module stem, spaces/hyphens folded to underscores), that match clears the found threshold
  (default 80), and the target's namespace/summary shares a concept token with the intent: the row
  keeps the original decision `id`, names the target module, keeps the missing option/behaviour as
  `missing` and the original intent key in `intent_key`, so an owner answer recorded for the old
  id still reaches it. A generic query whose top search hit merely shares tokens stays CREATE, and
  a hit in the shared layer or another project is never an IMPROVE target of this project's report;
  `improve_tool` also names the target of a `described_with_other_words` weak cluster that passes
  the same same-project + topic-affinity gate;
- `suggest` (for `create`) — a name and place per `docs/rule/code.md` §2.1 / `docs/rule/naming.md`:
  a file carries only objects (`object[_object…]`), starts with its folder (namespace) word and
  never an action verb (actions live in function names). The concept tokens minus the action words
  form the object chain (up to three words); no object word remains — the suggestion is **omitted**
  rather than invented. A project tool (`.clacoto/tools/<ns>_/<name>.py`, the trailing underscore
  kept) when the intent is seen in one project, a universal layer tool (`src/clacoto/<ns>_/…`) when
  it spans two or more.

Contributed signals merge into a `create` decision by token overlap (the same Jaccard threshold as
the clusters), so "fax to email" folds into the "send a fax to email" cluster; a `time_sink` adds its
minutes to the weight. The retire kind needs a window long enough to prove "never" (`days == 0` or
`days >= remove_days`); a shorter window lists no retire candidates. The tool's own age is part of
the proof: a tool younger than `remove_days` — its first git commit date, or the file mtime when
untracked — is not a retire candidate yet, "never" needs a window longer than the tool's own life.

**Settling decisions** — state lives outside any repo, in `~/.cache/clacoto/usage/decisions.json`
(`TOOL_USAGE_DECISIONS_STATE` overrides):

```bash
cct usage --decide <id> accept [--note …]   # prints a ready English subagent task text
cct usage --decide <id> reject [--note …]   # never shown again
cct usage --decide <id> later  [--note …]   # hidden; resurfaces after 7 days OR when weight grows ≥ 50%
cct usage --decide <id> done   [--note 'commit …']   # terminal: the work is finished
```

The human answer to a Stop-nudge question has its own small CLI:

```bash
cct-loop-answer <id> yes|later|never
```

`yes` records `accept` and prints the ready task; `later` records `snooze` for
`loop.answer_later_days` days (default 7, bounds 1..365); `never` records `reject` and suppresses
the decision for good. Every answer appends one `loop.answer` journal event with the machine facts
only (id, choice, action, kind, key, name, days — never the prompt or the question text). The
nudge's ask text names the plugin-root runner with its decision id (never the project's
pinned `cct`), and the ask journal carries the same id. A converted `create` → `improve_description` keeps its id, so an answer given for the
original create id still settles the improve row.

**The settle-time lifecycle.** An accepted or done decision **leaves the active list**: the
journal events before its settle time (`ts` in the state entry) no longer feed it. It
**re-opens** (status `new`, flag `reopened`, only post-settle evidence counted) when evidence
arrives AFTER the settle time — new crashes of that tool after the fix, new weak searches of
that intent after the description change. Quiet since settle:

* an accepted `improve`/`fix` is shown as **`ready_to_close`** — the report suggests
  `--decide <id> done` (the automatic check: no crash since the settle / the intent's queries
  are no longer weak);
* an accepted `create` is marked `done` when a tool of the suggested name appears in the
  inventory, and stays `accepted` (in the `settled` list) while the tool is still to write;
* a shown-but-never-run `improve` whose tool ran after the settle resolves entirely — the
  absence claim is no longer true, the row disappears;
* `done` stays done until post-settle evidence re-opens it (a regression).

`done` works on a ready-to-close or settled row, and even on an id whose evidence left the
report window entirely — the state file knows it. Settled ids are stable across settle and
re-open. The state file is schema-versioned (`_schema: 2`); a legacy file is migrated on the
next write — ids, actions and notes kept (`accept` stays `accept`), the pre-migration original
backed up to `decisions.json.bak` first. A read never rewrites the state.

The accept task text names the tool, its place, the nearest tools to reuse, the evidence, and the
layer rules (a test next to the code, a "Search:" line, public-before-private, verify `cct find`
finds it). `--pending` prints one cheap line — `N new tool decisions (create X, improve Y, fix Z)` —
for a hook; it counts only new `create`/`improve`/`fix` (never `remove`), exits 0, and is cached
keyed by the journal and state mtimes, **the project root, the inventory stamp (size + a digest
of the module names) and the signals fingerprint (count + the newest record stamp)** — a fresh
retro record or a tool added to the catalog re-opens the line, and one project never reads
another project's count (`~/.cache/clacoto/usage/pending.json`). `--pending --json` answers the
line together with the key it was served under: `{line, key, cached}`.

Every report call — `--decisions`, `--json`, `--pending`, `--decide`, `--apply` and the default
top list — passes the **real tool catalog** as the inventory (`tool_usage_decisions_inventory`:
the project's own tool roots ∪ the installed extensions' floors ∪ the shared layer, one row per
module). An empty inventory used to degrade the topic gate to a no-op in the layer CLI while the
project CLI gated — the same command answering ~1250 one-shot creates in one place and 7 in the
other (§13.4).

The `--json` whole-report contract (versioned, `version` currently 1):

```json
{
  "version": 1, "generated": 1760000000, "days": 30, "scope": "project",
  "jaccard": 0.6, "remove_days": 60,
  "weights": {"half_life": 14.0, "project_bonus": 0.5, "minutes_weight": 0.1},
  "finds": {"total": 100, "weak": 12, "zero": 3},
  "counts": {"create": 2, "improve_description": 1, "fix": 1, "remove_merge": 1,
             "active": 5, "new": 4, "new_create": 2, "new_improve_description": 1,
             "new_fix": 1, "ready_to_close": 0, "accepted": 0, "done": 0, "settled": 0},
  "decisions": [
    {"id": "d302401892ec", "kind": "create", "key": "email fax send",
     "title": "send a fax to email", "status": "new", "weight": 5.71,
     "occurrences": 3, "sessions": 2, "projects": 1, "days": 2,
     "first_t": 1759000000, "last_t": 1759900000, "first": "2026-10-02", "last": "2026-10-12",
     "minutes": 12.0,
     "marks": [[1759900000, "shop-api", 1], [1759899000, "shop-api", 0]],
     "evidence": {"search_journal": [{"count": 2, "examples": ["…"], "best": {"score": 0.0, "hit": null}}],
                  "contributed": [{"source": "retro", "kind": "time_sink", "date": "2026-10-12",
                                   "card": "card:1", "minutes": 12.0, "note": "…"}]},
     "nearest": [{"key": "email_address_from_name", "summary": "…", "weight": 3.45,
                  "confidence": 100.0}],
     "suggest": {"name": "email_fax", "place": ".clacoto/tools/email_/email_fax.py",
                 "scope": "project", "rule": "docs/rule/naming.md"}}
  ],
  "ready_to_close": [],
  "settled": []
}
```

`decisions` holds the active rows (status `new`, including re-opened settled ones with
`reopened: true`); `projects` counts REAL projects only — the one attribution rule
(`tool_usage_event_project`) prefers the record's cwd (folded to its repo root) over a stale
inherited label and treats a bench/probe label naming the writer module (`tool_find`,
`tool_find_steps`) as no project: the fake second label used to double the count and mark a
single repo's create `universal`;
`marks` — one `[t, project, who]` per piece of evidence (`who` 0 the journal,
1 a contributed signal) — is what the base's Retro section buckets into its day×project marks, so
the page, the pending line and this report read one grouping; `ready_to_close` the accepted improve/fix rows quiet since settle; `settled`
the `accepted` and `done` rows (each carries `settled_t`, `settled`, `settle_note`). Rejected and
hidden `later` decisions are dropped. ⚠ `title`, `examples`, `search_queries` and contributed
`note`/`what` are people's words: a report shown to a human outside the project must not quote
them — counts, ids and weights are safe. The journal stays read-only; only `--decide` and
`tool_.tool_loop_answer` write the state file.

#### 13.3.1. Noise filters (derived from the live journal)

A raw journal proposes mostly noise — bench probes, foreign-topic queries, working refusals read as
crashes, rare-by-design tools read as defects. Seven filters keep only real decisions; every
threshold below was measured on the live journal (`~/.cache/tool_usage/usage.jsonl`), not invented.

1. **Synthetic events are not evidence.** A bench / A-B probe / measurement run is marked at the
   source: `TOOL_USAGE_SYNTHETIC=1` makes `tool_usage_log` write `synthetic: true`, and
   `tool_find_bench` / `tool_find_semantic_measure` wrap their probes in `tool_usage_synthetic_scope`.
   Agent-card work is marked the same way, with an `origin` label: a DSH agent shell
   (`DSH_SHELL=1` without a Claude Code console session → `dsh-subagent`), a DSH board card
   session (`continuous-…` session id → `dsh-session`), and a call from a
   `.claude/worktrees/dsh-*` card worktree (`dsh-worktree`). The last two rules are decidable
   from the record alone, so old unmarked records are judged by them at read time
   (`tool_usage_synthetic_origin`); the journal history is never rewritten. The stats, the weak
   clusters and the report drop synthetic events (`tool_usage_event_live`); `--with-synthetic`
   shows them. A session-less event is **not** blanket-dropped: the journal shows real intents
   recorded without a session id (8 of 12 session-less weak clusters of a consumer project are genuine
   intents), so the probe-like ones fall to the junk filter and the topic gate instead.
   An agent that wants a search out of the evidence opts out explicitly: `CLACOTO_USAGE_PROBE=1`
   (or `cct find --probe`) marks the search synthetic at the source (`origin: probe`) — intent is
   never guessed from the query text; a real session without the marker keeps its searches real.
2. **Junk queries never become `create`/`improve`.** A query that folds to fewer than
   `TOOL_USAGE_DECISIONS_MIN_TOKENS` (2) concept tokens is junk — punctuation only, a single letter,
   or a lone tool/package name. The weak-query token histogram (189 weak searches) puts every junk
   probe at 0–1 tokens (`...`, `db`, a CJK-only probe, a lone Russian verb, `a`, `b`) and real intents at 3+.
3. **The topic gate: a query must be about *this* project's tools.** A weak cluster (and a new
   contributed `create`) is kept only when a concept token lands in the inventory vocabulary —
   module-name words plus summary content words, stemmed, minus the generic words
   `TOOL_USAGE_DECISIONS_GENERIC_WORDS` (`page file open log token once local modul`, the words
   observed to give false affinity in the code-map / bench noise). Without an inventory the gate is
   skipped. This drops the mermaid / code-map / fax / git-history / `py_modules` queries while keeping
   every real intent of a consumer project (provider, brand, dlq, dead-letter, sentry, opensearch, deploy …).
4. **Shown-but-never-run needs a sibling ratio or by-design rarity.** A tool shown but never run is a
   description defect only when its package siblings do **not** convert shows to runs: it is
   suppressed when `sibling_runs ≥ sibling_shown × TOOL_USAGE_DECISIONS_SIBLING_RATIO` (1.0). On the
   journal `release_` siblings run 166 / shown 134 = 1.24 (healthy → `release_branch` suppressed),
   `deposit_` siblings run 22 / shown 97 = 0.23 (under-run → kept). A tool may also declare itself
   rare by design (`Rare: …` in its docstring) and is then never flagged.
5. **Never retire a bench / test / fixture.** A module whose short name carries a
   `TOOL_USAGE_DECISIONS_NON_TOOL_WORDS` token (`bench test tests fixture fixtures`) is never a
   `remove_merge` candidate (and never a shown-but-never-run `improve`). Matched on underscore words,
   so `latest_news` is not mistaken for a `test_` module.
6. **Crash vs refusal.** A crash is return code 70 (`tool_run`'s unhandled exception), a signal
   (negative rc, or the shell 128+N convention), or a code the tool declares a crash. Every other
   non-zero code is a working refusal (not found / bad args / a gate) — `logs_` rc 3/4,
   `circleci_` rc 4/5/6, `tool_typo` rc 23 are refusals, not crashes. The split is shared with
   `tool_usage_stats` (`tool_usage_is_crash`).
7. **Suggested names follow the grammar, or are omitted.** See the `suggest` field above: object
   words only, file starts with the folder word, no action verb, no `task_task` / `count_error_issu`
   nonsense; no valid object name — `{}`.

**Docstring declarations** a tool may carry (read from the module file named in the inventory):

```
Crash codes: 3 4        # these return codes are crashes for this tool (override the default)
Refusal codes: 3 4 5 6  # documented working refusals (the default for any non-zero non-crash code)
Rare: <reason>          # rare by design — never flagged shown-but-never-run
```

On a consumer project's journal these filters take the active report from 60 to 35 decisions (current state)
and from 68 to 36 with an empty state: `create` 7→2 (the four junk probes and the mermaid query
dropped), `improve_description` 44→22 (the code-map / fax / git noise and `release_branch` dropped),
`fix` 15→11 (the refusal-only tools dropped), `remove_merge` 2→1 (`clacoto_find_bench` guarded).

### 13.4. Contributed signals: the `usage_signals` extension seam

A plugin contributes signals by **declaring a provider the base can discover** — the primary
route is the one extension resolver (`docs/guide/extension_contract.md` §4): the `usage_signals = "module:func"`
field of a `clacoto.extensions` registration (pip mode) ∪ the `usage_signals` rows of an installed
plugin's `.clacoto/stats_sections.json` sidecar (plugin mode). So a consumer venv that only
`pip install`s the layer and its extensions gets the contributed signals — the old floors-only
route (`claude_hook_ext_*` on `sys.path`, walked by `claude_plugin_ext`) is kept as the checkout
fallback and runs only when the resolver names no provider. `tool_usage_decisions_signals` calls every
provider failure-soft (a provider that throws is skipped, a malformed record dropped, identical
rows from two addresses counted once); no extension — nothing contributed.

`cct usage --signals-check` prints the feed: one line per source with its mode, row count and
import/call failure, the unique total, and the count of rows deduplicated.

Each record is normalized to this versioned schema (`version` 1):

| Field | Meaning |
|-------|---------|
| `source` | the contributing plugin's name (free text) |
| `ts` | unix time of the signal |
| `session` | the session id (optional) |
| `project` | the project label (optional — a path or a name; §13.3 attribution) |
| `kind` | `searched_not_found` \| `hand_written` \| `gate_block` \| `time_sink` \| `suggestion` |
| `query` / `what` | the intent text (a search query, or what was hand-written / lost time on) |
| `minutes` | minutes lost — meaningful for `time_sink` (float, default 0) |
| `card` | a card / task id linking the signal back to its source (optional) |
| `note` | a free note; for a crashing tool this may carry the last error line |
| `proposed` | optional `{name, namespace, scope}` — the name the card chose for the missing tool; the base validates it against the naming rules and the live inventories before using it |

`searched_not_found`, `hand_written`, `gate_block` and `suggestion` become `create` candidates
(merged into an existing one by intent overlap); `time_sink` only adds its `minutes` to a matching
decision's weight — it never opens a row of its own. A record with an unknown `kind`, or no intent
text (except `time_sink`), is dropped.

Two gates stand between the machine-wide store and a storm of one-off rows (§9.2):

* **Attribution.** In a project-scoped report (`cct usage` in a project, `--decisions` without
  `--all-projects`) a signal whose `project` names this project stands on its own; a signal naming
  another project, or with no project, opens a candidate only when the intent is **repeated** —
  seen in `TOOL_USAGE_DECISIONS_SIGNAL_INTENTS_MIN` (2) or more records. `--all-projects` treats
  nothing as own, so it lists the recurring intents alone.
* **Topic gate.** A standalone candidate must share a concept token with the inventory vocabulary
  (the real tool catalog, §13.3) like a weak cluster does; a junk query is dropped first.

## 14. Claude Code hooks

The gate `claude_hook_gate_find_first` requires that a search went through in the transcript
before writing a function, and recognizes `cct find` (the pattern `(?:.clacoto/)?bin/[\w.+-]+\s+find`
knows no name — it recognizes the old `bin/project_ai find` of non-migrated projects too). The recipe-hint hook (§10
getting_started) reads the same log lines as `usage` does — its own project in them is not
a separate world. They are set up not by hand: `setup --claude-hooks` (§0) appends the missing ones
to the project's `settings.json` (`=user` — to the user's), preserving the existing entries and the JSON
file's foreign keys.

## 15. Moving a script into a tool

A script `scripts/rebuild_cache.py` that is launched by hand is a candidate for `.clacoto/tools/`:

1. move the body into `.clacoto/tools/<ns>_<affair>.py`, split it into public functions with `Args`/`Returns`
   (a script's linearity is `_main`);
2. the docstring's first line — an intention wording, by the query with which one would ask it;
3. the script's argparse arguments — into `_main`, `sys.exit(_main())` in the `__main__` guard;
4. a test `NAME_test.py` next door — on the pure functions, without launching the CLI;
5. `cct list` — that it is visible, `cct find "<intention>"` — that it
   is found, `pytest .clacoto/tools` — that it works; clear the old call paths (`python scripts/...`)
   from docs and cron in the same commit.

## 16. A new tool in five steps

- [ ] 1. `cct find "<what you need>"` — maybe the ready thing already exists (in `.clacoto/tools` or in the layer);
- [ ] 2. the file `.clacoto/tools/<ns>_<affair>.py`: a docstring first line in human words, functions with
      the namespace prefix, `_main` + the `__main__` guard;
- [ ] 3. a test `.clacoto/tools/<ns>/<ns>_<affair>_test.py` next door;
- [ ] 4. `pytest .clacoto/tools` and `cct find "<intention>"` — saw the search — accepted;
- [ ] 5. a commit: the tool, the test, (if the topic is new) a line into the project's CLAUDE.md.

## 17. A task report: spec → check → md/PDF → publication

```bash
cct project.project_report check spec.json
cct project.project_report render spec.json --out out/ --formats md,pdf
cct project.project_report publish spec.json --out out/ --yes
```

A report's form — `spec.json`: `title`, `task` (the task key — an opaque string), `author`,
`kind` and `steps`; in a step — `title`, `text`, `shots` (frames, paths relative to the spec),
`arrows` (frames with captions on the frames) and `highlights`. `project_report_save` does not overwrite
an existing spec — the same O_EXCL the run traces have (§8). `check` lists the problems
before the first outward action: empty steps, missing frame files, a twice-taken frame name,
arrows onto foreign frames, and the steps mandatory for the report's kind. `render` lays `report.md` and
`shots/` (the arrows are drawn by `image_.image_arrow` on copies — the originals are untouched), the PDF is printed
by the common `pdf_.pdf_report`. `publish` — only with `--yes` (a report goes outward forever), first
the mandatory `check`; where to publish — a `ReportPublisher` the project declares itself in
`.clacoto/tools/clacoto_/clacoto_report.py` (`clacoto_report_publisher()`, the kind rules —
`clacoto_report_rules()`): the ground, the keys, the comment format — the layer does not
guess a project's ground. Only the portable `ReportFolderPublisher` (a copy into a local
folder, `--folder`) lives in the layer — for practice. Every `publish` leaves a trace in runs (§8).

## 18. A task release: the ladder branch → pr → checks → merge → tag → deploy → verify

```bash
cct project.project_release plan SHOP-1
cct project.project_release status SHOP-1 --env stage
cct project.project_release run SHOP-1 --until merge --apply
cct project.project_release run SHOP-1 --until deploy --env stage --apply
```

A release — a task across all the services touched: the touched ones are those having a branch
with the task key on the origin (`branch_fmt`), and while there are no branches — all from the `ServiceRegistry` (§7). The rungs
go in order, one rung outward. The Git/GitHub rungs are common (branches, PRs, checks, tags —
`commit_`/`circleci_`, wrapped into a replaceable `GithubOps`), and only the project knows the meaning
of `deploy` and `verify`: it declares a `ReleaseFlow` subclass in
`.clacoto/tools/clacoto_/clacoto_release.py::clacoto_release_flow()` — there also the PR base, the branch
name, the tag rule (`next_tag`, by default semver + patch) and `deploy_state` for
idempotency. Safety is the essence: a `run` without `--apply` — a dry-run, nothing outward;
execution reaches exactly `--until` and not further; a deploy into a live environment by the `EnvRegistry` —
only with `--yes-prod` (the flow's flag `prod_deploy_requires_confirm` defaults to True), and the guard
fires before the first outward step, not in the middle of the ladder. `status` determines
the done part (the branch on the origin, the PR merged, the checks green, the merge reachable from the base, the tag on the base's
head), a rerun skips these rungs. Every executed step leaves a trace in runs (§8).

## ⚠ Pitfalls

- **A module without a `__main__` guard does not launch by a short name** — it is marked
  in `list`, but from the podium this is not visible: the check `cct <name>` after an edit is mandatory.
- **An empty module docstring the search does not find** — `list` will show it, `find` by an intention
  will pass by; the "docstring empty" mark in `list` — exactly about this.
- **A full name with a dot — first the file, then the import**: `find_spec` executes
  the package's `__init__.py`; if the package has a heavy `__init__`, the full name pays with that import.
- **`find` without your own search file ranks only the layer's function docstrings + modules
  by default** — a project with registries and docs tables of contents silently loses them from the output;
  set the class up the day the project has something to say.
- **A long move — a double truth**: while the old roots were not moved by `migrate`, the tools
  are looked up in all of them at once, and same-named modules in `.clacoto/tools/` and the old directories — a refusal
  of the short name ("call it by the full one"); move the layout whole, not file by file.
- **`init` never overwrites** — after the templates are edited in clacoto an existing
  project will not get them: diff the templates by hand (`git diff .clacoto/core/src/clacoto/project/template`).
- **The log is common across all projects**, and the entry is now one for everyone: only the `project`
  field distinguishes them (`CLACOTO_NAME` or the root's name). `usage` without its own project lies
  with the volume of foreign launches — a filter by project name is built into `usage` silently.
- **`{env}` in the registry templates — the environment's prefix, not its name**: `'{env}db.shop'` on prod
  becomes `db.shop` (the prefix is empty); environment names not fitting the `dev-` rule
  are fixed by `env_prefix`, and databases like `orders_dev` are written through `{name}`.
- **One package name in the project and in clacoto without glue — a quiet PYTHONPATH war**:
  the winner takes the package entirely, and the second half silently disappears from the import;
  `init` stitches in `extend_path` (`created`/`appended` in the report), but the edit of your own
  `__init__.py` after that is worth reviewing.
- **The layer's tools are called by their full name**: `cct project.project_db` —
  there will be no short `db`, the dispatcher looks by file only in the tool directories; code 1 of `project_db`
  — it is a registry refusal (an edit on prod), not a breakage.
- **`clacoto_doctor_checks` is looked up by name**: a function named otherwise (say,
  `shop_checks`) is not picked up — the doctor silently goes to the common checks from the registry.
- **`{env}` in a `LogSource` — the environment's prefix** (as in the hosts, §7): `shop-{env}-logs-*` on
  prod will become `shop-logs-*`; prod indexes with another name are written through `{name}`.
