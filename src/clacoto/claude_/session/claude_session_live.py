"""The Claude Code sessions running on this machine: name, working or waiting, tokens, tmux pane.

Search: live claude sessions, running sessions table, session status tokens, claude session pane, which sessions wait.

Usage: `python -m clacoto.claude_.session.claude_session_live` takes no argv — it prints the table.

The source is the files `~/.claude/sessions/<pid>.json` that each session keeps itself: `name`,
`status` (`busy` — the model is answering, `waiting` — it stands and waits for a human input: a
question or a permission, the reason is in `waitingFor`; `shell` — the turn is over but a background
command is running, `idle` — waiting for the next message), `kind` (`interactive` or a background
`bg`), `sessionId`, `cwd`. The tokens come from `claude_session_tokens`, the pane from `tmux_pane_of_pid`.

```bash
PYTHONPATH=. python3 -m claude_.session.claude_session_live    # the table to the terminal
```

⚠ The session file outlives its process (a killed session does not erase the file): aliveness is
judged by `/proc/<pid>`, not by the presence of the file.

The `tools` column (runs and finds of the project tools per session) comes from a counts
provider: the core registers its `tool_usage_session_counts` through
`claude_session_live_counts_provider` or passes it per call — the core entry
`tool_usage_session_live` does exactly that and prints the table with the column. The panel
(click server and status-line table) is started through the core entry
`tool_.tool_usage_session_panel`, which registers the provider and delegates to
`claude_session_switch`. Without a provider the column stays empty.
"""
import glob
import json
import os
import threading
import time

from clacoto.claude_.session.claude_session_tokens import claude_session_tokens, claude_session_tokens_since
from clacoto.claude_.session.claude_session_transcript import claude_session_transcript_cwd, \
    claude_session_transcript_pass
from clacoto.claude_.session.claude_session_host import claude_session_host
from clacoto.claude_.session.claude_session_goal import claude_session_goal_get
from clacoto.claude_.session.claude_session_name import claude_session_name_get
from clacoto.claude_.session.claude_session_rate import CLAUDE_SESSION_RATE_DIR, CLAUDE_SESSION_RATE_DRIFT
from clacoto.claude_.session.claude_session_ready import claude_session_ready_mark
from clacoto.proc_.proc_ps import proc_ps_ancestors
from clacoto.tmux.tmux import tmux_clients, tmux_pane_label, tmux_pane_of_pid, tmux_panes


# The harness extension module lives on the plugin's `scripts/` floor, which a wheel
# does not ship: there the name is None and a call fails at its site, never at import.
# (A module-level __getattr__ does not serve the module's own global lookups.)
try:
    from claude_plugin import claude_plugin_ext
except ImportError:
    claude_plugin_ext = None

# Where the sessions keep their files.
CLAUDE_SESSION_LIVE_DIR = '~/.claude/sessions'

# Weekly window resets closer than this are one account (Anthropic shifts a reset by an hour or two).
# ⚠ A daily tolerance glued two accounts with resets 9 h apart (windows of 48% and 96%).
CLAUDE_SESSION_LIVE_ACCOUNT_DRIFT = CLAUDE_SESSION_RATE_DRIFT

# The pane clears "Ready" only if its terminal was touched (keys, mouse) within these seconds.
CLAUDE_SESSION_LIVE_SEEN_ACTIVE = 20

# The order of statuses in the list: waits for an answer, working, a background command, waits for a message.
CLAUDE_SESSION_LIVE_ORDER = ('waiting', 'busy', 'shell', 'idle')
# The column of background subagents: how many seconds to wait for the extension answer (it calls an
# external service, if the extension has one). The table is cut off by the status line `timeout 8`, while
# service requests carry their own 10 s each: a slow host stopped the whole table (and with it the new
# name `t …`). Too late — the past successful answer is taken from the cache.
CLAUDE_SESSION_LIVE_AGENTS_WAIT = 3.0
# The key of background work whose owner is unknown: `card:<work>` — a "no owner" line at the table bottom.
CLAUDE_SESSION_LIVE_NO_OWNER = 'card:'
CLAUDE_SESSION_LIVE_AGENTS_CACHE = '~/.cache/claude-session-agents.json'
# A past answer older than this is no longer the truth: the column empties.
CLAUDE_SESSION_LIVE_AGENTS_STALE = 120

