"""The lint-debt slice of the Code lint stats section: per-rule `--full` counts over time.

Search: lint debt stats, per rule debt counts over time, lint debt table data,
debt trend per repo, ratchet trail in the report, lint debt total per day.
Documentation: tool_stats_sections

One source is the `lint.debt` journal event the deploy precheck writes per run (the ratchet's
trail, `docs/tool/code_lint.md`): a repo name and a `{rule: count}` map of the whole-tree debt.
The counts are a **snapshot**, not a flow — a rule's debt is the latest run's count, never a
sum over runs. So each day×repo bucket keeps, per rule, the latest count and its timestamp
(`[count, t]`, overwritten as later runs of the day arrive); the report's table reads the
latest value across the interval and its delta against the previous interval.

The bucket map is keyed `rule|repo` (globally unique, so the section-wide item meta map does
not collide across repos); the meta carries the bare rule as its label and the repo as a
column. The buckets are per day×repo like every other section, so the project filter narrows
them the same way.

Alongside the per-rule map each day×repo bucket carries a `lint_debt_total` metric — the sum
of the day's latest per-rule counts — so the section can draw the total-debt trend over the
interval (a snapshot total per day, not a sum of snapshots across days).

Since 20.12 the day view also CARRIES (data bug 2 of the guard-rail review): a repo not linted
on a day still stands in that day's sum with its last whole measurement, so a quiet day reads
as flat debt, never as a −62 % fall; the rows keep their measured timestamps.
"""
import os

from clacoto.tool_.tool_stats_base import tool_stats_base_day_key

from clacoto.tool_.tool_stats_base import _tool_stats_repo_name


def tool_stats_lint_collect(journal: list, data: dict, items: dict,
                            bucket_key=None, now: float = 0.0) -> None:
    """Fill the Code lint section's lint-debt buckets from `lint.debt` events; `data`/`items`
    are the section's own dicts (filled in place).

    Search: collect lint debt buckets, lint debt section data, per rule debt snapshot,
    lint debt total per day.

    Each day×repo bucket holds the per-rule latest snapshot (`lint_debt`) and the day's total
    debt (`lint_debt_total`, the sum of those latest counts) for the trend widget. `bucket_key` —
    the rolling-24 h pass buckets the same latest-snapshot rule by hour instead of day.
    """
    _key = bucket_key or tool_stats_base_day_key
    events = sorted((e for e in journal if e.get('kind') == 'lint.debt'),
                    key=lambda e: float(e.get('t') or 0))
    import time as _time                                    # noqa: PLC0415 — the fallback clock
    # One snapshot per REAL repository, then a sum per display bucket. A bucket may stand for
    # several external/old-core repos (B1); keeping the snapshot per real repository means one
    # repo's run never retires another repo's rules, and their counts add instead of overwrite.
    snapshots: dict = {}
    bucket_seen: dict = {}
    for event in events:
        payload = event.get('payload') or {}
        repo = _tool_stats_repo_name(str(event.get('cwd') or ''),
                                     str(payload.get('repo') or ''))
        raw_repo = str(payload.get('repo') or '').strip()
        if raw_repo:
            actual = 'repo:' + raw_repo
        else:
            cwd = str(event.get('cwd') or '')
            actual = ('cwd:' + os.path.realpath(cwd)) if cwd else 'repo:'
        counts = {str(rule): int(count) for rule, count in (payload.get('counts') or {}).items()}
        snapshots[actual] = {'bucket': repo, 'counts': counts,
                             't': float(event.get('t') or 0)}
        totals, stamps = {}, {}
        for member in snapshots.values():
            if member['bucket'] != repo:
                continue
            for rule, count in member['counts'].items():
                totals[rule] = totals.get(rule, 0) + count
                stamps[rule] = max(stamps.get(rule, 0.0), member['t'])
        prior = bucket_seen.get(repo, set())
        retired = [rule for rule in prior if rule not in totals]
        bucket_seen[repo] = set(prior) | set(totals)
        _lint_debt_bucket(event, data, items, _key, retired=retired, repo_label=repo,
                          counts=totals, stamps=stamps)
    if bucket_key is None:
        # day-shaped only: an hour never invents from a missing hour
        _lint_debt_carry(data, float(now or _time.time()))
        _lint_debt_repo_meta(data, items)
    _lint_debt_totals(data)


