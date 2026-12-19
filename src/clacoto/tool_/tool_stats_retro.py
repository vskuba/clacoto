"""The Retro section: one merged view of the tool gaps, owned by the base.

Search: retro tool gap candidates, searches answered nothing or weakly, solved without a tool
own code, gate friction time sinks suggestions blocks, improve nearest existing tool vs new tool.

The centre of the section is ONE ranked list — "Candidates to create or improve tools" — merged
from two sources:

* the session stream the base already owns: searches that answered nothing or weakly (the find
  events and the `tool_missing` miss registry) and searches whose task was then solved WITHOUT a
  found tool (the `tool_find_outcome` categories own_code/shell/web/subagent/answer);
* the extension retro records: what the installed tools' own retrospectives report (searched not
  found, helpers written by hand), contributed through the `clacoto.retro_sources` seam
  (`clacoto.clacoto.clacoto_stats_sections.clacoto_retro_sources`). The base names no extension:
  no sources installed, the list rides on the session rows alone.

The same intent (the norm of the query text) lands in ONE row with a count per source, the
example queries, the session count and the last-seen day. Each row says "improve <tool>" when a
near existing tool answers the intent — the find event's own top hit first, else the shared
scorer over the inventories (`tool_find_score`, one ranker, never a second) — and "new tool"
when nothing does. Gate friction (the `gate.decision` denies plus the extensions' gate blocks),
time sinks and suggestions ride as secondary blocks. Data + widget specs only; the page is the
renderer's (`docs/ecosystem.md`).

    PYTHONPATH=src:. python -m clacoto.tool_.tool_stats_retro [days] [project]
"""
from datetime import datetime

from clacoto.tool_.tool_stats_base import (TOOL_STATS_OTHER_BUCKET, _tool_stats_bucket_for_label,
                                           _tool_stats_event_project, _tool_stats_norm,
                                           _tool_stats_root, _tool_stats_slot,
                                           _tool_stats_top_words)

# The ranked candidates on the page (the list is centred, not exhaustive).
TOOL_STATS_RETRO_TOP = 20
# Rows kept in the secondary blocks.
TOOL_STATS_RETRO_FRICTION_TOP = 10
TOOL_STATS_RETRO_SINKS_TOP = 10
TOOL_STATS_RETRO_SUGGESTIONS_TOP = 15
# Example queries shown per candidate row.
TOOL_STATS_RETRO_EXAMPLES = 3
# A find event and a miss row of the same session and intent this close together are ONE search
# (a miss dual-writes into both streams) — the intent counts once.
TOOL_STATS_RETRO_DUAL_WRITE_S = 120.0


