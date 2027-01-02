"""The lekalo14 section of the stats: how often the pattern check ran, where, and what it found.

One source: the `lekalo14.check` journal event that `deploy_lekalo14` writes per run. Runs and faults
are a flow, so a day holds their sum; the size of a repository's description (files, patterns,
validators, rules) is a state, so a day holds the last run's numbers.

Search: lekalo14 runs per day, lekalo14 errors by rule, pattern check statistics per project.
Documentation: tool_stats_sections
"""
import re
import time

from clacoto.tool_.tool_stats_base import _tool_stats_repo_name, tool_stats_base_day_key

TOOL_STATS_LEKALO14_KIND = 'lekalo14.check'
TOOL_STATS_LEKALO14_RUNS_CAP = 500
TOOL_STATS_LEKALO14_UNNAMED = 'Failed without a list of errors'
_STATE = ('files', 'patterns', 'validators', 'rules')
_FINGERPRINT = re.compile(r'(\w+)(?: \S+)? fingerprint\b')
_PRIVATE = re.compile(r'^[a-z0-9]+(?:_[a-z0-9]+)+ |\b(?=\w*\d)[0-9a-f]{8,}\b|\S*/\S*')


def tool_stats_lekalo14_rule(text: str) -> str:
    """The short name of a fault: what changes from one fault to the next is left out, so equal faults add up.

    Search: lekalo14 rule name, group equal pattern errors, short name of a pattern fault.

    A fingerprint fault says whose fingerprint is old; a line of a pattern stays as it is; any other
    text loses its leading name, hashes and paths, and ends at its first comma.
    """
    text = ' '.join(str(text).split())
    if '*' in text:
        return text
    old = _FINGERPRINT.match(text)
    if old:
        return f'{old.group(1).capitalize()} fingerprint is old'
    short = ' '.join(_PRIVATE.sub(' ', text.split(', ')[0]).split())
    return short[:1].upper() + short[1:] if short else text


def tool_stats_lekalo14_collect(journal: list, data: dict, items: dict, bucket_key=None) -> None:
    """Fill the section's day×project buckets, `items.runs` (newest first) and `items.roots`, all in place.

    Search: collect lekalo14 section buckets, list of lekalo14 runs.

    A bucket: `runs`, `failed`, `errors`, `seconds`, the state numbers of the last run, and `by_rule`
    `{rule: [faults, runs]}`, by the short names of `tool_stats_lekalo14_rule`; its sum is `errors`. `bucket_key` — an epoch→key callable; the hour pass gives its own. `items.roots` —
    `{project: {'root': folder}}`, where the last run found the repository. A failed run also
    holds `fixed_t`: the time of the first LATER passing run of the same project, or `None`.
    """
    key_of = bucket_key or tool_stats_base_day_key
    rows = items.setdefault('runs', {})
    rules, roots = items.setdefault('by_rule', {}), items.setdefault('roots', {})
    fixed_by_event = _lekalo14_fixed_times(journal)
    for event in sorted((one for one in journal if one.get('kind') == TOOL_STATS_LEKALO14_KIND),
                        key=lambda one: float(one.get('t') or 0)):
        payload = event.get('payload') or {}
        moment = float(event.get('t') or 0)
        project = _tool_stats_repo_name(str(event.get('cwd') or ''), str(payload.get('repo') or ''))
        if payload.get('root'):
            roots[project] = {'root': str(payload['root'])}
        ok, errors = bool(payload.get('ok')), int(payload.get('errors') or 0)
        seconds, by_rule = float(payload.get('seconds') or 0), {}
        for rule, count in (payload.get('by_rule') or {}).items():
            name = tool_stats_lekalo14_rule(rule)
            by_rule[name] = by_rule.get(name, 0) + int(count)
        if errors > sum(by_rule.values()):
            by_rule[TOOL_STATS_LEKALO14_UNNAMED] = errors - sum(by_rule.values())
        bucket = data.setdefault(key_of(moment), {}).setdefault(project, {})
        for name, value in (('runs', 1), ('failed', int(not ok)), ('errors', errors)):
            bucket[name] = bucket.get(name, 0) + value
        bucket['seconds'] = round(bucket.get('seconds', 0) + seconds, 2)
        bucket.update({name: int(payload[name]) for name in _STATE if payload.get(name) is not None})
        for rule, count in by_rule.items():
            row = bucket.setdefault('by_rule', {}).setdefault(rule, [0, 0])
            row[0] += count
            row[1] += 1
            rules.setdefault(rule, {'short': rule})
        rows[f'{moment:.3f}|{payload.get("repo")}|{payload.get("stage")}'] = {
            't': moment, 'at': time.strftime('%Y-%m-%dT%H:%M', time.localtime(moment)), 'project': project,
            'stage': str(payload.get('stage') or ''), 'ok': ok, 'errors': errors, 'seconds': seconds,
            'fixed_t': fixed_by_event.get(id(event)),
            'rules_hit': [[rule, count] for rule, count in by_rule.items()],
            **({'open_since': str(payload['open_since'])} if payload.get('open_since') else {}),
            **{name: int(payload[name]) for name in _STATE if payload.get(name) is not None}}
    newest = sorted(rows.items(), key=lambda one: -one[1]['t'])[:TOOL_STATS_LEKALO14_RUNS_CAP]
    rows.clear()
    rows.update(newest)


def _lekalo14_fixed_times(journal: list) -> dict:
    """`id(event) -> fixed_t` for every failed `lekalo14.check` event, in one pass.

    Search: fixed time of a failed pattern check, first later passing run, one pass newest oldest.

    Newest to oldest, per project the earliest passing run seen so far (a passing run
    replaces it for older runs); a failed run takes the one seen so far, or `None`. A passing
    run before the failed one and one of another project never fix it.
    """
    earliest_pass: dict = {}
    fixed: dict = {}
    for event in sorted((one for one in journal if one.get('kind') == TOOL_STATS_LEKALO14_KIND),
                        key=lambda one: float(one.get('t') or 0), reverse=True):
        payload = event.get('payload') or {}
        project = _tool_stats_repo_name(str(event.get('cwd') or ''), str(payload.get('repo') or ''))
        if bool(payload.get('ok')):
            earliest_pass[project] = float(event.get('t') or 0)
        else:
            fixed[id(event)] = earliest_pass.get(project)
    return fixed


