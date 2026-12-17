"""
Real recipes for the stats report — the Recipes section shows the chains that really happen.

Search: collect real recipes for the stats report, chains assembled by search, executed chains,
recipe candidates, recipe KPIs and chains.

A RECIPE in Clacoto is a chain of 2+ tools. Saved recipes (`.recipe/<area>.jsonl`, written by
`tool_recipe_save`) are rare by design — a recipe is saved only when the search cannot assemble
the chain itself — so a section built only from them looks empty although chains happen every
day. This collector rebuilds Recipes around three honest sources, read-only:

1. **Chains the search assembled** — the find show journal rows (`recipes.jsonl`, historical
   name; loaded by `tool_find_journal_load`) with 2+ steps: per chain query the steps
   tool₁→tool₂→…, how often, the per-step verdict, whether a saved recipe matched. A legacy row
   that carries `command` instead of `kind` is still a chain when it has 2+ steps.
2. **Chains actually executed** — the SAME run source the Tools section counts: the usage
   journal runs (`kind == 'run'`, the usage file merged with the unified journal's `tool.run`
   and deduped by `tool_usage_load`). Sequences of 2+ different tools run in one session within
   `TOOL_STATS_RECIPE_CHAIN_GAP_MIN` minutes of each other, cut at a gap or a new find,
   consecutive repeats of one tool collapsed. The real "recipes in use", with count, projects
   and whether a chain search preceded them.
3. **Saved recipes** — the real `.recipe` stores (as before), plus **candidates**: executed
   sequences seen `TOOL_STATS_RECIPE_CANDIDATE_MIN`+ times that the search does NOT assemble
   (not a contiguous part of any assembled chain) — each with a suggested, copyable
   `cct tool_.recipe.tool_recipe_save …` command line so saving becomes one step.

The buckets are per-day×project like every section: assembled chains land on the search day,
executed chains on the chain's first-run day, the saved snapshot on the collection day, "new"
on each recipe's `added` date, recipe runs on the run event's day. The candidate count is
interval-aware client-side (an executed sequence whose interval count reaches the threshold
and that the search does not assemble); the `assembled` flag and the suggested command are
static item metadata. With nothing at all the section shows an honest empty state.
"""
import os
from collections import Counter
from datetime import datetime

from clacoto.tool_.recipe.tool_recipe_store import (TOOL_RECIPE_FOLDER, tool_recipe_split_fn,
                                                    tool_recipe_store_dir_load,
                                                    tool_recipe_store_root_of)
from clacoto.tool_.tool_usage import tool_usage_name_key

# An executed chain: consecutive runs of one session within this gap are one chain; a new find
# cuts it. Calibrated to the search-follow window (TOOL_USAGE_WINDOW_MIN) — ten minutes.
TOOL_STATS_RECIPE_CHAIN_GAP_MIN = 10
# A candidate: an executed sequence seen at least this many times that the search does not assemble.
TOOL_STATS_RECIPE_CANDIDATE_MIN = 3

# The honest empty state of the saved-recipes list: no recipes stored yet — say so, show how to save.
TOOL_STATS_RECIPES_EMPTY = [
    'No recipes saved yet.',
    'A recipe is a saved chain of 2+ tool steps with a storage reason '
    '(hidden_step / context_choice / order / split).',
    'Save one with <code>cct recipe-save</code> (tool_recipe_save) into '
    '<code>&lt;project root&gt;/.recipe/&lt;area&gt;.jsonl</code>.',
]


