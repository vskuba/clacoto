"""The lint-debt slice of the Code lint stats section: per-rule `--full` counts over time.

Search: lint debt stats, per rule debt counts over time, lint debt table data,
debt trend per repo, ratchet trail in the report, lint debt total per day.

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

Alongside the per-rule map each day×repo bucket carries a `lint_debt_total` metric — the sum
of the day's latest per-rule counts — so the section can draw the total-debt trend over the
interval (a snapshot total per day, not a sum of snapshots across days).
"""
from clacoto.tool_.tool_stats_base import tool_stats_base_day_key

from clacoto.tool_.tool_stats_base import _tool_stats_repo_name


def tool_stats_lint_collect(journal: list, data: dict, items: dict,
                            bucket_key=None) -> None:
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
    for event in events:
        _lint_debt_bucket(event, data, items, _key)
    _lint_debt_totals(data)


def _lint_debt_bucket(event: dict, data: dict, items: dict,
                      key=tool_stats_base_day_key) -> None:
    """One `lint.debt` event into its day×repo bucket: per rule the latest count and its stamp.

    Search: bucket lint debt per day repo, latest debt count per rule.

    ⚠ Events arrive sorted by time, so a later run of the same day overwrites the earlier
    count — the bucket holds the day's last snapshot, not a sum of snapshots.
    """
    payload = event.get('payload') or {}
    repo = _tool_stats_repo_name(str(event.get('cwd') or ''), str(payload.get('repo') or ''))
    t = float(event.get('t') or 0)
    day = key(t)
    bucket = data.setdefault(day, {}).setdefault(repo, {})
    debt = bucket.setdefault('lint_debt', {})
    metas = items.setdefault('lint_debt', {})
    for rule, count in (payload.get('counts') or {}).items():
        key = f'{rule}|{repo}'
        debt[key] = [int(count), t]
        metas.setdefault(key, {'short': str(rule), 'project': repo})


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
