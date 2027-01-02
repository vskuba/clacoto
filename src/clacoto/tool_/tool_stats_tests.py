"""The Tests section of the stats report: the suite's own health over time.

Search: tests page section, clacoto suite stats, tests run section, suite runs per day,
fast runs per day, full suite duration, slowest tests, failing runs, test count over time,
backfill suite history from integrate, suite memory peak per day, worker peak per day,
memory cap line, tests memory event trend, module test coverage percent, full-suite slots widget,
machine slot cap source, slot wait seconds sum p95, who holds a full-suite slot now.
Documentation: tool_stats_sections

One source is the `tests.run` journal event the isolation plugin writes per pytest session
(counts, seconds, workers, trigger, the fast marker, the slot wait, the slowest ids). Before that event existed
the integration loop already ran the suite: its `deploy.integrate` test step carries pytest's
machine summary line ('8204 passed … in 112 s'), parsed here as a backfill — marked `backfill`,
never mixed with a live run of the same era. A repo's integrate test steps are backfilled only
up to its first `tests.run` event; from then on the plugin's event is the source of truth (no
double count). A run started with the `--fast` selection of `deploy_integrate` carries `fast:
true` (recorded at the source: the isolation plugin reads `CLACOTO_TESTS_FAST`, which the loop
sets only when the selected paths reached the command), so `runs_fast` is a subset of the day's
runs, never a fourth trigger.

The second source is the `tests.memory` event the same plugin writes: the peak RSS of each
worker summed into `total_mib`, the per-worker map, and the run's own ceiling `cap_mib` read
from the process cgroup (0 — the run knew no cap). Full-suite events set the day's
`mem_peak_mib` (summed) and `mem_worker_peak_mib` (the highest single worker) to their max
(partial runs measure a slice, so they never lower the trend; a legacy event without the
`suite` key counts as full); `mem_cap_mib`/`mem_look_mib` keep the day's latest cap so the
chart can draw the cap line and the 85 % look threshold the deploy precheck judges against.

The third source is the code itself: `tool_stats_coverage_collect` counts, per repo the stats
knows, the tool modules that have a co-located `<module>_test.py` over all tool modules — the
honest definition, stated on the page (a module is TESTED when its sibling test file exists;
no claim about which lines a test executes). Each collection records a `tests.coverage` journal
event once per repo per day (only when the number moved), so the percent grows its own trend
line over time.

Who started a run is a reading of its own, `tool_stats_tests_callers_collect`: every other number
here leaves out the work of cards, this one counts every run, partial ones too, because a card is
an answer to "who runs the tests". `by_caller` of a bucket is `{caller: [runs, not passed, seconds,
peak MiB, tests passed, tests failed, errors, workers of the peak run]}`; a caller is `landing` for the integrate trigger,
else the session id of the event, and `unknown` without one, and its item names the kind.

`tool_stats_tests_remarkable_collect` lists runs one by one, for the question "what failed": the
latest runs that did not pass and the largest ones, with the names of the failed tests.

The buckets are per day×repo (the repo name the plugin resolved to the git main checkout), so the
report's project filter narrows them like every other section. `tests_collected` and the per-day
median duration are latest-value facts (overwritten, not summed); the run counts and the duration
lists are additive. The console-style failing-run log and the slowest-test table read item maps.

The fourth source is the machine itself: the `slots` widget of the Tests page shows the machine-wide
cap on concurrent full-suite runs (`CLACOTO_TESTS_SLOTS` env > the setting stored next to the slot
locks > the default), who holds a slot right now (the live lock files: repo, branch/card, start,
pid) and, over the interval, the slot-wait the `tests.run` events recorded (`slot_wait_s` — sum,
p95, the waited runs). The live part is a read of the pool at collection time (`tool_stats_tests_-
slots_state`), the history part rides the day×repo buckets like every other metric.
"""
import os
import re
from datetime import datetime
from pathlib import Path

from clacoto.clacoto.clacoto_journal import TOOL_USAGE_DSH_SESSION_PREFIX
from clacoto.tool_.tool_stats_base import (TOOL_STATS_OTHER_BUCKET, _tool_stats_is_repo,
                                           _tool_stats_main_root,
                                           _tool_stats_not_a_project_name, _tool_stats_project_index,
                                           _tool_stats_quantile, _tool_stats_repo_name,
                                           tool_stats_base_day_key)

# The trigger labels a suite run carries; the per-day run counts split by them.
TESTS_RUN_TRIGGERS = ('integrate', 'precheck', 'manual', 'deploy_tests')
# The share of the run's memory cap at which the precheck says `look` — the same ratio
# (`DEPLOY_PRECHECK_MEMORY_RATIO`), drawn here as the threshold line of the memory chart.
TESTS_MEM_LOOK_RATIO = 0.85
# The memory event follows the run event of the same process at once; a longer gap is another run.
TESTS_MEMORY_AFTER_RUN_S = 5.0
# How many runs the list of remarkable runs keeps: the latest that did not pass, the largest others.
TESTS_REMARKABLE_FAILED = 4000
TESTS_REMARKABLE_LARGE = 30
# How many heavy observations the item map keeps: the newest ones, one per heavy test per run.
TESTS_HEAVY_KEEP = 30000
# Folders of experiments: a copy there is no repository, whatever its folder is called.
TESTS_TEMPORARY_ROOTS = ('/tmp/', '/var/tmp/')
# cwd -> git main root, so a journal with many runs asks git once per folder.
_tests_event_root_cache: dict = {}
# The outcome words pytest's summary line uses, mapped to the payload's count fields.
_SUMMARY_WORDS = (('passed', 'passed'), ('failed', 'failed'), ('skipped', 'skipped'),
                  ('errors', 'errors?'), ('xfailed', 'xfailed'), ('xpassed', 'xpassed'))
