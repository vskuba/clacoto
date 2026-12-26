# Deploy Ship — the release: from a branch to a working machine

> A change is released when the machine runs it, not when it is pushed: one command lands, pushes, builds the new environment, checks it, switches, restarts the declared services, verifies the live machine and only then updates the plugin copies — and rolls back when the live check is red.

Search: how to release a change, steps to deploy the new version, first installation of the plugin, ordinary plugin update, rollback to the previous version, where the version number is written, release checklist, release broke something what to do

## 1. Before you start

The change lives on its own branch in its own worktree: written, tested with the affected tests, reviewed by somebody other than its author. An agent card never lands, bumps, pushes or installs. The session in charge may land its own documentation-only change without a second reader.

| Action | Who |
|---|---|
| land, push, release a PATCH or MINOR | the owner, or the one session the owner has put in charge |
| MAJOR, removing a package, rewriting published history | the owner's explicit yes each time |
| restarting a service that carries other people's running work | the owner |
| any of these from an agent card, a hook or a test | nobody |

## 2. Quick guide

`<repo>` is a path; `<branch>` is one or more branches or commits to land. The one command runs the whole release and prints one row per step; `tool/deploy_ship.md` has the profile keys, service records and exit codes, and § 3 below is the one step table.

**An ordinary release**

```bash
cct deploy_.deploy_ship <repo> <branch> --push
```

The command lands, pushes, writes the release list, builds and checks the new environment, switches `current`, restarts declared services, checks the live machine and only then updates the plugin copies. `--dry-run` prints commands without writing; `--resume` continues an interrupted run. Then run `/reload-plugins` in an open session and the checks of § 13.

Several repositories: from the dependency upwards, the pins move with the locks (§ 5).

**An urgent fix** — the same command with one small branch, at once and with nothing else in it; no check is skipped, and the fast test step (`tool/deploy_integrate.md` § 3) runs only what was touched.

**Going back** — revert the commit on a branch and run the same command:

```bash
git -C <repo> revert <commit>
cct deploy_.deploy_ship <repo> <branch> --push
```

A red post-switch check rolls back by itself (§ 11).

## 3. The release steps

The release command is `deploy_ship`. One invocation owns steps 1–8 and the lint rows around them, and reports each step as a row; the update command (§ 8) is the same tool without the landing and the push.

```bash
cct deploy_.deploy_ship <repo> <branch> [<branch> ...] --push
cct deploy_.deploy_ship <repo> --resume [--push]
cct deploy_.deploy_ship <repo> --update [--dry-run]
```

