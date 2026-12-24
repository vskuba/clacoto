# Deploy rules — environments: which exists for what

> Four environments live on one machine, and each has one job, one owner and one writer. The
> five rules behind them are `docs/rule/deploy.md`; the release steps are
> `docs/guide/deploy_ship.md`.

Search: environments on the machine and who writes each, project venv versus plugin venv, where the runtime environment lives on disk, which interpreter runs hooks and services

## 1. The four environments

```
 branch ──► land ──► release command ──► venvs/<stamp>  (new, checked)
 (own .venv)  deploy_integrate      deploy_ship § 3      │ switch
                                               ▼
                                         venvs/current
                     ┌────────────┬─────────────┼──────────────┬─────────────┐
                   hooks     cct (outside  board, status     services     dashboard
                              a project)
```

| Environment | What for | Who writes to it |
|---|---|---|
| **runtime** — the plugin data directory, `~/.claude/plugins/data/clacoto*/` | everything that runs on the machine: the core, all extensions, services | the release command (`guide/deploy_ship.md` § 3) and the update command (its § 8); the first-install session builder also creates the first environment when no working environment and no release list exists — nobody else |
| **project** — `<project>/.venv` | the tools and tests of that project, at the versions it pins | the project's owner |
| **development** — `.venv` of a checkout or of its worktree | writing and testing one repository | whoever works there |
| **landing** — created by `deploy_integrate` (`tool/deploy_integrate.md` § 2) | the test step of one landing | `deploy_integrate` |

## 2. Layout and switch (landed; the gaps live in `rule/deploy.md` § 4)

| Path in the data directory | Role |
|---|---|
| `venvs/<stamp>/` | one complete environment per release; never changed after its check passed |
| `venvs/current` | the link to the active one; replaced atomically |
| `venv/bin/python` | the stable address for hooks, units and scripts: a wrapper dispatching to whichever generation is `current` |
| `releases/<stamp>.json` | the release list of that environment and its result (`guide/deploy_ship.md` § 4.1) |
| `venv-install.log` | the output of the last build |

* **Stamp** — the core version plus a digest of the release list's `packages` rows and `locked`
  map (`guide/deploy_ship.md` § 4.1), so a change in any package gives a new stamp even when the
  core version stays the same; in the monorepo the tools member's sources ride in the same hash,
  so a tools-only land re-syncs too.
  Today the freshness record is the stamp inside the active generation and the mirror
  `venv-requirements.sha256` beside `venvs/` — the name kept from the requirements-hash era.
* **One build at a time**, under an operating-system file lock: it disappears together with the
  process that held it. The older plugin versions left a lock file with a process number inside;
  a dead one never blocks or delays anybody and is cleared by the next build, a live one gets a
  bounded moment, after which the current environment simply keeps serving. The release lock
  is taken on the data directory itself (`ship.lock` only carries the holder): deleting the
  file mid-release cannot free a second release.
* **One owner of `current`.** The release command is the only writer of the link: once
  any release list exists, or a release holds its lock, a session hook never builds,
  carries packages or switches — it uses a current release environment for the same plugin
  version silently and otherwise leaves the link alone and names the update command when the
  stamp is behind.
  Only a first installation with no release list at all may let the session builder create
  the first environment. Cleanup keeps the generation a running process started with,
  found from its command line, environment or mapped files (a start before the last switch
  makes it unknown, and unknown keeps every generation), not from the text `venvs/current`
  in its command line.
* **A hook neither builds nor waits, ever.** It runs on the environment in front of it; a build
  belongs to the release or update command. A working environment whose stamp is behind is used
  at once — no wait, no probe, no background build — and one line, said once per stamp, names
  the update command that updates it, unless a current release environment names the same
  version and is used silently (`guide/deploy_ship.md` § 8).
* **The one background build left is the first installation**: on a machine that has no
  working environment yet and no release list, the session start spawns a single detached
  builder, and concurrent starts collapse to it; the builder writes `venv-install.log`.
  After a failed first-install build the old environment stays current and stamped old, and
  one line names the update command and the log.
* **First installation carries the user's own packages.** Session sync (the first-install
  path) copies non-pinned distributions from the previous generation and the legacy `venv/`
  into the new generation, verifies their imports and only then switches. This is the one
  place a package outside the release list survives: before the first release list exists,
  those user-installed packages have no other home. Once any release list exists, even a
  failed or rolled-back one, the release owns the environment: session sync refuses without
  building, copying or switching, and the release build installs only the list. A release
  build never carries packages from a previous or legacy venv.
* **A build becomes `current` only after its check passed.** A failed release build leaves
  its release list marked `failed` and removes its unfinished generation; the active link,
  services and plugin copies stay untouched. A failed first-install/session build changes
  only the log and one line with the command that repairs it.
