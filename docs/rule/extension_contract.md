# The extension contract — tool roots, hooks, skills and signals

> What an extension declares so the base can find its tools and signals without naming it.
> The base discovers registrations through the standard entry-point group and stays neutral
> when nothing is installed.

Search: extension registration entry point, register tool roots extension, extension hooks and skills floors, usage signals provider, clacoto.extensions entry point group

## 1. What an extension declares

An extension is a Claude Code plugin **and/or** a pip-installable Python package that:

* declares a dependency on `clacoto` and a **minimal base version**;
* registers a **tool root** so `cct find` / `cct list` index its tools (§2);
* may ship **hooks** and **skills** floors (§3);
* may contribute **`usage_signals`** (§4);
* registers its own **deprecated names** in its own repo
  ([extension_declarations.md](extension_declarations.md));
* imports only the base's public surface, never the reverse
  ([ecosystem.md](ecosystem.md) §1, [../reference/api_names.md](../reference/api_names.md)).

The base **never** names, imports or depends on an extension. It discovers whatever is
installed through the entry-point group `clacoto.extensions`.

## 2. Registering tool roots

Each extension ships an importable package that declares one entry point:

```toml
# extension's pyproject.toml
[project]
name = "clacoto-example"
dependencies = ["clacoto>=0.1"]          # minimal base version

[project.entry-points."clacoto.extensions"]
clacoto_example = "clacoto_example.extension:extension"
```

The resolved value is a **registration object** (a dict, or a callable returning one)
with a fixed, versioned schema. The base already uses entry points itself — `[project.scripts]
cct` and its own `clacoto.tests_seam` / `clacoto.settings` groups — so this is the native path: no
registry file, no env var, and no extension name in the base. What the tools distribution
deliberately does NOT declare is a `pytest11` entry: a library that is installed must not switch a
test plugin on in every project of the interpreter, so the isolation is adopted by a project's own
declaration (`docs/rule/testing_isolation.md` § 3). A registration looks like this:

```python
# clacoto_example/extension.py
from pathlib import Path

extension = {
    "contract": 1,                       # registration-schema version
    "name": "clacoto-example",
    "min_base_version": "0.1",
    "min_api_level": 1,                  # the canonical compatibility declaration
    # A tool root: a directory whose subdirectories are namespaces.
    "tool_roots": [str(Path(__file__).parent / "src")],
    # Floors for the existing name-based extension points and hooks (optional):
    "hooks_floor": str(Path(__file__).parent / "hooks"),
    "scripts_floor": str(Path(__file__).parent / "scripts"),
    "skills": str(Path(__file__).parent / "skills"),
    # Optional contributed-signal provider:
    "usage_signals": "clacoto_example.retro:usage_signals",
    # Optional OUT/IN channels in the retro.channels shape:
    "retro_channels": [
        {"name": "my-agent", "tool": "Bash", "out": "^my-agent ask", "in": "^my-agent wait"},
    ],
    # Optional console names the extension owns:
    "console_scripts": ["my-agent"],
    # Optional: the words after which such a command only looks (the search hook lets them pass):
    "console_reads": {"my-agent": ["status"]},
}
```

**The discovery side lives in the base** — `clacoto.clacoto.clacoto_extensions`:

* `clacoto_extensions()` discovers registrations with
  `importlib.metadata.entry_points(group="clacoto.extensions")`, loads each (calling a
  factory), normalizes it to the schema, drops a wrong `contract`, a duplicate name, or a
  `min_base_version` / `min_api_level` newer than the installed base, and is
  **failure-soft**: if an entry point is missing, broken or throws, it counts as not present,
  never crashes the base.
* `clacoto_extensions_tool_roots()` returns the existing root directories of the
  entry-point registrations, flat (the pip mode).
* `tool_find_roots.tool_find_roots_extension_rows()` is the **one resolver of extension tool
  roots** the search and the stats share: entry points ∪ the installed plugins' sidecar
  `tool_roots` ([extension_sections.md](extension_sections.md) §3), each row carrying the
  name of the extension that declared it, de-duplicated by real path, the newest installed
  plugin record only. The base names no plugin — it reads whatever the installations
  registry lists.
* `tool_find._roots` appends those roots (after project roots, before the shared layer), so
  an extension tool is found and runnable exactly like a base tool, marked with its root
  label; a tool living on a sidecar floor reads as `plugin: <name>` in the Retro section.
  The roots are searched even when the human named project roots — an installed extension
  is machine-wide, like the layer itself. Discovery is cached per process and wrapped
  failure-soft (`tool_find._extension_roots`).

