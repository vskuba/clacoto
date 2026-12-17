"""The lint-debt slice of the Clacoto stats section: per-rule `--full` counts over time.

Search: lint debt stats, per rule debt counts over time, lint debt table data,
debt trend per repo, ratchet trail in the report.

One source is the `lint.debt` journal event the deploy precheck writes per run (the ratchet's
trail, `docs/tool_pattern.md`): a repo name and a `{rule: count}` map of the whole-tree debt.
The counts are a **snapshot**, not a flow — a rule's debt is the latest run's count, never a
sum over runs. So each day×repo bucket keeps, per rule, the latest count and its timestamp
(`[count, t]`, overwritten as later runs of the day arrive); the report's table reads the
latest value across the interval and its delta against the previous interval.

The bucket map is keyed `rule|repo` (globally unique, so the section-wide item meta map does
not collide across repos); the meta carries the bare rule as its label and the repo as a
column. The buckets are per day×repo like every other section, so the project filter narrows
them the same way.
"""
from datetime import datetime


def tool_stats_lint_collect(journal: list, data: dict, items: dict) -> None:
    """Fill the Clacoto section's lint-debt buckets from `lint.debt` events; `data`/`items`
    are the section's own dicts (filled in place).

    Search: collect lint debt buckets, lint debt section data, per rule debt snapshot.
    """
    events = sorted((e for e in journal if e.get('kind') == 'lint.debt'),
                    key=lambda e: float(e.get('t') or 0))
    for event in events:
        _lint_debt_bucket(event, data, items)


def _lint_debt_bucket(event: dict, data: dict, items: dict) -> None:
    """One `lint.debt` event into its day×repo bucket: per rule the latest count and its stamp.

    Search: bucket lint debt per day repo, latest debt count per rule.

    ⚠ Events arrive sorted by time, so a later run of the same day overwrites the earlier
    count — the bucket holds the day's last snapshot, not a sum of snapshots.
    """
    payload = event.get('payload') or {}
    repo = str(payload.get('repo') or '') or '(unknown)'
    t = float(event.get('t') or 0)
    day = datetime.fromtimestamp(t).strftime('%Y-%m-%d')
    bucket = data.setdefault(day, {}).setdefault(repo, {})
    debt = bucket.setdefault('lint_debt', {})
    metas = items.setdefault('lint_debt', {})
    for rule, count in (payload.get('counts') or {}).items():
        key = f'{rule}|{repo}'
        debt[key] = [int(count), t]
        metas.setdefault(key, {'short': str(rule), 'project': repo})
