# Clacoto as a Claude Code plugin — one install for the whole machine

> The same repository supports two installations: a **submodule** in a project
> ([getting_started.md](getting_started.md)) and a **Claude Code plugin** — once per machine,
> working across all projects at once. The plugin does not replace the submodule; it closes
> its "cold start": the `cct find` search and the hooks work from the first session, before
> any `git submodule add`.

Search: install clacoto claude code plugin, plugin marketplace clacoto, plugin and submodule together, plugin update and removal, plugin gates all projects

## 1. Before you start

* Claude Code on the machine, and a shell for the commands below.
* The repository is public: `vskuba/clacoto`. A local checkout works too.
* A project that needs its own `.clacoto/tools/` and `.env` still needs the submodule; the
  plugin alone searches the layer and other installed extensions, not the project's tools.
* Python >= 3.10 and git; `uv` is optional. Search by meaning adds about 160 MB of libraries
  and a 560 MB model, once per machine — `/clacoto:setup` asks for it
  ([../tool/tool_find_semantic.md](../tool/tool_find_semantic.md)).

## 2. Install the plugin

1. In a Claude Code session, add the marketplace:

   ```
   /plugin marketplace add vskuba/clacoto
   ```

2. Install the plugin:

   ```
   /plugin install clacoto@clacoto
   ```

3. Restart the session. For a local checkout, replace the repository with its path:
   `/plugin marketplace add /path/to/clacoto`. By time: the installation — 10 s, once per
   machine; connecting a project via `/clacoto:setup` — 90 s.

## 3. Check the installation

* `/plugin list` shows `clacoto@clacoto` enabled.
* `cct` is in the PATH and `/clacoto:find`, `/clacoto:setup`, `/clacoto:tool-new` are in the
  command list.
* `cct status` prints the base and extension versions and the API level.
* From a project, `cct find "one-off database query"` returns the project's tools and the
  layer's.

The entry point `bin/cct` in the plugin searches upward from the cwd: the nearest directory
with `.clacoto/` is the project root — the walk stops there and does not climb to an outer
checkout. With the layer in `.clacoto/core`, `cct` runs the layer's dispatcher against that
project; with `tools/` but no `core` (the pip layout) it execs the project's own
`<root>/.venv/bin/cct`, same args and cwd; without any project — a search over the layer's
universal tools from the plugin's directory. A pip project without that console script still
runs the plugin's layer against the root, but only on an interpreter that imports
`clacoto_tools`; how it is chosen — [../tool/deploy_integrate.md](../tool/deploy_integrate.md)
§4. When this entry runs from a plugin cache directory, it follows the `installPath` of its
plugin in `~/.claude/plugins/installed_plugins.json` — a stale cache directory left on a
session's PATH does not answer with its old layer; a checkout always answers for itself.

## 4. If it fails

* **`cct` is not found** — restart the session after `/plugin install`; check `/plugin list`;
  a local marketplace path must exist.
* **No `/clacoto:*` commands** — the plugin is installed but not enabled; enable it in
  `/plugin`.
* **Hooks do not fire in a project** — the plugin stays silent outside a Clacoto project by
  design; set `CLACOTO_PLUGIN_EVERYWHERE=1` if the hooks should run in every folder. A
  submodule project with its own hooks stays silent to avoid a double check (§6).
* **A project without the submodule has no project tools** — connect it with
  `/clacoto:setup`; the plugin alone does not bring `.clacoto/tools/`.

## 5. What it gives and what it does not give

|                    | submodule + `cct_setup`     | plugin                                   |
|--------------------|-----------------------------|------------------------------------------|
| `cct find` from any directory | yes (`cct`) | yes (`cct` in the PATH)                  |
| hooks ("search first", recipe, tool_usage) | in the project settings | across all projects at once |
| the tools of **this project** (`.clacoto/tools/<ns>_/`, `.env`) | yes | no — only the submodule brings them |
| edits of the universal tools | in a checkout of this repository (`clacoto-tools/`) | no: the plugin cache is read-only |

## 6. There is no doubled hook

