"""
Recipe candidates: the stable id, the step refs, the forget mark, the cached-report lookup.

Search: candidate stable id, recipe candidate save by id, forgotten candidates store, resolve
run keys to file function refs, candidate auto save threshold.
Documentation: tool_recipe

A CANDIDATE is an executed chain the search does not assemble (the Rules of the Recipes section
in `tool_stats_recipes`): the report shows it, the report's buttons act on it, and everything the
buttons and the saver need to agree on lives HERE — one owner for:

* the **stable id** — `tool_recipe_candidates_id(steps)`: sha256 of the normalized step keys, the
  first 12 hex. Same steps in the same order — the same id, across reports, refreshes and
  machines; the id is recomputable from the step keys alone, so a stale cached entry still maps.
* the **refs resolver** — `tool_recipe_candidates_resolve_refs(tools, root)`: a run key
  `<pkg>.<fn>` maps to the catalog record's real `path.py:fn`. A CLI module run WITH a subcommand
  (`rabbit_.rabbit_dlq watch`) maps to the function that subcommand dispatches to — the module's
  declared argparse subparsers (`subs`) first, the `<module>_<sub>` public function as the
  fallback. A module run WITHOUT a subcommand whose CLI is the module itself maps to the module's
  main public function as the catalog knows it (the function named after the module, else its one
  and only CLI function, else its one and only public function). Nothing matches — the step needs
  manual refs; no guessing of a substitute function. Chains therefore split by subcommand:
  `rabbit_dlq watch` and `rabbit_dlq purge` are different step keys, different ids, different
  recipes.
* the **forget mark** — the [Not needed] buttons land an Avoid/forget mark in the chain project's
  outcome store (`.clacoto/memory/local/<intent>.json`, the machine-local half), keyed by the task
  intent (`outcome_intent_id`). The report reads it back and hides those candidates, `--auto` skips
  them. The same answer is kept machine-wide under the candidate id, so it holds when the folder
  the chain ran in is gone.
* the **cached-report lookup** — `tool_recipe_candidates_from_cache(cid)` and
  `tool_recipe_candidates_auto(model)`: what `tool_recipe_save --candidate/--dismiss/--auto`
  reads in `~/.cache/clacoto/report/stats.json` to rebuild a candidate without recollecting.

The task phrase and the why-text of a candidate are here too (`tool_recipe_candidates_task`,
`tool_recipe_candidates_why_text`) — the report and the saver must not drift apart on what a
candidate says about itself.
"""
import hashlib
import json
import os
import time
from pathlib import Path

from clacoto.tool_.tool_usage_decisions_store import (
    tool_usage_decisions_store_state_change, tool_usage_decisions_store_state_load,
    tool_usage_decisions_store_state_path)

# `--auto` saves candidates executed at least this many times in the cached report's window.
TOOL_RECIPE_CANDIDATE_AUTO_MIN = 5
# The id length: 12 hex of sha256 — collision-free at this scale, short enough for a URL.
TOOL_RECIPE_CANDIDATE_ID_LEN = 12

# The resolver map per project root: resolving refs walks the project's tool roots and the layer
# once per root, not once per executed sequence.
_CANDIDATE_RESOLVER_CACHE: dict = {}


def tool_recipe_candidates_id(steps: list) -> str:
    """The stable candidate id: the first hex chars of sha256 over the normalized step keys.

    Search: stable recipe candidate id, candidate hash id, same chain same candidate id

    Normalization: keys stripped, empty keys dropped, joined with `|`, lowered. The id survives a
    report refresh — it depends on the steps alone, not on counts, days or the cache.
    """
    norm = '|'.join(str(t or '').strip().lower() for t in (steps or []) if str(t or '').strip())
    return hashlib.sha256(norm.encode('utf-8')).hexdigest()[:TOOL_RECIPE_CANDIDATE_ID_LEN]