| # | Step row | What happens | What stops it |
|---|---|---|---|
| 1 | `integrate` | `deploy_integrate … --land` (`tool/deploy_integrate.md`): checks, tests, merge, version, local tag | a red check, a conflict |
| 2 | `push` | fast-forward-only atomic push of the default branch and the release tag with `--push`; a remote tag naming another commit stops before anything is pushed | the identity or privacy checks, the remote, or a conflicting remote tag |
| 2a | `deploy_lint` | all repository release rules: versions, floors, pins, tags, clean tree, services, runtime paths, API level and rule holders | any repository rule stop; the release does not start |
| 2b | `pattern_lock` | `lekalo14 check --base <the commit this machine runs>`: every demand of `.lekalo14` that held at the live commit still holds. The base is the live commit, so a rule softened in a landing that was never released is still found. The first release of a repository with `.lekalo14` has nothing to compare with | a lost rule, until a person repeats the command with the printed `LEKALO14_CONSENT=<code>`; a live commit missing from the checkout; a deleted `.lekalo14` |
| 2c | `machine_lint` | machine `before` rules: no stray release lists, no masked unit of ours, no drop-in that changes `ExecStart`, registry folders present, one core data folder | any `before` machine rule stop; the release does not start |
| 3 | `release_list` | discovers the installed ecosystem packages and their git libraries, resolves one third-party `locked` map, writes the list beside the environments | a range that excludes a listed version (the error names which repository to release first when its floor is higher), or two incompatible exact demands |
| 4 | `build` | builds `venvs/<stamp>` from the list beside the active environment, with no carry-over; installs exactly the list, runs `pip check` and the isolated import probe; a finished `venvs/<stamp>` is reused only when its stored list, installed distributions, every `RECORD` hash, `pip check` and the probe agree; any difference refuses and names `cct deploy_.deploy_env --apply <stamp>` (never builds over it or moves it) | a failed install, `pip check` or probe; a finished generation that differs from the list |
| 5 | `check` | re-runs the isolated import probe before the switch, discovers the service records, starts each service with a nonzero `port` on a spare port from the new environment with `/health` and version compared, checks the launcher of each installed plugin copy answering from it (an exit code 0 with no answer is a stop, not a pass), runs every package-declared working check from the new environment and every declared data copy written by the new environment and read by the previous one (`rule/pattern_package_check.md`), checks drop-ins, and snapshots every unit the release may write, stop or remove (file text, link and its target, or absence, enabled, active) into the release list; it stops on a masked unit of ours or a drop-in that sets `ExecStart` | any red probe or service check, an unreadable unit snapshot, a masked unit, or a drop-in |
| 6 | `switch`, `restart` | writes `previous` before the link moves (never the own stamp), switches `current` atomically (`rule/deploy_env.md` § 2) under a lock on the data directory itself — `ship.lock` only carries the holder, so deleting it cannot free a second release — and re-checks the lock before the switch; a switch that moved the link but took too long rolls back like any other after-switch failure; then stops/disables/removes `replaces` units and records that disappeared, installs changed units, restarts a changed timer with `restart <name>.timer` (never starts the scheduled job), and restarts every non-scheduled service whose record says `may_restart`, whether it is running or stopped (systemd starts a stopped one), checking `MainPID` and `ExecMainStartTimestampMonotonic` before and after, and the effective `ExecStart` after the restart against the unit file | a unit/restart failure, a restart that leaves the same process, or a drop-in that changed `ExecStart` |
| 7 | `live_check` | asks `/health` only for a service with a nonzero `port` and no schedule, each until its own `ship_service_timeout` (default 30 s), compares the version, checks that the unit is active with a real main PID and that the listening socket belongs to its process tree when `/proc` and the owner list are readable and MainPID is a process from this environment (otherwise the active unit and health answer are the evidence); scheduled services are checked by timer and `ExecStart`, and a service without port and schedule by the same main PID over two reads one second apart | anything red — the command rolls back (§ 11) |
| 8 | `publish` | updates the plugin copies (its § 2.1) last, after restart and live check are green; a failed publish does not roll back — the copy is still old, the list not `live`, and `--resume` finishes only that publish | a copy that does not update |
| 8a | `machine_lint_after` | machine `after` rules: the new generation, installed versions, services on it, previous generation, copies, no backup units, copies within keep, current moved only by release and copies not newer than the list | a stop is reported by rule name in the result; the release is already live and does not roll back |

Until the switch the machine has not changed, so a failure there costs nothing; a red restart or live check rolls back before any plugin copy moves.

* **A pinned library ships alone.** A shipped library that an installed consumer still pins at another revision stops after push, tag and checks: build, switch and restart are skipped, and the green run prints one plain line naming the consumer, its pinned revision and the consumer release that brings the library live. The consumer release takes the revision it pins (since 0.1.140), so library first and consumer second switch once. An unpinned library, or a package that is not a library, releases as before.
* **Release when a change is ready.** While the project is in development there is no schedule and no batching rule: several changes ready at the same moment go together, nothing waits for more.
* **Repositories land in parallel, releases do not.** There is one runtime environment, so there is one release at a time, held by a lock on the data directory itself (`ship.lock` only carries the holder), not on a repository.
* **An interrupted release is run again.** Before the switch the half-built environment is removed and built anew, and every such run takes a fresh unit snapshot — a unit edited by hand while the release was interrupted is rolled back as edited, not as it was. After the switch the command sees `current` on a list that is not `live` yet and continues with restart, live check and publish (`--resume`); each finished step is recorded on the list, so a resume after a green live check finishes only the publish. What is done is read from git, the list and the link, never from a remembered step number.
* **"Landed" is not "released".** A landing changes a branch. Work is reported as visible only after step 8.

