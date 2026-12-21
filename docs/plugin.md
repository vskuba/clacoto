# Clacoto as a Claude Code plugin

The same repository supports two installations: a **submodule** in a project (`docs/getting_started.md`)
and a **Claude Code plugin** — once per machine, working across all projects at once.
The plugin does not replace the submodule; it closes its "cold start": the `cct find`
search and the gates work from the first session, before any `git submodule add`.

## Installation

In a Claude Code session:

```
/plugin marketplace add vskuba/clacoto
/plugin install clacoto@clacoto
```

(a local checkout: `/plugin marketplace add /path/to/clacoto`). Restart the session —
and `cct` appears in the PATH, while `/clacoto:find`, `/clacoto:setup`, `/clacoto:tool-new` —
in the command list. Check: `/plugin list`. By time: the installation — 10 s, once per
machine; connecting a project via `/clacoto:setup` — 90 s.

## What it gives and what it does not give

|                    | submodule + `cct_setup`     | plugin                                   |
|--------------------|-----------------------------|------------------------------------------|
| `cct find` from any directory | yes (`cct`) | yes (`cct` in the PATH, item 3 below)    |
| gates ("search first", recipe, tool_usage) | in the project settings | across all projects at once |
| the tools of **this project** (`.clacoto/tools/<ns>_/`, `.env`) | yes | no — only the submodule brings them |
| edits of the universal tools | in the `clacoto-tools` repository | no: the plugin cache is read-only; universal tools install from `clacoto-tools` |

The entry point `bin/cct` in the plugin searches upward from the cwd: the nearest directory
with `.clacoto/` is the project root — the walk stops there and does not climb to an outer
checkout. With the layer in `.clacoto/core`, `cct` runs the layer's dispatcher against that
project; with `tools/` but no `core` (the pip layout) it execs the project's own
`<root>/.venv/bin/cct`, same args and cwd; without any project — a search over the layer's
universal tools from the plugin's directory. A pip project without that console script still
runs the plugin's layer against the root, but only on an interpreter that imports
`clacoto_tools` for that layer. The same probe applies to an interpreter named by the
environment in every case: when the configured python cannot import the tools, the entry prints
one note, skips it, and continues down the candidate list — the matching plugin data-directory
venv, the layer checkout's own `.venv`, the project's `.venv`, then `python3`. Every candidate
is probed once per run, and when none imports the tools the entry exits 2 with one install line
on stderr instead of a traceback. When this entry runs from a plugin cache directory, it follows
the `installPath` of its plugin in `~/.claude/plugins/installed_plugins.json` — a stale cache
directory left on a
session's PATH does not answer with its old layer; a checkout always answers for itself.

## There is no doubled gate

If a project is already connected as a submodule and its `cct_setup` wrote the hooks into
settings.json, the plugin copy **does not double** the check: the launcher
(`hooks/hook.sh`) on every call looks whether the same hook is listed in
`.claude/settings.local.json`, the project's `.claude/settings.json`, or
`~/.claude/settings.json` (by the script name or by the dispatcher group) — if it is, it stays silent. The flip side: `cct_setup --claude-hooks` on a machine with the plugin enabled
(`enabledPlugins: "clacoto@…": true`) does not write the hooks and says why — a second copy
is not needed. In projects without Clacoto the plugin's gates stay silent altogether: the plugin for the whole machine
must not block code writing where nobody called it — there only a hint at the start of a session remains.

Want the gates in all folders — that is the plugin's `everywhere` userConfig answer (a checkbox
at installation; a stale equivalent — a string in `~/.claude/settings.json`:
`"env": {"CLACOTO_PLUGIN_EVERYWHERE": "1"}`). What to run the hooks with — the `python`
userConfig (a stale equivalent — `CLACOTO_PLUGIN_PYTHON`); without an answer the order is the same:
`CLACOTO_PYTHON` → the project's `.venv` → the plugin's venv → python3.

`hooks/hooks.json` is generated from the same `PROJECT_SETUP_HOOKS` table as the setup's
writing (`python3 -m claude_plugin.claude_plugin_hooks` after editing the table; a test
compares the file with the table byte for byte).

## Environment

