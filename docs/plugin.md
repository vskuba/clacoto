# Clacoto as a Claude Code plugin

The same repository knows two installations: a **submodule** into a project (`docs/getting_started.md`)
and a **Claude Code plugin** — once per machine, it acts in all projects at once.
The plugin does not replace a submodule, it closes its "cold start": the `cct find` search
and the gates work from the very first session, before any `git submodule add`.

## Installation

In a Claude Code session:

```
/plugin marketplace add vskuba/clacoto
/plugin install clacoto@clacoto
```

(a local checkout: `/plugin marketplace add /path/to/clacoto`). A session restart —
and `cct` appears in the PATH, and `/clacoto:find`, `/clacoto:setup`, `/clacoto:tool-new` —
in the command list. To check: `/plugin list`. By time: the installation — 10 s, once per
machine; connecting a project through `/clacoto:setup` — 90 s.

## What it gives and what it does not

|                    | submodule + `cct_setup`     | the plugin                            |
|--------------------|-----------------------------|---------------------------------------|
| `cct find` from any directory | yes (`cct`) | yes (`cct` in the PATH, item 3 below) |
| the gates ("search first", recipe, tool_usage) | in the project's settings | onto all projects at once             |
| the tools **of this project** (`.clacoto/tools/<ns>_/`, `.env`) | yes | no — only a submodule will bring them  |
| edits of the universal tools | in the submodule            | no: the plugin's cache is read-only   |

The `bin/cct` entry point in the plugin looks for a project top-down: the project's `cct` →
the former `project_ai/bin/project_ai` → the layer's own entry from the plugin's directory. Therefore
in a connected project `cct` is exactly the same project entry, and in an unconnected one —
a search over the layer's universal tools.

## There is no double gate

If a project is already connected as a submodule and its `cct_setup` wrote hooks into
settings.json, the plugin's copy **does not double** the check: the launcher
(`hooks/hook.sh`) on every call looks whether the same hook is already listed in
`.claude/settings.local.json`, the project's `.claude/settings.json` or
`~/.claude/settings.json` (by the script's name or by the dispatcher's group) — listed,
it stays quiet. The flip side: `cct_setup --claude-hooks` on a machine with the plugin enabled
(`enabledPlugins: "clacoto@…": true`) does not write hooks and says why — a second copy
is not needed. In projects without Clacoto the plugin's gates are silent altogether: a plugin
for the whole machine must not block writing code where nobody called for it — there only
the hint at the start of a session remains.

You want the gates in every folder — the plugin's `everywhere` userConfig (a checkbox at
install; the outdated equivalent — a line in `~/.claude/settings.json`:
`"env": {"CLACOTO_PLUGIN_EVERYWHERE": "1"}`). Which interpreter runs the hooks — the `python`
userConfig (the outdated equivalent — `CLACOTO_PLUGIN_PYTHON`); without an answer the order is the same:
`CLACOTO_PYTHON` → the project's `.venv` → the plugin's venv → python3.

`hooks/hooks.json` is generated from the same `PROJECT_SETUP_HOOKS` table as the setup's
writing (`python3 -m claude_plugin.claude_plugin_hooks` after editing the table; a test
compares the file with the table byte by byte).

## The environment

The plugin installs nothing at installation. SessionStart keeps the plugin's venv fresh: at
the first launch (and after a change of `requirements-tools.txt` / `requirements-doc.txt` —
the requirements' hash lies in `venv-requirements.sha256` right there) a background
installation is raised `python -m venv ~/.claude/plugins/data/clacoto*/venv` with `requirements-tools.txt`
(the log — `venv-install.log` right there; a lock file against parallel sessions). Until the installation ends
`cct find` works on bare python3 — the search requires no dependencies, they are needed
by the tools and the gates with dotenv/PIL. The interpreter is chosen the same way everywhere:
the `python` userConfig (`CLAUDE_PLUGIN_OPTION_PYTHON`) → `CLACOTO_PYTHON` → the project's `.venv` →
the plugin's venv → python3.

## Updating and removing

An update — by Claude Code's own means (`/plugin` → marketplaces → auto-update
or `claude plugin update clacoto@clacoto`): the repository is pulled up, the cache is relaid,
**the state from the data directory (venv, logs) is not touched**. Third-party marketplaces
have auto-update off by default — an update on a person's request.

Removal: `/plugin uninstall clacoto@clacoto`; the venv with the whole data directory stays on
the disk (several tens of MB) — carry it off by hand: `rm -rf ~/.claude/plugins/data/clacoto*`.
The plugin added no hooks and no edits into the project's settings — there is nothing to fix.

## Onto a team

So that every clone of a project enables the plugin itself, into the **project's** `.claude/settings.json`
(it is committed):

```json
{
  "extraKnownMarketplaces": {
    "clacoto": {"source": {"source": "github", "repo": "vskuba/clacoto"}}
  },
  "enabledPlugins": {"clacoto@clacoto": true}
}
```

Claude Code will offer to enable the plugin upon trusting the project — that is a deliberate
protection, nobody runs someone else's code without knowing.

## A plugin extension of the layer

Any Claude Code plugin extends this layer: if its manifest `.claude-plugin/plugin.json`
lists a dependency on `clacoto` (a string `clacoto` or `clacoto@<marketplace>`, or an
object with a `name` field), the `hooks/` and `scripts/` directories of its installation become floors of the plugin
(the former `harness/` is accepted one more release) —
the extension points of sessions and hooks are described in [`docs/claude_plugin_ext.md`](claude_plugin_ext.md). The registry
of installations `~/.claude/plugins/installed_plugins.json` stores the plugin's `installPath`; a floor
is laid onto the path only for an enabled plugin (`enabledPlugins` in the settings), and a module's
address from a floor is assembled independently of enabling. A plugin without a dependency on clacoto
receives no floor — the layer does not know it.

An example of such a plugin — `clacoto-dsh` (a subagent harness: its own hooks, gates, a prompt
board). It lives in its own repository and its own marketplace (`clacoto-dsh@clacoto`),
in this repository there is only a pointer line about it.

## Underwater stones

* **The plugin's cache is read-only** and is overwritten by an update: the universal tools
  are edited only in the git copy of the layer (a project's submodule or a repository checkout), not in
  `~/.claude/plugins/cache/...`.
* The cache's paths change at every update — therefore in the hooks' commands only
  `${CLAUDE_PLUGIN_ROOT}`, and in the venv — only a relative path inside the data directory.
* Claude Code **does not read** the plugin's `CLAUDE.md`: short knowledge about the layer is brought
  by SessionStart and the skills, the full one — `docs/` (in the cache: `${CLAUDE_PLUGIN_ROOT}/docs/`).
* CLAUDE_PLUGIN_DATA is visible only to the hooks' processes; `bin/cct` and the Bash tool look for
  the data directory by name (`~/.claude/plugins/data/clacoto*`).

## License

MIT — the [`LICENSE`](../LICENSE) file in the repository's root; it is also declared in the manifests
(`"license": "MIT"` in `.claude-plugin/plugin.json` and in the marketplace's record), so that
Claude Code's showcase shows the license without reading the repository.