def tool_stats_retro_collect(events: list, miss_rows: list, journal: list, outcome_map: dict,
                             records: list, since: float = 0.0, until: float = 0.0,
                             recipes_path: str = '', root: str = '', aliases: dict | None = None,
                             show_queries: bool = True) -> tuple:
    """The Retro buckets: merged candidates, gate friction, time sinks, suggestions.

    Search: retro section buckets, merge session and extension retro, rank tool gap candidates.

    Args:
        events: the live usage events of the window (the find stream feeds the session rows).
        miss_rows: the `tool_missing` registry rows of the window (the miss step texts).
        journal: the unified event journal (the `gate.decision` denies feed the friction block).
        outcome_map: `{id(find_event): {'kind', ...}}` from `tool_find_outcome_collect`.
        records: normalized extension retro records (`clacoto_retro_sources`): `{ts, project,
            session, card, source, items}` with items `searched_not_found`, `hand_written`,
            `gate_blocks`, `time_sinks`, `suggestions`.
        since, until: the window bounds (epoch seconds); the records filter on them — a source
            may ignore the window it was handed, the base must not.
        recipes_path, root, aliases: the project resolution inputs, as the other sections use.
        show_queries: False reduces every text to its top words (the shareable page).

    Returns:
        (data, items): `data[day][project]` carries the per-day metrics (`misses`,
        `weak_searches`, `own_code`, `denies`, `records`, `sink_minutes`) and the per-day item
        maps (`gaps`, `friction` — rows `[total, session, subagent, last_t]`; `sinks` — rows
        `[minutes, 0, minutes, last_t]`); `items` the static metadata the widgets read: `gaps`
        (rank order), `friction`, `sinks`, `suggestions`.
    """
    # The bucket helpers (`_tool_stats_event_project`, `_tool_stats_slot`) and the text helpers
    # (`_tool_stats_norm`, `_tool_stats_top_words`) are taken from the `tool_stats_base` leaf at
    # module level — the hub imports this collector, the collector pulls the hub back in nowhere.

    data: dict = {}
    gaps: dict = {}          # intent norm → the merged candidate row
    friction: dict = {}      # what norm → the merged friction row
    sinks: dict = {}         # what norm → the merged time-sink row
    suggestions: list = []
    seen_find: dict = {}     # (session, intent norm) → the find event's t (the miss dedup)

    def label(text):
        return str(text or '')[:160] if show_queries else _tool_stats_top_words(text)

    def mark(rows, key, text, t, source, proj, who=''):
        """One signal into a merged row: per-source counts, the newest text, per-day×project marks."""
        row = rows.get(key)
        if row is None:
            row = rows[key] = {'text': text, 'session': 0, 'subagent': 0, 'last_t': 0.0,
                               'sessions': set(), 'tool': '', 'days': {}, 'examples': []}
        row['subagent' if source == 'subagent' else 'session'] += 1
        if t >= row['last_t']:
            row['last_t'], row['text'] = t, text
        if text and text not in row['examples']:
            row['examples'].append(text)
        if who:
            row['sessions'].add(who)
        day = _retro_day(t)
        if day:
            day_mark = row['days'].setdefault((day, proj), [0, 0])
            day_mark[0 if source == 'session' else 1] += 1
        return row

    # — the session stream: finds answered nothing or weakly, and finds solved without a tool.
    for event in events:
        if str(event.get('kind') or '') != 'find':
            continue
        query = str(event.get('query') or '')
        norm = _tool_stats_norm(query)
        if not norm:
            continue
        t = float(event.get('t') or 0)
        outcome = (outcome_map or {}).get(id(event)) or {}
        weak = bool(event.get('weak')) or not int(event.get('n') or 0)
        solved_without = str(outcome.get('kind') or '') in _retro_solved_kinds()
        if not weak and not solved_without:
            continue
        proj = _tool_stats_event_project(event, recipes_path, root, aliases) \
            or TOOL_STATS_OTHER_BUCKET
        bucket = _tool_stats_slot(data, _retro_day(t), proj)
        if weak:
            bucket['weak_searches'] = bucket.get('weak_searches', 0) + 1
        if solved_without:
            bucket['own_code'] = bucket.get('own_code', 0) + 1
        session = str(event.get('session') or '')
        row = mark(gaps, norm, label(query), t, 'session', proj, who=session)
        hits = event.get('hits') or []
        if hits and not row['tool']:
            row['tool'] = str(hits[0])   # the search's own top hit — the nearest tool already seen
        seen_find[(session, norm)] = t

    # — the miss registry: the step texts the searches recorded as missing. A row of the same
    # session and intent moments apart from a find event is that same search (the dual write).
    for src in miss_rows or []:
        step = str(src.get('step') or '')
        norm = _tool_stats_norm(step)
        if not norm:
            continue
        t = float(src.get('t') or 0)
        session = str(src.get('session') or '')
        proj = _tool_stats_event_project(src, recipes_path, root, aliases) \
            or TOOL_STATS_OTHER_BUCKET          # a temp cwd: machine work, no project folder
        bucket = _tool_stats_slot(data, _retro_day(t), proj)
        bucket['misses'] = bucket.get('misses', 0) + 1     # the registry metric counts every row
        twin = seen_find.get((session, norm))
        if twin is not None and abs(t - twin) <= TOOL_STATS_RETRO_DUAL_WRITE_S:
            continue                                        # the gap row already counts this search
        mark(gaps, norm, label(step), t, 'session', proj, who=session)

    # — the gate friction of the sessions: the denies the gates recorded.
    for event in journal or []:
        if str(event.get('kind') or '') != 'gate.decision':
            continue
        payload = event.get('payload') or {}
        if str(payload.get('verdict') or '') not in ('deny', 'cancel_once'):
            continue
        t = float(event.get('t') or 0)
        gate = str(payload.get('gate') or '') or '(gate)'
        key = str(payload.get('key') or '')
        if not show_queries:
            what = _tool_stats_top_words(f'{gate} {key}') or gate
        elif key:
            what = f'{gate}: {key}'[:160]
        else:
            what = gate
        proj = _tool_stats_event_project(event, recipes_path, root, aliases) \
            or TOOL_STATS_OTHER_BUCKET
        bucket = _tool_stats_slot(data, _retro_day(t), proj)
        bucket['denies'] = bucket.get('denies', 0) + 1
        mark(friction, _tool_stats_norm(what), what, t, 'session', proj)

    # — the extension records: the subagent retrospectives, contributed through the seam.
    for rec in records or []:
        ts = float(rec.get('ts') or 0)
        if ts <= 0 or (since and ts < since) or (until and ts > until):
            continue
        # An extension's record names its own project: the same rule decides, never the basename.
        proj = _tool_stats_bucket_for_label(str(rec.get('project') or ''), root)
        bucket = _tool_stats_slot(data, _retro_day(ts), proj)
        bucket['records'] = bucket.get('records', 0) + 1
        items = rec.get('items') or {}
        who = str(rec.get('card') or rec.get('session') or '')
        for key in ('searched_not_found', 'hand_written'):
            for text in items.get(key) or []:
                text = _retro_text(key, text)
                norm = _tool_stats_norm(text)
                if not norm:
                    continue
                mark(gaps, norm, label(text), ts, 'subagent', proj, who=who)
        for text in items.get('gate_blocks') or []:
            what = label(_retro_text('gate_blocks', text))
            norm = _tool_stats_norm(what)
            if not norm:
                continue
            mark(friction, norm, what, ts, 'subagent', proj, who=who)
        for sink in items.get('time_sinks') or []:
            if isinstance(sink, dict):
                what, minutes = str(sink.get('what') or ''), float(sink.get('minutes') or 0)
            else:
                what, minutes = str(sink or ''), 0.0
            what = label(what)
            norm = _tool_stats_norm(what)
            if not norm:
                continue
            row = mark(sinks, norm, what, ts, 'subagent', proj, who=who)
            row['minutes'] = row.get('minutes', 0.0) + minutes
            day_key = (_retro_day(ts), proj)
            row['day_min'] = row.get('day_min', {})
            row['day_min'][day_key] = round(row['day_min'].get(day_key, 0.0) + minutes, 1)
            if minutes:
                bucket['sink_minutes'] = round(bucket.get('sink_minutes', 0.0) + minutes, 1)
        for text in items.get('suggestions') or []:
            text = _retro_text('suggestions', text)
            if text.strip():
                suggestions.append({'text': label(text), 't': ts})

    # — the ranked rows: one per intent, "improve <tool>" vs "new tool", newest-first secondary blocks.
    items_map = {'gaps': {}, 'friction': {}, 'sinks': {}, 'suggestions': {}}
    ranked = sorted(gaps.values(),
                    key=lambda r: (-(r['session'] + r['subagent']), -r['last_t']))
    for rank, row in enumerate(ranked[:TOOL_STATS_RETRO_TOP], 1):
        gid = str(rank)
        tool = row['tool'] or _retro_nearest(row['text'])
        items_map['gaps'][gid] = {'text': row['text'], 'tool': tool,
                                  'action': 'improve' if tool else 'new',
                                  'last': _retro_day(row['last_t']),
                                  'examples': row['examples'][:TOOL_STATS_RETRO_EXAMPLES],
                                  'sessions': len(row['sessions'])}
        _retro_marks(data, row, gid, 'gaps')
    for rank, row in enumerate(sorted(friction.values(),
                                      key=lambda r: (-(r['session'] + r['subagent']), -r['last_t']))
                               [:TOOL_STATS_RETRO_FRICTION_TOP], 1):
        fid = str(rank)
        items_map['friction'][fid] = {'short': row['text'], 'what': row['text'],
                                      'last': _retro_day(row['last_t']),
                                      'sources': _retro_sources_note(row)}
        _retro_marks(data, row, fid, 'friction')
    for rank, row in enumerate(sorted(sinks.values(), key=lambda r: (-r.get('minutes', 0.0),
                                                                    -r['last_t']))
                               [:TOOL_STATS_RETRO_SINKS_TOP], 1):
        sid = str(rank)
        items_map['sinks'][sid] = {'short': row['text'], 'what': row['text'],
                                   'minutes': round(row.get('minutes', 0.0), 1),
                                   'last': _retro_day(row['last_t'])}
        for (day, proj), minutes in (row.get('day_min') or {}).items():
            bucket = _tool_stats_slot(data, day, proj)
            bucket.setdefault('sinks', {})[sid] = [minutes, 0, minutes, row['last_t']]
    for rank, row in enumerate(sorted(suggestions, key=lambda r: -r['t'])
                               [:TOOL_STATS_RETRO_SUGGESTIONS_TOP], 1):
        items_map['suggestions'][str(rank)] = {'text': row['text'], 'last': _retro_day(row['t'])}
    return data, items_map


