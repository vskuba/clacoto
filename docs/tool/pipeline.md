# Pipeline — the check that a release passes, before the release

> One command does on a copy everything a release does before the switch, both halves at once,
> and names every failure. Only a state with its mark is released.

Search: check a release before releasing, release switch pipeline, release pipeline steps, add a release step, release mark

## 1. Purpose and command

A release that fails half way costs a person's time. This check runs the whole way before it.

```bash
cct deploy_.deploy_ship <repo> <branch> --check    # a branch that is not landed yet
cct deploy_.deploy_ship <repo> --check             # the landed default branch
```

It ends with `CHECKED: this state may be released` (exit 0) or `NOT READY:` with the failures of both
halves (exit 1). Nothing is landed, pushed, switched or restarted, and the live data are only read.

## 2. Steps

| Half | Step | What it does |
|---|---|---|
| landing | `pipeline_landing`, `PIPELINE_LANDING_STEPS` | the landing list: refs, worktree, pick, counters, checks, neighbours, identity, land, bump, verdict |
| landing | `refs`, `pipeline_step_refs` | expand refs to commits and refuse merge commits |
| landing | `worktree`, `pipeline_step_worktree` | reuse or create the stable integration worktree and align its scratch |
| landing | `pick`, `pipeline_step_pick` | cherry-pick the resolved commits onto the integration branch |
| landing | `counters`, `pipeline_step_counters` | the drift pass after the picks: counters, generated docs, goldens |
| landing | `checks`, `pipeline_step_checks` | the profile checks in the worktree: precheck, lint, test, smoke |
| landing | `dependent`, `pipeline_step_dependent` | extension tests against the integrated base |
| landing | `downstream`, `pipeline_step_downstream` | the profile's downstream suites against the candidate build |
| landing | `identity`, `pipeline_step_identity` | every new commit's author and committer match the profile |
| landing | `land`, `pipeline_step_land` | fast-forward the default branch of the main checkout, when safe |
| landing | `bump`, `pipeline_step_bump` | the post-land patch bump, bump commit and local tag |
| landing | `verdict`, `pipeline_step_verdict` | keep "this commit is checked" for the landed commit |
| landing | `landing`, `pipeline_step_landing` | the whole `deploy_integrate` without `--land`: merge, rules, tests, neighbours, commit author |
| installation | `lock`, `pipeline_step_lock` | `lekalo14` against the live commit; a lost rule is a question to a person, shown with its command |
| installation | `versions`, `pipeline_step_versions` | the live release list with this state in it: ranges and pins fit together |
| installation | `environment`, `pipeline_step_environment` | the environment, really built in a temporary folder |
| installation | `services`, `pipeline_step_services` | its services answer on spare ports, the hook launcher finds it, no drop-in replaces a command |
| installation | `data`, `pipeline_step_data` | the commands of every package work, the live version reads the data the new one writes |
| switch | `list`, `pipeline_step_manifest` | prepare the release list and the skip, resume, dry-run and pinned decisions |
| switch | `build`, `pipeline_step_builder` | build the new release environment beside the current one |
| switch | `check`, `pipeline_step_checker` | check the new environment, launchers, package commands and service snapshot |
| switch | `switch`, `pipeline_step_switch` | point `current` at the new release generation |
| switch | `restart`, `pipeline_step_restart` | apply the stored service records and restart the services allowed to restart |
| switch | `live`, `pipeline_step_live` | probe the live environment and service health after restart |
| switch | `publish`, `pipeline_step_publish` | update the installed plugin copies after the machine runs the new release |
| switch | `rollback`, `pipeline_step_rollback` | switch back to the previous generation and restore the saved service units |
| switch | `cleanup`, `pipeline_step_cleanup` | the old plugin environments after a green release |
| switch | `pipeline_switch`, `PipelineSwitch` | run the switch list under the release lock and make the one rollback decision |
| switch | `pipeline_switch_time`, `time` | the clock the switch pipeline and its steps share |

