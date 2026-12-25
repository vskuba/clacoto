"""The lekalo14 section of the stats: how often the pattern check ran, where, and what it found.

One source: the `lekalo14.check` journal event that `deploy_lekalo14` writes per run. Runs and faults
are a flow, so a day holds their sum; the size of a repository's description (files, patterns,
validators, rules) is a state, so a day holds the last run's numbers.

Search: lekalo14 runs per day, lekalo14 errors by rule, pattern check statistics per project.
Documentation: tool_stats_sections
"""
import time

from clacoto.tool_.tool_stats_base import _tool_stats_repo_name, tool_stats_base_day_key

TOOL_STATS_LEKALO14_KIND = 'lekalo14.check'
TOOL_STATS_LEKALO14_RUNS_CAP = 500
_STATE = ('files', 'patterns', 'validators', 'rules')


def tool_stats_lekalo14_collect(journal: list, data: dict, items: dict, bucket_key=None) -> None:
    """Fill the section's day×project buckets, `items.runs` (newest first) and `items.roots`, all in place.

    Search: collect lekalo14 section buckets, list of lekalo14 runs.

    A bucket: `runs`, `failed`, `errors`, `seconds`, the state numbers of the last run, and `by_rule`
    `{rule: [faults, runs]}`. `bucket_key` — an epoch→key callable; the hour pass gives its own. `items.roots` —
    `{project: {'root': folder}}`, where the last run found the repository.
    """
    key_of = bucket_key or tool_stats_base_day_key
    rows = items.setdefault('runs', {})
    rules, roots = items.setdefault('by_rule', {}), items.setdefault('roots', {})
    for event in sorted((one for one in journal if one.get('kind') == TOOL_STATS_LEKALO14_KIND),
                        key=lambda one: float(one.get('t') or 0)):
        payload = event.get('payload') or {}
        moment = float(event.get('t') or 0)
        project = _tool_stats_repo_name(str(event.get('cwd') or ''), str(payload.get('repo') or ''))
        if payload.get('root'):
            roots[project] = {'root': str(payload['root'])}
        ok, errors = bool(payload.get('ok')), int(payload.get('errors') or 0)
        seconds, by_rule = float(payload.get('seconds') or 0), payload.get('by_rule') or {}
        bucket = data.setdefault(key_of(moment), {}).setdefault(project, {})
        for name, value in (('runs', 1), ('failed', int(not ok)), ('errors', errors)):
            bucket[name] = bucket.get(name, 0) + value
        bucket['seconds'] = round(bucket.get('seconds', 0) + seconds, 2)
        bucket.update({name: int(payload[name]) for name in _STATE if payload.get(name) is not None})
        for rule, count in by_rule.items():
            row = bucket.setdefault('by_rule', {}).setdefault(str(rule), [0, 0])
            row[0] += int(count)
            row[1] += 1
            rules.setdefault(str(rule), {'short': str(rule)})
        rows[f'{moment:.3f}|{payload.get("repo")}|{payload.get("stage")}'] = {
            't': moment, 'at': time.strftime('%Y-%m-%dT%H:%M', time.localtime(moment)), 'project': project,
            'stage': str(payload.get('stage') or ''), 'ok': ok, 'errors': errors, 'seconds': seconds,
            'rules_hit': [[str(rule), int(count)] for rule, count in by_rule.items()],
            **({'open_since': str(payload['open_since'])} if payload.get('open_since') else {}),
            **{name: int(payload[name]) for name in _STATE if payload.get(name) is not None}}
    newest = sorted(rows.items(), key=lambda one: -one[1]['t'])[:TOOL_STATS_LEKALO14_RUNS_CAP]
    rows.clear()
    rows.update(newest)
