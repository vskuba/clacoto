"""The Clacoto section of the stats report: the suite's own health over time.

Search: clacoto suite stats, tests run section, suite runs per day, full suite duration,
slowest tests, failing runs, test count over time, backfill suite history from integrate,
suite memory peak per day, tests memory event trend.

One source is the `tests.run` journal event the isolation plugin writes per pytest session
(counts, seconds, workers, trigger, the slowest ids). Before that event existed the integration
loop already ran the suite: its `deploy.integrate` test step carries pytest's machine summary
line ('8204 passed … in 112 s'), parsed here as a backfill — marked `backfill`, never mixed with
a live run of the same era. A repo's integrate test steps are backfilled only up to its first
`tests.run` event; from then on the plugin's event is the source of truth (no double count).

The second source is the `tests.memory` event the same plugin writes: the peak RSS of each
worker summed into `total_mib`. Full-suite events set the day's `mem_peak_mib` to their max
(partial runs measure a slice, so they never lower the trend; a legacy event without the
`suite` key counts as full).

The buckets are per day×repo (the repo name the plugin resolved to the git main checkout), so the
report's project filter narrows them like every other section. `tests_collected` and the per-day
median duration are latest-value facts (overwritten, not summed); the run counts and the duration
lists are additive. The console-style failing-run log and the slowest-test table read item maps.
"""
import re
from datetime import datetime

# The trigger labels a suite run carries; the per-day run counts split by them.
TESTS_RUN_TRIGGERS = ('integrate', 'precheck', 'manual')
# The outcome words pytest's summary line uses, mapped to the payload's count fields.
_SUMMARY_WORDS = (('passed', 'passed'), ('failed', 'failed'), ('skipped', 'skipped'),
                  ('errors', 'errors?'), ('xfailed', 'xfailed'), ('xpassed', 'xpassed'))
# A summary line always names the duration ('in 112.34s' or 'in 0:01:52'); the gate below uses it.
_SUMMARY_DURATION = re.compile(r'\bin\s+(?:[\d.]+\s*s|\d+:\d{2}(?::\d{2})?)\b')


def tool_stats_tests_collect(journal: list, data: dict, items: dict) -> None:
    """Fill the Clacoto section's per-day×repo buckets from `tests.run` events and the integrate
    backfill; `data`/`items` are the section's own dicts (filled in place).

    Search: collect clacoto suite buckets, tests run section data, backfill integrate test steps,
    suite memory peak events.
    """
    runs = [e for e in journal if e.get('kind') == 'tests.run']
    steps = [e for e in journal if e.get('kind') == 'deploy.integrate'
             and str((e.get('payload') or {}).get('step') or '') == 'test']
    # The era boundary per repo: integrate test steps at or after the first live tests.run are
    # covered by the plugin's events — backfill only the history before it (no double count).
    first_run: dict = {}
    for event in runs:
        repo = str((event.get('payload') or {}).get('repo') or '') or '(unknown)'
        t = float(event.get('t') or 0)
        first_run[repo] = min(first_run.get(repo, t), t)
    records = [_tests_run_record(e) for e in runs]
    for event in steps:
        repo = str((event.get('payload') or {}).get('repo') or '') or '(unknown)'
        t = float(event.get('t') or 0)
        if repo in first_run and t >= first_run[repo]:
            continue
        records.append(_integrate_backfill_record(event))
    records.sort(key=lambda rec: rec['t'])
    for rec in records:
        _tests_bucket(rec, data, items)
    _tests_memory_bucket(journal, data)
    _tests_day_medians(data)


def tool_stats_tests_summary_line(line: str) -> str:
    """The line when it is pytest's machine summary (a duration plus outcome counts, or the
    'no tests ran' notice), else '' — the gate that keeps people's test talk out of the journal.

    Search: recognize pytest summary line, gate test step summary for the journal.
    """
    if not line or not _SUMMARY_DURATION.search(line):
        return ''
    if 'no tests ran' in line:
        return line
    if any(re.search(r'\d+\s+' + word + r'\b', line) for _field, word in _SUMMARY_WORDS):
        return line
    return ''