def tool_recipe_candidates_forgotten(root, task: str, cid: str = '') -> bool:
    """Whether a candidate was answered "not needed": by its id, or by its task in the project's store.

    Search: forgotten recipe candidate check, not needed mark read, candidate forget lookup

    The machine-wide answer is keyed by the candidate id `cid`. The [Not needed] mark of the project
    lives in `.clacoto/memory/local/<intent>.json` keyed by the task intent
    (`outcome_intent_id`); a missing root, task or mark is `False` (the report must not punish a
    person for a cache glitch). Read-only and failure-soft — the same store the saved recipe uses.
    """
    from clacoto.tool_.outcome.outcome import outcome_intent_id  # noqa: PLC0415
    from clacoto.tool_.outcome.outcome_store import outcome_store_local_load  # noqa: PLC0415
    if cid and str(cid) in _tool_recipe_candidates_answers():
        return True
    if not root or not str(task or '').strip():
        return False
    state = outcome_store_local_load(root, outcome_intent_id(str(task))) or {}
    return bool(state.get('forget'))


def tool_recipe_candidates_dismiss(cid: str, key: str = '', task: str = '',
                                  project: str = '', now: float = 0.0, root: str = '') -> str:
    """Record a candidate as not needed, machine-wide and in its project; returns the mark's path.

    Search: dismiss a recipe candidate, record candidate as not needed, forget mark through the store

    The mark is the Avoid/forget half of the same outcome store the saved recipe uses: a machine-local
    state `.clacoto/memory/local/<intent>.json` keyed by the task intent, written under the store's
    lock. The report and `--auto` skip a forgotten intent. The machine-wide answer under the
    candidate id stands beside it: a chain often ran in a temporary copy that is gone, and no
    project is left to hold the mark.

    Args:
        cid: the stable candidate id (diagnostics; the intent is what the readers match).
        key: the executed-sequence key (diagnostics).
        task: the task phrase the person saw — its intent keys the mark.
        project: the chain's project label (diagnostics).
        now: epoch seconds for the record; 0 — `time.time()`.
        root: the chain project root the mark lands in; empty — `project` as a path.

    Returns:
        str: the absolute path of the project's mark file, else of the machine-wide answers;
            '' when neither could be written.
    """
    from clacoto.tool_.outcome.outcome import outcome_intent_id  # noqa: PLC0415
    from clacoto.tool_.outcome.outcome_store import (  # noqa: PLC0415
        outcome_store_dirs, outcome_store_local_load, outcome_store_local_save, outcome_store_lock)
    answers = tool_recipe_candidates_answers_path()
    entry = {'action': 'reject', 'note': '', 'ts': int(now or time.time()),
             'weight': 0, 'name': str(task or key or '')}
    kept = tool_usage_decisions_store_state_change(
        str(cid), lambda _prior: entry, path=str(answers))
    home = str(root or project or '')
    dirs = outcome_store_dirs(home) if os.path.isdir(home) else None
    if dirs is None:
        return str(answers) if kept else ''
    store_root, _memory, local = dirs
    intent = outcome_intent_id(str(task or ''))
    with outcome_store_lock(store_root, intent):
        state = dict(outcome_store_local_load(store_root, intent) or {})
        state.update({'forget': True, 'source': 'forget', 'intent': intent, 'query': str(task or ''),
                      'candidate': str(cid), 'key': str(key or ''), 'project': str(project or ''),
                      't': float(now or time.time())})
        outcome_store_local_save(store_root, intent, state)
    return str(local / f'{intent}.json')


def tool_recipe_candidates_answers_path() -> Path:
    """The machine-wide "not needed" answers, beside the settled tool decisions.

    Search: recipe candidate answers file, where not needed recipes are kept
    """
    return tool_usage_decisions_store_state_path().with_name('recipe-decisions.json')


def tool_recipe_candidates_task(tools: list) -> str:
    """The task phrase of a candidate with no preceding search: the readable tool chain.

    Search: candidate task phrase, readable tool chain task, name a chain without a search
    """
    labels = [_humanize(str(t).rpartition('.')[2] or str(t)) for t in (tools or [])]
    return ' then '.join(labels)


