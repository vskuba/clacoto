"""The Retro section: one merged view of the tool gaps, owned by the base.

Search: retro tool gap candidates, searches answered nothing or weakly, solved without a tool
own code, gate friction time sinks suggestions blocks, improve nearest existing tool vs new tool.

The centre of the section is ONE ranked list — "Candidates to create or improve tools" — and it
is the render of ONE tool-decisions report (`tool_.tool_usage_decisions.tool_usage_decisions`
with `light=True`), the same engine `cct usage --decisions` and the SessionStart pending line
read: the weak-search clusters, the contributed signals, the crashes and the inventory's untouched
tools, grouped by the report's Jaccard law, weighted, settled against the machine's decision
state. The section holds no candidate engine of its own — no second grouping, no second ranking,
no top-20 truncation of a differently-keyed map — it was the §8-1 divergence (page 0 candidates
while `--decisions` listed its rows). What the streams still feed directly are the COUNTERS of the
day buckets (`misses`, `weak_searches`, `own_code`, `denies`, `records`, `sink_minutes`) and the
secondary blocks (gate friction, time sinks, suggestions) — metrics and evidence, not candidates.

The candidate rows carry the report's own ids (`decisions[i]['id']`), so the marks a day pass and
the rolling-hour pass write point at the same metadata, and the future dashboard decision tile
has the id to settle. Each row's evidence stamps ride the report as `marks` (`[t, project, who]`),
which is what the day×project buckets are written from — one grouping, in the engine, bucketed
here only.

The same intent (the norm of the query text) lands in ONE row with a count per source, the
example queries, the session count and the last-seen day. Each row says "improve <tool>" when a
near existing tool answers the intent — the find event's own top hit first, else the shared
scorer over the inventories (`tool_find_score`, one ranker, never a second) — and "new tool"
when nothing does. Every row also says WHERE the tool belongs (`_retro_scope`): an existing
tool's own floor — the layer, one extension, one project — walked the way the search resolves
names; a new tool gets a proposal from the evidence (`tool_stats_retro_propose`), and `scope?`
where the evidence says nothing honest. Every row also comes WITH a name (`_retro_name`): the
full namespaced identity of an existing tool and its `cct` call, or — for a new tool — the
source card's proposal that passed the naming rules, else a deterministic derivation from the
same evidence; the row says who chose it. Gate friction (the `gate.decision` denies plus the
extensions' gate blocks), time sinks and suggestions ride as secondary blocks. Data + widget
specs only; the page is the renderer's (`docs/ecosystem.md`).

    PYTHONPATH=src:. python -m clacoto.tool_.tool_stats_retro [days] [project]
"""
import re
from datetime import datetime
from pathlib import Path

from clacoto.tool_.tool_stats_base import (TOOL_STATS_LEGACY_BUCKET, TOOL_STATS_LAYER_BUCKET,
                                           TOOL_STATS_OTHER_BUCKET, _tool_stats_bucket_for_label,
                                           _tool_stats_event_project, _tool_stats_norm,
                                           _tool_stats_root, _tool_stats_slot,
                                           _tool_stats_top_words)

# The candidate rows rendered into the section (the list is centred, not exhaustive; the
# ranking is the decisions report's own — weight order — this is only the model-size cap,
# raised from 20 when the section stopped running its own aggregator, §8-1/§9.5 of the recon).
TOOL_STATS_RETRO_TOP = 40
# Rows whose cct name the section still derives through the shared ranker (each is a scoring
# walk): the cap covers the head of the list the page shows first; deeper rows keep the badge
# and say `name?` rather than pay a walk each.
TOOL_STATS_RETRO_NAME_TOP = 20
# Rows kept in the secondary blocks.
TOOL_STATS_RETRO_FRICTION_TOP = 10
TOOL_STATS_RETRO_SINKS_TOP = 10
TOOL_STATS_RETRO_SUGGESTIONS_TOP = 15
# Example queries shown per candidate row.
TOOL_STATS_RETRO_EXAMPLES = 3
# How far the name derivation looks into the ranker's list for a namespace that speaks the intent.
TOOL_STATS_RETRO_DERIVE_HITS = 6
# Project-name words that name no subject: the shape of a repo name, not what it is about —
# a scope proposal counts a text as naming a project only by a word left after these go out.
TOOL_STATS_RETRO_GENERIC_WORDS = frozenset(
    ('core', 'main', 'app', 'apps', 'service', 'services', 'src', 'lib', 'tool', 'tools',
     'project', 'projects', 'dev'))
# The selector's buckets that name NO concrete project (tool_stats_base): 'Other' is machine work
# with no project to hang on, the layer and legacy buckets are the shared machinery itself. The
# scope rule reads them as shared/none evidence, never as a project to name in a chip.
TOOL_STATS_RETRO_BUCKET_LABELS = frozenset(
    (TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET, TOOL_STATS_OTHER_BUCKET, '(unknown)'))
