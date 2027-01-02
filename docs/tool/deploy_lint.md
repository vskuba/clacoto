# Deploy Lint — one rule table for repository and machine release fitness

> One table of small rules answers whether a repository and this machine are fit to release.
> Each finding names the file, the fact and the fix; a decided rule returns `ok` or `stop`, never
> `not_checked`. A rule waiting for the release list says `wait`, not `ok`.

Search: release lint, repository release rules, machine release audit, fit to release, version floors git pins services current generation, deploy lint findings

## 1. What it is for

A release can fail for a reason already visible in files: a version declaration differs, a
git pin is short or disagrees with the lock, two services claim one port, a unit names an old
environment, `venvs/current` points at an incomplete generation, or a release list was left
halfway without a living process. The tool checks those facts before or beside a release.

`deploy_precheck` runs the repository rules in the `land` stage as its `deploy_lint` row;
`deploy_ship` runs all repository rules before a release, the machine `before` rules before it
and the machine `after` rules after the live check. A continuing `--resume` or `--update` ship
is the living release process, so its own intermediate release list is not an orphan. `deploy_lint --machine` is the read-only
machine release audit. `deploy_ship --status` stays a separate read-only report. The tool reads
files and local git tags; it never fetches, writes, switches or restarts a service. To judge
orphaned release lists it probes the release lock on the data directory with a nonblocking
`flock` (`ship.lock` only carries the holder).

## 2. Commands

```bash
cct deploy_.deploy_lint <repo>
cct deploy_.deploy_lint <repo> --stage land
cct deploy_.deploy_lint --machine
cct deploy_.deploy_lint --machine --stage before
cct deploy_.deploy_lint --machine --data-dir <data> --claude-home <home>
cct deploy_.deploy_lint <repo> --help
```

`<repo>` is the repository root for the repository rules; empty means the current directory.
`--machine` selects the machine rules. `--stage` filters to one explicit stage: repository
`land` or `release`, machine `before` or `after`; empty runs them all. `--data-dir` overrides
the runtime data directory, and `--claude-home` overrides the Claude home holding the plugin
registry, settings and commands. The command exits 0 for `ok` and 1 for `stop`.

## 3. How it works

Each rule in the table is a small function. It returns a list of findings:

```json
{"file": "pyproject.toml", "fact": "clacoto version 0.1.0 differs from 0.1.1",
 "fix": "make every declaration of this package carry the same version"}
```

No findings is `ok`; one finding or more is `stop`. A rule that cannot be decided exactly is
not in the table. An unreadable input or an exception inside a rule is itself a `stop`
finding, so the report has no missing row. The report is
`{ok, result, machine, repo, data_dir, claude_home, rules, error}` and every rule row is
`{rule, status, findings}`. A rule that needs the current release list carries `waiting_for`
instead of an own stop while that list is missing: `current_generation_complete` reports the
one cause, the dependent row has `status: "wait"`, no findings and `waiting_for:
"current_generation_complete"`, and the result and exit code stay `stop` and 1 because of the
cause. The waiting row is printed as `wait`, never as `ok`.

## 4. Repository rules