**How the command knows the services.** The core names no extension. A package that has services ships a `service_/service.py` module whose `SERVICES` records are read by `systemd_service_record_discover`: name, command, port, health, wait, `may_restart`, schedule, environment, `replaces` and `after_release` (`rule/pattern_service.md` § 4). The package registers entry point group `clacoto.services` with value `<package>.service_.service:SERVICES`; a `service_/service.py` without that entry point is not discovered by the release. A dry run reads `service_/service.py` from package sources directly, so it may name units the real release will not discover. The release reads those records; a package whose records cannot be read stops the release, and a service nobody declared is neither restarted nor checked. A wrong health name or version is not final before the deadline: the release keeps asking and reports the last answer when time is over. The version in `/health` is the version the process started with; metadata read later may already name the new version from an old process. `wait_s` is only systemd's `RestartSec`, never the health deadline. A `may_restart=False` service that still answers from the old version is reported as `still old`, not red, provided the answer names the old or the new version. `after_release` is printed as `next:` after a live release and is never run by the release.

**How the command knows package checks and data.** Each package declares working checks in `check_/checks.py` and its data in `data_/data.py`, registered with the one entry-point spelling per group (`rule/pattern_package_check.md`). The release check reads both from the new environment, runs the checks in parallel in temporary homes, and proves each declared data copy by writing it with the new environment and reading the same copy with `venvs/current` before the switch. A failed answer, a timeout, an unreadable record or a red old read names the package and check and stops; an old-read failure says the change must go in two releases. Where the previous version has no declaration, the new read command is used if installed, else the row says `no baseline yet` once by package and data name. Copied values stay in the temporary folder and never enter a log, message or release list.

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
| `stamp`, `created` | which environment, when it was created |
| `packages[]`: `name`, `version`, `source`, `commit`, `plugin_copy`; optional `subdirectory` | one row per ecosystem package; `commit` is full; `plugin_copy` says whether a Claude plugin copy is expected (false for a git library or a subdirectory member); `subdirectory` names the tools member in a monorepo |
| `locked` | object `name -> exact version` for third-party packages, resolved once for all ecosystem packages together |
| `result` | `planned`, `built`, `checked`, `live`, `failed` or `rolled_back` |
| `reason` | why the last transition happened; empty on success |
| `journal[]`: `at`, `result`, `reason` | every transition of the list, oldest first |
| `previous` | previous stamp, written before the link moves (never the own stamp), so a switch that returns late still has the way back recorded |
| `services` | `records`, `previous_records` and the unit `snapshot` (`kind` file/link/absent, `text` or `target`, `enabled`, `active`); rollback and resume read this stored snapshot and never ask the old environment for records |

These files are also the journal of releases: failed and rolled-back ones stay in it.

### 4.2 Which number moves

| Part | When | Who |
|---|---|---|
| PATCH | every landing that brought commits | the landing, by itself |
| none | only documentation changed: land with `cct deploy_.deploy_integrate <repo> <branch> --land --no-bump`, then push the default branch by hand; `deploy_ship` has no `--no-bump` and always releases | whoever lands |
| MINOR | a new feature an extension or a user can rely on | by hand, in the branch, landed with `--no-bump` |
| MAJOR | something public is removed or changes its meaning | by hand, only with the owner's approval |

The tag `vX.Y.Z` (or `clacoto-vX.Y.Z` / `clacoto-tools-vX.Y.Z` in the monorepo) is made by the landing locally, and `deploy_ship --push` sends the branch and the release tag in one atomic push; a remote tag at another commit stops before anything is pushed. The API level is a separate number with its own rule (`rule/ecosystem.md` § 4).

### 4.3 What holds it

Precheck holds the lock and the export together (`lock`, `reference/deploy_checks.md`), and the
frozen public names with the API level (`api`; the contract is `rule/ecosystem.md` § 4).

## 5. Several repositories in one release

They land from the dependency upwards, so that each one is tested against what it will run with:

`clacoto-tools` + core (one repository) → extensions that only use the core, and separate
libraries, in parallel → extensions that use those (a dashboard after its UI kit).

1. Land and push the lower repository first; the upper one can pin only a pushed commit.
2. In the upper repository move the pin to the full commit, run `deploy_lock`, and commit the
   declaration, `uv.lock` and `requirements-pinned.txt` together.
3. Raise the floor when the upper repository uses something new from the lower one. The tags of
   `clacoto`/`clacoto-tools` do not contain `ServiceRecord`, so a floor higher than the release
   list stops before anything is built and names which repository must be released first.
4. Release once, after the last landing. Between the landings the machine stays as it was.
5. `after_release` steps declared by packages are printed by the release as `next:`; a person runs
   them (for example a session installer), the release never runs them itself.

