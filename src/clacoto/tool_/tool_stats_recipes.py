"""
Real recipes for the stats report — the Recipes section shows the chains that really happen.

Search: collect real recipes for the stats report, chains assembled by search, executed chains,
recipe candidates, recipe KPIs and chains.
Documentation: tool_stats_sections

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
   (not a contiguous part of any assembled chain). Each carries a **stable id** (the
   `tool_recipe_candidates_id` hash of its step refs) so the report's [Save] button and
   `tool_recipe_save --candidate <id>` act in one click, a step-resolved manual command in the
   "how to save by hand" fold, and the [Not needed] mark (the dismissed store under the machine
   cache) hides it everywhere. Runs launched BY another tool (nested pipeline runs,
   `_nested_run_ids`) are not chain steps and never form a candidate of their own. Every
   executed sequence also carries the **search phrases behind it**: the latest find (of any
   kind) within the gap before each occurrence, accumulated as distinct queries most frequent
   first (`searches`, capped at `TOOL_STATS_RECIPE_SEARCHES_CAP` with `searches_more` counting
   the distinct phrases beyond the cap); an empty list means no search preceded the chain.

The buckets are per-day×project like every section: assembled chains land on the search day,
executed chains on the chain's first-run day, the saved snapshot on the collection day, "new"
on each recipe's `added` date, recipe runs on the run event's day. The candidate count is
interval-aware client-side (an executed sequence whose interval count reaches the threshold
and that the search does not assemble); the `assembled` flag and the suggested command are
static item metadata. With nothing at all the section shows an honest empty state.
"""
import os
from collections import Counter

from clacoto.tool_.recipe.tool_recipe_candidates import (tool_recipe_candidates_forgotten,
                                                          tool_recipe_candidates_id,
                                                          tool_recipe_candidates_resolve_refs,
                                                          tool_recipe_candidates_task)
from clacoto.tool_.recipe.tool_recipe_store import (tool_recipe_split_fn,
                                                    tool_recipe_store_dir_of,
                                                    tool_recipe_store_saved,
                                                    tool_recipe_store_root_of)
from clacoto.tool_.tool_stats_base import (TOOL_STATS_OTHER_BUCKET,
                                           _tool_stats_anon_key, _tool_stats_bucket_for_label,
                                           _tool_stats_cwd_bucket, _tool_stats_norm,
                                           _tool_stats_project_for_cwd, _tool_stats_tool_label,
                                           _tool_stats_top_words, tool_stats_base_day_key)
from clacoto.tool_.tool_usage import tool_usage_name_key
from clacoto_tools.config_.config_retro import config_retro_create_chain_days