* **A release build contains only the release list.** Distributions absent from the list are
  absent from the new environment; nothing is copied from the previous or legacy venv. The
  first-install session sync is the one exception described above; once any release list
  exists it refuses to run. The copy of the list lives inside the environment and the active
  stamp names its generation.
* **A checkout of the same version but another commit never installs and never rewrites the
  stamp** from a session; the release or update command is what settles the digest.
* **An older plugin copy never replaces a newer environment.** Sessions opened before an update
  keep the old copy in memory; they say once that plugins should be reloaded.
* **A finished environment leaves only by a person's command and only into the trash**, whatever
  its age. `cct deploy_.deploy_env` lists every environment under `venvs/` with its version,
  state (`current`, `previous`, `used by a process`, `old` or `unknown`), size and date;
  `--apply` moves the old ones to the desktop trash, with the freedesktop restore information,
  and never current, previous, the two newest older listed generations or one a live process
  uses (checked through `/proc` right before each move). An environment without a release list
  is listed `unknown` and moves only when named; a directory with no release list is never
  removed by the release or a session. An unreadable current link, an unavailable process table
  or a held build lock moves nothing.
* **The release only reports, and a session build only removes its own unfinished leftovers.**
  Release cleanup keeps current, previous, the two newest older listed generations and every
  live generation, and reports the old ones by name, size and the one-line `deploy_env --apply`
  command in its log and in the release row. Session start removes an unfinished directory
  without metadata and a stale `.current-*` temporary link as before, but no finished
  generation, not even after a day. A session build that finds a finished generation under its
  target name takes a fresh sibling name. A release build never gives its stamp a sibling name:
  a finished `venvs/<stamp>` is reused only when its stored list, every installed distribution,
  every file hash in each `RECORD`, `pip check` and the probe all agree; any difference refuses
  and names `cct deploy_.deploy_env --apply <stamp>`, leaving it in place and never building
  over it. When a person names a generation, even one of the two newest, it moves; current,
  previous and a live one never move.

The legacy in-place `venv/` is kept as a discovery source and fallback address. A release
build never copies its packages; the first-install session sync may carry its non-pinned
packages into the first versioned generation while no release list exists.

### 2.1 The plugin copy is not the environment

Claude Code keeps its own read-only copy of every plugin (`~/.claude/plugins/cache/…`) and
changes it by `claude plugin update`. Switching `current` does not touch that copy, and the copy
cannot be switched back by the release command. So the two have separate duties:

| Part | Holds |
|---|---|
| the plugin copy | what Claude Code reads itself: the manifest, the hooks list, the launcher, skills and commands |
| the runtime environment | all Python code the launcher starts, the core included |

* The copy is updated in step 8 of the release, last: after the switch, restart and live check are green (`guide/deploy_ship.md` § 3).
* **A launcher works with the environment before it and after it.** For a moment at every
  release, the old copies run on the new environment. Step 5 checks the launcher of each
  installed copy against the new environment before the switch, so a copy that does not
  answer stops the release while the machine is still wholly old.

## 3. Which interpreter runs what

Services, the board and the status line run on `venvs/current/bin/python` of the runtime
environment. A hook started in a project with its own `.venv` tries that project's interpreter
first (see the search order below), so it may run on the project's interpreter instead of the
switched one. The release does not manage the project's `.venv` and no release check validates
it. The user's own answer (`python` in the plugin settings, `CLAUDE_PLUGIN_OPTION_PYTHON`, or
the legacy `CLACOTO_PLUGIN_PYTHON` / `CLACOTO_PYTHON`) outranks everything: the first executable
one wins. After those answers `hooks/hook.sh` tries the project's `.venv`, then
`venvs/current/bin/python` in the plugin's data directory (the legacy `venv/bin/python` wrapper
after it), then any plugin data directories found by the plugin's manifest name (the canonical
names exact, then the name glob), and only then bare `python3` — the standard-library-only
launcher is the last resort while there is no environment yet. That is the one deliberate
exception to rule 4: the release
does not manage such an interpreter, and no release check validates it. The wrappers in
`venv/bin`: only `python-legacy` is materialized as the real interpreter; every existing
`python*` name — `python`, `python3`, `python3.X` — becomes a dispatcher pointing to it, so
there is no `python3-legacy` sibling and a wrapper never calls itself in a circle.

`cct` prefers the selected answer and the plugin data venv, then the layer's own `.venv`; the
project's `.venv` is a fallback before bare `python3`. Every candidate is probed with
`import clacoto_tools` before use; none passes — exit code 2 and one install line instead of a
traceback. The full search order is in the header of `bin/cct`.