def tool_stats_recipes_collect(events: list, impressions: list, root: str, now: float,
                               show_queries: bool = True, journal: list | None = None,
                               catalog: list | None = None, origin=None) -> tuple[dict, dict]:
    """The Recipes section's per-day buckets and item metadata from the three honest sources.

    Search: collect recipe section buckets, assembled chains executed chains candidates, recipe chains list.

    Args:
        events: the usage journal events — the SAME deduped run source the Tools section counts
            (`kind == 'run'` builds the executed chains, `kind == 'find'` cuts them; `recipe` runs
            feed the saved-recipe run buckets).
        impressions: the find show journal rows (2+ steps — an assembled chain; their cwds also
            help discover the known project roots for the saved stores). A chain search also cuts
            an executed chain and marks it "followed".
        root: the explicit project root, if any (also scanned for saved stores).
        now: "now" in seconds — the snapshot day.
        show_queries: False reduces the chain query texts and candidate tasks to top words
            (the shareable page).
        journal: accepted for compatibility; the executed chains read `events` (the Tools source),
            not the raw journal, so they reflect every run the Tools section counts.
        catalog: the layer tool inventory; candidate step references are resolved through it and
            the chain project's own tool roots to an existing file:function (else "needs manual refs").
        origin: the run-name classifier (`_tool_stats_origin_resolver`, 'layer'|'project'|'extension');
            an extension-origin run (session-loop driver, subagent orchestration — not a task step) is
            dropped from the run sequence BEFORE chains are built. None — no filtering.

    Returns:
        tuple: `(data, items)` — `data[day][project]` the numeric buckets, `items` the static
        metadata (`areas`, `reasons`, `recipes` saved; `chains` assembled; `executed` executed
        with the `assembled` flag and the candidate `command`). Read-only; missing sources are
        empty, never a crash.
    """
    # Lazy: avoid a cycle — tool_stats imports this collector at module load.
    from clacoto.tool_.tool_stats import (_tool_stats_anon_key, _tool_stats_norm,  # noqa: PLC0415
                                          _tool_stats_project_for_cwd, _tool_stats_tool_label,
                                          _tool_stats_top_words)
    data: dict = {}
    items: dict = {'areas': {}, 'reasons': {}, 'recipes': {}, 'chains': {}, 'executed': {}}
    now_day = datetime.fromtimestamp(now).strftime('%Y-%m-%d')
    gap = TOOL_STATS_RECIPE_CHAIN_GAP_MIN * 60

    def slot(day: str, proj: str) -> dict:
        return data.setdefault(day, {}).setdefault(proj, {})

    def day_of(t: float) -> str:
        return datetime.fromtimestamp(t).strftime('%Y-%m-%d')

    def proj_of_cwd(cwd: str) -> str | None:
        """One cwd → its project label; None — a synthetic temp folder (drop the record)."""
        cwd = str(cwd or '')
        if not cwd:
            return '(unknown)'
        proj = _tool_stats_project_for_cwd(cwd, root)
        if proj is None:
            return None
        return proj or '(unknown)'

    def label_of(text: str) -> str:
        return str(text or '')[:120] if show_queries else _tool_stats_top_words(text)

    def root_of_cwd(cwd: str) -> str:
        """One cwd → its project root path (for resolving candidate step refs); '' if unknown."""
        cwd = str(cwd or '')
        if not cwd:
            return ''
        try:
            return str(tool_recipe_store_root_of(cwd))
        except Exception:  # noqa: BLE001 — an unresolvable cwd carries no project root
            return ''

    # ── Source 1: chains the search assembled (the find show journal rows with 2+ steps) ──
    assembled_seqs: list = []
    assembled_count = 0
    for rec in impressions:
        steps = rec.get('steps') or []
        if len(steps) < 2:
            continue                      # a flat search (one step) is not a chain; legacy rows
        t = float(rec.get('t') or 0)      # with `command` instead of `kind` still count by steps
        proj = proj_of_cwd(rec.get('cwd'))
        if proj is None:
            continue
        tools = [_norm_tool(_chain_step_tool(step)) for step in steps]
        verdicts = [_chain_step_verdict(step) for step in steps]
        saved = bool((rec.get('saved_recipe') or {}).get('title'))
        query = str(rec.get('query') or '')
        norm_q = _tool_stats_norm(query)
        qkey = proj + '|' + (norm_q if show_queries else _tool_stats_anon_key(norm_q))
        bucket = slot(day_of(t), proj)
        bucket['assembled'] = bucket.get('assembled', 0) + 1
        row = bucket.setdefault('chains', {}).setdefault(qkey, [0, 0.0])
        row[0] += 1
        row[1] = max(row[1], t)
        items['chains'].setdefault(qkey, {'query': label_of(query), 'tools': tools,
                                          'labels': [_tool_stats_tool_label(x) for x in tools],
                                          'verdicts': verdicts, 'saved': saved, 'project': proj})
        assembled_seqs.append(tuple(tools))
        assembled_count += 1

    # ── Source 2: chains actually executed (the SAME deduped run source the Tools section counts) ──
    exec_groups = _executed_chains(events, impressions, gap, proj_of_cwd, day_of, slot, root_of_cwd,
                                   origin)
    exec_count = sum(g['count'] for g in exec_groups.values())

    # Finalize the executed item metadata: the assembled flag (the search does not assemble it →
    # a candidate) and, for a non-assembled sequence, the suggested save command whose step refs
    # are resolved through the layer + the chain project's tool roots to an existing file:function.
    for key, group in exec_groups.items():
        tools = group['tools']
        assembled = any(_contains_subseq(chain, tuple(tools)) for chain in assembled_seqs)
        project = group['projects'].most_common(1)[0][0] if group['projects'] else '(unknown)'
        task_query = group['tasks'].most_common(1)[0][0] if group['tasks'] else ''
        task = label_of(task_query) if task_query else _synth_task(tools)
        command, needs_manual = '', False
        if not assembled:
            refs, resolved = _candidate_refs(tools, group.get('root') or '', catalog)
            if resolved:
                command = _candidate_command(refs, task, group['count'], project)
            else:
                needs_manual = True       # a step is no existing file:function — no broken command
        items['executed'][key] = {'tools': tools,
                                  'labels': [_tool_stats_tool_label(x) for x in tools],
                                  'assembled': assembled, 'command': command,
                                  'needs_manual': needs_manual, 'task': task, 'project': project}

    # ── Source 3: saved recipes (the real .recipe stores, read-only) ──
    cwds = {str(e.get('cwd')) for e in events if e.get('cwd')}
    cwds |= {str(r.get('cwd')) for r in impressions if r.get('cwd')}
    if root:
        cwds.add(root)
    roots: dict = {}
    for cwd in sorted(cwds):
        try:
            owner = str(tool_recipe_store_root_of(cwd))
        except Exception:  # noqa: BLE001 — an unresolvable cwd is scanned as-is, never a crash
            owner = cwd
        roots.setdefault(owner, cwd)

    total = steps_sum = 0
    for owner in sorted(roots):
        proj = os.path.basename(owner.rstrip(os.sep)) or '(unknown)'
        folder = os.path.join(owner, TOOL_RECIPE_FOLDER)
        for rec in tool_recipe_store_dir_load(folder, owner=owner):
            steps = rec.get('steps') or []
            nsteps = len(steps)
            area = str(rec.get('_area') or '')
            why = str(rec.get('why') or '')
            task = str(rec.get('task') or '')
            label = task if show_queries else _tool_stats_top_words(task)
            tools = []
            for step in steps:
                split = tool_recipe_split_fn(str(step.get('fn') or ''))
                tools.append(split[1] if split else str(step.get('fn') or ''))
            rid = str(rec.get('id') or '') or f'{proj}-{total}'
            key = proj + '|' + rid
            snap = slot(now_day, proj)
            snap['total'] = snap.get('total', 0) + 1
            snap['steps_sum'] = snap.get('steps_sum', 0) + nsteps
            areas = snap.setdefault('areas', {})
            areas[area] = areas.get(area, 0) + 1
            items['areas'].setdefault(area, {'short': area})
            reasons = snap.setdefault('reasons', {})
            reasons[why] = reasons.get(why, 0) + 1
            items['reasons'].setdefault(why, {'short': why})
            snap.setdefault('recipes', {})[key] = [1]
            items['recipes'][key] = {'task': label, 'area': area, 'why': why, 'tools': tools,
                                     'added': str(rec.get('added') or ''), 'project': proj}
            total += 1
            steps_sum += nsteps
            added = str(rec.get('added') or '')
            if added:
                new_slot = slot(added, proj)
                new_slot['new'] = new_slot.get('new', 0) + 1

    # Recipe runs from the usage journal (kind == 'recipe'), bucketed on the run day.
    for event in events:
        if event.get('kind') != 'recipe':
            continue
        t = float(event.get('t') or 0)
        cwd = str(event.get('cwd') or '')
        proj = os.path.basename(cwd.rstrip(os.sep)) if cwd else '(unknown)'
        run_slot = slot(day_of(t), proj)
        run_slot['run'] = run_slot.get('run', 0) + 1

    # With nothing at all, emit a zero snapshot so the section still renders its KPIs and the
    # honest empty states instead of a blank card.
    if total == 0 and assembled_count == 0 and exec_count == 0:
        snap = slot(now_day, '(unknown)')
        snap.setdefault('total', 0)
        snap.setdefault('assembled', 0)
        snap.setdefault('exec_total', 0)
    return data, items


