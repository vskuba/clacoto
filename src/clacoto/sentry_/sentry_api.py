"""
Sentry HTTP API (v0): org region, issues, tags, events — no poking at endpoints by hand.

Search: Sentry API issues events tags, organization region endpoint, watch the error stream of a project, Sentry API: issues, количество событий по релизу, resolve, event count by release.

The module was born where one must watch, from outside, the error stream of a
foreign project: the API traps are written so you would not spot them right
away, and they look like a broken endpoint. The trap map is in the docstring —
that is half of the module's value.

## API map (verified with live requests, 2026-12-10)

* **An organization lives in a region.** `GET https://sentry.io/api/0/organizations/`
  returns orgs with `links.regionUrl` (e.g. `https://us.sentry.io`), and every
  org-scoped call must go to `<regionUrl>/api/0/organizations/<org>/…`. On
  `de.sentry.io` the American organization was not found at all — the list came
  back `[]`, and that reads as "the token sees no organizations" while it is
  simply a foreign region. `sentry_api_region` computes and remembers the region
  (a per-process cache).
* **Authorization** — the `Authorization: Bearer <token>` header.
* **A read-only token on a write answers 403** `{"detail":"You do not have permission
  to perform this action."}` — verified on `PUT /organizations/<org>/issues/<id>/`:
  resolve needs the `event:write` scope. `sentry_api_issue_resolve` raises
  `SentryForbidden` explaining the scope, not a bare 403.
* **Issue by short id**: `GET /organizations/<org>/issues/?query=<SHORT-ID>
  &shortIdLookup=1&project=-1` — a list, take the first; empty — no issue.
* **Top issues**: `GET /organizations/<org>/issues/?query=is:unresolved
  &statsPeriod=72h&sort=freq&limit=N&project=<id|-1>`; items carry `id`,
  `shortId`, `title`, `culprit`, `count` (a string!), `userCount`, `firstSeen`,
  `lastSeen`, `level`, `project.slug`.
* **Issue tags**: `GET /organizations/<org>/issues/<id>/tags/?limit=N` → a list
  `{key, topValues:[{value,count}]}`.
* **Latest event**: `GET /organizations/<org>/issues/<id>/events/latest/` →
  `entries[type=exception].data.values[].{type,value,stacktrace.frames[]
  {filename,lineNo,function}}`; `tags` — a `{key,value}` list.
* **Event counters (Discover)**: `GET /organizations/<org>/events/?field=release
  &field=issue&field=count()&query=<q>&project=<id>&start=<ISO>&end=<ISO>` →
  `{"data":[{"release":…, "issue":"SHORT-ID", "issue.id":…, "count()": N}]}`;
  an empty window → `data: []`. ⚠ only accepted events are counted: rate-limited
  ones are not stored and never reach the counter.
* **Resolve**: `PUT /organizations/<org>/issues/<id>/` with body `{"status":
  "resolved"}` or `{"status":"resolved","statusDetails":{"inRelease":"<release>"}}`.
* **Projects**: `GET /organizations/<org>/projects/` → `[{slug, id}]`.

## What is here

* `sentry_api_token` — the token from the environment or `~/.config/sentry_token`.
* `sentry_api_request` — an API request; params as a list of pairs for repeated `field=`.
* `sentry_api_region` — the org region base address (a per-process cache).
* `sentry_api_projects` — the org projects (`slug`, `id`).
* `sentry_api_issue` — the issue card by short id (`<PROJECT>-123`).
* `sentry_api_issues_top` — top issues by frequency over a window.
* `sentry_api_issue_tags` — issue tags with frequent values.
* `sentry_api_issue_latest` — the latest event: exception, frames, tags.
* `sentry_api_event_counts` — event counters over a window (Discover).
* `sentry_api_issue_resolve` — resolve an issue, incl. as fixed in release.
* `sentry_api_format_issues` — top issues as readable lines.

CLI:

    python -m sentry_.sentry_api top --org <org> --project <id|-1> --period 24h --limit 15
    python -m sentry_.sentry_api issue <SHORT-ID> --org <org> [--tags] [--latest]
    python -m sentry_.sentry_api counts --org <org> --project <id> --start <ISO> --end <ISO>
    python -m sentry_.sentry_api resolve <SHORT-ID> --org <org> [--in-release vX]
    python -m sentry_.sentry_api projects --org <org>

⚠ The module knows no project: organizations, project ids and names come only as
arguments; in the examples `<org>` and `<project>` are placeholders, not real values.
"""
import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from clacoto.cli_.cli_argparse import ToolArgumentParser

