"""Shared row preparation for the report sections: buckets from events and the journal.

Search: stats section row buckets, usage event buckets, unified journal buckets,
Documentation: stats_section
hook effectiveness, hook timings, deploy integrate runs.
"""
import bisect

from clacoto.tool_.tool_find_outcome import TOOL_FIND_OUTCOME_KINDS
from clacoto.tool_.tool_stats_base import (TOOL_STATS_OTHER_BUCKET,
                                           _tool_stats_anon_key, _tool_stats_event_project,
                                           _tool_stats_norm, _tool_stats_repo_name,
                                           _tool_stats_slot, _tool_stats_tool_label,
                                           _tool_stats_top_words, tool_stats_base_day_key)
from clacoto.tool_.tool_usage import (TOOL_USAGE_WINDOW_MIN, tool_usage_journal_event_actor,
                                      tool_usage_is_crash, tool_usage_name_key)

# The search-log row: [count, <one count per outcome kind>, last_t]. The outcome counts sit between
# the count and the timestamp so the client's mergeLog sums them and keeps the newest timestamp.
TOOL_STATS_SEARCHLOG_ROW_LEN = 1 + len(TOOL_FIND_OUTCOME_KINDS) + 1

# The effectiveness window: a deny converted by a search (and then a pass) within these minutes.
TOOL_STATS_HOOK_WINDOW_MIN = 10

# A deploy run of the LEGACY journal rows: consecutive `deploy.integrate` step events of one
# repo within this gap are one run. Steps written since 20.12 carry the writer's own `run` id
# and group by it (data bug 9 of the guard-rail review: back-to-back integrations of one repo,
# minutes apart, merged into a single run and the run counts read low against the lands).
TOOL_STATS_DEPLOY_RUN_GAP = 600


def tool_stats_section_rows(run) -> None:
    """Fill the shared per-day/hour buckets before the section list walks.

    Search: prepare stats section rows, shared event and journal bucket prep.

    The buckets feed overview, tools, search, hooks and deploy; they run once per pass, before
    every section collect, never per section.
    """
    _tool_stats_buckets(
        run.events, run.recipes, run.misses, run.data, run.items, run.modules,
        run.recipes_path, run.show_queries, root=run.root, origin=run.origin,
        aliases=run.aliases, outcome_map=run.outcome_map, bucket_key=run.bucket_key,
        journal_flag_keys=run.journal_flag_keys, exit_crash_codes=run.exit_crash_codes)
    _tool_stats_journal_buckets(
        run.journal, run.data, run.items, run.recipes_path, root=run.root,
        aliases=run.aliases, recipe_show_keys=run.recipe_show_keys,
        bucket_key=run.bucket_key)


def _tool_stats_search_confidence(event: dict) -> tuple:
    """One find event → `(verdict, confidence)`; the ONE confidence rule the log and shows share.

    Search: search log verdict, confident weak none mark, classify a find hit confidence.

    A zero-hit search is a miss (`none`) with no numeric score. When the event carries an
    explicit `verdict` (`confident`/`weak`/`none`) it wins — the search wrote it through the one
    confidence floor (`search.found_min_percent`). A numeric `confidence` percent fills the
    label when no explicit verdict arrived (the same floor clamp the hook uses), and rides beside
    the label as the item's `confidence` field. An old event with neither a verdict nor a
    numeric score is `weak` when the old `weak` flag says so, otherwise `unknown` (a yellow ?,
    never a confident check). There is no second score floor here.
    """
    confidence = None
    raw = event.get('confidence')
    if raw is not None:
        try:
            confidence = max(0.0, min(100.0, float(raw)))
        except (TypeError, ValueError):
            confidence = None
    verdict = event.get('verdict')
    if verdict in ('confident', 'weak', 'none'):
        return verdict, confidence
    # A find.show step names its offered hit by `lexical` rather than the find event's `hits`
    # list; both mean a result was offered. A find with no hits (and no lexical) is a miss.
    if not ((event.get('hits') or []) or event.get('lexical')):
        return 'none', confidence
    if confidence is not None:
        try:
            from clacoto.tool_.tool_find_score import tool_find_score_floor_verdict  # noqa: PLC0415
            return tool_find_score_floor_verdict(confidence), confidence
        except Exception:                # noqa: BLE001 — an unreadable floor leaves it unknown
            return 'unknown', confidence
    if event.get('weak'):
        return 'weak', None
    return 'unknown', None

def _tool_stats_is_hook(key: str) -> bool:
    """Data bug 5: a core hook is hook machinery, not a tool.

    Search: hook not a tool, core hooks separated, hook machinery module shape.

    The kind comes from the record (`CLACOTO_HOOK_CHECKS`), not from the name: a run address
    whose module stem is a hook record — `claude_hook.claude_hook_deploy` after the rename —
    is hook machinery. The old shape still counts: an address through a `gate` package
    (`claude_toy.gate.…`, `claude_hook.gate.claude_hook_gate_…` from last month's journals)
    is a hook too, so the runs written before the rename keep their group. They ride the
    Tools page as the separate 'Core hooks' group, out of the tool counts and rates.
    """
    parts = str(key or '').split('.')
    if len(parts) < 2:
        return False
    if _tool_stats_hook_record(parts[-1]):
        return True
    return 'gate' in parts[:-1] or parts[-1].startswith('claude_hook_gate_')


def _tool_stats_hook_record(stem: str) -> bool:
    """Whether a module stem is a hook in `CLACOTO_HOOK_CHECKS` — `kind` or a `kind_by_event`."""
    try:
        from clacoto.clacoto.clacoto_hook import CLACOTO_HOOK_CHECKS  # noqa: PLC0415
    except Exception:                # noqa: BLE001 — no registry, the name shape decides alone
        return False
    for row in CLACOTO_HOOK_CHECKS.values():
        module = str(row.get('module') or '')
        if module.rsplit('.', 1)[-1] != stem:
            continue
        kinds = [k for k in [row.get('kind'), *row.get('kind_by_event', {}).values()] if k]
        return 'gate' in kinds
    return False

def _tool_stats_flags_of(source) -> tuple:
    """One show record's memory/cache flags, validated: `(cache, memory)`, '' for absent or junk.

    Search memory M3/M4: the record-level fields carry what the chain's steps aggregated. Only a
    record that carries a valid value enters that metric's denominator — the honest line starts
    where the field starts. This is the one owner of the validation, shared by the recipes pass
    and the journal pass of the merged show stream.

    Args:
        source: the record dict (the legacy record or a journal `find.show` payload).

    Returns:
        tuple: `(cache, memory)` — each the valid flag value or ''.
    """
    cache = str(source.get('cache') or '')
    memory = str(source.get('memory') or '')
    return (cache if cache in ('hit', 'miss') else '',
            memory if memory in ('trusted', 'similar', 'draft', 'none') else '')

