# Clacoto

**Clacoto is a Claude Code plugin that gives every project its own tested tools, created
automatically.**

## Why Clacoto

- **Several times faster within weeks** — the project grows its own tested tools, and the agent
  stops writing the same thing over and over.
- **Fully automatic** — nothing is needed from you: gaps are remembered, tools are created and
  tested on their own (project tools are created without asking by default; switch to asking in
  Settings).
- **No more "I forgot" or "I assumed"** — the agent calls tested code instead of guessing:
  exact, dependable results.

Project tools are the point: nobody else has your project, so its tools cannot be downloaded or
bought — Clacoto builds them as the agent needs them. The universal tools — search, browser,
database, Telegram and the rest — live in this same repository, in the `clacoto-tools/` workspace
member: one repo, two packages (`clacoto` for the core, `clacoto-tools` for the universal side),
each with its own tests, its own version and its own release tags. Intent-based search
(`cct find "send a message to telegram"`) returns candidates with a path, description and
ready-to-run command line across both packages; the member's
[`clacoto-tools/README.md`](clacoto-tools/README.md) is the reference for the tools package
layout and the compatibility contract.

## Requirements

- Python >= 3.10 and git.
- `uv` — optional: it makes the encoder environment faster, but the install falls back to `python -m venv`.
- Search by meaning, for the full work: the two libraries (about 160 MB) and the model
  (about 560 MB), once per machine, everything runs locally. `/clacoto:setup` asks for it.

## Installing the Claude Code plugin — once per machine

```
/plugin marketplace add vskuba/clacoto
/plugin install clacoto@clacoto
```

Run `/clacoto:setup` — it checks the environment and wires up this project's tools.
From the first session the `cct find` search works from any directory, and the
"search first" hooks are active. The plugin's session-start environment installs both
distributions of this repository: the core `clacoto` package and the universal
`clacoto-tools`, built from the workspace member beside it. Details —
[`docs/guide/plugin.md`](docs/guide/plugin.md).

## Installing the submodule — in every project

```bash
cd <your-project>
git submodule add https://github.com/vskuba/clacoto .clacoto/core
git commit -m "clacoto submodule"
git submodule update --init --recursive
```

Turnkey setup — `.clacoto/core/src/clacoto/project/bin/cct_setup`: it creates
`.clacoto/` with a `cct` entry point, installs `.clacoto/core/requirements-tools.txt` into the
project venv (the `clacoto-tools[tools]` extras, resolved from this checkout's member, not from
an external repository), registers the Claude Code hooks, and shows a checklist of what is left
(`docs/guide/getting_started.md`). The layer lives in `.clacoto/core/`,
project tools live in `.clacoto/tools/<topic>_/`: nothing else at the project root besides `.clacoto/`.

Check that it is alive (the venv has both distributions installed, built from the checkout):

```bash
PYTHONPATH=.clacoto/core .venv/bin/python -m clacoto.tool_.tool_find "send a message to telegram"
```

Nothing found — `cct find --map` shows the namespace map: what lives where and under which
descriptions.

Any Python project can be given the test sandbox with one command — plan, then `--apply`,
then `--check` proving a plain `pytest` entered the sandbox (temporary home, real home
read-only, run recorded for the statistics):

```bash
python -m clacoto_tools.tests_.tests_connect --apply
python -m clacoto_tools.tests_.tests_connect --check
```

The guide is [`clacoto-tools/docs/guide/connect_test_sandbox.md`](clacoto-tools/docs/guide/connect_test_sandbox.md).

## Where to go next

- [`docs/guide/getting_started.md`](docs/guide/getting_started.md) — the full path: search over your own
  modules (`ToolFindProject` + `cct`), your tools side by side, recipes, statistics,
  Claude Code hooks and semantic search.
- [`docs/guide/plugin.md`](docs/guide/plugin.md) — plugins: `clacoto` (this layer) and the extension
   mechanism for plugins that depend on clacoto.
- [`docs/rule/ecosystem.md`](docs/rule/ecosystem.md) — the base ← extensions architecture: the extension
   contract (entry-point tool roots, hooks, skills, `usage_signals`), versioning, domain
   incubation/graduation and the mechanical guards (`cct code_deps --domains`).
- [`docs/guide/project_tools.md`](docs/guide/project_tools.md) — the mechanics of the `cct` entry point:
  the `clacoto.project.project_tools` dispatcher, `init`, the `.clacoto/tools/<ns>_/` layout.
- [`docs/tool/tool_find.md`](docs/tool/tool_find.md) — how the search itself works: roots, layers, labels.
- <https://vskuba.github.io/clacoto-slides/> — slides and a post about the layer (a separate slides repository).
- [`docs/readme.md`](docs/readme.md) — table of contents of all documentation.
- [`.claude/CLAUDE.md`](.claude/CLAUDE.md) — rules for those who edit the layer itself.

## How the repository is laid out