# ── implementation details ──

def _norm_tool(name) -> str:
    """One tool key: strip the layer prefix so assembled and executed names compare equal."""
    return tool_usage_name_key(str(name or ''))


def _chain_step_tool(step: dict) -> str:
    """The tool a chain step assembled: the reranker's pick, else the first lexical find."""
    step = step if isinstance(step, dict) else {}
    return str(step.get('reranker') or step.get('lexical') or '')


def _chain_step_verdict(step: dict) -> str:
    """One chain step → 'confident' | 'weak' | 'none' | 'unknown' (the per-step mark).

    An explicit `verdict` wins; a step with no tool is a miss ('none'); otherwise the reranker
    score decides (at or above the search confident threshold — confident, below — weak), the
    `weak` flag marks weak, and a scoreless old step stays 'unknown' (a yellow ?, never a ✓).
    """
    from clacoto.tool_.tool_stats import TOOL_STATS_SEARCH_CONFIDENT_SCORE  # noqa: PLC0415
    step = step if isinstance(step, dict) else {}
    verdict = step.get('verdict')
    if verdict in ('confident', 'weak', 'none'):
        return verdict
    if not _chain_step_tool(step):
        return 'none'
    score = step.get('reranker_score')
    if isinstance(score, (int, float)):
        return 'confident' if score >= TOOL_STATS_SEARCH_CONFIDENT_SCORE else 'weak'
    if step.get('weak'):
        return 'weak'
    return 'unknown'