def _tool_stats_bucket_flags(bucket: dict, cache: str, memory: str) -> None:
    """Add one show's validated flags (`_tool_stats_flags_of`) to its day×project bucket.

    The four numbers behind the Search memory tiles: cache_total/cache_hits and
    memory_total/memory_trusted/memory_similar.
    """
    if cache:
        bucket['cache_total'] = bucket.get('cache_total', 0) + 1
        bucket['cache_hits'] = bucket.get('cache_hits', 0) + (1 if cache == 'hit' else 0)
    if memory:
        bucket['memory_total'] = bucket.get('memory_total', 0) + 1
        bucket['memory_trusted'] = bucket.get('memory_trusted', 0) + (1 if memory == 'trusted' else 0)
        # Search memory M4: a wording variant that reached a trusted record counts apart —
        # the exact and the similar rates answer different questions and must not mix.
        bucket['memory_similar'] = bucket.get('memory_similar', 0) + (1 if memory == 'similar' else 0)
        # Model 30 (the Search redesign tile): the ONE numerator "did memory answer at all" —
        # exact and similar together; the split stays for the pipeline rows above it.
        bucket['memory_answered'] = (bucket.get('memory_answered', 0)
                                     + (1 if memory in ('trusted', 'similar') else 0))

def _tool_stats_actor_key(proj: str, norm_key: str, actor: str) -> str:
    """The bucket key of a query/step row, apart by actor: `proj|norm` for the agent, `proj|subagent|norm` for a card.

    Search: actor split bucket key, subagent key, searchlog misses ranking key.

    The first segment stays the project and the last stays the normalized query, so readers
    parsing `project|query` by the ends keep working; only the agent's key is unchanged.
    The item meta carries `by` with the same actor.
    """
    if actor == 'subagent':
        return proj + '|subagent|' + norm_key
    return proj + '|' + norm_key


