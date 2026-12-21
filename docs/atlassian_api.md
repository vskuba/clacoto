# Atlassian Cloud — Jira and Confluence from the terminal

> A task, JQL search, a comment, task branches from the "Development" panel
> (`clacoto_tools/jira_/jira_api.py`); a page, a tree, a space export, CQL
> (`clacoto_tools/confluence_/confluence_api.py`). One site, one token, one requester —
> `jira_api_request(..., product=…)`.

## Keys

The project's `.env.local` (or the process environment):

| Key | What |
|---|---|
| `JIRA_URL` | `https://<site>.atlassian.net` — shared by Jira and Confluence |
| `JIRA_EMAIL`, `JIRA_API_TOKEN` | basic auth; the token — id.atlassian.com → Security → API tokens |
| `JIRA_KEY_ALIASES` | `CORE:CORE2,…` — key prefix in branches → to Jira (project knowledge, absent from the layer) |
| `JIRA_FORWARD_STATUSES` | `Code Review,Developer Verification,…` — the "forward" order for `move` when workflow edges cannot be read |

## Commands

```bash
python3 -m clacoto_tools.jira_.jira_api issue CORE-1637
python3 -m clacoto_tools.jira_.jira_api issue-text CORE-1637        # header, description, comments as readable text
python3 -m clacoto_tools.jira_.jira_api branches CORE-1632 --owner AcmeCorp --prefix acme-
python3 -m clacoto_tools.jira_.jira_api branches CORE-1632 --gaps  # reached dev/staging, but not master yet
python3 -m clacoto_tools.jira_.jira_api search 'assignee = currentUser() AND statusCategory != Done'
python3 -m clacoto_tools.jira_.jira_api comment KEY-1 'text'            # publication — only on request
python3 -m clacoto_tools.jira_.jira_api comment KEY-1 'Report: [^report.pdf]' --append 256359 --attach report.pdf
#   append paragraphs to the end of comment 256359, without touching its body (images, lists);
#   `[^file]` — a download link for an attached file, `--edit ID` — the other way round,
#   replace the text entirely (the flags are mutually exclusive)
python3 -m clacoto_tools.jira_.jira_api prod-pushed APP-1 APP-2         # "@QA I pushed to Prod" for the release tasks (publication!)
python3 -m clacoto_tools.jira_.jira_api prod-pushed APP-1 --dry         # whom it would mention and what it would publish, without publishing
python3 -m clacoto_tools.jira_.jira_api prod-pushed APP-1 --mention ID  # whom to mention if no QA was found
python3 -m clacoto_tools.jira_.jira_api transitions APP-1761             # current status and available transitions (name → target)
python3 -m clacoto_tools.jira_.jira_api move APP-1761 "Ready for QA" --field "Deployment plan=No" --field Migrations=No --time-spent 4h
#   move to a status — adjacent or via intermediate ones (publication!)
python3 -m clacoto_tools.confluence_.confluence_api page <link or id>
python3 -m clacoto_tools.confluence_.confluence_api tree ABC
python3 -m clacoto_tools.confluence_.confluence_api export ABC /tmp/abc  # <id>.md + index.tsv
python3 -m clacoto_tools.confluence_.confluence_api search 'space = ABC AND text ~ "payout"'
```

## Pitfalls

- ⚠⚠ **A scoped token on the direct address gives `401 Client must be authenticated`**,
  as if the password were wrong. Only the gateway `api.atlassian.com/ex/<product>/<cloudId>` works;
  `jira_api_request` goes there on its own upon 401. `scope does not match` — the token
  is valid, product scopes were not granted.
- ⚠ No task and no permissions — **the same 404**. First the key (`JIRA_KEY_ALIASES`).
- Jira search — `POST rest/api/3/search/jql` (the old `/search` — 410), cursor `nextPageToken`.
- Jira texts — ADF (a JSON tree), Confluence — storage XHTML with `ac:` macros;
  both modules convert to text themselves.
- **`comment --edit` rewrites the comment entirely** — ADF is built from scratch, the former
  body (images, lists) is lost. To append — `--append`: GET `…/comment/<id>`, paragraphs are
  appended to the nodes, PUT back; with `--attach` the file is attached, and `[^file]` in the text —
  a link to its download URL (`content` of the attach response), `!file!` — an image.
- Confluence: a space in the API — a numeric id, not a key; CQL only in v1 `rest/api/search`.
- **`prod-pushed` without a mention does not publish**: QA — the author of the last transition to
  "QA Verified" from `…/changelog`, some status-change records have no `author` — skip them,
  do not read directly (an ad-hoc script fell with KeyError); otherwise the reporter,
  if they are not the token owner. For one release key no QA was found — nothing is published,
  rerun with `--mention <accountId>`.
- **Task branches (`branches`) — the dev-status API, not a task field**: id from
  `rest/api/3/issue/<key>?fields=summary`, then `rest/dev-status/latest/issue/summary`
  and `…/detail`. `applicationType` is **not** "GitHub" — it is taken from the summary
  (`pullrequest.byInstanceType`), for Acme it is `oAuth-com.github.integration.production`,
  and with plain "GitHub" the panel is empty. A branch may have reached dev/staging via a service PR
  `<name>-dev`/`<name>-staging` — it counts as the same task branch (CORE2-1632);
  `--gaps` looks for what was merged into dev/staging but not into master yet.
- **The way to the needed status is not always adjacent** (APP-1761: Task from In Progress to Ready
  for QA — only via Code Review → Developer Verification; Bug — directly). `move`
  builds the path itself: edges from `workflow/search` (needs Read workflow, without it — a greedy
  step forward by `JIRA_FORWARD_STATUSES`/status category), it does not cross rollback statuses (Backlog,
  Ready for Dev, Dev Paused, Reopened). Before every POST the required transition
  fields are checked against `transitions?expand=transitions.fields` — if missing,
  you get a `RuntimeError` with a list of "Name" (customfield_…), not a `400 Field … is
  required` from Jira; a plain string into an ADF text field is wrapped automatically.