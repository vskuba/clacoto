# Code Deps — who reads whom, and the layer boundaries

> Builds the namespace dependency graph from imports, lazy imports, `importlib` names and
> string constants, then judges three boundaries: tool into core, base into a domain,
> and an upward edge between the media floors.

Search: dependency graph between packages, who imports whom, tool to core references, domain boundary check, media floors rule

## 1. What it is for

The split asks which package reads which, counting not only `import` lines but the lazy
ones inside functions, the `importlib.import_module('x.y')` names and the `'clacoto.x.y'`
string constants — everything that breaks when a package moves.

The boundary rules are three: **inward** — a tool must not reach into the core; **outward**
— the base must not reference a domain package; **floors** — universal packages depend on
each other only top-down: `http_` < `data_` < `web_` < `image_` < `pdf_` < `browser` <
`tiktok` < `media_`. Core is `clacoto.clacoto.*` plus the core-in-place packages (`tool_`,
`project`, `code_`, `deploy_`, `cct`, `commit_`, `claude_`, `claude_hook`, `claude_plugin`,
`docs_`, `event_`, `settings_`, `check_`, `data_`) and the hooks/scripts floors. In a consumer project the project's adapter `clacoto_` is core-side.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps .            # graph + stats
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps . --why tool_ code_
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps . --users project
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps . --layers
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps . --domains
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps . --floors
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps . --json
```

`--layers`, `--domains` and `--floors` exit with the number of `stop` findings. The plain
graph run prints the namespace table, cycles and cut candidates; `--json` is for machines.
`--domains` also prints the graduation report per domain. `--no-hooks` skips the
hooks/scripts floors, `--prod` drops test files as edge sources in the graph, `--why`,
`--users` and `--json` views.

## 3. How it works

The implementation splits into `code_deps_graph` (the graph), `code_deps_layers` (layer edges),
`code_deps_domains` (domain edges) and `code_deps_floors` (floor checks); `code_deps` is the CLI over them.

The graph folds a file path into a namespace and extracts references by the same shapes
the layer already owns (`code_import`'s import extraction, `code_import_prefix`'s dotted
string pattern). The report counts fan-in/fan-out per namespace, finds strongly connected
groups (cycles) and names cut candidates: an edge whose single imported name sits at a
single site. String and constant edges carry no names and are never cut candidates.

Every boundary finding has a level: `stop` if the offending line was added or changed,
`look` for debt already there — the same split `code_lint` uses. The inward allowlist
`code_deps_allow.txt` covers only designed extension seams. Inside the base's own
`src/clacoto/` floor the frozen public face does not apply; a consumer may cross the core
only through frozen `module:name` pairs (the list `code_surface` guards). The domain
boundary excludes test files as sources; domain → base is fine, domain → another domain is
`look`. The floors rule judges only packages in the floor list and excludes test sources.

## 4. Known problems

- **F-strings holding a module path are not resolved** — the same spot where
  `code_import_prefix` refuses to rewrite them; the reference stays invisible.
- **Docstrings are prose** and stay out of the graph, as they do in the codemod.
- **Tests carry no exemption on the inward boundary**: a test importing core is a finding.
  The domain boundary does exclude test sources.
- **The allowlist is for seams, not debt**: accumulated debt belongs in the report.
- **`--prod` changes the graph and cycle verdict** by dropping test edges; the boundary
  checks do not take it — the domain and floors checks already exclude test sources, and
  the inward boundary counts them.
- **No `clacoto_` package in the layer**; the adapter is a project-side name only.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          23733b4a
code_deps     fb3f35ea
code_deps_domains 362ad978
code_deps_floors 35234978
code_deps_graph b19b4004
code_deps_layers 1e53d583
-->
