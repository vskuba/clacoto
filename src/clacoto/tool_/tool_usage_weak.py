"""
Missing-tool candidates: weak searches counted, clustered and ranked — what to build next.

The `tool_usage` journal marks searches whose output the search itself did not trust
(`weak`: the shared verdict in `tool_find_score`, driven by the one confidence floor
`search.found_min_percent` and the coverage/lead rules). A raw list of such queries says nothing:
one intent asked ten times in ten wordings looks like ten different lines. Here the weak
queries are normalized (case, punctuation, Russian and English stop words, stemming and
the synonym table — the very folding `tool_find` searches by), near-duplicates are grouped
by token overlap (Jaccard, threshold configurable), and every cluster is counted: times,
distinct days, sessions, projects, first/last seen, example phrasings, and the best hit
the search ever offered. Repeated and recent clusters stand first (`count × sessions`
with a recency boost).

Every cluster gets a class, and the class decides the remedy:

* `no_tool` — the best score stays below `TOOL_USAGE_WEAK_TOOL` (or nothing was shown):
  there is no tool for the intent, write one;
* `described_with_other_words` — a decent hit exists but nobody ran it: the tool is
  described with words people do not use — fix its docstring / "Search:" line, not a new tool.
  The decisions report only rewords the project's own covering tool; a shared-layer or
  unrelated hit leaves the need a create (`tool_usage_decisions`).

The journal is read-only here; nothing is written. `cct usage` prints the top clusters as
a "Missing tools — candidates" table and `--weak` prints all of them; `--json` prints the
whole decisions report (`tool_usage_decisions`), not the weak-cluster contract alone
(`tool_usage_weak_contract`, documented in `docs/reference/project_usage_contract.md` §1);
`--all-projects` aggregates the whole machine journal
(the journal is one file with a `project` label per record — there is no project registry),
`--roots dir1 dir2` narrows it to events whose `cwd` lies under the given directories.

    python3 -m tool_.tool_usage --weak [--json] [--all-projects] [--jaccard 0.6]

Search: missing tools candidates; weak query clusters; repeated search ranking; new tool candidates from the usage journal.
Documentation: tool_usage
"""
import time
from collections import Counter
from pathlib import Path

from clacoto.tool_.tool_usage import TOOL_USAGE_WINDOW_MIN, tool_usage_event_project

# The JSON contract version (`tool_usage_weak_contract`): a reader must check it before
# trusting the fields; a breaking change of the shape raises the number.
TOOL_USAGE_WEAK_VERSION = 1
# Token overlap (Jaccard) from which two weak queries count as one intent: 0.6 — two of
# three concept words shared. Configurable: `--jaccard` / the `jaccard` argument.
TOOL_USAGE_WEAK_JACCARD = 0.6
# Best coverage from which a cluster counts as "a tool exists, described with other words":
# below it the search never offered anything close — a new tool is wanted. Weak events
# already stay below TOOL_FIND_WEAK (0.8); this cuts the lower part of that band.
TOOL_USAGE_WEAK_TOOL = 0.3
# Recency boost half-life in days: a cluster last seen two weeks ago weighs half as much
# as the same cluster seen today (rank = count × sessions × 2^(-age/half-life)).
TOOL_USAGE_WEAK_HALF_LIFE = 14.0
# Example phrasings kept per cluster: the most frequent wordings, not all of them.
TOOL_USAGE_WEAK_EXAMPLES = 3
# Session ids a cluster row carries (the union set the decisions merge joins with the contributed
# signals; a wider cluster is rare and its `sessions` count stays the truth).
TOOL_USAGE_WEAK_SESSION_IDS = 256
# Clusters shown by the default table; `--weak` lifts the cap.
TOOL_USAGE_WEAK_TOP = 10
# Example phrasing length in the table: the table must not spread.
TOOL_USAGE_WEAK_EXAMPLE_CHARS = 48
# Class names of the contract: the remedy is in the name.
TOOL_USAGE_WEAK_NO_TOOL = 'no_tool'
TOOL_USAGE_WEAK_REWORD = 'described_with_other_words'