BASE = 'https://sentry.io/api/0'

# A per-process "org -> region base address" cache: an org's region never changes,
# and without the cache every org-scoped call would ask /organizations/ again.
_ORG_REGIONS: dict[str, str] = {}


class SentryError(RuntimeError):
    """An HTTP failure of Sentry: code, address and a piece of body — a RuntimeError
    descendant so old `except RuntimeError` did not scatter, and new readers tell codes apart."""

    def __init__(self, code: int, url: str, body: str = ''):
        super().__init__(f'{code} {url}: {body}')
        self.code = code
        self.url = url
        self.body = body


class SentryForbidden(SentryError):
    """403: the token was accepted but lacks the scope for the action. Write calls to
    issues (resolve) answer a read-only token with exactly this — the message explains
    the scope, otherwise 403 is read as "a broken endpoint" and people go fix the url."""

    def __init__(self, code: int, url: str, body: str = ''):
        super().__init__(code, url, body)
        self.args = (f'{self.args[0]}\n→ no permission: changing issues needs the'
                     ' event:write scope; reissue the token in the org settings',)


class SentryNotFound(SentryError):
    """404: no such path or object (org, project, issue) — most often a foreign
    region: on `de.sentry.io` the American organization is not visible at all."""


def sentry_api_token(env_var: str = 'SENTRY_API_TOKEN') -> str:
    """The Sentry token: from the `env_var` variable, else from `~/.config/sentry_token`.

    Search: sentry token from env or home file, where does the sentry key come from, sentry api credentials

    Raises:
        RuntimeError: no token in either place.
    """
    tok = os.environ.get(env_var, '').strip()
    if tok:
        return tok
    path = os.path.expanduser('~/.config/sentry_token')
    if os.path.exists(path):
        return open(path).read().strip()
    raise RuntimeError(f'no Sentry token: set {env_var} or ~/.config/sentry_token')