def _tests_run_record(event: dict) -> dict:
    """One live `tests.run` event as a suite-run record.

    Search: tests run event to record, live suite run record.
    """
    p = event.get('payload') or {}
    failed = int(p.get('failed') or 0)
    errors = int(p.get('errors') or 0)
    return {
        't': float(event.get('t') or 0),
        'repo': str(p.get('repo') or '') or '(unknown)',
        'suite': str(p.get('suite') or 'full'),
        'collected': int(p.get('collected') or 0),
        'passed': int(p.get('passed') or 0),
        'failed': failed, 'skipped': int(p.get('skipped') or 0), 'errors': errors,
        'seconds': float(p.get('seconds') or 0),
        'trigger': str(p.get('trigger') or 'manual'),
        'slowest': list(p.get('slowest') or []),
        'backfill': False,
        'ok': failed == 0 and errors == 0 and int(p.get('exitstatus') or 0) == 0,
    }


def _integrate_backfill_record(event: dict) -> dict:
    """One `deploy.integrate` test step as a backfilled suite-run record: the summary line's
    counts and duration where present, the step's seconds and result otherwise.

    Search: backfill suite run from integrate, parse pytest summary counts duration.
    """
    p = event.get('payload') or {}
    counts = _tests_parse_summary(str(p.get('summary') or ''))
    seconds = counts['seconds'] or float(p.get('seconds') or 0)
    ok = str(p.get('result') or '') == 'ok'
    collected = (counts['passed'] + counts['failed'] + counts['skipped']
                 + counts['errors'] + counts['xfailed'] + counts['xpassed'])
    return {
        't': float(event.get('t') or 0),
        'repo': str(p.get('repo') or '') or '(unknown)',
        'suite': 'full',
        'collected': collected,
        'passed': counts['passed'], 'failed': counts['failed'],
        'skipped': counts['skipped'], 'errors': counts['errors'],
        'seconds': round(seconds, 2),
        'trigger': 'integrate', 'slowest': [], 'backfill': True, 'ok': ok,
    }


def _tests_parse_summary(line: str) -> dict:
    """pytest's machine summary line ('8204 passed, 5 skipped in 112.34s', '1 failed in 0:01:52')
    as counts and seconds; an empty or unrecognised line answers zeros.

    Search: parse pytest summary line, passed failed skipped counts duration.
    """
    out = {'passed': 0, 'failed': 0, 'skipped': 0, 'errors': 0,
           'xfailed': 0, 'xpassed': 0, 'seconds': 0.0}
    if not line:
        return out
    for field, word in _SUMMARY_WORDS:
        found = re.search(r'(\d+)\s+' + word + r'\b', line)
        if found:
            out[field] = int(found.group(1))
    found = re.search(r'\bin\s+([\d.]+)\s*s\b', line)
    if found:
        out['seconds'] = float(found.group(1))
    else:
        found = re.search(r'\bin\s+(\d+):(\d{2})(?::(\d{2}))?', line)
        if found:
            a, b, c = found.group(1), found.group(2), found.group(3)
            out['seconds'] = float(int(a) * 3600 + int(b) * 60 + int(c)) if c \
                else float(int(a) * 60 + int(b))
    return out


