"""
Jira Cloud REST v3: issue by key, JQL search, comment — from the terminal.

Search: Jira API issue by key, JQL search from terminal, comment on an issue, Jira workflow transitions attachments.
Documentation: jira_confluence_api

Born so an agent could read issues whose numbers it is given in words, and answer
in them with a comment without opening a browser.

## Access (verified on company.atlassian.net, 2026-11)

The keys live in the project's `.env.local` (`JIRA_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`),
read by `config_env`, not mixed into `os.environ`; the process environment
variables override the file. Authorization — basic `email:token`.

* **The token comes in two kinds, and their errors differ.** The classic one (without
  scopes) works on `JIRA_URL`. A scoped token on `JIRA_URL` answers
  `401 Client must be authenticated` — as if the password were wrong — while it works
  only through the gateway `https://api.atlassian.com/ex/jira/{cloudId}`. There too
  a token without Jira scopes gives `401 Unauthorized; scope does not match`: the email
  and token are right, the scopes are missing (`read:jira-work`, `write:jira-work`,
  `read:jira-user`). `jira_api_request` tries the direct address, and on 401 —
  the gateway; `cloudId` is taken without authorization from `{JIRA_URL}/_edge/tenant_info`.
* **No issue and no rights are the same 404** («Issue does not exist or you
  do not have permission to see it»). Before deciding «no rights», check the
  key: in Acme git branches issues are called `CORE-1635`, while in Jira it is
  `CORE2-1635`. `jira_api_key` translates via `JIRA_KEY_ALIASES` from env
  (`CORE:CORE2,ABC:ABC2` — project knowledge, the layer does not have it).
* **Search is `POST /rest/api/3/search/jql`**: the old `/rest/api/3/search`
  Atlassian switched off (410). Pagination — `nextPageToken`, not `startAt`; fields
  must be listed explicitly, otherwise only ids come back.
* **Description and comments are ADF** (a JSON tree), not text. We read via
  `jira_api_adf_text`, write via `jira_api_text_adf` (paragraphs, `- ` lists,
  ``` ``` blocks, `!name!` images, `[^file]` links to attachments).
* **The path to the needed status is sometimes not adjacent** (APP-1761: from In Progress to Ready for
  QA — only through Code Review and Developer Verification; CAS-2215: from In Progress
  to Ready for QA — through Code Review and Developer Verification, and on every screen
  its own required field). `jira_api_issue_move` builds the path itself: edges — from
  `workflow/search` (Read workflow is an admin scope, without it a fallback to a greedy
  forward move), required transition fields — from `transitions?expand=transitions.fields`,
  without them Jira answers `400 Field … is required` already after a partial walk.
  The walk is planned before the first POST: required fields of every step are checked
  in advance (missing — a list by steps, the issue untouched), user fields
  are laid out over the step screens, worklog — onto the first step with a time field (else the
  last), a required Resolution without an explicit value — «Done»; every step
  is printed (`key: from → to · «transition name»`).

## What is here

* `jira_api_env` — url/email/token and key aliases from `.env.local`.
* `jira_api_key` — a key from «CORE-1635», a `fix/CORE-1635-x` branch, a link.
* `jira_api_request` — a request choosing the direct address or the gateway.
* `jira_api_issue` / `jira_api_issue_text` — the issue as raw JSON / readable text;
  in the CLI — `issue` and `issue-text` (the second is the same without `--json`, but explicitly text).
* `jira_api_issue_branches` — branches and PRs of the «Development» panel across all repositories;
  `jira_api_release_gaps` — what reached dev/staging but is not yet in master;
  `jira_api_branches_table` — a readable table.
* `jira_api_issue_qa` — the issue QA to mention at deployment: the author of the last move
  to «QA Verified», else the reporter (if not the token owner).
* `jira_api_issue_move` / `jira_api_issue_transitions` — moving an issue to a status by name:
  adjacent or through intermediate ones (BFS over the workflow, backward statuses not crossed);
  every step gets the subset of its screen fields, worklog — the step with a time field,
  a required Resolution defaults to «Done», a missing field is visible before the first POST;
  the ones available right now — by a second call (by default target-status strings,
  `detailed=True` — full transition objects); in the CLI — the `transitions` subcommand.
* `jira_api_search` — JQL, the fresh on top.
* `jira_api_comment` — add a comment (⚠ publication on behalf of the token owner).
* `jira_api_prod_pushed` — «@QA I pushed to Prod»: the team deployment rite (⚠ publication).
* `jira_api_attach` — attach files to an issue (⚠ also a publication).
* `jira_api_comment_update` / `jira_api_attachments_media` — editing a comment with the issue images.
* `jira_api_comment_append` — append paragraphs to the end of a comment without touching its body;
  `[^file]` in the text — a download link to a freshly attached file.
* `jira_api_media_id` — the attachment media-uuid for an image in a comment (only from the 303 `Location`).
* `jira_api_adf_text` / `jira_api_text_adf` — ADF ↔ text.

CLI:

    python -m jira_.jira_api issue CORE-1635                 # description + comments
    python -m jira_.jira_api issue CORE2-1637 --json         # raw JSON
    python -m jira_.jira_api issue-text CORE2-1637           # the same as readable text, without --json
    python -m jira_.jira_api branches CORE-1632              # where the issue branches went
    python -m jira_.jira_api branches CORE-1632 --owner AcmeCorp --prefix acme- --gaps
    python -m jira_.jira_api search 'assignee = currentUser() AND statusCategory != Done'
    python -m jira_.jira_api comment CORE2-1637 'Text'      # or '-' — text from stdin
    python -m jira_.jira_api comment CORE2-1637 - --attach a.png b.png   # `!a.png!` in the text — an image
    python -m jira_.jira_api comment CORE2-1637 - --edit 256359 --attach c.png  # an edit, old images — by name
    python -m jira_.jira_api comment CORE2-1637 'Report: [^report.pdf]' --append 256359 --attach report.pdf  # append to the end, the comment body intact
    python -m jira_.jira_api prod-pushed APP-2193 APP-2197   # «@QA I pushed to Prod» for all release issues
    python -m jira_.jira_api prod-pushed APP-2193 --dry      # whom it will mention and what it will publish, without publishing
    python -m jira_.jira_api move APP-1761 "Ready for QA" --field "Deployment plan=No" --field Migrations=No --time-spent 4h
    python -m jira_.jira_api transitions APP-1761            # the current status and available transitions
    python -m jira_.jira_api myself                          # an access check

`--root` — the project directory with `.env.local` (the current one by default).
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

from clacoto_tools.config_.config_ import config_env

ISSUE_FIELDS = ['summary', 'status', 'assignee', 'reporter', 'priority', 'issuetype',
                'created', 'updated', 'description', 'comment', 'labels', 'parent']
QA_VERIFIED_STATUS = 'QA Verified'
PROD_PUSHED_TEXT = ' I pushed to Prod'  # the team body after the mention; verified on APP-2159, APP-2193, APP-2197, CORE2-1606
BRANCH_STATUS_RANK = {'MERGED': 3, 'OPEN': 2, 'DECLINED': 1}  # the «best» branch status per target; anything else — as OPEN
BRANCH_TASK_SUFFIXES = ('-dev', '-staging')  # feature/X-dev is the same issue as feature/X (verified on CORE2-1632)
RELEASE_TARGETS = ('dev', 'staging', 'master')  # the branch table columns and the meaning of «not yet released»
BACKWARD_STATUSES = ('Backlog', 'Ready for Dev', 'Dev Paused', 'Reopened')  # not crossed on the way to the target (APP-1761)
CATEGORY_RANK = {'new': 0, 'indeterminate': 1, 'done': 2}  # a «forward» move is no rollback by status category
TIME_FIELD_IDS = ('timespent', 'worklog')  # Time Spent on a transition screen is given via update.worklog
_FIELD_ID_RE = re.compile(r'customfield_\d+|[a-z][a-z0-9]*')  # a fields key is already a field id
_GATEWAY_CACHE: dict = {}


def jira_api_env(root: str = '.') -> dict:
    """Jira access: `url`, `email`, `token`, `aliases`, `forward` — the process environment, else `.env.local`.

    Search: jira credentials from the environment, jira url token and aliases, where does the jira token come from

    `aliases` — from `JIRA_KEY_ALIASES` (`CORE:CORE2,…`), an empty dict if not set.
    `forward` — from `JIRA_FORWARD_STATUSES` (`Code Review,Developer Verification,…`): the order
    «forward» for `jira_api_issue_move` when the workflow edges are unreadable; an empty list if not set.

    Raises:
        RuntimeError: some keys are missing.
    """
    file_env = config_env(root)
    env = {k: os.environ.get(f'JIRA_{k.upper()}') or file_env.get(f'JIRA_{k.upper()}', '')
           for k in ('url', 'email', 'api_token')}
    missing = [f'JIRA_{k.upper()}' for k, v in env.items() if not v]
    if missing:
        raise RuntimeError(f'no {", ".join(missing)} in the environment or in {root}/.env.local')
    raw_aliases = os.environ.get('JIRA_KEY_ALIASES') or file_env.get('JIRA_KEY_ALIASES', '')
    aliases = dict(pair.split(':', 1) for pair in raw_aliases.replace(' ', '').split(',') if ':' in pair)
    raw_forward = os.environ.get('JIRA_FORWARD_STATUSES') or file_env.get('JIRA_FORWARD_STATUSES', '')
    forward = [s for s in (p.strip() for p in raw_forward.split(',')) if s]
    return {'url': env['url'].rstrip('/'), 'email': env['email'], 'token': env['api_token'],
            'aliases': aliases, 'forward': forward}


def jira_api_key(text: str, aliases: dict | None = None) -> str:
    """An issue key from a string: `CORE-1635`, `fix/CORE-1635-foo`, `/browse/…` links.

    Search: extract a jira issue key from a string, issue key from a branch name or browse link, translate a key prefix alias

    Prefixes from `aliases` are translated (`{'CORE': 'CORE2'}`: `CORE-1635` → `CORE2-1635`).

    Raises:
        ValueError: no key in the string.
    """
    match = re.search(r'\b([A-Z][A-Z0-9]+)-(\d+)\b', text.upper())
    if not match:
        raise ValueError(f'no issue key like ABC-123 in «{text}»')
    project = (aliases or {}).get(match.group(1), match.group(1))
    return f'{project}-{match.group(2)}'


def jira_api_request(method: str, path: str, body: dict | None = None,
                     params: dict | None = None, env: dict | None = None,
                     timeout: float = 20, product: str = 'jira',
                     raw: bytes | None = None, headers: dict | None = None):
    """A request to the Jira REST; returns parsed JSON (or None on an empty answer).

    Search: a raw request to the jira rest api, atlassian gateway with a scoped token, jira rest json call

    First the direct `JIRA_URL`, on 401 — the `api.atlassian.com` gateway (a scoped token);
    the successful variant is remembered for the process.

    Args:
        path: the path from the root, e.g. `rest/api/3/myself` (Confluence — `wiki/api/v2/...`).
        product: `jira` or `confluence` — the gateway has different prefixes
            (`/ex/jira/{cloudId}`, `/ex/confluence/{cloudId}`); the site and token are shared.
        raw, headers: a ready body (e.g. multipart) and own headers instead of the JSON `body`.

    Raises:
        RuntimeError: an HTTP error — the code and the start of the answer in the message.
    """
    env = env or jira_api_env()
    query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in (None, '')})
    tail = path.lstrip('/') + (f'?{query}' if query else '')
    cache_key = (env['url'], product)
    bases = [_GATEWAY_CACHE[cache_key]] if cache_key in _GATEWAY_CACHE else [env['url'], None]
    error = None
    for base in bases:
        base = base or _jira_gateway(env['url'], product)
        try:
            result = _jira_http(method, f'{base}/{tail}', body, env, timeout, raw, headers)
            _GATEWAY_CACHE[cache_key] = base
            return result
        except urllib.error.HTTPError as err:
            error = RuntimeError(f'{err.code} {method} {base}/{tail}: '
                                 f'{err.read().decode(errors="replace")[:300]}')
            if err.code != 401:
                break
    raise error


def jira_api_issue(key: str, env: dict | None = None) -> dict:
    """The issue as raw JSON with the `ISSUE_FIELDS` fields (the key goes through `jira_api_key`).

    Search: read a jira issue as json, the issue fields of a ticket, fetch an issue by key
    """
    env = env or jira_api_env()
    return jira_api_request('GET', f"rest/api/3/issue/{jira_api_key(key, env['aliases'])}",
                            params={'fields': ','.join(ISSUE_FIELDS)}, env=env)


def jira_api_issue_text(issue: dict, base_url: str = '') -> str:
    """The issue as readable text: header, description, comments by time.

    Search: a jira issue as readable text, ticket description and comments in order, issue header and story in words,
    read the comments of a jira task, read a jira task, show a jira issue by key
    """
    f = issue.get('fields', {})
    name = lambda user: (user or {}).get('displayName', '—')
    lines = [
        f"{issue['key']}  [{(f.get('issuetype') or {}).get('name', '')}]  {f.get('summary', '')}",
        f"status: {(f.get('status') or {}).get('name', '')} · assignee: {name(f.get('assignee'))}"
        f" · author: {name(f.get('reporter'))} · priority: {(f.get('priority') or {}).get('name', '')}",
        f"created {f.get('created', '')[:16]} · updated {f.get('updated', '')[:16]}",
    ]
    if f.get('parent'):
        lines.append(f"parent: {f['parent']['key']} {f['parent']['fields'].get('summary', '')}")
    if f.get('labels'):
        lines.append('labels: ' + ', '.join(f['labels']))
    if base_url:
        lines.append(f"{base_url}/browse/{issue['key']}")
    lines += ['', '## Description', jira_api_adf_text(f.get('description')) or '—']
    comments = (f.get('comment') or {}).get('comments', [])
    lines += ['', f'## Comments ({len(comments)})']
    for c in comments:
        lines += ['', f"— {name(c.get('author'))}, {c.get('created', '')[:16]}:",
                  jira_api_adf_text(c.get('body'))]
    return '\n'.join(lines)


def jira_api_issue_branches(key: str, env: dict | None = None) -> list:
    """Branches and PRs linked to the issue (the «Development» panel) — across all repositories at once.

    Search: branches and pull requests linked to an issue, the development panel of a jira ticket, the linked development references

    A line per (repository, issue branch) pair, sorted by repo and
    branch:
    `{'repo', 'branch', 'targets': {target_branch: best_status}, 'open_prs': [...]}`;
    in `targets` the status MERGED > OPEN > DECLINED, `open_prs` — the row's live PRs
    (`{'url', 'source', 'target', 'status'}`). Branches `<name>-dev`/`<name>-staging`
    of the same repository are the same issue branch (in acme-service-apm dev and staging
    were merged exactly through them, CORE2-1632), folded into the parent branch
    row; branches from `branch` data without PRs give a row with empty `targets`.

    applicationType is not hardcoded: which integration is connected is known to the summary
    (`rest/dev-status/latest/issue/summary`); in Acme GitHub hides under
    `oAuth-com.github.integration.production`, while the «GitHub» type returns nothing
    (verified live 2026-12-02).

    Raises:
        RuntimeError: the issue id did not arrive — cannot query the panel.
    """
    env = env or jira_api_env()
    issue = jira_api_request('GET', f"rest/api/3/issue/{jira_api_key(key, env['aliases'])}",
                             params={'fields': 'summary'}, env=env) or {}
    issue_id = issue.get('id')
    if not issue_id:
        raise RuntimeError(f'{key}: the issue id did not arrive — cannot query the «Development» panel')
    summary = jira_api_request('GET', 'rest/dev-status/latest/issue/summary',
                               params={'issueId': issue_id}, env=env) or {}
    prs = _dev_status_pullrequests(issue_id, summary, env)
    return _branch_rows(prs, _dev_status_branches(issue_id, summary, env))


def jira_api_release_gaps(rows: list, base: str = 'master',
                          from_: tuple = ('dev', 'staging')) -> list:
    """Branch rows that reached `from_` (merged there) but not `base` — «not yet released».

    Search: branches merged to dev but not to master, not yet released work, what reached staging but not production

    Branches merged into `base`, and those never merged into `from_` (e.g. DECLINED
    everywhere), do not get into the list.
    """
    return [row for row in rows
            if any(row['targets'].get(t) == 'MERGED' for t in from_)
            and row['targets'].get(base) != 'MERGED']


def jira_api_branches_table(rows: list, owner: str = '', prefix: str = '') -> str:
    """A readable table `repo | branch | dev | staging | master`; other target branches —
    as columns to the right. Repositories outside `owner`/`prefix` are foreign, marked `*` and
    stay visible: foreign branches are legitimately linked to an issue (ng-* of another team).

    Search: readable table of issue branches per repo, repo branch dev staging master matrix, foreign repos marked in the branch table

    """
    if not rows:
        return 'no linked branches or PRs'
    cols = list(RELEASE_TARGETS) + sorted({t for r in rows for t in r['targets']}
                                          - set(RELEASE_TARGETS))
    head = ['repo', 'branch', *cols]
    table, foreign = [], False
    for r in rows:
        own = _repo_home(r['repo'], owner, prefix)
        foreign = foreign or not own
        table.append([r['repo'].rpartition('/')[2] + ('' if own else '*'), r['branch'],
                      *(r['targets'].get(c) or '—' for c in cols)])
    width = [max(len(str(cells[i])) for cells in [head, *table]) for i in range(len(head))]
    lines = ['  '.join(str(c).ljust(w) for c, w in zip(cells, width)).rstrip()
             for cells in [head, *table]]
    if foreign:
        lines.append('\n* — repository not under --owner/--prefix: another team, '
                     'shown for completeness')
    return '\n'.join(lines)


def jira_api_issue_qa(key: str, env: dict | None = None) -> dict | None:
    """Whom to mention at a Prod deployment — `{accountId, displayName}` or None: the author
    of the last move of the issue to «QA Verified», else the reporter — both only if it is not
    the token owner.

    Search: whom to mention at a prod deployment, who verified the issue in qa, qa verifier of a ticket from history

    ⚠ The token owner is skipped in the history too: the owner moves the statuses of his own issues
    (2026-12-02 APP-2210 was moved to «QA Verified» by him), and mentioning oneself is not QA.

    The history is `rest/api/3/issue/{key}/changelog`, paged by itself; some status-change
    records lack `author` — such a record is skipped, the search goes on
    (an ad-hoc breakdown used to fall with a KeyError on this).
    """
    env = env or jira_api_env()
    issue_key = jira_api_key(key, env['aliases'])
    me = (jira_api_request('GET', 'rest/api/3/myself', env=env) or {}).get('accountId')
    qa = _qa_from_changelog(issue_key, env, skip=me)
    if qa:
        return qa
    issue = jira_api_request('GET', f'rest/api/3/issue/{issue_key}',
                             params={'fields': 'reporter'}, env=env) or {}
    reporter = (issue.get('fields') or {}).get('reporter') or {}
    if not reporter.get('accountId'):
        return None
    if reporter['accountId'] == me:
        return None  # the reporter is the token author themselves: nobody to mention
    return {'accountId': reporter['accountId'],
            'displayName': reporter.get('displayName') or reporter['accountId']}


def jira_api_issue_transitions(key: str, env: dict | None = None, detailed: bool = False) -> list:
    """The statuses the issue can move to right now (`…/transitions`).

    Search: statuses the issue can move to now, available jira transitions of a ticket, can this issue move to done

    By default — target-status strings (`to.name`); `detailed=True` — full
    transition objects of `_jira_transitions`: `{id, name, to, category, screen}`.
    """
    env = env or jira_api_env()
    trans = _jira_transitions(jira_api_key(key, env['aliases']), env)
    return trans if detailed else [t['to'] for t in trans]


def jira_api_issue_move(key: str, status: str, env: dict | None = None,
                        fields: dict | None = None, update: dict | None = None,
                        max_hops: int = 5) -> bool:
    """Move an issue to status `status`: adjacent or through intermediate ones (name case does not matter).

    Search: move a ticket to another status; transfer an issue to a status;
    changing an issue status via transitions, without poking at jira, move a jira task to in
    progress.

    A direct transition is looked for in `transitions` of the current status; if the target is not there — a path
    is built by BFS over the workflow edges (`workflow/search`, read once, the issue
    does not move), and when the workflow is unavailable — a greedy forward move by the
    `JIRA_FORWARD_STATUSES` preferences (without them — by status category). Through backward statuses
    `BACKWARD_STATUSES` it does not go if the target is not one of them; depth — `max_hops` steps.

    `fields`/`update` — transition screen fields (a field name or id): the walk is planned before
    the first POST — required fields of every step are checked against the
    `expand=transitions.fields` metadata in advance, missing — a `RuntimeError` with a list by
    steps (the issue untouched, not a single transition made); a plain string for
    an ADF text field is wrapped into ADF by itself. Every step gets only the
    subset of fields present on its screen (the step screen unknown — all); Time
    Spent is given via `update={'worklog': [{'add': {'timeSpent': '4h'}}]}` (in the CLI —
    `--time-spent`): the worklog lands on the first step whose screen has a
    time field, else on the last, and goes once; a required Resolution without
    an explicit value — «Done» (noted in the step print).

    False — no such status in the workflow or the path is cut off by backward statuses;
    a step requires unset fields — a `RuntimeError` with a list of «Name» (customfield_…)
    by steps; every passed step is printed (`key: from → to · «transition name»`).

    ⚠ Changes the issue — call only on a direct request.
    """
    env = env or jira_api_env()
    issue_key = jira_api_key(key, env['aliases'])
    trans = _jira_transitions(issue_key, env)
    hit = _jira_pick(trans, status)
    if hit:
        s = _jira_plan_step('', hit, fields, update, env, {}, True)
        if s['missing']:
            raise RuntimeError(f'transition «{hit["name"]}» to «{hit["to"]}» requires fields: '
                               + ', '.join(s['missing']) + '; pass fields/update '
                               '(in CLI — --field "Name=value", --time-spent 4h)')
        _jira_step_print(issue_key, s)
        _jira_post_step(issue_key, s, env)
        return True
    info = _jira_issue_info(issue_key, env)
    if info['status'].lower() == status.lower():
        return True  # the issue is already there
    known, wf_name = _jira_status_names(env, info['project'], info['type'])
    wf_names, edges = _jira_workflow(env, info['project'], wf_name)
    if status.lower() not in known | wf_names:
        return False  # no such status in this workflow — the issue is not touched
    if any(info['status'].lower() in {f.lower() for f in e['from']} for e in edges):
        path = _jira_bfs_path(info['status'], status, edges, max_hops)
        if path is None:
            return False  # statically reachable only through backward statuses
        return _jira_walk(issue_key, info['status'], path, trans, fields, update, env)
    return _jira_greedy(issue_key, info, status, trans, fields, update, env, max_hops)


def jira_api_search(jql: str, fields: list | None = None, limit: int = 50,
                    env: dict | None = None) -> list:
    """Issues by JQL (up to `limit`), pages `nextPageToken` by itself.

    Search: JQL search issues, find issues by query, Jira search pages nextPageToken.
    """
    issues, token = [], None
    while len(issues) < limit:
        body = {'jql': jql, 'maxResults': min(100, limit - len(issues)),
                'fields': fields or ['summary', 'status', 'assignee', 'updated']}
        if token:
            body['nextPageToken'] = token
        page = jira_api_request('POST', 'rest/api/3/search/jql', body=body, env=env)
        issues += page.get('issues', [])
        token = page.get('nextPageToken')
        if not token or page.get('isLast'):
            break
    return issues


def jira_api_comment(key: str, text: str, env: dict | None = None,
                     media: dict | None = None) -> dict:
    """Add a comment to an issue; returns the created comment (`id`, `self`).

    Search: write a comment in Jira; a new comment to an issue; add a comment to a ticket, add a
    comment to a jira task.

    `media` — {file name: media-uuid} for `!name!` lines in the text (see `jira_api_text_adf`);
    assembled by `jira_api_attach` + `jira_api_media_id`, the CLI does it itself (`--attach`).

    ⚠ Publication on behalf of the token owner — call only on a direct request.
    """
    env = env or jira_api_env()
    return jira_api_request('POST', f"rest/api/3/issue/{jira_api_key(key, env['aliases'])}/comment",
                            body={'body': jira_api_text_adf(text, media)}, env=env)


def jira_api_comment_update(key: str, comment_id: str, text: str, env: dict | None = None,
                            media: dict | None = None) -> dict:
    """Replace the comment text entirely (`PUT …/comment/{id}`); the `!name!` rule is the same.

    ⚠ Editing a published one is also a publication. Images of the previous version are not
    pulled in by themselves: their names must be in `media` (`jira_api_attachments_media`).

    Search: edit a Jira comment, replace comment text, update published comment.
    """
    env = env or jira_api_env()
    return jira_api_request('PUT', f"rest/api/3/issue/{jira_api_key(key, env['aliases'])}/comment/{comment_id}",
                            body={'body': jira_api_text_adf(text, media)}, env=env)


def jira_api_comment_append(key: str, comment_id: str, text: str, paths: list | None = None,
                            env: dict | None = None) -> dict:
    """Append paragraphs to the end of a comment, leaving its body as it was; returns the changed comment.

    `jira_api_comment_update` rewrites the comment entirely and loses the previous
    formatting (images, lists); here — GET `rest/api/3/issue/{key}/comment/{id}`,
    paragraphs from `text` (`jira_api_text_adf`) are appended to `body.content` and the body
    is returned by PUT. `paths` are first attached to the issue (`jira_api_attach`):
    `!name!` in `text` — an image from those uploads, `[^name]` — a link to the download URL
    of the attachment (the `content` of the attach answer — the same way Acme report tools do with PDF).
    If a name from `text` is not among `paths` — a `RuntimeError` before any publication.

    Search: append a report link to the end of a comment with images; appending a
    report link to the end of an existing Jira comment.

    ⚠ Editing a published comment and attaching files are also a publication.
    """
    env = env or jira_api_env()
    issue_key = jira_api_key(key, env['aliases'])
    want_media = set(re.findall(r'^\s*!([^!\n]+)!\s*$', text, re.M))
    want_links = set(re.findall(r'\[\^([^\]]+)\]', text))
    given = {os.path.basename(p) for p in paths or []}
    missing = sorted((want_media | want_links) - given)
    if missing:
        raise RuntimeError(f'{issue_key}: attachments {", ".join(missing)} are not among the attached — '
                           f'attach them in this same call (in CLI — --append ID --attach file)')
    attached = jira_api_attach(issue_key, paths, env) if paths else []
    by_name = {a['filename']: a for a in attached}
    media = {n: jira_api_media_id(by_name[n]['id'], env) for n in want_media}
    links = {n: by_name[n]['content'] for n in want_links}
    tail = f"rest/api/3/issue/{issue_key}/comment/{comment_id}"
    got = jira_api_request('GET', tail, env=env) or {}
    body = got.get('body') or {'type': 'doc', 'version': 1}
    merged = {**body, 'content': list(body.get('content') or [])
                             + list(jira_api_text_adf(text, media, links)['content'])}
    return jira_api_request('PUT', tail, body={'body': merged}, env=env)


def jira_api_prod_pushed(key: str, mention: dict | str | None = None, env: dict | None = None,
                         dry: bool = False) -> dict:
    """Publish «@QA I pushed to Prod» in the issue — this is how the team marks a Prod deployment.

    The comment body is exactly the QA mention and the text ` I pushed to Prod`, without a period and without
    other words (so in APP-2159, APP-2193, APP-2197, CORE2-1606). `mention` —
    `{accountId, displayName}` or just an accountId (the name is refined via `rest/api/3/user`);
    without it QA is found by itself — `jira_api_issue_qa`. `dry` — assemble and return without publishing.
    Returns `{'key', 'qa', 'text', 'comment'}`, on `dry` the comment is None.

    ⚠ Publication on behalf of the token owner — call only on a direct request.

    Raises:
        RuntimeError: QA not found and `mention` not given — it does not publish without a mention.

    Search: mark prod deployment in Jira, QA I pushed to Prod comment, prod push mention.
    """
    env = env or jira_api_env()
    issue_key = jira_api_key(key, env['aliases'])
    if isinstance(mention, str):
        mention = _user_get_by(mention, env)
    qa = mention or jira_api_issue_qa(issue_key, env)
    if not qa:
        raise RuntimeError(f'{issue_key}: QA not found — pass mention=<accountId> '
                           f'(in CLI: --mention <accountId>)')
    text = f"[~accountid:{qa['accountId']}|{qa.get('displayName') or qa['accountId']}]{PROD_PUSHED_TEXT}"
    return {'key': issue_key, 'qa': qa, 'text': text,
            'comment': None if dry else jira_api_comment(issue_key, text, env)}


def jira_api_issue_create(project: str, summary: str, description: str = '',
                          issue_type: str = 'Task', assign_me: bool = True,
                          fields: dict | None = None, env: dict | None = None,
                          attach: list | None = None) -> dict:
    """Create an issue; returns `{'id', 'key', 'self'}` of the created one.

    `description` — plain text (paragraphs via an empty line, markup `jira_api_text_adf`).
    `attach` — image paths: attached to the issue, and `!file name!` lines of the description become
    images **in the description itself** (`jira_api_issue_describe`) — just attached files are
    not visible in the description (APP-2214, 03.12). `assign_me` — assignee = the token owner;
    `fields` — additional fields as is (`priority`, `labels`, …).

    Search: create an issue in jira with screenshots; a bug with images in the description, create
    a new jira task with description.

    ⚠ Publication on behalf of the token owner — call only on a direct request.
    """
    env = env or jira_api_env()
    body = {'project': {'key': project}, 'summary': summary, 'issuetype': {'name': issue_type}}
    if description:
        body['description'] = jira_api_text_adf(description)
    if assign_me:
        body['assignee'] = {'accountId': jira_api_request('GET', 'rest/api/3/myself', env=env)['accountId']}
    body.update(fields or {})
    created = jira_api_request('POST', 'rest/api/3/issue', body={'fields': body}, env=env)
    if attach:
        jira_api_attach(created['key'], attach, env=env)
        if description:
            jira_api_issue_describe(created['key'], description, env=env)
    return created


def jira_api_issue_describe(key: str, text: str, env: dict | None = None) -> dict:
    """Replace the issue description; `!file name!` lines — images from the issue attachments.

    The description is stored in ADF: an image there is a `media` node with the attachment media-uuid, not a file
    name, so first attach (`jira_api_attach`), then describe. A name not among the
    attachments — an error, not a silent `!name!` string in the text.

    Search: insert images into a jira issue description; screenshots in description;
    fix an issue description.

    ⚠ Publication on behalf of the token owner — call only on a direct request.
    """
    env = env or jira_api_env()
    names = set(re.findall(r'^\s*!([^!\n]+)!\s*$', text, re.M))
    media = jira_api_attachments_media(key, env) if names else {}
    missing = sorted(names - set(media))
    if missing:
        raise RuntimeError(f'{key}: no attachments {", ".join(missing)} — jira_api_attach first')
    return jira_api_request('PUT', f"rest/api/3/issue/{jira_api_key(key, env['aliases'])}",
                            body={'fields': {'description': jira_api_text_adf(text, media)}}, env=env)


def jira_api_attachments_media(key: str, env: dict | None = None) -> dict:
    """{file name: media-uuid} for all issue attachments — to insert them into text again.

    Search: media uuid of jira attachments, insert issue pictures back into text, attachment file names to uuids
    """
    env = env or jira_api_env()
    issue = jira_api_request('GET', f"rest/api/3/issue/{jira_api_key(key, env['aliases'])}",
                             params={'fields': 'attachment'}, env=env)
    return {a['filename']: jira_api_media_id(a['id'], env) for a in issue['fields']['attachment']}


def jira_api_media_id(attachment_id: str, env: dict | None = None) -> str:
    """The Media Services file UUID by attachment id — the ADF `media` node expects it.

    The attachment metadata (`rest/api/3/attachment/{id}`) does not have this UUID. It is
    only in the `Location` of the 303 answer to `rest/api/3/attachment/content/{id}`
    (`…api.media.atlassian.com/file/<uuid>/binary…`), so we do not follow the redirect.
    With `?redirect=false` Jira gives the file itself — the UUID cannot be learned.

    Search: media file UUID by attachment id, ADF media node image, Jira attachment media services.
    """
    env = env or jira_api_env()
    jira_api_request('GET', 'rest/api/3/myself', env=env)  # pick the direct address or the gateway
    base = _GATEWAY_CACHE[(env['url'], 'jira')]
    auth = base64.b64encode(f"{env['email']}:{env['token']}".encode()).decode()

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    req = urllib.request.Request(f'{base}/rest/api/3/attachment/content/{attachment_id}',
                                 headers={'Authorization': f'Basic {auth}'})
    try:
        urllib.request.build_opener(_NoRedirect).open(req, timeout=20)
    except urllib.error.HTTPError as err:
        match = re.search(r'/file/([0-9a-f-]{36})/', err.headers.get('Location') or '')
        if err.code in (301, 302, 303, 307) and match:
            return match.group(1)
        raise RuntimeError(f'{err.code} attachment/content/{attachment_id}: no media-uuid in Location')
    raise RuntimeError(f'attachment/content/{attachment_id}: expected 303, got the file')


def jira_api_download(key: str, out_dir: str, names: list | None = None,
                      env: dict | None = None) -> list:
    """Download issue attachments into `out_dir`; returns the saved file paths.

    `names` — file names (a substring, case-insensitive); empty — all attachments.
    The file is taken via `rest/api/3/attachment/content/{id}?redirect=false`: this way Jira gives
    the content itself, not a 303 to Media Services (that one needs another authorization).
    ⚠ Issue attachments often carry creds (staging info) — the directory is local only,
    rights 600, do not put into git and reports.

    Search: download Jira attachments, save issue files, attachment content by name.
    """
    env = env or jira_api_env()
    issue = jira_api_request('GET', f"rest/api/3/issue/{jira_api_key(key, env['aliases'])}",
                             params={'fields': 'attachment'}, env=env)
    wanted = [n.lower() for n in names or []]
    jira_api_request('GET', 'rest/api/3/myself', env=env)  # pick the direct address or the gateway
    base = _GATEWAY_CACHE[(env['url'], 'jira')]
    auth = base64.b64encode(f"{env['email']}:{env['token']}".encode()).decode()
    os.makedirs(out_dir, mode=0o700, exist_ok=True)
    saved = []
    for att in issue['fields']['attachment']:
        name = att['filename']
        if wanted and not any(w in name.lower() for w in wanted):
            continue
        req = urllib.request.Request(
            f"{base}/rest/api/3/attachment/content/{att['id']}?redirect=false",
            headers={'Authorization': f'Basic {auth}'})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
        path = os.path.join(out_dir, os.path.basename(name))
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as fh:
            fh.write(data)
        saved.append(path)
    return saved


def jira_api_attach(key: str, paths: list, env: dict | None = None) -> list:
    """Attach files to an issue; returns the attachment list (`id`, `filename`, `content`).

    ⚠ Publication: an attachment is visible to everyone who sees the issue — call only on request.
    Multipart to `rest/api/3/issue/{key}/attachments` with `X-Atlassian-Token: no-check`
    (without it Jira answers 403 XSRF check failed).

    ⚠ Every file by its own request: seven frames (~800 KB) in one body hung for 5+ minutes
    without an answer (the urllib timeout is on socket read, not the whole request), while one by one the same
    files went in 1–2 s each (APP-2214, 03.12).

    Search: attach files to a Jira issue, upload attachment multipart, X-Atlassian-Token no-check.
    """
    env = env or jira_api_env()
    path = f"rest/api/3/issue/{jira_api_key(key, env['aliases'])}/attachments"
    attached = []
    for file in paths:
        raw, headers = jira_api_multipart([file])
        attached += jira_api_request('POST', path, env=env, timeout=60, raw=raw, headers=headers) or []
    return attached


def jira_api_multipart(paths: list) -> tuple:
    """The multipart body (a `file` field per path) and headers for an Atlassian attachment upload.

    Shared by Jira (`issue/{key}/attachments`) and Confluence (`content/{id}/child/attachment`):
    both need `X-Atlassian-Token: no-check`, else 403 XSRF check failed.

    Returns:
        `(raw, headers)` — ready arguments of `jira_api_request(..., raw=, headers=)`.

    Search: multipart body for attachment upload, Atlassian upload headers, file field per path.
    """
    boundary = 'jira-api-' + base64.b16encode(os.urandom(8)).decode().lower()
    parts = []
    for path in paths:
        name = os.path.basename(path)
        with open(path, 'rb') as fh:
            payload = fh.read()
        mime = {'.png': 'image/png', '.pdf': 'application/pdf'}.get(
            os.path.splitext(name.lower())[1], 'application/octet-stream')
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                     f'filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode() + payload + b'\r\n')
    raw = b''.join(parts) + f'--{boundary}--\r\n'.encode()
    return raw, {'Content-Type': f'multipart/form-data; boundary={boundary}',
                 'X-Atlassian-Token': 'no-check'}


def jira_api_adf_text(node) -> str:
    """ADF (description, comment) → plain text; None → ''.

    Search: ADF to plain text, read Jira description comment, convert ADF document.
    """
    if not node:
        return ''
    if isinstance(node, str):
        return node
    return _jira_adf_walk(node).strip()


def jira_api_text_adf(text: str, media: dict | None = None, links: dict | None = None) -> dict:
    """Text → an ADF document: paragraphs by an empty line, `- ` — a list, ``` — code,
    a markdown table (`| a | b |` + a `|---|---|` line) — a table, the first line — the header.

    A `!name!` line (a name from `media`) — an image (`mediaSingle`); inside a line
    `[~accountid:ID|Name]` — a mention (Jira will notify the person, as with «@Name» in
    the browser), `[text](url)` and a bare `https://…` — a link, `` `…` `` — code.
    `[^name]` (a name from `links`, name → attachment download URL) — a file link;
    a name not in `links` — the placeholder stays text, not a link to nowhere.

    Search: text to ADF document, markdown to Jira format, paragraphs lists tables mentions images.
    """
    media = media or {}
    content, para, items = [], [], []
    lines = text.splitlines()
    i = 0

    def flush():
        if para:
            inline = []
            for n, line in enumerate(para):
                if n:
                    inline.append({'type': 'hardBreak'})
                inline.extend(_jira_inline(line, links))
            content.append({'type': 'paragraph', 'content': inline})
            para.clear()
        if items:
            content.append({'type': 'bulletList', 'content': [
                {'type': 'listItem', 'content': [
                    {'type': 'paragraph', 'content': _jira_inline(it, links)}]}
                for it in items]})
            items.clear()

    while i < len(lines):
        line = lines[i]
        if line.startswith('```'):
            flush()
            lang, code = line[3:].strip(), []
            i += 1
            while i < len(lines) and not lines[i].startswith('```'):
                code.append(lines[i])
                i += 1
            block = {'type': 'codeBlock', 'content': [{'type': 'text', 'text': '\n'.join(code) or ' '}]}
            if lang:
                block['attrs'] = {'language': lang}
            content.append(block)
        elif re.fullmatch(r'!(.+)!', line.strip()) and line.strip()[1:-1] in media:
            flush()
            content.append({'type': 'mediaSingle', 'attrs': {'layout': 'align-start'}, 'content': [
                {'type': 'media', 'attrs': {'type': 'file', 'id': media[line.strip()[1:-1]],
                                            'collection': '', 'alt': line.strip()[1:-1]}}]})
        elif _jira_table_row(line) and i + 1 < len(lines) and _jira_table_rule(lines[i + 1]):
            flush()
            rows = [_jira_table_row(line)]
            i += 2
            while i < len(lines) and _jira_table_row(lines[i]):
                rows.append(_jira_table_row(lines[i]))
                i += 1
            content.append(_jira_table(rows, links))
            continue
        elif re.match(r'^\s*[-*] ', line):
            if para:
                flush()
            items.append(re.sub(r'^\s*[-*] ', '', line))
        elif not line.strip():
            flush()
        else:
            if items:
                flush()
            para.append(line)
        i += 1
    flush()
    return {'type': 'doc', 'version': 1, 'content': content}


def _jira_transitions(issue_key: str, env: dict, status: str = '') -> list:
    """Status transitions with required screen fields (`expand=transitions.fields`);
    `status` — which status to ask about (the live API answers only the current one, but the parameter
    does it no harm; the test stand-in gives the transitions of the requested status)."""
    params = {'expand': 'transitions.fields', **({'status': status} if status else {})}
    got = jira_api_request('GET', f'rest/api/3/issue/{issue_key}/transitions',
                           params=params, env=env)
    return [{'id': t.get('id'), 'name': t.get('name', ''),
             'to': (t.get('to') or {}).get('name', ''),
             'category': ((t.get('to') or {}).get('statusCategory') or {}).get('key', ''),
             'screen': _jira_screen(t.get('fields'))}
            for t in (got or {}).get('transitions', []) if isinstance(t, dict)]


def _jira_screen(meta) -> dict:
    """Transition screen fields: id → {required, name}; the answer comes as a list or a dict."""
    if isinstance(meta, dict):
        return {fid: {'required': bool(m.get('required')), 'name': m.get('name') or fid}
                for fid, m in meta.items() if isinstance(m, dict)}
    if isinstance(meta, list):
        return {m.get('fieldId') or m.get('id') or m.get('key'):
                {'required': bool(m.get('required')), 'name': m.get('name') or m.get('label') or ''}
                for m in meta if isinstance(m, dict)}
    return {}


def _jira_pick(trans: list, name: str) -> dict | None:
    return next((t for t in trans if t['to'].lower() == name.lower()), None)


def _jira_issue_info(issue_key: str, env: dict) -> dict:
    """The current status (with category), project and issue type — the workflow is looked up by them."""
    got = jira_api_request('GET', f'rest/api/3/issue/{issue_key}',
                           params={'fields': 'status,project,issuetype'}, env=env)
    f = (got or {}).get('fields') or {}
    return {'status': (f.get('status') or {}).get('name', ''),
            'category': ((f.get('status') or {}).get('statusCategory') or {}).get('key', ''),
            'project': (f.get('project') or {}).get('key', ''),
            'type': str((f.get('issuetype') or {}).get('id', ''))}


def _jira_status_names(env: dict, project_key: str, type_id: str = '') -> tuple:
    """The project status names (all its workflows) and the workflow name of this type from
    the `statuses` mapping; empty — if the mapping is unreadable (e.g. 403)."""
    try:
        got = jira_api_request('GET', 'rest/api/3/statuses', env=env)
    except RuntimeError:
        return set(), ''
    names, wf_name = set(), ''
    for proj, types in (got or {}).items() if isinstance(got, dict) else []:
        if project_key and proj.upper() != project_key.upper():
            continue
        for tid, wf in (types or {}).items() if isinstance(types, dict) else []:
            if not isinstance(wf, dict):
                continue
            names |= {s['name'].lower() for s in wf.get('statuses') or []
                      if isinstance(s, dict) and s.get('name')}
            if type_id and str(tid) == str(type_id) and wf.get('name'):
                wf_name = wf['name']
    return names, wf_name


def _jira_workflow(env: dict, project_key: str, wf_name: str = '') -> tuple:
    """The status names and edges (`from`/`to` — status names) of the issue workflow;
    ([], []) — unavailable. Read once, unlike BFS over `transitions`,
    where every step is a real issue move."""
    wfs, token = [], None
    for _ in range(10):
        params = {'expand': 'transitions,statuses', 'maxResults': 200,
                  **({'nextPageToken': token} if token else {})}
        try:
            got = jira_api_request('GET', 'rest/api/3/workflow/search', params=params, env=env)
        except RuntimeError:
            break
        if not isinstance(got, dict):
            break
        wfs += [w for w in got.get('workflows') or got.get('values') or [] if isinstance(w, dict)]
        token = got.get('nextPageToken')
        if not token or got.get('isLast'):
            break
    mine = [w for w in wfs if project_key.upper() in
            {p.get('projectKey', '').upper() for p in w.get('projectStatuses') or []
             if isinstance(p, dict)}]
    chosen = (next((w for w in mine if w.get('name', '').lower() == wf_name.lower()), None)
              or (mine[0] if len(mine) == 1 else None) or (wfs[0] if len(wfs) == 1 else None))
    if not chosen:
        return set(), []
    id2name, names = {}, set()

    def collect(items):
        for s in items:
            if isinstance(s, dict):
                if s.get('name'):
                    names.add(s['name'].lower())
                    id2name[str(s.get('id', ''))] = s['name']
                elif s.get('statuses'):
                    collect(s['statuses'])

    collect(chosen.get('statuses') or [])
    for ps in chosen.get('projectStatuses') or []:
        if isinstance(ps, dict):
            collect(ps.get('statuses') or [])
    name_of = lambda x: id2name.get(str(x), str(x))
    edges = []
    for t in chosen.get('transitions') or []:
        if not isinstance(t, dict) or t.get('type') == 'create':
            continue
        frm, to = t.get('from') or [], t.get('to')
        frm = [frm] if isinstance(frm, (str, int)) else list(frm or [])
        to = [to] if isinstance(to, (str, int)) else list(to or [])
        if not frm and t.get('type') == 'global':
            frm = sorted(names)  # a global transition — from any status
        edges.append({'from': [name_of(f) for f in frm], 'to': [name_of(x) for x in to]})
    return names, edges


def _jira_bfs_path(cur: str, target: str, edges: list, max_hops: int) -> list | None:
    """The shortest status path (without `cur`, with `target`) over the workflow edges; None — unreachable.
    Does not pass through `BACKWARD_STATUSES` if the target is not one of them."""
    adj, disp = {}, {}
    for e in edges:
        for f in e['from']:
            for to in e['to']:
                disp[f.lower()], disp[to.lower()] = f, to
                adj.setdefault(f.lower(), set()).add(to.lower())
    blocked = {s.lower() for s in BACKWARD_STATUSES if s.lower() != target.lower()}
    queue, seen = [(cur.lower(), [])], {cur.lower()}
    while queue:
        st, path = queue.pop(0)
        if len(path) >= max_hops:
            continue
        for nxt in sorted(adj.get(st, ())):
            if nxt in seen or nxt in blocked:
                continue
            if nxt == target.lower():
                return [disp[p] for p in path] + [disp[nxt]]
            seen.add(nxt)
            queue.append((nxt, path + [nxt]))
    return None


def _jira_walk(issue_key: str, cur: str, path: list, trans0: list, fields, update,
               env: dict) -> bool:
    """Walk the planned path: first all steps are planned — required fields
    of each checked before the first POST (missing — a `RuntimeError` with a list by steps,
    the issue untouched); then the steps are executed in order and printed. A step screen,
    unknown at planning (the live API answers only the current status),
    is checked on the spot — before the POST of that step."""
    state, steps, walked = {}, [], [cur]
    for i, nxt in enumerate(path):
        frm = walked[-1]
        trans = trans0 if i == 0 else _jira_transitions(issue_key, env, status=frm)
        t = _jira_pick(trans, nxt) if trans else None
        steps.append(_jira_plan_step(frm, t, fields, update, env, state, i == len(path) - 1)
                     if t else {'frm': frm, 'nxt': nxt, 't': None})
        walked.append(nxt)
    missing = [(i, s) for i, s in enumerate(steps, 1) if s.get('missing')]
    if missing:
        lines = [f'  step {i}: {s["frm"]} → {s["t"]["to"]} («{s["t"]["name"]}»): '
                 + ', '.join(s['missing']) for i, s in missing]
        raise RuntimeError('required fields are missing — transitions not started, the issue is untouched:\n'
                           + '\n'.join(lines) + '\npass --field "Name=value" and --time-spent 4h')
    for i, s in enumerate(steps):
        if s['t'] is None:  # the step screen was unknown at planning — check before the POST
            t = _jira_pick(_jira_transitions(issue_key, env), s['nxt'])
            if not t:
                raise RuntimeError(f'no transition from «{s["frm"]}» to «{s["nxt"]}» found '
                                   f'(plan: {cur} → {" → ".join(path)})')
            s = _jira_plan_step(s['frm'], t, fields, update, env, state, i == len(steps) - 1)
            if s['missing']:
                raise RuntimeError(f'transition «{t["name"]}» to «{t["to"]}» requires fields: '
                                   + ', '.join(s['missing']) + '; pass --field "Name=value" '
                                   f'and --time-spent 4h — stopped at «{s["frm"]}», the step was not made')
        _jira_step_print(issue_key, s)
        _jira_post_step(issue_key, s, env)
    return True


def _jira_greedy(issue_key: str, info: dict, target: str, trans: list, fields, update,
                 env: dict, max_hops: int) -> bool:
    """The workflow is unavailable — step by step forward: no rollback by status category,
    no backward statuses and no repeats; preferences — `JIRA_FORWARD_STATUSES`.
    Screen fields, worklog and the default Resolution are the same as in the workflow walk
    (`_jira_plan_step`); a missing required field is visible before the POST of every step."""
    hint = [s.lower() for s in (env.get('forward') or [])]
    blocked = {s.lower() for s in BACKWARD_STATUSES if s.lower() != target.lower()}
    cur, walked, visited = info['status'], [info['status']], {info['status'].lower()}
    rank, state = CATEGORY_RANK.get(info['category'], 1), {}
    for _ in range(max_hops):
        hit = _jira_pick(trans, target)
        if hit:
            best, final = hit, True
        else:
            options = [t for t in trans if t['to'].lower() not in visited
                       and t['to'].lower() not in blocked
                       and CATEGORY_RANK.get(t['category'], 1) >= rank]
            if not options:
                raise RuntimeError(f'no forward move from «{cur}»; stopped at «{cur}», walked: '
                                   f'{" → ".join(walked)}; where you can go at all: '
                                   f'{", ".join(sorted(t["to"] for t in trans)) or "—"}')
            best, final = min(options, key=lambda t: (hint.index(t['to'].lower())
                                                      if t['to'].lower() in hint else len(hint),
                                                      -CATEGORY_RANK.get(t['category'], 1),
                                                      t['to'].lower())), False
        s = _jira_plan_step(cur, best, fields, update, env, state, final)
        if s['missing']:
            raise RuntimeError(f'transition «{best["name"]}» to «{best["to"]}» requires fields: '
                               + ', '.join(s['missing']) + '; pass --field "Name=value" '
                               f'and --time-spent 4h — stopped at «{cur}», the step was not made')
        _jira_step_print(issue_key, s)
        _jira_post_step(issue_key, s, env)
        if final:
            return True
        cur, rank = best['to'], CATEGORY_RANK.get(best['category'], 1)
        visited.add(cur.lower())
        walked.append(cur)
        trans = _jira_transitions(issue_key, env)
    raise RuntimeError(f'did not reach «{target}» in {max_hops} steps; stopped at «{cur}», '
                       f'walked: {" → ".join(walked)}')


def _jira_plan_step(frm: str, t: dict, fields: dict | None, update: dict | None, env: dict,
                    state: dict, final: bool) -> dict:
    """The plan of one walk step: which fields go to the transition screen, whose worklog is here,
    which required fields are missing.

    The step screen gets the subset of user fields present on that screen
    (the screen unknown — all). The worklog lands on the first step with a time field on the screen,
    else on the last, and goes once (`state['update_sent']`). A required
    Resolution without an explicit value — «Done» if it is among the allowed (a note in
    `notes` for printing). Fields are resolved once for the whole walk (`state['given']`)."""
    if 'given' not in state:
        state['given'] = _jira_resolve_fields(fields, _jira_field_meta(env)) if fields else {}
    screen = t['screen']
    sent = {fid: v for fid, v in state['given'].items() if not screen or fid in screen}
    notes = []
    required = {fid: m for fid, m in screen.items() if m.get('required')}
    if 'resolution' in required and 'resolution' not in sent \
            and _jira_resolution_allowed('Done', env, state):
        sent['resolution'] = {'name': 'Done'}
        notes.append('Resolution not given — «Done» taken')
    missing = [f'«{m.get("name") or fid}» ({fid})' for fid, m in required.items()
               if fid not in sent and not (_jira_is_time(fid, m) and _jira_has_worklog(update))]
    with_update = bool(_jira_has_worklog(update)) and not state.get('update_sent') \
        and (final or any(_jira_is_time(fid, m) for fid, m in screen.items()))
    if with_update:
        state['update_sent'] = True
    return {'frm': frm, 't': t, 'sent': sent, 'update': update if with_update else None,
            'notes': notes, 'missing': missing}


def _jira_step_print(issue_key: str, s: dict) -> None:
    """Print a walk step: from status to status, the transition name, notes (field defaults)."""
    t = s['t']
    arrow = f'{s["frm"]} → ' if s['frm'] else ''
    print(f'{issue_key}: {arrow}{t["to"]} · «{t["name"]}»'
          + ('' if not s['notes'] else ' · ' + '; '.join(s['notes'])))


def _jira_post_step(issue_key: str, s: dict, env: dict) -> None:
    """POST of a planned step: the transition, the screen field subset, worklog — if its place is here."""
    body = {'transition': {'id': s['t']['id']}}
    if s['sent']:
        body['fields'] = s['sent']
    if s['update']:
        body['update'] = s['update']
    jira_api_request('POST', f'rest/api/3/issue/{issue_key}/transitions', body=body, env=env)


def _jira_resolution_allowed(name: str, env: dict, state: dict) -> bool:
    """Whether `name` is among the allowed Resolutions (`rest/api/3/resolution`); the list
    unavailable or empty — we assume it is (better to move than to block the walk)."""
    if 'resolutions' not in state:
        try:
            got = jira_api_request('GET', 'rest/api/3/resolution', env=env)
        except RuntimeError:
            got = None
        state['resolutions'] = {(r.get('name') or r.get('description') or '').strip().lower()
                                for r in got or [] if isinstance(r, dict)}
    return not state['resolutions'] or name.strip().lower() in state['resolutions']


def _jira_field_meta(env: dict) -> dict:
    """Site fields: id → {name, type} and name → id (`rest/api/3/field`)."""
    by_id, by_name = {}, {}
    for f in jira_api_request('GET', 'rest/api/3/field', env=env) or []:
        if not isinstance(f, dict) or not f.get('id'):
            continue
        schema = f.get('schema') or {}
        by_id[f['id']] = {'name': f.get('name', ''), 'type': schema.get('type') or '',
                          'custom': schema.get('custom') or '', 'system': schema.get('system') or ''}
        if f.get('name'):
            by_name[f['name'].strip().lower()] = f['id']
    return {'by_id': by_id, 'by_name': by_name}


def _jira_resolve_fields(fields: dict, meta: dict) -> dict:
    """Field names → ids; a plain string is brought to the form the field type expects.

    A multiline text one (`…:textarea`, system `description`/`environment`) — into ADF:
    with plain text Jira answers 400 «Operation value must be an Atlassian Document».
    `resolution`/`priority` — `{'name': …}`, a dropdown (`option`) — `{'value': …}`:
    with a bare string Jira answers 400 «Specify the Resolution (id or name)». The mark is taken
    from the field `schema` (`rest/api/3/field`): the textarea type there is `string` + `custom`, not its own type.
    """
    out = {}
    for name, value in fields.items():
        fid = name if name in meta['by_id'] else meta['by_name'].get(name.strip().lower(), '')
        if not fid and not _FIELD_ID_RE.fullmatch(name):
            raise RuntimeError(f'field «{name}» not found among the site fields — pass its id '
                               f'(customfield_NNNNN)')
        fid = fid or name
        out[fid] = _jira_field_value(value, meta['by_id'].get(fid, {}))
    return out


def _jira_field_value(value, schema: dict):
    """A string — into the field form by its schema (see `_jira_resolve_fields`); not a string — as is."""
    if not isinstance(value, str):
        return value
    kind = schema.get('type', '')
    if (schema.get('custom', '').endswith(':textarea')
            or schema.get('system') in ('description', 'environment')):
        return jira_api_text_adf(value)
    if kind in ('resolution', 'priority'):
        return {'name': value}
    if kind == 'option':
        return {'value': value}
    return value


def _jira_is_time(fid: str, meta: dict) -> bool:
    name = (meta.get('name') or '').lower()
    return fid.lower() in TIME_FIELD_IDS or 'time spent' in name or 'worklog' in name


def _jira_has_worklog(update: dict | None) -> bool:
    return any((e.get('add') or {}).get('timeSpent') or (e.get('add') or {}).get('timeSpentSeconds')
               for e in (update or {}).get('worklog', []) if isinstance(e, dict))


def _jira_table_row(line: str) -> list | None:
    """`| a | b |` → ['a', 'b']; not a table line → None."""
    s = line.strip()
    if len(s) < 2 or not (s.startswith('|') and s.endswith('|')):
        return None
    return [cell.strip() for cell in s[1:-1].split('|')]


def _jira_table_rule(line: str) -> bool:
    """A markdown table header separator: `|---|:--:|`."""
    cells = _jira_table_row(line)
    return bool(cells) and all(re.fullmatch(r':?-+:?', c) for c in cells)


def _jira_table(rows: list, links: dict | None = None) -> dict:
    """Cell lines → an ADF table; the first line — the header (tableHeader)."""
    def cell(kind, text):
        inline = _jira_inline(text, links) if text else []
        return {'type': kind, 'content': [{'type': 'paragraph', 'content': inline}]}
    width = len(rows[0])
    return {'type': 'table', 'attrs': {'isNumberColumnEnabled': False, 'layout': 'default'},
            'content': [{'type': 'tableRow', 'content': [
                cell('tableHeader' if n == 0 else 'tableCell', (row + [''] * width)[k])
                for k in range(width)]} for n, row in enumerate(rows)]}


def _jira_inline(line: str, links: dict | None = None) -> list:
    """A line → ADF nodes: text, mentions, links and code.

    `[~accountid:ID|Name]` — a mention; `[text](https://…)` and a bare `https://…` —
    a link (otherwise Jira shows the address as plain text, not clickable);
    `[^name]` — a link to an attachment from `links` (the URL is taken from the `content` of the
    `jira_api_attach` answer, as in the Acme report tool); `` `…` `` — monospace code.
    """
    pattern = re.compile(r'\[~accountid:([^|\]]+)\|([^\]]+)\]'
                         r'|\[([^\]]+)\]\((https?://[^)\s]+)\)'
                         r'|\[\^([^\]]+)\]'
                         r'|`([^`]+)`'
                         r'|(https?://[^\s<>"]+[^\s<>".,;:!?)])')
    nodes, pos = [], 0
    for m in pattern.finditer(line):
        if m.start() > pos:
            nodes.append({'type': 'text', 'text': line[pos:m.start()]})
        if m.group(1):
            nodes.append({'type': 'mention', 'attrs': {'id': m.group(1), 'text': '@' + m.group(2)}})
        elif m.group(3):
            nodes.append({'type': 'text', 'text': m.group(3),
                          'marks': [{'type': 'link', 'attrs': {'href': m.group(4)}}]})
        elif m.group(5):
            href = (links or {}).get(m.group(5))
            if href:
                nodes.append({'type': 'text', 'text': m.group(5),
                              'marks': [{'type': 'link', 'attrs': {'href': href}}]})
            else:
                nodes.append({'type': 'text', 'text': m.group(0)})
        elif m.group(6):
            nodes.append({'type': 'text', 'text': m.group(6), 'marks': [{'type': 'code'}]})
        else:
            nodes.append({'type': 'text', 'text': m.group(7),
                          'marks': [{'type': 'link', 'attrs': {'href': m.group(7)}}]})
        pos = m.end()
    if pos < len(line):
        nodes.append({'type': 'text', 'text': line[pos:]})
    return nodes


def _jira_http(method, url, body, env, timeout, raw=None, headers=None):
    auth = base64.b64encode(f"{env['email']}:{env['token']}".encode()).decode()
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method, headers={
        'Authorization': f'Basic {auth}', 'Accept': 'application/json',
        **({'Content-Type': 'application/json'} if data and raw is None else {}),
        **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def _jira_gateway(url, product='jira'):
    with urllib.request.urlopen(f'{url}/_edge/tenant_info', timeout=10) as resp:
        cloud_id = json.loads(resp.read())['cloudId']
    return f'https://api.atlassian.com/ex/{product}/{cloud_id}'


def _jira_adf_walk(node) -> str:
    kind, attrs = node.get('type'), node.get('attrs') or {}
    if kind == 'text':
        text = node.get('text', '')
        for mark in node.get('marks', []):
            if mark.get('type') == 'link' and mark.get('attrs', {}).get('href') not in (None, text):
                text = f"{text} ({mark['attrs']['href']})"
            elif mark.get('type') == 'code':
                text = f'`{text}`'
        return text
    if kind == 'hardBreak':
        return '\n'
    if kind == 'mention':
        return attrs.get('text', '@?')
    if kind in ('inlineCard', 'blockCard', 'embedCard'):
        return attrs.get('url', '')
    if kind == 'emoji':
        return attrs.get('text') or attrs.get('shortName', '')
    # An image with a file name (`alt`) reads as `!name!` — the same markup that
    # `jira_api_text_adf` writes: «read description → append → `jira_api_issue_describe`» does not lose
    # images (APP-2214: two were lost while this was «[attachment]»).
    if kind == 'media':
        return f"!{attrs['alt']}!" if attrs.get('alt') else '[attachment]'
    if kind in ('mediaSingle', 'mediaGroup') and not node.get('content'):
        return '[attachment]'
    inner = ''.join(_jira_adf_walk(c) for c in node.get('content', []))
    if kind == 'mediaSingle' or kind == 'mediaGroup':
        return f'{inner}\n\n'
    if kind == 'codeBlock':
        return f"```{attrs.get('language', '')}\n{inner}\n```\n\n"
    if kind == 'heading':
        return '#' * attrs.get('level', 2) + ' ' + inner + '\n\n'
    if kind == 'listItem':
        return '- ' + inner.strip().replace('\n', '\n  ') + '\n'
    if kind in ('bulletList', 'orderedList'):
        return inner + '\n'
    if kind == 'tableRow':
        return '| ' + ' | '.join(_jira_adf_walk(c).strip() for c in node.get('content', [])) + ' |\n'
    if kind in ('paragraph', 'blockquote', 'panel', 'table', 'rule'):
        return (inner if kind != 'rule' else '---') + ('\n' if kind == 'table' else '\n\n')
    return inner


def _qa_from_changelog(issue_key: str, env: dict, skip: str | None = None) -> dict | None:
    """The author of the last move to `QA_VERIFIED_STATUS` by the issue history; pages by itself.

    We go through all pages and remember the last successful find: records go old → new,
    records without `author` we skip (they happen), we cannot stop searching — the «last» move
    could turn out to be on the next page.
    """
    found, start = None, 0
    while True:
        page = jira_api_request('GET', f'rest/api/3/issue/{issue_key}/changelog',
                                params={'startAt': start, 'maxResults': 100}, env=env) or {}
        values = page.get('values') or []
        for record in values:
            for item in record.get('items', []):
                author = item.get('author') or record.get('author')
                if (item.get('field') == 'status' and item.get('toString') == QA_VERIFIED_STATUS
                        and author and author.get('accountId') and author['accountId'] != skip):
                    found = {'accountId': author['accountId'],
                             'displayName': author.get('displayName') or author['accountId']}
        start += len(values)
        if not values or page.get('isLast') is True or (page.get('total') and start >= page['total']):
            break
    return found


def _dev_status_types(summary: dict, kind: str) -> list:
    """applicationTypes with `kind` data (`pullrequest` — PRs, `branch` — branches) from the summary
    of the «Development» panel: we do not guess, we read — «GitHub» lives there under its own id."""
    # A live Jira Cloud answer (2026-12-02): `{"summary": {"pullrequest": {"byInstanceType": …}}}`.
    for body in (summary.get('summary') or {}, summary.get('response') or summary.get('data') or {},
                 summary):
        section = body.get(kind)
        if isinstance(section, dict) and 'byInstanceType' in section:
            return list(section['byInstanceType'] or {})
    return []


def _dev_status_pullrequests(issue_id: str, summary: dict, env: dict) -> list:
    """PRs linked to the issue: `detail[].pullRequests[]` of every applicationType from the summary."""
    prs = []
    for app_type in _dev_status_types(summary, 'pullrequest'):
        got = jira_api_request('GET', 'rest/dev-status/latest/issue/detail', env=env,
                               params={'issueId': issue_id, 'applicationType': app_type,
                                       'dataType': 'pullrequest'}) or {}
        for part in got.get('detail') or []:
            repo = (part.get('repository') or {}).get('name') or ''
            for pr in part.get('pullRequests') or []:
                source = (pr.get('source') or {}).get('branch') or ''
                if source:
                    prs.append({'repo': pr.get('repositoryName') or repo, 'source': source,
                                'target': (pr.get('destination') or {}).get('branch') or '',
                                'status': pr.get('status') or '', 'url': pr.get('url') or ''})
    return prs


def _dev_status_branches(issue_id: str, summary: dict, env: dict) -> list:
    """Branches without PRs (`dataType=branch`); the types — from the `branch` section, and if there is no section —
    the same as for PRs (otherwise the panel branches would not have reached us)."""
    types = _dev_status_types(summary, 'branch') or _dev_status_types(summary, 'pullrequest')
    branches = []
    for app_type in types:
        got = jira_api_request('GET', 'rest/dev-status/latest/issue/detail', env=env,
                               params={'issueId': issue_id, 'applicationType': app_type,
                                       'dataType': 'branch'}) or {}
        for part in got.get('detail') or []:
            repo = (part.get('repository') or {}).get('name') or ''
            for br in part.get('branches') or []:
                if br.get('name'):
                    branches.append({'repo': (br.get('repository') or {}).get('name') or repo,
                                     'name': br['name']})
    return branches


def _branch_rows(prs: list, branches: list) -> list:
    """Grouping PRs and branches into (repository, issue branch) rows; the service
    `<name>-dev`/`<name>-staging` fold into the parent when it is in the data."""
    known = {(p['repo'], p['source']) for p in prs} | {(b['repo'], b['name']) for b in branches}

    def canon(repo: str, branch: str) -> str:
        for suffix in BRANCH_TASK_SUFFIXES:
            if branch.endswith(suffix) and (repo, branch[:-len(suffix)]) in known:
                return branch[:-len(suffix)]
        return branch

    rows: dict = {}
    listed_open: dict = {}

    def row(repo: str, branch: str) -> dict:
        key = (repo, branch)
        if key not in rows:
            rows[key] = {'repo': repo, 'branch': branch, 'targets': {}, 'open_prs': []}
            listed_open[key] = set()
        return rows[key]

    for pr in prs:
        r = row(pr['repo'], canon(pr['repo'], pr['source']))
        best = r['targets'].get(pr['target'])
        if best is None or BRANCH_STATUS_RANK.get(pr['status'], 2) > BRANCH_STATUS_RANK.get(best, 2):
            r['targets'][pr['target']] = pr['status']
        if pr['status'] not in ('MERGED', 'DECLINED'):  # a live PR — shown as a link
            seen = pr['url'] or (pr['source'], pr['target'], pr['status'])
            if seen not in listed_open[(pr['repo'], r['branch'])]:
                listed_open[(pr['repo'], r['branch'])].add(seen)
                r['open_prs'].append({'url': pr['url'], 'source': pr['source'],
                                      'target': pr['target'], 'status': pr['status']})
    for br in branches:
        row(br['repo'], canon(br['repo'], br['name']))
    return [rows[k] for k in sorted(rows)]


def _repo_home(repo: str, owner: str, prefix: str) -> bool:
    """Whether the repository is own: the owner before the slash is `owner`, the name after the slash starts with
    `prefix`; an unset parameter does not restrict."""
    if owner and repo.rpartition('/')[0] != owner:
        return False
    if prefix and not repo.rpartition('/')[2].startswith(prefix):
        return False
    return True


def _user_get_by(account_id: str, env: dict) -> dict:
    """`{accountId, displayName}` of a person by accountId (`rest/api/3/user`)."""
    user = jira_api_request('GET', 'rest/api/3/user', params={'accountId': account_id},
                            env=env) or {}
    return {'accountId': account_id, 'displayName': user.get('displayName') or account_id}


def _jira_main():
    parser = ToolArgumentParser(description='Jira Cloud: issue, search, comment.')
    parser.add_argument('--root', default='.', help='the project directory with .env.local')
    sub = parser.add_subparsers(dest='cmd', required=True)
    p_issue = sub.add_parser('issue', help='an issue by key')
    p_issue.add_argument('key')
    p_issue.add_argument('--json', action='store_true', help='raw JSON')
    p_issue_text = sub.add_parser('issue-text', help='the issue as readable text: header, description, comments')
    p_issue_text.add_argument('key')
    p_search = sub.add_parser('search', help='issues by JQL')
    p_search.add_argument('jql')
    p_search.add_argument('--limit', type=int, default=50)
    p_comment = sub.add_parser('comment', help='add a comment (publication!)')
    p_comment.add_argument('key')
    p_comment.add_argument('text', help="text or '-' — from stdin")
    p_comment.add_argument('--attach', nargs='+', default=[],
                           help='files: attach to the issue; a `!name!` line in the text inserts an image, '
                                '`[^name]` — a file download link')
    p_edit = p_comment.add_mutually_exclusive_group()
    p_edit.add_argument('--edit', default='', help='comment id: replace its text entirely, keeping nothing')
    p_edit.add_argument('--append', default='',
                        help='comment id: append paragraphs to its end, the comment body stays as it was')
    p_pushed = sub.add_parser('prod-pushed', help='the «@QA I pushed to Prod» comment (publication!)')
    p_pushed.add_argument('key', nargs='+', help='keys of all issues of this release')
    p_pushed.add_argument('--mention', default='',
                          help='accountId, whom to mention where QA was not found by itself')
    p_pushed.add_argument('--dry', action='store_true',
                          help='show whom it will mention and what it will publish, without publishing')
    sub.add_parser('myself', help='an access check')
    p_download = sub.add_parser('download', help='download issue attachments into a directory (rights 600)')
    p_download.add_argument('key')
    p_download.add_argument('out_dir')
    p_download.add_argument('--name', nargs='+', default=[], help='file name substrings; empty — all')
    p_branches = sub.add_parser('branches', help='branches/PRs of the issue «Development» panel — across all repositories')
    p_branches.add_argument('key')
    p_branches.add_argument('--owner', default='', help='the owner of own repositories, e.g. AcmeCorp')
    p_branches.add_argument('--prefix', default='', help='the name prefix of own repositories, e.g. acme-')
    p_branches.add_argument('--gaps', action='store_true',
                            help='only those that reached dev/staging but are not yet in master')
    p_trans = sub.add_parser('transitions', help='available issue transitions: the current status and where each leads')
    p_trans.add_argument('key')
    p_move = sub.add_parser('move', help='move an issue to a status — adjacent or through '
                                         'intermediate ones; the walk is planned before the first POST '
                                         '(publication!)')
    p_move.add_argument('key')
    p_move.add_argument('status')
    p_move.add_argument('--field', action='append', default=[], metavar='NAME=VALUE',
                        help='a transition screen field by name or id; an ADF text one is wrapped '
                             'by itself; every step gets only its own screen fields')
    p_move.add_argument('--time-spent', default='', metavar='4h',
                        help='Time Spent — a worklog record: onto the first step with a time field on '
                             'the screen, else the last')
    args = parser.parse_args()

    env = jira_api_env(args.root)
    try:
        if args.cmd == 'issue':
            issue = jira_api_issue(args.key, env)
            print(json.dumps(issue, ensure_ascii=False, indent=2) if args.json
                  else jira_api_issue_text(issue, env['url']))
        elif args.cmd == 'issue-text':
            print(jira_api_issue_text(jira_api_issue(args.key, env), env['url']))
        elif args.cmd == 'search':
            for it in jira_api_search(args.jql, limit=args.limit, env=env):
                f = it['fields']
                print(f"{it['key']}\t{(f.get('status') or {}).get('name', '')}\t"
                      f"{(f.get('assignee') or {}).get('displayName', '—')}\t{f.get('summary', '')}")
        elif args.cmd == 'comment':
            text = sys.stdin.read() if args.text == '-' else args.text
            key = jira_api_key(args.key, env['aliases'])
            if args.append:
                # attachment upload, paragraph assembly and PUT — inside jira_api_comment_append
                made = jira_api_comment_append(key, args.append, text, args.attach, env)
            else:
                if args.attach:
                    jira_api_attach(key, args.attach, env)
                media = jira_api_attachments_media(key, env) if (args.attach or args.edit) else {}
                made = (jira_api_comment_update(key, args.edit, text, env, media) if args.edit
                        else jira_api_comment(key, text, env, media))
            print(f"comment {made['id']}: {env['url']}/browse/{key}"
                  f"?focusedCommentId={made['id']}")
        elif args.cmd == 'prod-pushed':
            # first parse all keys: without a mention nothing is published, for one key
            # without QA — not a single one is published, else a repeat with --mention would double the comments
            planned, missing, fallback = [], [], None
            for k in args.key:
                qa = jira_api_issue_qa(k, env)
                if not qa and args.mention:
                    fallback = fallback or _user_get_by(args.mention, env)
                    qa = fallback
                if qa:
                    planned.append((k, qa))
                    print(f"{jira_api_key(k, env['aliases'])} · «@{qa['displayName']}{PROD_PUSHED_TEXT}»")
                else:
                    missing.append(jira_api_key(k, env['aliases']))
            if missing:
                sys.exit('jira: ' + ', '.join(missing) + ' — QA not found, nothing published; '
                                                        'rerun with --mention <accountId>')
            if not args.dry:
                for k, qa in planned:
                    made = jira_api_prod_pushed(k, mention=qa, env=env)
                    print(f"{made['key']} · comment {made['comment']['id']}: "
                          f"{env['url']}/browse/{made['key']}?focusedCommentId={made['comment']['id']}")
        elif args.cmd == 'download':
            for path in jira_api_download(args.key, args.out_dir, args.name, env):
                print(path)
        elif args.cmd == 'myself':
            me = jira_api_request('GET', 'rest/api/3/myself', env=env)
            print(f"{me['displayName']} · {me['emailAddress']} · {me['accountId']}")
        elif args.cmd == 'branches':
            rows = jira_api_issue_branches(args.key, env)
            if args.gaps:
                rows = jira_api_release_gaps(rows)
            print(jira_api_branches_table(rows, owner=args.owner, prefix=args.prefix))
        elif args.cmd == 'transitions':
            key = jira_api_key(args.key, env['aliases'])
            print(f"{key} · now in «{_jira_issue_info(key, env)['status']}»")
            trans = jira_api_issue_transitions(key, env, detailed=True)
            for t in trans:
                print(f'  {t["name"]} → {t["to"]}')
            if not trans:
                print('  — no transitions: the status is frozen or rights are missing')
        elif args.cmd == 'move':
            pairs = [f.split('=', 1) for f in args.field]
            if any(len(p) != 2 for p in pairs):
                sys.exit('jira: --field — in the "Name=value" format')
            fields = dict(pairs)
            update = {'worklog': [{'add': {'timeSpent': args.time_spent}}]} if args.time_spent else None
            key = jira_api_key(args.key, env['aliases'])
            if not jira_api_issue_move(key, args.status, env, fields or None, update):
                avail = jira_api_issue_transitions(key, env)
                sys.exit(f'jira: {key} — cannot get to «{args.status}»: no such status in this '
                         f'workflow or the path is cut off by backward ones; available now: '
                         f'{", ".join(avail) if avail else "—"}')
            print(f'{key} · moved to «{args.status}»')
    except RuntimeError as err:
        sys.exit(f'jira: {err}')


if __name__ == '__main__':
    _jira_main()