def tool_recipe_candidates_why_text(count: float, project: str) -> str:
    """The why-text of a candidate save: what the evidence says, in the report's own words.

    Search: candidate why text, execution evidence reason, why save this chain
    """
    return f'executed {int(count)} times in {project or "the projects"}; ' \
           'the search does not assemble this chain'


def tool_recipe_candidates_resolve_refs(tools: list, root: str = '',
                                       catalog: list | None = None) -> tuple:
    """Resolve every step key to an existing `file:function` ref: `(refs, all_resolved)`.

    Search: resolve run keys to file function refs, cli module subcommand ref, module main
    function ref, candidate steps need manual refs

    A step key is the run key of the usage journal, `<pkg>.<module>` optionally followed by the
    subcommand it ran (`<pkg>.<module> <sub>`). Resolution order per step:

    1. the key itself is a function key (`<pkg>.<fn>`, the catalog record keyed `<parent>.<fn>`);
    2. the module WITHOUT a subcommand, named after itself (`deploy_.deploy_precheck`);
    3. with a subcommand: the function whose declared argparse subparser matches the subcommand,
       else the public function `<module>_<sub>` (underscores folded);
    4. without a subcommand, a module whose CLI is the module itself: the function named after the
       module, else its single CLI-reachable function, else its single public function;
    5. nothing matches — `(no refs, False)`: the candidate needs manual refs, no guessing.

    Resolved refs are alive-checked against the project + layer roots (`tool_recipe_live`): a ref
    whose file or function is gone fails the whole chain — the saver saves only real chains.
    """
    from clacoto.tool_.recipe.tool_recipe_live import tool_recipe_live  # noqa: PLC0415
    roots, keymap, modmap = _tool_recipe_candidates_resolver(root, catalog)
    refs, steps = [], []
    for tool in tools or []:
        ref = _tool_recipe_candidates_ref(str(tool or ''), keymap, modmap)
        if not ref:
            return [], False
        refs.append(ref)
        steps.append({'text': _humanize(ref.rpartition(':')[2] or ref), 'fn': ref})
    if not steps:
        return [], False
    if roots:
        live = tool_recipe_live({'steps': steps}, roots)
        if any(s['dead'] for s in live['steps']):
            return [], False
    return refs, True


def tool_recipe_candidates_from_cache(cid: str) -> dict | None:
    """The candidate with this id in the cached report: the data `tool_recipe_save` acts on.

    Search: candidate lookup in cached stats report, save candidate by id from cache

    Returns:
        dict|None: `{'id','key','tools','task','project','root','count','assembled','dismissed'}`
        — `count` sums the whole cached window; None when the cache is missing/unreadable
        (`{'error': …}` distinguishes the two) or the id is not in it.
    """
    found = tool_recipe_candidates_scan()
    if isinstance(found, dict) and found.get('error'):
        return found
    return (found or {}).get(str(cid or ''))


def tool_recipe_candidates_scan() -> dict:
    """Every not-assembled executed sequence of the cached report, keyed by candidate id.

    Search: all candidates from cached stats, candidate id scan of cached report

    Returns:
        dict: `{id: {'id','key','tools','task','project','root','count','assembled','dismissed'}}`
        — or `{'error': reason}` when the cached report is missing or unreadable. A candidate
        carries its id recomputed from the steps, so an older cache (pre-id rows) still answers.
    """
    model = _tool_recipe_candidates_model()
    if isinstance(model, dict) and model.get('error'):
        return model
    section = next((s for s in (model.get('sections') or [])
                    if isinstance(s, dict) and s.get('id') == 'recipes'), None)
    executed = ((section or {}).get('items') or {}).get('executed') or {}
    days = [d for d in (model.get('days') or []) if isinstance(d, str)]
    buckets = ((section or {}).get('data') or {})
    out: dict = {}
    for key, meta in executed.items():
        if not isinstance(meta, dict):
            continue
        tools = list(meta.get('tools') or [])
        if not tools:
            continue
        cid = str(meta.get('id') or '') or tool_recipe_candidates_id(tools)
        count = 0
        for day in days:
            for proj_slot in (buckets.get(day) or {}).values():
                row = ((proj_slot or {}).get('executed') or {}).get(key)
                if row:
                    count += int(row[0] or 0)
        task = str(meta.get('task') or '') or tool_recipe_candidates_task(tools)
        root = str(meta.get('root') or '')
        out[cid] = {'id': cid, 'key': key, 'tools': tools, 'task': task,
                    'project': str(meta.get('project') or ''), 'root': root,
                    'count': count, 'assembled': bool(meta.get('assembled')),
                    'dismissed': tool_recipe_candidates_forgotten(root, task, cid),
                    'steps': [dict(one) for one in (meta.get('steps') or [])
                              if isinstance(one, dict)]}
    return out


