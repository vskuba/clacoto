# Deploy Integrate — landing, checks, versions and release in one document

> Everything that works on a machine — hooks, `cct`, the board, services, the dashboard — runs
> from **one runtime environment**, and only the release command changes it: the new version is
> built beside the old one, checked, switched in one step, and can be switched back. This is the
> only document about environments, versions, landing and release; every other file links here.
> Where the code does not follow a rule yet, § 9 says so.

| Question | Section |
|---|---|
| The commands, without the reasons | Quick guide |
| **Part 1 — the rules and the release** | |
| What runs from where, who may change it | § 1–4 |
| Where a version is written, which record wins | § 5 |
| How a change gets from a branch to the machine, how to go back | § 6–7 |
| Who may release, in which order the repositories go | § 6.1–6.2 |
| First installation, an ordinary update, adding or removing a package | § 6.4–6.6 |
| Where to develop and test | § 8 |
| What is not built yet | § 9 |
| Something is broken | § 10 |
| Release checklist, check commands | § 11–12 |
| **Part 2 — reference** | |
| The landing loop: steps, options, the profile | § 13 |
| Precheck: what holds a deploy | § 14 |
| Neighbouring documents | § 15 |

The document lives in the core because the core does the work: it lands every repository of the
ecosystem and holds the dependency rules. An extension's own docs carry a link and only what is
special about that extension. Facts about one particular machine (its services, paths, private
packages) do not belong here: this repository is public.

## Quick guide

What works today; the target is one command, `deploy_ship` (§ 9). `<repo>` is a path, `<plugin>` and
`<marketplace>` are the names from `claude plugin list`.