# A summary line always names the duration ('in 112.34s' or 'in 0:01:52'); the check below uses it.
_SUMMARY_DURATION = re.compile(r'\bin\s+(?:[\d.]+\s*s|\d+:\d{2}(?::\d{2})?)\b')


def tool_stats_tests_collect(journal: list, data: dict, items: dict, bucket_key=None) -> None:
    """Fill the Tests section's per-day×repo buckets from `tests.run` events and the integrate
    backfill; `data`/`items` are the section's own dicts (filled in place).

    Search: collect tests section buckets, tests run section data, backfill integrate test steps,
    suite memory peak events, fast runs count.

    `bucket_key` — an optional epoch→key callable overriding the day bucket (the rolling-24 h
    pass of the report model passes `tool_stats_base_hour_key`); default: the local day key.
    """
    _key = bucket_key or tool_stats_base_day_key
    runs = [e for e in journal if e.get('kind') == 'tests.run']
    steps = [e for e in journal if e.get('kind') == 'deploy.integrate'
             and str((e.get('payload') or {}).get('step') or '') == 'test']
    # The era boundary per repo: integrate test steps at or after the first live tests.run are
    # covered by the plugin's events — backfill only the history before it (no double count).
    first_run: dict = {}
    for event in runs:
        repo = _tool_stats_repo_name(str(event.get('cwd') or ''),
                                     str((event.get('payload') or {}).get('repo') or ''))
        t = float(event.get('t') or 0)
        first_run[repo] = min(first_run.get(repo, t), t)
    records = [_tests_run_record(e) for e in runs]
    for event in steps:
        repo = _tool_stats_repo_name(str(event.get('cwd') or ''),
                                     str((event.get('payload') or {}).get('repo') or ''))
        t = float(event.get('t') or 0)
        if repo in first_run and t >= first_run[repo]:
            continue
        records.append(_integrate_backfill_record(event))
    records.sort(key=lambda rec: rec['t'])
    for rec in records:
        _tests_bucket(rec, data, items, _key)
    _tests_memory_bucket(journal, data, items, _key)
    _tests_day_medians(data)


def tool_stats_tests_remarkable_collect(journal: list, items: dict) -> None:
    """Fill the item map `remarkable`: the runs a person asks about, one row each. These are the
    latest runs that did not pass and the runs that took the most memory, whoever started them.

    Search: list of failed test runs, which tests failed, largest test runs by memory,
    failed run fixed by later whole suite, fixed_t of a failed run.

    A row holds `at` (local `YYYY-MM-DDTHH:MM`), the repository, the caller, `ok`, the counts, the
    seconds, the memory in MiB, the pytest workers and the names of the failed tests. The names
    are in the runs written since the event carries them; an older run has none.

    A run that did not pass also holds `fixed_t`: the time of the FIRST later run of the whole
    suite of the same project that ended with no failed test and no error (`suite` `full`,
    `exitstatus` 0), or `None` when no such run is in the journal at all. An ok run holds `None`.
    The state is read over every `tests.run` event, not over the rows kept below: a fixing run
    newer than the chosen interval, or of a project the page has filtered out, still fixes.
    One pass from newest to oldest keeps, per project, the earliest green run seen so far — a
    failed run takes that one, and a green run then replaces it for older runs.
    """
    fixed_by_event = _tests_fixed_times(journal)
    rows, last = [], {}
    for event in sorted(journal, key=lambda e: float(e.get('t') or 0)):
        kind, t = event.get('kind'), float(event.get('t') or 0)
        if kind not in ('tests.run', 'tests.memory'):
            continue
        p = event.get('payload') or {}
        pair = (str(event.get('session') or ''), str(p.get('repo') or ''))
        if kind == 'tests.memory':
            row = last.pop(pair, None)
            if row and t - row['t'] <= TESTS_MEMORY_AFTER_RUN_S:
                row['mib'], row['workers'] = _tests_memory_of_run(p)
            continue
        rec = _tests_run_record(event)
        row = {'t': t, 'at': datetime.fromtimestamp(t).strftime('%Y-%m-%dT%H:%M'),
               'repo': _tests_remarkable_repo(event, rec), 'caller': _tests_caller(rec, pair[0]),
               'suite': rec['suite'], 'ok': rec['ok'], 'collected': rec['collected'],
               'failed': rec['failed'], 'errors': rec['errors'], 'seconds': rec['seconds'],
               'mib': 0.0, 'workers': 0,
               'failing': [str(one.get('id') or '') for one in p.get('failing') or ()],
               'fixed_t': fixed_by_event.get(id(event))}
        last[pair] = row
        rows.append(row)
    keep = [row for row in rows if not row['ok']][-TESTS_REMARKABLE_FAILED:]
    keep += sorted((row for row in rows if row['ok']), key=lambda row: -row['mib'])[:TESTS_REMARKABLE_LARGE]
    items['remarkable'] = {f"{row['t']:.3f}|{row['caller']}": row for row in keep}


