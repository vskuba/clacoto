# CircleCI release — next tag, annotated tag, hold wait, and a multi-branch board

> Ship a tag release up to manual approval, wait for one branch or a board of branches, and read the job timeline after the fact.

Search: circleci tag release, next semver tag on origin master, wait for tag pipeline hold, circleci branch board, release job timeline

## 1. What it is for

Three modules cover releases and waiting. `circleci_release` computes the next semver tag, creates
an annotated tag on `origin/master`, pushes it, and waits for the tag pipeline to reach `hold`,
`success`, or `failed`. It also prints one line per job with UTC start and stop times.
`circleci_watch` waits for one branch or returns one probe snapshot. `circleci_board` watches
several repository and branch targets at once and treats manual approval as a final `hold`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_release next --repo /srv/repo
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_release ship --repo /srv/repo
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_release wait --repo /srv/repo --tag v1.2.3
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_watch --slug gh/example/repo --probe
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_board --repos repo --branches dev,staging --wait
```

`circleci_release wait` accepts `--until hold|done` and `--timeout`. `circleci_watch --probe`
returns 0 for success, 3 for running or queued, 4 for failed. `circleci_board` accepts
`--timeout`, `--interval`, and `--json`.

## 3. Worked example

Prepare a release and stop at the approval check:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_release next --repo /srv/repo
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_release ship --repo /srv/repo
```

`next` prints the next tag from origin tags. `ship` creates the annotated tag on `origin/master`,
pushes it, and polls until the pipeline is on hold, succeeds, or fails. The approval button stays
manual.

## 4. Known problems

- The tag is created on `origin/master`, not on the local head. `circleci_release_tag` runs
  `git fetch origin --tags` itself before reading the ref, so a clone missing the commit object
  is updated without a manual fetch.
- A workflow in `on_hold` is not hung. `circleci_release` reports `hold`; `circleci_board` treats
  it as final. `circleci_watch` alone may wait until timeout.
- `deployed_at` is the stop of the deploy job, not the moment production became healthy. Check
  deployment readiness separately.
- A 404 on a just-pushed tag can be API lag; the wait keeps polling until its timeout.
- Exit codes are verdicts: 0 success, 5 hold, 4 failed, 3 timeout, 2 refusal, 1 missing
  `--tag` or `--pipeline`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f3b48377
circleci_board adde8893
circleci_release ed39b1cb
circleci_watch d9f936a1
-->
