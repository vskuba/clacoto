# Sentry API — organization region, issues, tags, events, and counters

> Query a Sentry organization without guessing endpoints: the region is resolved first, then issue cards, tags, latest events, and event counts.

Search: sentry organization region endpoint, list sentry issues, sentry issue tags and latest event, sentry event counters by release, resolve sentry issue

## 1. What it is for

`sentry_api` is a small v0 API client. `sentry_api_region` finds the organization's region and
caches it, so calls do not go to a foreign `sentry.io` host. The module lists projects, finds
an issue by short id, prints top issues, tags, the latest event, and event counters, and can
resolve an issue.

The token comes from `SENTRY_API_TOKEN` (or the variable named by `--token-env`) or
`~/.config/sentry_token`. The organization and project are always arguments; the module knows
no project of its own.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sentry_.sentry_api projects --org example
PYTHONPATH=clacoto-tools python -m clacoto_tools.sentry_.sentry_api top --org example --project -1 --period 24h --limit 15
PYTHONPATH=clacoto-tools python -m clacoto_tools.sentry_.sentry_api issue EXAMPLE-123 --org example --tags --latest
PYTHONPATH=clacoto-tools python -m clacoto_tools.sentry_.sentry_api counts --org example --project 42 --start 2026-01-01T00:00:00Z --end 2026-01-02T00:00:00Z
PYTHONPATH=clacoto-tools python -m clacoto_tools.sentry_.sentry_api resolve EXAMPLE-123 --org example --in-release v1.2.3
```

`top` accepts `--project -1` for all projects. `counts` uses Discover and returns accepted
events only. `resolve` needs a token with `event:write`.

## 3. Worked example

Find the top unresolved issues of an organization, then inspect the latest event of one:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sentry_.sentry_api top --org example --project -1 --period 72h --limit 5
PYTHONPATH=clacoto-tools python -m clacoto_tools.sentry_.sentry_api issue EXAMPLE-123 --org example --latest
```

The first call prints the issue short ids and counts. The second prints the exception frames;
add `--tags` to print the issue's tag values too, which is enough to decide whether the issue
belongs to this release.

## 4. Known problems

- An organization lives in one region. A token that sees nothing on the default host may simply
  belong to another region; `sentry_api_region` handles that lookup, but the token must still
  have access to the organization.
- A read-only token receives 403 on resolve. The module names the missing `event:write` scope
  instead of returning a bare error.
- Discover counts accepted events only. Rate-limited events are not stored and do not appear in
  `counts`.
- Issue short ids are project-scoped. A wrong organization finds no issue and the lookup raises
  `RuntimeError`, not a different issue.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          02301d58
sentry_api    d78841f1
-->
