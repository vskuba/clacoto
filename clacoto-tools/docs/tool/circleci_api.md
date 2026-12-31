# CircleCI API — pipelines, workflows, jobs, and the live job log

> Walk the CircleCI v2 chain down to a job and read its full log through the v1.1 card, then turn a failed branch pipeline into the failing job and reason.

Search: circleci pipelines workflows jobs, read circleci job log, why circleci pipeline failed, failed job reason from log, circleci api traps

## 1. What it is for

`circleci_api` wraps the v2 API and the v1.1 job card. It lists pipelines, finds a pipeline by
branch or number, lists workflows and jobs, and reads the complete job log from the step output
URL. `circleci_blame` uses that log to name the failed scenario or test, or the build error,
for the latest pipeline of a branch.

The token comes from `CIRCLE_TOKEN` or `~/.config/circleci_token`. The slug is
`gh/<org>/<repo>` or is read from the current clone's git remote.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_api pipelines --slug gh/example/repo --branch dev
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_api jobs --slug gh/example/repo --branch dev
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_api job-log --job 3957 --tail 40
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_blame --slug gh/example/repo
```

`circleci_api` takes `--pipeline <uuid>` for workflows, `--workflow <uuid>` for jobs, `--number`
for a pipeline number, and `--step` to select the steps whose name contains the given substring.

## 3. Worked example

Diagnose a red branch without opening the CircleCI UI:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.circleci_.circleci_blame --slug gh/example/repo
```

The tool reads the last pipeline, follows its jobs, fetches the failed job log, and prints the
`Failed scenarios:` block for Behat or the `FAILURES!` section for PHPUnit. If none of those
markers is present, it prints the last log lines.

## 4. Known problems

- A workflow is addressed by the pipeline uuid, not its number. A number in that place returns
  a misleading "Invalid pipeline ID".
- A fresh pipeline's workflows can return 404 for seconds, and on an incident day for much
  longer. Treat it as a pending pipeline, not a broken endpoint.
- A rerun leaves the old workflow beside the new one under the same name. `circleci_api_latest_jobs`
  counts the newest, so a failure fixed by a rerun is not reported.
- The token is read-only. A POST such as a rerun returns 403; the module does not wrap reruns.
- CircleCI GraphQL does not expose the needed pipeline and job fields. Use REST here.
- A green CI answer means CI finished, not that production is alive.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bd656641
circleci_api  4e7aef42
circleci_blame eb41ded0
-->