def _tool_stats_buckets(events: list, recipes: list, miss_rows: list, data: dict, items: dict,
                        modules: set, recipes_path: str, show_queries: bool = False,
                        root: str = '', origin=None, aliases: dict | None = None,
                        outcome_map: dict | None = None, journal_flag_keys: set | None = None,
                        bucket_key=None, exit_crash_codes: dict | None = None) -> None:
    """Fill the per-day×project buckets and the static item metadata of every section in one pass.

    All metrics are additive per day (sums, counts, session-id lists, per-item tuples, per-tool
    duration lists) so the HTML can aggregate any interval client-side. `followed` is decided here
    at collect time (a run of an offered hit in the SAME session within TOOL_USAGE_WINDOW_MIN
    after the search — a card's run never follows the search of the session that made the card)
    and bucketed by the search day. Searchlog, misses and ranking rows are kept apart by actor
    (agent vs subagent), and the per-day metrics carry the subagent share beside the total
    (`finds_subagent`, `outcome_*_subagent`, `runs_subagent`); the plain metric counts both.
    With `show_queries` False, query/step/recipe texts are reduced to top words (length >= 4)
    and their group keys anonymized, so the embedded page carries no full query text.

    Projects are attributed by the resolved cwd (the git main repo, `_tool_stats_project_for_cwd`);
    a synthetic temp cwd drops the record. `origin` classifies a run as layer/project/extension;
    only measured run durations (sec > 0) enter the per-tool duration lists — an unmeasured run
    stored as 0 must not drag the medians to zero.

    `journal_flag_keys` are the `(t, session, query)` keys of the flag-carrying `find.show` events
    the journal pass still sees (the unified journal rotates; the legacy show file does not). The
    memory/cache flags ride the merged show stream (model 18): this pass buckets a record's flags
    only when its key is NOT among them — every live show enters the memory/cache denominators
    exactly once, whatever half of the stream its trail survived in.

    `bucket_key` — an optional epoch→key callable overriding the day bucket; the rolling-24 h
    pass of `tool_stats_model` runs this SAME function over the recent rows with
    `tool_stats_base_hour_key`, so hourly buckets are the same shape as day buckets, never a copy.
    """
    classify = origin if origin is not None else (lambda raw, key: 'layer')
    journal_flag_keys = journal_flag_keys or set()
    _key = bucket_key or tool_stats_base_day_key
    # Model 30 (the Search redesign §5): the intent id of a query — the SAME id the outcome memory
    # keys its records by — rides into the searchlog/misses item meta so the renderer merges the
    # wordings of one need into one row without knowing the memory's normalizer of its own.
    def _intent_of(query: str) -> str:
        try:
            from clacoto.tool_.outcome.outcome import outcome_intent_id  # noqa: PLC0415 — lazy: outcome imports the catalog
            return str(outcome_intent_id(query or '') or '')
        except Exception:  # noqa: BLE001 — provenance is context; a row without an intent still renders
            return ''
    # recipe impressions first: the per-recipe run attribution below reads their item metadata
    # Search-card impressions (the find show journal — search cards shown to the agent; the file name
    # is historical). These belong to the Search section as "Search cards shown", NOT to Recipes:
    # a recipe in Clacoto is a saved chain of 2+ steps, read from the project outcome stores by the
    # collector (with the migrate-read of the old .recipe stores).
    for rec in recipes:
        t = float(rec.get('t') or 0)
        day = _key(t)
        cwd = str(rec.get('cwd') or '')
        proj = _tool_stats_event_project(rec, recipes_path, root, aliases)
        if proj is None:
            continue                     # a synthetic temp folder: not a project's work
        ov = _tool_stats_slot(data['overview'], day, proj)
        ov['recipes_shown'] = ov.get('recipes_shown', 0) + 1
        sb = _tool_stats_slot(data['search'], day, proj)
        sb['shown'] = sb.get('shown', 0) + 1
        # Search memory flags from the merged show stream (recon fix 2, model 18): a show whose
        # flagged trail still stands in the unified journal is bucketed by the journal pass —
        # this half takes the shows the rotation already dropped (or delivered truncated): the
        # never-rotated legacy file is why the memory/cache denominators no longer stop at the
        # rotation horizon. The record-level fields are the chain's aggregate; a record without
        # steps carries no measured flags here — the same check the journal pass applies.
        if rec.get('steps') and (t, str(rec.get('session') or ''),
                                 str(rec.get('query') or '')) not in journal_flag_keys:
            _tool_stats_bucket_flags(sb, *_tool_stats_flags_of(rec))
    runs_at = sorted((float(e.get('t') or 0), tool_usage_name_key(str(e.get('name') or '')))
                     for e in events if e.get('kind') == 'run')
    run_times = [t for t, _n in runs_at]
    # A search is matched only with runs of its own session; a session-less search has no
    # session to match, so it keeps the any-run window of the old behaviour.
    runs_by_session: dict = {}
    for event in events:
        if event.get('kind') == 'run' and event.get('session'):
            runs_by_session.setdefault(str(event['session']), []).append(
                (float(event.get('t') or 0), tool_usage_name_key(str(event.get('name') or ''))))
    for session_runs in runs_by_session.values():
        session_runs.sort()
    for event in events:
        t = float(event.get('t') or 0)
        day = _key(t)
        kind = str(event.get('kind') or '')
        proj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if proj is None:
            continue                     # a synthetic temp cwd: not a project's work
        ov = _tool_stats_slot(data['overview'], day, proj)
        session = str(event.get('session') or '')
        if session:
            ov.setdefault('sessions', []).append(session)
        if kind == 'run':
            raw = str(event.get('name') or '')
            key = tool_usage_name_key(raw)
            if not key:
                continue
            rc = event.get('rc', 0) or 0
            # Item 9 (model 34): failure is a crash, not every non-zero exit. The module's
            # docstring contract names its extra crash codes; 70 and signals stay the default.
            # Every other non-zero code is a working answer and rides `nonzero_exits` apart.
            fail = 1 if tool_usage_is_crash(rc, (exit_crash_codes or {}).get(key, ())) else 0
            nonzero = 1 if rc else 0
            sec = float(event.get('sec') or 0)
            hook_machinery = _tool_stats_is_hook(key)
            # Item 10: hook origins come from the core hook machinery, not from an address the
            # catalog never knew (`claude_.hook.gate.…`, `claude_toy.gate.…` are all core hooks).
            side = 'layer' if hook_machinery else classify(raw, key)
            if hook_machinery:
                # Data bug 5: a core hook is hook machinery, not a tool — it runs apart, in its
                # own item map and day metrics, out of the tool counts, rates and the roster.
                hmeta = items['tools'].setdefault('hooks_run', {})
                hrow = hmeta.get(key)
                if hrow is None:
                    hmeta[key] = {'origin': side, 'run_first': t}
                else:
                    if t < hrow.get('run_first', t):
                        hrow['run_first'] = t
                    hrow['origin'] = side      # the current floor, like every other origin here
                gtb = _tool_stats_slot(data['tools'], day, proj)
                gtb['hook_runs'] = gtb.get('hook_runs', 0) + 1
                gtb['hook_failures'] = gtb.get('hook_failures', 0) + fail
                gtb['hook_nonzero_exits'] = gtb.get('hook_nonzero_exits', 0) + nonzero
                gk = gtb.setdefault('hooks_run', {}).setdefault(key, [0, 0, 0])
                gk[0] += 1
                gk[1] += fail
                gk[2] += nonzero
                continue
            store = items['tools'].setdefault('tools', {})
            first = store.get(key)
            if first is None:
                meta = {'origin': side, 'run_first': t}   # the fallback birth: the first run seen
                label = _tool_stats_tool_label(key)
                if label != key:
                    meta['short'] = label
                store[key] = meta
                first = meta
            elif t < first.get('run_first', t):
                first['run_first'] = t
            # Data bug 2: the origin is re-derived on every build from where the tool file
            # stands NOW (the catalog roots of this collection), not frozen by the first run
            # the journal happened to see: a tool that graduated to the layer or a plugin
            # reads Universal/Extension today, not Project as at its first event.
            first['origin'] = side
            tb = _tool_stats_slot(data['tools'], day, proj)
            for bucket in (ov, tb):
                bucket['runs'] = bucket.get('runs', 0) + 1
                bucket['failures'] = bucket.get('failures', 0) + fail
                bucket['nonzero_exits'] = bucket.get('nonzero_exits', 0) + nonzero
                metric = {'layer': 'layer_runs', 'extension': 'extension_runs',
                          'package': 'package_runs'}.get(side, 'project_runs')
                bucket[metric] = bucket.get(metric, 0) + 1
            row = tb.setdefault('tools', {}).setdefault(key, [0, 0, 0])
            row[0] += 1
            row[1] += fail
            row[2] += nonzero
            if tool_usage_journal_event_actor(event) == 'subagent':
                # The subagent share rides beside the total in the day metrics and in its own
                # per-tool row, so a page can show the runs of the pressed actor.
                for bucket in (ov, tb):
                    bucket['runs_subagent'] = bucket.get('runs_subagent', 0) + 1
                srow = tb.setdefault('tools_subagent', {}).setdefault(key, [0, 0, 0])
                srow[0] += 1
                srow[1] += fail
                srow[2] += nonzero
            if sec > 0:                  # unmeasured runs (stored 0) stay out of the quantiles
                tb['measured_runs'] = tb.get('measured_runs', 0) + 1
                tb.setdefault('tool_durs', {}).setdefault(key, []).append(round(sec, 2))
        elif kind == 'find':
            hits = {tool_usage_name_key(str(h)) for h in event.get('hits') or []}
            verdict, confidence = _tool_stats_search_confidence(event)
            zero = not hits or verdict == 'none'
            followed = False
            if hits:
                own_runs = runs_by_session.get(session) if session else None
                window = own_runs if own_runs is not None else runs_at
                window_times = [one[0] for one in window]
                i = bisect.bisect_left(window_times, t)
                while i < len(window) and window[i][0] <= t + TOOL_USAGE_WINDOW_MIN * 60:
                    if window[i][1] in hits:
                        followed = True
                        break
                    i += 1
            actor = tool_usage_journal_event_actor(event)
            ov['searches'] = ov.get('searches', 0) + 1
            ov['searches_zero'] = ov.get('searches_zero', 0) + (1 if zero else 0)
            ov['searches_hits'] = ov.get('searches_hits', 0) + (0 if zero else 1)
            ov['searches_weak'] = ov.get('searches_weak', 0) + (1 if verdict == 'weak' else 0)
            ov['searches_followed'] = ov.get('searches_followed', 0) + (1 if followed else 0)
            sb = _tool_stats_slot(data['search'], day, proj)
            sb['finds'] = sb.get('finds', 0) + 1
            sb['hits'] = sb.get('hits', 0) + (0 if zero else 1)
            sb['zero'] = sb.get('zero', 0) + (1 if zero else 0)
            sb['weak'] = sb.get('weak', 0) + (1 if verdict == 'weak' else 0)
            sb['followed'] = sb.get('followed', 0) + (1 if followed else 0)
            # The console-style search log: one line per query (identical queries collapse client-side
            # with a ×N badge), newest first. The verdict drives the left mark — confident ✓, weak ?,
            # miss. The right column is the outcome: what solved the task next in the session.
            outcome = (outcome_map or {}).get(id(event)) or {'kind': 'nothing', 'found': '', 'used': ''}
            okind = outcome['kind']
            sb['outcome_used'] = sb.get('outcome_used', 0) + (1 if okind == 'used' else 0)
            # Every search is in one of three groups: a found tool ran, a tool was offered and did not
            # run, no tool was found. How the agent did it then stands in the row of the need.
            sb['outcome_offered'] = sb.get('outcome_offered', 0) + (1 if okind != 'used' and not zero else 0)
            sb['outcome_none'] = sb.get('outcome_none', 0) + (1 if okind != 'used' and zero else 0)
            if actor == 'subagent':
                ov['searches_subagent'] = ov.get('searches_subagent', 0) + 1
                sb['finds_subagent'] = sb.get('finds_subagent', 0) + 1
                sb['outcome_used_subagent'] = sb.get('outcome_used_subagent', 0) + (1 if okind == 'used' else 0)
                sb['outcome_offered_subagent'] = sb.get('outcome_offered_subagent', 0) + (1 if okind != 'used' and not zero else 0)
                sb['outcome_none_subagent'] = sb.get('outcome_none_subagent', 0) + (1 if okind != 'used' and zero else 0)
            norm_q = _tool_stats_norm(event.get('query'))
            if norm_q:
                qkey = _tool_stats_actor_key(
                    proj, norm_q if show_queries else _tool_stats_anon_key(norm_q), actor)
                shown_names = event.get('shown') or []
                hits_list = event.get('hits') or []
                tool = tool_usage_name_key(
                    str(shown_names[0] if shown_names else (hits_list[0] if hits_list else '')))
                label = (str(event.get('query') or '')[:120] if show_queries
                         else _tool_stats_top_words(event.get('query')))
                # Item 7 (model 34): a repeated query takes the LATEST occurrence's metadata.
                # The first-write setdefault froze `tool`, `verdict`, `intent` and project at
                # the first sight, so a later occurrence whose top hit or verdict changed kept
                # the stale left mark. The row's counts still sum every occurrence; the offered
                # tool stays distinct from the outcome's used tool.
                log_meta = items['search'].setdefault('searchlog', {})
                meta = log_meta.get(qkey)
                if meta is None:
                    meta = log_meta[qkey] = {}
                # The name of the tool stays with the counts: a later repeat nobody followed does not erase it.
                meta.update({'query': label, 'tool': tool,
                             'intent': _intent_of(event.get('query')),
                             'verdict': verdict, 'confidence': confidence,
                             'project': proj, '_t': t, 'by': actor,
                             'offered': (event.get('offered') or []) if show_queries else []})
                if okind == 'used':
                    meta['used_tool'] = outcome['used']
                elif okind == 'other':
                    meta['other_tool'] = outcome['used']
                row = sb.setdefault('searchlog', {}).setdefault(
                    qkey, [0] * TOOL_STATS_SEARCHLOG_ROW_LEN)
                row[0] += 1
                # An unlinked run says nothing about the need; what the agent did itself does.
                shown_kind = outcome.get('how', okind) if okind == 'unclear' else okind
                row[1 + TOOL_FIND_OUTCOME_KINDS.index(shown_kind)] += 1
                row[-1] = max(row[-1], t)
                # An inferred ranking miss: the query found X but a different tool Y ran soon and in
                # the same namespace. One row per (query, found, used); 'unclear' runs are NOT misses.
                if okind == 'other':
                    found = tool_usage_name_key(outcome['found'] or tool)
                    used = tool_usage_name_key(outcome['used'])
                    rkey = qkey + '|' + found + '|' + used
                    # The miss keeps its day(s): `day` is the first occurrence, `last_day`
                    # the newest — a ranking row without a day cannot be dated at all.
                    meta = items['search'].setdefault('ranking', {}).setdefault(
                        rkey, {'query': label, 'found': found, 'used': used, 'project': proj,
                               'by': actor, 'day': tool_stats_base_day_key(t), 'last_day': ''})
                    day_key = tool_stats_base_day_key(t)
                    if day_key > str(meta.get('last_day') or ''):
                        meta['last_day'] = day_key
                    if show_queries and event.get('offered'):
                        meta['offered'] = event['offered']
                    sb['ranking_misses'] = sb.get('ranking_misses', 0) + 1
                    rrow = sb.setdefault('ranking', {}).setdefault(rkey, [0])
                    rrow[0] += 1
        elif kind == 'recipe':
            ov['recipes_run'] = ov.get('recipes_run', 0) + 1
    searched_at: dict = {}      # (session, words) → when the same words were first searched
    for event in events:
        if event.get('kind') == 'find':
            words = (str(event.get('session') or ''), _tool_stats_norm(event.get('query')))
            searched_at[words] = min(float(event.get('t') or 0), searched_at.get(words, float('inf')))
    miss_seen = set()
    for rec in sorted(miss_rows, key=lambda r: float(r.get('t') or 0)):
        t = float(rec.get('t') or 0)
        day = _key(t)
        cwd = str(rec.get('cwd') or '')
        proj = _tool_stats_event_project(rec, recipes_path, root, aliases)
        if proj is None:
            continue
        ov = _tool_stats_slot(data['overview'], day, proj)
        ov['miss_events'] = ov.get('miss_events', 0) + 1
        sb = _tool_stats_slot(data['search'], day, proj)
        sb['miss_events'] = sb.get('miss_events', 0) + 1
        norm = _tool_stats_norm(rec.get('step'))
        actor = tool_usage_journal_event_actor(rec)
        key = _tool_stats_actor_key(
            proj, norm if show_queries else _tool_stats_anon_key(norm), actor)
        if key not in miss_seen:
            miss_seen.add(key)
            sb['miss_new'] = sb.get('miss_new', 0) + 1
        label = (str(rec.get('step') or '')[:120] if show_queries
                 else _tool_stats_top_words(rec.get('step')))
        miss_meta = items['search'].setdefault('misses', {}).get(key)
        if miss_meta is None:
            items['search']['misses'][key] = {'step': label, 'project': proj, 'by': actor}
        else:
            miss_meta['step'] = label       # latest wording of the same need
        row = sb.setdefault('misses', {}).setdefault(key, [0])
        row[0] += 1
        # A miss-registry request is a pale-pink "nothing found" line in the console search log;
        # no tool ran for it, so its outcome is 'nothing' (the right column shows —). It shares
        # the latest-occurrence rule with a find line: only a newer miss occurrence overwrites
        # the query's metadata, an older one never clobbers a later find.
        # A miss written after a search of the same words in the same session is that search's
        # own end, not one more search: it neither counts again nor wipes what was offered.
        if norm and searched_at.get((str(rec.get('session') or ''), norm), float('inf')) > t:
            log_meta = items['search'].setdefault('searchlog', {})
            meta = log_meta.get(key)
            if meta is None or t >= float(meta.get('_t') or 0):
                if meta is None:
                    meta = log_meta[key] = {}
                named = {one: meta[one] for one in ('used_tool', 'other_tool') if meta.get(one)}
                meta.clear()
                meta.update({'query': label, 'tool': '', 'verdict': 'none',
                             'confidence': None, 'project': proj, '_t': t, 'by': actor, **named})
            srow = sb.setdefault('searchlog', {}).setdefault(
                key, [0] * TOOL_STATS_SEARCHLOG_ROW_LEN)
            srow[0] += 1
            srow[1 + TOOL_FIND_OUTCOME_KINDS.index('nothing')] += 1
            srow[-1] = max(srow[-1], t)
    for day in data['overview'].values():  # session ids: unique per day×project, the union is the client's
        for bucket in day.values():
            if 'sessions' in bucket:
                bucket['sessions'] = sorted(set(bucket['sessions']))

