# Where to start — attach the layer, run setup, search your own tools

> Attach the layer as a submodule, run one setup command, then search. The rest of the guide
> explains what setup laid out and where each next topic lives.

Search: attach clacoto to a project, first setup of a project, clone a project with clacoto, remove the layer, move from the old layout

## 1. Before you start

You need git, a Python interpreter that can import the clacoto layer (the plugin's environment or
a checkout's `.venv`), and network access for the submodule and the layer requirements. With the
clacoto plugin installed, `cct` is on `PATH` and `cct setup` is the normal door. Without the
plugin, call the setup script inside the layer and point it at a suitable interpreter with
`CLACOTO_PYTHON`.

The project should have no `.clacoto/` yet, or an existing one that you are ready to migrate.

## 2. Steps

1. From the project root, attach the layer and run setup:
   ```bash
   cd <your-project>
   git submodule add <clacoto-url> .clacoto/core
   cct setup --claude-hooks
   git add -A && git commit -m "Clacoto: project tools"
   ```
2. Without the plugin, replace the `cct setup` line with the setup script and a suitable
   interpreter:
   ```bash
   CLACOTO_PYTHON=<python with clacoto_tools> \
     .clacoto/core/src/clacoto/project/bin/cct_setup --claude-hooks
   ```
3. Search the inventory and the example tool:
   ```bash
   cct list
   cct find "one-off database query"
   cct find "say hello"
   ```
4. If the checklist's `Semantic search` line says `missing: …`, ask the human first: it
   gives search by meaning (the same request in other words) for about 720 MB, once per
   machine, everything locally. On a yes, run
   `python -m clacoto.tool_.tool_semantic_install --apply`; on a no, go on — search by
   words already works.

`setup` creates the project tools scaffold under `.clacoto/tools/`, the machine file
`.clacoto/.env`, `conftest.py`, the layer key example, and the project `.venv`; it installs the
layer requirements and, with `--claude-hooks`, merges the Claude Code hook dispatcher into
`.claude/settings.local.json`. It is idempotent: existing files are skipped, missing ones are
created, and the checklist tells you what still needs a person. The full file list, flags, and
checklist semantics are in [`../tool/project_setup.md`](../tool/project_setup.md).

The project's own tools come first, then the shared layer. `cct <module> --help` shows a tool's
arguments. The module contract, namespace rules, and the move from a script are in
[`project_tools.md`](project_tools.md).

## 3. Check

```bash
cct setup --json
```

Read `ok` and the `checks` list. Exit code `0` means no failed check; `❌` lines carry the fixing
command. A normal machine has the `~/.local/bin/cct` link, the project a working `.venv`, the ignore lines, the machine file,
`CLAUDE.md`, the declarations, and the search class. `➖` is optional and does not fail the run.
A first search must return the example tool:

```bash
cct find "say hello"
```

If it returns nothing, check that `cct` is the plugin entry or the project script, and that the
search class is at `.clacoto/tools/clacoto_/clacoto_find.py`.

## 4. If it fails

| Symptom | Cause and fix |
|---------|---------------|
| `ModuleNotFoundError: No module named 'clacoto_tools'` | The setup interpreter cannot import the layer. Use the plugin's `cct`, or set `CLACOTO_PYTHON` to an environment where `clacoto-tools` is installed. |
| `ModuleNotFoundError: No module named 'tool_'` | A layer module was run without the layer on `PYTHONPATH`. From a project use `.clacoto/core` (and `.clacoto/tools` for its own tools); from a layer checkout run from the checkout root or set that root. |
| `cct: command not found` | The plugin is not on `PATH`. Use the layer's setup script, or add the plugin's bin directory to `PATH`; `setup --force-bin` creates `~/.local/bin/cct`. |
| `❌ cct` in the checklist | The `~/.local/bin/cct` link is missing and setup refused to create one from a temporary checkout or a `.claude/worktrees/` path. Run from a normal project path or install the plugin. |
| Hooks were skipped | The plugin already provides the hooks; the checklist says so. Remove `--claude-hooks` only if you do not want project-local hooks. |
| `setup` exits `1` | Fix the `❌` lines and rerun; `--json` names each check. |
| The example tool is not found | The search class or the tool directory is missing. Run `cct setup` again and read `skipped` lines; an existing broken file is not overwritten. |

## 5. A colleague's clone and detaching

A recursive clone plus setup:

```bash
git clone --recursive <repository>
cd <repository>
cct setup --claude-hooks
```

If the clone was not recursive: `git submodule update --init --recursive`.

To detach the layer, remove its hooks from `.claude/settings.local.json` (setup keeps a
`settings.local.json.bak-*` before editing), then:

```bash
git submodule deinit -f .clacoto/core
git rm -f .clacoto/core && git rm -f .gitmodules
rm -rf .git/modules/.clacoto/core
```

The project's `.clacoto/tools/` and its `.venv` stay. Tools that import the layer stop working
until the layer is attached again.

## 6. Moving from the old layout

If the layer is a root `clacoto/` or `py_modules/` submodule, or the tools still live in
`.clacoto/src/` or another old directory, run `cct migrate` first. It prints the plan without
`--apply`; `--apply` moves the layer and tool directories into `.clacoto/core` and
`.clacoto/tools/`, rewrites known paths, and removes the former compatibility link. `--submodule`,
`--layout`, `--from-src`, and `--compat-link` select one kind of move; read the plan before
applying. Restart running containers whose `PYTHONPATH` or mounts name the old paths — an old
container may still mount the layer at `/app/clacoto`.

## 7. What to read next

- [`project_tools.md`](project_tools.md) — layout, module contract, launching, search, new tools.
- [`project_config.md`](project_config.md) — `.env`, `.env.local`, `.clacoto/.env`, key names.
- [`project_hooks.md`](project_hooks.md) — the search hook and how to turn it off or check it.
- [`project_usage.md`](project_usage.md) — the journal, weak queries, and tool decisions.
- [`../tool/project_setup.md`](../tool/project_setup.md) — the setup command in detail.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1c78a84a
-->