def tool_usage_weak_tokens(query: str) -> frozenset:
    """The query as a set of concept tokens: the folding the search itself ranks by.

    Search: query as concept tokens, the folding the search ranks by, tokenize a weak query

    Case, punctuation, short words and the Russian/English stop words are dropped by
    `tool_find_query_groups` (it also groups a Cyrillic word with its English translation
    from `tool_find_ru_en.txt` — the first English word of the group represents it, so
    "скриншот" and "screenshot" become one token). Every token is stemmed (`_stem`) and
    folded to its synonym-group representative (`tool_find_synonyms.txt` plus the learned
    cache): "chrome", "browser" and "браузер" become one token.

    Args:
        query: the raw search query from the journal.

    Returns:
        frozenset: canonical tokens; empty — the query held only stop words or punctuation.
    """
    from clacoto.tool_.tool_find import TOOL_FIND_CYRILLIC, tool_find_query_groups

    out = set()
    for group in tool_find_query_groups(str(query or '')):
        word = next((member for member in group if not TOOL_FIND_CYRILLIC.search(member)), group[0])
        canon = _weak_canon(word)
        if canon:
            out.add(canon)
    return frozenset(out)


def tool_usage_weak_clusters(events: list, runs_at=(), jaccard: float | None = None,
                             now: float | None = None, with_queries: bool = False) -> list:
    """Group weak search events into intent clusters, counted and ranked.

    Search: group weak searches into intent clusters, counted and ranked clusters, cluster the missing tool queries

    Greedy chronological grouping: an event joins the existing cluster whose first
    query's token set overlaps it most, when the Jaccard overlap reaches `jaccard`;
    otherwise it opens a new cluster. Queries that normalize to no tokens (only stop
    words) group by their exact normalized text.

    Args:
        events: weak `find` events of the `tool_usage` journal (other kinds pass by).
        runs_at: `(t, name)` pairs of run events — by them a cluster is `followed` when
            one of its shown hits was run within `TOOL_USAGE_WINDOW_MIN` after a search.
        jaccard: token-overlap threshold; empty — `TOOL_USAGE_WEAK_JACCARD`.
        now: unix time the recency is measured against; empty — the current time.

    Returns:
        list: cluster rows sorted by rank (repeated and recent first), each:
        `{'key', 'count', 'days', 'sessions', 'projects', 'first_t', 'last_t',
        'first', 'last', 'examples', 'best': {'score', 'hit'}, 'class', 'followed', 'rank'}`.
        `days`/`sessions` are counts of distinct local dates / non-empty session ids;
        `projects` — the sorted distinct project labels (cwd basename when absent);
        `examples` — up to `TOOL_USAGE_WEAK_EXAMPLES` most frequent phrasings;
        `best` — the top hit and score of the best-covered search of the cluster;
        `class` — `TOOL_USAGE_WEAK_NO_TOOL` or `TOOL_USAGE_WEAK_REWORD`;
        `rank` — count × max(sessions, 1) × 2^(-age_days / half-life), rounded to 2.
        When `with_queries` is true, each row also carries `search_queries` — every distinct
        search text behind the cluster, newest first, each with its best hit and score.
    """
    threshold = TOOL_USAGE_WEAK_JACCARD if jaccard is None else jaccard
    now = time.time() if now is None else now
    runs_at = list(runs_at)
    groups: list[dict] = []
    weak = sorted((e for e in events if e.get('kind') == 'find' and e.get('weak')),
                  key=lambda e: e.get('t', 0))
    for event in weak:
        query = str(event.get('query') or '').strip()
        if not query:
            continue
        tokens = tool_usage_weak_tokens(query)
        raw = ' '.join(query.split()).casefold()
        picked, best_sim = None, -1.0
        for group in groups:
            if tokens and group['tokens']:
                sim = _weak_jaccard(tokens, group['tokens'])
            elif not tokens and not group['tokens']:
                sim = 1.0 if raw == group['raw'] else 0.0
            else:
                sim = 0.0
            if sim >= threshold and sim > best_sim:
                picked, best_sim = group, sim
        if picked is None:
            picked = {'tokens': tokens, 'raw': raw, 'events': []}
            groups.append(picked)
        picked['events'].append(event)
    rows = [_weak_row(group, runs_at, now, with_queries=with_queries) for group in groups]
    return sorted(rows, key=lambda r: (-r['rank'], -r['last_t'], r['key']))