## 4. Development and tests

* Each checkout has its own `.venv`; a worktree uses it or creates its own. Neither is ever the
  runtime environment.
* Code is run from the source tree with `PYTHONPATH=src:.`, not installed into a shared place.
* The landing tests an extension against the **current** default branch of the base, in an
  interpreter its profile names (`tool/deploy_integrate.md` § 2); it builds itself, so a stale
  checkout cannot turn the result green.
* An editable install (`pip install -e`) is allowed in these environments only.
* To see an unreleased change live, build a separate environment and start the service from it on
  a spare port.

## 5. Why

Four jobs, four environments: what runs on the machine must not drift with what someone is
editing, and each write must have exactly one owner — otherwise a stray `pip install` in a card
silently changes the hooks of every session on the machine.

## 6. Example

❌ `pip install` into `venvs/current` "just to try" — the next build of the same stamp skips the
directory, the pin list says otherwise, and nobody can tell which import broke.
✅ A scratch generation built by the release command on a branch's requirements, checked, then
switched; the previous one stays until you are sure.


## 7. Ids and holders

| id | rule | holder |
|---|---|---|
| env-new-generation | each release builds one complete environment under venvs/<stamp> | scripts/claude_plugin/claude_plugin_venv_test.py::test_release_build_installs_only_the_release_list_and_copies_it |
| env-generation-frozen | a checked generation is never changed after its check passed | by hand: no check rehashes a checked generation; builders write new stamps |
| env-current-link | venvs/current is a relative link to the active generation | deploy_lint:current_generation_complete |
| env-atomic-switch | switching current is atomic, and a refused switch leaves it unchanged | scripts/claude_plugin/claude_plugin_venv_test.py::test_release_switch_refuses_missing_unfinished_and_red_probe |
| env-stable-wrapper | venv/bin/python dispatches to the current generation and the old real interpreter moves to python-legacy | scripts/claude_plugin/claude_plugin_venv_test.py::test_wrapper_layouts_never_loop_under_syncing_flag |
| env-stamp | the stamp is the core version plus the release-list digest | scripts/claude_plugin/claude_plugin_venv_test.py::test_stamp_moves_on_version_and_requirements |
| env-stamp-tools | the tools member sources ride in the same digest | scripts/claude_plugin/claude_plugin_venv_test.py::test_stamp_moves_on_tools_only_land |
| env-build-lock | one build at a time under an operating-system lock; concurrent starts collapse | scripts/claude_plugin/claude_plugin_venv_test.py::test_ten_concurrent_syncs_install_once |
| env-build-lock-dead | a dead old lock never blocks or delays; a live one gets a bounded wait | scripts/claude_plugin/claude_plugin_venv_test.py::test_old_pid_lock_dead_never_delays_live_is_bounded |
| env-release-lock | the release lock is taken on the data directory, with ship.lock only naming the holder | src/clacoto/deploy_/deploy_ship_release_test.py::test_release_lock_survives_a_deleted_lock_file |
| env-current-owner | the release is the only writer of current; a session never switches while any release list exists or a release holds the lock; first install may create the first environment only with no release list | deploy_lint:current_moved_only_by_release |
| hook-never-builds | a hook neither builds nor waits, ever | scripts/claude_plugin/claude_plugin_venv_test.py::test_ensure_never_probes_never_waits_never_locks |
| hook-stale-line | a stale working environment is used at once, with one line once per stamp naming the update command | scripts/claude_plugin/claude_plugin_venv_test.py::test_stale_working_venv_is_used_at_once_and_speaks_once |
| env-first-background | the one background build is the first installation, only with no release list; concurrent starts collapse and the log is written | scripts/claude_plugin/claude_plugin_venv_test.py::test_first_install_refresh_starts_one_detached_build |
| env-failed-build-line | a failed build leaves the old environment current and stamped old, with one line naming the repair and log | scripts/claude_plugin/claude_plugin_venv_test.py::test_probe_failure_leaves_old_venv_and_names_the_fix |
| env-check-before-current | a build becomes current only after its check passed | scripts/claude_plugin/claude_plugin_venv_test.py::test_release_switch_refuses_missing_unfinished_and_red_probe |
| env-only-release-list | a release build contains only the release list; nothing is copied from the previous or legacy venv | scripts/claude_plugin/claude_plugin_venv_test.py::test_release_build_installs_only_the_release_list_and_copies_it |
| env-release-list-guard | once any release list exists, session sync refuses to build, carry packages or switch | scripts/claude_plugin/claude_plugin_venv_test.py::test_session_sync_and_refresh_stop_when_any_release_list_exists |
| env-same-version | a checkout of the same version but another commit never installs or rewrites the stamp from a session | scripts/claude_plugin/claude_plugin_venv_test.py::test_two_checkouts_same_version_different_digest_never_build |
| env-older-copy | an older plugin copy never replaces a newer environment | scripts/claude_plugin/claude_plugin_venv_test.py::test_old_root_never_replaces_newer_venv |
| env-keep-current-previous | release cleanup reports old environments beyond current, previous, the two newest older listed generations and live ones; it removes none, and `deploy_env --apply` moves only into the trash | scripts/claude_plugin/claude_plugin_venv_test.py::test_release_cleanup_reports_old_and_removes_nothing |
| env-session-cleanup-day | session build cleanup removes only its own unfinished build leftovers and stale temporary links; no finished generation is removed, not even after a day | scripts/claude_plugin/claude_plugin_venv_test.py::test_session_cleanup_never_removes_a_finished_generation |
| env-legacy-readonly | the legacy in-place venv is only a discovery source and fallback; only first-install session sync carries its non-pinned packages while no release list exists | scripts/claude_plugin/claude_plugin_venv_test.py::test_first_migration_carries_legacy_distribution_and_console_script |
| env-plugin-copy-boundary | the plugin copy holds the manifest, hooks, launcher, skills and commands; the runtime holds all Python code the launcher starts | by hand: gap § 4 is open — the launcher still puts the plugin copy's src, hooks and scripts first |
| env-plugin-copy-last | plugin copies are updated last, after the switch, restart and live check are green | deploy_ship:publish |
| env-launcher-both | a launcher works with the environment before and after the switch; step 5 checks each installed copy before the switch | deploy_ship:check |
| env-user-answer | the user's explicit python answer outranks the runtime environment | tests/hook_venv_test.py::test_explicit_env_interpreter_wins_over_the_data_venv |
| env-hook-search | after the explicit answers, the hook tries the project .venv, current, the legacy wrapper and then python3 | by hand: gap § 4 is open — hooks/hook.sh still tries the project .venv first |
| env-probe | every candidate is probed with import clacoto_tools before use | tests/clacoto_tools_split_test.py::test_launcher_probe_passes_the_plugin_root |
| env-current-complete | the active generation has its matching release list and is complete | deploy_lint:current_generation_complete |
| env-installed-equal-list | installed versions in the active generation equal the release list; extra packages stop except bootstrap pip and setuptools | deploy_lint:installed_versions_match_list |
| env-previous-list | the current release list records a complete previous generation | deploy_lint:previous_generation_complete |
| env-lists-no-orphans | no release list is left planned, built or checked without a living release process | deploy_lint:release_lists_not_orphaned |
| env-copies-match-list | installed plugin copies equal the current release list | deploy_lint:plugin_copies_match_list |
| env-no-bak-units | no backup unit file of a declared or replaced unit sits in the unit directory | deploy_lint:no_bak_units |
| env-copies-within-keep | old plugin copies stay within the documented keep | deploy_lint:plugin_copies_within_keep |
| env-registry-folder | every plugin registry row's install folder exists | deploy_lint:registry_rows_have_folder |
| env-no-dropin-execstart | no drop-in for our unit changes ExecStart | deploy_lint:no_dropin_changes_execstart |
| env-no-masked-unit | no unit of ours is masked | deploy_lint:no_masked_unit |
| env-one-core-folder | one core data folder holds the environments | deploy_lint:one_core_data_folder |
| env-copies-not-newer | installed plugin copies are not newer than the release list | deploy_lint:installed_copies_not_newer_than_list |
| env-services-current | declared services and their processes run from the current generation | deploy_lint:services_run_current |
| env-service-unit | installed unit and timer equal the rendered release record | deploy_lint:service_unit_installed |
| env-service-active | a declared service unit, or timer when scheduled, is active | deploy_lint:service_active |
| env-service-health | the live health address answers 200 with the service name and installed version | deploy_lint:service_health_live |
| env-service-runtime | a running service process comes from the current generation | deploy_lint:service_runtime |
| dev-checkout-venv | each checkout has its own .venv and it is never the runtime environment | by hand: no repository check sees which interpreter a person chooses |
| dev-pythonpath | code runs from the source tree with PYTHONPATH=src:. | by hand: no repository check sees how a person runs the source tree |
| dev-landing-base | the landing tests an extension against the current default branch of the base | src/clacoto/deploy_/deploy_integrate_test.py::test_extension_test_step_sees_current_base_master_and_journals_its_sha |
| dev-editable | an editable install is allowed only in development and project environments | by hand: no check knows where an editable install was made |
| dev-spare-port | an unreleased change is seen in a separate environment on a spare port | by hand: no check sees a person starting a service by hand |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7cc3d37c
-->