def _tests_bucket(rec: dict, data: dict, items: dict) -> None:
    """One suite-run record into its day×repo bucket: run counts, pass/fail, duration lists,
    the latest collected count, the failing-run console line and the slowest-test rows.

    Search: bucket suite run per day repo, tests run metrics faillog slowest.
    """
    day = datetime.fromtimestamp(rec['t']).strftime('%Y-%m-%d')
    repo = rec['repo']
    bucket = data.setdefault(day, {}).setdefault(repo, {})
    full = rec['suite'] == 'full'
    bucket['runs'] = bucket.get('runs', 0) + 1
    key = 'runs_full' if full else 'runs_partial'
    bucket[key] = bucket.get(key, 0) + 1
    trigger = rec['trigger'] if rec['trigger'] in TESTS_RUN_TRIGGERS else 'manual'
    tkey = 'runs_' + trigger
    bucket[tkey] = bucket.get(tkey, 0) + 1
    durs = bucket.setdefault('tool_durs', {})
    if full:
        bucket['full_pass' if rec['ok'] else 'full_fail'] = \
            bucket.get('full_pass' if rec['ok'] else 'full_fail', 0) + 1
        if rec['seconds'] > 0:
            durs.setdefault('full', []).append(round(rec['seconds'], 2))
        if rec['collected'] > 0:
            bucket['tests_collected'] = rec['collected']   # latest full run's size, not a sum
    if not rec['ok']:
        bucket['fail_runs'] = bucket.get('fail_runs', 0) + 1
        _tests_faillog(bucket, items, rec, day)
    for slow in rec['slowest']:
        nid = str(slow.get('id') or '')
        sec = float(slow.get('sec') or 0)
        if not nid or sec <= 0:
            continue
        durs.setdefault(nid, []).append(round(sec, 3))
        row = bucket.setdefault('slowest', {}).setdefault(nid, [0])
        row[0] += 1
        items.setdefault('slowest', {}).setdefault(nid, {'short': nid})


def _tests_memory_bucket(journal: list, data: dict) -> None:
    """The `tests.memory` events into the same day×repo buckets: the day's highest suite peak,
    in MiB, from full-suite runs only (a partial run measures a slice, not the suite).

    Search: suite memory peak bucket, tests memory event fold, worker peaks summed MiB.
    """
    for event in journal:
        if event.get('kind') != 'tests.memory':
            continue
        p = event.get('payload') or {}
        if str(p.get('suite') or 'full') == 'partial':
            continue
        workers = p.get('workers') or {}
        peak = float(p.get('total_mib')
                     or (sum(float(one) for one in workers.values()) if workers else 0)
                     or p.get('peak') or 0)
        if peak <= 0:
            continue
        repo = str(p.get('repo') or '') or '(unknown)'
        day = datetime.fromtimestamp(float(event.get('t') or 0)).strftime('%Y-%m-%d')
        bucket = data.setdefault(day, {}).setdefault(repo, {})
        bucket['mem_peak_mib'] = max(float(bucket.get('mem_peak_mib') or 0), round(peak, 1))


def _tests_faillog(bucket: dict, items: dict, rec: dict, day: str) -> None:
    """The console-style line of one failing run: `Tests: <repo> <suite> ✗ N failed · Xs · trigger`.

    Search: failing run console line, tests faillog item.
    """
    if rec['failed']:
        mark = f"✗ {rec['failed']} failed"
    elif rec['errors']:
        mark = f"✗ {rec['errors']} errors"
    else:
        mark = '✗ failed'
    parts = [{'t': f"{rec['repo']} {rec['suite']}", 'k': 'neutral'},
             {'t': mark, 'k': 'failure'},
             {'t': f"· {rec['seconds']:.0f} s", 'k': 'muted'},
             {'t': f"· {rec['trigger']}", 'k': 'muted'}]
    if rec['backfill']:
        parts.append({'t': '· backfill', 'k': 'muted'})
    key = f"{rec['repo']}|{rec['t']:.3f}|{day}"
    bucket.setdefault('faillog', {})[key] = [1, rec['t']]
    items.setdefault('faillog', {}).setdefault(key, {'word': 'Tests', 'parts': parts,
                                                     'project': rec['repo']})


def _tests_day_medians(data: dict) -> None:
    """The per-day median full-suite duration (a latest-value fact for the duration-per-day chart).

    Search: per day median full suite duration, tests duration chart metric.
    """
    from clacoto.tool_.tool_stats import _tool_stats_quantile  # noqa: PLC0415 — avoid the import cycle
    for day in data.values():
        for bucket in day.values():
            full = (bucket.get('tool_durs') or {}).get('full') or []
            if full:
                bucket['full_sec_median'] = round(_tool_stats_quantile(full, 0.5), 2)