Two landings of **one** repository never run together: they share the integration worktree, and the
guard "the default branch did not move" (`tool/deploy_integrate.md` § 5) refuses the second.
Different repositories may land at the same time.

## 6. After the switch: what is already running

| What | What it does |
|---|---|
| hooks, `cct` | the next call uses the new environment; a hook in a project with its own `.venv` may still use that project's interpreter (`rule/deploy_env.md` § 3) |
| services | restarted by the release command (step 6) |
| an open session | keeps the hooks list and skills of the old plugin copy until `/reload-plugins` or a new session; the hooks say so once |
| a running board command or agent card | finishes on the old environment, which is why that stays on disk (`rule/deploy_env.md` § 2) |
| a service the command may not restart (§ 1) | the still-old report exists only for a service with a health port; a no-port service is checked only for activity and PID, and the release is not complete until the service is restarted |

## 7. The first installation

1. Requirements: Claude Code, `uv`, Python of the version named in `pyproject.toml`.
2. Install the core plugin, then the extensions (`guide/plugin.md`); this builds nothing.
3. The first session starts one detached builder and prints the background-build/log line (or the already-building line); until an environment works, hooks let everything through and `cct` exits 2 with the install hint.
4. Run `cct deploy_.deploy_ship <repo> --update`: it makes the first release list, builds, checks and switches (steps 3–8).
5. Check with § 13.

## 8. An ordinary update

