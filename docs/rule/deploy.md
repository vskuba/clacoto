# Deploy rules — one runtime environment, five rules

> Everything that works on a machine — hooks, `cct`, the board, services, the dashboard — runs
> from **one runtime environment**, and only the release command changes it. The release steps
> themselves are `docs/guide/deploy_ship.md`; the environments and their layout are
> `docs/rule/deploy_env.md`. Where the code does not follow a rule yet, § 4 says so.

Search: one runtime environment per machine, who may change the runtime environment, release rules
why one environment not one per extension, what is not built yet in deploy

## 1. Five rules

1. **One runtime environment per machine.** It holds the core, every extension, the dashboard and
   the services, with one version of each package.
2. **Every release is installed into a new directory.** After its check passes, the `current`
   pointer switches to it; the previous one stays for the rollback
   (`rule/deploy_env.md` § 2, `guide/deploy_ship.md` § 11).
3. **Only the release or update command changes an existing one.** Hooks, services and agent
   cards only use it (§ 2); before any release list exists, the first-install session builder
   may create the first environment (`rule/deploy_env.md` § 2).
4. **Hooks and services run from it and from nothing else.** They never look into a project's
   `.venv` (`rule/deploy_env.md` § 3).
5. **Development is separate.** Cards and tests work in their own environments and never touch
   the runtime one (`rule/deploy_env.md` § 4).

## 2. Who never writes to the runtime environment

* **A worktree or a checkout.** Unlanded code must not install, sync, convert or repair it, not
  even when its hooks are started with the real home directory. The rule is enforced, not hoped
  for: only the installed copy named in the plugin registry, or a session that exported
  `CLAUDE_PLUGIN_DATA`, may write the data directory; any other root opens it read-only and
  answers with at most one line.
* **A hook, a service or an agent card.** They use the environment; when it is missing or stale
  they say so and name the update command.
* **Tests.** They get a temporary home (`rule/testing.md`).
* **A hand-typed `pip install`.** It changes one package and none of its pins, and no record
  remembers it.
* **A project.** Its `.venv` is its own; the runtime does not look into it and does not serve it.

❌ `pip install --no-deps --reinstall <package>` into the running environment: the package is
new, its dependencies are old, and the version number looks right.
✅ the release command: a whole environment from the pinned list, then the switch.

## 3. Why one environment, and what that costs

Why one and not one per extension: the extensions import each other and the core. Two shared
environments mean two sets of versions on one machine, and a release that reached only one of
them looks finished while half of the machine still runs the old code.

The price is plain: a bad release reaches everything at once. That is why the check before the
switch, the restart of services and the way back are part of the release and not advice — they
are steps 5–7 of `guide/deploy_ship.md` § 3 and its § 11.

## 4. What works today and what does not yet

Rules above are the target. This table lists only the gaps still open; a row leaves it together
with the commit that closes the gap.

| Rule | Missing today |
|---|---|
| one runtime environment (§ 1) | **not yet**: the session extension still keeps a second environment for its services and dashboard; the plugin environment is one release list, the session one is outside it |
| hooks run on the runtime environment (`rule/deploy_env.md` § 3) | **partly**: `hooks/hook.sh` still tries the current project's `.venv` first; only that fallback is missing |
| real floors (`guide/deploy_ship.md` § 4) | **partly**: some extensions still declare `clacoto>=0.1.0`; their floors must be raised, the release list and range check are in place |
| an extension's refresh installs no packages (`guide/deploy_ship.md` § 10) | **not yet**: some extensions still reinstall themselves into the runtime environment at session start; each must stop and use the release command |
| check before the restart (`guide/deploy_ship.md` § 3, step 5) | **partly**: the command checks versions, `pip check`, imports and declared services; a hook answer check in the release command is still missing |
| all Python code comes from the environment (`rule/deploy_env.md` § 2.1) | **not yet**: the launcher still puts the plugin copy's `src/`, `hooks/` and `scripts/` first, so the core of the hooks changes with `claude plugin update`, not with the switch |
| the previous version can read the data (`guide/deploy_ship.md` § 11) | **partly**: the release check proves every declared data record by writing it in the new environment and reading it in the previous one before the switch; a store with no declaration, or a previous version with neither a declaration nor an installed read command, is not proved |

## 5. Example

❌ A card session "fixes" a missing import with a hand-typed `pip install` into the running
environment: one package moves, its pins do not, and the next session sees a different machine.
✅ The card names the problem; on the installed copy the release or update command builds the
new generation, checks it and moves `current` — every hook, service and card sees the same one
version.


## 6. How tests are started