# The session tool-counts provider (the `tools` column): registered by the core or passed
# per call; None — the table then carries no tools column.
_CLAUDE_SESSION_LIVE_COUNTS_PROVIDER = None


def claude_session_live_list(counts_provider=None) -> list:
    """The live Claude Code sessions: working ones, then those with a background command, then waiting; fresh on top.

    Search: list live sessions, session table rows, working waiting sessions, live session list.

    Args:
        counts_provider: a callable returning `{sessionId: {runs, finds, …}}` for the
            `tools` column (the core's `tool_usage_session_counts` fits); empty — the
            registered provider (`claude_session_live_counts_provider`), then an empty
            column (the core entry `tool_usage_session_live` registers one).

    Returns:
        `[{sessionId, pid, name, title, status, kind, cwd, updated, tokens_in, tokens_out, window_in, window_out, window_pct, agents, shells, goal, question, job, pane, visible}]`;
        `shells` — the descriptions of the background commands of the session that are running (`claude_session_tokens`);
        `title` — its own name (`t …`, `claude_session_name`), otherwise as in the tab header: for a session in
        tmux — the title of its pane (Claude Code sets it itself), otherwise — from the transcript; empty —
        there is no title yet. ⚠ The pane title stays true also after `/resume` inside a session: the session
        file keeps the old `sessionId`, and its transcript is a new empty one, without a title;
        `window_pct` — how many percent of the 5-hour subscription window the session cost (like the
        percentage of subagent savings: weighted tokens / the price of 1% of the window of its account);
        `None` — there is no calibration yet;
        `agents` — the background subagents (the harness extension) working now on the tasks of this
        session: `[{motor, name, question, queued}]` (the number and the caption are as in the line over the
        table; `question` — the subagent stands and waits for a human answer); the extension did not answer —
        empty for everyone;
        `question` — the session stands and waits for input (`status: waiting`): the reason comes from
        `waitingFor` ("input needed"); none — empty;
        `job` — the window looks into a background session (`/resume` of a background one from inside a
        session): its `sessionId`; the line of the window then carries the name, state, tokens and subagents
        of the background one (`_claude_session_live_viewers`); none — empty;
        `ready` — it worked while nobody was looking at it (`claude_session_ready`);
        `account` — the subscription account (a marker by the reset of the weekly window; for a window into a
        background one — the account of the background session): different accounts have different windows,
        their shares are not summed up;
        `host` — where the session is visible: "PyCharm", "PhpStorm", … (`claude_session_host`);
        `pane` — the tmux target (`session:window.pane`) or empty if the session is not in tmux;
        `visible` — the session has a terminal on screen: not a background one (`bg` has no terminal), not in
        a detached tmux (the process is alive but there is nowhere to look at it) and not a nested launch
        (`_claude_session_live_nested`).
    """
    rows = []
    for path in glob.glob(os.path.join(os.path.expanduser(CLAUDE_SESSION_LIVE_DIR), '*.json')):
        try:
            with open(path, encoding='utf-8') as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        pid = data.get('pid')
        if not isinstance(pid, int) or not os.path.exists(f'/proc/{pid}') or not data.get('sessionId'):
            continue
        status = data.get('status') or '?'
        rows.append({'sessionId': data['sessionId'], 'pid': pid,
                     'name': data.get('name') or data['sessionId'][:8], 'status': status,
                     'kind': data.get('kind') or '', 'entrypoint': data.get('entrypoint') or '',
                     # ⚠ The question is visible only here: Claude Code appends the question line to the
                     # transcript together with the answer, while it hangs — the file has none of it.
                     'question': (data.get('waitingFor') or 'question') if status == 'waiting' else '',
                     'cwd': data.get('cwd') or '',
                     'updated': data.get('statusUpdatedAt') or data.get('updatedAt') or 0})
    panes = tmux_panes()
    digest = claude_session_tokens(rows)
    attached = {pane['target'] for pane in panes if pane['attached']}
    pids = {row['pid'] for row in rows}
    agents = _claude_session_live_agents()
    counts = counts_provider or _CLAUDE_SESSION_LIVE_COUNTS_PROVIDER
    tools = counts() if counts else {}
    clients = tmux_clients() if panes else []
    for row in rows:
        row['tokens_in'] = digest.get(row['sessionId'], {}).get('tokens_in', 0)
        row['tokens_out'] = digest.get(row['sessionId'], {}).get('tokens_out', 0)
        row['agents'] = agents.get(row['sessionId'], [])
        # The runs and finds of the project tools from this session — the `tool_usage` journal.
        row['tools'] = tools.get(row['sessionId']) or {}
        # The next round of the goal comes from the last ScheduleWakeup in the transcript (`{at, stop}`).
        row['wakeup'] = digest.get(row['sessionId'], {}).get('wakeup') or {}
        # The running background commands — only those started by this process: a number without an end
        # notification stays in the transcript even after a restart of Claude Code (`/resume`).
        born = _claude_session_live_born(row['pid'])
        row['shells'] = [item['desc'] for item in sorted(digest.get(row['sessionId'], {}).get('shells', {}).values(),
                                                         key=lambda item: item.get('at', 0))
                         if item.get('at', 0) >= born]
        row['window_pct'] = _claude_session_live_pct(row['sessionId'], digest.get(row['sessionId'], {}))
        # The input/output in the current 5-hour window — next to "the total for the session".
        start = _claude_session_live_window_start(row['sessionId'])
        found = digest.get(row['sessionId'], {})
        row['window_in'] = int(claude_session_tokens_since(found.get('buckets_in'), start)) if start else 0
        row['window_out'] = int(claude_session_tokens_since(found.get('buckets_out'), start)) if start else 0
        row['pane'] = tmux_pane_of_pid(row['pid'], panes) if panes else ''
        row['title'] = (_claude_session_live_pane_title(row['pane'], panes)
                        or digest.get(row['sessionId'], {}).get('title', ''))
        nested = _claude_session_live_nested(row, pids)
        row['visible'] = (row['kind'] != 'bg' and (not row['pane'] or row['pane'] in attached) and not nested)
        # Hidden — alive in tmux, but no tab shows it (the tab was closed, the IDE restarted): a click on
        # it in the table puts it on screen with its own tab.
        row['hidden'] = bool(row['kind'] != 'bg' and row['pane'] and row['pane'] not in attached and not nested)
        tmux_session = row['pane'].split(':', 1)[0] if row['pane'] else ''
        row['host'] = claude_session_host(row['pid'], tmux_session, clients) if row['visible'] else ''
    _claude_session_live_viewers(rows)
    _claude_session_live_accounts(rows)
    for row in rows:
        # Its own name (`t …` in the session) outweighs the title that Claude Code gave.
        custom = claude_session_name_get(row['sessionId'], f"pid:{row['pid']}", row['job'])
        row['title'] = custom or row['title']
        # The goal of the session (`g …`): `{goal, at}` or `{}`; the keys are as for the name, and it is
        # read here, after `_claude_session_live_viewers`: a window looking into a background one has no
        # goal of its own — the goal of the background session is what shows.
        row['goal'] = claude_session_goal_get(row['sessionId'], f"pid:{row['pid']}", row['job'])
        # The header of the terminal tab carries the own name too: tmux builds it from the pane option.
        label = next((pane['label'] for pane in panes if pane['target'] == row['pane']), '') if row['pane'] else ''
        if row['pane'] and label != custom:
            tmux_pane_label(row['pane'], custom)
    # "On screen" for Ready is only a pane whose terminal was touched recently: an attached client does
    # not yet mean a human is looking there rather than into a browser or the Mini App.
    fresh = time.time() - CLAUDE_SESSION_LIVE_SEEN_ACTIVE
    touched = {client['session'] for client in clients if client['activity'] >= fresh}
    claude_session_ready_mark(rows, {pane['target'] for pane in panes
                                     if pane['shown'] and pane['session'] in touched})
    rank = {status: index for index, status in enumerate(CLAUDE_SESSION_LIVE_ORDER)}
    rows.sort(key=lambda row: (rank.get(row['status'], len(rank)), -row['updated']))
    return rows