# The canonical tool name (docs/project_tools.md, checked by code_lint): the folder's object
# word followed by the matter words — `code_debt_scan` under `code_/`. A proposed name that
# misses this shape is not a name; the base derives one instead.
TOOL_STATS_RETRO_NAME_RE = re.compile(r'^[a-z][a-z0-9]*(_[a-z0-9]+)+$')
# Words a name must not be made of: they ride every intent sentence and name no subject.
TOOL_STATS_RETRO_STOP_WORDS = frozenset(
    ('the', 'and', 'but', 'not', 'for', 'from', 'with', 'that', 'this', 'these', 'those',
     'its', 'are', 'was', 'were', 'been', 'does', 'did', 'have', 'has', 'had', 'all', 'any',
     'some', 'each', 'every', 'other', 'into', 'over', 'under', 'again', 'once', 'when',
     'where', 'while', 'which', 'what', 'then', 'than', 'such', 'yes', 'make', 'makes',
     'made', 'using', 'get', 'gets', 'got', 'put', 'puts', 'give', 'gave', 'run', 'runs',
     'instead', 'helper', 'helpers', 'script', 'scripts', 'thing', 'stuff', 'work', 'works',
     'done', 'need', 'needs', 'needed', 'want', 'wants', 'call', 'calls', 'way', 'ways',
     'time', 'times', 'day', 'week', 'can', 'may', 'must', 'will', 'shall', 'should',
     'would', 'could', 'might', 'across', 'between', 'among', 'per', 'via', 'onto', 'upon',
     'inside', 'outside', 'within'))


def tool_stats_retro_collect(events: list, miss_rows: list, journal: list, outcome_map: dict,
                             records: list, since: float = 0.0, until: float = 0.0,
                             recipes_path: str = '', root: str = '', aliases: dict | None = None,
                             show_queries: bool = True, bucket_key=None,
                             decisions: dict | None = None) -> tuple:
    """The Retro buckets: the decisions report's candidates, gate friction, time sinks, suggestions.

    Search: retro section buckets, merge session and extension retro, rank tool gap candidates.

    Args:
        events: the live usage events of the window (the find stream feeds the session rows).
        miss_rows: the `tool_missing` registry rows of the window (the miss step texts).
        journal: the unified event journal (the `gate.decision` denies feed the friction block).
        outcome_map: `{id(find_event): {'kind', ...}}` from `tool_find_outcome_collect`.
        records: normalized extension retro records (`clacoto_retro_sources`): `{ts, project,
            session, card, source, items}` with items `searched_not_found`, `hand_written`,
            `gate_blocks`, `time_sinks`, `suggestions`. A `searched_not_found` or `hand_written`
            entry may carry `proposed`: the name, namespace and scope the card wants for the
            tool — the base validates every proposal and derives one where it fails.
        since, until: the window bounds (epoch seconds); the records filter on them — a source
            may ignore the window it was handed, the base must not.
        recipes_path, root, aliases: the project resolution inputs, as the other sections use.
        show_queries: False reduces every text to its top words (the shareable page).
        bucket_key: an optional epoch→key callable overriding the day bucket (the rolling-24 h
            pass passes `tool_stats_base_hour_key`). Item labels keep the calendar day either way.
        decisions: a ready light tool-decisions report (tests, and the rolling-hour pass — the
            collector caches one report per model build, so the section renders ONE report);
            empty — the report is built here through `tool_stats_retro_decisions`.

    Returns:
        (data, items): `data[day][project]` carries the per-day metrics (`misses`,
        `weak_searches`, `own_code`, `denies`, `records`, `sink_minutes`) and the per-day item
        maps (`gaps`, `friction` — rows `[total, session, subagent, last_t]`; `sinks` — rows
        `[minutes, 0, minutes, last_t]`); `items` the static metadata the widgets read: `gaps`
        (the report's order — the key is the decision id; each entry carries `kind`, `weight`
        and `scope` `{kind, name, path}`: where the tool belongs; `proposed` `{name, namespace,
        cct, by}`: the name it carries, chosen by the floor, the source card or the base's
        derivation; and `projects`: the evidence projects of the row), `friction`, `sinks`,
        `suggestions`.
    """
    # The bucket helpers (`_tool_stats_event_project`, `_tool_stats_slot`) and the text helpers
    # (`_tool_stats_norm`, `_tool_stats_top_words`) are taken from the `tool_stats_base` leaf at
    # module level — the hub imports this collector, the collector pulls the hub back in nowhere.

    data: dict = {}
    _day = bucket_key or _retro_day  # the bucket of a timestamp: the day, or the hour in the pass
    friction: dict = {}      # what norm → the merged friction row
    sinks: dict = {}         # what norm → the merged time-sink row
    suggestions: list = []

    def label(text):
        return str(text or '')[:160] if show_queries else _tool_stats_top_words(text)

    def mark(rows, key, text, t, source, proj, who='', prop=None):
        """One signal into a merged row: per-source counts, the newest text, per-day×project marks.

        `prop` — the source card's `proposed` dict of an extension entry: the name and scope it
        wants for the tool; the newest non-empty proposal rides (the freshest card saw most).
        """
        row = rows.get(key)
        if row is None:
            row = rows[key] = {'text': text, 'session': 0, 'subagent': 0, 'last_t': 0.0,
                               'sessions': set(), 'tool': '', 'days': {}, 'examples': [],
                               'proposed': None, 'prop_t': 0.0}
        row['subagent' if source == 'subagent' else 'session'] += 1
        if t >= row['last_t']:
            row['last_t'], row['text'] = t, text
        if isinstance(prop, dict) and prop and t >= row['prop_t']:
            row['proposed'], row['prop_t'] = prop, t
        if text and text not in row['examples']:
            row['examples'].append(text)
        if who:
            row['sessions'].add(who)
        day = _day(t)
        if day:
            day_mark = row['days'].setdefault((day, proj), [0, 0])
            day_mark[0 if source == 'session' else 1] += 1
        return row

    # — the session stream: the day counters of weak searches and solved-without-a-tool outcomes.
    # (The candidates these searches used to seed live in the decisions report — one grouping.)
    for event in events:
        if str(event.get('kind') or '') != 'find':
            continue
        if not _tool_stats_norm(str(event.get('query') or '')):
            continue
        t = float(event.get('t') or 0)
        outcome = (outcome_map or {}).get(id(event)) or {}
        weak = bool(event.get('weak')) or not int(event.get('n') or 0)
        solved_without = str(outcome.get('kind') or '') in _retro_solved_kinds()
        if not weak and not solved_without:
            continue
        proj = _tool_stats_event_project(event, recipes_path, root, aliases) \
            or TOOL_STATS_OTHER_BUCKET
        bucket = _tool_stats_slot(data, _day(t), proj)
        if weak:
            bucket['weak_searches'] = bucket.get('weak_searches', 0) + 1
        if solved_without:
            bucket['own_code'] = bucket.get('own_code', 0) + 1

    # — the miss registry: the metric of recorded missing steps (the step texts reach the
    # candidates through the weak finds the registry double-wrote from).
    for src in miss_rows or []:
        step = str(src.get('step') or '')
        if not _tool_stats_norm(step):
            continue
        t = float(src.get('t') or 0)
        proj = _tool_stats_event_project(src, recipes_path, root, aliases) \
            or TOOL_STATS_OTHER_BUCKET          # a temp cwd: machine work, no project folder
        bucket = _tool_stats_slot(data, _day(t), proj)
        bucket['misses'] = bucket.get('misses', 0) + 1     # the registry metric counts every row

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
        bucket = _tool_stats_slot(data, _day(t), proj)
        bucket['denies'] = bucket.get('denies', 0) + 1
        mark(friction, _tool_stats_norm(what), what, t, 'session', proj)

    # — the extension records: the subagent retrospectives, contributed through the seam.
    for rec in records or []:
        ts = float(rec.get('ts') or 0)
        if ts <= 0 or (since and ts < since) or (until and ts > until):
            continue
        # An extension's record names its own project: the same rule decides, never the basename.
        proj = _tool_stats_bucket_for_label(str(rec.get('project') or ''), root)
        bucket = _tool_stats_slot(data, _day(ts), proj)
        bucket['records'] = bucket.get('records', 0) + 1
        items = rec.get('items') or {}
        who = str(rec.get('card') or rec.get('session') or '')
        # The gap candidates these records carry reach the section through the decisions
        # report (the `usage_signals` seam feeds the same store) — the section does not
        # group them a second way.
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
            day_key = (_day(ts), proj)
            row['day_min'] = row.get('day_min', {})
            row['day_min'][day_key] = round(row['day_min'].get(day_key, 0.0) + minutes, 1)
            if minutes:
                bucket['sink_minutes'] = round(bucket.get('sink_minutes', 0.0) + minutes, 1)
        for text in items.get('suggestions') or []:
            text = _retro_text('suggestions', text)
            if text.strip():
                suggestions.append({'text': label(text), 't': ts})

    # — the candidates: the ONE decisions report, rendered (engine order, engine ids), plus
    # the newest-first secondary blocks built from the streams above.
    items_map = {'gaps': {}, 'friction': {}, 'sinks': {}, 'suggestions': {}}
    report = decisions if decisions is not None else tool_stats_retro_decisions(
        events, root, until, records)
    _render_gap_rows(items_map['gaps'], report, data, _day, root, label, since, until)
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





