# The Clacoto ecosystem — the base layer and its extensions

> The architecture of the base and the extensions around it: the dependency rule, the
> extension points, the mechanical guards, and how a domain is incubated and graduated.
> The per-package verdicts are measured by `cct code_deps . --json`; this page states the rule.

Search: ecosystem architecture, base extension dependency direction, core universal plugins project tools, extension incubation graduation, ecosystem mechanical guards, extension migration checklist

## 1. The dependency rule: base ← extensions

The base keeps **the core** and depends on the **universal tools** distribution
`clacoto-tools`. They are two regular Python packages with separate import names: core is
`clacoto`, universal tools are `clacoto_tools` (there is no shared `clacoto` namespace):

* **core** — what Clacoto does to itself: `tool_`, `project` and `cct`, `code_`, `deploy_` and
  `commit_`, the hook dispatcher (`src/clacoto/hook_/claude_hook`), the plugin plumbing
  (`scripts/claude_plugin`), the session locator (`claude_`), the self-documentation engine
  (`docs_`), the settings declarations (`settings_`), the API service and its tokens and jobs
  (`api_`, `token_`, `job_`, `service_`), the package checks and data declarations
  (`check_`, `data_`, `hook_`, `pipeline_`, `widget_`), and the nested `clacoto.clacoto.*`. This is the **one** core list:
  `code_deps.CODE_DEPS_CORE` is its mirror; the packages outside the nested namespace are
  **core-in-place** during the transition.
* **universal** — useful to any project **without domain knowledge**: storage clients,
  config/logging/time/json/file, HTTP, git/ssh/docker, the AI framework base, text quality,
  and the path/bootstrap (`clacoto_tools.path`). They live in `clacoto-tools/` and ship as the
  `clacoto-tools` distribution (`clacoto-tools>=1.0,<2`). The core discovers collections only
  through the `clacoto.collections` entry-point group; `clacoto-tools` registers itself, and a
  consumer package may add another one without the base naming it.

Everything that needs application-domain knowledge is a **domain**: it incubates inside the
base as a marked package (§4) and **graduates** into an extension plugin once the domain has
enough tools. The first domain, `patterns`, has graduated: the packages are gone from the
base, the plugin is discovered through the entry-point group, and the base now incubates no
domain (`CODE_DOMAINS = {}`).

* An extension **may** import the base's public constants and functions, register hooks and
  skills, and contribute `usage_signals`.
* The base **never** imports, depends on, or names an extension — not in code, not in
  `pyproject.toml` dependencies, not in the plugin manifest, not in a hook command. If the
  base needs a behaviour an extension provides, it exposes an **extension point** and stays
  neutral when no extension is present (the `claude_plugin_ext` pattern).
* **The report page is discovered, not named.** The base finds a page renderer under
  `clacoto.stats_renderer` (or the `.clacoto/stats_renderer.json` sidecar of an enabled
  plugin) and calls only the normalized contract; nothing registered prints one clear line.
  The seam is described in [ecosystem_versioning.md](ecosystem_versioning.md) §3.

### 1.1 The nine rules (owner, 2026-12-18)