The plugin installs nothing at install time. The plugin's data-directory venv
(`~/.claude/plugins/data/clacoto*/venv`) is synced to the plugin's pinned runtime dependencies
from the committed `requirements-pinned.txt` export of `uv.lock`. Its freshness stamp is
`<plugin version>@<sha256 of requirements-pinned.txt>` in `venv-requirements.sha256` beside the
venv: **every plugin update re-syncs the venv**, even when the pinned file is unchanged, and a
regenerated lock does too. An existing venv is synced **synchronously before any hook or consumer
uses it** (SessionStart, the hook launcher, `cct`, and the installed plugin's other console
scripts); a brand-new machine has no venv yet, so its first build stays in the background
(`python -m venv`, the log is `venv-install.log`, a lock file keeps parallel sessions to one
build; an older cache without the export falls back to `requirements-tools.txt`). Success is
written only after an import probe passes: `import clacoto_tools` and the compatibility alias
`import clacoto.text_`. If the synced venv cannot import them, the hook degrades to one line with
the exact fix command (`<venv>/bin/python -m pip install -r requirements-pinned.txt`) instead of
a traceback, and does not retry on every call for the same plugin version. The interpreter is
chosen the same way everywhere:
the `python` userConfig (`CLAUDE_PLUGIN_OPTION_PYTHON`) → `CLACOTO_PYTHON` → the project's `.venv` →
the plugin's venv → python3. The entry point `bin/cct` probes every candidate for
`clacoto_tools` with the layer it runs on the path, in every project layout: an environment
answer that fails is reported with one note and skipped; the plugin data-directory venv
matching the layer, the layer checkout's `.venv`, the project's `.venv`, and python3 are tried
in that order, and python3 is used only when the same probe passes.

## Update and removal

The update — by the means of Claude Code (`/plugin` → marketplaces → auto-update
or `claude plugin update clacoto@clacoto`): the repository is pulled, the cache is repacked,
**the state from the data directory (venv, logs) is not touched**. For third-party marketplaces
the auto-update is off by default — the update is on the human's request.

Removal: `/plugin uninstall clacoto@clacoto`; the venv with the whole data directory stays on
disk (a few dozen MB) — remove by hand: `rm -rf ~/.claude/plugins/data/clacoto*`.
The plugin did not add hooks or edits to the project's settings — nothing to fix.

## Per command

For every project clone to enable the plugin itself, into the **project's** `.claude/settings.json`
(committed):

```json
{
  "extraKnownMarketplaces": {
    "clacoto": {"source": {"source": "github", "repo": "vskuba/clacoto"}}
  },
  "enabledPlugins": {"clacoto@clacoto": true}
}
```

Claude Code will offer to enable the plugin when the project is trusted — this is a deliberate protection,
nobody runs someone else's code without knowing.

## The layer-extension plugin

Any Claude Code plugin extends this layer: if its manifest `.claude-plugin/plugin.json`
lists a dependency on `clacoto` (a `clacoto` string or `clacoto@<marketplace>`, or
an object with a `name` field), the `hooks/` and `scripts/` directories of its installation become plugin floors
(the old `harness/` is accepted for one more release) —
the session and hook extension points are described in [`docs/claude_plugin_ext.md`](claude_plugin_ext.md). The registry
of installations `~/.claude/plugins/installed_plugins.json` stores the plugin's `installPath`; a floor
is put on the path only for an enabled plugin (`enabledPlugins` in the settings), and the module address
from a floor is composed regardless of enabling. A plugin without a dependency on clacoto
gets no floor — the layer does not know it.

An example of such a plugin is `clacoto-dsh` (a sub-agent harness: its own hooks, gates, a board
of prompts). It lives in its own repository and its own marketplace (`clacoto-dsh@clacoto`),
in this repository there is only a pointer string about it.

## Pitfalls

* **The plugin cache is read-only** and is overwritten by an update: the universal tools are
  edited only in the `clacoto-tools` repository and installed as that distribution; the base
  checkout keeps the core and the plugin plumbing. Never edit the installed files in
  `~/.claude/plugins/cache/...` or in a venv's site-packages.
* The cache paths change at every update — that is why in the hook commands only
  `${CLAUDE_PLUGIN_ROOT}`, and in the venv — only a relative path inside the data directory.
* The `CLAUDE.md` of a Claude Code plugin is **not read**: a short knowledge about the layer is delivered
  by SessionStart and the skills, the full one — `docs/` (in the cache: `${CLAUDE_PLUGIN_ROOT}/docs/`).
* CLAUDE_PLUGIN_DATA is visible only to the hook processes; `bin/cct` and the Bash tool search
  the data directory by name (`~/.claude/plugins/data/clacoto*`).

## License

MIT — the [`LICENSE`](../LICENSE) file at the repository root; it is also declared in the manifests
(`"license": "MIT"` in `.claude-plugin/plugin.json` and in the marketplace entry), so that
the Claude Code showcase shows the license without reading the repository.
