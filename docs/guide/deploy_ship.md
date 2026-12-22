# Deploy Ship — the release: from a branch to a working machine

> A change is released when the machine runs it, not when it is pushed: land, push, list, build,
> check, switch, verify — and the way back. One-command `deploy_ship` is **not built yet**
> (`rule/deploy.md` § 4); today the steps run with the commands of § 2.

Search: how to release a change, steps to deploy the new version, first installation of the plugin,
ordinary plugin update, rollback to the previous version, where the version number is written,
release checklist, release broke something what to do

## 1. Before you start

The change lives on its own branch in its own worktree: written, tested with the affected tests,
reviewed by somebody other than its author. An agent card never lands, bumps, pushes or installs.
The session in charge may land its own documentation-only change without a second reader.

| Action | Who |
|---|---|
| land, push, release a PATCH or MINOR | the owner, or the one session the owner has put in charge |
| MAJOR, removing a package, rewriting published history | the owner's explicit yes each time |
| restarting a service that carries other people's running work | the owner |
| any of these from an agent card, a hook or a test | nobody |

## 2. Quick guide

What works today; the target is one command, `deploy_ship` (§ 3, rule state in `rule/deploy.md`
§ 4). `<repo>` is a path, `<plugin>` and `<marketplace>` are the names from `claude plugin list`.