def tool_stats_retro_decisions(events: list, root: str = '', until: float = 0.0,
                              records: list | None = None) -> dict:
    """The ONE light decisions report the section renders — built once per model collection.

    Search: retro decisions report, one engine light report, stats retro candidates source

    Same engine, same feeds as the CLIs: the live window events, the real tool catalog (the one
    inventory resolver), the contributed signals (the extension resolver — the very rows
    `cct usage` weighs, so the page and the CLI answer from one report), the machine's settled
    state. The collector's records (the `clacoto.retro_sources` seam) are mapped to the signal
    schema only when no provider answers — the loop stays closed on a machine where just the
    records seam is wired. The rolling-hour pass reuses the day pass's report when its inputs are
    a subset of the ones it was built from — the row ids written as marks are then identical in
    both bucket families (a mark must never point at a decision the section does not render).
    """
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions,
                                                    tool_usage_decisions_inventory,
                                                    tool_usage_decisions_state_load,
                                                    tool_usage_decisions_signals)

    key = (str(root or ''), float(until or 0.0))
    memo = _RETRO_DECISIONS_MEMO
    # The held `inputs` keep the source objects alive: `id()` of a freed dict is recycled by the
    # allocator, and a recycled address would fake a subset hit for unrelated later events.
    ids = {id(e) for e in events} | {id(r) for r in records or []}
    if memo.get('key') == key and memo['ids'] >= ids:
        return memo['report']
    # One source of truth: when the `usage_signals` providers answer, their rows are THE feed —
    # the same one `cct usage` weighs, so the page and the CLI cannot drift. The collector's
    # records (the `clacoto.retro_sources` seam) map to the signal schema only for a machine
    # where no provider answers — a stale plugin cache, an extension that keeps the records seam
    # alone — and then the section still closes the loop instead of showing an empty list.
    provided = tool_usage_decisions_signals()
    signals = provided or _retro_record_signals(records or [])
    report = tool_usage_decisions(events, tool_usage_decisions_inventory(root),
                                  signals, tool_usage_decisions_state_load(),
                                  days=0, scope='all-projects', light=True)
    _RETRO_DECISIONS_MEMO.clear()
    _RETRO_DECISIONS_MEMO.update({'key': key, 'ids': ids, 'report': report,
                                  'inputs': (events, records)})
    return report