def _tool_stats_journal_buckets(journal: list, data: dict, items: dict, recipes_path: str,
                                root: str = '', aliases: dict | None = None,
                                recipe_show_keys: set | None = None,
                                bucket_key=None) -> None:
    """Fill the hooks and deploy/integrate sections from the unified event journal.

    Search: bucket hook timings and hook decisions per day, hook effectiveness funnel,
    deploy integrate runs per repo, land count

    `hook.timing` gives fires per event and per check, the p50/p95 duration lists, budget overruns
    and record-cap cuts; `hook.decision` gives the verdicts, the valves and the effectiveness funnel
    (a deny → a `find.show` search in the same session within 10 min → the same action passes) —
    the funnel counts `searched`/`converted` and the per-hook `followed` on the hook's own row:
    each hook declares what it ASKS (`clacoto_hook.CLACOTO_HOOK_CHECKS`, 'asks'/'follow'), and a
    deny counts followed when within the window the session answered THAT ask (searched, ran the
    tool the hook redirects to, or passed the retried action);
    `deploy.integrate` groups into runs per repo (consecutive
    steps within the gap) with per-step pass/fail and the land count. Funnel metrics bucket by the
    deny's day; deploy runs by the run's first step day, steps by their own day. A journal event
    from a synthetic temp cwd stays under `TOOL_STATS_OTHER_BUCKET` (real machine work, no project
    folder); a
    skipped step carries no measured duration.

    `recipe_show_keys` are the `(t, session, query)` find.show keys the recipes pass already counted
    for "shown" (the dual-write lands the same search in both sources): the journal pass adds the
    verdict/confident/memory/cache metrics for every live show but does not count `shown` twice.

    `bucket_key` — the rolling-24 h pass buckets the same facts by hour (a deploy run rides on
    its first step's hour); the funnel links a deny to the show/allow events by TIME, so the
    window logic is bucket-family agnostic.
    """
    _key = bucket_key or tool_stats_base_day_key
    recipe_show_keys = recipe_show_keys or set()
    try:
        from clacoto.clacoto.clacoto_hook import CLACOTO_HOOK_CHECKS  # noqa: PLC0415
    except Exception:  # noqa: BLE001 — the hook declarations are context; the page stands without them
        CLACOTO_HOOK_CHECKS = {}
    try:
        from clacoto.hook_.claude_hook.claude_hook_policy import claude_hook_policy_valve_names  # noqa: PLC0415
    except Exception:  # noqa: BLE001 — a valve keeps its written spelling without the floor
        def claude_hook_policy_valve_names(name):  # type: ignore[no-redef]
            text = str(name or '')
            if text.startswith('CLAUDE_GATE_'):
                return ('CLAUDE_HOOK_' + text[len('CLAUDE_GATE_'):], text)
            return (text,) if text else ()
    hooks, deploy = data['hooks'], data['deploy']
    hitems, ditems = items['hooks'], items['deploy']
    timings = [e for e in journal if e.get('kind') == 'hook.timing']
    decisions = [e for e in journal if e.get('kind') == 'hook.decision']
    integrates = [e for e in journal if e.get('kind') == 'deploy.integrate']
    shows = [e for e in journal if e.get('kind') == 'find.show']
    runs = [e for e in journal if e.get('kind') == 'tool.run']

    # Model 30 (the Search redesign §6): the memory lifecycle counted per day×project from the
    # journal the memory writer already feeds (`memory.draft` / `memory.trusted` / `memory.demoted`).
    # The Learning stage and the events chart read these; a draft whose event names no project
    # (the /tmp card-retro shape, bug 8) counts under `mem_nop` too — the flag line "N of M drafts
    # have no project" must come from the store, not a guess.
    for event in journal:
        mkind = str(event.get('kind') or '')
        if not mkind.startswith('memory.'):
            continue
        mt = float(event.get('t') or 0)
        mproj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if mproj is None:
            mproj = TOOL_STATS_OTHER_BUCKET
        mbucket = _tool_stats_slot(data['search'], _key(mt), mproj)
        if mkind == 'memory.draft':
            mbucket['mem_draft'] = mbucket.get('mem_draft', 0) + 1
            if mproj == TOOL_STATS_OTHER_BUCKET or not str(event.get('project') or ''):
                mbucket['mem_nop'] = mbucket.get('mem_nop', 0) + 1
        elif mkind == 'memory.trusted':
            mbucket['mem_trusted_new'] = mbucket.get('mem_trusted_new', 0) + 1
        elif mkind == 'memory.demoted':
            mbucket['mem_demoted'] = mbucket.get('mem_demoted', 0) + 1

    # The agent's choice outcomes (model 35/39): a shown weak/ambiguous search ends either in a
    # listed tool being run (`chosen:<tool>`), no fit (`none_fit`), or a later run inside the
    # bounded link window (`used_after_pick`, overriding an earlier none_fit). The public outcome
    # model gives one effective row per search id; count it once per day×project and keep the
    # per-search rows (with the optional rank fields) in the Search page's `choices` item map.
    try:
        from clacoto.tool_.tool_find_choices import tool_find_choices_journal_outcomes
        choice_outcomes = tool_find_choices_journal_outcomes(journal)
    except Exception:                                      # noqa: BLE001 — stats stands without the reader
        choice_outcomes = {}
    for search_id, row in choice_outcomes.items():
        ct = float(row.get('t') or 0)
        cproj = _tool_stats_event_project(row, recipes_path, root, aliases)
        if cproj is None:
            cproj = TOOL_STATS_OTHER_BUCKET
        outcome = str(row.get('outcome') or '')
        cbucket = _tool_stats_slot(data['search'], _key(ct), cproj)
        if outcome.startswith('chosen:'):
            cbucket['chosen'] = cbucket.get('chosen', 0) + 1
        elif outcome == 'none_fit':
            cbucket['none_fit'] = cbucket.get('none_fit', 0) + 1
        elif outcome == 'used_after_pick':
            cbucket['used_after_pick'] = cbucket.get('used_after_pick', 0) + 1
        else:
            continue
        cbucket['choice_total'] = cbucket.get('choice_total', 0) + 1
        if outcome.startswith('chosen:') or outcome == 'used_after_pick':
            if row.get('picked_from_list'):
                cbucket['choice_picked'] = cbucket.get('choice_picked', 0) + 1
            if int(row.get('rank') or 0) > 0:
                cbucket['choice_ranked'] = cbucket.get('choice_ranked', 0) + 1
            if row.get('rank_1'):
                cbucket['choice_rank1'] = cbucket.get('choice_rank1', 0) + 1
        if search_id:
            items['search'].setdefault('choices', {})[search_id] = {
                'query': str(row.get('query') or '')[:120], 'project': cproj,
                'outcome': outcome, 'tool': str(row.get('tool') or ''),
                'name': str(row.get('name') or ''), 'run': str(row.get('run') or ''),
                't': ct, 'rank': int(row.get('rank') or 0),
                'picked_from_list': bool(row.get('picked_from_list')),
                'rank_1': bool(row.get('rank_1')),
                'run_name': str(row.get('run_name') or ''),
                'run_t': row.get('run_t'), 'via': str(row.get('via') or ''),
                'note': str(row.get('note') or ''),
                'overrides': str(row.get('overrides') or '')}

    for event in timings:
        t = float(event.get('t') or 0)
        day = _key(t)
        proj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if proj is None:
            proj = TOOL_STATS_OTHER_BUCKET   # real machine work from a temp cwd — no project folder
        payload = event.get('payload') or {}
        bucket = _tool_stats_slot(hooks, day, proj)
        bucket['hook_fires'] = bucket.get('hook_fires', 0) + 1
        total = float(payload.get('total_ms') or 0)
        budget = float(payload.get('budget_ms') or 0)
        bucket['hook_total_ms'] = bucket.get('hook_total_ms', 0.0) + total
        overrun = 1 if budget and total > budget else 0
        bucket['overruns'] = bucket.get('overruns', 0) + overrun
        skipped = payload.get('skipped') or {}
        cuts = sum(1 for why in skipped.values() if 'ceiling' in str(why))
        bucket['cuts'] = bucket.get('cuts', 0) + cuts
        target = str(payload.get('event') or '') or '(unknown)'
        row = bucket.setdefault('events', {}).setdefault(target, [0, 0, 0])
        row[0] += 1
        row[1] += overrun
        row[2] += cuts
        bucket.setdefault('tool_durs', {}).setdefault(target, []).append(round(total, 1))
        emeta = hitems.setdefault('events', {}).setdefault(target, {})
        if budget and budget > (emeta.get('budget_ms') or 0):
            emeta['budget_ms'] = budget      # the budget the event ran under — gauge/flag cap
        for check, ms in (payload.get('timings') or {}).items():
            check = str(check)
            crow = bucket.setdefault('checks', {}).setdefault(check, [0])
            crow[0] += 1
            bucket.setdefault('tool_durs', {}).setdefault(check, []).append(round(float(ms), 1))
            cmeta = hitems.setdefault('checks', {}).setdefault(check, {})
            if not cmeta.get('budget_ms'):
                # The gauge cap for the check: the budget the check is registered with, else the
                # budget of the event it ran under — data, never an invented number.
                cmeta['budget_ms'] = (CLACOTO_HOOK_CHECKS.get(check) or {}).get('budget_ms') or budget
            # which hook ran on which event: the page counts runs, time and overruns of chosen hooks
            pair = bucket.setdefault('event_checks', {}).setdefault(f'{target}|{check}', [0, 0.0, 0])
            pair[0] += 1
            pair[1] = round(pair[1] + float(ms), 1)
            pair[2] += 1 if cmeta['budget_ms'] and float(ms) > cmeta['budget_ms'] else 0
            if cmeta.get('budget_ms') and float(ms) > float(cmeta['budget_ms']):
                _tool_stats_hook_last_stamp(bucket, check, 'slow', t)

    denies = []  # (t, session, hook, key, proj, day, hook row) — the row feeds the per-hook funnel
    allows_by_session: dict = {}
    for event in decisions:
        t = float(event.get('t') or 0)
        day = _key(t)
        proj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if proj is None:
            proj = TOOL_STATS_OTHER_BUCKET   # real machine work from a temp cwd — no project folder
        payload = event.get('payload') or {}
        hook = str(payload.get('hook') or '') or '(unknown)'
        verdict = str(payload.get('verdict') or '')
        key = str(payload.get('key') or '')
        valve = str(payload.get('valve_used') or '')
        if valve:  # the old `CLAUDE_GATE_` spelling of a switch groups with the new one
            names = claude_hook_policy_valve_names(valve)
            valve = names[0] if names else valve
        session = str(event.get('session') or '')
        bucket = _tool_stats_slot(hooks, day, proj)
        # Row: [deny, ask, cancel_once, allow, valve, searched, converted, followed] —
        # the last three ride the funnel below (data bug 7: the funnel was per day×project
        # only, never per hook; owner 20.12: each hook declares what it ASKS, `followed`
        # measures exactly that ask, hook by hook).
        hrow = bucket.setdefault('hooks', {}).setdefault(hook, [0, 0, 0, 0, 0, 0, 0, 0, 0])
        if hook not in hitems.setdefault('hooks', {}):
            spec = CLACOTO_HOOK_CHECKS.get(hook) or {}
            follow_spec = str(spec.get('follow') or '')
            kind = ('search' if follow_spec == 'search' else
                    'retry' if follow_spec == 'retry' else
                    'redirect' if follow_spec else 'undeclared')
            hitems['hooks'][hook] = ({'asks': str(spec.get('asks') or ''),
                                      'follow': follow_spec,
                                      'owner': 'clacoto',
                                      'kind': kind,
                                      'budget_ms': spec.get('budget_ms'),
                                      'cancel_once': bool(spec.get('cancel_once'))}
                                     if spec else {'kind': 'plugin'})
        # Item 10 (model 34): `cancel_once` is the hook's one cancel of an episode, not a deny.
        # It has its own metric/row slot and never enters the deny funnel (a cancel is not an
        # ask the agent has to answer with a search or a retry).
        if verdict == 'deny':
            bucket['denies'] = bucket.get('denies', 0) + 1
            hrow[0] += 1
            denies.append((t, session, hook, key, proj, day, hrow))
        elif verdict == 'cancel_once':
            bucket['cancel_once'] = bucket.get('cancel_once', 0) + 1
            hrow[2] += 1
        elif verdict == 'second_try':
            bucket['second_try'] = bucket.get('second_try', 0) + 1
            hrow[8] += 1
        elif verdict == 'ask':
            bucket['asks'] = bucket.get('asks', 0) + 1
            hrow[1] += 1
        elif verdict == 'allow':
            hrow[3] += 1
            if valve:
                bucket['valves'] = bucket.get('valves', 0) + 1
                hrow[4] += 1
                vrow = bucket.setdefault('valve_names', {}).setdefault(valve, [0])
                vrow[0] += 1
                hitems.setdefault('valve_names', {}).setdefault(valve, {})
            allows_by_session.setdefault(session, []).append((t, hook, key, valve))

    # The effectiveness funnel: deny → search (find.show) → the same action passes.
    shows_by_session: dict = {}
    for event in shows:
        session = str(event.get('session') or '')
        t = float(event.get('t') or 0)
        hits = set()
        steps = []
        for step in (event.get('payload') or {}).get('steps') or []:
            if not isinstance(step, dict):
                continue
            steps.append(step)
            name = tool_usage_name_key(str(step.get('lexical') or ''))
            if name:
                hits.add(name)
        shows_by_session.setdefault(session, []).append((t, hits))
        # The honest hit rate, bucketed by day×project: a search counts confident only when
        # **every** step's top hit is `confident` (the weakest step is what the person would
        # run blind). This is the number to trust, unlike the "any result" hit rate: a show
        # that merely returned something is not an answer. The rate's denominator is the
        # verdict-carrying shows (`shown_verdict`), not every show — the honest line starts
        # where the verdict field starts, so verdict-less history never drags it toward zero.
        if steps:
            sday = _key(t)
            sproj = _tool_stats_event_project(event, recipes_path, root, aliases)
            if sproj is None:
                sproj = TOOL_STATS_OTHER_BUCKET   # real machine work from a temp cwd — no project folder
            sb = _tool_stats_slot(data['search'], sday, sproj)
            # The recipes pass already counted this show for "shown" when it resolved to a project
            # there (the dual-write lands the same search in both sources); count it here only when
            # the recipes pass did not — a journal-only show, or one the recipes pass dropped as a
            # synthetic temp cwd (kept under the 'Other' bucket). Never count the same show twice.
            skey = (t, session, str((event.get('payload') or {}).get('query') or ''))
            if skey not in recipe_show_keys:
                sb['shown'] = sb.get('shown', 0) + 1
            verdicts = [_tool_stats_search_confidence(step)[0] for step in steps]
            # The honest confident rate covers only searches whose every step carries a verdict
            # (the field rides into the journal since bb5c9e0b, now with the numeric confidence
            # the searchlog exports). A verdict-less search — an old record, or a session still
            # running pre-verdict code — cannot say confident, so it stays out of both the
            # numerator and this denominator; `shown` keeps the full count.
            if all(v in ('confident', 'weak', 'none') for v in verdicts):
                sb['shown_verdict'] = sb.get('shown_verdict', 0) + 1
            if all(v == 'confident' for v in verdicts):
                sb['shown_confident'] = sb.get('shown_confident', 0) + 1
            # Search memory M3: the cache and memory flags ride on the record (a chain aggregates
            # its steps). Only records that carry a flag enter its denominator — the honest line
            # starts where the field starts, exactly like the verdicts above. The recipes pass of
            # the merged stream skips exactly the keys collected in `journal_flag_keys` (model 18).
            pay = event.get('payload') or {}
            _tool_stats_bucket_flags(sb, *_tool_stats_flags_of(pay))
    answers_by_session: dict = {}
    for event in journal:
        if event.get('kind') in ('memory.trusted', 'memory.skipped'):
            answers_by_session.setdefault(str(event.get('session') or ''), []).append(float(event.get('t') or 0))
    runs_by_session: dict = {}
    for event in runs:
        session = str(event.get('session') or '')
        t = float(event.get('t') or 0)
        payload = event.get('payload') or {}
        name = tool_usage_name_key(str(payload.get('name') or ''))
        runs_by_session.setdefault(session, []).append((t, name, payload.get('rc', 0) or 0))
    for lst in shows_by_session.values():
        lst.sort(key=lambda row: row[0])
    for lst in runs_by_session.values():
        lst.sort(key=lambda row: row[0])
    for lst in allows_by_session.values():
        lst.sort(key=lambda row: row[0])
    window = TOOL_STATS_HOOK_WINDOW_MIN * 60
    for t, session, hook, key, proj, day, hrow in denies:
        bucket = _tool_stats_slot(hooks, day, proj)
        search = None
        for st, hits in shows_by_session.get(session, []):
            if st <= t:
                continue
            if st > t + window:
                break
            search = (st, hits)
            break
        if search:
            bucket['searched'] = bucket.get('searched', 0) + 1
            hrow[5] += 1
            st, hits = search
            converted = False
            for at, ahook, akey, _valve in allows_by_session.get(session, []):
                if at <= st:
                    continue
                if at > st + window:
                    break
                if ahook == hook and akey == key:
                    converted = True
                    break
            if not converted and hits:
                for rt, name, rc in runs_by_session.get(session, []):
                    if rt <= st:
                        continue
                    if rt > st + window:
                        break
                    if rc == 0 and name in hits:
                        converted = True
                        break
            if converted:
                bucket['converted'] = bucket.get('converted', 0) + 1
                hrow[6] += 1
        # Data bug 7: the deny is followed per HOOK, by what that hook asked for. A search hook
        # is answered by the search itself; a redirect hook by a clean run of the tool it names
        # inside the window; a retry hook by the same action passing after the deny. A hook with
        # no declared follow (a plugin hook until its owner declares one) is not measured — the
        # row stays 0 and the item meta says `follow: ''`; the page must read it as silence.
        follow = str(CLACOTO_HOOK_CHECKS.get(hook, {}).get('follow') or '')
        followed = False
        if follow == 'search':
            if search:
                followed = True
        elif follow == 'retry':
            for at, ahook, akey, _valve in allows_by_session.get(session, []):
                if at <= t:
                    continue
                if at > t + window:
                    break
                if ahook == hook and akey == key:
                    followed = True
                    break
        elif follow:
            ran = False
            for rt, name, rc in runs_by_session.get(session, []):
                if rt <= t:
                    continue
                if rt > t + window:
                    break
                if rc == 0 and follow in name:
                    ran = True
                    break
            if not ran and follow == 'tool_find':
                # The outcome hook asks to confirm a draft or to answer `skip`: either answer is
                # a memory event of the session, whatever command, or plain word, carried it.
                ran = bool(search) or any(t < at <= t + window for at in answers_by_session.get(session, []))
            if ran:
                followed = True
        if followed:
            hrow[7] += 1
            bucket['followed'] = bucket.get('followed', 0) + 1
        else:
            _tool_stats_hook_last_stamp(bucket, hook, 'not_followed', t)
        for at, ahook, _akey, valve in allows_by_session.get(session, []):
            if at <= t:
                continue
            if at > t + window:
                break
            if valve and ahook == hook:
                bucket['valve_after_deny'] = bucket.get('valve_after_deny', 0) + 1
                break

    # Deploy/integrate: group step events per repo into runs, bucket steps and runs.
    by_repo: dict = {}
    installs = _deploy_installs(journal)
    for event in integrates:
        repo = _tool_stats_repo_name(str(event.get('cwd') or ''),
                                     str((event.get('payload') or {}).get('repo') or ''))
        by_repo.setdefault(repo, []).append(event)
    for repo, evs in by_repo.items():
        evs.sort(key=lambda e: float(e.get('t') or 0))
        grouped = _deploy_runs(evs)
        ends = [float(rn[-1].get('t') or 0) for rn in grouped] + [float('inf')]
        # The ends of the runs that went through, newest last: a failed step is fixed by the
        # first one after it, the same notion of success `deployedSince` reads on the pages.
        ok_ends = sorted(ends[at] for at, rn in enumerate(grouped)
                         if not any((e.get('payload') or {}).get('result') == 'fail' for e in rn))
        for at, rn in enumerate(grouped):
            day = _key(float(rn[0].get('t') or 0))
            ok = not any((e.get('payload') or {}).get('result') == 'fail' for e in rn)
            seconds = sum(float((e.get('payload') or {}).get('seconds') or 0) for e in rn)
            bucket = _tool_stats_slot(deploy, day, repo)
            bucket['runs'] = bucket.get('runs', 0) + 1
            bucket['ok_runs' if ok else 'fail_runs'] = bucket.get('ok_runs' if ok else 'fail_runs', 0) + 1
            rrow = bucket.setdefault('repos', {}).setdefault(repo, [0, 0, 0])
            rrow[0] += 1
            rrow[1 if ok else 2] += 1
            repo_meta = ditems.setdefault('repos', {}).setdefault(repo, {})
            bucket.setdefault('tool_durs', {}).setdefault(repo, []).append(round(seconds, 2))
            ended = ends[at]
            log_key = f'{repo}|{ended:.3f}'
            bucket.setdefault('release_log', {})[log_key] = [1, ended]
            ditems.setdefault('release_log', {}).setdefault(log_key, {
                'project': repo, 'ok': ok, 'start': round(ended - seconds, 1),
                'steps': _deploy_run_steps(
                    rn, [took for t, took in installs.get(repo, []) if ok and ended <= t < ends[at + 1]])})
            # The run's shape, read once per run (every step row carries it): the commit count
            # is the run's own, never a sum over its steps.
            commits = max(int((e.get('payload') or {}).get('commits') or 0) for e in rn)
            if commits:
                bucket['commits'] = bucket.get('commits', 0) + commits
            # The first failure in run order: the step and its first error line, so a failed
            # run reads as a reason, not just a red row. Runs without the error field keep
            # their step, with an empty line — never an invented one.
            first_fail = next((e for e in rn
                               if (e.get('payload') or {}).get('result') == 'fail'), None)
            if first_fail:
                fstep = str((first_fail.get('payload') or {}).get('step') or '') or '(unknown)'
                ferr = str((first_fail.get('payload') or {}).get('error') or '').strip()
                fkey = f'{fstep}|{repo}'
                brow = bucket.setdefault('fail_steps', {}).setdefault(fkey, [0])
                brow[0] += 1
                failed_at = float(first_fail.get('t') or 0)
                fmeta = ditems.setdefault('fail_steps', {}).setdefault(
                    fkey, {'short': fstep, 'project': repo, 'error': '', 'error_t': 0.0})
                if ferr and failed_at >= fmeta['error_t']:      # the newest error of this step
                    fmeta.update(error=ferr.splitlines()[0][:120], error_t=failed_at)
            for branch in _deploy_branches(rn):
                ditems.setdefault('branches', {}).setdefault(branch, {})
                brow = bucket.setdefault('branches', {}).setdefault(branch, [0, 0, 0])
                brow[0] += 1
                brow[1 if ok else 2] += 1
                known = repo_meta.setdefault('branches', [])
                if branch not in known:
                    known.append(branch)
                repo_meta.setdefault('branch', branch)
        for event in evs:
            t = float(event.get('t') or 0)
            day = _key(t)
            payload = event.get('payload') or {}
            step = str(payload.get('step') or '') or '(unknown)'
            result = str(payload.get('result') or '')
            seconds = float(payload.get('seconds') or 0)
            bucket = _tool_stats_slot(deploy, day, repo)
            idx = {'ok': 0, 'fail': 1, 'skip': 2}.get(result)
            if idx is None:
                continue
            srow = bucket.setdefault('steps', {}).setdefault(step, [0, 0, 0])
            srow[idx] += 1
            ditems.setdefault('steps', {}).setdefault(step, {})
            reason = str(payload.get('reason') or '')
            if idx == 1:
                if reason:   # a failing step row carries its machine reason code
                    rrow = bucket.setdefault('reasons', {}).setdefault(reason, [0])
                    rrow[0] += 1
                    ditems.setdefault('reasons', {}).setdefault(reason, {})
                    bucket['fail_reasoned'] = bucket.get('fail_reasoned', 0) + 1
                else:
                    bucket['fail_plain'] = bucket.get('fail_plain', 0) + 1
                # The Deploy page's failing console line, newest first — the step, its reason
                # code and the first line of the error the writer journaled.
                parts = [{'t': f'{repo} {step}', 'k': 'neutral'},
                         {'t': '✗ ' + (reason or 'no reason code'), 'k': 'failure'}]
                tail = str(payload.get('error') or '').strip().splitlines()
                if tail:
                    parts.append({'t': '· ' + tail[0][:120], 'k': 'muted'})
                fkey = f'{repo}|{step}|{t:.3f}'
                bucket.setdefault('faillog', {})[fkey] = [1, t]
                ditems.setdefault('faillog', {}).setdefault(
                    fkey, {'word': 'Deploy', 'parts': parts, 'project': repo,
                           'fixed_t': next((end for end in ok_ends if end > t), None)})
            if result != 'skip':         # a skipped step measured no work — keep it out of p50/p95
                bucket.setdefault('tool_durs', {}).setdefault(step, []).append(round(seconds, 2))
            metric = {'ok': 'steps_ok', 'fail': 'steps_fail', 'skip': 'steps_skip'}.get(result)
            if metric:
                bucket[metric] = bucket.get(metric, 0) + 1
            if step == 'land' and result == 'ok':
                bucket['lands'] = bucket.get('lands', 0) + 1