def tool_usage_weak_table(clusters: list, top: int | None = TOOL_USAGE_WEAK_TOP,
                          all_projects: bool = False) -> str:
    """The "Missing tools — candidates" table for printing: counts and class per cluster.

    Search: missing tools candidates table, counts and class per cluster, render the weak search table

    Args:
        clusters: rows of `tool_usage_weak_clusters` (already ranked).
        top: how many clusters to show; empty or 0 — all (`--weak`).
        all_projects: add the distinct-projects column (the cross-project view).

    Returns:
        str: the header with the cluster count, the class legend, and one pipe-separated
        row per cluster: times, days, sessions, class, best hit with its score, last seen,
        example phrasings. No clusters — one honest line.
    """
    if not clusters:
        return 'Missing tools — candidates: none — no weak searches in the window'
    shown = clusters[:top] if top else clusters
    head = f'Missing tools — candidates: {len(clusters)} clusters'
    if top and len(shown) < len(clusters):
        head += f', top {len(shown)} (all — `--weak`)'
    lines = [head + ':',
             f'  class: no tool — best score below {TOOL_USAGE_WEAK_TOOL}, write a new tool; '
             'reword — a decent hit exists, fix its docstring/"Search:" line']
    columns = ['Times', 'Days', 'Sessions'] + (['Projects'] if all_projects else []) \
        + ['Class', 'Best hit (score)', 'Last', 'Examples']
    lines.append('  ' + ' | '.join(columns))
    for row in shown:
        label = 'no tool' if row['class'] == TOOL_USAGE_WEAK_NO_TOOL else 'reword'
        if row['followed']:
            label += ' ✓'
        best = f"{row['best']['hit'] or '—'} ({row['best']['score']:.2f})"
        examples = ' / '.join(f'"{_weak_trim(q)}"' for q in row['examples'])
        cells = [str(row['count']), str(row['days']), str(row['sessions'])] \
            + ([str(len(row['projects']))] if all_projects else []) \
            + [label, best, _weak_when(row['last_t']), examples]
        lines.append('  ' + ' | '.join(cells))
    return '\n'.join(lines)


def tool_usage_weak_contract(events: list, days: int = 0, scope: str = 'project',
                             jaccard: float | None = None, now: float | None = None) -> dict:
    """The machine output of `cct usage --json`: the versioned missing-tools contract.

    Search: machine output of usage json, versioned missing tools contract, the weak searches json contract

    This is the shape the retrospective plugin reads; it is documented in
    `docs/reference/project_usage_contract.md` §1 and changes only with a raised `version`.

    Args:
        events: journal events (all kinds; the weak finds and runs are picked here).
        days: the window the events were loaded for (0 — all time); metadata only.
        scope: `'project'` or `'all-projects'` — how the events were selected.
        jaccard: the grouping threshold used; empty — the default.
        now: unix time of the report; empty — the current time.

    Returns:
        dict: `{'version', 'generated', 'days', 'scope', 'jaccard',
        'finds': {'total', 'weak', 'zero'}, 'projects': [labels], 'clusters': [rows]}` —
        the cluster rows are exactly `tool_usage_weak_clusters` rows, JSON-safe.
    """
    threshold = TOOL_USAGE_WEAK_JACCARD if jaccard is None else jaccard
    now = time.time() if now is None else now
    finds = [e for e in events if e.get('kind') == 'find']
    weak = [e for e in finds if e.get('weak')]
    runs_at = [(e.get('t', 0), e.get('name', '')) for e in events if e.get('kind') == 'run']
    return {'version': TOOL_USAGE_WEAK_VERSION, 'generated': int(now), 'days': days,
            'scope': scope, 'jaccard': threshold,
            'finds': {'total': len(finds), 'weak': len(weak),
                      'zero': sum(1 for e in finds if not e.get('hits'))},
            'projects': sorted({_weak_project(e) for e in finds} - {''}),
            'clusters': tool_usage_weak_clusters(weak, runs_at, jaccard=threshold, now=now)}


def tool_usage_weak_under_roots(event: dict, roots: list) -> bool:
    """Whether the event's working directory lies under one of the given roots.

    Search: is the working directory under given roots, event cwd under roots check, does the event belong to these roots

    `--roots` narrows the cross-project view to the projects the caller names: the layer
    keeps no project registry, the journal itself is the machine-wide source. An old
    event without `cwd` cannot be placed and does not pass.

    Args:
        event: a journal event.
        roots: directories (project roots); `~` is expanded, paths resolved.

    Returns:
        bool: True — the event's `cwd` is one of the roots or lies inside it.
    """
    cwd = str(event.get('cwd') or '')
    if not cwd:
        return False
    way = Path(cwd).expanduser().resolve()
    for root in roots:
        base = Path(root).expanduser().resolve()
        if way == base or base in way.parents:
            return True
    return False