The base only **discovers and adds roots**; it names no extension. Wiring an extension's
hooks/skills from its registration is the extension's side, through the existing name-based
routes (§3). The other consumed fields are `usage_signals` (§4), `retro_channels` (the core
retro reader `clacoto.clacoto.clacoto_retro._clacoto_retro_channels_get` merges them next to the owner's `retro.channels` setting, owner rows winning a
duplicate name) and `console_scripts` — the bare command names the extension owns:
`clacoto.clacoto.clacoto_extensions.clacoto_extensions_cli_names()` folds the registration field (pip mode) ∪ the sidecar rows
into one `(name, plugin)` list; the Bash run detector (`tool_.tool_usage_bash`) counts a
call of a declared name as that plugin's tool run, and the stats origin split
(`tool_.tool_stats`) reads a run of such a name as a plugin tool. An extension's entry often
lives outside every venv (a resolver copy in `~/.local/bin`), where no path rule could name
its owner — the declaration names it; the base itself names no CLI.

**Bridge for the git-cache plugin mode.** A Claude Code plugin is a git repo cached under
`~/.claude/plugins/cache/…`, *not* pip-installed, so its entry points are not registered
automatically. The clean bridge: the extension is installed as a normal package into the
runtime environment by the release or update command
([deploy_ship.md](../guide/deploy_ship.md) § 3; never by a hook and never with
`-e`), so its `clacoto.extensions` entry point registers and **one** discovery path
(`importlib.metadata`) serves both the pip/submodule and the plugin mode. A manifest-declared
`clacoto` block carrying the same fields is the fallback for a plugin that is never
pip-installed; the schema is identical, so an extension author writes one registration and
both installation modes consume it. For the **report sections** and for the extension **tool
roots** the implemented plugin-mode bridge is the committed
`.clacoto/stats_sections.json` sidecar of
[extension_sections.md](extension_sections.md) §3 — it needs no pip install and works under
the hook interpreter that runs the hourly self-refresh.

## 3. Hooks and skills

* **Hooks** run in the one process the base starts per event. The extension declares them:
  `hooks/registry.json` is `{"contract": 1, "declare": "<module>:<function>"}`, the function
  answers `{'checks': …, 'events': …, 'timeouts': {event: seconds}}`, and `hooks/hooks.json`
  is `{"hooks": {}}`. The base reads the declarations of the switched-on plugins at run time
  and never lists an extension hook; "stay silent in a foreign project" is inherited. The
  extension names the first base that reads declarations in its `min_base_version`. An
  extension without a declaration keeps its own launcher and its own processes.
  Session/hook **extension points** (`claude_session_ext_*`, `claude_hook_ext_*`) are
  discovered by name on the floors ([ecosystem.md](ecosystem.md) §2) — unchanged.
* **Skills** ship in the extension's `skills/` floor and are surfaced like base skills. The
  base keeps only its core skills (`clacoto-first`, `find`, `setup`, `tool-new`); a domain
  skill travels with its domain when it graduates (the `code-map` skill was the first).

## 4. `usage_signals` contribution

An extension contributes signals by **naming a provider in its registration** (§2: the
`usage_signals = "module:func"` field; the same reference as a sidecar row for the plugin
mode) — a `claude_hook_ext_*` module on a floor still works, as the checkout fallback the
report walks when no registration answers. Records are normalized to the versioned schema
`{source, ts, session, project, kind, what, minutes, card, note, version}` (plus the optional
`proposed` `{name, namespace, scope}` the card chose for the missing tool) with
`kind ∈ {searched_not_found, hand_written, gate_block, time_sink, suggestion}`. The extension
**must** check `TOOL_USAGE_SIGNALS_VERSION` before contributing and feed nothing on a
mismatch. The base folds all contributions into `cct usage --decisions`; a standalone create
candidate from a signal needs the intent repeated across records, or to be this project's own
evidence in a project-scoped report ([project_usage_contract.md](../reference/project_usage_contract.md) §3). An
extension never reads or writes the base's decision state directly;
`cct usage --signals-check` prints the discovered sources, their row counts and their import
failures.

## 5. Why

The base cannot name an extension: a plugin may be installed after the base, or not at all.
Entry points let the base receive tool roots, hooks and signals as data, while the extension
keeps its own names and release. A broken registration degrades to "not present" so one bad
plugin cannot stop the base from starting.

## 6. Example

❌ The base imports `clacoto_example` to find its tool roots.
✅ The base reads the `clacoto.extensions` entry point; the registration returns `tool_roots`,
and an import error is reported as skipped.
