# Deploy Ship — the release command after a landing

> One command takes a landed repository to the live machine: push, release list, a new
> environment beside the active one, checks, the switch, plugin copies, package-declared
> services and the live check; a red post-switch check switches back.

Search: deploy_ship command and flags, release command report rows, ship profile keys, package service record, deploy_ship exit codes, deploy_ship failures

## 1. Purpose and commands

`deploy_ship` owns the release path after `deploy_integrate --land`. It reads git, the release
list and `venvs/current`; it does not remember a step number. One flock in the runtime data
directory keeps releases one at a time, while different repositories may land in parallel.

```bash
cct deploy_.deploy_ship <repo> [<branch> ...] --check
cct deploy_.deploy_ship <repo> <branch> [<branch> ...] [--push] [--dry-run]
cct deploy_.deploy_ship <repo> --resume [--push] [--pins]
cct deploy_.deploy_ship <repo> --update [--dry-run]
cct deploy_.deploy_ship --status <repo>
```

`--check` does everything up to the switch on a copy and leaves a mark; a release with `--push` or
`--resume` starts only with the mark of exactly this state ([pipeline.md](pipeline.md)): the row
`checked` before the landing, `landed` after it.
`--push` is explicit: without it the run stops after the landing and prints the command that
continues. `--resume` continues an already landed branch; `--update` skips landing and push and
uses the installed plugin copies. `--dry-run` prints commands and changes nothing. `--status` is read-only. `--pins`
prepares consumer pin-bump worktree branches after the release, never lands or pushes them.
`deploy_lint --machine` is the read-only machine release audit.

The command is split by job: `deploy_ship` owns the order, report and exit codes;
`deploy_ship_release` discovers packages, versions, stamp and states; `pipeline_switch` and
its `pipeline_step_*` modules run the list, build, check, switch, restart, live check, publish,
cleanup and rollback steps; `deploy_service`, `deploy_service_snapshot`, `deploy_service_live` and `deploy_service_apply` hold
the service records, snapshots, live checks and unit application; `deploy_addon_tokens` gives the
installed add-ons their API token files on the switch and rollback (a removed one loses its token and jobs); `deploy_addon_jobs` discovers the jobs packages declare in `clacoto.jobs` after the switch, registers them through the API with the new generation, and removes release-declared jobs no longer declared; `deploy_package_checks` runs the
package-declared working checks and the old-reads-new data proof in temporary homes;
`deploy_ship_pins` prepares consumer pins; `deploy_ship_joint` prepares the core and the plugin commits of one joint release and its prepared record; `deploy_ship_joint_release` pushes and releases that record; `deploy_ship_audit` implements `--status`. The machine release rules are invoked as
`deploy_lint --machine`.
The shared command, git, timeout,
log and profile-token mechanics live once in `deploy_integrate`, the shared helper module used by the landing loop and
the ship modules; the synthetic-repo and fake-tool fixtures for those modules' tests live in
`deploy_ship_test_helpers`.

## 2. Step rows