def tool_usage_weak_sections() -> dict:
    """What this tile contributes to the usage table: the missing-tools candidates section.

    Search: weak candidates section provider, the usage hub reads the weak table.

    The usage hub formats the summary and asks the table for the candidates block instead of
    importing this module (which stands above the search floor that reads the hub). Contributing
    here is the same contract an extension signs with `usage_signals` (`docs/rule/extension_contract.md` §4),
    one floor inward.
    """
    return {'weak': {'clusters': tool_usage_weak_clusters, 'table': tool_usage_weak_table,
                     'under_roots': tool_usage_weak_under_roots}}


# ── implementation details ──

_WEAK_CANON_CACHE: dict = {}


def _weak_canon_map() -> dict:
    """Word and stem → synonym-group representative, rebuilt only when the table files change.

    The representative is the smallest stem of the group — deterministic, independent of
    the table line order. A word outside every group keeps its own stem (absent here).
    Keyed by the (mtime, size) of both table files, so a learned row retires the map at
    once and an unchanged table is parsed once per process, not once per word.
    """
    from clacoto.tool_.tool_find import (TOOL_FIND_SYNONYMS_CACHE, TOOL_FIND_SYNONYMS_FILE,
                                         _stem, _synonym_groups)

    key = []
    for where in (TOOL_FIND_SYNONYMS_FILE, TOOL_FIND_SYNONYMS_CACHE):
        try:
            stat = Path(where).stat()
            key.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            key.append(None)
    key = tuple(key)
    cached = _WEAK_CANON_CACHE.get('key')
    if cached == key and isinstance(_WEAK_CANON_CACHE.get('map'), dict):
        return _WEAK_CANON_CACHE['map']
    table: dict = {}
    for group in _synonym_groups():
        stems = {_stem(member) for member in group}
        representative = min(stems)
        for member in group:
            table[member] = representative
            table[_stem(member)] = representative
    _WEAK_CANON_CACHE.clear()
    _WEAK_CANON_CACHE['key'] = key
    _WEAK_CANON_CACHE['map'] = table
    return table


def _weak_canon(word: str) -> str:
    """One token to its canonical form: the stem, folded to the synonym-group representative.

    The representative is the smallest stem of the group — deterministic, independent of
    the table line order. A word outside every group keeps its own stem.
    """
    from clacoto.tool_.tool_find import _stem

    table = _weak_canon_map()
    if word in table:
        return table[word]
    stem = _stem(word)
    return table.get(stem, stem)


