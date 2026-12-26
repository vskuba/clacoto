# Ecosystem versioning — per-repo semver and one API level

> Each repository carries its own version number; compatibility across the ecosystem is
> checked by the base's API level, not by comparing the repositories' versions. The frozen
> names an extension may import are rendered from the code.

Search: ecosystem versioning API level, semver per repository, min api level extension, API level bump rule, frozen plugin-facing surface, report seam version

## 1. Per-repo semver and the API level

**Semver per repo.**

* Every repo declares its version in `pyproject.toml` (`[project] version`) and — for a
  plugin repo — `.claude-plugin/plugin.json` (`version`), **kept equal**: the precheck
  `plugin` check stops a difference, and the suite holds the base's three declarations
  (pyproject, manifest, the `CLACOTO_BASE_VERSION` checkout constant in
  `clacoto_extensions`) equal. The base exposes its version once:
  `importlib.metadata.version("clacoto")` for a pip install, the constant for the
  submodule/checkout mode.
* The bump cannot be forgotten: the landing does it ([deploy_integrate.md](../tool/deploy_integrate.md)
  § 1, step `bump`); which part of the number moves when — [deploy_ship.md](../guide/deploy_ship.md) § 4.
* `cct status` (`clacoto.clacoto.clacoto_versions`) prints the installed version and API
  level of the base and every extension on this machine — read-only — and flags mismatches.
  The second line names the universal tools half: it carries the installed `clacoto-tools`
  version and the range the core declares (`clacoto-tools>=1.0,<2`); an installed pair
  outside that range counts as a mismatch, and a missing tools distribution is reported as
  missing.

**The API level.**

* The base exports one integer from one public place:
  `clacoto.clacoto.clacoto_api.CLACOTO_API_LEVEL`.
* **Bump rule.** The level moves up by one when the public seam changes: a frozen public
  name ([../reference/api_names.md](../reference/api_names.md)) is added, removed or renamed,
  or a frozen name's signature or guaranteed behaviour changes in a way an extension can
  notice. A bug fix or an internal refactor does not move it. The level never goes down.
* The names list and the level move together: the precheck `api` check stops a change that
  edits `CLACOTO_API_NAMES` without bumping the level (and a level that went down); the
  suite holds every frozen name to a live address; the `api-names` docs block renders both
  from the code.
* An extension declares the minimal level it needs — **`min_api_level` in its registration
  is the canonical place** (the same dict that already carries `min_base_version`; a
  plugin-mode plugin that is never pip-installed carries the same block in its manifest's
  `clacoto` field). At session start its existing SessionStart hook checks it through the
  base helper:

  ```python
  from clacoto.clacoto.clacoto_api import clacoto_api_check
  line = clacoto_api_check(MIN_API_LEVEL, 'my-extension')
  if line:
      print(line)      # one clear line: what to update — never a crash, never silence
  ```

* On discovery the base skips an extension whose `min_api_level` exceeds the installed level
  (or whose `min_base_version` exceeds the installed version) — degrade, don't crash, exactly
  like a missing extension. The skip is never silent: `clacoto_extensions_report()` keeps the
  reason, and `cct status` prints it.
* The `contract` field versions the *registration schema* independently so the shape can
  evolve without breaking old readers. The `usage_signals` schema version
  (`TOOL_USAGE_SIGNALS_VERSION`) and the decisions-report version
  (`TOOL_USAGE_DECISIONS_VERSION`) remain the compatibility handshake for contributed
  signals ([extension_contract.md](extension_contract.md) §4).
* Base public-surface stability follows [clacoto.md](../guide/clacoto.md): extend with defaulted
  parameters, never rename/reorder/delete a public function an extension may call.

## 2. The machine-piece refresh

`clacoto_machine_stamp` and `clacoto_machine_refresh`, the pinned export and the installers
that read it are described once, in
[deploy_ship.md](../guide/deploy_ship.md) § 4 and § 10.

## 3. The report seam

The dashboard page and the base meet at exactly two public places, both frozen at API level
3.

* **Renderer discovery, base → page.** `clacoto.clacoto.clacoto_stats_renderer` discovers the
  installed page renderer through the entry-point group `clacoto.stats_renderer`, or through
  the sidecar `.clacoto/stats_renderer.json` of an enabled plugin root (the same
  install-discovery the report sections use). A registration is `{contract, page, legacy,
  cli}` — a page writer `page(model, path)`, a legacy card renderer `legacy(data)`, a
  console-script name `cli` used only when the plugin's modules cannot be imported; a bare
  callable means the page writer. Nothing registered, every seam answers `''` and the caller
  prints one clear hint; the terminal summary, the model cache and `--json` still work, while
  an explicit `cct stats --html/--open/--pdf` prints the hint and exits `2`. Discovery is lazy
  and failure-soft. The base names no extension while discovering — the group and the sidecar
  carry the name, not `tool_stats`.
* **The report facade, page → base.** `clacoto.clacoto.clacoto_report` is the one module a
  dashboard-style extension imports for data and actions: `clacoto_report_model(...)` answers
  the versioned model with the base's own acquisition rule (filtered collects fresh; the
  machine-wide shape answers from the stable cache), `clacoto_report_reports_dir()`,
  `clacoto_report_schema_version()`, the section contract, and the **fixed action API** —
  named functions (`clacoto_report_recipe_save/recipe_dismiss/usage_apply/memory_forget/
  memory_edit/slots_set/decision_decide`) plus `clacoto_report_action(name, …)` dispatching
  through an explicit table, never a composed-name lookup. Every action answers
  `{ok, message, path}`, failure-soft. A dashboard declares
  `CLACOTO_DASHBOARD_MIN_API_LEVEL = 3`; on an older base every page and action degrades to
  the one `clacoto_api_check` line instead of importing internals.

## 4. Why

Each repository releases on its own clock, so one shared version would force every extension
to ship when the base does. The API level is the one compatibility number that crosses the
boundary: a frozen name can only change when that level moves, and a plugin checks it at
session start instead of guessing from a package version.

## 5. Example

❌ The base renames a frozen public function and bumps only its patch version.
✅ The base keeps the old name, adds the new one, and raises `CLACOTO_API_LEVEL` in the same
change; `clacoto_api_check` names the required level.