| Rule | Stage | What it checks | A stop names |
|------|-------|----------------|--------------|
| `version_agrees` | land | every declaration of the core and of the tools member carries one version | the differing file and both values |
| `floors_cover_pins` | land | the repository's core and tools floors are not lower than the versions in `uv.lock` or an exact pin in the requirements export; versions compare as PEP 440 versions | the floor file and the pinned release |
| `git_pins_agree` | land | every git dependency is a full 40-character commit and pyproject, `uv.lock` and `requirements-pinned.txt` name the same one; a package named by the uv export header's `--no-emit-package` may be absent from the export, but a present pin must still agree | the short or differing pin |
| `services_declare_cleanly` | land | each `service_/service.py` loads, names and ports are unique, and `replaces` names no declared service | the record and the duplicate or replacement |
| `runtime_paths_only_current` | land | no unit template, shell/launcher script, service record field or setting default names a runtime environment outside `venvs/current`; a project `.venv` is legitimate. The named exception is the legacy plugin `venv/bin/python` and `venv/bin/python3[.X]` fallback in launcher scripts, required by `rule/deploy_env.md` §2–§3 | the file, line or field and the path |
| `unreleased_version_has_entry` | release | a version behind the newest local tag has a changelog or release entry **only where the repository already keeps one** | the package and the missing version |
| `core_pins_agree` | land | the add-on does not fall behind: it pins the newest core commit any other installed add-on pins, or a newer one, so a set moves one release at a time | the add-on ahead and both commits |
| `declared_version_has_tag` | release | once the repository has any tags, every declared version has its git tag (`v<version>` or `<name>-v<version>`, by package); with no tags the rule is silent | the package and the missing tag |
| `script_names_unique` | land | no console script name is declared by two packages of the repository | the script and both packages |
| `entry_points_exist` | land | every entry point leads to an existing module and, when it names one, to a name the module defines; module lookup reads `pyproject.toml` package-dir and packages.find.where, then `src/` and the repository root | the entry point, the missing module or name |
| `top_modules_unique` | land | no top module lives in both `src/` and the tools member | the module and both places |
| `release_tree_clean` | release | nothing uncommitted and no local commit is missing from the default branch; a checkout behind the pushed branch is not an unpushed commit | the dirty files or the HEAD with unpushed commits |
| `min_api_level_agrees` | land | `min_api_level` is the same in `plugin.json` and in the extension registration, and covers every frozen core name the extension imports, at the level the name was frozen | the two numbers, or the uncovered name and its level |
| `rule_holders_exist` | land | every rule table on `rule/deploy.md`, `rule/deploy_env.md` and `guide/deploy_ship.md` has a unique id, rule text and holder; holders name an existing deploy_lint rule, deploy_ship step, test `path::name` or `by hand: reason`, and every deploy_lint rule is named | the missing id, holder, test, step, lint rule or duplicate id |
| `packages_declare_checks_and_data` | land | a package with console commands declares a `clacoto.checks` entry point with `<package>.check_.checks:CHECKS`; a package that writes data (a `settings_/settings.py` or a known journal, settings or memory writer) declares a `clacoto.data` entry point with `<package>.data_.data:DATA` | the package and the missing declaration |

The version rule reads declarations through `deploy_version` (`deploy_version_places` and
`deploy_version_read`), not through a second parser, and includes the package `__init__.py`
`__version__` among the declarations. The floors rule reads `pyproject.toml`
dependencies, optional dependencies and `requirements*.txt` except the pinned export, then compares the
highest pinned release of each package with the floor. Version identity, ordering and tag
matching all use PEP 440 (`1.0` and `1.0.0` are the same version), never text or length. The
git-pin rule reads `[tool.uv.sources]`, direct URL dependencies, `uv.lock` sources and every
`requirements*.txt`; it requires all three pin files to name the commit when the dependency is
a named git pin. An omission named by `--no-emit-package` in the `requirements-pinned.txt`
header removes only the export requirement for that package; an exported pin with another
commit still stops.

The service rule parses each `ServiceRecord(...)` call literally, constructs the real record to
validate its fields, and requires at least one record per service file. `replaces` may name an
older unit, never a unit declared by the current records. The entry-point rule resolves module paths
through the same `pyproject.toml` `[tool.setuptools.package-dir]` and
`[tool.setuptools.packages.find].where` settings the packaging uses; a package that declares
its modules under `scripts/` is found there.