def _lint_debt_bucket(event: dict, data: dict, items: dict,
                      key=tool_stats_base_day_key, retired=(), repo_label: str = '',
                      counts: dict | None = None, stamps: dict | None = None) -> None:
    """One `lint.debt` event into its day×repo bucket: per rule the latest count and its stamp.

    Search: bucket lint debt per day repo, latest debt count per rule.

    ⚠ Events arrive sorted by time, so a later run of the same day overwrites the earlier
    count — the bucket holds the day's last snapshot, not a sum of snapshots. A rule the latest
    both whole snapshot no longer reports is retired at that snapshot's timestamp with a zero:
    it stays known for history but never inflates the current `biggest_rule` or the rule bars.
    """
    payload = event.get('payload') or {}
    repo = repo_label or _tool_stats_repo_name(str(event.get('cwd') or ''),
                                               str(payload.get('repo') or ''))
    t = float(event.get('t') or 0)
    day = key(t)
    bucket = data.setdefault(day, {}).setdefault(repo, {})
    debt = bucket.setdefault('lint_debt', {})
    metas = items.setdefault('lint_debt', {})
    source = counts if counts is not None else (payload.get('counts') or {})
    for rule, count in source.items():
        key = f'{rule}|{repo}'
        debt[key] = [int(count), float((stamps or {}).get(rule, t))]
        metas.setdefault(key, {'short': str(rule), 'project': repo})
    for rule in retired:
        key = f'{rule}|{repo}'
        debt[key] = [0, t]
        metas.setdefault(key, {'short': str(rule), 'project': repo})
    # The day's measurement facts ride the event itself, not the carry: a carried day was not
    # measured, so it keeps no `lint_measured`/`lint_stop`/`lint_top_files` (not recorded, never
    # a carried zero). An old event without `stop`/`top_files` reads the same way.
    bucket['lint_measured'] = 1
    measured = bucket.setdefault('lint_measured_repos', [])
    raw_repo = str(payload.get('repo') or '').strip()
    if raw_repo and raw_repo not in measured:
        measured.append(raw_repo)
    if 'stop' in payload:
        bucket['lint_stop'] = int(payload.get('stop') or 0)
    if payload.get('top_files'):
        bucket['lint_top_files'] = {str(one.get('file')): int(one.get('count') or 0)
                                    for one in payload['top_files'] if one.get('file')}


def _lint_debt_carry(data: dict, now: float) -> None:
    """Each repo\'s last measured rule set rides every day until today (data bug 2).

    Search: lint debt carry last measurement forward, day total drops repos, false debt fall.

    The debt counts are a STATE: a repo linted on Tuesday still carries the same debt on
    Wednesday. The old read summed only the repos that happened to be linted each day, so the
    trend fell 5,960 to 2,255 while the real debt was flat — a quiet day looked like a -62 %
    victory. The series runs from each repo\'s first measurement day to TODAY, carrying the
    latest whole snapshot with its ORIGINAL timestamps: the row says when it was measured, and
    a newer event overwrites the carried map where one lands. HOUR keys never carry (the
    hourly view shows the hours that actually measured); a repo enters the sum from its first
    measurement day only — before it nothing was known, and inventing a baseline would be a lie.
    """
    from datetime import date, timedelta                       # noqa: PLC0415 — the day series
    days = sorted(one for one in data if 'T' not in one)
    if not days:
        return
    first = date.fromisoformat(days[0])
    last_day = tool_stats_base_day_key(now)
    last: dict = {}
    day = first
    while True:
        key = day.isoformat()
        by_repo = data.setdefault(key, {})
        for repo, bucket in data.get(key, {}).items():
            if bucket.get('lint_debt'):
                last[repo] = bucket['lint_debt']
        for repo, debt in last.items():
            bucket = by_repo.setdefault(repo, {})
            bucket.setdefault('lint_debt', dict(debt))
        if key >= last_day:
            break
        day = day + timedelta(days=1)


def _lint_debt_repo_meta(data: dict, items: dict) -> None:
    """Per-repo row metadata for the Lint repos table: the measured span and rule count.

    Search: lint repos rows, lint first measurement date, per-repo lint table metadata.

    The rows come from the buckets (each repo carries its latest snapshot and original stamps);
    `items.projects` gives the plain table a complete row list instead of the tools/search
    project list, with the first measurement day the page documents as the debt baseline.
    """
    span: dict = {}
    for day, by_repo in data.items():
        if 'T' in str(day):
            continue
        for repo, bucket in (by_repo or {}).items():
            if not bucket.get('lint_debt'):
                continue
            stamps = [float(row[1]) for row in bucket['lint_debt'].values()
                      if isinstance(row, (list, tuple)) and len(row) > 1]
            first_t = min(stamps) if stamps else 0.0
            last_t = max(stamps) if stamps else 0.0
            one = span.setdefault(repo, {'first': day, 'last': day, 'first_t': first_t,
                                         'last_t': last_t, 'rules': set()})
            one['rules'].update(str(key).split('|', 1)[0] for key in bucket['lint_debt'])
            if first_t and first_t < one['first_t']:
                one['first_t'] = first_t
            if last_t > one['last_t']:
                one['last_t'] = last_t
    if not span:
        return
    rows = items.setdefault('projects', {})
    for repo, one in span.items():
        from datetime import datetime                                    # noqa: PLC0415
        first_day = datetime.fromtimestamp(one['first_t']).strftime('%Y-%m-%d') \
            if one['first_t'] else one['first']
        last_day = datetime.fromtimestamp(one['last_t']).strftime('%Y-%m-%d') \
            if one['last_t'] else one['last']
        rows[repo] = {'short': repo, 'name': repo, 'project': repo,
                      'first_measured': first_day, 'last_measured': last_day,
                      'rules': len(one['rules'])}


def _lint_debt_totals(data: dict) -> None:
    """The day's total debt per day×repo bucket: the sum of its latest per-rule counts.

    Search: lint debt total per day, sum latest rule counts, debt trend metric.

    Runs after every event landed, so each bucket's `lint_debt` map already holds the day's
    last snapshot per rule; the total is their sum (a snapshot total, never a sum across runs).
    """
    for day in data.values():
        for bucket in day.values():
            debt = bucket.get('lint_debt') or {}
            bucket['lint_debt_total'] = sum(int(row[0]) for row in debt.values())