def claude_session_live_orphans(rows: list) -> list:
    """The sessions invisible in the table yet alive or working: hidden ones (in tmux without a tab) and
    the owners of background subagents that are closed or hidden. Otherwise, after an IDE restart they
    were not found and the same conversations were opened again through `/resume` — twins appeared.

    Search: orphaned background, hidden sessions of the harness, background without a visible session.

    Args:
        rows: `claude_session_live_list()` as a whole — it shows whether the owner is alive.

    Returns:
        `[{owner, pid, copies, title, project, state, agents}]`: `state` is "hidden" (the process is alive
        but there is no tab) or "closed"; `pid` — the process of the hidden copy, by it a click puts exactly
        that one on screen (a twin has the same `sessionId` as the visible one); `copies` — how many hidden
        copies the conversation has (windows into one background session are copies too). `project` — the
        project of the owner (by its transcript). ⚠ Not the folder of the subagent card: that is its working
        copy (`scratchpad/…/t4`, a repo copy). A hidden one without a title (empty, not a single message)
        is not a line: dozens of those pile up.
    """
    shown = {row['sessionId'] for row in rows if row['visible']} | {row['job'] for row in rows if row['visible']}
    alive = {row['sessionId']: row for row in rows}
    orphans = {}
    for row in rows:
        key = row['job'] or row['sessionId']
        if not row.get('hidden') or not row['title'] or key in shown:
            continue
        if key in orphans:
            orphans[key]['copies'] += 1
            continue
        orphans[key] = {'owner': key, 'pid': row['pid'], 'copies': 1, 'agents': [], 'state': 'hidden',
                        'project': os.path.basename(row['cwd'].rstrip('/')), 'title': row['title']}
    # One transcript index for the whole orphan pass: the project of a closed owner and the titles
    # of the untitled ones are resolved through a single scan, not a glob per owner.
    with claude_session_transcript_pass():
        for owner, agents in _claude_session_live_agents().items():
            if owner in shown:
                continue
            if owner in orphans:
                orphans[owner]['agents'] = agents
                continue
            if owner.startswith(CLAUDE_SESSION_LIVE_NO_OWNER):
                # Background work without a known owner: the caption is its task, there is no project.
                orphans[owner] = {'owner': owner, 'pid': 0, 'copies': 0, 'agents': agents, 'state': 'no owner',
                                  'project': '—', 'title': agents[0].get('name') or owner[len(CLAUDE_SESSION_LIVE_NO_OWNER):]}
                continue
            cwd = alive[owner]['cwd'] if owner in alive else claude_session_transcript_cwd(owner)
            orphans[owner] = {'owner': owner, 'pid': 0, 'copies': 0, 'agents': agents,
                              'state': 'hidden' if owner in alive else 'closed',
                              'project': os.path.basename(cwd.rstrip('/')), 'title': ''}
        titles = claude_session_tokens([{'sessionId': owner, 'cwd': ''} for owner, item in orphans.items()
                                        if not item['title'] and not owner.startswith(CLAUDE_SESSION_LIVE_NO_OWNER)])
    # The name is the one the owner line had: the own name (`t …`) outweighs the transcript title,
    # otherwise a hidden session at the bottom came out under another name and looked new.
    for owner, item in orphans.items():
        item['title'] = (item['title'] or (alive[owner]['title'] if owner in alive else claude_session_name_get(owner))
                         or titles.get(owner, {}).get('title', ''))
    return sorted(orphans.values(), key=lambda item: (item['project'].lower(), item['title'].lower()))