def _collapse(seq: list) -> list:
    """Collapse consecutive repeats of one tool: a→a→b→b→b → a→b (the normalized sequence)."""
    out: list = []
    for name in seq:
        if not out or out[-1] != name:
            out.append(name)
    return out


def _seq_key(tools: list) -> str:
    """The item key of an executed sequence: the tool keys joined (names carry no '|')."""
    return '|'.join(tools)


def _contains_subseq(haystack: tuple, needle: tuple) -> bool:
    """Whether needle appears as a contiguous part of haystack (the search assembles the chain)."""
    n, m = len(haystack), len(needle)
    if m == 0 or m > n:
        return False
    return any(haystack[i:i + m] == needle for i in range(n - m + 1))


def _executed_chains(events: list, impressions: list, gap: float, proj_of_cwd, day_of, slot,
                     root_of_cwd, origin=None) -> dict:
    """Group the Tools run source into executed chains per session; bucket them.

    The runs are the usage journal's `kind == 'run'` events — the same deduped source the Tools
    section counts (usage file merged with the unified journal's `tool.run`). An extension-origin
    run (the session-loop driver, subagent orchestration — machinery, not a task step) is dropped
    from the sequence BEFORE chaining, so `a → [extension] → b` becomes `a → b`. A chain is 2+
    different tools run within `gap` seconds of each other in one session, cut at a gap or a new
    find (a usage `find` or a find show impression), consecutive repeats collapsed. A chain search
    (an impression with 2+ steps) within the gap before the chain's first run marks it "followed"
    and supplies the candidate task. A chain whose first run sits in a synthetic temp cwd drops
    (like Tools). Returns the per-sequence groups (tools, count, followed, projects, tasks, root,
    last_t) for the metadata finalize; the per-day buckets are filled here.
    """
    timeline_by_session: dict = {}
    for event in events:
        kind = str(event.get('kind') or '')
        session = str(event.get('session') or '')
        t = float(event.get('t') or 0)
        cwd = str(event.get('cwd') or '')
        if kind == 'run':
            raw = str(event.get('name') or '')
            name = _norm_tool(raw)
            if not name:
                continue
            if origin is not None and origin(raw, name) == 'extension':
                continue                  # extension machinery is not a task step — drop before chaining
            timeline_by_session.setdefault(session, []).append((t, 'run', name, cwd, '', False))
        elif kind == 'find':
            query = str(event.get('query') or '')
            timeline_by_session.setdefault(session, []).append((t, 'find', '', cwd, query, False))
    for rec in impressions:
        steps = rec.get('steps') or []
        is_chain = len(steps) >= 2
        t = float(rec.get('t') or 0)
        session = str(rec.get('session') or '')
        cwd = str(rec.get('cwd') or '')
        query = str(rec.get('query') or '')
        timeline_by_session.setdefault(session, []).append((t, 'find', '', cwd, query, is_chain))
    groups: dict = {}
    for session, timeline in timeline_by_session.items():
        timeline.sort(key=lambda row: row[0])
        cur: list = []
        first_t = last_t = 0.0
        first_cwd = ''
        preceding = None                  # the chain search before the current sequence
        last_chain_search = None          # (t, query) of the latest chain search in the session

        def flush() -> None:
            if len(cur) >= 2:
                proj = proj_of_cwd(first_cwd)
                if proj is None:
                    return                # a synthetic temp cwd: not a project's work (like Tools)
                _record_executed(tuple(cur), first_t, last_t, proj, preceding,
                                 root_of_cwd(first_cwd), day_of, slot, groups)

        for t, kind, name, cwd, query, is_chain in timeline:
            if kind == 'find':
                flush()
                cur = []
                if is_chain:              # a chain search (find show with 2+ steps)
                    last_chain_search = (t, query)
                continue
            # a run
            if cur and t - last_t > gap:
                flush()
                cur = []
            if not cur:
                first_t = t
                first_cwd = cwd
                preceding = (last_chain_search if last_chain_search
                             and t - last_chain_search[0] <= gap else None)
            if not cur or cur[-1] != name:
                cur.append(name)
            last_t = t
        flush()
    return groups