A machine that only uses Clacoto has no steps 1–2: after `claude plugin update` (or an extension's own update command) brings the new copies, run the update path of the same tool:

```bash
cct deploy_.deploy_ship <repo> --update
```

It reads the installed plugin copies, builds the release list, builds and checks the new environment, switches `current`, restarts declared services, runs the live check and only then updates the plugin copies. `--dry-run` prints the commands without writing; it reads `service_/service.py` from the release package sources and names the units it would write, replace, remove and restart, or says that a record is unreadable. A dry run reads those sources directly, so it may name units the real release will not discover (the release uses the `clacoto.services` entry point). Until it is run the old environment keeps working, stamped old, and its sessions build nothing — they print the command once (§ 7). The release command does the same after a landing; there is one implementation.

## 9. Adding and removing a package

* **Add:** the package declares its dependency on the core and its entry points
  (`rule/ecosystem.md` § 3), then enters the release list like any new version. A package outside the
  list is not installed.
* **Remove:** first the packages that need it, then the package. The next release is built
  without it, so nothing has to be uninstalled from a live environment. Its service record
  disappears from the release list's stored records, so the next release stops, disables and
  removes the unit and reports it; `replaces` names older units that are still around under
  another name. Its status line pieces are removed by its own uninstall command.
* **Outside `venvs/`:** an environment outside `venvs/` (the legacy `venv/` wrapper) is never
  deleted by a release. `deploy_lint --machine` (`tool/deploy_lint.md` § 5) names it when a
  unit, settings or command file still points into it.
* **Disk:** old environments are moved to the trash only by a person's `deploy_env` command
  (`rule/deploy_env.md` § 2), check logs and old plugin copies by `gc`
  (`tool/deploy_integrate.md` § 7). Returning to an earlier stamp takes its checked finished
  generation rather than rebuilding it.

## 10. Pieces outside the environment

A plugin update replaces the read-only plugin cache and leaves the status line script, the
service unit and the bridge hook files behind. Two base functions (API level 2) bring them along:

* `clacoto_machine_stamp(plugin_root)` — the installed version plus the commit of the cache, so
  a reinstall under the same version is still seen as new;
* `clacoto_machine_refresh(plugin_root, stamp_path, refresh=…, command=…, name=…)` — compares
  the stamp with the stored one and, when they differ, writes the new stamp first and runs the
  extension's own `refresh` (or starts a detached `command`). It copies files outside the
  environment and never installs packages (rule 3, `rule/deploy.md` § 1). A synchronous
  refresh is attempted once per version; a failed background refresh is retried after a
  60-second cooldown while the version stays the same. A failure is recorded and told in one
  line, never raised.

The base owns this mechanism and names no extension; what to refresh is the extension's side.
Its SessionStart hook calls `clacoto_api_check(min_api_level, name)` first: a base that is too
old gives one clear line, not a crash. The `statusLine` setting itself is never touched.

## 11. Rollback

Rollback is steps 6–7 backwards and the release command performs it: `current` is pointed at the previous environment and every unit in the release's stored snapshot is restored exactly — old file text or absence, enabled state, active state and `daemon-reload` — without asking the old environment for records. It takes seconds because nothing is installed — the previous generation stayed beside `current` (`rule/deploy_env.md` § 2).

* The check after the switch does it on its own when it fails: `current` returns to the previous
  generation, the snapshotted units are restored exactly (file text, link and its target, or
  absence), and the failed environment and log stay.
* A release resumed after a crash between stopping an old unit and starting the new one uses the
  stored snapshot and records and never retakes the snapshot over the half-changed units. Only a
  run that has not switched yet retakes the snapshot.
* The repository does not go back with it. The fault is fixed by a new commit and a new release;
  a published version or tag is never rewritten.
* The release list returns to the previous set, otherwise the next release brings the fault back.
* **The plugin copy stays old** (`rule/deploy_env.md` § 2.1): publish goes last, so a rollback happens before any copy moves, and the copy that runs on the previous environment is the one it was already on.
* **Data does not roll back.** Settings, statistics and search memory are shared by both versions.
  A release may add fields, and the previous version must be able to ignore them. A change it
  cannot read goes in two releases: first the version that reads both forms, then the one that
  writes the new form. Caches carry a version and are simply rebuilt.
* **The release checks the data contract before the switch.** Each declared data record is
  copied into a temporary home, written there by the new environment and read there by the
  previous one; the real store is only read. A failure says the change must go in two
  releases, and `no baseline yet` names a package and data record whose previous version has
  neither a declaration nor the new read command.
* **If the command itself is broken:** repair it; the owner may use `rule/deploy_env.md` § 2, then run § 13. Never hand-edit a release list.

## 12. Release checklist

| id | rule | holder |
|---|---|---|
| checklist-review | reviewed by somebody other than the author | by hand: no check knows who reviewed the change |
| checklist-dependency-order | repositories landed from the dependency upwards, pins moved together with the locks | by hand: no automated check sees the order across repositories |
| checklist-green-ahead | landed with green checks, ahead lists only the expected commits | by hand: integrate runs the green checks; the reviewer reads the ahead list |
| checklist-push-tag | pushed with the tag in one atomic push; for a public repository the private-words check ran | deploy_ship:push |
| checklist-release-list | the release list names the new version, all ranges accept it | deploy_ship:release_list |
| checklist-new-env | the new environment is built beside the active one and equals the list | deploy_ship:build |
| checklist-old-data | the previous version can read what the new one writes, or the change is split in two releases; each declared data record is proved before the switch | deploy_ship:check |
| checklist-imports-hooks-service | entry modules import, hooks answer, the service starts on a spare port | by hand: gap § 4 is open — the release check has no hook answer check; imports and the service spare port are checked by deploy_ship:check |
| checklist-switch-restart-live-publish | switched, services restarted, live check green, then plugin copies updated | deploy_ship:publish |
| checklist-live-page | the live page shows the released version and the change itself was seen | by hand: a person has to look at the live page |
| checklist-previous-exists | the previous environment is still there | deploy_lint:previous_generation_complete |
| checklist-old-services | services left on the old version are named in the report | deploy_ship:restart |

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
2. **"Pushed", and the page has not changed** — the release stopped after step 2, or the service was not restarted; a process keeps its old code.
3. **Tests are green, the machine is broken** — the suite ran on the checkout's `.venv`. Only
   the environment that will be switched on says anything about the release.
4. **`private` or `commits` stops a private repository** — `gh` did not answer and visibility
   fell back to "public" (`tool/deploy_precheck.md` § 8). Repeat the run before hunting for words.
5. **`uv` cannot find the pinned commit** — the lower repository was landed but not pushed (§ 5).

## 15. Adjacent

* `rule/deploy.md` — the five rules and what is not built yet; `rule/deploy_env.md` — the environments
* `tool/deploy_integrate.md` — the landing loop; `tool/deploy_precheck.md` and `reference/deploy_checks.md` — the checks
* `rule/ecosystem.md` — layers and the API level; `guide/plugin.md` — installing; `rule/testing.md` — tests; `tool/deploy_sha.md` — static pages

<!-- docs_lint:synced — written by docs_lint, do not edit
page          76b0a16f
-->