def tool_recipe_candidates_auto(scan: dict | None = None) -> list:
    """The `--auto` list: candidates run TOOL_RECIPE_CANDIDATE_AUTO_MIN+ times, not assembled,
    not dismissed. Resolvability is the saver's own check — it refuses an unresolvable chain and
    prints why, so `--auto` says what it skipped instead of silently dropping it.

    Search: auto save recipe candidates threshold, candidates for auto save

    Args:
        scan: a `tool_recipe_candidates_scan` result to filter (tests); None — scan the cache.

    Returns:
        list[dict]: the surviving candidate maps, most executed first.
    """
    if scan is None:
        scan = tool_recipe_candidates_scan()
    if scan.get('error'):
        return []
    rows = [c for c in scan.values()
            if not c['assembled'] and not c['dismissed']
            and c['count'] >= TOOL_RECIPE_CANDIDATE_AUTO_MIN]
    return sorted(rows, key=lambda c: -c['count'])


def _tool_recipe_candidates_answers() -> dict:
    """The kept machine-wide answers; an answer expires as a tool decision does."""
    from clacoto.tool_.tool_loop_answer import tool_loop_answer_keep_days  # noqa: PLC0415
    return tool_usage_decisions_store_state_load(
        str(tool_recipe_candidates_answers_path()), keep_days=tool_loop_answer_keep_days())


def _tool_recipe_candidates_model() -> dict:
    """The cached machine-wide model from `stats.json`, no TTL check; `{'error': …}` when absent.

    The saver reads the candidate metas regardless of the cache age — a candidate stays the same
    chain while the numbers ride along from the last refresh, and the saver refreshes the report
    right after acting.
    """
    from clacoto.clacoto.clacoto_stats_cache import clacoto_stats_cache_paths  # noqa: PLC0415
    path = clacoto_stats_cache_paths()[1]
    try:
        with open(path, encoding='utf-8') as handle:
            model = json.load(handle)
    except (OSError, ValueError):
        return {'error': f'the cached report is missing or unreadable: {path} — refresh it '
                         '(cct stats --refresh) and try again'}
    if not isinstance(model, dict):
        return {'error': f'the cached report is not a model: {path} — refresh it'}
    return model