def _record_executed(seq: tuple, first_t: float, last_t: float, proj: str, preceding,
                     root: str, day_of, slot, groups: dict) -> None:
    """Bucket one executed chain occurrence and accumulate its per-sequence group."""
    key = _seq_key(list(seq))
    followed = 1 if preceding else 0
    bucket = slot(day_of(first_t), proj)
    bucket['exec_total'] = bucket.get('exec_total', 0) + 1
    bucket['exec_followed'] = bucket.get('exec_followed', 0) + followed
    row = bucket.setdefault('executed', {}).setdefault(key, [0, 0, 0.0])
    row[0] += 1
    row[1] += followed
    row[2] = max(row[2], last_t)
    group = groups.setdefault(key, {'tools': list(seq), 'count': 0, 'followed': 0,
                                    'projects': Counter(), 'tasks': Counter(), 'root': root,
                                    'last_t': 0.0})
    group['count'] += 1
    group['followed'] += followed
    group['projects'][proj] += 1
    group['last_t'] = max(group['last_t'], last_t)
    if preceding:
        group['tasks'][preceding[1]] += 1


# The search bases + run-key→ref map per project root, cached: resolving candidate refs walks the
# project's tool roots and the layer once, not once per executed sequence.
_CANDIDATE_RESOLVER_CACHE: dict = {}