def sentry_api_request(method: str, url_or_path: str, params: dict | list | None = None,
                       body: dict | None = None, token: str | None = None,
                       base: str = BASE, timeout: float = 30):
    """A request to the Sentry API; returns parsed JSON (empty body → {}).

    Search: a request to the sentry api, sentry rest call with json answer, hit the sentry endpoint raw

    Args:
        method: 'GET', 'PUT', …
        url_or_path: a full address or the path after `base` (`organizations/<org>/issues/`).
        params: query parameters: a dict (empty values are dropped) or a list of
            pairs — only a list carries repeating keys like
            `field=release&field=issue`; a dict cannot.
        body: the JSON body (for PUT/POST).
        token: overrides `sentry_api_token`.
        base: the region API address; see `sentry_api_region`.

    Raises:
        SentryForbidden: 403 — the token lacks a scope (a RuntimeError descendant).
        SentryNotFound: 404.
        SentryError: other HTTP failures.
    """
    tok = token or sentry_api_token()
    pairs = ([(k, v) for k, v in params.items() if v not in (None, '')]
             if isinstance(params, dict) else (params or []))
    url = (url_or_path if str(url_or_path).startswith('http')
           else f'{base}/{str(url_or_path).lstrip("/")}')
    if pairs:
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(pairs, doseq=True)
    req = urllib.request.Request(
        url, data=json.dumps(body).encode() if body is not None else None,
        method=method.upper(),
        headers={'Authorization': f'Bearer {tok}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as err:
        cls = {403: SentryForbidden, 404: SentryNotFound}.get(err.code, SentryError)
        raise cls(err.code, url, err.read().decode(errors='replace')[:300]) from None
    return json.loads(raw) if raw.strip() else {}


def sentry_api_region(org: str, token: str | None = None) -> str:
    """The organization's region base API address, e.g. `https://us.sentry.io/api/0`.

    Search: sentry region base address, which sentry host serves the org, api url for the organization

    The region comes from `links.regionUrl` of the global `GET /organizations/` and
    is remembered per process: in a foreign region the organization is not visible
    (the list is `[]`), and that reads like a token refusal, not a foreign region.

    Raises:
        SentryError: an HTTP failure.
        RuntimeError: the organization is not among the token-visible ones.
    """
    if org not in _ORG_REGIONS:
        found = [o for o in sentry_api_request('GET', 'organizations/', token=token)
                 if o.get('slug') == org]
        if not found:
            raise RuntimeError(f'organization {org} is not visible to this token'
                               ' (the org list is empty or lacks it)')
        host = (found[0].get('links') or {}).get('regionUrl')
        _ORG_REGIONS[org] = f'{host.rstrip("/")}/api/0' if host else BASE
    return _ORG_REGIONS[org]


def sentry_api_projects(org: str, token: str | None = None,
                        base: str | None = None) -> list:
    """The org projects: `[{slug, id}, …]`.

    Search: projects of the sentry org, project slugs and ids, what apps report to this sentry
    """
    return sentry_api_request('GET', f'organizations/{org}/projects/', token=token,
                              base=base or sentry_api_region(org, token))


def sentry_api_issue(org: str, short_id: str, token: str | None = None,
                     base: str | None = None) -> dict:
    """The issue card by short id (`<PROJECT>-123`) — a search across the whole org.

    Search: sentry issue card by short id, find the issue CORE dash number, the issue across the whole org

    Raises:
        RuntimeError: no issue with that short id.
    """
    found = sentry_api_request('GET', f'organizations/{org}/issues/',
                               {'query': short_id, 'shortIdLookup': 1, 'project': -1},
                               token=token, base=base or sentry_api_region(org, token))
    if not found:
        raise RuntimeError(f'issue {short_id} not found in organization {org}')
    return found[0]


def sentry_api_issues_top(org: str, project: str | int = -1, period: str = '24h',
                          query: str = 'is:unresolved', limit: int = 15,
                          token: str | None = None, base: str | None = None) -> list:
    """Top issues by frequency (`sort=freq`) over the `period` window (`24h`, `72h`, `7d`).

    Search: top sentry issues by frequency, most frequent errors in the window, what breaks most in the last week, Sentry API: issues, top issues

    Args:
        project: the project id or -1 — across all.
        period: the stats window, Sentry format (`24h`, `7d`, `30d`).

    Returns:
        Issue cards: `id`, `shortId`, `title`, `culprit`, `count` (a string),
        `userCount`, `firstSeen`, `lastSeen`, `level`, `project.slug`;
        line-by-line output is `sentry_api_format_issues`.
    """
    return sentry_api_request('GET', f'organizations/{org}/issues/',
                              {'query': query, 'statsPeriod': period, 'sort': 'freq',
                               'limit': limit, 'project': project},
                              token=token, base=base or sentry_api_region(org, token))


def sentry_api_issue_tags(org: str, issue_id, keys: tuple = (), limit: int = 8,
                          token: str | None = None, base: str | None = None) -> dict:
    """Issue tags with frequent values: `{key: [(value, how many times), …]}`.

    Search: issue tags with frequent values, tag value counters of a sentry issue, which browsers hit this issue

    Args:
        keys: keep only these tags; empty — everything the API returned.
    """
    got = sentry_api_request('GET', f'organizations/{org}/issues/{issue_id}/tags/',
                             {'limit': limit}, token=token,
                             base=base or sentry_api_region(org, token))
    return {t['key']: [(v.get('value'), int(v.get('count') or 0))
                       for v in t.get('topValues') or ()]
            for t in got if not keys or t.get('key') in keys}


def sentry_api_issue_latest(org: str, issue_id, token: str | None = None,
                            base: str | None = None) -> dict:
    """The latest issue event: `{title, message, exception, tags}`.

    Search: latest event of the sentry issue, newest exception message and tags, what did this issue throw last

    Returns:
        `exception` — a `{'type', 'value', 'frames'}` list, `frames` — tuples
        `(filename, lineNo, function)`, the last 12 (the bottom of the stack);
        `tags` — a `{key: value}` dict; `message` — the message-entry text if
        present (for pure exception events — '').
    """
    ev = sentry_api_request('GET', f'organizations/{org}/issues/{issue_id}/events/latest/',
                            token=token, base=base or sentry_api_region(org, token))
    exceptions, message = [], ''
    for entry in ev.get('entries') or ():
        data = entry.get('data') or {}
        if entry.get('type') == 'exception':
            for val in data.get('values') or ():
                exceptions.append({
                    'type': val.get('type', ''),
                    'value': val.get('value', ''),
                    'frames': [(f.get('filename', ''), f.get('lineNo'), f.get('function', ''))
                               for f in (val.get('stacktrace') or {}).get('frames') or ()][-12:],
                })
        elif entry.get('type') == 'message':
            message = data.get('formatted') or data.get('message') or ''
    return {'title': ev.get('title', ''), 'message': message, 'exception': exceptions,
            'tags': {t.get('key'): t.get('value') for t in ev.get('tags') or ()}}


def sentry_api_event_counts(org: str, project, start: str, end: str, query: str = '',
                            fields: tuple = ('release', 'issue'),
                            token: str | None = None, base: str | None = None) -> list:
    """Event counters over a window (Discover): `[{<fields>, 'count': N}, …]`.

    Search: event counters over a window, discover query counts by fields, how many events per group per day, Sentry API: количество событий по релизу, event count by release

    Args:
        project: the project id.
        start, end: window bounds in ISO (`2026-12-01T00:00:00`).
        fields: what to group by (`release`, `issue`, …); the counter is added itself.

    ⚠ Only accepted events are counted: Sentry does not store rate-limited ones and
    they never reach the counter — that explains a gap against "how many there were".
    """
    params = [('field', f) for f in fields] + [('field', 'count()')]
    if query:
        params.append(('query', query))
    params += [('project', project), ('start', start), ('end', end)]
    got = sentry_api_request('GET', f'organizations/{org}/events/', params,
                             token=token, base=base or sentry_api_region(org, token))
    return [{**{f: row.get(f) for f in fields}, 'count': row.get('count()')}
            for row in got.get('data') or ()]


def sentry_api_issue_resolve(org: str, issue_id, in_release: str = '',
                             token: str | None = None, base: str | None = None) -> dict:
    """Resolve an issue; with `in_release` — as resolved in a release.

    Search: resolve a sentry issue, mark the issue resolved in release, close the error group, Sentry API: issues, количество событий по релизу, resolve, event count by release, top issues

    Raises:
        SentryForbidden: the token lacks the `event:write` scope (a read-only token
            does not write) — the message names the required scope.
    """
    body = {'status': 'resolved'}
    if in_release:
        body['statusDetails'] = {'inRelease': in_release}
    return sentry_api_request('PUT', f'organizations/{org}/issues/{issue_id}/',
                              body=body, token=token,
                              base=base or sentry_api_region(org, token))


def sentry_api_format_issues(rows: list) -> str:
    """Top issues as lines: `count users firstSeen lastSeen project shortId | culprit | title`.

    Search: top issues as readable lines, issue table with counts users and titles, sentry issues for the report
    """
    out = []
    for r in rows:
        proj = r.get('project')
        slug = proj.get('slug', '') if isinstance(proj, dict) else (proj or '')
        out.append(f"{int(r.get('count') or 0):>6} {int(r.get('userCount') or 0):>4}"
                   f" {str(r.get('firstSeen', ''))[:16]} {str(r.get('lastSeen', ''))[:16]}"
                   f" {slug} " + ' | '.join([r.get('shortId') or '',
                                            (r.get('culprit') or '')[:60],
                                            (r.get('title') or '')[:110]]))
    return '\n'.join(out)


def _num(value, default: int = 0) -> int:
    """A number from a CLI string; junk — `default`."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _cli(argv=None):
    ap = ToolArgumentParser(description=__doc__.split('\n')[1])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--org', required=True, help='the org slug; it finds its own region')
    common.add_argument('--token-env', default='SENTRY_API_TOKEN',
                        help='the token env var; else ~/.config/sentry_token')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('top', parents=[common], help='top issues by frequency')
    p.add_argument('--project', default='-1', help='the project id or -1 (all)')
    p.add_argument('--period', default='24h', help='the stats window: 24h, 72h, 7d…')
    p.add_argument('--limit', type=int, default=15)
    p.add_argument('--query', default='is:unresolved')

    p = sub.add_parser('issue', parents=[common], help='the issue card by SHORT-ID')
    p.add_argument('short_id', help='a short id like <PROJECT>-123')
    p.add_argument('--tags', action='store_true', help='add tags with frequent values')
    p.add_argument('--latest', action='store_true', help='add the exception and frames')

    p = sub.add_parser('counts', parents=[common], help='event counters over a window (Discover)')
    p.add_argument('--project', required=True, help='the project id')
    p.add_argument('--start', required=True, help='the window start, ISO')
    p.add_argument('--end', required=True, help='the window end, ISO')
    p.add_argument('--query', default='')
    p.add_argument('--fields', default='release,issue', help='comma separated')

    p = sub.add_parser('resolve', parents=[common], help='resolve an issue by SHORT-ID')
    p.add_argument('short_id', help='a short id like <PROJECT>-123')
    p.add_argument('--in-release', default='', help='resolve as fixed in release')

    sub.add_parser('projects', parents=[common], help='the org projects')

    a = ap.parse_args(argv)
    tok = sentry_api_token(a.token_env)
    base = sentry_api_region(a.org, tok)

    if a.cmd == 'top':
        rows = sentry_api_issues_top(a.org, project=_num(a.project, -1), period=a.period,
                                     query=a.query, limit=a.limit, token=tok, base=base)
        print(sentry_api_format_issues(rows))
    elif a.cmd == 'issue':
        card = sentry_api_issue(a.org, a.short_id, token=tok, base=base)
        print(f"{card.get('id')} {card.get('shortId')} [{card.get('level')}] "
              f"count={card.get('count')} users={card.get('userCount')} "
              f"{str(card.get('title', ''))[:110]}")
        if a.tags:
            for key, values in sentry_api_issue_tags(a.org, card['id'],
                                                     token=tok, base=base).items():
                print(f'  {key}: ' + ', '.join(f'{v} ({n})' for v, n in values))
        if a.latest:
            last = sentry_api_issue_latest(a.org, card['id'], token=tok, base=base)
            for text in ([last['message'] or last['title']]
                         + [f"{e['type']}: {e['value']}" for e in last['exception']]):
                print(f'  {str(text)[:160]}')
            for e in last['exception']:
                for file, line, func in e['frames']:
                    print(f'    {file}:{line} in {func}')
    elif a.cmd == 'counts':
        rows = sentry_api_event_counts(a.org, _num(a.project, -1), a.start, a.end,
                                       query=a.query,
                                       fields=tuple(f for f in a.fields.split(',') if f),
                                       token=tok, base=base)
        for row in rows:
            print(' '.join(f'{k}={row[k]}' for k in row))
    elif a.cmd == 'resolve':
        card = sentry_api_issue(a.org, a.short_id, token=tok, base=base)
        res = sentry_api_issue_resolve(a.org, card['id'], in_release=a.in_release,
                                       token=tok, base=base)
        print(f"{a.short_id} → {res.get('status')}")
    else:
        for pr in sentry_api_projects(a.org, token=tok, base=base):
            print(f"{pr.get('slug')}\t{pr.get('id')}")


if __name__ == '__main__':
    _cli()