def _retro_text(key: str, entry) -> str:
    """One retro item to its intent text: real stores keep dicts, the contract allows strings.

    `searched_not_found` rows carry `{query, what_i_did_instead}`; `hand_written` rows carry
    `{what, where, reusable}`; `gate_blocks` rows carry `{gate, why, resolved}`. The field naming
    the missing thing wins; a plain string rides as it is.
    """
    if isinstance(entry, dict):
        if key == 'searched_not_found':
            return str(entry.get('query') or entry.get('what') or '')
        if key == 'hand_written':
            return str(entry.get('what') or entry.get('where') or '')
        if key == 'gate_blocks':
            gate = str(entry.get('gate') or '')
            why = str(entry.get('why') or entry.get('resolved') or '')
            return f'{gate}: {why}'[:160] if gate and why else (gate or why)
        return str(entry.get('what') or entry.get('query') or entry.get('text') or '')
    return str(entry or '')


def _retro_marks(data: dict, row: dict, item_id: str, map_name: str) -> None:
    """Write one merged row's per-day×project marks into the section buckets.

    A mark is `[total, session, subagent, last_t]` — the client's merge sums the count columns
    and keeps the newest stamp, so any interval shows its own counts of the same row.
    """
    for (day, proj), (n_session, n_sub) in row['days'].items():
        bucket = _tool_stats_slot(data, day, proj)
        bucket.setdefault(map_name, {})[item_id] = [
            n_session + n_sub, n_session, n_sub, row['last_t']]