def tool_stats_retro_propose(projects, text: str = '') -> tuple:
    """Where a NEW tool belongs, from the row's evidence — a small rule, ties go to the project.

    Search: propose a new tool scope, layer or project for a candidate, candidate scope rule

    The evidence is the projects the selector resolved for the row (tool_stats_base, one rule):
    concrete project names plus the shared buckets. The `Clacoto (layer & plugins)` and
    `Legacy (old core)` buckets are work done on the shared machinery — a tool born there is a
    shared tool; `Other` and the retired `(unknown)` name no project at all. What remains, in
    order:
      * the text names exactly one concrete project → that project; a tie, and ties go to the
        project: knowledge about a concrete project never enters the shared layer (the layer's rule);
      * the text names two or more projects → ('?', '') — a shared need wearing project words,
        no guessing which home a row with several named subjects has;
      * the evidence spans two or more concrete projects and the text names none → ('layer', ''):
        several repos need the same thing — that is what universal means;
      * all the evidence sits in one project → that project (the same tie rule) — even when a
        row also saw the layer machine, one concrete home keeps its knowledge out of the layer;
      * no concrete project at all, but the evidence rests on a shared bucket → ('layer', ''):
        work born on the layer and its plugins is a tool of the shared floor;
      * no project evidence at all → ('?', '') — say `scope?`, do not guess.

    The namespace of the nearest existing tool speaks for "improve" rows only — a "new tool"
    row has no near tool by construction — `_retro_where` reads that floor for them.

    Returns:
        (kind, name): ('layer'|'plugin'|'project'|'?', the plugin or project named or '').
    """
    labels = {str(p or '') for p in (projects or [])
              if p and p not in ('(unknown)', TOOL_STATS_OTHER_BUCKET)}
    shared = bool(labels & {TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET})
    named_projects = sorted(labels - TOOL_STATS_RETRO_BUCKET_LABELS)
    named = [p for p in named_projects if _retro_text_names(p, text)]
    if len(named) == 1:
        return ('project', named[0])
    if len(named) > 1:
        return ('?', '')
    if len(named_projects) > 1:
        return ('layer', '')
    if len(named_projects) == 1:
        return ('project', named_projects[0])     # one concrete home: the tie, even beside shared
    if shared:
        return ('layer', '')                       # no project, but the shared machinery itself
    return ('?', '')



_RETRO_DECISIONS_MEMO: dict = {}   # one slot: {key, ids, report} — the day and hour passes share


def _retro_record_signals(records: list) -> list:
    """Retro records (the `clacoto.retro_sources` shape) mapped to the contributed-signal schema.

    Search: retro records to usage signals mapping, stats retro join seams signal schema

    The generic mapping of the shape `docs/ecosystem.md` §3.5 documents — gap entries may carry
    the card's `proposed` name, which rides through to the report. Records from a store the
    `usage_signals` providers also read arrive twice by nature; `_join_signals` folds them.
    """
    from clacoto.tool_.tool_usage_decisions import _signal_normalize

    out = []
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        common = {'ts': rec.get('ts'), 'session': rec.get('session'), 'project': rec.get('project'),
                  'card': rec.get('card'), 'source': str(rec.get('source') or 'retro source')}
        items = rec.get('items') or {}
        for entry in items.get('searched_not_found') or []:
            query = (str(entry.get('query') or '') if isinstance(entry, dict) else str(entry or ''))
            if query.strip():
                out.append(_signal_normalize(
                    {**common, 'kind': 'searched_not_found', 'query': query.strip(),
                     'note': (str(entry.get('what_i_did_instead') or entry.get('note') or '')
                              if isinstance(entry, dict) else ''),
                     **({'proposed': entry['proposed']}
                        if isinstance(entry, dict) and isinstance(entry.get('proposed'), dict)
                        else {})}))
        for entry in items.get('hand_written') or []:
            what = (str(entry.get('what') or '') if isinstance(entry, dict) else str(entry or ''))
            if what.strip():
                out.append(_signal_normalize(
                    {**common, 'kind': 'hand_written', 'what': what.strip(),
                     'note': (str(entry.get('where') or entry.get('note') or '')
                              if isinstance(entry, dict) else ''),
                     **({'proposed': entry['proposed']}
                        if isinstance(entry, dict) and isinstance(entry.get('proposed'), dict)
                        else {})}))
        for entry in items.get('gate_blocks') or []:
            gate = entry.get('gate') if isinstance(entry, dict) else entry
            if str(gate or '').strip():
                note = (str(entry.get('why') or '') if isinstance(entry, dict) else '')
                out.append(_signal_normalize({**common, 'kind': 'gate_block', 'what': str(gate),
                                              'note': note}))
        for entry in items.get('time_sinks') or []:
            sink_what = (str(entry.get('what') or '') if isinstance(entry, dict)
                         else str(entry or ''))
            if sink_what.strip():
                out.append(_signal_normalize(
                    {**common, 'kind': 'time_sink', 'what': sink_what.strip(),
                     'minutes': (entry.get('minutes') or 0) if isinstance(entry, dict) else 0}))
        for text in items.get('suggestions') or []:
            if str(text or '').strip():
                out.append(_signal_normalize({**common, 'kind': 'suggestion', 'what': str(text)}))
    return [one for one in out if one is not None]