def claude_session_live_find(session_id: str) -> dict:
    """The live session by `sessionId` (or its beginning), with a title; none — an empty dict.

    ⚠ A conversation is sometimes opened by two processes (`/resume` of one already open in another
    window). The copy visible on screen is taken: an invisible one pulled a foreign tab under itself.
    """
    rows = [row for row in claude_session_live_list() if session_id and row['sessionId'].startswith(session_id)]
    rows.sort(key=lambda row: not row['visible'])
    return rows[0] if rows else {}


def claude_session_live_counts_provider(provider=None):
    """Register (or read) the session tool-counts provider for the live table.

    Search: session counts provider registration, tool usage counts for live sessions.

    The `tools` column counts come from a provider — a callable returning
    `{sessionId: {runs, finds, …}}`. The core registers its `tool_usage_session_counts`
    here (or passes it as the `counts_provider` argument of `claude_session_live_list` —
    the core entry `tool_usage_session_live` does exactly that); without either, the
    column stays empty.

    Args:
        provider: the callable to register; None — only read the current one.

    Returns:
        The registered provider, or None.
    """
    global _CLAUDE_SESSION_LIVE_COUNTS_PROVIDER
    if provider is not None:
        _CLAUDE_SESSION_LIVE_COUNTS_PROVIDER = provider
    return _CLAUDE_SESSION_LIVE_COUNTS_PROVIDER


