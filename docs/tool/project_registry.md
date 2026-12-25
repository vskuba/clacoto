# Project registry — the machine's list of installed projects

> `project_registry` is the one answer to "which projects does Clacoto know on this machine":
> a single file, written by `cct init` and by the SessionStart hook, read by the dashboard.

Search: project registry, installed projects list, register a project, cct projects, machine projects file

## 1. What it is for

The dashboard is installed once and is common to all projects, so it must know them
without guessing by folder globs. `cct init` lays out the project files and registers
the project; a session in an installed project registers it too. The registry is that list.

## 2. Installed

One function, `project_registry_is_installed`: `.clacoto/` in the root of a git
checkout (a linked worktree answers with its main checkout) plus the required files
that prove the project tools stand (`PROJECT_REGISTRY_REQUIRED_FILES`: `__init__.py`,
`clacoto_find.py` and `clacoto_env.py` of the `clacoto_` namespace). `cct init` lays out
more, but a project installed earlier or without the optional parts is installed all
the same. `.clacoto/core` alone (the
old core), the checkouts of the layer and of its plugins, and a home folder are not
projects.

## 3. The file

One machine file under the cache folder of the journal's owner module
(`~/.cache/claude_recipe_show/projects.json`; `CLACOTO_PROJECTS_FILE` overrides it
for tests and custom cache homes):

```json
{"version": 1, "projects": {"/path/to/project": {"name": "project", "registered": 1234567890.0}}}
```

Writes are atomic (a temp sibling, then `os.replace`) under an `flock` sidecar.
`project_registry_register(root)` upserts the main checkout; `project_registry_list()`
returns `[{name, root, registered}]` sorted by name and re-runs the installed check
on reading — a deleted folder is not listed, its row stays. Two roots with one name
stay distinguishable as `name (parent folder)`.

## 4. Commands

`cct projects` prints the list (`name  root`):

```bash
cct projects
# alpha  /path/to/alpha
# beta  /path/to/beta
```

## 5. Who writes

- `cct init` registers at its end.
- The SessionStart hook registers an installed project that is not in the registry
  yet — one read of the file in the common case, no git call, no output.
- A repository without Clacoto: the hook does nothing (running init in somebody's
  repository creates files there). `project_registry_prepare(root)` names such a
  checkout; a first-session hint or a person typing `cct init` calls init, and the
  registration follows.

The report takes its project names from the registry; the glob scan only fills a
missing registry once, so existing installations appear by themselves. An existing
registry without an installed project means there are no projects.
`meta.project_roots` maps each offered name to its root.

## 6. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `cct projects` is empty on an old machine | Existing installations appear on the first report or SessionStart; or run `cct init` in the project. |
| A project is not listed after a move | Registration is keyed by root: re-run `cct init` in the new checkout, or start a session there. |
| Two projects show as `name (parent)` | Same folder name under different parents — the parent disambiguates them. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          01abe651
project_registry 69d75b52  unverified
-->