def _tool_stats_hook_last_stamp(bucket: dict, hook: str, field: str, stamp: float) -> None:
    """Keep the newest timestamp of `slow` or `not_followed` per hook in a hook cell.

    Search: hook last slow time, hook last not followed time, newest hook event timestamp.
    """
    row = bucket.setdefault('hook_last', {}).setdefault(hook, {})
    previous = row.get(field)
    if previous is None or stamp > previous:
        row[field] = stamp


def _deploy_branches(events: list) -> list:
    """The raw source branches a deploy run names; rows written before the fields give [].

    Search: deploy source branch from journal, branches per land, legacy deploy rows.

    The writer stores the raw branch list and the joined `branch` string; either reads, and old
    rows without a branch stay untouched (no invented branch row).
    """
    branches = []
    for event in events:
        payload = event.get('payload') or {}
        names = payload.get('branches')
        if isinstance(names, list) and names:
            found = [str(one) for one in names if str(one)]
        else:
            found = [one.strip() for one in str(payload.get('branch') or '').split(',')
                     if one.strip()]
        for name in found:
            if name not in branches:
                branches.append(name)
    return branches

def _deploy_installs(journal: list) -> dict:
    """`{repo: [(time, seconds)]}` of the installations that went live, one per release.

    Search: installation time of a release, seconds of a finished switch.

    A switch writes one row per package with the same seconds; rows older than the field measured
    nothing and give nothing.
    """
    found: dict = {}
    for event in journal:
        payload = event.get('payload') or {}
        if event.get('kind') != 'deploy.release' or payload.get('action') != 'switch' \
                or payload.get('result') != 'live' or not payload.get('seconds'):
            continue
        t, took = float(event.get('t') or 0), float(payload['seconds'])
        rows = found.setdefault(str(payload.get('repo') or ''), [])
        if not rows or t - rows[-1][0] > 1:             # the other packages of the same switch
            rows.append((t, took))
    return found