**An ordinary release** (the letters are this guide's own; the full numbered steps are in § 6)

```bash
cct deploy_.deploy_integrate <repo> <branch>            # a. checks and tests, changes nothing
cct deploy_.deploy_integrate <repo> <branch> --land     # b. land: merge, version, local tag
git -C <repo> push origin <default branch> <tag>        # c. push the branch and the tag of step b
claude plugin marketplace update <marketplace>          # d. bring the new plugin copy
claude plugin update <plugin>@<marketplace>
<extension> update                                      # e. when a package has its own update command
systemctl --user restart <unit>                         #    only units that run the released code
```

The last step, f: `/reload-plugins` in an open session, then the checks of § 12 and a look at the
live page. Until it is green the change is landed, not released.

Several repositories: from the dependency upwards, the pins move with the locks (§ 6.2).
Only documentation: steps a–c with `--no-bump`, there is nothing to install.

**An urgent fix** — the same path with one small branch, at once and with nothing else in it. No
check is skipped: the fast test step (§ 13.3) already runs only what the change touches.

**Going back**

```bash
git -C <repo> revert <commit>                           # on a branch, never a rewritten tag
cct deploy_.deploy_integrate <repo> <branch> --land     # then steps c–f as above
```

Switching back to the previous environment in seconds comes with versioned environments (§ 7, § 9).

**Who** — the owner or the one session in charge; never an agent card, a hook or a test (§ 6.1).

# Part 1. The rules and the release

## 1. One runtime environment

The five rules; the sections below explain them.

1. **One runtime environment per machine.** It holds the core, every extension, the dashboard and
   the services, with one version of each package.
2. **Every release is installed into a new directory.** After its check passes, the `current`
   pointer switches to it; the previous one stays for the rollback (§ 3, § 7).
3. **Only the release or update command changes it.** Hooks, services and agent cards only use
   it (§ 2).
4. **Hooks and services run from it and from nothing else.** They never look into a project's
   `.venv` (§ 4).
5. **Development is separate.** Cards and tests work in their own environments and never touch
   the runtime one (§ 8).

```
 branch ──► land ──► release command ──► venvs/<stamp>  (new, checked)
 (own .venv)  § 13         § 6                 │ switch
                                              ▼
                                        venvs/current
                    ┌────────────┬─────────────┼──────────────┬─────────────┐
                  hooks     cct (outside  board, status     services     dashboard
                             a project)
```

| Environment | What for | Who writes to it |
|---|---|---|
| **runtime** — the plugin data directory, `~/.claude/plugins/data/clacoto*/` | everything that runs on the machine: the core, all extensions, services | the release command (§ 6) and the update command (§ 6.5), nobody else |
| **project** — `<project>/.venv` | the tools and tests of that project, at the versions it pins | the project's owner |
| **development** — `.venv` of a checkout or of its worktree | writing and testing one repository | whoever works there |
| **landing** — created by `deploy_integrate` (§ 13.2) | the test step of one landing | `deploy_integrate` |

Why one and not one per extension: the extensions import each other and the core. Two shared
environments mean two sets of versions on one machine, and a release that reached only one of
them looks finished while half of the machine still runs the old code.

The price is plain: a bad release reaches everything at once. That is why the check before the
switch, the restart of services and the way back (§ 6–7) are part of the release and not advice.

## 2. Who never writes to the runtime environment

* **A worktree or a checkout.** Unlanded code must not install, sync, convert or repair it, not
  even when its hooks are started with the real home directory. The rule is enforced, not hoped
  for: only the installed copy named in the plugin registry, or a session that exported
  `CLAUDE_PLUGIN_DATA`, may write the data directory; any other root opens it read-only and
  answers with at most one line.
* **A hook, a service or an agent card.** They use the environment; when it is missing or stale
  they say so and name the command.
* **Tests.** They get a temporary home (`rule/testing.md`).
* **A hand-typed `pip install`.** It changes one package and none of its pins, and no record
  remembers it.
* **A project.** Its `.venv` is its own; the runtime does not look into it and does not serve it.

❌ `pip install --no-deps --reinstall <package>` into the running environment: the package is
new, its dependencies are old, and the version number looks right.
✅ the release command: a whole environment from the pinned list, then the switch.

## 3. Layout and switch

| Path in the data directory | Role |
|---|---|
| `venvs/<stamp>/` | one complete environment per release; never changed after its check passed |
| `venvs/current` | the link to the active one; replaced atomically |
| `venv/bin/python` | the stable address for hooks, units and scripts; leads to `current` |
| `releases/<stamp>.json` | the release list of that environment and its result (§ 5.1) |
| `venv-install.log` | the output of the last build |

* **Stamp** — the core version plus a digest of the release list (§ 5.1), so a change in any
  package gives a new stamp even when the core version stays the same.
* **One build at a time**, under an operating-system file lock: it disappears together with the
  process that held it. The older plugin versions left a lock file with a process number inside;
  a dead one never blocks or delays anybody and is cleared by the next build, a live one gets a
  bounded moment, after which the current environment simply keeps serving.
* **A hook neither builds nor waits, ever.** It runs on the environment in front of it; a build
  belongs to the release or update command. A working environment whose stamp is behind is used
  at once — no wait, no probe, no background build — and one line, said once per version, names
  the command that updates it (§ 6.5). Measured: a stale stamp answers in about a tenth of a
  second, the same as a current one.
* **The one background build left is the first installation**: a machine with no working
  environment starts one detached builder from the session start, and concurrent starts collapse
  to it. The builder writes `venv-install.log`. **After a build fails** the old environment stays
  current and stamped old, one line names the exact repair command and the log; a machine whose
  very first build failed tries again on the next session start, still in the background.
* **A build becomes `current` only after its check passed.** A failed build changes nothing
  except the log and one line with the command that repairs it.
* **A build carries over what another plugin installed.** After install and before the switch,
  distributions present in the previous or legacy venv, absent from the new build and not pinned,
  are copied with their console scripts and corrected shebangs; the newest dist-info wins when one
  package has two, every carry-over and every failure is logged. **A failed carry-over blocks the
  switch**: the old environment, which the user's services run, stays active, and one line says
  what to do. When the switch happens, every carried distribution is imported in the new
  environment first — only then does `current` move. The first migration reads the legacy
  `<data>/venv`.
* **A checkout of the same version but another commit never installs and never rewrites the
  stamp.** Two copies of one plugin version take turns on the machine; rebuilding for each would
  thrash, so the environment that works keeps working and the hook stays silent. The release or
  update command is what settles the digest: run explicitly, the same version with a changed
  release list does build and switch, and the previous generation stays for the way back.
* **An older plugin copy never replaces a newer environment.** Sessions opened before an update
  keep the old copy in memory; they say once that plugins should be reloaded.
* **The active and the previous environment are never cleaned**, whatever their age: the previous
  one is the way back (§ 7). Any generation a live process uses stays (checked through `/proc`:
  executable, command line and `VIRTUAL_ENV`); a finished generation is removed only when unused
  and older than a day, and abandoned half-built directories only under the build lock. More than
  four remaining generations append one warning line to the log.

### 3.1 The plugin copy is not the environment

Claude Code keeps its own read-only copy of every plugin (`~/.claude/plugins/cache/…`) and
changes it by `claude plugin update`. Switching `current` does not touch that copy, and the copy
cannot be switched back by the release command. So the two have separate duties:

| Part | Holds |
|---|---|
| the plugin copy | what Claude Code reads itself: the manifest, the hooks list, the launcher, skills and commands |
| the runtime environment | all Python code the launcher starts, the core included |

* The copy is updated in step 6 of the release, right after the switch (§ 6).
* **A launcher works with the environment before it and after it.** For a moment at every
  release, and for as long as a rollback lasts, a new copy runs on the previous environment. Step 5
  checks the new launcher against both.

## 4. Which interpreter runs what

Hooks, services, the board and the status line run on `venv/bin/python` of the runtime
environment, also when the session is open inside a project with its own `.venv`. The user's
own answer (`python` in the plugin settings, `CLAUDE_PLUGIN_OPTION_PYTHON`) outranks it. That is
the one deliberate exception to rule 4, for repairs: the release does not manage such an
interpreter, so the check after the switch names it when it leads anywhere else. Bare
`python3` is the last resort while there is no environment yet, and only for the launcher, which
needs the standard library alone.

* **The stable address is a wrapper, and its own old name is the escape from it.** `python`,
  `python3` and `python3.X` in `venv/bin` dispatch to whichever generation is `current`; what
  each one used to be — the real interpreter, whatever link layout it was (`python` → `python3`,
  `python3` → `python`, `python3.X` → `python3`, absolute links) — moves aside under
  `python-legacy` / `python3-legacy` and stays a real interpreter there, never a wrapper. During
  a build, the builder itself sets one environment marker; inside it the names route to the
  legacy interpreter instead of to the half-built `current`, so a wrapper can never call itself
  in a circle.

`cct` inside a project runs the project's tools, so there the project's `.venv` is right. Every
candidate is probed with `import clacoto_tools` before use; none passes — exit code 2 and one
install line instead of a traceback. The search order is in the header of `bin/cct`.

## 5. Versions: where they are written and which record wins

| Record | What it says | Who changes it |
|---|---|---|
| `pyproject.toml` | the version of this repository and the **range** of dependencies it works with | the version — the landing (`bump`, § 13.1); ranges — by hand |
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

### 5.1 The release list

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

### 5.2 Which number moves

| Part | When | Who |
|---|---|---|
| PATCH | every landing that brought commits | the landing, by itself |
| none | only documentation changed: landed with `--no-bump`, pushed, no release follows | whoever lands |
| MINOR | a new feature an extension or a user can rely on | by hand, in the branch, landed with `--no-bump` |
| MAJOR | something public is removed or changes its meaning | by hand, only with the owner's approval |

The tag `vX.Y.Z` is made by the landing and pushed with the branch. The API level is a separate
number with its own rule (`guide/ecosystem.md` § 4).

### 5.3 What holds it

Precheck holds the lock and the export together (`lock`, § 14.2), and the frozen public names
with the API level (`api`; the contract is `guide/ecosystem.md` § 4).

## 6. The release: from a branch to a working machine

| # | Step | What stops it |
|---|---|---|
| 1 | **Land** — `deploy_integrate … --land` (§ 13): checks, tests, merge, version, local tag | a red check, a conflict |
| 2 | **Push** the default branch and the tag | anything `commits` or `private` finds (§ 14) |
| 3 | **Update the release list**: the new version next to the ones it was checked with | a range that excludes a listed version |
| 4 | **Build** a new environment from the list, beside the active one | a failed install |
| 5 | **Check before the switch**, in the new environment: versions equal the list, `pip check`, every entry module imports, hooks answer, a service starts on a spare port | any mismatch |
| 6 | **Switch** `current`, update the plugin copies (§ 3.1), restart the services that run from it | a copy that does not update, a service that does not come up |
| 7 | **Check after the switch**, on the live machine: services active, pages answer and show the released version, hooks answer | anything red — back to the previous environment (§ 7) |

Before step 1 the change lives on its own branch in its own worktree: written, tested with the
affected tests, reviewed by somebody other than its author. An agent card never lands, bumps,
pushes or installs. The session in charge (§ 6.1) may land its own change without a second
reader only when it touches nothing but documentation.

The release command is `deploy_ship`; the update command (§ 6.5) is the same tool without steps
1 and 2.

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

### 6.1 Who may release

| Action | Who |
|---|---|
| land, push, release a PATCH or MINOR | the owner, or the one session the owner has put in charge |
| MAJOR, removing a package, rewriting published history | the owner's explicit yes each time |
| restarting a service that carries other people's running work | the owner |
| any of these from an agent card, a hook or a test | nobody |

### 6.2 Several repositories in one release

They land from the dependency upwards, so that each one is tested against what it will run with:

`clacoto-tools` + core (one repository) → extensions that only use the core, and separate
libraries, in parallel → extensions that use those (a dashboard after its UI kit).

1. Land and push the lower repository first; the upper one can pin only a pushed commit.
2. In the upper repository move the pin to the full commit, run `deploy_lock`, and commit the
   declaration, `uv.lock` and `requirements-pinned.txt` together.
3. Raise the floor when the upper repository uses something new from the lower one.
4. Release once, after the last landing. Between the landings the machine stays as it was.

Two landings of **one** repository never run together: they share the integration worktree, and
the guard "the default branch did not move" (§ 13.5) refuses the second. Different repositories
may land at the same time.

### 6.3 After the switch: what is already running

| What | What it does |
|---|---|
| hooks, `cct` | the next call uses the new environment |
| services | restarted by the release command (step 6) |
| an open session | keeps the hooks list and skills of the old plugin copy until `/reload-plugins` or a new session; the hooks say so once |
| a running board command or agent card | finishes on the old environment, which is why that stays on disk (§ 3) |
| a service the command may not restart (§ 6.1) | the report names it as still old; the release is not complete until it is restarted |

### 6.4 The first installation

1. Requirements: Claude Code, `uv`, Python of the version named in `pyproject.toml`.
2. Install the core plugin, then the extensions (`guide/plugin.md`). This downloads read-only copies
   and builds nothing.
3. The first session prints one line with the update command. Until it is run the hooks let
   everything through, and `cct` answers with the same line.
4. The update command makes the first release list, builds, checks and switches (steps 3–7).
5. Check with § 12.

### 6.5 An ordinary update

A machine that only uses Clacoto has no steps 1–2: `claude plugin update` brings the new copies,
the update command runs steps 3–7 from their pinned lists. Until it is run the old environment
keeps working. The release command does the same after a landing; there is one implementation.

### 6.6 Adding and removing a package

* **Add:** the package declares its dependency on the core and its entry points
  (`guide/ecosystem.md` § 3), then enters the release list like any new version. A package outside the
  list is not installed.
* **Remove:** first the packages that need it, then the package. The next release is built
  without it, so nothing has to be uninstalled from a live environment. Its services, units and
  status line pieces are removed by its own uninstall command; the core does not know them.
* **Disk:** old environments are cleaned by the release command (§ 3), check logs and old plugin
  copies by `gc` (§ 13.7).

### 6.7 Pieces outside the environment

A plugin update replaces the read-only plugin cache and
leaves the status line script, the service unit and the bridge hook files behind. Two base
functions (API level 2) bring them along:

* `clacoto_machine_stamp(plugin_root)` — the installed version plus the commit of the cache, so
  a reinstall under the same version is still seen as new;
* `clacoto_machine_refresh(plugin_root, stamp_path, refresh=…, command=…, name=…)` — compares
  the stamp with the stored one and, when they differ, writes the new stamp first and runs the
  extension's own `refresh` (or starts a detached `command`). It copies files outside the
  environment and never installs packages (rule 3). One attempt per version: a failure
  is recorded and told in one line, never raised.

The base owns this mechanism and names no extension; what to refresh is the extension's side.
Its SessionStart hook calls `clacoto_api_check(min_api_level, name)` first: a base that is too
old gives one clear line, not a crash. The `statusLine` setting itself is never touched.

## 7. Rollback

Rollback is step 6 backwards: `current` is pointed at the previous environment and the services
restart. It takes seconds because nothing is installed.

* The check after the switch does it on its own when it fails. It keeps the failed environment
  and its log: they explain the reason.
* The repository does not go back with it. The fault is fixed by a new commit and a new release;
  a published version or tag is never rewritten.
* The release list returns to the previous set, otherwise the next release brings the fault back.
* **The plugin copy stays new** (§ 3.1): its launcher works with the previous environment.
* **Data does not roll back.** Settings, statistics and search memory are shared by both versions.
  A release may add fields, and the previous version must be able to ignore them. A change it
  cannot read goes in two releases: first the version that reads both forms, then the one that
  writes the new form. Caches carry a version and are simply rebuilt.
* **By hand, when the command itself is broken:** see which environments exist, point the link at
  the previous one, restart the services, then run the checks of § 12.

```bash
D=~/.claude/plugins/data/clacoto-clacoto
ls -lt "$D/venvs"                                            # the previous <stamp>
ln -s <stamp> "$D/venvs/next" && mv -T "$D/venvs/next" "$D/venvs/current"
systemctl --user restart <unit>
```

Then run the checks of § 12; the way back costs seconds and installs nothing.

## 8. Development and tests

* Each checkout has its own `.venv`; a worktree uses it or creates its own. Neither is ever the
  runtime environment.
* Code is run from the source tree with `PYTHONPATH=src:.`, not installed into a shared place.
* The landing tests an extension against the **current** default branch of the base, in an
  environment it builds itself (§ 13.2), so a stale checkout cannot turn the result green.
* An editable install (`pip install -e`) is allowed in these environments only.
* To see an unreleased change live, build a separate environment and start the service from it on
  a spare port.

## 9. What works today and what does not yet

Rules above are the target. This table is the honest state; a row leaves it together with the
commit that closes the gap.

| Rule | Today |
|---|---|
| one runtime environment (§ 1) | **two**: the plugin's, and a second one that the session extension keeps for its services and the dashboard |
| a worktree never writes to it (§ 2) | **works**: the write gate admits only the installed copy named in the registry, or an exported data directory |
| versioned environments and the switch (§ 3) | **works**: `venvs/<stamp>` generations, the atomic `venvs/current`, the flock; a dead old process lock never blocks |
| only the release or update command builds (§ 2–3) | **works**: hooks never build; only a machine with no working environment starts one detached builder from the session start |
| hooks run on the runtime environment (§ 4) | **partly**: `hooks/hook.sh` tries the `.venv` of the current project first |
| the release list and its journal (§ 5.1) | **missing**: every repository has its own lock, nothing compares them |
| real floors (§ 5) | **partly**: some extensions still declare `clacoto>=0.1.0` |
| the lock and the export agree (§ 5) | works — precheck `lock` |
| land, version, local tag (§ 6, step 1) | works — `deploy_integrate` |
| one command for steps 2–7 (§ 6) | **missing**: push, install and restart are separate manual steps; `deploy_ship` is in work |
| the update command (§ 6.4–6.5) | **missing**: the session after an update builds nothing and prints the command; running it is still a separate step until `deploy_ship` |
| an extension's refresh installs no packages (§ 6.7) | **not yet**: some extensions reinstall themselves into the environment at session start |
| check before the restart (§ 6, step 5) | **partly**: only the dashboard's refresh verifies versions and imports |
| all Python code comes from the environment (§ 3.1) | **not yet**: the launcher puts the plugin copy's `src/`, `hooks/` and `scripts/` first, so the core of the hooks changes with `claude plugin update`, not with the switch |
| packages declare their services (§ 6) | **missing**: restarts are typed by hand |
| the previous version can read the data (§ 7) | **not checked**: nothing tests an old version against new files |
| rollback by switching back (§ 7) | **works**: the previous generation stays, `current` is pointed back at it; the restart of services is still typed by hand |

## 10. Rakes

1. **The version is new, the behaviour is old** — the package was installed with `--no-deps` and
   its dependencies stayed. Compare the environment with the pinned list, not one version number.
2. **"Pushed", and the page has not changed** — the release stopped after step 2, or the service
   was not restarted. A process keeps the code it started with.
3. **Every hook hangs** — used to be: an installer was killed and its lock file stayed. A dead
   pid file no longer blocks or delays anybody and is cleared by the next build; a live one gets
   a bounded moment, then the current environment keeps serving (§ 3).
4. **The environment is rebuilt again and again** — copies of the plugin with different stamps
   take turns: an old session, a worktree, the installed one. Only the installed copy may write,
   and copies of the same version never trigger a build from a session (§ 3).
5. **The same package twice in `pip list`** — pip and uv took turns in one environment and left
   two metadata folders. One installer per environment; rebuild instead of repairing.
6. **Works in the checkout, `ModuleNotFoundError` once installed** — a module lies outside the
   package that is built. The check before the switch imports from the installed copy.
7. **Tests are green, the machine is broken** — the suite ran on the checkout's `.venv`. Only
   the environment that will be switched on says anything about the release.
8. **`private` or `commits` stops a private repository** — `gh` did not answer and visibility
   fell back to "public" (§ 14.7). Repeat the run before hunting for words.
9. **`uv` cannot find the pinned commit** — the lower repository was landed but not pushed
   (§ 6.2).

## 11. Release checklist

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

## 12. Check commands

They describe today's layout; the stamp file goes away with versioned environments (§ 9).

```bash
V=~/.claude/plugins/data/clacoto-clacoto/venv/bin/python
"$V" -c "import sys, clacoto_tools; print(sys.prefix, clacoto_tools.__file__)"  # which environment
uv pip check --python "$V"                                   # broken or missing dependencies
uv pip freeze --python "$V"                                  # what is really installed
cat ~/.claude/plugins/data/clacoto-clacoto/venv-requirements.sha256   # the stamp of the last sync
python -m clacoto.deploy_.deploy_precheck . --only lock      # the lock and the export agree
systemctl --user cat <unit> | grep ExecStart                 # which environment a service uses
```

# Part 2. Reference: landing and precheck

## 13. Integrate — the landing loop in one command

> `deploy_integrate` is the landing loop in one command:
> a scratch worktree, cherry-picks, the repo's checks, the commit identity, and only then
> the landing. The first failure stops the run with a clear report; the default branch is
> never touched before `--land`, and nothing is ever pushed.

    cct deploy_.deploy_integrate <repo> <commit|branch> [<commit|branch> ...] [--land] [--no-smoke] [--full|--fast] [--no-bump]
    cct deploy_.deploy_integrate <repo> <branch1> <branch2> ... [--batch|--no-batch] [--land] [--no-bump]
    cct deploy_.deploy_integrate <repo> --gc

### 13.1 The steps

| Step | What happens | On failure |
|------|--------------|------------|
| `worktree` | reuse (or create) `/tmp/<user>/<repo>-integrate` on branch `<repo>-integrate`, align it to the repo's local default branch: commits ahead whose `git patch-id` matches a requested ref stay (the picks of a failed run, recognised as `already picked`), any OTHER commit ahead (an older unrelated run) resets the branch to the default with a note naming what was dropped (§ 13.4) | a dirty worktree or a foreign directory at the stable path stops the run |
| `pick` | cherry-pick each ref; a local branch expands to its commits ahead of the default branch, oldest first; a kept pick (§ 13.4) is skipped with a note; a conflict goes through the automatic rules of § 13.6, and the row says `auto-resolved N hunk(s)`, `counters: …` or `regenerated: <files>` | anything unresolved (real code): the pick is aborted, the report shows every unresolved hunk (§ 13.6); in a batch (§ 13.8) only that branch is skipped |
| `counters` | after the picks, the drift rules of § 13.9 run over the merged tree, and the profile's optional `regen_goldens` command runs; whatever moved is committed as one `chore: shared counters resolved for the integrated set` commit | a golden command that fails stops the run with its tail saved, like any check |
| `precheck` | the profile's `precheck` command (layer default: `deploy_precheck`) | the tail is printed, the full output saved under `/tmp` |
| `lint` | the profile's `lint` command, when set | the same |
| `test` | the profile's `test` command (layer default: the suite under a systemd memory scope); a single-branch land runs **fast by default** — only the selected tests (§ 13.3); `--full` forces the suite, a batch always runs it. An extension that depends on the base runs this step against the base at its CURRENT default-branch commit through a land-owned overlay (§ 13.2). With a `matrix` in the profile it runs once per dependency version (§ 13.10) | the same |
| `smoke` | the profile's `smoke` command (layer default: `deploy_smoke`); `--no-smoke` skips | the same |
| `dependent` | only when the integrated repo is the base: the `dependent_tests` commands of the discovered extensions (plugin mode + entry points, `deploy_.deploy_dependent`), run against the integration worktree on an interpreter resolved **against the extension** — its `dependent_python` profile key (a path, an env-var name, or `{land_python}` for a land-owned venv carrying its pins), its `.venv`, or the `.venv` of the checkout behind a worktree copy, each probed to carry the extension's declared deps | the first red command stops the run like any check, with its log saved; an extension whose deps no found interpreter carries is a `skip` row with that reason, never a false failure |
| `downstream` | only with a `downstream` list in the profile: the suites of the named repositories run against the candidate build (§ 13.10); no list — a `skip` row | the first red suite stops the run, with its log saved and the repository named |
| `identity` | every new commit's author and committer e-mail matches the profile's `identity_email` (and `identity_name`, when set) | the mismatching commits are named |
| `land` | with `--land`: `git merge --ff-only` of the integration branch into the default branch of the **main** checkout; the row names every landed commit with its subject | refused when the checkout has tracked changes, is on another branch, or the default branch moved during the run |
| `bump` | after a landing that brought commits: the PATCH version bumps in every declared place (`deploy_.deploy_version` — pyproject, plugin.json, the layer's checkout constant), the generated docs regenerate, the bump is committed with the profile identity (`release: vX.Y.Z`) and tagged `vX.Y.Z` **locally**; `--no-bump` opts out, a green rerun (nothing ahead) does not bump, a repo without a declared version skips | a row says so; the landing already succeeded, the run stays green — the dirty tree refuses the next land until a human looks |
| `gc` | after a successful `--land`: drop this repo's check logs beyond the newest 5 under the log directory, and plugin cache copies nobody uses (§ 13.7); `--gc` does the same standalone plus `git worktree prune` when a registration of the integration worktree went stale | a row says so; the landing already succeeded, the run stays green |

The answer is a short table — step, result, time — and the new HEAD on success. The header
always names the commits the integration branch has **ahead of the default branch**, with
their subjects (`ahead` in the returned dict): kept picks of a failed run are no longer
picked, but they are still on the branch and still land — so what a landing brings is always
shown. The default branch is found from `origin/HEAD`, else the first of `master`/`main`.

### 13.2 The per-repo profile

`<repo>/.clacoto/dsh.json` — the same profile the DSH cards read. An extension commits it. The core
keeps its own out of git (`.gitignore`), because the repository is public and the file may name
neighbouring checkouts; a fresh clone of the core therefore lands on the defaults below.

```json
{
  "precheck": "PYTHONPATH=src:. {python} -m clacoto.deploy_.deploy_precheck .",
  "lint":     "{python} -m clacoto.code_.code_lint src",
  "test":     "systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=0 {python} -m pytest -q -p no:cacheprovider -n 8",
  "smoke":    "PYTHONPATH=src:. {python} -m clacoto.deploy_.deploy_smoke .",
  "identity_email": "owner@users.noreply.github.com",
  "identity_name": "owner",
  "regen_goldens": "PYTHONPATH=src:. {python} -m <module that rewrites the goldens>"
}
```

* A value is a shell string (runs through `bash -c`, so env assignments work) or an argv list.
* `{python}`, `{repo}`, `{worktree}` are substituted: the main checkout's interpreter
  (`project_setup_python`), the main checkout, the integration worktree. Other braces stay
  as they are — an `awk '{print $1}'` in a command survives. The check profile also knows
  `{layer_src}` (the directory holding the running `clacoto` package).
* **An extension's test step sees the base at its current master.** An extension repository
  declares its base dependency with `depends_on_base` in the profile (`false` opts out even
  when a manifest names the base), or the dependency is read from `pyproject.toml`
  (`dependencies`, optional dependencies, dependency groups) and the plugin manifest's
  `dependencies`. `base_repo` (also `base_path`/`base_checkout`/`base_root`/`base`) names
  the base checkout; without it the main checkout behind the running base layer is used.
  Before the test step the loop reads the base's CURRENT local default-branch sha, archives
  that commit into the integrate directory (`<worktree-root>/<repo>-land/<sha>/base`) and
  creates or reuses a **land-owned** overlay venv beside it — under
  `.../<sha>/<lock-hash>/venv` when the extension commits `requirements-pinned.txt` or
  `uv.lock`, else `.../<sha>/venv` — `uv venv` when available, else
  `python -m venv --without-pip`. The cache key is `(base sha, lock hash)`: changing either
  gets a fresh venv, while a rerun reuses the pair. The extension's own pinned dependencies
  are installed into the land venv from `requirements-pinned.txt` (or exported from
  `uv.lock` with `uv`); a pin newer than the fallback interpreter's installed copy wins, and
  the fallback is never modified. The venv's `.pth` puts the snapshot's `src/` and root
  first on the path, followed by the site-packages of the extension's previous interpreter
  and the running base, so the extension's own deps remain importable and no shared venv is
  ever written. For that step `{python}` and `{land_python}` resolve to the land venv,
  `{base}` to the snapshot root, and the test environment also starts with
  `PYTHONPATH=<snapshot>/src:<snapshot>`; the other checks keep the main interpreter. The
  test step detail starts `base <repo> @ <sha>` (and names the lock hash when pins are
  installed), and every `deploy.integrate` journal event carries `base_sha`, `base_branch`,
  `base_repo` and `base_lock`. A dependency with no resolvable base checkout, or a pinned
  install that cannot complete, fails the test step with reason `base_dependency` instead of
  testing an old snapshot.
* The checks run **in the integration worktree**, under the main checkout's interpreter,
  with a **sanitized environment**: `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTEST_*`
  are dropped from the inherited environment — an inherited `PYTHONPATH` pointing at
  another checkout makes the suite collect the wrong modules. A command that needs one of
  them sets it explicitly itself (a shell assignment like the defaults' `PYTHONPATH=src:.`,
  or an `env` wrapper); the drop never touches that setting. The DBus session address is
  supplied when the environment lacks it (the systemd scope needs it).
* `identity_email`, when set, is also the committer identity of the cherry-picks and of
  the `counters` commit: the author stays as it was, the committer becomes the profile's.
  The identity step then verifies both roles of every new commit.
* `regen_goldens`, when set, is the repo's golden-regeneration command (§ 13.9): the `counters`
  step runs it in the worktree after the picks and commits the goldens it rewrote. It takes
  the same tokens (`{python}`, `{repo}`, `{worktree}`, `{layer_src}`, `{regen_python}`).
* No profile — defaults for a clacoto-layer checkout (the structural signs of
  `deploy_smoke_applies`): the precheck, the suite under the memory scope, the smoke.
  A repo that is neither a layer checkout nor carries a profile stops with a clear report:
  there is nothing to verify.

### 13.3 The fast test step — only the tests the change touches (the default)

A single-branch land runs the test step **fast by default**: it runs the selection of
`clacoto.clacoto.code_.code_deps_tests` instead of the whole suite — the tests of every module
the picked commits touch, plus the tests of every transitive dependent, plus the tests of the
modules that read a changed data file. `--full` forces the suite (it contradicts `--fast`;
`--fast` is accepted as the default made explicit). The selector runs **in the integration
worktree, on the worktree's own code**, against the default branch (`--base <default>`), and the
selected paths are appended to the profile's `test` command (quoted for a shell string,
as they stand for an argv list) — the command must end with its `pytest` invocation. The
selector subprocess runs under the main checkout's interpreter; when that interpreter lacks
the layer's `clacoto_tools` (for example `CLAUDE_PLUGIN_OPTION_PYTHON` points at a bare system
Python), the selector is retried once on the interpreter running the integration.