def _candidate_resolver(root_path: str, catalog: list | None) -> tuple:
    """`(roots, keymap)` for resolving candidate step refs under a project root.

    The bases are the chain project's own tool roots (`.clacoto/tools/…`), the installed
    extensions and the shared layer — the same roots `tool_find`/`tool_recipe_save` see when run
    in that project. `keymap` maps a run key `<parent folder>.<fn>` to the real `path.py:fn`
    (the record's path relative to its base). The passed layer catalog fills any key the bases
    missed. Cached per root path.
    """
    key = str(root_path or '')
    if key in _CANDIDATE_RESOLVER_CACHE:
        return _CANDIDATE_RESOLVER_CACHE[key]
    from clacoto.project.project import clacoto_tool_dirs  # noqa: PLC0415
    from clacoto.tool_.tool_catalog import tool_catalog_module_name  # noqa: PLC0415
    from clacoto.tool_.tool_find import _roots  # noqa: PLC0415
    extra = [str(d) for d in clacoto_tool_dirs(key)] if key else []
    try:
        bases, _skipped = _roots(extra=extra)
    except Exception:  # noqa: BLE001 — an unresolvable root degrades to no bases, never a crash
        bases = []
    roots = [b['base'] for b in bases]
    keymap: dict = {}

    def feed(records) -> None:
        for row in records or []:
            if row.get('kind') != 'func':
                continue
            where = str(row.get('where') or '')
            name = str(row.get('name') or '')
            if not where or not name:
                continue
            ref = where + ':' + name
            parent = os.path.basename(os.path.dirname(where))
            # `<pkg>.<fn>` — a function of a multi-function module (`tool_/tool_.py:tool_stats`)
            # or a module named after its function (`deploy_/deploy_precheck.py:deploy_precheck`).
            keymap.setdefault(parent + '.' + name, ref)
            # A nested module named after its function (`code_/map/code_map.py:code_map`): the
            # run key is the full dotted module path. Only when the function IS the module stem —
            # a multi-function CLI module (`rabbit_dlq.py`) has no function of the module's name,
            # so its module-CLI run key stays unresolved ("needs manual refs"), never a guess.
            stem = os.path.basename(where)[:-3] if where.endswith('.py') else ''
            if name == stem:
                modkey = tool_usage_name_key(tool_catalog_module_name(where))
                if modkey:
                    keymap.setdefault(modkey, ref)

    for b in bases:
        feed(b.get('records'))
    feed(catalog)
    _CANDIDATE_RESOLVER_CACHE[key] = (roots, keymap)
    return roots, keymap


def _candidate_refs(tools: list, root_path: str, catalog: list | None) -> tuple:
    """Resolve every tool key to an existing `file:function` ref: `(refs, all_resolved)`.

    A run key `<pkg>.<fn>` matches a catalog func record keyed `<parent>.<fn>`; the ref is the
    record's real path plus the function name, verified alive by `tool_recipe_live` against the
    project + layer roots. A key with no matching live record — e.g. a CLI-only module with no
    public function of that name — is NOT resolved: the caller marks the candidate "needs manual
    refs" rather than print a broken command. No guessing of a substitute function.
    """
    from clacoto.tool_.recipe.tool_recipe_live import tool_recipe_live  # noqa: PLC0415
    roots, keymap = _candidate_resolver(root_path, catalog)
    refs, steps = [], []
    for tool in tools:
        ref = keymap.get(tool)
        if not ref:
            return [], False
        refs.append(ref)
        steps.append({'text': tool, 'fn': ref})
    if not steps:
        return [], False
    if roots:
        live = tool_recipe_live({'steps': steps}, roots)
        if any(s['dead'] for s in live['steps']):
            return [], False
    return refs, True


def _humanize(fn: str) -> str:
    """A readable step label from a function name: underscores become spaces."""
    return str(fn or '').replace('_', ' ').strip()


def _synth_task(tools: list) -> str:
    """A task phrase for a candidate with no preceding search: the readable tool chain."""
    labels = [_humanize(t.rpartition('.')[2] or t) for t in tools]
    return ' then '.join(labels)


def _candidate_command(refs: list, task: str, count: int, project: str) -> str:
    """The suggested, copyable `cct tool_.recipe.tool_recipe_save …` line for a candidate.

    `refs` are the resolved `path.py:fn` step references (existing file:function in the chain's
    project + layer); the task is the preceding chain-search query (privacy-reduced) or the
    readable chain. Run it in the chain's project so the save tool's auto-roots find the same
    files. `--why order` is a starting point — the saver adjusts it to the real reason.
    """
    parts = ['cct tool_.recipe.tool_recipe_save', f"--task '{_shq(task)}'"]
    for ref in refs:
        fn = ref.rpartition(':')[2] or ref
        parts.append(f"--step '{_shq(_humanize(fn))}={_shq(ref)}'")
    why_text = f'executed {count} times in {project}; the search does not assemble this chain'
    parts += ['--why order', f"--why-text '{_shq(why_text)}'"]
    return ' '.join(parts)


def _shq(text: str) -> str:
    """Escape a single-quoted shell argument: every ' becomes '\\''."""
    return str(text or '').replace("'", "'\\''")
