# Deploy Batch — several branches, one suite run

> The planning half of batch landing: branch groups, the bisect of a red set, the docs-only fast
> lane. Pure decisions — `deploy_.deploy_integrate` executes the plan; nothing here mutates a
> repository.

Search: land several branches at once, one test run for many branches, bisect which branch broke the
batch, branch skipped from a batch, docs only branch skips the suite

    cct deploy_.deploy_batch <branch1> <branch2> ...   # the grouping of a repo at cwd
    cct deploy_.deploy_integrate <repo> <branch1> <branch2> ... [--batch] [--land]   # the batch itself

## 1. Purpose and commands

What makes a batch: several branches of one repository, landed in one cycle with one test run.
```bash
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_batch <branch1> <branch2> …   # in landing order
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_batch --repo <path> --base <ref> <ref>   # explicit repo and base
```
## 2. Which refs make a batch

`deploy_integrate <repo> <branch1> <branch2> ... --land` runs the whole set as ONE batch —
the flag `--batch` forces it for a single ref, `--no-batch` keeps the flat sequence. Two or
more **local branch** refs engage the batch automatically; a commit-sha list keeps the
single-run loop, and a single branch behaves as without the flag. A batch pays for the suite
once instead of once per branch.

`deploy_batch_groups` returns the requested refs as GROUPS in the caller's order: a local
branch becomes its commits ahead of the default (oldest first), a bare sha is a group of one.
The batch picks group by group, so one stale branch costs its own row, not the whole run.

## 3. One cycle

All branches are picked in the given order onto the scratch branch, then precheck, lint, the
FULL suite and the smoke run ONCE over the combined tree; on green all branches land together
with one version bump (`bump` runs after the landing, unchanged).

## 4. A conflicting branch is skipped, not fatal

A pick that the automatic rules cannot resolve aborts, the branch goes to `skipped` with its
full conflict report, and the rest continue. The run ends red (nothing about a real clash is
silent), but the green branches still land.

## 5. A red suite bisects

The set halves (`deploy_.deploy_batch.deploy_batch_bisect`) — a binary search over the prefixes (log n runs) finds
the largest green prefix, then every remaining group is tried alone against it. The green set
is rebuilt on the branch (no second suite — the rebuild repeats the picks and the counters pass
only), lands, and bumps once; the culprit branches are named in the report and in `culprits`.
Every extra cycle is a `bisect-run` row; the header line counts them
(`batch: N run(s), S skipped, C culprit(s)`), `runs` carries the number for the journal.

## 6. The batch never takes the fast lane

The full suite over the combined tree is exactly what the batch is for — the interaction
between branches is what the batch is testing — so the fast selection
(`tool/deploy_integrate.md` § 3) is skipped, and the run is marked for the sandbox full-suite
slots. `deploy_batch_docs_only` is the fast lane's eligibility test for single-branch lands:
true when every touched path is documentation or a non-code asset.

## 7. Known problems

* A red suite costs one bisect run per suspected branch — a batch is cheap only while it is green.
* The batch takes no fast lane (§ 6): the cycle is longer than a single landing's.

## 8. Adjacent

* `tool/deploy_integrate.md` — the loop that runs the plan; `tool/deploy_counters.md` — the counters commit
* `rule/deploy.md` — why releases of one repository never run in parallel

<!-- docs_lint:synced — written by docs_lint, do not edit
page          084cbe3f
deploy_batch  cabb8b98  unverified
-->