The runtime-path rule scans unit templates (`.service`, `.timer`, `.service.tmpl`,
`.timer.tmpl`), every `.sh` and `.bash` file, every file under `bin/` or `scripts/` whose first
two bytes are `#!` (there is no executable-bit check), service record strings, and the
`ConfigSetting` defaults of `settings_/settings.py`. It reports only a runtime path: one
that contains the plugin data directory (`plugins/data/<name>/...`, `$CLAUDE_PLUGIN_DATA`, or
the repository's `$data`/`$base` aliases) or another fixed environment under the user's home
(`$HOME/...`, `~/...`, `/home/<user>/...`), when it is not `venvs/current`. A project `.venv`
is the development environment and is not a finding. The named exception is the legacy plugin
`venv/bin/python` and `venv/bin/python3[.X]` wrapper fallback in launcher scripts, because
`rule/deploy_env.md` §2–§3 require those wrappers as a stable address that dispatches to
`current`; the exception does not cover units, settings or a foreign home environment.
Comments are skipped.

The git-pin rule and the precheck `lock` row compare different facts. `deploy_lock_drift`
(the `lock` row) compares the departing change against its base: a dependency declaration that
changed without `uv.lock`, or a lock that changed without `requirements-pinned.txt`. It does
not read commit values or their length. `git_pins_agree` compares the content at rest: the
full 40-character commit and equality across `pyproject.toml`, `uv.lock` and
`requirements-pinned.txt`. It does not use a base ref and does not reimplement the drift check.

The changelog rule looks at local git tags only. Core tags are `v<version>` or
`<core-name>-v<version>`; tools tags are `<tools-name>-v<version>`. The rule is silent when the
repository keeps no changelog/release convention or has no tags; otherwise a differing current
version needs an entry that contains that version.


### 4.1 Rule ids and holders

The three rule pages keep one table per page with `id`, `rule`, `holder`, matching the ids a
reader can cite. `rule_holders_exist` is itself a `land` repository rule: a missing id or holder
stops; a holder that names a missing lint rule, ship step or test stops; a `deploy_lint` rule
that no page names stops; a repeated id stops. The holder forms are `deploy_lint:<rule>`,
`deploy_ship:<step>`, `path::name` for a top-level test function, or `by hand: <reason>` when
no automated check can hold the rule. Comparison is by exact identifier, never by wording.

## 5. Machine rules

| Rule | Stage | What it checks | A stop names |
|------|-------|----------------|--------------|
| `current_generation_complete` | after | `venvs/current` is a relative link to a generation with `bin/python`, a matching active stamp, and release lists whose stamps match; without a usable current list it stops and the next five list-dependent rows wait, while other machine rules still run and can stop too | the link, marker, interpreter or list |
| `installed_versions_match_list` | after | every listed and locked package is installed at its version, and no extra installed package is present except the bootstrap `pip` and `setuptools` | the package, the versions or the extra package |
| `services_run_current` | after | every declared service has its unit (and timer when scheduled); a scheduled service is checked by its timer and `ExecStart`, and a running process is decided by the real generation (command line, environment, mapped files and the start time against the switch), never by the text `venvs/current`; when `/proc` or the command line cannot tell, the rule stops; a console-script shebang may name `venvs/<stamp>` when that stamp is what `venvs/current` resolves to, but any other generation stops; a unit counts only when its name is declared or named in `replaces`, or its text points into this data dir, and settings/command files count only when they point into this data dir | the unit, process, settings line or command line |
| `service_unit_installed` | after | every release service record has an installed unit equal to the rendered record, and a scheduled record has its rendered timer; a missing or differing file stops | the unit, timer or record |
| `service_active` | after | a declared service is active; a scheduled service is judged by its timer, not the service unit | the unit or its state |
| `service_health_live` | after | a service with a port answers the health address with 200 and JSON carrying its service name and the runtime-installed version | the address, status, body or version |
| `service_runtime` | after | a running service process comes from the current runtime generation; a scheduled service has no long-running process to inspect | the process, its command line or the current generation |
| `previous_generation_complete` | after | the current release list names a previous generation that exists with its interpreter and stamp, and its list stamp when present | the missing or incomplete generation |
| `release_lists_not_orphaned` | before | no list in `planned`, `built` or `checked` lacks a living release process (the data directory lock is held by a live process, or this run is a continuing `--resume`/`--update` ship) | the list and its intermediate result |
| `plugin_copies_match_list` | after | installed plugin copies equal the current release list in name, version and commit; the release-list fact `plugin_copy` says which rows need a copy, so git libraries need none, and a plugin in a `subdirectory` of a shared repository is compared like any other; a `subdirectory` row without the fact is a library; versions compare as PEP 440 versions | the copy, the missing copy, the extra list row or the missing `plugin_copy` fact |
| `no_bak_units` | after | no `*.bak*` file for a unit we declare or replace sits in the unit directory | the backup file |
| `plugin_copies_within_keep` | after | not more old plugin copies than the documented keep (installed plus two); report only, never delete | the plugin and the count |
| `registry_rows_have_folder` | before | every registry row's install folder exists | the row and the missing folder |
| `no_dropin_changes_execstart` | before | no drop-in of our units sets `ExecStart` | the drop-in file |
| `no_masked_unit` | before | no masked unit of ours (a link to `/dev/null`) | the unit |
| `one_core_data_folder` | before | one folder under `plugins/data` holds the core's environments (`venvs/`) | the folders |
| `current_moved_only_by_release` | after | the current generation's list is `live`, or `checked` while the release lock on the data directory is held — the link was moved by a release, not by hand | the generation and its result |
| `installed_copies_not_newer_than_list` | after | installed copies are not newer than the release list they run from | the copy and both versions |

The `before` stage holds the rules that must hold on any machine before a release starts,
including a machine that has never been released. The `after` stage holds the rules that judge
the release's own result — the new generation, its list, the services, the previous generation
and the plugin copies — so they run after the live check and cannot make a first release
impossible. Harmless leftovers (backup units, old plugin copies) are named there too: they never
hold a release.

The current generation is read through `venvs/current`; the installed versions come from the
site-packages metadata of that generation. The service rule uses the records stored in the
release list, or falls back to `systemd_service_record_discover`, reads running state with
`systemd_status_get` and the process command line through the existing `proc_ps_list`; a
scheduled service is checked by its timer and needs no persistent process. A healthy console
script may show `venvs/<stamp>/bin/python venvs/current/bin/<command>`; the stamp is current
only when it is the generation `venvs/current` resolves to. Units outside the
scope above are not read into the report, so a foreign product with its own `.venv` is silent.
The previous-generation check accepts a pre-list generation with the matching marker and
interpreter, because that is what rollback has to support. The plugin-copy rule reads the
Claude home's plugin registry through the same helper the release list uses. The release
list writes `plugin_copy` true for a plugin copy and false for a library or a subdirectory
member; a list without the fact still compares copies it has, and for a row with no installed
copy it stops and names the field the release must write.

## 6. Read-only and exact

Both modes are read-only. Repository mode uses `pyproject.toml`, requirements files, lock and
version files, service declarations, unit/script/settings files and local git tags. Machine
mode reads the runtime data directory, the Claude home, systemd state and `/proc`. Neither mode
uses the network. A rule does not guess a fact it cannot read exactly: a rule that needs an
input stops when it cannot read it. Several rules deliberately return no finding for an
absent or not-applicable input: no tags, not a git repository, no default branch or upstream,
no `plugin.json` or extension registration, or unreadable settings. The report always has one
row for every rule of that mode.

## 7. Known problems

* The legacy `venv/bin/python` fallback is allowed only in launcher scripts. A unit or setting
  that still names that wrapper is a stop, because the machine rule requires the declared
  runtime to use `venvs/current`.
* Machine mode depends on local systemd and `/proc`; when either cannot be read, the service
  rule stops instead of guessing the process environment.
* The changelog rule uses local git tags and recognizes only the repository's existing
  changelog/release convention. A repository that keeps no such convention gets no finding (the
  rule is still reported, silent), as required, rather than a guessed release-note location.
* A machine without a usable current release list gets one `current_generation_complete` stop;
  the five list-dependent rows carry `status: "wait"` and `waiting_for`, and are not stops of
  their own; the result remains `stop` because of the cause. Other machine rules still run
  and can stop too.
* A release list written before `plugin_copy` has no fact for a new library row. The rule keeps
  checking existing copies, then asks the release to write `plugin_copy` when a row has no
  installed copy to decide it from.

## 8. Tests and the rule table

Each rule has its own file in `src/clacoto/release_rule_/`: one rule, one
`def release_rule_<name>(context)`, with only the private helpers and constants it uses, and a
`release_rule_<name>_test.py` beside it keeping the old test function names. A rule file never
imports another rule. What several rules share lives in `release_rule_*` helper files, told apart from
rules by the pattern lists in `.lekalo14/release_rule.yaml`: `release_rule_base`
(findings, versions, module lookups), `release_rule_env`, `release_rule_service`,
`release_rule_service_live`, `release_rule_pins`, `release_rule_packages`,
`release_rule_generation` and `release_rule_api`, the last holding
`_LINT_API_LEVELS`, the table edited by hand on every API change. The old
`deploy_lint_repo` and `deploy_lint_machine` files are gone; `deploy_lint` keeps only the
public functions, the format, the command and the one table of rules in their present order
with their present stages: `(name, scope, stage, function, waits_for)`. The design pattern is
`release_rule` of kind `specification` in `.lekalo14/release_rule.yaml` and
`.lekalo14/design_patterns.yaml`. The old rule name is the report name, unchanged; the file is
the short noun phrase for it:

| Rule | File |
|---|---|
| `version_agrees` | `release_rule_versions` |
| `floors_cover_pins` | `release_rule_floors` |
| `git_pins_agree` | `release_rule_git_pins` |
| `core_pins_agree` | `release_rule_core_pins` |
| `declared_version_has_tag` | `release_rule_version_tag` |
| `script_names_unique` | `release_rule_script_names` |
| `entry_points_exist` | `release_rule_entry_points` |
| `top_modules_unique` | `release_rule_top_modules` |
| `release_tree_clean` | `release_rule_release_tree` |
| `min_api_level_agrees` | `release_rule_api_levels` |
| `services_declare_cleanly` | `release_rule_service_declarations` |
| `runtime_paths_only_current` | `release_rule_runtime_paths` |
| `unreleased_version_has_entry` | `release_rule_changelog_entry` |
| `packages_declare_checks_and_data` | `release_rule_package_declarations` |
| `rule_holders_exist` | `release_rule_holders` |
| `tests_started_uniformly` | `release_rule_test_commands` |
| `current_generation_complete` | `release_rule_current_generation` |
| `installed_versions_match_list` | `release_rule_installed_versions` |
| `services_run_current` | `release_rule_services_current` |
| `service_unit_installed` | `release_rule_service_units` |
| `service_active` | `release_rule_service_active` |
| `service_health_live` | `release_rule_service_health` |
| `service_runtime` | `release_rule_service_runtime` |
| `previous_generation_complete` | `release_rule_previous_generation` |
| `release_lists_not_orphaned` | `release_rule_release_lists` |
| `plugin_copies_match_list` | `release_rule_plugin_copies` |
| `no_bak_units` | `release_rule_bak_units` |
| `plugin_copies_within_keep` | `release_rule_plugin_keep` |
| `registry_rows_have_folder` | `release_rule_registry_rows` |
| `no_dropin_changes_execstart` | `release_rule_dropins` |
| `no_masked_unit` | `release_rule_masked_units` |
| `one_core_data_folder` | `release_rule_core_data_folder` |
| `current_moved_only_by_release` | `release_rule_current_moved` |
| `installed_copies_not_newer_than_list` | `release_rule_installed_copies` |

`deploy_lint_test.py` now holds only the table-wide tests (`test_every_rule_has_a_breaking_test`,
the stage filter and the two real-release tests); the shared fixtures live in
`release_rule_test_helpers.py`. `test_every_rule_has_a_breaking_test` asserts that the
rule-name set equals the `BREAKING` map and that each named test exists in its rule file, not
that every failure path of a rule has its own test. The two real-release tests use the
`deploy_ship_test_helpers.py` helpers (`_use_real_release_env`) to build a real generation, a
port service, a timer, two releases so `previous` exists, and a git library in the list; the
first asserts machine lint is `ok` with every machine rule decided, and the second starts from that
release for the old-generation and missing-fact stops. The shared file walk, git ref snapshot and
process command-line reader come from `clacoto_tools`. `deploy_ship_test.py` proves the repository
and machine lint rows run before the release and the `after` row after the live check;
`deploy_ship_audit_test.py` keeps the status tests. The old `deploy_ship --audit` flag is gone:
call `deploy_lint --machine`.

## 9. Adjacent

* `guide/deploy_ship.md` § 9 — adding/removing a package and the outside-`venvs/` note
* `tool/deploy_ship.md` — the release command and its `--status` flag, and its lint rows
* `rule/deploy.md` § 6, `rule/deploy_env.md` § 7, `guide/deploy_ship.md` § 12 — the rule ids and holders
* `rule/deploy.md` — the five release rules and the remaining gaps
* `rule/deploy_env.md` — the runtime environment and its legacy `venv/`
* `rule/pattern_service.md` — the service record shape and its own lint rules
* `rule/pattern_package_check.md` — package working checks and the old-reads-new data proof
* `rule/ecosystem_versioning.md` — version declarations consumed by the repository rules
* `tool/deploy_integrate.md` — bump and tag steps

<!-- docs_lint:synced — written by docs_lint, do not edit
page          01b1bea5
deploy_lint   05a17241
release_rule_api 6f179661  unverified
release_rule_api_levels e482ff81  unverified
release_rule_bak_units ba88ab45  unverified
release_rule_base 16b9aa06  unverified
release_rule_changelog_entry a26913a1  unverified
release_rule_core_data_folder acf4bf78  unverified
release_rule_core_pins 425b1adc  unverified
release_rule_current_generation a74688cd  unverified
release_rule_current_moved 491e11f2  unverified
release_rule_dropins aa5e3dac  unverified
release_rule_entry_points 936063b2  unverified
release_rule_env 1efb16c9  unverified
release_rule_floors c6a33f0d  unverified
release_rule_generation bbcdb89d  unverified
release_rule_git_pins b94750d2  unverified
release_rule_holders 2bab3323  unverified
release_rule_installed_copies 8807f107  unverified
release_rule_installed_versions fb39e68b  unverified
release_rule_masked_units 7de79d0a  unverified
release_rule_package_declarations b9bca5df  unverified
release_rule_packages fa323ffc  unverified
release_rule_pins 8017701d  unverified
release_rule_plugin_copies 99104561  unverified
release_rule_plugin_keep 74ba6bf8  unverified
release_rule_previous_generation d17b3809  unverified
release_rule_registry_rows e2cabb3b  unverified
release_rule_release_lists 1b8639ad  unverified
release_rule_release_tree 660f2868  unverified
release_rule_runtime_paths 46efd5d4  unverified
release_rule_script_names 41fa6f5e  unverified
release_rule_service d176b4e2  unverified
release_rule_service_active d8e1ba25  unverified
release_rule_service_declarations 566a62a9  unverified
release_rule_service_health bfdc1676  unverified
release_rule_service_live 3ba412b7  unverified
release_rule_service_runtime 780c4ddd  unverified
release_rule_service_units f8f0cf61  unverified
release_rule_services_current 39118167  unverified
release_rule_test_commands 86510623  unverified
release_rule_test_helpers ff1bb189  unverified
release_rule_top_modules faec98fb  unverified
release_rule_version_tag bcb8ae6b  unverified
release_rule_versions 66e34cc1  unverified
-->
