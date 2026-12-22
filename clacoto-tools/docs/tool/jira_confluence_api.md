# Atlassian Cloud — Jira and Confluence from the terminal

> One site, one token, one requester for Jira issues, JQL search, comments, branches, and Confluence pages, trees, exports, and CQL.

Search: jira issue from terminal, jql search and comment, jira branches development panel, confluence page tree export, confluence cql search, atlassian api token scope

## 1. What it is for

`jira_api` reads an issue, searches by JQL, comments, finds task branches in the Development panel,
and moves an issue through transitions. `confluence_api` reads a page, a tree, exports a space,
searches with CQL, and publishes a Markdown file. Both share one site, one token, and one
requester: `jira_api_request(..., product=...)`.

## 2. Keys

The project's `.env.local` or the process environment:

| Key | What |
|-----|------|
| `JIRA_URL` | `https://<site>.atlassian.net`, shared by Jira and Confluence |
| `JIRA_EMAIL`, `JIRA_API_TOKEN` | basic auth; the token is created at id.atlassian.com under Security, API tokens |
| `JIRA_KEY_ALIASES` | `APP:APP2,...`: key prefix in branches to Jira; project knowledge, absent from the layer |
| `JIRA_FORWARD_STATUSES` | `Code Review,Developer Verification,...`: the forward order for `move` when workflow edges cannot be read |

## 3. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api issue APP-1637
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api issue-text APP-1637
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api search 'assignee = currentUser() AND statusCategory != Done'
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api branches APP-1632 --owner ExampleOrg --prefix example-
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api transitions APP-1761
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api move APP-1761 "Ready for QA" --field "Deployment plan=No" --field Migrations=No --time-spent 4h
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api comment KEY-1 'Report: [^report.pdf]' --append 256359 --attach report.pdf
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api prod-pushed APP-1 APP-2
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api prod-pushed APP-1 --dry
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api prod-pushed APP-1 --mention ID
PYTHONPATH=clacoto-tools python -m clacoto_tools.confluence_.confluence_api page <link or id>
PYTHONPATH=clacoto-tools python -m clacoto_tools.confluence_.confluence_api tree ABC
PYTHONPATH=clacoto-tools python -m clacoto_tools.confluence_.confluence_api export ABC /tmp/abc
PYTHONPATH=clacoto-tools python -m clacoto_tools.confluence_.confluence_api search 'space = ABC AND text ~ "payout"'
```

`comment` publishes; `--append ID` adds paragraphs to the end of a comment without touching its
body (GET the comment, append to its nodes, PUT it back), `[^file]` makes a download link for an
attached file (the `content` of the attach answer), and `--edit ID` replaces the text entirely.
`--edit` and `--append` are mutually exclusive; `--attach` combines with either. The publish
subcommand turns Markdown (tables, fenced code, nested lists) into storage XHTML and creates or
updates a page:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.confluence_.confluence_api publish doc.md --space ABC --parent 1019904001
PYTHONPATH=clacoto-tools python -m clacoto_tools.confluence_.confluence_api publish doc.md --page 777 --dry
```

`--dry` prints the title and storage XHTML without API calls. `prod-pushed` publishes the
"@QA I pushed to Prod" comment for release tasks; `--dry` shows whom it would mention without
publishing, and `--mention ID` supplies a person if no QA is found. `move` changes status and may
walk through intermediate statuses.

## 4. Worked example

Read an issue as text, then see its branches and available transitions:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api issue-text APP-1637
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api branches APP-1632 --gaps
PYTHONPATH=clacoto-tools python -m clacoto_tools.jira_.jira_api transitions APP-1761
```

`issue-text` prints header, description, and comments as readable text. `branches --gaps` shows
what reached dev or staging but not master. `transitions` lists the current status and where each
transition leads before a `move`.

## 5. Pitfalls

- A scoped token on the direct address gives `401 Client must be authenticated`, as if the
  password were wrong. Only the gateway `api.atlassian.com/ex/<product>/<cloudId>` works;
  `jira_api_request` goes there on its own after a 401. `scope does not match` means the token is
  valid but product scopes were not granted.
- No task and no permission are the same 404. Check the key first, including `JIRA_KEY_ALIASES`.
- Jira search uses `POST rest/api/3/search/jql` with a cursor `nextPageToken`; the old `/search`
  path answers 410.
- Jira texts are ADF, a JSON tree; Confluence is storage XHTML with `ac:` macros. Both modules
  convert to text.
- `comment --edit` rewrites the comment entirely. ADF is built from scratch, so images and lists
  are lost. Use `--append` to add paragraphs; with `--attach`, `[^file]` is a download link and
  `!file!` an image.
- Confluence spaces are numeric ids in the API, not keys. CQL is available only in v1
  `rest/api/search`.
- If no QA can be found and no `--mention` is given, `prod-pushed` does not publish: QA is the
  author of the last transition to "QA Verified" from the changelog; some records have no author
  and must be skipped (an ad-hoc script that read `author` directly fell with `KeyError`).
  Otherwise the reporter is used if they are not the token owner. For a release with no QA,
  rerun with `--mention <accountId>`.
- Task branches come from the dev-status API, not a task field: the issue id comes from
  `rest/api/3/issue/<key>?fields=summary`, then `rest/dev-status/latest/issue/summary` and
  `.../detail`. The `applicationType` is taken from the summary's `pullrequest.byInstanceType`,
  not hardcoded as "GitHub"; one site used `oAuth-com.github.integration.production`, and plain
  "GitHub" left the panel empty. A branch may have reached dev/staging via a service PR
  `<name>-dev` or `<name>-staging`; it counts as the same task branch.
- The path to a status is not always adjacent: a Task may need Code Review then Developer
  Verification, while a Bug can go directly. `move` builds the path from `workflow/search` edges
  (which needs Read workflow permission; without it, a greedy forward step by
  `JIRA_FORWARD_STATUSES` and status category), and it does not cross rollback statuses such as
  Backlog, Ready for Dev, Dev Paused, or Reopened. Before each POST, required transition fields
  are checked against `transitions?expand=transitions.fields`; a missing field gives a
  `RuntimeError` with a list of "Name" (`customfield_...`), not a raw 400. A plain string into an
  ADF text field is wrapped automatically.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b8d7e0d7
confluence_api 1c01ee8f
jira_api      7083f154
-->
