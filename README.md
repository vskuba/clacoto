# Clacoto

**Clacoto — a Claude Code plugin: a shared layer of core tools and intent search for AI coding agents.**
The base repository carries the core — hooks, journal, registry, stats, search, project wiring and
the `cct` dispatcher — and depends on the **clacoto-tools** distribution for the universal packages
(`tool_`, `web_`, `mysql_`, `ai_`, `adb_`…). Both halves share the PEP 420 `clacoto` namespace.
Intent-based search (`cct find "send a message to telegram"`) returns candidates with a path,
description and ready-to-run command line.

The universal tools and their public API live in this repository's `clacoto-tools/` member —
a separate distribution (`clacoto-tools`) with its own tests and version; its README is the
reference for the tools package layout and compatibility contract.

## Installing the Claude Code plugin — once per machine

```
/plugin marketplace add vskuba/clacoto
/plugin install clacoto@clacoto
```

Run `/clacoto:setup` — it checks the environment and wires up this project's tools.
From the first session the `cct find` search works from any directory, and the
"search first" gates are active. The plugin's session-start environment installs the base
requirements, including the `clacoto-tools` dependency. Details — [`docs/plugin.md`](docs/plugin.md).

## Installing the submodule — in every project

```bash
cd <your-project>
git submodule add https://github.com/vskuba/clacoto .clacoto/core
git commit -m "clacoto submodule"
git submodule update --init --recursive
```

Turnkey setup — `.clacoto/core/src/clacoto/project/bin/cct_setup`: it creates
`.clacoto/` with a `cct` entry point, installs `.clacoto/core/requirements-tools.txt` into the
project venv (which brings `clacoto-tools[tools]`), registers the Claude Code hooks, and shows a
checklist of what is left (`docs/project_tools.md`, §0). The layer lives in `.clacoto/core/`,
project tools live in `.clacoto/tools/<topic>_/`: nothing else at the project root besides `.clacoto/`.

Check that it is alive (the venv has `clacoto-tools` installed; the checkout supplies the core):

```bash
PYTHONPATH=.clacoto/core .venv/bin/python -m clacoto.tool_.tool_find "send a message to telegram"
```

Nothing found — `cct find --map` shows the namespace map: what lives where and under which
descriptions.

## Where to go next

- [`docs/getting_started.md`](docs/getting_started.md) — the full path: search over your own
  modules (`ToolFindProject` + `cct`), your tools side by side, recipes, statistics,
  Claude Code hooks and semantic search.
- [`docs/plugin.md`](docs/plugin.md) — plugins: `clacoto` (this layer) and the extension
   mechanism for plugins that depend on clacoto.
- [`docs/ecosystem.md`](docs/ecosystem.md) — the base ← extensions architecture: the extension
   contract (entry-point tool roots, hooks, skills, `usage_signals`), versioning, domain
   incubation/graduation and the mechanical guards (`cct code_deps --domains`).
- [`docs/project_tools.md`](docs/project_tools.md) — the mechanics of the `cct` entry point:
  the `clacoto.project.project_tools` dispatcher, `init`, the `.clacoto/tools/<ns>_/` layout.
- [`docs/tool_find.md`](docs/tool_find.md) — how the search itself works: roots, layers, labels.
- <https://vskuba.github.io/clacoto-slides/> — slides and a post about the layer (a separate slides repository).
- [`docs/readme.md`](docs/readme.md) — table of contents of all documentation.
- [`CLAUDE.md`](CLAUDE.md) — rules for those who edit the layer itself.

## How the repository is laid out