Four layers — **core**, **universal tools**, **plugins** (extensions on top of the base)
and **project tools** (a consumer app's `.clacoto/tools/`). The dependency arrow is
one-way; the reverse arrow is forbidden. These nine rules are the contract; the About
page (`docs/reference/clacoto_about.html`, slide "Layers") draws them.

1. **Core** → may use universal tools.
2. **Universal tools** → depend only on each other, on nothing else (not core, plugins or
   projects).
3. **Plugins** → depend on the core and may use universal tools.
4. **Project tools** → universal tools, and the core only through its **public API** (the
   same one plugins use), never its internals; never a plugin.
5. **Plugin ↔ plugin**: no imports; they meet only through an extension point the core or
   a plugin offers, and the link is **soft** — without the other plugin everything still
   works.
6. **Reverse direction**: the core names no plugin or project (it offers extension points,
   they register); universal tools know none of core, plugins or projects.
7. **No cycles**: universal tools depend on each other only top-down (floors), so any one
   of them can be taken alone.
8. **Placement**: hooks/checks, the usage journal, the extension registry and the stats
   schedule are **core**; the shared test isolation (`tests_isolation`, `tests_sandbox`) is
   a **universal tool** and must not depend on core.
9. **Not only imports**: files on disk, env variables, HTTP ports and command calls are
   dependencies too and follow rules 1–8. Each channel has **one owner** that declares its
   name in one place (public API or extension point); consumers ask, never hard-code; an
   absent owner degrades softly. Env names live in
   `clacoto-tools/docs/reference/env_registry.md`; the paths and ports of rule 9 have their
   own ledger — `clacoto_tools.config_.config_channel`.

`code_deps` (`--layers`) enforces rules 1–4/6 on imports: a universal tool reaching the core
is a finding — `stop` for a new or changed line, `look` for debt already present; the precheck `layers`
promotes a production reach to `stop` and keeps a test reach `look`. `code_deps_graph` keeps
`code_domain_keep()` subpackages unfolded, so an edge into one is seen; `code_deps_layers` turns the graph
into the layer verdict. Rules 3 and 4: a plugin
or project tool crossing into the core only at frozen `module:name` pairs
(`docs/reference/api_names.md`) stands on the **public face**. Inside `src/clacoto/` the face
never applies: rule 2 forbids a universal tool to reach the core at all. The reverse-leak
guard (`tests/clacoto_ecosystem_test.py`) enforces rule 6 on names; the channel guard
(`code_channel`, precheck `channels`) enforces rule 9 on literals. The cycle floors (rule 7)
and the placement move of `tests_isolation` (rule 8) are the guards still being built.

## 2. How an extension plugs in

Three mechanisms already exist; the contract in
[extension_contract.md](extension_contract.md) keeps them and adds the missing one (tool
roots).

1. **Floors by manifest.** `clacoto.clacoto.clacoto_extensions.clacoto_plugin_floors()` reads
   `~/.claude/plugins/installed_plugins.json`; for every installed plugin whose
   `.claude-plugin/plugin.json` depends on `clacoto` it puts the plugin's `hooks/` and
   `scripts/` (legacy `harness/`) on `sys.path` — only for an **enabled** plugin. The manifest
   dependency is a string `clacoto` / `clacoto@<marketplace>` or an object with a `name`.
2. **Extension points by name.** `claude_plugin_ext` walks `sys.path` with
   `pkgutil.iter_modules` for modules named `claude_session_ext_*` (session panels) and
   `claude_hook_ext_*` (hooks); a missing / broken / throwing module degrades to neutral
   behaviour.
3. **`usage_signals`.** A function `usage_signals() -> list` — historically only a floors
   route. The report discovers providers through the **one extension resolver** (the
   registration's `usage_signals = "module:func"` field, pip mode, ∪ the sidecar rows, plugin
   mode) and keeps the floors walk as the checkout fallback. Rows arriving through two
   addresses are counted once (`tool_usage_decisions.tool_usage_decisions_signals`). The
   record shape is versioned by `TOOL_USAGE_SIGNALS_VERSION`; a contributor checks it before
   feeding (`docs/reference/project_usage_contract.md` §3). This is the only designed seam in
   `code_deps_allow.txt`.

**The gap these did not cover:** extension **tool roots** were not registered, so `cct find` /
`cct list` did not see extension tools; [extension_contract.md](extension_contract.md) closes
it on the discovery side.

## 3. Mechanical guards

Two guards make the rule enforceable, not aspirational:

1. **`code_deps`: the base never references a domain package.** The outward companion
   `code_deps_domains` (`cct code_deps . --domains`) judges every edge **into** a domain
   package (§4): a base core or universal package reaching a domain package is a finding —
   `stop` when its line is new or changed in the diff, `look` on existing debt. Domain → base
   is fine; domain → another domain is `look` (cross-domain debt, never blocks). `code_deps_is_test` excludes test files as sources: the boundary measures **production** references. The CLI exit
   code is the `stop` count, so a base edit that reaches outward fails CI. The seam allowlist
   (`code_deps_allow.txt`) stays reserved for the inward `usage_signals` seam.
2. **The base manifest and packaging name no extension.** `tests/clacoto_ecosystem_test.py`
   asserts the base `.claude-plugin/plugin.json` carries **no `dependencies` field**, that no
   requirements file or `pyproject.toml` declares a `clacoto-<domain>` distribution, and that
   neither the domain declaration nor the discovery module hard-codes an extension name.

## 4. Domain marking, incubation and graduation

A domain is marked in **one place**: `clacoto.clacoto.code_.code_domain.CODE_DOMAINS` —
domain → its packages (paths under the floor, a whole package or a `pkg/sub` subpackage),
its skills and its hooks. Every domain the base has incubated has graduated, so the
declaration is currently empty (`CODE_DOMAINS = {}`); a marked declaration has this shape —
the first domain's, before it moved out:

```python
CODE_DOMAINS = {
    'patterns': {
        'packages': ('code_/map', 'code_/pattern', 'html_', 'css_', 'font_'),
        'skills': ('code-map',), 'hooks': (),
    },
}
```

The boundary rule (§3) and the graduation report both read this declaration, so a package
is marked once and judged everywhere. The declaration names domains and their in-base
packages/skills/hooks only — never an extension plugin.

**Graduation report** — `cct code_deps . --domains` (or `python -m
clacoto.clacoto.code_.code_graduation .`). Per domain it measures **modules** and **public
functions** (the catalog inventory, tests excluded), **live runs** in the usage journal
(synthetic probe records dropped), its **own skills and hooks**, and **edges to the rest of
the base** (base → domain must reach zero; domain → base is fine; cross-domain is debt to cut
or co-locate).

The verdict is **READY** only when the base → domain site count is zero and both thresholds
are met (`CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS = 20`,
`CODE_DOMAIN_GRADUATION_MIN_RUNS = 10`, constants in `code_domain`). A ready domain is also
surfaced as a one-line candidate in `cct usage --decisions`; the line names the domain, never
an extension plugin.

**The first graduation is done.** Before the move, the report measured `patterns` at 17
modules, 47 public functions, 161 live runs, its `code-map` skill and 0 base → domain sites —
READY. The former blocker — the universal `image_` reading `font_` — was cut first: the
caption font picker moved into the base as `image_/image_font_pick.py`, and `image_film.py`
reads it there. With the declaration empty, `cct code_deps . --domains` prints an empty,
clean report — the machinery stays for the next domain to incubate.

**Incubation/graduation principle.** A domain grows inside the base until it has enough
tools and real usage; then it graduates into an extension plugin that depends on the base
and declares a minimal base version. Graduation moves a domain out — it does not wire one
in: the base never depends on, imports or names the graduated extension.

## 5. Migration checklist (per domain)

1. Cut every **base → domain** production edge to zero (`cct code_deps . --domains`),
   refactoring the base feature that called it (e.g. `image_` → `font_`).
2. Move or genericize test/nominal references so no base test names the domain's future
   extension; split mixed packages internally first.
3. Register the extension's tool root and signals; declare `min_base_version`; declare the
   variables its tools read and the names it still answers to. See
   [extension_contract.md](extension_contract.md) and
   [extension_declarations.md](extension_declarations.md).
4. Run `cct code_deps . --domains` — the base → domain boundary must be clean; run the
   manifest guard (`tests/clacoto_ecosystem_test.py`). The domain's skills and hooks travel
   with it; the base keeps only its core skills.

## 6. What to read nearby

| Question | File |
|---|---|
| Tool roots, hooks, skills and `usage_signals` | [extension_contract.md](extension_contract.md) |
| Env variables, channels and deprecated names | [extension_declarations.md](extension_declarations.md) |
| Per-repo semver and the API level | [ecosystem_versioning.md](ecosystem_versioning.md) |
| The frozen plugin-facing names | [../reference/api_names.md](../reference/api_names.md) |
| The layer's own rules / public-surface caution | [clacoto.md](../guide/clacoto.md) |

## 7. Why

The arrow points one way because an extension may be absent: the base must work with no
plugin installed, so it cannot import a name it does not own. The same reason makes every
channel a declaration: a hard-coded path or env name in the base would silently bind it to
one plugin's folder. Incubation keeps a domain in the base while its boundary is still
moving; graduation moves it out before it becomes a second owner of the same rule.

## 8. Example

❌ The base imports `clacoto_sample` to render the report card.
✅ The base discovers a `clacoto.stats_sections` entry point and folds the returned section; no
extension installed means the report still renders without that section.