def _weak_jaccard(left: frozenset, right: frozenset) -> float:
    """Token overlap: |intersection| / |union|; two empty sets do not meet here (raw text decides)."""
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _weak_row(group: dict, runs_at: list, now: float, with_queries: bool = False) -> dict:
    """One cluster's counted row: the fields of the contract, JSON-safe."""
    events = group['events']
    stamps = [e.get('t', 0) for e in events]
    first_t, last_t = min(stamps), max(stamps)
    sessions = {str(e.get('session')) for e in events if e.get('session')}
    projects = sorted({_weak_project(e) for e in events} - {''})
    best_event = max(events, key=lambda e: (float(e.get('best') or 0.0), e.get('t', 0)))
    score = round(float(best_event.get('best') or 0.0), 2)
    hits = list(best_event.get('hits') or [])
    hit = str(hits[0]) if hits else ''
    age_days = max(0.0, (now - last_t) / 86400)
    rank = len(events) * max(len(sessions), 1) * 2 ** (-age_days / TOOL_USAGE_WEAK_HALF_LIFE)
    row = {'key': ' '.join(sorted(group['tokens'])) or f"raw:{group['raw']}",
           'count': len(events),
           'days': len({_weak_day(t) for t in stamps}),
           'sessions': len(sessions), 'projects': projects,
           # The ids behind the count (capped): the decisions report unions them with the sessions
           # of the contributed signals, so a cluster joined by one card's record counts two
           # distinct sessions — a max of the two numbers would not.
           'session_ids': sorted(sessions)[:TOOL_USAGE_WEAK_SESSION_IDS],
           'first_t': first_t, 'last_t': last_t,
           'first': _weak_day(first_t), 'last': _weak_day(last_t),
           'examples': _weak_examples(events),
           # The step texts exactly as the agent wrote them, with the chain binding: the decisions
           # report and a CREATE carry this identity instead of re-guessing from the cluster key.
           'step_texts': [{'text': str(e.get('step') or e.get('query') or ''),
                           'chain_id': str(e.get('chain_id') or ''),
                           'step_index': int(e.get('step_index') or 0)}
                          for e in events][:TOOL_USAGE_WEAK_SESSION_IDS],
           # When and where the cluster was seen, per piece of evidence: `[[t, project, who], …]`
           # (who 0 — the journal). The decisions report folds these onto its rows so a renderer
           # (the Retro section) buckets a candidate per day×project from the SAME grouping,
           # never re-clustering the events a second way.
           'marks': [[int(e.get('t', 0)), _weak_project(e), 0] for e in events],
           'best': {'score': score, 'hit': hit},
           'class': TOOL_USAGE_WEAK_NO_TOOL if score < TOOL_USAGE_WEAK_TOOL or not hit
           else TOOL_USAGE_WEAK_REWORD,
           'followed': any(t >= e.get('t', 0) and t - e.get('t', 0) <= TOOL_USAGE_WINDOW_MIN * 60
                           and name in (e.get('hits') or [])
                           for e in events for t, name in runs_at),
           'rank': round(rank, 2)}
    if with_queries:
        row['search_queries'] = _weak_queries(events)
    return row


def _weak_queries(events: list) -> list:
    """All distinct search texts behind a cluster, newest first, each with its best hit."""
    rows = {}
    ordered = sorted(events, key=lambda event: (-float(event.get('t') or 0),
                                                ' '.join(str(event.get('query') or '').split())))
    for event in ordered:
        query = ' '.join(str(event.get('query') or '').split())
        if not query:
            continue
        score = round(float(event.get('best') or 0.0), 2)
        hits = list(event.get('hits') or [])
        hit = str(hits[0]) if hits else ''
        row = rows.get(query)
        if row is None:
            rows[query] = {'query': query, 't': int(float(event.get('t') or 0)),
                           'best': {'score': score, 'hit': hit}}
        elif score > row['best']['score']:
            row['best'] = {'score': score, 'hit': hit}
    return list(rows.values())


def _weak_examples(events: list) -> list:
    """Up to TOOL_USAGE_WEAK_EXAMPLES distinct phrasings: the most frequent first, ties — the freshest."""
    counts, last = Counter(), {}
    for event in events:
        query = str(event.get('query') or '').strip()
        counts[query] += 1
        last[query] = max(last.get(query, 0), event.get('t', 0))
    return [query for query, _ in sorted(counts.items(), key=lambda kv: (-kv[1], -last[kv[0]], kv[0]))
            [:TOOL_USAGE_WEAK_EXAMPLES]]


def _weak_project(event: dict) -> str:
    """The event's project — the hub's one attribution rule (`tool_usage_event_project`).

    A machinery label (a bench/probe record names the writer module, 'tool_find_steps') is no
    project: the rule falls to the cwd, then to none — the weak row counts projects for the
    decisions report and the cross-project scope rule, and a fake project would skew both.
    """
    return tool_usage_event_project(event)


def _weak_day(stamp) -> str:
    """The local calendar date of a unix time: `YYYY-MM-DD`; a broken time — the epoch day."""
    try:
        return time.strftime('%Y-%m-%d', time.localtime(float(stamp)))
    except (TypeError, ValueError, OSError):
        return '1970-01-01'


def _weak_when(stamp) -> str:
    """The last-seen time for the table: `dd.mm` local time."""
    try:
        return time.strftime('%d.%m', time.localtime(float(stamp)))
    except (TypeError, ValueError, OSError):
        return '—'


def _weak_trim(text: str) -> str:
    """One example phrasing in one line, no longer than the table cap."""
    text = ' '.join(str(text or '').split())
    return text if len(text) <= TOOL_USAGE_WEAK_EXAMPLE_CHARS \
        else text[:TOOL_USAGE_WEAK_EXAMPLE_CHARS].rstrip() + '…'