```
clacoto/
├── bin/cct            entry point: cct find / list / <module> --help from the shell
├── sitecustomize.py   mode (a): once the layer root is in PYTHONPATH — layers land on the path by themselves
├── conftest.py        our tests start from a clean shell by the same mechanism
├── tests/             the repo-level guards: pack, import weight, layer root, home guard, path
├── hooks/             hooks.json + sh launcher (hook.sh) and hook code with gates (claude_hook/, gate/)
├── scripts/           claude_plugin/ — plugin launcher: hook dispatcher and extension points
├── skills/            skills: /clacoto:setup, /find, and the rest
├── LICENSE            MIT — the layer is open
├── src/clacoto/       the core packages in the shared clacoto namespace (PEP 420, no __init__.py)
│   ├── clacoto/       the nested core namespace: api, alias, extensions, versions, code_, …
│   ├── claude_/       Claude Code sessions and statistics
│   ├── code_/         code checks: deps, lint, surface, channel
│   ├── commit_/       commit helpers
│   ├── deploy_/       deploy precheck, smoke, regen, matrix, integrate
│   ├── docs_/         the About page and docs-blocks engine
│   ├── project/       project environment, cct dispatcher, project tools
│   ├── tool_/         tool catalog, search, usage and stats
│   └── cct.py         the pip console entry (clacoto.cct:cct_main)
├── docs/              documentation: one topic — one file, table of contents — docs/readme.md
└── .claude-plugin/    plugin and marketplace manifest
```

The universal packages (84 namespaces: `mysql_`, `sql_`, `json_`, `web_`, `browser_`, `image_`,
`ai_`, `telegram_`, `github_`, `config_`, `state_`, `docker_`, `adb_` and the rest), plus the root
`clacoto_path.py` and `clacoto_tools_api.py` modules, ship in the separate `clacoto-tools`
distribution and install into the same `clacoto` namespace. The base declares that dependency in
`requirements*.txt` and `pyproject.toml`; the checkout does not carry those files.

The canonical import is `from clacoto.mysql_.mysql_query import …`,
`python -m clacoto.tool_.tool_find`. The short names (`from mysql_.mysql_query import …`) still
work during the transition: the layer's alias finder makes a short name the **same module object**
as `clacoto.<pkg>.<mod>`, so nothing loads twice. They work anywhere the layer root is on the path —
the `PYTHONPATH` variable (mode a), `sys.path.insert` in a file's wrapper (mode b), or
`pythonpath` in pytest-ini with `clacoto_path` imported in conftest (mode c). Floors are appended
after the layer root, so the project's own packages come first: `import config` in a project
finds the project's `config`, not the layer's. A pip install (`pip install clacoto`) is a plain
package: `import clacoto.<pkg>.<mod>` works directly, no path bootstrap; `pip install -e` is the
dev mode, and both sides resolve the same installed `clacoto-tools` range.

Dependency halves are declared as `clacoto-tools` extras:
`requirements.txt` is the runtime floor, `requirements-tools.txt` → `clacoto-tools[tools]`,
`requirements-doc.txt` → `clacoto-tools[doc]`, `requirements-vision.txt` →
`clacoto-tools[vision]`, `requirements-rerank.txt` → `clacoto-tools[rerank]`. For a source
checkout, `pyproject.toml` pins the tools repository and revision in `[tool.uv.sources]`;
`uv sync --extra tools` (or an already installed `clacoto-tools` in a pip venv) uses that pin.
The requirements files stay beside the base so a project's docker can still install them by path.

## Layer extension plugins

Any Claude Code plugin extends this layer: if its manifest `.claude-plugin/plugin.json`
lists a dependency on `clacoto`, the `hooks/` and `scripts/` directories of the installation become
plugin layers (the former `harness/` is still accepted for one more release) —
session extension points (`claude_session_ext_*`) and hook extension points (`claude_hook_ext_*`)
go there; the mechanism is described in [`docs/claude_plugin_ext.md`](docs/claude_plugin_ext.md). A layer is put on the path only
by an enabled plugin; the address from a layer is resolved even for a disabled one. An example of such a plugin —
`clacoto-dsh` (a subagent harness): its own repository, its own marketplace; in this repository
just a pointer line.

## For those who edit the layer

An edit here is an edit of all projects at once: public function signatures must not break,
knowledge of any specific project does not come here. Universal tool changes belong in
`clacoto-tools`; core and plugin changes belong here. Rules — `CLAUDE.md` and `docs/`;
the suite: `pytest -q -n 8` — a bare suite run lands in the test sandbox and is planned by
`tests_budget`: the change's own tests by default, the whole suite under a machine-wide slot
(`CLACOTO_TESTS_FULL=1` forces it; `--full` on the wrapper CLI, see `docs/tests_sandbox.md`);
in a project — via `clacoto.project.project_worktree test`.
