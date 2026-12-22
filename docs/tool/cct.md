# cct — the one command that finds a project and runs a tool in it

> `cct` is the project-aware launcher: it finds the project root, puts the project's own code
> and its `.clacoto/tools/` first on the import path, and then runs one of the layer's tools,
> the project's tools, or a dispatcher command. The console script `cct` and the plugin's
> `bin/cct` speak the same arguments; only the way they find the root differs.

Search: cct command launcher, run clacoto tool by name, cct find and cct list, cct commands list, cct project root dispatch

## 1. What it is for

Use `cct` when you know the **question** but not the module name: `cct find` searches the
project's tools and the layer; `cct list` shows what is runnable; `cct <module> [args]` runs
a module by its short name. Use a direct `python -m …` only for a module that is not in a
project's tool roots.

## 2. Commands

| Command | What it does |
|---|---|
| `cct` | prints the short usage |
| `cct find "<what you need>"` | the lexical search over project and layer tools |
| `cct list` | every runnable tool with its description |
| `cct usage [options]` | the usage/decisions report |
| `cct stats [options]` | the report model and HTML page (see [tool_report.md](tool_report.md)) |
| `cct status [--json]` | installed base, tools and extension versions and API levels |
| `cct settings [--tab TAB] [list\|get\|set\|reset] …` | the settings store (see [clacoto_settings.md](clacoto_settings.md)) |
| `cct init`, `cct setup`, `cct migrate` | connect or migrate a project |
| `cct <module> [args]` | run a runnable module by short name |

The project is the nearest folder with `.clacoto/`; without one, the nearest `.git`; the
`CLACOTO_PROJECT_ROOT` environment variable overrides both. A pip install finds the project
from the cwd; a checkout or plugin install from its own place. The dispatcher itself reads
`--root PATH` for an explicit project and passes the rest to the command or module.

```bash
cct find "one-off database query"
cct stats --days 7 --json
cct status
cct mysql_query sql 'select 1'
```

## 3. How it works

The console script cannot rely on the shell's `PYTHONPATH`: a pip console entry starts without
the cwd on `sys.path`. `cct` therefore resolves the root first, then moves the project root
and its tool directories to the front of `sys.path`, and only after that imports the
dispatcher. The plugin's `bin/cct` does the same through `PYTHONPATH`; both end in
`clacoto.project.project_tools` with `--root <project>`. The project's packages therefore win
a same-named import over the installed layer, and the project's tools are visible to the
module that runs.

`cct <module>` looks for the module's file in the project's tool roots and the layer's
runnable modules; a name that is not found exits `2` with the candidates. A deprecated module
name is folded to its canonical name and warned once per process.

## 4. Known problems

1. **`cct: command not found`** — the console script is in `<venv>/bin` or the plugin's bin
   directory; a plugin session needs a restart after installation. Run the plugin's
   `bin/cct` by absolute path if the PATH is not updated.
2. **The search finds another project's tools** — the root was taken from a higher `.clacoto/`
   or from `CLACOTO_PROJECT_ROOT`. Check `cct` from the project root, and remove the override
   from the shell.
3. **A same-named project package shadows the layer** — this is deliberate (the project is
   first on the path); import the layer's module by its canonical `clacoto_tools.…` name.
4. **A module name is not found although the file exists** — the file must be a runnable module
   in a tool root (with a `main`/`__main__` entry); `cct list` shows what is runnable. Pass the
   module name, not the file path.
5. **`cct find` has no query and prints usage** — `find` needs one short question; the search
   is lexical and a sentence of noise ranks worse than two words from the descriptions.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f72523b4
cct           7ee083f1  unverified
-->
