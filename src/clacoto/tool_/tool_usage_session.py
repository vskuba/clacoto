"""
How many tools a Claude Code session ran and how many recipes it was shown — a count from the `tool_usage` journal by its number.

Search: tools used per session, tool usage journal counts, session runs and finds summary.
Documentation: tool_usage

The session number is written by `tool_usage_log` itself: the agent console puts it into the environment of commands
(Claude Code — `CLAUDE_CODE_SESSION_ID`, subagent consoles — `DSH_SESSION_ID`), and records from the session
carry it into the journal without the caller's involvement. Records without a number (from before this change, manual runs from
the terminal) count as nobody's.

Service modules of the search and diagnostics themselves (`TOOL_USAGE_SERVICE_PREFIXES`) do not count as runs:
diagnostics and search are not work done with tools, and the find itself is already accounted for in `finds`.
The change also cleans old journal records — the tail counts, not a snapshot at the moment of the change.

    python3 -m tool_.tool_usage_session <sessionId>    # session summary and overall for 7 days

`tool_usage_session_counts` is part of the frozen plugin-facing surface (`docs/reference/api_names.md`): the session extension plugin registers it as the live table's counts provider. The
live table itself and the panel graduated with the session machinery — the base keeps the
journal tally only. The reader cutover kept the signature and the return shape: the tail now
comes from the unified event journal (4 MiB across segments) with the legacy file merged in
as the fallback within the remaining budget; the cache keys on the live segment's
`(mtime_ns, size)` beside the legacy file's stamp.
"""
import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path

from clacoto.tool_.tool_usage import TOOL_USAGE_SERVICE_PREFIXES
from clacoto.tool_.tool_usage_journal import tool_usage_journal_path

# How many bytes of the journal tail to read: the session table calls the count once per ~2 s,
# the journal grows without end — old records do not belong to live sessions.
TOOL_USAGE_SESSION_TAIL = 4 * 1024 * 1024
# Over how many days the overall statistics of all sessions (`tool_usage_session_overall`).
TOOL_USAGE_SESSION_DAYS = 7

# The counts of the unchanged journal: resolved path -> (mtime_ns, size, counts). The panel asks
# for the counts on every table build (~2 s) while the journal changes only when a tool runs —
# reading and parsing the whole tail per build burned the CPU for an answer already known.
_TOOL_USAGE_SESSION_COUNTS_CACHE = {}


def tool_usage_session_counts(path: str = '') -> dict:
    """
    Tools by Claude Code sessions: how many runs and finds each made, and exactly which.

    Search: tools used per session, runs and finds by session id, tool usage counts per session.

    Runs are written by the project entry point (`cct`, with the return code) and the Bash hook
    (`tool_usage_bash`: `python -m`, imports in scripts, console scripts — without a return
    code); finds — by `ToolFindProject.search` and `tool_find`. A read error — an empty
    dict, not an exception: the count is a hint.

    The answer is cached while the sources keep their mtime and size: the unified journal's
    live segment `(mtime_ns, size)` (rotation changes both, so the cache invalidates
    naturally) beside the legacy fallback file's stamp; an append (or any rewrite) changes
    one of them and the next call counts again. The cached dict is shared — the callers only
    read it.

    Part of the frozen plugin-facing surface (`docs/reference/api_names.md`): the session plugin
    registers this function as the live table's counts provider instead of counting on its own.
    The signature and the return shape are unchanged by the reader cutover: the tail is the
    unified journal's 4 MiB across segments plus the legacy fallback within the remaining
    budget, deduped exactly as `tool_usage_load` dedupes.

    Returns:
        `{sessionId: {'runs': N, 'finds': N, 'failed': N, 'recipes': N, 'tools': {'pkg.mod': N},
        'projects': {'<project-name>': {'pkg.mod': N}, …, 'clacoto': {…}}}}` — in `projects` the shared
        layer goes last; `recipes` — how many recipes were shown to the sessions (records with `kind='recipe'`,
        one per recipe in a search response; they do not count in `runs`/`finds`).
    """
    target = _tool_usage_session_target(path)
    try:
        info = target.stat()
        legacy_stamp = (info.st_mtime_ns, info.st_size)
    except OSError:
        legacy_stamp = None                          # no file — nothing to cache, the tail is empty
    journal_stamp = _tool_usage_session_journal_stamp(path)
    stamp = (journal_stamp, legacy_stamp)
    cached = _TOOL_USAGE_SESSION_COUNTS_CACHE.get(str(target))
    if cached is not None and stamp != (None, None) and cached[0] == stamp:
        return cached[1]
    out = {}
    for event in _tool_usage_session_tail(path):
        if event.get('session'):
            _tool_usage_session_add(out.setdefault(event['session'], _tool_usage_session_blank()), event)
    counts = {session: _tool_usage_session_sorted(item) for session, item in out.items()}
    if stamp != (None, None):
        _TOOL_USAGE_SESSION_COUNTS_CACHE[str(target)] = (stamp, counts)
    return counts