def _tests_heavy_limits() -> tuple:
    """The slow/heavy thresholds from the Tests tab settings; defaults 10 s and 200 MiB.

    Search: heavy limits settings slow_seconds memory_mib collector.
    """
    slow, mem = 10.0, 200.0
    try:
        from clacoto_tools.config_.config_setting import config_setting_get  # noqa: PLC0415
        got_slow = config_setting_get('tests.slow_seconds')
        got_mem = config_setting_get('tests.memory_mib')
        if isinstance(got_slow, (int, float)) and not isinstance(got_slow, bool):
            slow = float(got_slow)
        if isinstance(got_mem, (int, float)) and not isinstance(got_mem, bool):
            mem = float(got_mem)
    except Exception:                        # noqa: BLE001 — the limits must not break the page
        pass
    return max(0.0, slow), max(0.0, mem)


def tool_stats_tests_heavy_collect(journal: list, items: dict) -> None:
    """Fill the item maps `heavy` (one observation per heavy test per run) and `heavy_limits`.

    Search: heavy tests observations, slow and heavy item map, median of last five runs.

    A run that carries `heavy` contributes its heavy entries and its `heavy_below` entries
    (previous heavy tests that ran below the limits now). A journal row written before
    `heavy` existed contributes its `slowest` entries at or over the slow limit, with no
    memory figure — the page shows `—`, never an invented one. The page takes the median
    of a test's last five observations inside the chosen interval, so a run's observation
    stands alone here, in time order. `heavy_limits` carries the thresholds the page
    judges the medians against, read once from the settings rows.
    """
    slow_seconds, memory_mib = _tests_heavy_limits()
    items['heavy_limits'] = {'slow_seconds': slow_seconds, 'memory_mib': memory_mib}
    rows = []
    for event in sorted(journal, key=lambda e: float(e.get('t') or 0)):
        if event.get('kind') != 'tests.run':
            continue
        p = event.get('payload') or {}
        t = float(event.get('t') or 0)
        rec = _tests_run_record(event)
        repo = _tests_remarkable_repo(event, rec)
        if 'heavy' in p:
            entries = [(one, True) for one in (p.get('heavy') or ())]
            entries += [(one, True) for one in (p.get('heavy_below') or ())]
        else:
            entries = [(one, False) for one in (p.get('slowest') or ())
                       if float(one.get('sec') or 0) >= slow_seconds]
        for one, has_peak in entries:
            if not isinstance(one, dict) or not one.get('id'):
                continue
            peak = one.get('peak_mib')
            rows.append({
                't': t, 'at': datetime.fromtimestamp(t).strftime('%Y-%m-%dT%H:%M'),
                'repo': repo, 'id': str(one['id']),
                'sec': round(float(one.get('sec') or 0), 3),
                'peak_mib': (round(float(peak), 1) if has_peak and peak is not None else None),
                'trigger': rec['trigger'],
            })
    keep = rows[-TESTS_HEAVY_KEEP:]
    items['heavy'] = {f"{row['t']:.3f}|{row['repo']}|{row['id']}": row for row in keep}


def tool_stats_tests_callers_collect(journal: list, data: dict, items: dict, bucket_key=None) -> None:
    """Fill `by_caller` of the Tests buckets: who started how many runs, for how long, with which
    memory and how many did not pass. `journal` holds every event, the ones of cards too.

    Search: who runs the tests, test runs by caller, test runs of cards and sessions,
    test time per starter, memory of a test run by starter, failed runs per caller.

    `bucket_key` — the same epoch→key callable as of `tool_stats_tests_collect`. The peak comes from
    the `tests.memory` event the same session wrote right after the run of the same repository, and
    so does the number of pytest workers of that largest run: more workers take more memory.
    """
    _key = bucket_key or tool_stats_base_day_key
    last: dict = {}
    for event in sorted(journal, key=lambda e: float(e.get('t') or 0)):
        kind = event.get('kind')
        if kind not in ('tests.run', 'tests.memory'):
            continue
        p = event.get('payload') or {}
        pair = (str(event.get('session') or ''), str(p.get('repo') or ''))
        t = float(event.get('t') or 0)
        if kind == 'tests.memory':
            before, row = last.pop(pair, (0.0, None))
            if row is not None and t - before <= TESTS_MEMORY_AFTER_RUN_S:
                peak, workers = _tests_memory_of_run(p)
                if peak > row[3]:
                    row[3], row[7] = peak, workers
            continue
        rec = _tests_run_record(event)
        caller = _tests_caller(rec, pair[0])
        row = data.setdefault(_key(t), {}).setdefault(_tests_place(event, rec['repo']), {}) \
            .setdefault('by_caller', {}).setdefault(caller, [0, 0, 0.0, 0.0, 0, 0, 0, 0])
        for slot, more in ((0, 1), (1, int(not rec['ok'])), (2, rec['seconds']), (4, rec['passed']),
                           (5, rec['failed']), (6, rec['errors'])):
            row[slot] = round(row[slot] + more, 2)
        last[pair] = (t, row)
        items.setdefault('by_caller', {}).setdefault(
            caller, {'short': caller, 'kind': _tests_caller_kind(caller)})