def _claude_session_live_pct(session_id: str, digest: dict):
    # The calibration comes from the account of the session itself (its `rate_limits` snapshot): a machine
    # hosts sessions of different accounts, and the price of a percent differs. The calibration cache is 5 minutes.
    # ⚠ Only the spend in the **current** 5-hour window (from `resets_at` − 5 h, by the summary baskets):
    # over its whole life a long session gathered hundreds of percent — the price of many windows and accounts.
    if claude_plugin_ext is None:
        return None
    per_pct = (claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'calibrate',
                                           session_id, default={}) or {}).get('five_hour') or {}
    per_pct = per_pct.get('per_pct')
    start = _claude_session_live_window_start(session_id)
    if not per_pct or not start:
        return None
    units = claude_session_tokens_since(digest.get('buckets'), start)
    return units / per_pct if units else None


def _claude_session_live_window_start(session_id: str) -> float:
    # The start of the current 5-hour window comes from the `rate_limits` snapshot the status line puts on
    # the session; with no snapshot of its own — the freshest one (the window is shared by the account).
    snapshots = []
    for path in glob.glob(os.path.join(os.path.expanduser(CLAUDE_SESSION_RATE_DIR), '*.json')):
        try:
            with open(path, encoding='utf-8') as handle:
                snapshots.append(json.load(handle))
        except (OSError, ValueError):
            continue
    # ⚠ A snapshot with an expired window (`resets_at` in the past, the session has not visited Claude for
    # a long time) does not count: that window started long ago, a spend "from it" is the price of many windows.
    def resets_of(row):
        value = float((((row.get('rate_limits') or {}).get('five_hour') or {}).get('resets_at')) or 0)
        return value if value > time.time() else 0.0
    snapshots = [row for row in snapshots if resets_of(row)]
    mine = [row for row in snapshots if row.get('session_id') == session_id]
    pool = mine or sorted(snapshots, key=lambda row: -float(row.get('at') or 0))[:1]
    return resets_of(pool[0]) - 5 * 3600 if pool else 0.0


_CLAUDE_SESSION_LIVE_AGENTS = {}


def _claude_session_live_agents() -> dict:
    # The background subagents with a time ceiling: the extension poll runs in a background thread that
    # the exit of the process does not wait for. One poll per run: both the list and the "hidden" ones call it.
    if 'value' in _CLAUDE_SESSION_LIVE_AGENTS:
        return _CLAUDE_SESSION_LIVE_AGENTS['value']
    result = {}
    thread = threading.Thread(target=lambda: result.update(value=_claude_session_live_agents_fetch()),
                              daemon=True)
    thread.start()
    thread.join(CLAUDE_SESSION_LIVE_AGENTS_WAIT)
    path = os.path.expanduser(CLAUDE_SESSION_LIVE_AGENTS_CACHE)
    if result.get('value') is not None:
        value = result['value']
        try:
            with open(f'{path}.tmp', 'w', encoding='utf-8') as handle:
                json.dump({'at': time.time(), 'agents': value}, handle, ensure_ascii=False)
            os.replace(f'{path}.tmp', path)
        except OSError:
            pass
    else:
        try:
            with open(path, encoding='utf-8') as handle:
                cached = json.load(handle)
            fresh = time.time() - cached.get('at', 0) < CLAUDE_SESSION_LIVE_AGENTS_STALE
            value = cached.get('agents') or {} if fresh else {}
        except (OSError, ValueError, AttributeError):
            value = {}
    _CLAUDE_SESSION_LIVE_AGENTS['value'] = value
    return value


def _claude_session_live_agents_fetch():
    # The background subagents belong to the harness extension (`agents_working`, see docs/claude_plugin_ext.md).
    # If the extension host is down the answer is None (not "there are no subagents"): the cache is taken
    # then, the table does not break because of it. No extensions — the column is empty, which is normal.
    if claude_plugin_ext is None:
        return {}
    results = claude_plugin_ext.claude_plugin_ext_call(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'agents_working')
    if not results:
        return {}
    if any(row is None for row in results):
        return None
    agents = {}
    for row in results:
        for owner, items in (row or {}).items():
            agents.setdefault(owner, []).extend(items)
    return agents