def _retro_day(t: float) -> str:
    """The local day label of an epoch stamp; 0 — today (a stampless row rides the newest day)."""
    return datetime.fromtimestamp(t or 0).strftime('%Y-%m-%d')


def _retro_solved_kinds() -> tuple:
    """The outcome kinds that mean the task was solved WITHOUT a found clacoto tool."""
    from clacoto.tool_.tool_find_outcome import TOOL_FIND_OUTCOME_SOLVED  # noqa: PLC0415
    return TOOL_FIND_OUTCOME_SOLVED


def _retro_nearest(query: str) -> str:
    """The nearest existing tool for an intent, by the shared ranker; '' when nothing is near.

    `tool_find_score` ranks the inventories with the SAME scorer `tool_find` uses — one ranker,
    no second similarity engine. A top hit weighing at or above the search's own weak threshold
    (or covering the query words at it) is a near tool: the candidate reads "improve <tool>".
    """
    if not query:
        return ''
    from clacoto.tool_.tool_find import (TOOL_FIND_WEAK, TOOL_FIND_WEAK_WEIGHT,  # noqa: PLC0415
                                         tool_find_score)
    try:
        found = tool_find_score(query, [], limit=1, tests=False)
    except Exception:  # noqa: BLE001 — a ranking failure leaves the candidate a plain "new tool"
        return ''
    top = found[0] if found else None
    if not isinstance(top, dict):
        return ''
    try:
        weight, coverage = float(top.get('weight') or 0), float(top.get('coverage') or 0)
    except (TypeError, ValueError):
        return ''
    if weight < TOOL_FIND_WEAK_WEIGHT and coverage < TOOL_FIND_WEAK:
        return ''
    return str(top.get('name') or '')


def _retro_sources_note(row: dict) -> str:
    """Where a friction row came from: 'session', 'subagent' or both."""
    if row['session'] and row['subagent']:
        return 'session + subagent'
    return 'subagent' if row['subagent'] else 'session'


def _main(argv) -> int:
    """CLI: the terminal view of the retro candidates over the last N days."""
    import os  # noqa: PLC0415 — the CLI only
    import time  # noqa: PLC0415 — the CLI only

    from clacoto.clacoto.clacoto_journal import clacoto_journal_load  # noqa: PLC0415
    from clacoto.clacoto.clacoto_stats_sections import clacoto_retro_sources  # noqa: PLC0415
    from clacoto.tool_.tool_find_outcome import tool_find_outcome_collect  # noqa: PLC0415
    from clacoto.tool_.tool_missing import tool_missing_load  # noqa: PLC0415
    from clacoto.tool_.tool_usage import tool_usage_event_live, tool_usage_load  # noqa: PLC0415

    days = int(argv[0]) if argv and argv[0].isdigit() else 30
    project = argv[1] if len(argv) > 1 else ''
    now = time.time()
    since_ts = now - days * 86400 if days else 0.0
    root = _tool_stats_root('', project) or os.getcwd()
    short = project if project and '/' not in project else ''
    events = [e for e in tool_usage_load('', days=days) if tool_usage_event_live(e)]
    miss_rows = tool_missing_load(days=days)
    journal = [e for e in clacoto_journal_load(days=days) if tool_usage_event_live(e)]
    outcome_map = tool_find_outcome_collect(events, since=since_ts)
    window = {'since': since_ts, 'until': now, 'days': days, 'now': now,
              'project': short, 'root': root}
    records = clacoto_retro_sources(window)
    _data, items = tool_stats_retro_collect(events, miss_rows, journal, outcome_map, records,
                                           since=since_ts, until=now, root=root,
                                           show_queries=True)
    gaps = items['gaps']
    print(f'Retro candidates ({days}d, {len(records)} extension record(s)):')
    for gid, meta in gaps.items():
        note = f"improve {meta['tool']}" if meta['action'] == 'improve' else 'new tool'
        print(f"  {gid}. [{note}] {meta['text']}  (last {meta['last']})")
    if not gaps:
        print('  none — no searches answered weakly, no extension records in the window')
    return 0


if __name__ == '__main__':
    import sys

    raise SystemExit(_main(sys.argv[1:]))