def tool_usage_session_overall(path: str = '', days: int = TOOL_USAGE_SESSION_DAYS) -> dict:
    """
    Overall tool statistics for the last days — all runs and finds, with a session and without.

    Search: overall tool statistics for days, all sessions runs finds total, tool usage overall counts.

    The same journal tail as `tool_usage_session_counts`: records older than the tail do not count,
    even if they fall inside `days`. A read error — zeros, not an exception.

    Returns:
        `{'runs': N, 'finds': N, 'failed': N, 'recipes': N, 'tools': {'pkg.mod': N}, 'days': days}`.
    """
    since = time.time() - days * 86400
    item = _tool_usage_session_blank()
    for event in _tool_usage_session_tail(path):
        if float(event.get('t') or 0) >= since:
            _tool_usage_session_add(item, event)
    return dict(_tool_usage_session_sorted(item), days=days)


def _tool_usage_session_target(path: str) -> Path:
    # The journal file: the argument, the environment, then the default — the leaf's one rule.
    return tool_usage_journal_path(path)


def _tool_usage_session_journal_stamp(path: str):
    # The unified journal live segment's (mtime_ns, size) — the cache key's journal half.
    # None for an explicit legacy path or with the read valve off: the legacy file alone answers.
    if path or os.environ.get('CLACOTO_JOURNAL_READ') == '0':
        return None
    from clacoto.clacoto.clacoto_journal import clacoto_journal_stamp
    return clacoto_journal_stamp()


def _tool_usage_session_tail(path: str) -> list:
    # The tail's events as dictionaries: the unified journal's 4 MiB across segments, plus the
    # legacy fallback within the remaining budget (the compat bridge — it goes back further than
    # the journal); dual-written pairs deduped, the legacy copy wins the tie. An explicit path
    # or CLACOTO_JOURNAL_READ=0 — the legacy file's own tail, exactly as before the cutover.
    target = _tool_usage_session_target(path)
    if path or os.environ.get('CLACOTO_JOURNAL_READ') == '0':
        return _tool_usage_session_legacy_tail(target, TOOL_USAGE_SESSION_TAIL)
    from clacoto.clacoto.clacoto_journal import (clacoto_journal_legacy, clacoto_journal_merge,
                                                 clacoto_journal_size, clacoto_journal_tail)
    from clacoto.tool_.tool_usage import _usage_merge_key
    envelopes = clacoto_journal_tail(nbytes=TOOL_USAGE_SESSION_TAIL)
    rows = []
    for envelope in envelopes:
        if not str(envelope.get('kind') or '').startswith('tool.'):
            continue                     # the usage family only — find.show/miss are not session counts
        row = clacoto_journal_legacy(envelope)
        if row is not None:
            rows.append(row)
    remaining = max(0, TOOL_USAGE_SESSION_TAIL - clacoto_journal_size())
    legacy = _tool_usage_session_legacy_tail(target, remaining)
    return clacoto_journal_merge(rows, legacy, _usage_merge_key, slack=1)


def _tool_usage_session_legacy_tail(target: Path, nbytes: int) -> list:
    # The legacy file's tail within a byte budget; broken lines and the fragment at the start — skipped.
    if nbytes <= 0:
        return []
    try:
        with open(target, 'rb') as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - nbytes))
            raw = handle.read()
    except OSError:
        return []
    lines = raw.decode('utf-8', errors='replace').splitlines()
    if size > nbytes and lines:
        lines = lines[1:]  # the tail's first line is a fragment
    events = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _tool_usage_session_blank() -> dict:
    return {'runs': 0, 'finds': 0, 'failed': 0, 'recipes': 0, 'tools': Counter(), 'projects': {}}


def _tool_usage_session_add(item: dict, event: dict) -> None:
    if event.get('kind') == 'run':
        name = str(event.get('name') or '?')
        # A service module of the search and diagnostics itself is not a run: the search is already counted in `finds`.
        if name.startswith(TOOL_USAGE_SERVICE_PREFIXES):
            return
        item['runs'] += 1
        item['failed'] += 1 if event.get('rc') else 0
        item['tools'][name] += 1
        # The run's project: the project name (`cct`) or `clacoto` (the Bash hook) —
        # the hint draws the project's tools on top, the universal ones below.
        item['projects'].setdefault(str(event.get('project') or '?'), Counter())[name] += 1
    elif event.get('kind') == 'find':
        item['finds'] += 1
    elif event.get('kind') == 'recipe':
        # A recipe shown to the session in a search answer: one record per recipe (two shown — +2).
        # Not counted in `runs`/`finds`/`tools`: the «⚒» column counts runs, its count does not drift.
        item['recipes'] += 1


def _tool_usage_session_sorted(item: dict) -> dict:
    # Tools — from the most frequent: the hint shows the top. Projects: the shared layer
    # (`clacoto`) last, the rest — by the run count.
    projects = sorted(item['projects'].items(),
                      key=lambda pair: (pair[0] in ('clacoto', 'py_modules'),
                                        -sum(pair[1].values())))
    return dict(item, tools=dict(item['tools'].most_common()),
                projects={name: dict(tools.most_common()) for name, tools in projects})


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        prog='python3 -m tool_.tool_usage_session',
        description='Tool counts by Claude Code session: the JSON summary by session ids.')
    ap.add_argument('sessions', nargs='*', help='session ids to print; empty — every session in the journal')
    ns = ap.parse_args()
    counts = tool_usage_session_counts()
    wanted = ns.sessions or list(counts)
    print(json.dumps({'overall': tool_usage_session_overall(),
                      **{sid: counts.get(sid, {}) for sid in wanted}}, ensure_ascii=False, indent=1))