def _render_gap_rows(out: dict, report: dict, data: dict, _day, root: str, label,
                     since: float = 0.0, until: float = 0.0) -> None:
    """The report's create/improve rows into `items['gaps']` + per-day×project marks.

    The engine ranked them (weight, then kind, then recency); the section keeps that order and
    its ids — no second grouping, no second score. `fix` and `remove_merge` are remedies of the
    CLI, not candidates to create or improve, so they stay out of this list. A mark row is
    `[total, session, subagent, last_t]`, the tuple the page's aggregate sums per interval.
    """
    from clacoto.tool_.tool_usage_decisions import (TOOL_USAGE_DECISION_CREATE,
                                                    TOOL_USAGE_DECISION_IMPROVE)

    derived = 0
    for row in report.get('decisions') or []:
        kind = row.get('kind')
        if kind not in (TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_IMPROVE):
            continue
        gid = str(row.get('id') or '')
        if not gid or len(out) >= TOOL_STATS_RETRO_TOP:
            continue
        evidence = row.get('evidence') or {}
        cluster = (evidence.get('search_journal') or [{}])[0]
        text = label(row.get('title') or row.get('key'))
        tool = ''
        if kind == TOOL_USAGE_DECISION_IMPROVE:
            # the claim names its tool already: the reword cluster's best hit, the shown-not-run
            # module itself, the memory record's module — no walk needed to say "improve".
            tool = (str((cluster.get('best') or {}).get('hit') or '')
                    or (str(row.get('key') or '') if 'shown' in cluster else '')
                    or str(row.get('module') or ''))
        marks = [m for m in (row.get('marks') or [])
                 if isinstance(m, (list, tuple)) and len(m) >= 2
                 and (not since or float(m[0] or 0) >= since)
                 and (not until or float(m[0] or 0) <= until)]
        head = derived < TOOL_STATS_RETRO_NAME_TOP          # the ranker walks are paid for the head only
        if not tool and head:
            tool = _retro_nearest(text)
        if tool or head:
            derived += 1
        projs = sorted({(_tool_stats_bucket_for_label(str(m[1] or ''), root) or TOOL_STATS_OTHER_BUCKET)
                        for m in marks})
        prop = row.get('proposed') if isinstance(row.get('proposed'), dict) else None
        scope = _retro_scope(tool, text, projs, root, prop)
        # The cluster's examples are people's raw phrasings — they ride through `label`, the same
        # mask the row text does, so a shareable page reduces them to top words too (§ privacy).
        examples = [label(one) for one in (cluster.get('examples') or [])][:TOOL_STATS_RETRO_EXAMPLES]
        if not examples:
            examples = [label(one.get('what') or one.get('note') or '')
                        for one in (evidence.get('contributed') or [])][:TOOL_STATS_RETRO_EXAMPLES]
        out[gid] = {'text': text, 'tool': tool,
                    'action': 'improve' if tool else 'new',
                    'kind': kind, 'weight': row.get('weight', 0),
                    'last': str(row.get('last') or '') or _retro_day(float(row.get('last_t') or 0)),
                    'examples': examples,
                    'sessions': int(row.get('sessions') or 0),
                    'scope': scope,
                    'proposed': (_retro_name(tool, text, root, prop, scope) if (tool or head)
                                 else {'name': '', 'namespace': '', 'cct': '', 'by': 'ask'}),
                    'projects': [p for p in projs if p and
                                 p not in ('(unknown)', TOOL_STATS_OTHER_BUCKET)][:4]}
        for mark in marks:
            ts = float(mark[0] or 0)
            day = _day(ts)
            if not day:
                continue
            proj = _tool_stats_bucket_for_label(str(mark[1] or ''), root) or TOOL_STATS_OTHER_BUCKET
            bucket = _tool_stats_slot(data, day, proj)
            row_mark = bucket.setdefault('gaps', {}).setdefault(gid, [0, 0, 0, 0])
            row_mark[0] += 1
            row_mark[1 if int(mark[2] if len(mark) > 2 else 0) == 0 else 2] += 1
            if ts > row_mark[3]:
                row_mark[3] = ts