def tool_stats_tests_summary_line(line: str) -> str:
    """The line when it is pytest's machine summary (a duration plus outcome counts, or the
    'no tests ran' notice), else '' — the check that keeps people's test talk out of the journal.

    Search: recognize pytest summary line, gate test step summary for the journal.
    """
    if not line or not _SUMMARY_DURATION.search(line):
        return ''
    if 'no tests ran' in line:
        return line
    if any(re.search(r'\d+\s+' + word + r'\b', line) for _field, word in _SUMMARY_WORDS):
        return line
    return ''


def tool_stats_tests_slots_state() -> dict:
    """The live machine picture of the full-suite pool: cap, source, and who holds a slot now.

    Search: full-suite slots widget state, slot cap env setting default source, busy slots live,
    which runs hold a suite slot now.

    A read of the pool at collection time (the same files `tests_budget` contends on), joined
    with where the cap comes from (`CLACOTO_TESTS_SLOTS` env / the stored setting / the default).
    The waited-seconds history is not here — it rides the day×repo buckets (the `slot_wait_s` of
    the `tests.run` events). Failure-soft: a base whose budget module cannot answer returns {},
    the widget degrades to its own honest empty line.
    """
    try:
        from clacoto_tools.tests_ import tests_budget                     # noqa: PLC0415 — the live pool
        state = tests_budget.tests_budget_slots_state()
        holders = tests_budget.tests_budget_holders()
    except Exception:                          # noqa: BLE001 — a machine fact must not break the page
        return {}
    rows = []
    for one in holders:
        rec = one.get('record') or {}
        pid = int(rec.get('pid') or 0)
        rows.append({'index': one.get('index'), 'repo': str(rec.get('repo') or '?'),
                     'branch': str(rec.get('branch') or ''), 'cwd': str(rec.get('cwd') or ''),
                     'pid': pid, 'alive': pid > 0,
                     'started': round(float(rec.get('started') or 0), 3),
                     'age_s': round(float(one.get('age') or 0), 1)})
    state['holders'] = rows
    state['busy'] = len(rows)
    return state


# ── test coverage of the functionality (the honest definition lives here, stated on the page) ──

def tool_stats_tests_coverage_collect(roots: list, journal: list, data: dict,
                                      now: float = 0.0, bucket_key=None,
                                      root: str = '') -> list:
    """The Tests section's coverage buckets: tool modules with a co-located `*_test.py` over all
    tool modules, per day×repo — a snapshot per day, never a sum over snapshots.

    Search: module test coverage percent, co-located test file coverage stats, tests coverage
    event trend, coverage snapshot once per day repo.

    The definition, stated on the page: a module is TESTED when a file `<module>_test.py` sits
    beside it (the layer's test-file convention, as `code_lint`'s test profile defines it); the
    percent is over the repo's tool modules (non-test, non-glue `.py`). It is coverage of the
    functionality BY TEST FILES, not line coverage — no claim is made about which lines a test
    executes. Past days read the `tests.coverage` journal events; today's value is counted fresh
    from the filesystem (the model stays read-only).

    Args:
        roots: the repository roots the stats knows (the Development section's list).
        journal: the loaded unified journal (past coverage events are read from it).
        data: the section's `data[day][repo]` buckets, filled in place.
        now: "now" in epoch seconds; 0 — `time.time()`.
        root: the collection root the registry is anchored at (the keeper of which repos may
            speak in the trend); empty — the default scan.

    Returns:
        list: `(repo, tested, total)` for each repo whose TODAY has no recorded event yet — the
        snapshots the machine-wide refresh should record so the trend grows (see
        `tool_stats_tests_coverage_record`). A read path calls the collector and drops this list.
        `bucket_key` — the rolling-24 h pass: the RECORDED snapshots bucket by their event time;
        the fresh-walk fallback is a day-shaped act, so the hour pass skips it and returns no
        pending snapshots.
    """
    import time as _time                                   # noqa: PLC0415 — the fallback clock
    _key = bucket_key or tool_stats_base_day_key
    today = tool_stats_base_day_key(float(now or _time.time()))
    keep = _coverage_keeper(root)
    seen_today: set = set()
    for event in sorted(journal, key=lambda e: float(e.get('t') or 0)):
        if event.get('kind') != 'tests.coverage':
            continue
        p = event.get('payload') or {}
        # Data bug 1: the row is ABOUT the repo the writer named — one refresh run records
        # many repos under one process cwd, so the event's cwd must not rename them. An old
        # row whose label is a package folder (a floor's or a package's own name) speaks for the
        # repository that folder stands in: the label finds its root by name, the root answers
        # with its repo through the checkout rule. A label nothing resolves to is dropped —
        # the same snapshot stands under the canonical name since the walk was fixed.
        label = str(p.get('repo') or '').strip()
        repo = ''
        if label and keep(label):
            repo = label
        elif label:
            # A real checkout the registry does not know (a foreign repo) still answers
            # through its folder: the event's cwd main root is a git repo, so its name is
            # the repo — dropping it left whole projects out of the coverage percent.
            cwd = str(event.get('cwd') or '')
            main = _tool_stats_main_root(cwd) if cwd else ''
            if not main and cwd and _tool_stats_is_repo(cwd):
                main = cwd
            if main and _tool_stats_is_repo(main):
                # The repo's own name is its main checkout's basename — a version-dir label
                # (an install floor) or an unregistered foreign name both resolve to it.
                repo = os.path.basename(main.rstrip(os.sep))
            else:
                for one in roots:
                    if Path(str(one)).name == label \
                            and keep(_tool_stats_repo_name(str(one), root=root)):
                        repo = _tool_stats_repo_name(str(one), root=root)
                        break
        elif event.get('cwd'):
            repo = _tool_stats_repo_name(str(event.get('cwd') or ''))
            repo = repo if keep(repo) else ''
        if not repo:
            continue
        t = float(event.get('t') or 0)
        day = tool_stats_base_day_key(t)
        if day == today:
            seen_today.add(repo)
        total = int(p.get('total') or 0)
        if total <= 0:
            continue
        bucket = data.setdefault(_key(t), {}).setdefault(repo, {})
        bucket['cov_tested'] = int(p.get('tested') or 0)
        bucket['cov_total'] = total
    pending = []
    if bucket_key is None:
        # The fresh walk fills a day that has no snapshot yet — a day-shaped act. The hour pass
        # buckets the RECORDED snapshots by their event hour only; inventing an hourly value from
        # a filesystem count would be a fiction (the coverage percent is a per-day fact).
        for one in roots:
            # The ROOT resolves to its repository (the checkout rule), not to the folder it
            # stands in: a bare tool floor is the plugin repository's, not a repo of its own.
            repo = _tool_stats_repo_name(str(one), root=root)
            if not repo or repo in seen_today or not keep(repo):
                continue                    # the day's snapshot stands, or this is no repo
            tested, total = _coverage_counts(one)
            if not total:
                continue                    # no tool modules here — nothing honest to report
            bucket = data.setdefault(today, {}).setdefault(repo, {})
            bucket['cov_tested'] = tested
            bucket['cov_total'] = total
            pending.append((repo, tested, total))
        _coverage_carry_forward(data, today)
    return pending