**One launcher runs every test.** A repository's `.clacoto/dsh.json` keeps data only — identity,
`base_repo`, conventions; the keys `test`, `precheck`, `lint`, `smoke`, `dependent_tests` and
`dependent_python` are stops in `deploy_lint` (`tests_started_uniformly`). The launcher takes the
folder and a selection, builds the interpreter and environment of a landing
(`deploy_baseland_prepare`, reused for the same base sha and lock), puts the clean copy of the
commit first on `PYTHONPATH`, and reads workers, memory and distribution from the settings
(`tests.workers`, `tests.memory_limit_mb` with a repository's `[tool.clacoto.tests] memory_mib`,
`tests.dist`) — never from a command, a `conftest.py` or pytest options. It loads the isolation
plugin with `-p`. The same launcher builds `precheck`, `lint` and `smoke` for the core and the
landing; `deploy_tests` runs the checks and the suite of every repository of the release in one
table and groups all faults by repository. A repository names only test files for the dependent
check, a list in `[tool.clacoto.tests]`; the launcher runs them against the new base. The test
pattern page links here and does not repeat the rules.

## 7. Ids and holders

| id | rule | holder |
|---|---|---|
| env-one | one runtime environment per machine (§ 1) | by hand: gap § 4 is open — the session extension keeps a second environment |
| release-new-dir | every release is installed into a new directory | src/clacoto/deploy_/tests/deploy_ship_switch_test.py::test_real_release_one_package_changes_others_keep_versions |
| release-check-before-switch | after its check passes, current switches to the new directory | src/clacoto/deploy_/tests/deploy_ship_switch_test.py::test_real_release_red_check_before_switch_keeps_current |
| release-previous-stays | the previous generation stays for the way back | src/clacoto/deploy_/tests/deploy_ship_switch_test.py::test_red_live_check_switches_back_to_the_previous_release |
| release-only-writer | only the release or update command changes an existing runtime environment; first installation is the exception before any release list exists | deploy_lint:current_moved_only_by_release |
| runtime-hooks | hooks run from the runtime environment, never a project .venv | by hand: gap § 4 is open — hook launcher order is not exercised by a test |
| runtime-services | services run from the runtime environment | deploy_lint:services_run_current |
| dev-separate | development and tests never touch the runtime environment | by hand: no repository check observes which interpreter a person starts |
| runtime-write-check | a worktree or checkout never writes the runtime data directory | scripts/claude_plugin/claude_plugin_venv_test.py::test_checkout_session_hook_leaves_data_dir_untouched |
| runtime-readers | a hook, service or card uses the environment and names the command when it is missing or stale | by hand: no check follows a card or a service's own reading of the environment |
| runtime-tests-home | tests get a temporary home | tests/clacoto_home_guard_test.py::test_the_console_environment_is_a_probe_environment |
| runtime-no-hand-pip | a hand-typed pip install never changes the runtime environment | by hand: no check can see a person typing pip |
| runtime-project-venv | the runtime never looks into a project's .venv | by hand: gap § 4 is open — hooks/hook.sh still looks into the project .venv |
| repo-version-agrees | all declared versions agree | deploy_lint:version_agrees |
| repo-floors | declared floors cover every pin and export | deploy_lint:floors_cover_pins |
| repo-git-pins | git pins are full commits and agree in pyproject, lock and export | deploy_lint:git_pins_agree |
| repo-core-pins | no repository pins an older core than another one that depends on it | deploy_lint:core_pins_agree |
| repo-version-tag | the declared version has its tag | deploy_lint:declared_version_has_tag |
| repo-script-names | console script names are unique | deploy_lint:script_names_unique |
| repo-entry-points | every declared entry point module and named attribute exists | deploy_lint:entry_points_exist |
| repo-top-modules | top-level module names are unique | deploy_lint:top_modules_unique |
| repo-pattern-lock | no rule of `.lekalo14` is lost since the live commit without the consent of a person | deploy_ship:pattern_lock |
| repo-release-tree | the release tree is clean and pushed | deploy_lint:release_tree_clean |
| repo-min-api | the declared minimum API level agrees with the API used | deploy_lint:min_api_level_agrees |
| repo-services-declare | service declarations are clean and unique | deploy_lint:services_declare_cleanly |
| repo-packages-declare | a package with commands declares a working check, a package that writes data declares it | deploy_lint:packages_declare_checks_and_data |
| repo-runtime-paths | runtime files name only the current environment, never another path | deploy_lint:runtime_paths_only_current |
| repo-unreleased-entry | an unreleased version has its changelog entry | deploy_lint:unreleased_version_has_entry |
| docs-rule-holders | every deploy rule and checklist line names an existing holder | deploy_lint:rule_holders_exist |
| tests-started-uniformly | no test command in the profile and no worker or memory literal in a command, conftest or pytest options | deploy_lint:tests_started_uniformly |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f3ecdf82
-->