def _retro_text(key: str, entry) -> str:
    """One retro item to its intent text: real stores keep dicts, the contract allows strings.

    `searched_not_found` rows carry `{query, what_i_did_instead}`; `hand_written` rows carry
    `{what, where, reusable}`; `gate_blocks` rows carry `{gate, why, resolved}`. The field naming
    the missing thing wins; a plain string rides as it is. A gap entry may additionally carry
    `proposed` — the name/namespace/scope the card wants for the tool — read off the entry itself
    in the collect loop, never through this text seam.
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


def _retro_nearest_detail(query: str, limit: int = 1) -> list:
    """The shared ranker's top raw hits for an intent, threshold unapplied; [] when unreachable.

    One ranker, one walk: the name decision reads the top hit, the name derivation reads the
    top few — the inventories behind them are process-cached, the ranking is cheap.
    """
    if not query:
        return []
    from clacoto.tool_.tool_find import tool_find_score  # noqa: PLC0415 — one ranker, no second
    try:
        found = tool_find_score(query, [], limit=limit, tests=False)
    except Exception:  # noqa: BLE001 — a ranking failure leaves the candidate unnamed-but-new
        return []
    return [hit for hit in found or [] if isinstance(hit, dict)]


def _retro_nearest(query: str) -> str:
    """The nearest existing tool for an intent, by the shared ranker; '' when nothing is near.

    `tool_find_score` ranks the inventories with the SAME scorer `tool_find` uses — one ranker,
    no second similarity engine. A top hit weighing at or above the search's own weak threshold
    (or covering the query words at it) is a near tool: the candidate reads "improve <tool>".
    """
    from clacoto.tool_.tool_find import TOOL_FIND_WEAK, TOOL_FIND_WEAK_WEIGHT  # noqa: PLC0415
    top = _retro_nearest_detail(query)[0:1]
    if not top:
        return ''
    try:
        weight, coverage = float(top[0].get('weight') or 0), float(top[0].get('coverage') or 0)
    except (TypeError, ValueError):
        return ''
    if weight < TOOL_FIND_WEAK_WEIGHT and coverage < TOOL_FIND_WEAK:
        return ''
    return str(top[0].get('name') or '')


def _retro_text_names(project: str, text: str) -> bool:
    """Whether the intent text names one project: its slug, or a distinctive word of it."""
    low = str(text or '').lower()
    slug = str(project or '').lower()
    if not slug or not low:
        return False
    if re.search(r'(?<!\w)' + re.escape(slug) + r'(?!\w)', low):
        return True
    return any(len(word) >= 4 and word not in TOOL_STATS_RETRO_GENERIC_WORDS
               and re.search(r'(?<!\w)' + re.escape(word) + r'(?!\w)', low)
               for word in re.split(r'[^a-z0-9]+', slug))


def _retro_where(tool: str, root: str = '') -> tuple:
    """Where an existing tool lives — the walk the search itself takes, once by that name.

    The floors are walked in the search's own order (project roots, extension floors, the
    shared layer last), so a name two floors carry belongs to the one the search would have
    answered with: the chip and the ranking never disagree. `root` names the shared layer.

    Returns:
        (kind, name, path): 'layer' | 'plugin' + the extension name | 'project' + the project
        name, and the module address of the tool; ('', '', '') — the name is not on any floor
        (a tool that moved away or died), or the walk itself was impossible.
    """
    if not tool:
        return ('', '', '')
    try:
        from clacoto.tool_.tool_find import _roots  # noqa: PLC0415 — the search's own walk
        bases, _skipped = _roots(root=root or None)
    except Exception:  # noqa: BLE001 — no walk: the row falls back to `scope?`
        return ('', '', '')
    needle, tail = str(tool), str(tool).rsplit('.', 1)[-1]
    for base in bases:
        for record in base['records']:
            if _retro_record_is(record, needle, tail):
                kind, who = _retro_floor(base)
                return (kind, who, _retro_module_of(record) or str(record.get('where') or ''))
    return ('', '', '')


def _retro_record_is(record: dict, tool: str, tail: str) -> bool:
    """Whether one inventory record IS the named tool: its own name, or its module address.

    A name answers the bare tool word (`file_file_list`); a module key
    (`clacoto.deploy_.deploy_precheck_main`) answers through the address of the file — the
    same two spellings the usage journal keys its find hits by.
    """
    name = str(record.get('name') or '')
    if name and name == tool:
        return True
    where = str(record.get('where') or '')
    if not where.endswith('.py') or tail not in where:
        return False
    module = _retro_module_of(record)
    return module == tool or module.rsplit('.', 1)[-1] == tail


def _retro_floor(base: dict) -> tuple:
    """The scope of one search root: the layer, one extension's floor, or one project's."""
    if base.get('default'):
        return ('layer', '')
    try:
        from clacoto.tool_.tool_find_roots import tool_find_roots_extension_rows  # noqa: PLC0415
        for root, name in tool_find_roots_extension_rows():   # both install modes, named
            if str(Path(root).resolve()) == str(base['base']):
                return ('plugin', name or base['base'].name)
    except Exception:  # noqa: BLE001 — discovery is failure-soft by contract
        pass
    tag = str(base.get('tag') or '')
    return ('project', tag.split('/', 1)[0] if '/' in tag else (tag or base['base'].name))


def _retro_module_of(record: dict) -> str:
    """The module address of a record — the hover line of an "improve <tool>" badge; '' for data."""
    where = str(record.get('where') or '')
    if not where.endswith('.py'):
        return ''
    from clacoto.tool_.tool_catalog import tool_catalog_module_name  # noqa: PLC0415
    return tool_catalog_module_name(where)


def _retro_scope(tool: str, text: str, projects: list, root: str = '', prop=None) -> dict:
    """One candidate's scope verdict: WHERE the tool belongs, as the page's chip reads it.

    An existing tool ("improve" row) lives where the search's walk finds it — the layer, one
    extension, one project; a name the floors do not carry (a tool that moved away or died)
    gets `scope?`, not a guess. A new tool takes the scope its source card proposed when the
    proposal is sound (`_retro_scope_prop`), else the evidence rule (`tool_stats_retro_propose`).
    """
    if tool:
        kind, who, path = _retro_where(tool, root)
        if kind:
            return {'kind': kind, 'name': who, 'path': path}
        return {'kind': '?', 'name': '', 'path': ''}
    if isinstance(prop, dict):
        ok = _retro_scope_prop(prop.get('scope'), projects)
        if ok:
            return {'kind': ok[0], 'name': ok[1], 'path': ''}
    kind, who = tool_stats_retro_propose(projects, text)
    return {'kind': kind, 'name': who, 'path': ''}


def _retro_scope_prop(scope, projects) -> tuple | None:
    """The source card's proposed scope, validated; None — the evidence rule answers instead.

    A shape the chip understands (`{'kind', 'name'}` or `'kind: name'`); a layer needs no name,
    a plugin or a project must name it; a proposed project the row's evidence never saw is the
    card misjudging its own stream — the base does not carry a project no session touched.
    """
    kind = who = ''
    if isinstance(scope, dict):
        kind = str(scope.get('kind') or '').strip().lower()
        who = str(scope.get('name') or '').strip()
    elif isinstance(scope, str):
        head, _, tail = scope.partition(':')
        kind, who = head.strip().lower(), tail.strip()
    if kind == 'layer':
        return ('layer', '')
    if kind in ('plugin', 'project') and who:
        if kind == 'project':
            real = {str(p) for p in (projects or [])} - TOOL_STATS_RETRO_BUCKET_LABELS
            if real and who not in real:
                return None
        return (kind, who)
    return None


def _retro_name(tool: str, text: str, root: str = '', prop=None, scope: dict | None = None) -> dict:
    """The name one candidate carries, and who chose it: `{'name', 'namespace', 'cct', 'by'}`.

    "improve" rows state the FULL identity of the existing tool — its name, the namespace
    folder the floor walk saw (`db_.db_query` carries its own), the `cct <namespace>.<name>`
    call the owner types — by 'floor'. A "new tool" row comes named from the first moment: the
    source card's proposal that passes `_retro_valid_proposal` (by 'source'), else the base's
    own deterministic derivation over the row's evidence (by 'derived', `_retro_derive`). When
    neither speaks — no proposal held and no namespace's tools share a content word with the
    intent — the row says `name?` (by 'ask'), the honest sibling of `scope?`: a name for a
    human, never one invented from noise.
    """
    if tool:
        head, _, tail = str(tool).rpartition('.')
        name = tail or str(tool)
        # a module-address spelling keeps only the folder word: `clacoto.sync.sync_cashier`
        # was called as `cct sync.sync_cashier`.
        ns = head.rsplit('.', 1)[-1] if head else ''
        if not ns and scope:
            parts = str(scope.get('path') or '').split('.')
            if len(parts) >= 2:
                ns = parts[-2]                       # the floor walk saw the file, the file saw its folder
        return {'name': name, 'namespace': ns, 'cct': _retro_call(ns, name), 'by': 'floor'}
    ok = _retro_valid_proposal(prop, root) if isinstance(prop, dict) else None
    if ok:
        return {'name': ok['name'], 'namespace': ok['namespace'],
                'cct': _retro_call(ok['namespace'], ok['name']), 'by': 'source'}
    ok = _retro_derive(text, root)
    if ok:
        return {'name': ok['name'], 'namespace': ok['namespace'],
                'cct': _retro_call(ok['namespace'], ok['name']), 'by': 'derived'}
    return {'name': '', 'namespace': '', 'cct': '', 'by': 'ask'}


def _retro_call(ns: str, name: str) -> str:
    """The cct call of one candidate name, namespaced when the namespace is known."""
    return f'cct {ns}.{name}' if ns else f'cct {name}'


def _retro_valid_proposal(prop: dict, root: str = '') -> dict | None:
    """The source card's proposed name, validated; None — the base derives one instead.

    The canonical shape `<topic>_<matter>` (code_lint's rule, docs/project_tools.md); the
    namespace, when the card named one, agrees with the name's topic word; and the name belongs
    to no tool the floors already carry — a proposal that names an existing tool is not a name
    for a NEW one.
    """
    name = str(prop.get('name') or '').strip().lower()
    if not TOOL_STATS_RETRO_NAME_RE.match(name):
        return None
    ns = str(prop.get('namespace') or prop.get('folder') or '').strip().lower().rstrip('/')
    if ns and ns.rsplit('.', 1)[-1].rstrip('_') != name.split('_', 1)[0]:
        return None
    ns = ns or f'{name.split("_", 1)[0]}_'          # no folder named: the topic word is the folder
    if _retro_where(name, root)[0]:
        return None
    return {'name': name, 'namespace': ns}


def _retro_derive(text: str, root: str = '') -> dict | None:
    """A name the base can stand behind from the row's evidence alone; None — no evidence to speak.

    Deterministic, over the ranker's top six: a namespace qualifies only when its OWN tools
    speak the intent — a word of the hit's name (or its folder word) is a content word of the
    intent. A folder that merely ranked high on shared doc noise is not evidence of belonging:
    'circleci_' does not speak of duplicate code. The matter is one or two content words of the
    intent, preferring the spelling the existing names use ('scanner' answers with 'scan' when a
    tool says scan). No namespace speaks — the row says `name?`, inventing nothing; a derivation
    that lands on a tool the floors already carry proposed nothing new — None too.
    """
    hits = _retro_nearest_detail(text, TOOL_STATS_RETRO_DERIVE_HITS)
    if not hits:
        return None
    lex = {seg for hit in hits for seg in str(hit.get('name') or '').lower().split('_')
           if len(seg) >= 3}
    forms = _retro_intent_forms(text, lex)
    pick = None
    for hit in hits:
        segs = {s for s in str(hit.get('name') or '').lower().split('_') if len(s) >= 3}
        segs = segs | {s[:-1] for s in segs if s.endswith('s')}
        folder = Path(str(hit.get('where') or '')).parent.name.lower().rstrip('_')
        if segs & forms or (len(folder) >= 3 and folder in forms):
            pick = hit
            break
    if pick is None:
        return None
    ns = _retro_ns_of(pick)
    topic = ns.rsplit('.', 1)[-1].rstrip('_') if ns else ''
    if not topic:
        return None
    words = _retro_matter(text, lex, topic)
    if not words:
        return None                              # the topic alone is not yet a `<topic>_<matter>`
    name = '_'.join([topic] + words[:2])
    if len(name) > 40:
        name = '_'.join([topic] + words[:1])
    if not TOOL_STATS_RETRO_NAME_RE.match(name):
        return None
    if _retro_where(name, root)[0]:
        return None
    return {'name': name, 'namespace': ns}


def _retro_intent_forms(text: str, lex: set) -> set:
    """The intent's content words in every spelling a tool name might answer with.

    The raw word, its lexicon stem ('scanner'→'scan' when a tool says scan) and the plural
    stripped ('repos'→'repo'); stop and shape words speak of no subject and never join.
    """
    out: set = set()
    for word in re.findall(r'[a-z][a-z0-9]{2,}', str(text or '').lower()):
        if word in TOOL_STATS_RETRO_STOP_WORDS or word in TOOL_STATS_RETRO_GENERIC_WORDS:
            continue
        out.add(word)
        out.add(_retro_lex_form(word, lex))
        if word.endswith('s'):
            out.add(word[:-1])
    return out


def _retro_ns_of(hit: dict) -> str:
    """The namespace folder of one inventory hit: the folder the file lives in, else its first word."""
    where = str(hit.get('where') or '')
    if where:
        folder = Path(where).parent.name
        if folder and folder not in ('.', '/') and not folder.endswith('.py'):
            return folder
    head = str(hit.get('name') or '').lower().split('_')[0]
    return f'{head}_' if head else ''


def _retro_matter(text: str, lex: set, topic: str) -> list:
    """Up to two content words of the intent — the data's spelling wins the tie, filler never speaks."""
    matched: list = []
    plain: list = []
    for word in re.findall(r'[a-z][a-z0-9]{2,}', str(text or '').lower()):
        if word in TOOL_STATS_RETRO_STOP_WORDS or word in TOOL_STATS_RETRO_GENERIC_WORDS:
            continue
        form = _retro_lex_form(word, lex)
        if not form or form == topic or form in matched or form in plain:
            continue
        (matched if form in lex else plain).append(form)
    return (matched + plain)[:2]


def _retro_lex_form(word: str, lex: set) -> str:
    """The spelling of one intent word that the existing tool names use, else the word itself.

    Intents speak in running words, tool names in stems: scanner→scan, marker→mark,
    reports→report, hashing→hash, caches→cache. Empty lexicon — every word is its own form.
    """
    if not lex:
        return word
    for cand in (word, word[:-1] if word.endswith('s') else word,
                 word[:-3] if word.endswith('ner') else word,
                 word[:-1] if word.endswith('r') else word,
                 word[:-2] if word.endswith(('er', 'or', 'ns')) else word,
                 word[:-3] if word.endswith(('ing', 'ers', 'ors')) else word,
                 word[:-4] if word.endswith('tion') else word):
        if cand in lex and len(cand) >= 3:
            return cand
    return word


def _retro_chip(meta: dict) -> str:
    """The scope chip of one candidate row in words: `layer`, `plugin: x`, `project: y`, `scope?`."""
    scope = meta.get('scope') or {}
    kind, who = str(scope.get('kind') or ''), str(scope.get('name') or '')
    if kind == 'layer':
        return 'layer'
    if kind == 'plugin':
        return f'plugin: {who}'
    if kind == 'project':
        return f'project: {who}'
    return 'scope?'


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
        where = _retro_chip(meta)
        path = (meta.get('scope') or {}).get('path') or ''
        name = meta.get('proposed') or {}
        call = name.get('cct') or ''
        print(f"  {gid}. [{note}] {meta['text']}  → {where}"
              + (f' | {call} ({name["by"]})' if call
                 else ' | name?' if name.get('by') == 'ask' else '')
              + (f' @ {path}' if path else '')
              + f"  (last {meta['last']})")
    if not gaps:
        print('  none — no searches answered weakly, no extension records in the window')
    return 0


if __name__ == '__main__':
    import sys

    raise SystemExit(_main(sys.argv[1:]))