Whatever the loop runs as the whole suite — a `--full` land, a FULL decision, a command that
cannot take paths — carries `CLACOTO_TESTS_FULL=1` in the check environment, and the sandbox
budget plan (`tests_budget`, `clacoto-tools/docs/tool/tests_sandbox.md` § 8) schedules it: a full-suite slot from
the machine's pool, a wait that names its holders, and `-n` bounded by cores over the active
runs (the plan cuts the profile's number under contention, it never widens it). A selected run
takes no slot.

The step row always says what happened:

* `fast: N selected test file(s)` — the selection ran;
* `fast: full run — <reasons>` — the selector forced the whole suite (a conftest, pytest
  config or dependencies, the isolation plugin, a hub module over the threshold);
* `fast: the profile test command cannot take paths — full suite` — no `pytest` in the
  command, nothing to append to;
* `fast: selector unavailable in the worktree — <reason>; full suite` — the worktree's code
  has no `code_deps_tests` module or it failed; `<reason>` is the selector's first error line
  (for a Python traceback, its exception line);
* `fast: no affected tests — step skipped` — the change touches no test (a docs-only pick);
* `fast: docs/assets-only change — the suite adds nothing` — the fast lane's end:
  every touched path is documentation or a non-code asset (`deploy_.deploy_batch.deploy_batch_docs_only`:
  no source, test, config or lock file moved), so the step skips without consulting the
  selector; the docs that matter are held by the precheck's `docs`/`env`/`alias` gates and,
  where declared, by the `counters` step's golden diff (§ 13.9).

A batch always runs the full suite (§ 13.8).

### 13.4 ⚠⚠ The integration branch is scratch — and a rerun recognises itself

When a run stops (a failed check, a conflict), its cherry-picks stay on the integration
branch. The next run compares every commit the branch has ahead of the default with the
requested refs **by `git patch-id`** — the same change under another sha carries the same id:

* a commit whose patch matches a requested ref is **kept**: the pick step says
  `already picked on <branch> (ahead of <default>) — skipped`, nothing is picked again,
  nothing conflicts with it;
* any OTHER commit ahead belongs to an older unrelated run: the branch is **reset** to the
  default, and the note lists every dropped commit — they still live in their source
  branches and are nothing to this run;
* when the default moved meanwhile, the kept commits are **replayed** onto its new tip
  (`rebase --onto`); a replay that conflicts is not argued with: reset, and the picks are
  simply redone in order.

A dirty integration worktree is never reset: that may be human work, the run stops and says
so. A commit already in the default branch (or already applied under another sha — a rebased
twin) is skipped with a note saying where it really is; re-running the same command after
`--land` is a green no-op.

When the default branch has **not** moved since a failed run, the kept picks simply stay
where they are. The next run picks nothing new — but the header and the land row list those
commits ahead of the default with their subjects, so what is landed is never invisible.

### 13.5 ⚠ The landing guards

`--land` writes the default branch of the **main** checkout only when all three hold:

1. the checkout has no **tracked** changes (`git status --porcelain --untracked-files=no`
   is empty). Untracked files — another session's notes, a stray `.claude/worktrees/` — do
   not block the landing: an ff-only merge does not touch them, and git itself refuses the
   merge when an untracked file would be overwritten;
2. it stands on the default branch itself;
3. the default branch did not move since the run started (the tip is recorded up front).

Any refusal leaves everything as it was. The merge is `--ff-only` — no merge commits, no
rewrites. Nothing is pushed; no ref other than the integration branch, (with `--land`)
the default branch and the local release tag is ever written.

### 13.6 The failure report

A failing check prints the tail of its output (20 lines) and saves the whole output to
`/tmp/<user>/<repo>-integrate-<step>-<timestamp>.log` — the path is in the table and in the
error text. A conflict is first tried by `git_.git_conflict` (the mechanical kinds: identical
sides, one-sided changes, additive unions — registry tails, table rows, imports); a fully
resolved pick is staged and continued with the original author and the profile committer
identity, and the checks after it are the safety net.

When the mechanical resolver cannot finish, the shared-counter rules get the conflicted files first
(`deploy_.deploy_counters`, § 13.9). What still has markers goes to `deploy_.deploy_regen`: it asks
whether EVERY conflicted hunk lies in generated content the layer can render again: a docs block of
the `docs_blocks.DOCS_BLOCKS` registry (the about page's fact blocks included), the whole generated
pages `clacoto-tools/docs/reference/env_registry.md` and `docs/reference/alias_registry.md`, or the packaged About mirror
`src/clacoto/docs_/about/clacoto.html`. If so, it takes either side of each hunk, reruns the
generators in the integration worktree on its own code (`docs_blocks --docs --only <files>`, the
page modules' `--docs`, the packaged sync), and the pick is staged and continued the same way — the
row says `regenerated: <files>`. A conflict outside generated content, a hunk outside a registered
block, or a failed generator refuses the regeneration: the pick aborts as before. Anything
unresolved names the files, their hunk counts and every unresolved hunk with its base/ours/theirs
excerpts before the abort, so the report survives the cleanup.

### 13.7 `--gc` — the loop's own temp outputs

The loop cleans after itself. A successful `--land` ends with a `gc` row: this repo's check
logs beyond the newest 5 (`DEPLOY_INTEGRATE_LOG_KEEP`) under `/tmp/<user>` are dropped —
only files named `<repo>-integrate-*.log`, never the worktree, never another repo's logs.
The same row sweeps old copies in the Claude Code plugin cache (`deploy_plugin_cache`) and
reports them as `plugin cache: …`. The scratch that crashed runs left under `<repo>-land` goes too,
and of the land-owned base directories there (§ 13.2) the newest 2 stay.

`cct deploy_.deploy_integrate <repo> --gc` does the same without integrating anything, and
additionally runs `git worktree prune` when a registration of this repo's integration
worktree went stale because its directory was removed by hand. A live worktree
is never pruned, a live file is never dropped, no ref is ever touched. The report names what
fell and which registrations were pruned.

### 13.8 Batch landing: several branches, one suite run

`deploy_integrate <repo> <branch1> <branch2> ... --land` runs the whole set as ONE batch —
the flag `--batch` forces it for a single ref, `--no-batch` keeps the flat sequence. Two or
more **local branch** refs engage the batch automatically; a commit-sha list keeps the
single-run loop, and a single branch behaves as without the flag. A batch pays for the suite
once instead of once per branch.

* **One cycle**: all branches are picked in the given order onto the scratch branch, then
  precheck, lint, the FULL suite and the smoke run ONCE over the combined tree; on green all
  branches land together with one version bump (`bump` runs after the landing, unchanged).
* **A conflicting branch is skipped, not fatal**: a pick that the automatic rules cannot
  resolve aborts, the branch goes to `skipped` with its full conflict report, and the rest
  continue. The run ends red (nothing about a real clash is silent), but the green branches
  still land.
* **A red suite bisects**: the set halves (`deploy_.deploy_batch.deploy_batch_bisect`) — a
  binary search over the prefixes finds the largest green prefix, the rest are tried one by
  one against it. The green set is rebuilt on the branch (no second suite — the rebuild
  repeats the picks and the counters pass only), lands, and bumps once; the culprit branches
  are named in the report and in `culprits`. Every extra cycle is a `bisect-run` row; the
  header line counts them (`batch: N run(s), S skipped, C culprit(s)`), `runs` carries the
  number for the journal.
* **The batch never takes the fast lane** (§ 13.3): the full suite over the combined tree is
  exactly what the batch is for, and it runs marked for the sandbox full-suite slots.

### 13.9 Shared counters: the merge rules and the drift pass

The counters several branches move at once — `CLACOTO_API_LEVEL`, `CLACOTO_API_NAMES`
(`src/clacoto/clacoto/clacoto_api.py`), `TOOL_STATS_MODEL_VERSION`
(`src/clacoto/tool_/tool_stats.py`) — are ecosystem numbers, not line content, so
`deploy_.deploy_counters` decides them by rule instead of stopping the batch (§ 13.6 applies
them mid-pick; the `counters` step applies them after it):

| situation | resolution |
|---|---|
| a pick where both sides added frozen names | names: the union (ours, then theirs' additions); level: max(both) **+ 1** — the union freezes more surface than either bump covered |
| a pick where the names did not move, both sides re-levelled | level: max(both) |
| `TOOL_STATS_MODEL_VERSION` moved on both sides | max(both) + 1 (a trailing `# N: …` history note is kept) |
| drift: names differ from the default branch, the level did not move | level: base + 1 (this is exactly the precheck `api` stop, repaired) |
| drift: names added by two or more branches | level: max(base, tree, every contributing branch) + 1 |
| drift: the tree's version below the default's | version: max(tree, base) + 1 |
| anything moved | the generated docs re-render from the merged tree: `clacoto-tools/docs/reference/env_registry.md`, `docs/reference/alias_registry.md`, the About page and its packaged copy, the api-names/env/about blocks (`deploy_.deploy_regen`) |
| the profile declares `regen_goldens` | the command runs in the worktree after the picks; the files it rewrote are committed and named in the row |

⚠ These rules own **declaration lines only**: whole-line integer constants and the named
collection entries. A conflicted counter file whose clash reaches any other line (real code),
a constant with no parseable value, a conflict beyond the named collection — all refuse, the
markers stay and the pick aborts with the original report: **real code conflicts are never
auto-resolved here**. Whatever the rules repair is committed as one
`chore: shared counters resolved for the integrated set` commit; a rerun recognises its own
counters commit on the scratch branch (§ 13.4) and does not stack a second one.

### 13.10 Dependency matrix

A repository whose dependency is released separately can make its land test the whole range it
declares instead of the one copy its interpreter happens to carry. The machinery is generic: no
distribution name lives in the code, everything comes from the repository profile and its own
`pyproject.toml`.

**Forward direction — the tested repo is the consumer.** The profile lists dependencies under
`matrix_deps` and optionally gives each one a source under `matrix_source`:

```json
{
  "test": "PYTHONPATH=src:. {python} -m pytest -q -p no:cacheprovider -n 8",
  "matrix_deps": ["<dist-name>"],
  "matrix_source": {"<dist-name>": "$DEP_SOURCE or /path/to/checkout or https://git.example/dep.git"}
}
```

For every listed dependency the land test step reads the range from the repo's
`pyproject.toml` (`<dist>>=X.Y,<X+1` — the floor is the lower bound, the upper bound bounds the
newest), then builds **two** clean land-owned venvs and runs the repo's suite in both:

* `floor` — the dependency at the declared range's FLOOR, matched to the source tag of the same
  version;
* `newest` — the highest source tag/version the declared range allows (tags outside the upper
  bound are ignored).

`matrix_source` may be a local checkout path, an environment reference (`$VAR`, `${VAR}`,
`env:VAR`, or the bare name of a set variable), or a git URL (cloned into the cache). When a
dependency has no explicit source, the variable
`CLACOTO_MATRIX_SOURCE_<NORMALIZED_DIST>` or a direct `@ git+...` requirement URL is tried. The
source is read through its git tags, so the same checkout works in local runs and public CI.
The two venvs are cached under
`<worktree-parent>/<repo>-land/matrix/deps/<base-sha>/<lock-hash>/<dist>/<version>/venv` —
the dependency version, the tested tree's base-branch sha (or base dependency sha) and its lock hash (`nolock` without a lock)
key the cache, so a rerun reuses the pair while a moved tree, lock or version gets a fresh one.
Each venv carries the chosen dependency snapshot before the tested repo and the fallback
interpreter's site-packages; the dependency's version is also visible through
`importlib.metadata`.

The suite runs with the land's fast selection by default and the full suite with `--full` (a
batch always uses the full suite). The test row's detail logs one line per dependency:

```
dep <name> floor <v> · newest <v>
```

The first red end stops the land with that end and version named (`dep <name> floor <v> failed`
or `dep <name> newest <v> failed`), its whole output saved as the step log like any check, and
the default branch left untouched.

**Reverse direction — a tools-side land checks its consumers.** The profile of the
candidate repository lists downstream checkouts and their suites:

```json
{
  "downstream": [
    {"repo": "$CORE_CHECKOUT or /path/to/core", "suite": "PYTHONPATH=src:. {python} -m pytest -q"}
  ]
}
```

`repo` resolves the same way as a matrix source path (path, env reference, or env variable
name). `suite` is a shell string or argv list; when omitted it falls back to the downstream
checkout's own `.clacoto/dsh.json` `test` command. For each entry the loop snapshots the
candidate at the integrated HEAD and runs the downstream suite in a clean land-owned venv with
the downstream checkout's code on the path (the candidate snapshot is the candidate build being
checked). The same venv cache is used:
`<worktree-parent>/<repo>-land/matrix/downstream/<candidate-sha>/<lock-hash>/<downstream>-<downstream-sha>/<candidate-version>/venv`.
The first red downstream stops the land as its own `downstream` step, naming the downstream
checkout and saving its log; no `downstream` key skips the step with a note.

**Outside land.** The same matrix is a public CI entry point:

```bash
cct deploy_.deploy_matrix <repo> [--full|--fast] [--worktree-root <base>] [--json]
```

It snapshots the repo's current HEAD, runs the same floor/newest dependency suites and every
declared downstream suite, prints the same detail lines and returns non-zero on the first red
end. It writes no git ref and pushes nothing.

## 14. Precheck — what holds a deploy

> `deploy_precheck` gathers the static checks of the layer and runs them over the code that
> **leaves** with the edit, not over the whole project. It is called from the gate `claude_hook_gate_deploy`
> (how gates work — `docs/tool/claude_hook.md`), but the same module is also used by hand.
> Half of the checks are the layer's house rules and are asked of a Clacoto repository only —
> § 14.2.1 is the split and the knob that switches it.

### 14.1 Why a check when there is a suite

The suite checks behavior, and for what breaks exactly at deploy it has neither eyes nor
reason: a Cyrillic name works, the function order works, a `.js` with a typo
breaks the page silently (the suite never loads it), and a migration in a subfolder simply does not run.

### 14.2 What is checked

| Check | By what | Severity | Why it breaks the deploy |
|----------|-----|-----------|----------------------------|
| `cyrillic` | `code_cyrillic` + `tool_typo_cyrillic` | stop | names **and dictionary keys** in Latin letters — the rule in `rule/code_latin.md` §1; a foreign key is marked `# cyrillic-key: reason` |
| `lint` | `code_lint` | stop/look | the tool pattern: order, names, docstrings, Search lines (`rule/pattern_tool.md`) |
| `debt` | `code_lint` (`--full` counts) | stop (a rule grew) / note (no base) | the debt ratchet: a rule whose whole-tree count grew since the base holds the deploy; paying debt down never holds (`tool/code_lint.md`) |
| `env` | `config_env` | stop (no registry page — a note) | the env registry docs page drifted from `config_.config_env` — the table lies about a variable |
| `alias` | `clacoto_alias` | stop (no registry page — a note) | an alias site without a registry row, a row whose place is gone, the alias page drifted, a row past its `remove_after` |
| `docs` | `docs_blocks` | stop (no registered blocks — a note) | a generated docs block drifted from its renderer — the block lies about the code it describes |
| `isolation` | `tests_isolation_adopt` | stop (no pytest suite — a note) | the suite conftest dropped the shared isolation or adopted it inside a `try:`/`if:` branch — exactly on the machine without the base such a suite runs on the real home; the rule — `rule/testing_isolation.md` §3 |
| `api` | the `clacoto_api.py` declarations vs the base branch | stop (no module / no base copy — a note) | the frozen public names list changed without an API level bump, or the level went down — an extension's compatibility contract must not move silently (`guide/ecosystem_versioning.md` §1) |
| `lock` | `deploy_lock` | stop (no lock adopted — a note) | a dependency declaration moved while `uv.lock` stayed, or the lock moved while the committed export `requirements-pinned.txt` did not — the installer gets another dependency graph than the developer |
| `layers` | `code_deps` | stop/look | a tool reaching into the core — the core/tools boundary; a production reach is `stop` always (the universal side stays free of core reaches), a test reach stays `look` |
| `eco` | `code_eco` | stop/look | the base naming a graduated extension — the reverse rule (`guide/ecosystem.md` §1.1, rule 6); `look` is a known site, `stop` is a new name on a touched line |
| `channels` | `code_channel` | stop/look | rule 9 on literals — a path or port of another owner hard-coded in code (the ledger `config_channel`: base rows, env defaults, a repo's `.clacoto/env.json`, installed plugins), an env read no registry declares in the shell/web the lint does not parse; `look` is existing debt, `stop` is a new line (`guide/extension_declarations.md` §2) |
| `tools_face` | `clacoto_tools.api` | stop/look | a production core import of a universal name/module absent from the frozen tools face, or a face entry removed without a major bump; a test import is `look` |
| `surface` | `code_surface` | stop/look | an import of the base off its public face: a private name, a module that does not exist, a core name absent from `CLACOTO_API_NAMES`; `look` is existing debt, `stop` is a new line (`../reference/api_names.md`) |
| `js` | `js_check` | stop | a typo in the module = a dead page, the suite is silent |
| `migrations` | `mysql_migration_check_check` | by find type | `ALTER` before `CREATE`, a taken label, a new `UNIQUE` on a column with a default |
| `collate` | `mysql_collate_risks` | look | different collations on prod and locally |
| `pages` | `page_wire_check` | look | a template is missing, a page outside navigation |
| `dead` | `code_dead` | look | a name the change left without callers |
| `instead` | `tool_instead` | look | your own on top of a ready one |
| `keys` | dict-registry parsing | look | a key vanished from a registry — a set value reverts to the default |
| `smoke` | `deploy_smoke` | stop | a live entry point broken — the suite imports modules one by one and never sees the call site |
| `conflict` | `deploy_conflict` | stop | a file still carrying both sides of a conflict (`<<<<<<<` with `>>>>>>>`), or a path the index still holds unmerged: half a merge deploys as a broken artifact, and git lets you commit it |
| `hooks` | `deploy_hooks` | stop (an unregistered file, a missing card — look) | the hook wiring run: a registered hook that is gone, a card naming another event than the wiring, a hook that dies or overruns on the event it is handed |
| `private` | `code_private` | stop (internal addresses — look) | traces of the private machine in a public repo (§ 14.6): denylist words, routable IPv4, an e-mail at a real domain |
| `commits` | `git log` + `code_private` | stop (message shape — look) | the commits ahead of the upstream: a non-noreply author on a public repo, a denylisted address, message shape, a required trailer |
| `memory` | the `tests.memory` journal | look | the last full suite took more than 85 % of the memory limit of its check profile — the next run may be killed |
| `plugin` | `deploy_plugin` | stop (wiring is a guess — look) | a hooks.json entry points at a file that does not exist, a skill without frontmatter — the plugin loads with a hole in it |

#### 14.2.1 ⚠⚠ Two scopes: what any repository owes, and what only a Clacoto one does

The checks are split in half by **whose rule they hold**, and the split is decided once, by
`project_.project.project_is_clacoto(root)`:

| Scope | Checks | Asked of |
|-------|--------|----------|
| universal | `conflict`, `private`, `commits`, `js`, `migrations`, `collate`, `lock`, `plugin`, `pages`, `smoke`, `dead`, `keys` | every repository: a secret leaving, an identity on a public repo, a half-merged file, a module that does not parse, a migration that will not run — none of it is Clacoto's business to define, it is the repository hurting itself |
| conventions | `cyrillic`, `lint`, `debt`, `env`, `alias`, `docs`, `isolation`, `api`, `layers`, `eco`, `channels`, `surface`, `tools_face`, `instead`, `hooks`, `memory` | a repository **of the ecosystem** only: the layer's own checkout, or one with tools on the layer, the layer vendored, or `clacoto` among its dependencies |

A standalone project — its own `pyproject.toml`, the layer named nowhere — is not forced to
adopt the base isolation plugin, name its folders by the tool pattern, or keep the env and alias
registries in step: it never asked for the layer, and a gate that holds such a push is a gate
that gets bypassed. On a skipped run the report carries one line, `conventions: not a Clacoto
project — conventions skipped`, so the absent sections read as a decision rather than as a
broken set.

The repository answers for itself through its profile, `.clacoto/dsh.json` (§ 13.2):

```json
{"clacoto_conventions": false}      // or true: the signs are overruled either way
```

⚠ A key that is not a boolean is not an answer — a typo (`"false"` as a string) never silently
switches the checks off; the structural signs decide. An explicit `--only isolation` outranks the
predicate too: naming a check is asking a question, not requesting a scope.

### 14.3 ⚠⚠ Two severities, and the difference is material

`stop` holds the deploy; `look` prints but does not hold; a **note** only says that a check had
nothing to look at. Guesses are obliged to be
`look`: `collate` searches by pattern, `pages` cannot know a page is hidden
deliberately, `instead` returns candidates. A suite that holds on guesses
gets switched off, and the real finds go with it.

⚠ For migrations the severity depends on the find type: `alter-before-create`, `shared-label`,
`re-runs-on-start`, `merged-statements` — "stop" (the migration will not run or will run the wrong
one); `unguarded`, `no-stage-markers`, `non-latin-in-query` — `look` (cosmetics).

`merged-statements` means that yoyo cuts the file differently than it is written; why a rehearsal does
not show it — `clacoto-tools/docs/tool/mysql_sync.md` § 4.

### 14.4 ⚠⚠ What is checked is what leaves, not the whole project

The most important setting. A full pass reports the whole accumulated debt at once, and a check
that demands fixing all of it does not get used. So only what leaves is checked: `git diff`
against the base branch plus the working tree.

The base branch defaults to the repository's default branch; `--base <ref>` compares against the
merge-base with another ref and names it in the summary line (`N stops vs <ref> @ <sha>`).

⚠ `--whole` returns the full pass — for a one-off debt review, not for a deploy.

⚠ The selection goes **by files**, not by lines: a find in a file you touched
shows even if the line is old. This is a deliberate trade — checking against line
ranges would cost more than it saves.

**The debt ratchet (`debt`).** The departing selection keeps a deploy from demanding the whole
debt at once — but it also lets the debt grow unseen, because an old file's new violation
can ride in as `look`, and an untracked new file is outside the diff entirely. The `debt` check is
the complement: it counts every rule's `--full` findings over the **whole** tree under check and
compares them with the counts on the base (`origin/master`). A rule whose count **grew** stops the
deploy, naming the rule, the before → after counts and the new offenders; a rule that shrank or held
passes — paying debt down is optional, adding it is not. The base counts are cached by tree hash
(`~/.cache/clacoto/lint_debt/`), so linting the base revision runs only when the base moves; with no
visible base the check is a silent note, never a hold. Each run records its per-rule counts as a
`lint.debt` journal event, which the stats report's Clacoto "Lint debt" table reads (rule × repo,
latest count, change vs the previous interval).

**The severity switch.** The ratchet holds growth; it does not turn old debt into a wall. That is a
separate, deliberate flip: `CODE_LINT_STOP_ALWAYS` in `code_lint.py` names the rules that stop in
**every** file, touched or not. It names `CODE_LINT_SEARCH`: every missing line stops the deploy, not just the ones in changed files
(`tool/code_lint.md`).

### 14.5 The two live checks: `smoke` and `hooks`

The other checks parse files; `smoke` **runs** the layer's entry points the way outside callers
run them — in a subprocess, with a clean environment, from a temp dir, inside a 120-second budget (one probe at most 45 s).
It applies when the pushed repository IS the layer itself (structural signs: `src/clacoto/cct.py`
and `hooks/claude_hook`) or any Claude Code plugin repo (`.claude-plugin/plugin.json`); elsewhere
it is skipped with a note, like every check that finds nothing to look at. A plugin repo runs the
`plugin_installed` probe only: the copy installed under the Claude home must not be a stale commit
of the repo.

The probes: `bin/cct` in a synthetic new-layout project (the project tool must be found and
listed), `bin/cct` in a synthetic old-layout project (the `tools/dev/project_` stub must be
reached), `bin/cct` with no
project around, `bin/cct` in a synthetic pip project (its `.venv/bin/cct` stub must be exec'd,
args and cwd through), the same pip project nested under a checkout with the submodule layout
(the walk must stop at the nearest `.clacoto/`, not climb to the outer project),
`hooks/hook.sh` for a PreToolUse Bash and Write event, and one subprocess importing every
`src/clacoto/<pkg>`. Each failing probe is one `stop` finding with the command and the last
lines of its stderr. An extension ships the probes of its own parts.

Run it standalone: `python -m clacoto.deploy_.deploy_smoke <checkout>` — exit 1 on a `stop`.

`hooks` runs the same way — one subprocess per hook, a made-up event on stdin, a temp `HOME` and
a temp `cwd`, 60 seconds for the whole check — but it runs the **whole registry**, not the launcher.
`plugin` already reads a plugin's `hooks.json` and asks whether the paths it names exist; `hooks`
asks the rest, which only running can answer: that every registered hook is a file, that the file's
own `HOOK` card names the event the wiring calls it at (a hook moved to another event keeps running
where its answer means nothing), that it neither raises nor exits `1` nor prints prose where Claude
Code parses JSON, and that it answers inside its `budget_ms`. An overrun is a `look`; it becomes a `stop` only when
the fastest of five cold runs is also past twice the budget on a machine that is not busy. A hook file nothing registers is a
`look`, and so is a registered file with no card — nothing times those, they are debt. A gate that
stops the made-up event exited `2` and is not a finding: it worked. Run it standalone:
`python -m clacoto.deploy_.deploy_hooks <checkout>` — exit 1 on a `stop`; the shape a hook is
written for is `rule/pattern_hook.md`.

### 14.6 `private` — traces of the private machine in a public repo

The repo is public; the machine that works on it is not. Two kinds of traces get
here. **Words the owner knows** — brands, machines, handles — come from the
denylist file that deliberately lives OUTSIDE the repo (`~/.config/clacoto/private-words.txt`,
`CLACOTO_PRIVATE_WORDS_FILE`): in the repo it would publish the very words it guards. One entry
per line: a bare line is a word, `/.../` is a regex, `#` is a comment. No file — the words part
says "skipped". **Shapes anyone can recognize** run always, with or without
that file: a routable IPv4 outside the RFC 5737 documentation ranges (documentation
ranges and loopback are the clean style; LAN ranges get a `look`, not a stop), an
e-mail at a real domain (`example.*`, reserved `.test`-class TLDs, GitHub `noreply`
and the canonical public examples are quiet; `a@2x.jpg` is a file, `app@home.service`
a unit, `git@github.com` ssh notation).

⚠ The words are read from every **tracked file** (`git ls-files`; a folder without git falls back to
the selected files), not only the departing lines: a name usually arrived earlier and sits in an
untouched file. The shape detectors read the departing files (or the whole tree under `--whole
--only private`); the layer's own fixture addresses answer for themselves in
`code_private_allow.txt` next to the tool.

### 14.7 `commits` — the commits that leave for the upstream

The selection here is **commits, not files**: everything in `origin/<branch>..HEAD`
is judged whole, and `--whole` does not widen it. No upstream (a fresh branch nobody
pushed, a detached HEAD) — the check is skipped with a note.

What is judged, per commit:

- **Author and committer e-mail.** On a **public** repository only a GitHub noreply
  address (`*@users.noreply.github.com`) is allowed — anything else is a `stop`.
  Public is decided by `gh repo view --json visibility` when the remote is
  github.com and `gh` is available; otherwise the explicit marker the `private`
  check already lives by: the owner's denylist file exists because the repo is
  public. A gh that cannot answer falls back to the marker too. The visibility
  answer is taken **once per run** — the only network this check may touch is that
  one optional gh call. On **any** repository an address matched by the private
  words file (`code_private_words`, `~/.config/clacoto/private-words.txt`, may be
  absent) is a `stop`.
- **Message shape — `look`:** an English subject (no Cyrillic), a subject of at
  most 72 characters, a blank line between the subject and the body.
- **A required trailer.** `CLACOTO_COMMIT_TRAILER` (e.g. `Co-Authored-By:`) names a
  trailer every departing commit must carry; a commit without it is a `stop`.
  Unset by default — no check, the layer invents no obligations for a foreign project.

## 15. Adjacent

- `guide/ecosystem.md` — layers, extension points, the API level contract
- `guide/plugin.md` — installing the plugin and what it gives
- `rule/testing.md`, `clacoto-tools/docs/tool/tests_sandbox.md` — how tests are written and isolated
- `rule/deploy_blue_green.md` — blue-green deploy of an application, `tool/deploy_sha.md` — static pages
- `claude/hook/` — the hooks' contract, the gates and the interruption policy
- `tool/tool_find.md` — searching by words; `rule/code_reuse.md` — "first look for a ready one"
- `tool/code_cyrillic.md`, `clacoto-tools/docs/tool/js_check.md` — individual checks in detail