def _claude_session_live_pane_title(pane: str, panes: list) -> str:
    # The pane title without the Claude Code glyphs at the start (✳, a spinner) and the service "Claude
    # Code" — a fresh session sets it while it has no title of its own.
    title = next((row['title'] for row in panes if row['target'] == pane), '') if pane else ''
    title = title.lstrip(' ✳·✻✽✶✢*⠁⠂⠄⡀⢀⠠⠐⠈◐◑◒◓').strip()
    return '' if title in ('Claude Code', 'claude') else title


def _claude_session_live_viewers(rows: list) -> None:
    # A window looking into a background session: Claude Code keeps its own empty session there, while the
    # work is carried by the background one (hidden — it has no terminal), and it draws the status line of
    # the window. The window is attached to the managing process of background sessions, and which exact one
    # it looks into is invisible through the socket — the link goes by the title: Claude Code itself sets
    # the pane header of the window and the title of the background one. The line of the window takes the data of the background session.
    jobs = {row['title']: row for row in rows if row['kind'] == 'bg' and row['title']}
    for row in rows:
        row.setdefault('job', '')
        job = jobs.get(row['title']) if row['kind'] != 'bg' and row['pane'] else None
        if not job:
            continue
        row['job'] = job['sessionId']
        for key in ('status', 'question', 'tokens_in', 'tokens_out', 'window_in', 'window_out', 'window_pct',
                    'agents', 'updated'):
            row[key] = job[key]


def _claude_session_live_nested(row: dict, pids: set) -> bool:
    # A nested launch is not a session of a human: the Agent SDK (`entrypoint: sdk-py` — a gate reviewer
    # and the like) or a process descended from another live session. Otherwise its pane is found through
    # ancestors — the pane of the owner, and the title with it: a twin appeared in the table.
    if row['entrypoint'].startswith('sdk'):
        return True
    return any(ancestor in pids for ancestor in proc_ps_ancestors(row['pid']))


def _claude_session_live_accounts(rows: list) -> None:
    # The account comes from the weekly window reset in the `rate_limits` snapshot of the session (for a
    # window into a background one — of the background session). Anthropic shifts the reset of the same
    # account by an hour or two: close values (`CLAUDE_SESSION_LIVE_ACCOUNT_DRIFT`) are one account, the
    # marker is the smallest of them.
    resets = {}
    for row in rows:
        resets[row['sessionId']] = _claude_session_live_reset(row['job'] or row['sessionId'])
    labels = sorted({value for value in resets.values() if value})
    canon = {}
    for value in labels:
        canon[value] = next((seen for seen in canon.values()
                             if abs(float(seen) - float(value)) < CLAUDE_SESSION_LIVE_ACCOUNT_DRIFT), value)
    for row in rows:
        row['account'] = canon.get(resets[row['sessionId']], '')


def _claude_session_live_reset(session_id: str) -> str:
    try:
        with open(os.path.expanduser(f'~/.cache/claude-rate/{session_id}.json'), encoding='utf-8') as handle:
            limits = json.load(handle).get('rate_limits') or {}
    except (OSError, ValueError):
        return ''
    return str((limits.get('seven_day') or {}).get('resets_at') or '')


def _claude_session_live_born(pid: int) -> float:
    # The start time of the process (an epoch): field 22 of `/proc/<pid>/stat` in ticks since boot.
    # If it cannot be read — 0: then the background commands are not filtered out.
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8') as handle:
            ticks = int(handle.read().rsplit(')', 1)[1].split()[19])
        with open('/proc/stat', encoding='utf-8') as handle:
            boot = next(int(line.split()[1]) for line in handle if line.startswith('btime'))
        return boot + ticks / os.sysconf('SC_CLK_TCK')
    except (OSError, ValueError, IndexError, StopIteration):
        return 0.0


if __name__ == '__main__':
    for item in claude_session_live_list():
        print(f"{'●' if item['status'] == 'busy' else '○'} {item['name'][:34]:<34} {item['status']:<6} "
              f"{item['tokens_in']:>10,} / {item['tokens_out']:<8,} {item['pane'] or '—'}")