def tool_stats_tests_coverage_record(records: list, journal_path: str = '') -> None:
    """Append today's coverage snapshots to the journal so the trend line has history to draw.

    Search: record tests coverage snapshot journal, coverage trend history append.

    Called only by the machine-wide refresh (`tool_stats_refresh`), never by a read path — the
    report model stays a pure read. One event per repo per day
    (`tool_stats_tests_coverage_collect` hands back only repos whose day has none). Failure-soft:
    the page stands without history.
    """
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append  # noqa: PLC0415
        for repo, tested, total in records:
            clacoto_journal_append('tests.coverage',
                                   {'repo': repo, 'tested': tested, 'total': total,
                                    'pct': round(100.0 * tested / total, 1)},
                                   project=repo, path=journal_path)
    except Exception:                                       # noqa: BLE001 — history is optional
        pass

def _tests_run_record(event: dict) -> dict:
    """One live `tests.run` event as a suite-run record.

    Search: tests run event to record, live suite run record.
    """
    p = event.get('payload') or {}
    failed = int(p.get('failed') or 0)
    errors = int(p.get('errors') or 0)
    return {
        't': float(event.get('t') or 0),
        'repo': _tool_stats_repo_name(str(event.get('cwd') or ''), str(p.get('repo') or '')),
        'suite': str(p.get('suite') or 'full'),
        'collected': int(p.get('collected') or 0),
        'passed': int(p.get('passed') or 0),
        'failed': failed, 'skipped': int(p.get('skipped') or 0), 'errors': errors,
        'seconds': float(p.get('seconds') or 0),
        'trigger': str(p.get('trigger') or 'manual'),
        'fast': bool(p.get('fast')),
        'slot_wait_s': float(p.get('slot_wait_s') or 0),
        'slowest': list(p.get('slowest') or []),
        'heavy': list(p.get('heavy') or []),
        'heavy_below': list(p.get('heavy_below') or []),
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
        'repo': _tool_stats_repo_name(str(event.get('cwd') or ''), str(p.get('repo') or '')),
        'suite': 'full',
        'collected': collected,
        'passed': counts['passed'], 'failed': counts['failed'],
        'skipped': counts['skipped'], 'errors': counts['errors'],
        'seconds': round(seconds, 2),
        'trigger': 'integrate', 'slowest': [], 'backfill': True, 'ok': ok,
        'fast': bool(p.get('fast')),
        'slot_wait_s': 0.0,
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


def _tests_bucket(rec: dict, data: dict, items: dict, key=tool_stats_base_day_key) -> None:
    """One suite-run record into its day×repo (hour×repo for the rolling-24 h pass) bucket: run
    counts, pass/fail, duration lists, the latest collected count, the failing-run console line
    and the slowest-test rows.

    Search: bucket suite run per day repo, tests run metrics faillog slowest.
    """
    day = key(rec['t'])
    repo = rec['repo']
    bucket = data.setdefault(day, {}).setdefault(repo, {})
    full = rec['suite'] == 'full'
    bucket['runs'] = bucket.get('runs', 0) + 1
    key = 'runs_full' if full else 'runs_partial'
    bucket[key] = bucket.get(key, 0) + 1
    trigger = rec['trigger'] if rec['trigger'] in TESTS_RUN_TRIGGERS else 'manual'
    tkey = 'runs_' + trigger
    bucket[tkey] = bucket.get(tkey, 0) + 1
    if trigger == 'integrate':
        # The trigger cross-tab the Tests page chart draws directly (guard-rail review item 1):
        # a land run is either the FULL suite or an extension suite run against the base — the
        # mockup had to DERIVE the split by subtraction, the truth sits in the record itself.
        # `runs_fast` stays what it was: a subset flag over all triggers, never a fourth series.
        lkey = 'runs_land_full' if full else 'runs_land_ext'
        bucket[lkey] = bucket.get(lkey, 0) + 1
    if rec.get('fast'):
        # `--fast` is not a fourth trigger — it is HOW the run was narrowed: the same day's
        # total `runs` line paired with this subset is what the runs-per-day chart draws.
        bucket['runs_fast'] = bucket.get('runs_fast', 0) + 1
    wait = float(rec.get('slot_wait_s') or 0)
    if wait > 0:
        # The slot-wait trail of the `slots` widget: a run that stood in the full-suite queue
        # counts once, its seconds sum, and the duration list carries the spread for the p95.
        bucket['wait_runs'] = bucket.get('wait_runs', 0) + 1
        bucket['wait_sum'] = round(float(bucket.get('wait_sum') or 0) + wait, 1)
        bucket.setdefault('tool_durs', {}).setdefault('slot_wait', []).append(round(wait, 1))
    durs = bucket.setdefault('tool_durs', {})
    if full:
        bucket['full_pass' if rec['ok'] else 'full_fail'] = \
            bucket.get('full_pass' if rec['ok'] else 'full_fail', 0) + 1
        if rec['seconds'] > 0:
            durs.setdefault('full', []).append(round(rec['seconds'], 2))
        if rec['collected'] > 0:
            bucket['tests_collected'] = rec['collected']   # latest full run's size, not a sum
    elif rec['seconds'] > 0:
        # Data bug 5 of the guard-rail review: a narrowed run measured its wall time the same
        # way — it was simply never kept, so the speed card compared `full` against nothing.
        # `partial` is every non-full suite run; `fast` below is the `--fast`-selected subset.
        durs.setdefault('partial', []).append(round(rec['seconds'], 2))
    if rec.get('fast') and rec['seconds'] > 0:
        durs.setdefault('fast', []).append(round(rec['seconds'], 2))
    if not rec['ok']:
        bucket['fail_runs'] = bucket.get('fail_runs', 0) + 1
        _tests_faillog(bucket, items, rec)
    for slow in rec['slowest']:
        nid = str(slow.get('id') or '')
        sec = float(slow.get('sec') or 0)
        if not nid or sec <= 0:
            continue
        durs.setdefault(nid, []).append(round(sec, 3))
        row = bucket.setdefault('slowest', {}).setdefault(nid, [0])
        row[0] += 1
        items.setdefault('slowest', {}).setdefault(nid, {'short': nid})


def _tests_memory_bucket(journal: list, data: dict, items: dict, key=tool_stats_base_day_key) -> None:
    """The `tests.memory` events into the same day×repo buckets: the day's highest suite peak
    (worker peaks summed) and the highest single-worker peak, in MiB, from full-suite runs only
    (a partial run measures a slice, not the suite); the run's own cgroup ceiling becomes the
    day's cap line (`mem_cap_mib`) and 0.85 of it the look line (`mem_look_mib`). Every full-suite
    run also stands in the `mem_runs` item map — the Heaviest runs table row AND the per-run bar
    chart: the run id is the key, `[total_mib, worker_mib]` the numbers, the repo, the suite kind
    and the event time `t` (epoch seconds — the bar's place on the time axis) the meta.

    Search: suite memory peak bucket, tests memory event fold, worker peaks summed MiB,
    single worker peak mib, memory cap line journal, heaviest runs per run table, per run bar time.
    """
    for event in sorted(journal, key=lambda e: float(e.get('t') or 0)):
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
        repo = _tool_stats_repo_name(str(event.get('cwd') or ''), str(p.get('repo') or ''))
        t = float(event.get('t') or 0)
        day = key(t)
        bucket = data.setdefault(day, {}).setdefault(repo, {})
        bucket['mem_peak_mib'] = max(float(bucket.get('mem_peak_mib') or 0), round(peak, 1))
        worker = max((float(one) for one in workers.values()), default=0.0)
        if worker > 0:
            bucket['mem_worker_peak_mib'] = max(float(bucket.get('mem_worker_peak_mib') or 0),
                                                round(worker, 1))
        cap = float(p.get('cap_mib') or 0)
        if cap > 0:   # a run that knew no ceiling draws no line — never a guessed one
            bucket['mem_cap_mib'] = round(cap, 1)
            bucket['mem_look_mib'] = round(cap * TESTS_MEM_LOOK_RATIO, 1)
        suite = str(p.get('suite') or 'full')
        run = str(p.get('run') or '') or f"t{t:.0f}"
        run_key = f"{repo}|{run}"
        row = bucket.setdefault('mem_runs', {}).setdefault(run_key, [0.0, 0.0])
        row[0] = max(float(row[0]), round(peak, 1))
        row[1] = max(float(row[1]), round(worker, 1))
        items.setdefault('mem_runs', {}).setdefault(
            run_key, {'short': run, 'project': repo, 'suite': suite, 't': t})


def _tests_caller_kind(caller: str) -> str:
    """The kind of a caller id: `landing`, `unknown`, `card` or `session`."""
    if caller in ('landing', 'unknown'):
        return caller
    return 'card' if caller.startswith(TOOL_USAGE_DSH_SESSION_PREFIX) else 'session'


def _tests_caller(rec: dict, session: str) -> str:
    """Who started a run: the landing, else the session or the card, `unknown` without one."""
    return 'landing' if rec['trigger'] == 'integrate' else session or 'unknown'


def _tests_memory_of_run(payload: dict) -> tuple:
    """The summed memory of a run in MiB and its pytest workers, the main process left out."""
    return (round(float(payload.get('total_mib') or payload.get('peak') or 0), 1),
            max(1, len(set(payload.get('workers') or ()) - {'main'})))


def _tests_place(event: dict, repo: str) -> str:
    """The repository of a run; an unknown name in a temporary folder is the Other bucket."""
    if str(event.get('cwd') or '').startswith(TESTS_TEMPORARY_ROOTS) \
            and repo not in _tool_stats_project_index(''):
        return TOOL_STATS_OTHER_BUCKET
    return repo


def _tests_fixed_times(journal: list) -> dict:
    """`id(event) -> fixed_t` for every `tests.run` event that did not pass, in one pass.

    Search: fixed time of a failed run, first later green whole suite, one pass newest oldest.

    Newest to oldest, per project the earliest green whole-suite run seen so far (a green run
    replaces it for older runs); a failed run takes the one seen so far, or `None`. A partial
    run, a green run of another project, and a green run before the failed one never fix it.
    A full green run also fixes failed runs of the same repository root: the baseland runs
    a member folder's whole suite from inside that folder and records it under the main
    checkout's name, while a failed run of the member's tests is recorded from the root
    under the member's name — both share one git main root, taken from the recorded cwd,
    never a hard-coded pair of names.
    """
    earliest_green: dict = {}
    earliest_green_root: dict = {}
    fixed: dict = {}
    for event in sorted((one for one in journal if one.get('kind') == 'tests.run'),
                        key=lambda one: float(one.get('t') or 0), reverse=True):
        rec = _tests_run_record(event)
        project = _tests_remarkable_repo(event, rec)
        root = _tests_event_root(event)
        if rec['suite'] == 'full' and rec['ok']:
            stamp = float(event.get('t') or 0)
            earliest_green[project] = stamp
            if root:
                earliest_green_root[root] = stamp
        elif not rec['ok']:
            candidates = [earliest_green.get(project)]
            if root:
                candidates.append(earliest_green_root.get(root))
            fixed[id(event)] = min((one for one in candidates if one is not None),
                                   default=None)
    return fixed


def _tests_event_root(event: dict) -> str:
    """The git main root of a run's recorded cwd, or '' when the folder is not a repository.

    Search: repository root of a tests run, git main root from cwd, member folder root.
    """
    cwd = str(event.get('cwd') or '')
    if not cwd:
        return ''
    return _tests_event_root_for_cwd(cwd)


def _tests_event_root_for_cwd(cwd: str) -> str:
    """The cached `_tests_event_root` answer for one cwd (one git question per folder)."""
    if cwd in _tests_event_root_cache:
        return _tests_event_root_cache[cwd]
    return _tests_event_root_resolve(cwd)


def _tests_event_root_resolve(cwd: str) -> str:
    from clacoto_tools.config_.config_root import config_root_git, config_root_main_root
    try:
        git_root = config_root_git(cwd, 'rev-parse', '--show-toplevel')
    except Exception:                    # noqa: BLE001 — a gone folder is just rootless
        git_root = ''
    if git_root:
        try:
            root = str(config_root_main_root(git_root))
        except Exception:                # noqa: BLE001 — fall back to the git root itself
            root = git_root
    else:
        root = _tool_stats_main_root(cwd)
    _tests_event_root_cache[cwd] = root
    return root


def _tests_monorepo_plugin(event: dict, rec: dict) -> str:
    """The plugin a run recorded under its monorepo root belongs to, from facts only.

    Search: clacoto-plugins run belongs to plugin, failing id names plugin, cwd names plugin.

    A run written under the monorepo root has no green whole run of its own: each plugin is
    checked under its own name. When the failing ids name one plugin folder — a `src/clacoto_*`
    package — or the cwd stands in one, the run belongs to that plugin; when they name two, or
    name none (a bare `tests/...` id, a `pyproject.toml` check), it stays under the root.
    """
    named: set = set()
    for one in (event.get('payload') or {}).get('failing') or ():
        nid = str(one.get('id') or '').split('::', 1)[0].split('/')
        pkg = nid[1] if len(nid) > 1 and nid[0] == 'src' else (nid[0] if nid else '')
        if pkg.startswith('clacoto_'):
            named.add('clacoto-' + pkg[len('clacoto_'):].replace('_', '-'))
    cwd_plugin = ''
    parts = str(event.get('cwd') or '').split('/')
    for before, part in zip(parts, parts[1:]):
        # A plugin folder stands directly under the monorepo root folder.
        if part.startswith('clacoto-') and before.startswith('clacoto-') and part != before:
            cwd_plugin = part
            break
    if len(named) == 1:
        only = next(iter(named))
        return '' if cwd_plugin and cwd_plugin != only else only
    return cwd_plugin if not named else ''


def _tests_remarkable_repo(event: dict, rec: dict) -> str:
    """The repository a remarkable row stands under: a monorepo run remapped by its facts."""
    return _tests_place(event, _tests_monorepo_plugin(event, rec) or rec['repo'])


def _tests_faillog(bucket: dict, items: dict, rec: dict) -> None:
    """The console-style line of one failing run: `Tests: <repo> <suite> ✗ N failed · Xs · trigger`.

    Search: failing run console line, tests faillog item.

    The item key carries the run's DAY (never the hour bucket's key) so the day pass and the
    rolling-24 h pass of one and the same run stand as one item, not twins.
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
    if rec.get('fast'):
        parts.append({'t': '· fast', 'k': 'muted'})
    if rec['backfill']:
        parts.append({'t': '· backfill', 'k': 'muted'})
    key = f"{rec['repo']}|{rec['t']:.3f}|{tool_stats_base_day_key(rec['t'])}"
    bucket.setdefault('faillog', {})[key] = [1, rec['t']]
    items.setdefault('faillog', {}).setdefault(key, {'word': 'Tests', 'parts': parts,
                                                     'project': rec['repo']})


def _tests_day_medians(data: dict) -> None:
    """The per-day median full-suite duration (a latest-value fact for the duration-per-day chart).

    Search: per day median full suite duration, tests duration chart metric.
    """
    for day in data.values():
        for bucket in day.values():
            full = (bucket.get('tool_durs') or {}).get('full') or []
            if full:
                bucket['full_sec_median'] = round(_tool_stats_quantile(full, 0.5), 2)


def _coverage_keeper(root: str):
    """Whether a resolved repo name may speak in the coverage trend (data bug 1).

    Search: coverage repo keeper, which repos count in coverage, package folder not a repo.

    The universe is what the report is about: the layer and its plugin repositories (the
    registry's `machinery`), the projects connected to the current layer (`current`), and the
    collection root itself. A leftover bucket ('Other' — a home folder, a scratch tree), a
    package folder no checkout rule answers for, and a foreign folder the machine counts as a
    repository without a Clacoto install (a bare app repo never asked to be measured) are
    noise: each one included made the daily sum divide unlike repos.
    """
    index = _tool_stats_project_index(root)
    subject = _tool_stats_repo_name(root, root=root) if root else ''

    def keep(name: str) -> bool:
        if not name or name == TOOL_STATS_OTHER_BUCKET or _tool_stats_not_a_project_name(name):
            return False
        if subject and name == subject:
            return True
        found = index.get(name)
        # the state answers WHICH universe the folder belongs to; `is_repo` answers that a
        # folder is a checkout at all — a plugin floor ('scripts', 'src') shares its
        # repository's state but is a package folder, not a repo (data bug 1's first half)
        return bool(found) and found[1] in ('machinery', 'current') and _tool_stats_is_repo(found[0])
    return keep


def _coverage_carry_forward(data: dict, today: str) -> None:
    """Each repo's last snapshot rides every day until today (data bug 1, second half).

    Search: coverage last value carried forward, different repo sets per day, coverage sum stable.

    A coverage row is a STATE, not a flow: a repo measured on Monday is not untested on Tuesday.
    The day sum dividing only what the day re-recorded made the same tree read 74 % one day and
    92 % the next. The series runs from the first recorded day to TODAY; a newer snapshot
    overwrites the carried value where it lands; a repo enters the sum from its first day only.
    HOUR keys never carry — the coverage percent is a per-day fact, and an hourly row invented
    from a daily snapshot would be a fiction.
    """
    from datetime import date, timedelta                       # noqa: PLC0415 — the day series
    days = sorted(one for one in data if 'T' not in one)
    if not days:
        return
    last: dict = {}
    day = date.fromisoformat(days[0])
    while True:
        key = day.isoformat()
        by_repo = data.setdefault(key, {})
        for repo, bucket in list(by_repo.items()):
            if 'cov_total' in bucket:
                last[repo] = (bucket['cov_tested'], bucket['cov_total'])
        for repo, (tested, total) in last.items():
            bucket = by_repo.setdefault(repo, {})
            bucket.setdefault('cov_tested', tested)
            bucket.setdefault('cov_total', total)
        if key >= today:
            break
        day = day + timedelta(days=1)


def _coverage_counts(root) -> tuple:
    """(tested, total) tool modules of one repo: a module is tested when `<stem>_test.py` sits
    beside it; the walk and the test/tool split follow `code_lint`'s file profile.

    Search: co-located test module counts, tool modules walk coverage, sibling test file exists.
    """
    from clacoto.code_.code_lint import _is_nested_checkout, _is_test, _is_tool  # noqa: PLC0415
    from clacoto_tools.file_.file_walk import file_walk  # noqa: PLC0415 — the shared tree walk
    out = [0, 0]
    try:
        files = file_walk(Path(str(root)), ('.py',), prune=_is_nested_checkout)
    except (OSError, RuntimeError):
        return tuple(out)
    for one in files:
        if _is_test(one) or not _is_tool(one):
            continue
        out[1] += 1
        if (one.parent / (one.stem + '_test.py')).is_file():
            out[0] += 1
    return tuple(out)