def _tool_recipe_candidates_resolver(root_path: str, catalog: list | None) -> tuple:
    """`(roots, keymap, modmap)`: the search bases + run-key maps under a project root.

    The bases are the chain project's own tool roots (`.clacoto/tools/…`), the installed
    extensions and the shared layer — the same roots `tool_find`/`tool_recipe_save` see when run
    in that project. `keymap` maps a function key `<parent>.<fn>` to the real `path.py:fn` (the
    record's path relative to its base); `modmap` maps a module key `<parent>.<module>` to
    `{'where', 'subs', 'funcs'}` — everything the subcommand and main-function rules need. The
    passed layer catalog fills what the bases missed. Cached per root path.
    """
    key = str(root_path or '')
    if key in _CANDIDATE_RESOLVER_CACHE:
        return _CANDIDATE_RESOLVER_CACHE[key]
    from clacoto.project.project import clacoto_tool_dirs  # noqa: PLC0415
    from clacoto.tool_.tool_catalog import TOOL_CATALOG_FLOOR  # noqa: PLC0415
    from clacoto.tool_.tool_find import _roots  # noqa: PLC0415
    extra = [str(d) for d in clacoto_tool_dirs(key)] if key else []
    try:
        bases, _skipped = _roots(extra=extra)
    except Exception:  # noqa: BLE001 — an unresolvable root degrades to no bases, never a crash
        bases = []
    roots = [b['base'] for b in bases]
    keymap: dict = {}
    modmap: dict = {}

    def feed(records) -> None:
        for row in records or []:
            if row.get('kind') != 'func':
                continue
            where = str(row.get('where') or '')
            name = str(row.get('name') or '')
            if not where or not name:
                continue
            clean = TOOL_CATALOG_FLOOR.sub('', where)  # the key knows no layout floors
            parts = clean.split('/')
            ref = where + ':' + name
            # `<pkg>.<fn>` (nested too: `<pkg>.<subpkg>.<fn>`) — a function of a multi-function
            # module (`tool_/tool_.py:tool_stats`) or a module named after its function
            # (`deploy_/deploy_precheck.py:deploy_precheck`).
            keymap.setdefault('.'.join(parts[:-1] + [name]), ref)
            modkey = '.'.join(parts[:-1] + [parts[-1][:-3]])  # `logs_/logs_.py` -> `logs_.logs_`
            if modkey:
                entry = modmap.setdefault(modkey, {'where': where, 'subs': tuple(row.get('subs') or ()),
                                                    'funcs': []})
                # A catalog record says `cli` outright; a plain roots record says nothing — then a
                # public name is the CLI truth, the same the catalog would have concluded.
                entry['funcs'].append((name, bool(row.get('cli', not name.startswith('_')))))

    for b in bases:
        feed(b.get('records'))
    feed(catalog)
    _CANDIDATE_RESOLVER_CACHE[key] = (roots, keymap, modmap)
    return roots, keymap, modmap


def _tool_recipe_candidates_ref(tool_key: str, keymap: dict, modmap: dict) -> str:
    """One step key -> `path.py:fn` by the rules of `tool_recipe_candidates_resolve_refs`; '' — manual."""
    base, _, sub = tool_key.partition(' ')
    base, sub = base.strip(), sub.strip().replace('-', '_')
    ref = keymap.get(tool_key) or keymap.get(base)
    if ref:
        return ref
    entry = modmap.get(base) or modmap.get(tool_key)
    if not entry:
        return ''
    where, funcs = entry['where'], entry['funcs']
    stem = os.path.basename(where)[:-3] if where.endswith('.py') else os.path.basename(where)
    if sub:
        from clacoto.tool_.tool_catalog import tool_catalog_subcommand  # noqa: PLC0415
        for name, cli in funcs:  # the declared argparse subparsers of the module
            if cli and tool_catalog_subcommand(where, name, entry['subs']).replace('-', '_') == sub:
                return where + ':' + name
        for name, _cli in funcs:  # the fallback the layer names after the module: `<module>_<sub>`
            # a public function, whatever wires it — dispatch through a dict or a table is as
            # good as argparse; the journal says the subcommand ran, the name is the evidence
            if name.replace('-', '_') in (sub, f'{stem.rstrip("_")}_{sub}'):
                return where + ':' + name
        return ''
    stem_key = stem.replace('-', '_').rstrip('_')
    cli_funcs = [name for name, cli in funcs if cli]
    for name in cli_funcs:  # the function named after the module itself
        if name.replace('-', '_').rstrip('_') == stem_key:
            return where + ':' + name
    if len(cli_funcs) == 1:  # the module's CLI is that one function
        return where + ':' + cli_funcs[0]
    public = [name for name, _cli in funcs]
    if len(public) == 1:     # the module's one public function, as the catalog knows it
        return where + ':' + public[0]
    return ''


def _humanize(fn: str) -> str:
    """A readable step label from a function name: underscores become spaces."""
    return str(fn or '').replace('_', ' ').strip()