```
clacoto/
├── bin/cct            entry point: cct find / list / <module> --help from the shell
├── sitecustomize.py   mode (a): once the layer root is in PYTHONPATH — layers land on the path by themselves
├── conftest.py        our tests start from a clean shell by the same mechanism
├── tests/             the repo-level guards: pack, import weight, layer root, home guard, path
├── hooks/             hooks.json + sh launcher (hook.sh) and hook code (claude_hook/); the old gate/ alias remains
├── scripts/           claude_plugin/ — plugin launcher: hook dispatcher and extension points
├── skills/            skills: /clacoto:setup, /find, and the rest
├── LICENSE            MIT — the layer is open
├── src/clacoto/       the core, one regular `clacoto` package: the namespaces below
│   ├── clacoto/       the nested core namespace: api, alias, extensions, versions, code_, …
│   ├── claude_/       Claude Code sessions and statistics
│   ├── code_/         code checks: deps, lint, surface, channel
│   ├── commit_/       commit helpers
│   ├── deploy_/       deploy precheck, smoke, regen, matrix, integrate
│   ├── docs_/         the About page and docs-blocks engine
│   ├── project/       project environment, cct dispatcher, project tools
│   ├── tool_/         tool catalog, search, usage and stats
│   └── cct.py         the pip console entry (clacoto.cct:cct_main)
├── clacoto-tools/     the universal side: the `clacoto_tools` package, own tests, own version
│   └── clacoto_tools/ the 84 universal namespaces (browser, mysql_, telegram_, …)
├── docs/              documentation: one topic — one file, table of contents — docs/readme.md
└── .claude-plugin/    plugin and marketplace manifest
```

The universal packages (84 namespaces: `mysql_`, `sql_`, `json_`, `web_`, `browser`, `image_`,
`ai_`, `telegram_`, `github_`, `config_`, `state_`, `docker_`, `adb_` and the rest), plus the
`clacoto_tools.path` and `clacoto_tools.api` modules, live in the `clacoto-tools/` member and
ship as the separate `clacoto-tools` distribution. The base declares that dependency in
`requirements*.txt` and `pyproject.toml`, where the uv workspace resolves it to the member.

The canonical imports are `from clacoto.project.project_tools import …`,
`from clacoto_tools.mysql_.mysql_query import …`, `python -m clacoto.tool_.tool_find`. The short
names (`from mysql_.mysql_query import …`) still work during the transition: the layer's alias
finder makes a short name the **same module object** as its dotted one
(`clacoto.<pkg>.<mod>` or `clacoto_tools.<pkg>.<mod>`), so nothing loads twice. They work
anywhere the layer root is on the path — the `PYTHONPATH` variable (mode a), `sys.path.insert` in
a file's wrapper (mode b), or `pythonpath` in pytest-ini with `clacoto_path` imported in conftest
(mode c). Floors are appended after the layer root, so the project's own packages come first:
`import config` in a project finds the project's `config`, not the layer's. A pip install
(`pip install clacoto`) is a plain package: `import clacoto.<pkg>.<mod>` works directly, no path
bootstrap; `pip install -e` is the dev mode, and both sides resolve the same installed
`clacoto-tools` range.

Dependency halves are declared as `clacoto-tools` extras:
`requirements.txt` is the runtime floor, `requirements-tools.txt` → `clacoto-tools[tools]`,
`requirements-doc.txt` → `clacoto-tools[doc]`, `requirements-vision.txt` →
`clacoto-tools[vision]`, `requirements-rerank.txt` → `clacoto-tools[rerank]`. In this repository
`pyproject.toml` declares the member in `[tool.uv.workspace]` and resolves `clacoto-tools` to it
in `[tool.uv.sources]`, so `uv sync --extra tools` builds the universal side from the checkout.
The requirements files stay beside the base so a project's docker can still install them by path.

**Environments, versions, landing and releases**: the release is
[docs/guide/deploy_ship.md](docs/guide/deploy_ship.md), the rules are
[docs/rule/deploy.md](docs/rule/deploy.md), the landing loop is
[docs/tool/deploy_integrate.md](docs/tool/deploy_integrate.md).

## Layer extension plugins

Any Claude Code plugin extends this layer: if its manifest `.claude-plugin/plugin.json`
lists a dependency on `clacoto`, the `hooks/` and `scripts/` directories of the installation become
plugin layers (the former `harness/` is still accepted for one more release) —
session extension points (`claude_session_ext_*`) and hook extension points (`claude_hook_ext_*`)
go there; the mechanism is described in [`docs/tool/claude_plugin_ext.md`](docs/tool/claude_plugin_ext.md). A layer is put on the path only
by an enabled plugin; the address from a layer is resolved even for a disabled one. An example of such a plugin —
`clacoto-dsh` (a subagent harness): its own repository, its own marketplace; in this repository
just a pointer line.

## For those who edit the layer

An edit here is an edit of all projects at once: public function signatures must not break,
knowledge of any specific project does not come here. Universal tool changes belong to the
`clacoto-tools/` member and run their own suite; core and plugin changes belong to the rest of
the tree — a landing bumps and tags only the packages it touched. Rules — `.claude/CLAUDE.md` and
`docs/`; the suite: `pytest -q` — a bare suite run lands in the test sandbox and runs the whole
suite by default; the fast selection of the change's own tests is opt-in (`--fast` or `tests.fast`),
and a full run takes a machine-wide slot (`--full` on the wrapper CLI, see
`clacoto-tools/docs/tool/tests_sandbox.md`); in a project — via `clacoto.project.project_worktree test`.