# An executed chain: consecutive runs of one session within this gap are one chain; a new find
# cuts it. Calibrated to the search-follow window (TOOL_USAGE_WINDOW_MIN) — ten minutes.
TOOL_STATS_RECIPE_CHAIN_GAP_MIN = 10
# A candidate: an executed sequence seen at least this many times that the search does not assemble.
TOOL_STATS_RECIPE_CANDIDATE_MIN = 3
# The search phrases behind an executed sequence: at most this many distinct queries shown,
# most frequent first; the rest ride as a "+N more" count (`searches_more`).
TOOL_STATS_RECIPE_SEARCHES_CAP = 5
# A nested pipeline run is a child only of a parent that ran at least this long — a one-second
# `db_query` cannot be the parent of a parallel run that happened to finish in the same second.
TOOL_STATS_RECIPE_NESTED_PARENT_MIN_S = 30
# Bug 6 (owner 20.12): a saved recipe is a chain of at least this many steps that RESOLVE to tools.
# A trusted outcome record whose steps do not resolve is outcome memory — it belongs on the Search
# page, not the Recipes roster, and never counts as a saved recipe.
TOOL_STATS_RECIPE_SAVED_MIN_STEPS = 2
# A chain that ran on at least this many distinct days of the window reads like a scheduled loop
# (the alert-watch shape: ≈ once a day, every day) — its own group on the Recipes page.
TOOL_STATS_RECIPE_SCHEDULED_DAYS = 5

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
                               catalog: list | None = None, origin=None,
                               bucket_key=None, decisions_only: bool = False) -> tuple[dict, dict]:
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
        now: "now" in seconds — the bucket the snapshot rows ride on.
        show_queries: False reduces the chain query texts and candidate tasks to top words
            (the shareable page).
        journal: accepted for compatibility; the executed chains read `events` (the Tools source),
            not the raw journal, so they reflect every run the Tools section counts.
        catalog: the layer tool inventory; candidate step references are resolved through it and
            the chain project's own tool roots to an existing file:function (else "needs manual refs").
        origin: the run-name classifier (`_tool_stats_origin_resolver`, 'layer'|'project'|'extension');
            an extension-origin run (session-loop driver, subagent orchestration — not a task step) is
            dropped from the run sequence BEFORE chains are built. None — no filtering.
        bucket_key: an optional epoch→key callable overriding the day bucket (the rolling-24 h
            pass passes `tool_stats_base_hour_key`); the snapshot rows ride on `now`'s bucket.
        decisions_only: describe only the chains long and frequent enough for a `create` decision,
            and read the saved stores of their projects alone — the rest of the page is left out.

    Returns:
        tuple: `(data, items)` — `data[day][project]` the numeric buckets, `items` the static
        metadata (`areas`, `reasons`, `recipes` saved; `chains` assembled; `executed` executed
        with the `assembled` flag, the candidate `command` and the `searches` phrases behind the
        sequence). Read-only; missing sources are empty, never a crash.
    """
    # The shared text/attribution helpers and the confident threshold are imported at module
    # level from `tool_stats_base` (a leaf), so no late import back into `tool_stats` is needed.
    data: dict = {}
    items: dict = {'areas': {}, 'reasons': {}, 'recipes': {}, 'chains': {}, 'executed': {},
                   'saved': {},
                   'split': {'pre_split': 0, 'multi_action': 0}}
    _key = bucket_key or tool_stats_base_day_key
    now_bucket = _key(now)  # the snapshot rows (saved stores) ride on the current bucket
    gap = TOOL_STATS_RECIPE_CHAIN_GAP_MIN * 60

    def slot(day: str, proj: str) -> dict:
        return data.setdefault(day, {}).setdefault(proj, {})

    def day_of(t: float) -> str:
        return _key(t)

    def proj_of_cwd(cwd: str) -> str | None:
        """One cwd → its project bucket (the one rule); None — a synthetic temp folder, drop."""
        cwd = str(cwd or '')
        if not cwd:
            return TOOL_STATS_OTHER_BUCKET
        proj = _tool_stats_project_for_cwd(cwd, root)
        if proj is None:
            return None
        return proj or TOOL_STATS_OTHER_BUCKET

    def label_of(text: str) -> str:
        return str(text or '')[:120] if show_queries else _tool_stats_top_words(text)

    cwd_roots: dict = {}

    def root_of_cwd(cwd: str) -> str:
        """One cwd → its project root path (for resolving candidate step refs); '' if unknown."""
        cwd = str(cwd or '')
        if not cwd:
            return ''
        if cwd not in cwd_roots:          # git is asked once per folder, not once per occurrence
            try:
                cwd_roots[cwd] = str(tool_recipe_store_root_of(cwd))
            except Exception:  # noqa: BLE001 — an unresolvable cwd carries no project root
                cwd_roots[cwd] = ''
        return cwd_roots[cwd]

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
        searched = [step for step in steps if not (isinstance(step, dict) and step.get('agent'))]
        tools = [_norm_tool(_chain_step_tool(step)) for step in searched]
        verdicts = [_chain_step_verdict(step) for step in searched]
        saved = bool((rec.get('saved_recipe') or {}).get('title'))
        query = str(rec.get('query') or '')
        norm_q = _tool_stats_norm(query)
        qkey = proj + '|' + (norm_q if show_queries else _tool_stats_anon_key(norm_q))
        bucket = slot(day_of(t), proj)
        bucket['assembled'] = bucket.get('assembled', 0) + 1
        row = bucket.setdefault('chains', {}).setdefault(qkey, [0, 0.0])
        row[0] += 1
        row[1] = max(row[1], t)
        split_by = str(rec.get('split_by') or ('agent' if rec.get('pre_split') else
                                              'connector' if len(steps) > 1 else 'single'))
        if split_by == 'agent':
            bucket['pre_split'] = bucket.get('pre_split', 0) + 1
            items['split']['pre_split'] += 1
        elif split_by == 'connector':
            bucket['multi_action'] = bucket.get('multi_action', 0) + 1
            items['split']['multi_action'] += 1
        items['chains'].setdefault(qkey, {'query': label_of(query), 'tools': tools,
                                          'labels': [_tool_stats_tool_label(x) for x in tools],
                                          'verdicts': verdicts, 'saved': saved, 'project': proj,
                                          'split_by': split_by})
        assembled_seqs.append(tuple(tools))
        assembled_count += 1
        _chain_recipe_candidate(rec, steps, qkey, proj, t, label_of(query),
                                root_of_cwd(str(rec.get('cwd') or '')), bucket, items,
                                label=label_of)

    # ── Source 2: chains actually executed (the SAME deduped run source the Tools section counts) ──
    exec_groups, chain_follows = _executed_chains(events, impressions, gap, proj_of_cwd, day_of,
                                                  slot, root_of_cwd, origin, show_queries)
    exec_count = sum(g['count'] for g in exec_groups.values())

    # Finalize the executed item metadata: the assembled flag (the search does not assemble it →
    # a candidate), the stable candidate id (the report buttons and `tool_recipe_save --candidate`
    # act by it), the dismissed flag (the [Not needed] forget mark in the chain project's outcome
    # store), the search phrases behind the sequence (the latest find before each occurrence,
    # distinct queries most frequent first, privacy-reduced like every query text), and — for a
    # non-assembled sequence — the suggested save command whose step refs are resolved through the
    # layer + the chain project's tool roots (subcommand rules included) to an existing
    # file:function (else "needs manual refs").
    chain_days = config_retro_create_chain_days()
    if decisions_only:                    # only a chain long and frequent enough can be a decision
        exec_groups = {key: group for key, group in exec_groups.items()
                       if group.get('count', 0) >= TOOL_STATS_RECIPE_CANDIDATE_MIN
                       and len(group.get('days') or ()) >= chain_days}
    for key, group in exec_groups.items():
        tools = group['tools']
        assembled = any(_contains_subseq(chain, tuple(tools)) for chain in assembled_seqs)
        project = group['projects'].most_common(1)[0][0] if group['projects'] \
            else TOOL_STATS_OTHER_BUCKET
        task_query = group['tasks'].most_common(1)[0][0] if group['tasks'] else ''
        task = label_of(task_query) if task_query else tool_recipe_candidates_task(tools)
        searches, searches_more = _searches_meta(group['searches'], label_of)
        cid = tool_recipe_candidates_id(tools)
        command, needs_manual = '', False
        if not assembled:
            refs, resolved = tool_recipe_candidates_resolve_refs(
                tools, group.get('root') or '', catalog)
            if resolved:
                command = _candidate_command(refs, task, group['count'], project)
            else:
                # a step is no existing file:function — no broken --step line; the runnable
                # by-hand command is the one by id, the saver itself lists the dead refs
                needs_manual = True
                command = f'cct tool_.recipe.tool_recipe_save --candidate {cid}'
        items['executed'][key] = {'tools': tools,
                                  'labels': [_tool_stats_tool_label(x) for x in tools],
                                  'assembled': assembled, 'command': command,
                                  'needs_manual': needs_manual, 'task': task, 'project': project,
                                  'id': cid, 'root': str(group.get('root') or ''),
                                  'searches': searches, 'searches_more': searches_more,
                                  # model 30: the row [count, followed, ts] answers in the meta too,
                                  # and a chain that ran on 5+ distinct days of the window reads
                                  # like a scheduled loop (the alert-watch shape), not a person's
                                  # repeated work — its own group on the page (lead decision 1).
                                  'followed': group.get('followed', 0),
                                  'scheduled': len(group.get('days') or ()) >= TOOL_STATS_RECIPE_SCHEDULED_DAYS,
                                  'days': len(group.get('days') or ()),
                                   'count': group.get('count', 0),
                                   'sessions': len(group.get('sessions') or ()),
                                   'first_t': group.get('first_t', 0.0),
                                   'last_t': group.get('last_t', 0.0),
                                   'projects': sorted(group.get('projects') or ()),
                                  'dismissed': tool_recipe_candidates_forgotten(
                                      group.get('root') or '', task, cid)}
    for ckey, n in chain_follows.items():
        cmeta = items['chains'].get(ckey)
        if cmeta:
            cmeta['run_after'] = cmeta.get('run_after', 0) + n

    # ── Source 3: saved recipes (the project outcome stores + migrate-read of .recipe, read-only) ──
    if decisions_only:                    # the stores of the chains' own projects, not of every folder
        cwds = {str(group.get('root')) for group in exec_groups.values() if group.get('root')}
    else:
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
    saved_chains: dict = {}         # the saved chain, by its step refs and by its candidate id
    for owner in sorted(roots):
        # The store's owner folder IS a project root (the resolver climbed to it): the one rule says
        # which bucket it is, asked with that root in hand — a store under a tmp tree is the report's
        # own subject, not a synthetic folder to drop.
        proj = _tool_stats_cwd_bucket(owner, owner) or _tool_stats_bucket_for_label(
            os.path.basename(owner.rstrip(os.sep)), root)
        folder = str(tool_recipe_store_dir_of(owner))
        for rec in tool_recipe_store_saved(owner):
            steps = rec.get('steps') or []
            nsteps = len(steps)
            area = str(rec.get('_area') or '')
            why = str(rec.get('why') or '')
            task = str(rec.get('task') or '')
            label = task if show_queries else _tool_stats_top_words(task)
            tools = []
            resolved = 0
            for step in steps:
                split = tool_recipe_split_fn(str(step.get('fn') or ''))
                tools.append(split[1] if split else str(step.get('fn') or ''))
                if split:
                    resolved += 1
            if resolved < TOOL_STATS_RECIPE_SAVED_MIN_STEPS:
                # Bug 6 (owner 20.12): fewer than 2 steps resolve to a tool — this trusted record
                # is outcome memory (it lives on the Search page), not a saved recipe. It does not
                # enter the saved count, the areas, the reasons or the roster.
                continue
            rid = str(rec.get('id') or '') or f'{proj}-{total}'
            key = proj + '|' + rid
            snap = slot(now_bucket, proj)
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
                                     'added': str(rec.get('added') or ''), 'project': proj,
                                     'path': str(rec.get('_path')
                                                 or os.path.join(folder, f'{area}.jsonl'))}
            for mark in (tuple(str(step.get('fn') or '') for step in steps), rid):
                saved_chains[mark] = key
            total += 1
            steps_sum += nsteps
            added = str(rec.get('added') or '')
            if added:
                new_slot = slot(added, proj)
                new_slot['new'] = new_slot.get('new', 0) + 1

    # A saved chain is no candidate any more: its executed row names the recipe it became.
    for meta in items['executed'].values() if saved_chains else ():
        refs, _resolved = tool_recipe_candidates_resolve_refs(meta['tools'], meta['root'], catalog)
        recipe = saved_chains.get(f"cand-{meta['id']}") or saved_chains.get(tuple(refs))
        if recipe:
            meta['saved'] = recipe

    # Runs by day, and whether the chain is a `create` decision of its own: a recipe candidate
    # that needs manual refs (so no recipe can be saved for it) and ran on enough different
    # days over all time — the one place that rule lives; the decisions engine and the Recipes
    # page both read this flag instead of counting the chain a second time.
    for key, meta in items['executed'].items():
        by_day: dict = {}
        for day, by_project in data.items():
            for proj_slot in (by_project or {}).values():
                row = ((proj_slot or {}).get('executed') or {}).get(key)
                if row:
                    by_day[day] = by_day.get(day, 0) + int(row[0] or 0)
        meta['by_day'] = {day: by_day[day] for day in sorted(by_day)}
        meta['chain_decision'] = bool(
            meta.get('needs_manual') and not meta.get('assembled') and not meta.get('dismissed')
            and not meta.get('saved')
            and int(meta.get('count') or 0) >= TOOL_STATS_RECIPE_CANDIDATE_MIN
            and int(meta.get('days') or 0) >= chain_days)

    # The save day itself: `recipe.saved` events from the unified journal, bucketed on the
    # event's day — a saved recipe now has a day fact beside the store snapshot.
    for event in journal or []:
        if event.get('kind') != 'recipe.saved':
            continue
        t = float(event.get('t') or 0)
        proj = proj_of_cwd(str(event.get('cwd') or ''))
        if proj is None:
            continue
        slot(day_of(t), proj)['saved'] = slot(day_of(t), proj).get('saved', 0) + 1
        payload = event.get('payload') or {}
        intent = str(payload.get('intent') or '')
        if intent:
            items['saved'][intent] = {'task': label_of(payload.get('task')),
                                      'why': label_of(payload.get('why')),
                                      'steps': int(payload.get('steps') or 0),
                                      'project': proj}

    # Recipe runs from the usage journal (kind == 'recipe'), bucketed on the run day.
    for event in events:
        if event.get('kind') != 'recipe':
            continue
        t = float(event.get('t') or 0)
        cwd = str(event.get('cwd') or '')
        proj = (_tool_stats_cwd_bucket(cwd, root) if cwd else TOOL_STATS_OTHER_BUCKET) \
            or TOOL_STATS_OTHER_BUCKET
        run_slot = slot(day_of(t), proj)
        run_slot['run'] = run_slot.get('run', 0) + 1

    # With nothing at all, emit a zero snapshot so the section still renders its KPIs and the
    # honest empty states instead of a blank card.
    if total == 0 and assembled_count == 0 and exec_count == 0:
        snap = slot(now_bucket, TOOL_STATS_OTHER_BUCKET)
        snap.setdefault('total', 0)
        snap.setdefault('assembled', 0)
        snap.setdefault('exec_total', 0)
    return data, items


def tool_stats_recipes_chain_rows(events: list, now: float, root: str = '',
                                  catalog: list | None = None) -> list[dict]:
    """The executed chains that are `create` decisions of their own, with their facts.

    Search: chain rows for decisions, repeated chains needing a new tool, chain_decision rows.

    The ONE chain computation (`tool_stats_recipes_collect`) decides which executed chains
    qualify — a recipe candidate that needs manual refs, not saved and not dismissed, run
    at least `TOOL_STATS_RECIPE_CANDIDATE_MIN` times on `loop.create_chain_days` different
    days over all time. Each row is the collect meta plus its executed-sequence `key`;
    callers filter on it, never recount the chain from the journal.
    """
    from clacoto.tool_.tool_stats import tool_stats_owned_runs  # noqa: PLC0415 — tool_stats imports us
    events, origin = tool_stats_owned_runs(events, catalog)
    _data, items = tool_stats_recipes_collect(events, [], root, now, catalog=catalog,
                                              origin=origin, decisions_only=True)
    rows = []
    for key, meta in (items.get('executed') or {}).items():
        if isinstance(meta, dict) and meta.get('chain_decision'):
            row = dict(meta)
            row['key'] = key
            rows.append(row)
    return rows


# ── implementation details ──

def _chain_recipe_candidate(record: dict, steps: list, qkey: str, project: str, stamp: float,
                            task: str, root: str, bucket: dict, items: dict, label=None) -> None:
    """Offer a pre-split chain as a recipe candidate when every searched step is solved.

    The chain binding only: the existing candidate/save path stores the recipe. The steps keep
    their places — an agent-work step stays next to the searched ones and is not a tool step; a
    searched step must have both its chosen tool name and its file (`where`) to resolve to
    `path.py:name`. A chain with a missing searched step is not offered.
    """
    if str(record.get('split_by') or '') != 'agent':
        return
    if len(steps) < 2:
        return
    label = label or (lambda text: text)
    steps_meta, tools = [], []
    for step in steps:
        step = step if isinstance(step, dict) else {}
        text = str(step.get('text') or '').strip()
        if step.get('agent'):
            steps_meta.append({'text': label(text), 'agent': True})
            continue
        where = str(step.get('where') or '').strip()
        name = str(step.get('lexical') or '').strip()
        if not where or not name or not text:
            return
        steps_meta.append({'text': label(text), 'fn': f'{where}:{name}'})
        tools.append(_norm_tool(name))
    if not tools:
        return
    cid = tool_recipe_candidates_id(tools)
    key = 'chain:' + qkey
    meta = items['executed'].setdefault(key, {
        'tools': tools, 'labels': [_tool_stats_tool_label(x) for x in tools],
        'assembled': False, 'command': f'cct tool_.recipe.tool_recipe_save --candidate {cid}',
        'needs_manual': False, 'task': task, 'project': project, 'id': cid, 'root': root,
        'searches': [], 'searches_more': 0, 'followed': 0, 'scheduled': False, 'days': 1,
        'dismissed': False, 'steps': steps_meta})
    bucket.setdefault('executed', {}).setdefault(key, [0, 0, 0.0])
    row = bucket['executed'][key]
    row[0] += 1
    row[2] = max(float(row[2] or 0.0), stamp)


def _norm_tool(name) -> str:
    """One tool key: strip the layer prefix so assembled and executed names compare equal."""
    return tool_usage_name_key(str(name or ''))


def _chain_step_tool(step: dict) -> str:
    """The tool a chain step assembled: the first lexical find."""
    step = step if isinstance(step, dict) else {}
    return str(step.get('lexical') or '')


def _chain_step_verdict(step: dict) -> str:
    """One chain step → 'confident' | 'weak' | 'none' | 'unknown' (the per-step mark).

    An explicit `verdict` wins; a step with no tool is a miss ('none'); an old step with the
    `weak` flag is weak, and a scoreless old step without the flag stays 'unknown' (a yellow ?,
    never a ✓) — the verdict comes from the one `search.found_min_percent`, no second floor.
    """
    step = step if isinstance(step, dict) else {}
    verdict = step.get('verdict')
    if verdict in ('confident', 'weak', 'none'):
        return verdict
    if not _chain_step_tool(step):
        return 'none'
    if step.get('weak'):
        return 'weak'
    return 'unknown'


def _nested_run_ids(events: list) -> set:
    """The run events launched BY another tool — a nested pipeline run, not a chain step.

    Search: nested pipeline runs drop, tool launched by another tool, deploy_integrate runs
    deploy_precheck inside, child run inside parent window

    The usage record carries no ppid/parent marker (checked on the real journals — no argv, no
    parent field), so the only honest signal is time: a run whose completion lands inside
    ANOTHER run's own [t − sec, t] window in the SAME session is the other tool's child — a
    `deploy_integrate` that runs `deploy_precheck`/`deploy_smoke` inside itself, a `code_map`
    that renders trees through `code_map_render_tree`. Two guards keep parallel runs out of the
    list: a parent must have a measured duration of `TOOL_STATS_RECIPE_NESTED_PARENT_MIN_S`+
    (a one-second burst cannot parent a run that finished in the same second), and a same-named
    pair never nests (a tool run twice in one session is not its own child). A measured child
    must also fit the parent's span (start no earlier than the parent's); a durationless child
    (no `sec`) drops only on a strictly earlier finish. A step the person ran after the parent
    finished completes outside the window and stays.

    Returns:
        set: the `id()`s of the run event dicts to drop; identity-safe, equal rows are distinct.
    """
    by_session: dict = {}
    for event in events:
        if event.get('kind') != 'run':
            continue
        session = str(event.get('session') or '')
        if not session:
            continue                      # an unattributed run proves no session nesting either way
        try:
            by_session.setdefault(session, []).append(
                (float(event.get('t') or 0), float(event.get('sec') or 0),
                 _norm_tool(str(event.get('name') or '')), event))
        except (TypeError, ValueError):
            continue
    nested: set = set()
    for rows in by_session.values():
        parents = [(t, s, n, e) for t, s, n, e in rows if s >= TOOL_STATS_RECIPE_NESTED_PARENT_MIN_S]
        for t, sec, name, event in rows:
            for tp, sp, pname, parent in parents:
                if parent is event or pname == name or not (tp - sp <= t <= tp):
                    continue              # a burst of the same tool run twice is not its own child
                if sec > 0:               # measured child: it must fit the parent's span
                    if t - sec >= tp - sp and (t < tp or sec < sp):
                        nested.add(id(event))
                        break
                elif t < tp:              # duration unknown: only a strictly earlier end says inside
                    nested.add(id(event))
                    break
    return nested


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
                     root_of_cwd, origin=None, show_queries: bool = True) -> tuple[dict, Counter]:
    """Group the Tools run source into executed chains per session; bucket them.

    The runs are the usage journal's `kind == 'run'` events — the same deduped source the Tools
    section counts (usage file merged with the unified journal's `tool.run`). A nested pipeline
    run (launched BY another tool, `_nested_run_ids`) and an extension-origin
    run (the session-loop driver, subagent orchestration — machinery, not a task step) are dropped
    from the sequence BEFORE chaining, so `a → [extension] → b` becomes `a → b`. A chain is 2+
    different tools run within `gap` seconds of each other in one session, cut at a gap or a new
    find (a usage `find` or a find show impression), consecutive repeats collapsed. A chain search
    (an impression with 2+ steps) within the gap before the chain's first run marks it "followed"
    and supplies the candidate task. The latest find of ANY kind within the gap before the first
    run is the occurrence's originating search: its query feeds the group's `searches` phrases
    (one query per occurrence — a search dual-written as a usage find and a show impression is
    two adjacent timeline rows, and only the latest counts). A chain whose first run sits in a
    synthetic temp cwd drops (like Tools). Returns the per-sequence groups (tools, count,
    followed, projects, tasks, searches, root, last_t) for the metadata finalize; the per-day
    buckets are filled here.
    """
    nested = _nested_run_ids(events)
    timeline_by_session: dict = {}
    for event in events:
        kind = str(event.get('kind') or '')
        session = str(event.get('session') or '')
        t = float(event.get('t') or 0)
        cwd = str(event.get('cwd') or '')
        if kind == 'run':
            if id(event) in nested:
                continue                  # launched BY another tool: not a step of a person's chain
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
    # model 30: how often each ASSEMBLED chain (keyed by its show qkey) was actually run next — the
    # per-chain "run as assembled" the Recipes page reads (bug 11: function names join module keys).
    follows: Counter = Counter()
    for session, timeline in timeline_by_session.items():
        timeline.sort(key=lambda row: row[0])
        cur: list = []
        first_t = last_t = 0.0
        first_cwd = ''
        preceding = None                  # the chain search before the current sequence
        originating = None                # the latest find of any kind before the current sequence
        last_chain_search = None          # (t, query) of the latest chain search in the session
        last_find = None                  # (t, query) of the latest find of any kind in the session

        def flush() -> None:
            if len(cur) >= 2:
                proj = proj_of_cwd(first_cwd)
                if proj is None:
                    return                # a synthetic temp cwd: not a project's work (like Tools)
                _record_executed(tuple(cur), first_t, last_t, proj, preceding, originating,
                                 root_of_cwd(first_cwd), day_of, slot, groups, session)
                if preceding and preceding[1]:
                    norm_q = _tool_stats_norm(preceding[1])
                    if norm_q:
                        p2 = proj_of_cwd(preceding[2]) if preceding[2] else proj
                        if p2 is not None:
                            ckey = (p2 or TOOL_STATS_OTHER_BUCKET) + '|' + (
                                norm_q if show_queries else _tool_stats_anon_key(norm_q))
                            follows[ckey] += 1

        for t, kind, name, cwd, query, is_chain in timeline:
            if kind == 'find':
                flush()
                cur = []
                last_find = (t, query)
                if is_chain:              # a chain search (find show with 2+ steps)
                    last_chain_search = (t, query, cwd)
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
                originating = (last_find if last_find and t - last_find[0] <= gap else None)
            if not cur or cur[-1] != name:
                cur.append(name)
            last_t = t
        flush()
    return groups, follows


def _record_executed(seq: tuple, first_t: float, last_t: float, proj: str, preceding,
                     originating, root: str, day_of, slot, groups: dict, session: str = '') -> None:
    """Bucket one executed chain occurrence and accumulate its per-sequence group.

    `preceding` — the chain search before the occurrence (the followed mark and the task phrase);
    `originating` — the latest find of any kind before it (the search-phrase list). Both are
    `(t, query)` or None; an empty query carries no phrase and feeds neither list.
    """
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
                                    'projects': Counter(), 'tasks': Counter(),
                                    'searches': Counter(), 'root': root, 'last_t': 0.0,
                                    'first_t': first_t, 'days': set(), 'sessions': set()})
    if session:
        group['sessions'].add(str(session))
    group['count'] += 1
    group['followed'] += followed
    group['projects'][proj] += 1
    group['days'].add(day_of(first_t))
    group['last_t'] = max(group['last_t'], last_t)
    if preceding:
        group['tasks'][preceding[1]] += 1
    if originating and originating[1]:
        group['searches'][originating[1]] += 1


def _searches_meta(queries: Counter, label_of) -> tuple[list, int]:
    """The search phrases behind an executed sequence: distinct queries, most frequent first.

    Each phrase carries its own occurrence count; the privacy reduction (`label_of`) applies per
    phrase, and phrases that reduce to the same label merge their counts (the shareable page never
    shows two identical rows). Ties break by the label text so the order is stable across runs.
    At most `TOOL_STATS_RECIPE_SEARCHES_CAP` phrases are shown; the number of distinct phrases
    beyond the cap rides separately so the page can say "+N more".

    Returns:
        tuple: `([{'query': label, 'count': n}, …], more)` — `more` is 0 when nothing is hidden.
    """
    reduced: Counter = Counter()
    for query, count in queries.items():
        label = label_of(query)
        if label:
            reduced[label] += count
    ordered = sorted(reduced.items(), key=lambda kv: (-kv[1], kv[0]))
    shown = [{'query': label, 'count': count}
             for label, count in ordered[:TOOL_STATS_RECIPE_SEARCHES_CAP]]
    return shown, len(ordered) - len(shown)


def _humanize(fn: str) -> str:
    """A readable step label from a function name: underscores become spaces."""
    return str(fn or '').replace('_', ' ').strip()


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