The report is one table row per step with `step`, `result`, `seconds` and `reason`; a failed row
carries its detail, and the run reports the log path separately (`log`, not a row field). A run
returns non-zero on the first failed step. The step order and what stops each step are in [the guide's step table](../guide/deploy_ship.md#3-the-release-steps);
this page does not repeat that table. Before the release list is prepared `deploy_lint` runs
**all repository rules** (so `release_tree_clean` and tags hold this release) `pattern_lock`
holds the rules of `.lekalo14` against the commit this machine runs, and `machine_lint`
runs the machine `before` rules; a stop there means the release never starts. After the live
check and publish `machine_lint_after` runs the machine `after` rules: the release is already
live, so a stop is reported by rule name in the result and does not roll it back.

The release list is built from the repository's core and tools member, every installed Python
extension from the plugin registry (enabled or not), and git libraries those packages declare.
Third-party versions come from the packages' pinned exports and are resolved once for the whole
list; an incompatible pair stops before any build and names both demands. A package absent from
the list is absent from the new environment: the builder carries nothing over.

When the shipped repository is a library (not a plugin: the core is one, and the pins of its
extensions never hold it back) and an installed package of the environment pins it at
a revision other than the one being shipped, the release publishes the library only: push, tag
and all the checks still run, while build, switch and restart are skipped. A library nobody pins,
and a package that is not a library, release as before. The green run ends with one plain line
naming the consumer and the pinned revision, and saying that the release of that consumer brings
the library live; the consumer's own release takes the library revision it pins.

The release builder and switch behind `build` and `switch` are
`scripts/claude_plugin/claude_plugin_venv.py` (`claude_plugin_venv`): it builds a new generation
beside `current`, refuses an unfinished or red generation, and lets session start accept that
generation as current without rebuilding it.

The same tool runs the update path without landing or push; the first installation uses the
same `--update` path once the plugin copies are installed. `--dry-run` performs the discovery and
range checks without writing the list or starting a build; it parses `service_/service.py` from the
checkouts and prints planned unit writes, replacements, removals and restarts, or reports an
unreadable record. A range error names the repository that must be released first when a floor is
higher than the release list, before anything is built.

**The lock, closed or open.** The setting `release.lost_rules` is `stop` (the default) or `show`. While
it is `show`, a lost rule of `.lekalo14` is printed in the report and the release goes on, for the time
while the architecture still changes. The compared commit stays the last one released under the closed
lock (`pattern_lock/<repo>` in the runtime data directory), so after `stop` everything lost meanwhile is
asked about at once. A file that breaks a rule stops in both modes.

## 3. Profile keys and service records

The profile is `<repo>/.clacoto/dsh.json`. `{python}` in a command is the release environment
interpreter; `{repo}`, `{worktree}` and `{layer_src}` keep their profile meanings.

| Key | Shape | Meaning |
|---|---|---|
| `ship_build_timeout` | seconds | ceiling for one build (default 1800) |
| `ship_service_timeout` | seconds | release health deadline for spare-port and live checks and timeout of service discovery and snapshot calls (default 30); `wait_s` is only systemd `RestartSec` |
| `ship_check_timeout` | seconds | ceiling for the new-environment probe, the installed-launcher check and package declaration discovery (default 10); each check or data record carries its own `timeout` (default 5) |
| `ship_switch_timeout` | seconds | deadline for the `current` switch; a switch that finished late rolls back (default 30) |
| `ship_publish_timeout` | seconds | limit for each `claude plugin` command that updates the plugin copies; a command over it is stopped (default 300) |
| `identity_email` | email string | when set, every pushed commit must match this author and committer email |
| `identity_name` | name string | when set with `identity_email`, the author and committer name must match too |

There are no profile keys for the commands a service or package check starts: a service record
names its command, and each check or data record carries its own `timeout`. A package
that owns a service declares it as a record in its `service_/service.py` module, registered as
entry point group `clacoto.services` with value `<package>.service_.service:SERVICES`, and read by
`systemd_service_record_discover` (`clacoto_tools/systemd_/systemd_service_record.py`). A record
names the unit, the command that starts it on a port, the health check, how long to wait, whether
`may_restart` permits a restart, its schedule and environment. A `service_/service.py` that registers no such entry point is skipped by the release.

A package's jobs live in `job_/job.py` as `JOBS` of `JobRecord` objects under entry point
`clacoto.jobs` with value `<package>.job_.job:JOBS`. The `deploy_addon_jobs` step runs after the
switch: when add-on token files are present and the new generation's API answers its health
endpoint within 15 s, it asks that environment for its records and registers each job with the
owner's token and the `declared` marker. The stored command keeps
`<runtime data dir>/venvs/current/bin/<script>` unresolved. The step then reads the owner's job
list and drops `declared` entries the add-on stopped declaring; jobs created by hand stay. A
failed registration or cleanup is soft: release output gets a line and the journal one `bad`
event with the add-on, the job and the reason.

Before the switch, the release runs the launcher of each installed plugin copy from the new environment and requires it to answer, starts each service with a nonzero `port` from the NEW
environment on a spare port, asks `/health` and compares the returned version with the version
in the release list, retrying until the release deadline; a wrong name or version may still turn
right before the deadline, so the last answer is reported only when time is over. It snapshots
every unit it may write, stop or remove into the release list. A package whose records cannot be
read stops the release before the switch. After the switch it removes obsolete and `replaces`
units with their records, installs whatever unit text changed, and for a modified timer runs
`restart <name>.timer` without starting the scheduled job. Every non-scheduled `may_restart`
service is restarted whether running or stopped, comparing systemd `MainPID` and
`ExecMainStartTimestampMonotonic`; an unchanged process is an error. The live check asks `/health` only for a service with a nonzero `port` and no schedule,
checks that the active unit has a real main PID and its listening socket belongs to that
process tree when `/proc` and the owner list are readable, checks scheduled services by timer
and `ExecStart`, or checks the same main PID over two reads one second apart for a service
without port and schedule. A red answer rolls back to the stored snapshot, restoring old unit
text or absence, enabled and active state without asking the old environment for records. The
guide's step 8 publishes the copies at the end; a publish failure is finished by `--resume`
alone, with no rollback. A repeated release after a red one, or an interrupted run that stopped
before the switch, takes a new snapshot; only a run interrupted after the switch keeps its
stored snapshot. A service with `may_restart` false and a health port that still
answers from the old version is reported `still old`, not red; a service without a port is
checked only for activity and PID. `after_release` text is printed as `next:` and never
executed.

## 4. Several packages in one release

A joint release carries the core and one or more plugins of a shared repository through one
check, one switch and one restart. The command names the core, its branches and every plugin
with an optional branch:

```bash
cct deploy_.deploy_ship <core> <branch> --with <plugin>[:<branch>] --with ... --check
cct deploy_.deploy_ship <core> <branch> --with <plugin>[:<branch>] --with ... --push
cct deploy_.deploy_ship <core> <branch> --with <plugin>[:<branch>] --with ... --resume
```

`deploy_ship_joint_prepare` prepares both commits: the core version commit from origin's
default branch, then one shared-repository commit per named plugin with the new core pin,
floor and lock. The prepared commits stay on local `refs/clacoto/release/<name>` refs and in
a record under `joint/` of the runtime data directory; tags are created only at release.
`pipeline_joint_prepare_check` runs the core checks (dependents skip the released plugins), each
plugin's checks against the prepared core commit, and one installation environment carrying
every package; the branches run side by side up to `release.joint_workers`. Both
repositories get a check mark with the exact prepared commits.

At release `deploy_ship_joint_release` accepts only the checked state: both origin default
branches still at their bases, the prepared refs and worktrees still at the recorded commits,
and the live version unchanged. It creates the release tags and pushes the core first and
the shared repository second, each atomically with its tags; then it runs the ordinary
switch pipeline once with the joint release list, one build, one check, one switch, one
restart and one live check. Publish goes through every installed plugin copy in a loop
(`pipeline_joint_publish`), naming the copies still old if one fails. `--resume` finishes
only what is missing after any step, including a core pushed without the plugins or one
plugin copy still old on resume. Without `--with` the single-release behaviour is unchanged.

## 5. Exit codes

| Code | Meaning |
|---|---|
| 0 | every step succeeded, a step was skipped with a successful run (`--dry-run`, a missing `--push`), or a live release carries an `after` rule note |
| 1 | a step failed or a pre-release lint stopped, or `--status` reported a red state |
| 2 | command-line usage error: missing repository, branches with `--update` or `--resume`, unknown option |

A failed release before the switch leaves the previous `current` active. If restart or live
check fails after the switch, the previous generation becomes current again, restartable
services restart, and the failed environment and its log stay; the release is marked
`rolled_back`. A publish failure does not roll back: the machine runs the new release, the list
stays `checked`, and `--resume` finishes the publish. After a green release the previous
environment always stays, also one older than release lists; it is the way back.

## 6. Known problems

* **A new package is missing from the environment.** Check that the extension is installed in
  the plugin registry and has a `pyproject.toml`; official plugins without Python metadata are
  not ecosystem packages. The list lives beside the environments, not in the public repository.
* **The release refuses before the build with incompatible demands.** Two packages pin different
  exact versions of one third-party distribution; fix one declaration and run again. The error
  names both packages and both demands.
* **The build left a directory behind after a kill.** The next run removes only its own target
  generation before building; a failed build never changes `current`.
* **The command is interrupted after the switch.** Run it again with `--resume`; the state is
  read from the release list and the `current` link, not from a step counter.
* **The plugin copy is newer than the environment after a rollback.** That is expected: the
  launcher works with the previous environment, and the plugin copy is not downgraded.
* **`--push` is missing.** The run lands and prints the next command; rerun with `--resume
  --push` when the push is intended.
* **A service is not restarted.** It is either not declared by any package, or its record has
  `may_restart` false; the report names it as still old.
* **The live check is red after a release.** The release has already rolled back; read the failed
  environment and its log, fix the cause, then land and release again. Never edit `venvs/current`
  by hand.
* **A machine `after` rule stopped after a live release.** The release remains live and the
  result names each stopped rule; run `deploy_lint --machine --stage after` to read the facts
  and fix the machine before the next release. The `before` rows would not have let that release
  start.
* **The publish step stopped at its limit** (reason `publish_timeout`). The `claude plugin` command
  did not answer in `ship_publish_timeout` seconds and was stopped; the release itself is live. A
  slow command that finished is no fault. Run `--resume`: it only publishes.
* **The library was pushed but did not switch.** An installed consumer still pins the previous
  library revision. The run is green and names the consumer and its pin; release the consumer so
  its own release takes the library revision it pins and brings the library live.

## 7. Related

* `guide/deploy_ship.md` — the release job, first installation, update and rollback; its § 3 is
  the one step table.
* `rule/deploy.md` — the release rules and the remaining gaps; `rule/deploy_env.md` — environments.
* `tool/pipeline.md` — the check before a release and its steps.
* `tool/deploy_integrate.md` — the landing loop; `tool/deploy_precheck.md` — pre-flight checks.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          79c4dd4c
checks        02d169cd
data          ab850fb4
deploy_addon_jobs b89eff47  unverified
deploy_addon_tokens 07a37a6c  unverified
deploy_package_checks be4ae629
deploy_service a9224da6  unverified
deploy_service_apply a7158e8f  unverified
deploy_service_live de2e0589  unverified
deploy_service_snapshot 5dd74920  unverified
deploy_ship   c5cda5b4
deploy_ship_audit 21b5c1a8
deploy_ship_joint 839ae587  unverified
deploy_ship_joint_release 1245a60b  unverified
deploy_ship_pins b1f9916d
deploy_ship_release 5498fd7d
deploy_ship_test_helpers e07a78c3
-->