**An ordinary release** (the letters are this guide's own; the full numbered steps are in § 3)

```bash
cct deploy_.deploy_integrate <repo> <branch>            # a. checks and tests, changes nothing
cct deploy_.deploy_integrate <repo> <branch> --land     # b. land: merge, version, local tag
git -C <repo> push origin <default branch> <tag>        # c. push the branch and the tag of step b
claude plugin marketplace update <marketplace>          # d. bring the new plugin copy
claude plugin update <plugin>@<marketplace>
<extension> update                                      # e. when a package has its own update command
systemctl --user restart <unit>                         #    only units that run the released code
```

The last step, f: `/reload-plugins` in an open session, then the checks of § 13 and a look at the
live page. Until it is green the change is landed, not released.

Several repositories: from the dependency upwards, the pins move with the locks (§ 5).
Only documentation: steps a–c with `--no-bump`, there is nothing to install.

**An urgent fix** — the same path with one small branch, at once and with nothing else in it; no
check is skipped, the fast test step (`tool/deploy_integrate.md` § 3) runs only what was touched.

**Going back**

```bash
git -C <repo> revert <commit>                           # on a branch, never a rewritten tag
cct deploy_.deploy_integrate <repo> <branch> --land     # then steps c–f as above
```

## 3. The release steps

| # | Step | What stops it |
|---|---|---|
| 1 | **Land** — `deploy_integrate … --land` (`tool/deploy_integrate.md`): checks, tests, merge, version, local tag | a red check, a conflict |
| 2 | **Push** the default branch and the tag | anything the precheck `commits` or `private` finds (`tool/deploy_precheck.md` § 6–7) |
| 3 | **Update the release list**: the new version next to the ones it was checked with | a range that excludes a listed version |
| 4 | **Build** a new environment from the list, beside the active one | a failed install |
| 5 | **Check before the switch**, in the new environment: versions equal the list, `pip check`, every entry module imports, hooks answer, a service starts on a spare port | any mismatch |
| 6 | **Switch** `current` (`rule/deploy_env.md` § 2), update the plugin copies (its § 2.1), restart the services that run from it | a copy that does not update, a service that does not come up |
| 7 | **Check after the switch**, on the live machine: services active, pages answer and show the released version, hooks answer | anything red — back to the previous environment (§ 11) |

The release command is `deploy_ship` — not built yet; the update command (§ 8) is the same tool
without steps 1 and 2.

The order carries the safety: until step 6 the machine has not changed, so a failure there costs
nothing and needs no rollback.

* **Release when a change is ready.** While the project is in development there is no schedule and
  no batching rule: several changes ready at the same moment go together, nothing waits for more.
* **Repositories land in parallel, releases do not.** There is one runtime environment, so there
  is one release at a time, held by a file lock on the data directory, not on a repository.
* **An interrupted release is run again.** Before step 6 the half-built environment is dropped
  and built anew. After it the command sees `current` on a list that is not `live` yet and
  continues with the restart and the check. What is done is read from git, the list and the
  link, never from a remembered step number.
* **"Landed" is not "released".** A landing changes a branch. Work is reported as visible only
  after step 7.

**How the command knows the services.** The core names no extension. A package that has services
declares for each one: the unit, the command that starts it on a spare port, the check that says
it is healthy and how long to wait for it, and whether the command may restart it. The release
reads these declarations; a service nobody declared is neither restarted nor checked.

## 4. Versions: where they are written and which record wins

| Record | What it says | Who changes it |
|---|---|---|
| `pyproject.toml` | the version of this repository and the **range** of dependencies it works with | the version — the landing (`bump`, `tool/deploy_integrate.md` § 1); ranges — by hand |
| `uv.lock` | the exact set resolved from the ranges | `python -m clacoto.deploy_.deploy_lock` |
| `requirements-pinned.txt` | the same set exported for installers | the same command, never by hand |
| `.claude-plugin/plugin.json`, `marketplace.json` | the version Claude Code sees | the landing, together with `pyproject.toml` |
| **the release list** | the versions of all packages that were checked together | the release command |

1. **The release list wins.** The runtime environment is built from it and from nothing else.
   The per-repository lock answers for one repository: seven correct locks can still disagree
   with each other, and the installer that runs last decides.
2. **A floor is the lowest version that really works.** `clacoto>=0.1.0` in a package that needs
   a name added in 0.1.100 installs without a complaint and fails at import.
3. **Installers read the export, not the ranges.** Otherwise every rebuild brings whatever was
   published that day.
4. **A git dependency is pinned to a full commit.** pip treats a package of the same version as
   already installed, so a changed commit under an unchanged version is reinstalled explicitly.
5. **A moved dependency moves in every repository that names it**, in one release.

### 4.1 The release list

One list per machine, because two machines may have different extensions installed. It is stored
beside the environments, `releases/<stamp>.json` in the data directory, and a copy lies inside
the environment built from it. It is never committed to this public repository: it can name
private packages.

| Field | Meaning |
|---|---|
| `stamp`, `created` | which environment, when |
| `packages[]`: `name`, `version`, `source`, `commit` | one row per ecosystem package; the commit is full |
| `locked` | the third-party packages with exact versions, resolved **once for all** ecosystem packages together |
| `result` | `built`, `checked`, `live`, `rolled back` or `failed`, with the reason |

These files are also the journal of releases: failed and rolled-back ones stay in it.

### 4.2 Which number moves

| Part | When | Who |
|---|---|---|
| PATCH | every landing that brought commits | the landing, by itself |
| none | only documentation changed: landed with `--no-bump`, pushed, no release follows | whoever lands |
| MINOR | a new feature an extension or a user can rely on | by hand, in the branch, landed with `--no-bump` |
| MAJOR | something public is removed or changes its meaning | by hand, only with the owner's approval |

The tag `vX.Y.Z` is made by the landing and pushed with the branch. The API level is a separate
number with its own rule (`guide/ecosystem.md` § 4).

### 4.3 What holds it

Precheck holds the lock and the export together (`lock`, `reference/deploy_checks.md`), and the
frozen public names with the API level (`api`; the contract is `guide/ecosystem.md` § 4).

## 5. Several repositories in one release

They land from the dependency upwards, so that each one is tested against what it will run with:

`clacoto-tools` + core (one repository) → extensions that only use the core, and separate
libraries, in parallel → extensions that use those (a dashboard after its UI kit).

1. Land and push the lower repository first; the upper one can pin only a pushed commit.
2. In the upper repository move the pin to the full commit, run `deploy_lock`, and commit the
   declaration, `uv.lock` and `requirements-pinned.txt` together.
3. Raise the floor when the upper repository uses something new from the lower one.
4. Release once, after the last landing. Between the landings the machine stays as it was.

Two landings of **one** repository never run together: they share the integration worktree, and the
guard "the default branch did not move" (`tool/deploy_integrate.md` § 5) refuses the second.
Different repositories may land at the same time.

## 6. After the switch: what is already running

| What | What it does |
|---|---|
| hooks, `cct` | the next call uses the new environment |
| services | restarted by the release command (step 6) |
| an open session | keeps the hooks list and skills of the old plugin copy until `/reload-plugins` or a new session; the hooks say so once |
| a running board command or agent card | finishes on the old environment, which is why that stays on disk (`rule/deploy_env.md` § 2) |
| a service the command may not restart (§ 1) | the report names it as still old; the release is not complete until it is restarted |

## 7. The first installation

1. Requirements: Claude Code, `uv`, Python of the version named in `pyproject.toml`.
2. Install the core plugin, then the extensions (`guide/plugin.md`). This downloads read-only copies
   and builds nothing.
3. The first session starts one detached background builder and prints one line with the update
   command. Until an environment works the hooks let everything through, and `cct` answers with it.
4. The update command makes the first release list, builds, checks and switches (steps 3–7).
5. Check with § 13.

## 8. An ordinary update

A machine that only uses Clacoto has no steps 1–2: `claude plugin update` brings the new copies,
the update command runs steps 3–7 from their pinned lists. Until it is run the old environment
keeps working, stamped old, and its sessions build nothing — they print the command once (§ 7).
The release command does the same after a landing; there is one implementation.

## 9. Adding and removing a package

* **Add:** the package declares its dependency on the core and its entry points
  (`guide/ecosystem.md` § 3), then enters the release list like any new version. A package outside the
  list is not installed.
* **Remove:** first the packages that need it, then the package. The next release is built
  without it, so nothing has to be uninstalled from a live environment. Its services, units and
  status line pieces are removed by its own uninstall command; the core does not know them.
* **Disk:** old environments are cleaned by the release command (`rule/deploy_env.md` § 2), check
  logs and old plugin copies by `gc` (`tool/deploy_integrate.md` § 7).

## 10. Pieces outside the environment

A plugin update replaces the read-only plugin cache and leaves the status line script, the
service unit and the bridge hook files behind. Two base functions (API level 2) bring them along:

* `clacoto_machine_stamp(plugin_root)` — the installed version plus the commit of the cache, so
  a reinstall under the same version is still seen as new;
* `clacoto_machine_refresh(plugin_root, stamp_path, refresh=…, command=…, name=…)` — compares
  the stamp with the stored one and, when they differ, writes the new stamp first and runs the
  extension's own `refresh` (or starts a detached `command`). It copies files outside the
  environment and never installs packages (rule 3, `rule/deploy.md` § 1). One attempt per
  version: a failure is recorded and told in one line, never raised.

The base owns this mechanism and names no extension; what to refresh is the extension's side.
Its SessionStart hook calls `clacoto_api_check(min_api_level, name)` first: a base that is too
old gives one clear line, not a crash. The `statusLine` setting itself is never touched.

## 11. Rollback

Rollback is step 6 backwards: `current` is pointed at the previous environment and the services
restart. It takes seconds because nothing is installed — the previous generation stayed beside
`current` (`rule/deploy_env.md` § 2).

* The check after the switch does it on its own when it fails. It keeps the failed environment
  and its log: they explain the reason.
* The repository does not go back with it. The fault is fixed by a new commit and a new release;
  a published version or tag is never rewritten.
* The release list returns to the previous set, otherwise the next release brings the fault back.
* **The plugin copy stays new** (`rule/deploy_env.md` § 2.1): its launcher works with the
  previous environment.
* **Data does not roll back.** Settings, statistics and search memory are shared by both versions.
  A release may add fields, and the previous version must be able to ignore them. A change it
  cannot read goes in two releases: first the version that reads both forms, then the one that
  writes the new form. Caches carry a version and are simply rebuilt.
* **By hand, when the command itself is broken:** see which environments exist, point the link at
  the previous one, restart the services, then run the checks of § 13.

```bash
D=~/.claude/plugins/data/<plugin>-<marketplace>
ls -lt "$D/venvs"                                            # the previous <stamp>
ln -s <stamp> "$D/venvs/next" && mv -T "$D/venvs/next" "$D/venvs/current"
systemctl --user restart <unit>
```

Then run the checks of § 13; the way back costs seconds and installs nothing.

## 12. Release checklist

- [ ] reviewed by somebody other than the author
- [ ] repositories landed from the dependency upwards, pins moved together with the locks
- [ ] landed with green checks, `ahead` lists only the expected commits
- [ ] pushed with the tag; for a public repository the private-words check ran
- [ ] the release list names the new version, all ranges accept it
- [ ] the new environment is built beside the active one and equals the list
- [ ] the previous version can read what the new one writes, or the change is split in two releases
- [ ] entry modules import, hooks answer, the service starts on a spare port
- [ ] switched, plugin copies updated, services restarted
- [ ] the live page shows the released version and the change itself was seen
- [ ] the previous environment is still there
- [ ] services left on the old version are named in the report

## 13. Check commands

They describe the versioned layout; a not-yet-migrated machine answers through the legacy wrapper.
`V` is the stable address; `D=~/.claude/plugins/data/<plugin>-<marketplace>`.

```bash
V="$D/venvs/current/bin/python"
"$V" -c "import sys, clacoto_tools; print(sys.prefix, clacoto_tools.__file__)"  # which environment
uv pip check --python "$V"                                   # broken or missing dependencies
uv pip freeze --python "$V"                                  # what is really installed
cat "$D/venvs/current/.clacoto-plugin-stamp"                 # the stamp of the active generation
python -m clacoto.deploy_.deploy_precheck . --only lock      # the lock and the export agree
systemctl --user cat <unit> | grep ExecStart                 # which environment a service uses
```

## 14. When a step fails

1. **The version is new, the behaviour is old** — the package was installed with `--no-deps` and
   its dependencies stayed. Compare the environment with the pinned list, not one version number.
2. **"Pushed", and the page has not changed** — the release stopped after step 2, or the service
   was not restarted. A process keeps the code it started with.
3. **Every hook hangs** — used to be: an installer was killed and its pid lock file stayed. A dead
   lock no longer blocks or delays anybody and is cleared by the next build (`rule/deploy_env.md` § 2).
4. **The environment is rebuilt again and again** — copies of the plugin take turns; only the installed
   copy may write, and same-version copies never trigger a build from a session.
5. **The same package twice in `pip list`** — pip and uv took turns in one environment and left
   two metadata folders. One installer per environment; rebuild instead of repairing.
6. **Works in the checkout, `ModuleNotFoundError` once installed** — a module lies outside the
   package that is built. The check before the switch imports from the installed copy.
7. **Tests are green, the machine is broken** — the suite ran on the checkout's `.venv`. Only
   the environment that will be switched on says anything about the release.
8. **`private` or `commits` stops a private repository** — `gh` did not answer and visibility
   fell back to "public" (`tool/deploy_precheck.md` § 7). Repeat the run before hunting for words.
9. **`uv` cannot find the pinned commit** — the lower repository was landed but not pushed (§ 5).

## 15. Adjacent

* `rule/deploy.md` — the five rules and what is not built yet; `rule/deploy_env.md` — the environments
* `tool/deploy_integrate.md` — the landing loop; `tool/deploy_precheck.md` and `reference/deploy_checks.md` — the checks
* `guide/ecosystem.md` — layers and the API level; `guide/plugin.md` — installing; `rule/testing.md` — tests; `tool/deploy_sha.md` — static pages

<!-- docs_lint:synced — written by docs_lint, do not edit
page          552bbdb0
-->
