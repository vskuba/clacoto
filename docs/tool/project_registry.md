# Project registry — the machine's list of installed projects

> `project_registry` is the one answer to "which projects does Clacoto know on this machine":
> a single file, written by `cct init` and by the SessionStart hook, read by the dashboard.
> It also keeps a person's no for a repository without Clacoto outside the repository.

Search: project registry, installed projects list, register a project, cct projects, cct projects decline, session offer, machine projects file

## 1. What it is for

The dashboard is installed once and is common to all projects, so it must know them
without guessing by folder globs. `cct init` lays out the project files and registers
the project; a session in an installed project registers it too. The registry is that list,
and its `declined` map is the machine's memory of "no" answers so the SessionStart question
is asked once per repository.

## 2. Installed

One function, `project_registry_is_installed`: `.clacoto/` in the root of a git
checkout (a linked worktree answers with its main checkout) plus the required files
that prove the project tools stand (`PROJECT_REGISTRY_REQUIRED_FILES`: `__init__.py`,
`clacoto_find.py` and `clacoto_env.py` of the `clacoto_` namespace). `cct init` lays out
more, but a project installed earlier or without the optional parts is installed all
the same. `.clacoto/core` alone (the
old core), the checkouts of the layer and of its plugins, and a home folder are not
projects.

The plugin works in every repository, with the universal tools alone when the project has none
of its own. Such a repository stands in the map `used`: `project_registry_shown()` returns it
beside the installed projects, and the dashboard shows both. `project_registry_list()` keeps to
the installed ones, for whoever needs the project's own files.

## 3. The file

One machine file under the cache folder of the journal's owner module
(`~/.cache/claude_recipe_show/projects.json`; `CLACOTO_PROJECTS_FILE` overrides it
for tests and custom cache homes):

```json
{"version": 1,
 "projects": {"/path/to/project": {"name": "project", "registered": 1234567890.0}},
 "used": {"/path/to/other": {"name": "other", "registered": 1234567890.0}},
 "declined": {"/path/to/plain": {"asked": 1234567890.0}}}
```

The `declined` map is keyed by the main checkout and stores the `asked` stamp. It lives
in the machine file, never in the repository, so a linked worktree answers with its main
checkout. An old file without `declined` reads as an empty map.

Writes are atomic (a temp sibling, then `os.replace`) under an `flock` sidecar.
`project_registry_register(root)` upserts the main checkout and removes its `declined`
row — an `init` answer wins over an old no; `project_registry_list()` returns
`[{name, root, registered}]` sorted by name and re-runs the installed check on reading —
a deleted folder is not listed, its row stays. Two roots with one name stay
distinguishable as `name (parent folder)`. `project_registry_decline(root)` records the
no for the main checkout of `root` and returns it, or `''` outside git;
`project_registry_is_declined(root)` checks the main checkout (one read when `root`
itself is the declined root, no git call).

## 4. Commands

`cct projects` prints the list (`name  root`):

```bash
cct projects
# alpha  /path/to/alpha
# beta  /path/to/beta
cct projects decline [folder]
# declined: /path/to/plain
```

`cct projects` alone lists as before. `cct projects decline [folder]` records the no for
`folder` (default: the current folder) and prints one line: `declined: <root>`; outside
git it prints `not a git checkout: <folder>` and exits `2`.

## 5. Who writes

- `cct init` registers at its end and removes a declined row for the main checkout.
- The SessionStart hook registers an installed project that is not in the registry
  yet, and any other repository as `used`: not the home folder, a scratch copy under `/tmp`, the
  layer, its plugins or a declined root. One read of the file in the common case, no git call, no output.
- A repository without Clacoto: when `project_registry_prepare(cwd)` names a checkout
  that is not declined and `project_registry_offer(cwd)` accepts it, SessionStart prints
  a short offer. The text states that the repository has no Clacoto, asks
  "Connect Clacoto to this project?" once, gives yes (`cct init` in the main checkout,
  then say which files were made), no (`cct projects decline`), and says not to run
  `cct init` without the person's yes. `cct projects decline` records the no outside
  the repository.
- Not offered: a declined root; an installed project; the layer's and plugins' own
  checkouts (`.claude-plugin/plugin.json` and `PROJECT_CLACOTO_LAYER_MARKS`); a checkout
  with only the old `.clacoto/core`; a folder outside git; a linked worktree of a
  declined repository; and a session whose hook payload carries `agent_id` or
  `agent_type` (subagent or teammate); a card of the task board. The SessionStart payload has no headless field,
  so headless is not distinguished.
- Speed: the common case — a registered or declined main checkout — is one read of the
  file and no git call; the hook shares that read between registration and the offer check.

The report takes its project names from the registry; the glob scan only fills a
missing registry once, so existing installations appear by themselves. An existing
registry without a project means there are no projects.
`meta.project_roots` maps each offered name to its root.

## 6. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `cct projects` is empty on an old machine | Existing installations appear on the first report or SessionStart; or run `cct init` in the project. |
| A project is not listed after a move | Registration is keyed by root: re-run `cct init` in the new checkout, or start a session there. |
| Two projects show as `name (parent)` | Same folder name under different parents — the parent disambiguates them. |
| A headless session still gets the offer | The SessionStart input has no headless field; only `agent_id`/`agent_type` mark a subagent, so headless is not filtered. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          31cc8fa8
project_registry 2fe34c4d  unverified
-->
