"""
How many tools a Claude Code session ran and how many recipes it was shown — a count from the `tool_usage` journal by its number.

Search: tools used per session, tool usage journal counts, session runs and finds summary, live sessions with tool counts.

The session number is written by `tool_usage_log` itself: the agent console puts it into the environment of commands
(Claude Code — `CLAUDE_CODE_SESSION_ID`, subagent consoles — `DSH_SESSION_ID`), and records from the session
carry it into the journal without the caller's involvement. Records without a number (from before this change, manual runs from
the terminal) count as nobody's.

Service modules of the search and diagnostics themselves (`TOOL_USAGE_SERVICE_PREFIXES`) do not count as runs:
diagnostics and search are not work done with tools, and the find itself is already accounted for in `finds`.
The change also cleans old journal records — the tail counts, not a snapshot at the moment of the change.

    python3 -m tool_.tool_usage_session <sessionId>    # session summary and overall for 7 days
    python3 -m tool_.tool_usage_session --live         # the live sessions table with the tools column

`--live` is the core side of the live table's `tools` column: `tool_usage_session_live` hands
`tool_usage_session_counts` to `claude_session_live_list` as the counts provider and prints one
line per live session (name, status, runs, finds, failed). The table itself is the tool
`claude_.session.claude_session_live`; its own CLI prints it without the column. The panel
(click server and status-line table) is started through the sibling core entry
`tool_.tool_usage_session_panel`, which registers the same provider for `claude_session_switch`.
"""
import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path

from clacoto.claude_.session.claude_session_live import claude_session_live_counts_provider, claude_session_live_list
from clacoto.tool_.tool_usage import TOOL_USAGE_FILE, TOOL_USAGE_SERVICE_PREFIXES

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

    The answer is cached while the journal file keeps its mtime and size: an append (or any
    rewrite) changes one of them and the next call counts again. The cached dict is shared —
    the callers only read it.

    Part of the frozen plugin-facing surface (`docs/ecosystem.md` §4.1): the session plugin
    registers this function as the live table's counts provider instead of counting on its own.

    Returns:
        `{sessionId: {'runs': N, 'finds': N, 'failed': N, 'recipes': N, 'tools': {'pkg.mod': N},
        'projects': {'<project-name>': {'pkg.mod': N}, …, 'clacoto': {…}}}}` — in `projects` the shared
        layer goes last; `recipes` — how many recipes were shown to the sessions (records with `kind='recipe'`,
        one per recipe in a search response; they do not count in `runs`/`finds`).
    """
    target = _tool_usage_session_target(path)
    try:
        info = target.stat()
        stamp = (info.st_mtime_ns, info.st_size)
    except OSError:
        stamp = None                                 # no file — nothing to cache, the tail is empty
    cached = _TOOL_USAGE_SESSION_COUNTS_CACHE.get(str(target))
    if cached is not None and stamp is not None and cached[0] == stamp:
        return cached[1]
    out = {}
    for event in _tool_usage_session_tail(path):
        if event.get('session'):
            _tool_usage_session_add(out.setdefault(event['session'], _tool_usage_session_blank()), event)
    counts = {session: _tool_usage_session_sorted(item) for session, item in out.items()}
    if stamp is not None:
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


def tool_usage_session_live() -> list:
    """
    The live Claude Code sessions with their tool counts — the core side of the live table's `tools` column.

    Search: live sessions with tool counts, session table tools column, live view of tool usage.

    Hands `tool_usage_session_counts` to `claude_session_live_list` as the counts provider
    (registering it in `claude_session_live_counts_provider`, so a later bare call of the tool
    carries the column too) and returns the rows: each carries `sessionId`, `name`, `status`
    and `tools` — `{runs, finds, failed, recipes, tools, projects}` of the session's journal
    records (empty dict — no counted runs yet).

    Returns:
        The rows of `claude_session_live_list`, fresh on top.
    """
    claude_session_live_counts_provider(tool_usage_session_counts)
    return claude_session_live_list()


def _tool_usage_session_target(path: str) -> Path:
    # The journal file: the argument, the environment, then the default — one rule for every reader.
    return Path(path or os.environ.get('TOOL_USAGE_FILE') or TOOL_USAGE_FILE)


def _tool_usage_session_tail(path: str) -> list:
    # The journal tail's events as dictionaries; broken lines and the fragment at the tail's start — skipped.
    target = _tool_usage_session_target(path)
    try:
        with open(target, 'rb') as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - TOOL_USAGE_SESSION_TAIL))
            raw = handle.read()
    except OSError:
        return []
    lines = raw.decode('utf-8', errors='replace').splitlines()
    if size > TOOL_USAGE_SESSION_TAIL and lines:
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
        description='Tool counts by Claude Code session: the JSON summary by session ids, or the live table with the tools column.')
    ap.add_argument('sessions', nargs='*', help='session ids to print; empty — every session in the journal')
    ap.add_argument('--live', action='store_true', help='the live sessions table with the tools column')
    ns = ap.parse_args()
    if ns.live:
        for row in tool_usage_session_live():
            tools = row.get('tools') or {}
            print(f"{'●' if row['status'] == 'busy' else '○'} {row['name'][:34]:<34} {row['status']:<6} "
                  f"runs {tools.get('runs', 0):>3}  finds {tools.get('finds', 0):>3}  failed {tools.get('failed', 0):>2}")
    else:
        counts = tool_usage_session_counts()
        wanted = ns.sessions or list(counts)
        print(json.dumps({'overall': tool_usage_session_overall(),
                          **{sid: counts.get(sid, {}) for sid in wanted}}, ensure_ascii=False, indent=1))