If a project is already connected as a submodule and its `cct_setup` wrote the hooks into
settings.json, the plugin copy **does not double** the check: the launcher
(`hooks/hook.sh`) on every call looks whether the same hook is listed in
`.claude/settings.local.json`, the project's `.claude/settings.json`, or
`~/.claude/settings.json` (by the script name or by the dispatcher group) — if it is, it
stays silent. The flip side: `cct_setup --claude-hooks` on a machine with the plugin enabled
(`enabledPlugins: "clacoto@…": true`) does not write the hooks and says why — a second copy
is not needed. In projects without Clacoto the plugin's hooks stay silent altogether: the
plugin for the whole machine must not block code writing where nobody called it — there only
a hint at the start of a session remains.

Want the hooks in all folders — that is the plugin's `everywhere` userConfig answer (a
checkbox at installation; a stale equivalent — a string in `~/.claude/settings.json`:
`"env": {"CLACOTO_PLUGIN_EVERYWHERE": "1"}`). What to run the hooks with — the `python`
userConfig (a stale equivalent — `CLACOTO_PLUGIN_PYTHON`); without an answer —
[../rule/deploy_env.md](../rule/deploy_env.md) § 4.

`hooks/hooks.json` is generated from the same `PROJECT_SETUP_HOOKS` table as the setup's
writing (`python3 -m claude_plugin.claude_plugin_hooks` after editing the table; a test
compares the file with the table byte for byte).

## 7. Environment, update and removal

The plugin installs nothing at install time. Today its environment is built in the data
directory at the first session, in the background; the rule it moves to is one explicit
command ([deploy_ship.md](deploy_ship.md) § 7; what is not built yet —
[../rule/deploy.md](../rule/deploy.md) § 4). What it is made of, who may change it, which
interpreter runs a hook and how a release reaches it —
[../rule/deploy_env.md](../rule/deploy_env.md), [deploy_ship.md](deploy_ship.md).

**Update** — by the means of Claude Code (`/plugin` → marketplaces → auto-update or
`claude plugin update clacoto@clacoto`): the repository is pulled, the cache is repacked,
**the state from the data directory (venv, logs) is not touched**. For third-party
marketplaces the auto-update is off by default — the update is on the human's request. What
happens to the environment after that —
[deploy_ship.md](deploy_ship.md) § 8.

**Removal** — `/plugin uninstall clacoto@clacoto`; the venv with the whole data directory
stays on disk (a few dozen MB) — remove by hand: `rm -rf ~/.claude/plugins/data/clacoto*`.
The plugin did not add hooks or edits to the project's settings — nothing to fix.

## 8. Per command

For every project clone to enable the plugin itself, into the **project's**
`.claude/settings.json` (committed):

```json
{
  "extraKnownMarketplaces": {
    "clacoto": {"source": {"source": "github", "repo": "vskuba/clacoto"}}
  },
  "enabledPlugins": {"clacoto@clacoto": true}
}
```

Claude Code will offer to enable the plugin when the project is trusted — this is a
deliberate protection, nobody runs someone else's code without knowing.

## 9. The layer-extension plugin

Any Claude Code plugin extends this layer: if its manifest `.claude-plugin/plugin.json`
lists a dependency on `clacoto` (a `clacoto` string or `clacoto@<marketplace>`, or an object
with a `name` field), the `hooks/` and `scripts/` directories of its installation become
plugin floors (the old `harness/` is accepted for one more release) — the session and hook
extension points are described in
[../tool/claude_plugin_ext.md](../tool/claude_plugin_ext.md). The registry of installations
`~/.claude/plugins/installed_plugins.json` stores the plugin's `installPath`; a floor is put
on the path only for an enabled plugin (`enabledPlugins` in the settings), and the module
address from a floor is composed regardless of enabling. A plugin without a dependency on
clacoto gets no floor — the layer does not know it.

An example of such a plugin is `clacoto-dsh` (a sub-agent harness: its own hooks, checks, a
board of prompts). It lives in its own repository and its own marketplace
(`clacoto-dsh@clacoto`); in this repository there is only a pointer string about it.

## 10. License

MIT — the [`LICENSE`](../../LICENSE) file at the repository root; it is also declared in the
manifests (`"license": "MIT"` in `.claude-plugin/plugin.json` and in the marketplace entry),
so that the Claude Code showcase shows the license without reading the repository.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2996ba7c
-->