The halves are the branches of `pipeline_run`: a failed step ends its own branch only. When the landing
settles a conflict, its result is another state than the plain picks, and the installation is checked
again on that result. A library that an installed package pins, and a machine with nothing installed,
have no installation of their own; the steps say so.

A joint release (`pipeline_joint`, `pipeline_joint_check`) replaces the landing branch for its
checked state: the core is checked at its prepared commit with dependents skipping the released
plugins, and each plugin of the shared repository is checked in its prepared worktree against
that core commit. The installation branch builds one environment carrying every prepared
package; the branches run together, limited by `release.joint_workers`.

## 3. The mark

`pipeline_mark` keeps one JSON per repository in `checked/` of the runtime data directory: the tree of
the checked files, the default branch and the branches at that moment, and the live release. The release
asks `pipeline_mark_fault`:

| Said | Do |
|---|---|
| this state was never checked | run `--check` |
| the branch changed / the default branch moved after the check | run `--check` again |
| changed after the check: names | a neighbour the tests ran with, or the installed `libraries`: run `--check` again |
| another release went live after the check | run `--check` again: only the installation is repeated |
| the landed state is not the checked one | run `--check` without a branch |

**The release repeats no test.** When the landing gives exactly the checked tree, its checks and the tests
of the neighbours are skipped (row `checks` of the landing); any other tree is checked as usual.

The tree is compared, not the commit: a landing picks commits anew and adds the version commit.

## 4. A new step

1. A file `pipeline_step_<name>.py` with `pipeline_step_<name>(run) -> str`: return one line for the
   report, raise `PipelineStop` to say no, with an optional reason code for the row; raise
   `PipelineSkip` with a reason and a line when the branch does not need the step, and the branch goes on.
2. One line in `PIPELINE_RELEASE_STEPS` of `pipeline_release` for the check, or in
   `PIPELINE_SWITCH_STEPS` of `pipeline_switch` for the release: its name, branch and function.

What the steps share stands in `PipelineRelease` for the check and `PipelineSwitch` for the release;
a step writes only its own fields. The design pattern `pipeline` of `.lekalo14/design_patterns.yaml`
keeps the shape of the files.

## 5. Known problems

* The restart of the live services, the network and the memory at the moment of the release cannot be
  checked before; `deploy_ship` goes back to the former version when a service does not answer.
* The environment is built twice, by the check and by the release: the version commit of the landing
  is part of what is installed.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d2f38667
pipeline      4adf0aca  unverified
pipeline_joint 8f6a0e6f  unverified
pipeline_landing d849718a  unverified
pipeline_mark 49c9afec  unverified
pipeline_release 7d806cb8  unverified
pipeline_step_builder 54abce3b  unverified
pipeline_step_bump 01db2e54  unverified
pipeline_step_checker 2f245c9e  unverified
pipeline_step_checks 5285bb9a  unverified
pipeline_step_cleanup eabf0899  unverified
pipeline_step_counters 612c042b  unverified
pipeline_step_data 15ff701d  unverified
pipeline_step_dependent 4c56249e  unverified
pipeline_step_downstream 3203ac79  unverified
pipeline_step_environment 706e8f30  unverified
pipeline_step_identity 08a2af9d  unverified
pipeline_step_land 9b757e6c  unverified
pipeline_step_landing f65303d1  unverified
pipeline_step_live 64ed1b5b  unverified
pipeline_step_lock 60d71df8  unverified
pipeline_step_manifest 4b72f216  unverified
pipeline_step_pick c7dbfe9a  unverified
pipeline_step_publish aa702ffc  unverified
pipeline_step_refs d5e15bf2  unverified
pipeline_step_restart facfe664  unverified
pipeline_step_rollback c8285730  unverified
pipeline_step_services 2af8173b  unverified
pipeline_step_switch 3052faaa  unverified
pipeline_step_verdict 5b8b5646  unverified
pipeline_step_versions b7f1dbd8  unverified
pipeline_step_worktree 66c16730  unverified
pipeline_switch 62da07ab  unverified
pipeline_switch_time b5d79b1d  unverified
-->