def _deploy_run_steps(events: list, installs: list) -> dict:
    """`{step: seconds}` of one run in its own order; the installation after it is the step `install`.

    Search: seconds of every step of one release, release steps with the installation.
    """
    steps: dict = {}
    for event in events:
        payload = event.get('payload') or {}
        took = float(payload.get('seconds') or 0)
        if took:
            name = str(payload.get('step') or '') or '(unknown)'
            steps[name] = round(steps.get(name, 0) + took, 2)
    if installs:
        steps['install'] = round(sum(installs), 2)
    return steps

def _deploy_runs(events: list) -> list:
    """Step events grouped into integration runs — by the journal's own run id when it has one.

    Search: deploy integrate steps into runs, run id grouping, legacy gap fallback.

    The writer stamps every step row of one `deploy_integrate` call with the call's id (20.12,
    data bug 9), so back-to-back integrations of one repo are as many runs as there were calls
    — the lands and the step counts stop contradicting each other. Rows written before the id
    keep the old shape: one repo's consecutive steps with a gap over
    `TOOL_STATS_DEPLOY_RUN_GAP` end a run; a run of no id is its own group.
    """
    by_run: dict = {}
    order: list = []
    legacy: list = []
    for event in events:
        rid = str((event.get('payload') or {}).get('run') or '')
        if not rid:
            legacy.append(event)
            continue
        if rid not in by_run:
            by_run[rid] = []
            order.append(rid)
        by_run[rid].append(event)
    grouped = [by_run[rid] for rid in order]
    run: list = []
    for event in legacy:
        if run and (float(event.get('t') or 0) - float(run[-1].get('t') or 0)
                    > TOOL_STATS_DEPLOY_RUN_GAP):
            grouped.append(run)
            run = []
        run.append(event)
    if run:
        grouped.append(run)
    return sorted(grouped, key=lambda rn: float(rn[0].get('t') or 0))
