"""
Tool decisions: one report that weighs every signal together — what to create, reword, fix, retire.

The retrospective and `cct usage` are one system here. The weak-search clusters
(`tool_usage_weak`), the run journal's crashes, the inventory's untouched tools and the
signals contributed by other plugins (`usage_signals` extension hook) are folded into a
single ranked list of **decisions**, each with a stable id, a weight, evidence grouped by
source, the nearest existing tools and — for a new tool — a suggested name and place.

Four kinds, each a different remedy:

* `create` — a weak-search cluster of class "no tool", or a contributed signal
  (`searched_not_found`, `hand_written`, `gate_block`, `suggestion`, a `time_sink`'s lost
  minutes): there is no tool for the intent, write one;
* `improve_description` — a weak cluster of class "described with other words", or a tool
  the search shows but nobody runs: fix the docstring / "Search:" line, not a new tool;
* `fix` — a tool that crashes (return code outside 0/1/2 — a traceback or a signal):
  counts, distinct days, the last error line when a contributed signal carries it;
* `remove_merge` — a tool never shown and never run over a long window (default 60 days);
  a tool younger than the window (its first git commit date, or the file mtime when
  untracked) is not a candidate until it is older than `remove_days` — "never" needs a
  window longer than the tool's own life:
  low priority, only listed.

The weight is a configurable formula over occurrences, distinct sessions, distinct
projects, recency and the minutes lost to contributed `time_sink`s. Decisions are settled
on the machine (`~/.cache/clacoto/usage/decisions.json`, outside any repo):
`cct usage --decide <id> accept|reject|later|done [--note]`. A rejected decision never returns;
a `later` one resurfaces after 7 days or when its weight grows by half; an accepted one
prints a ready task text and leaves the active list. An accepted `create` is marked done
when a tool of the suggested name appears; an accepted `improve`/`fix` whose evidence went
quiet after the settle time is shown as **ready to close** (suggest `done`); a shown-but-never-run
improve whose tool ran after the settle resolves entirely (the absence claim is no longer true).
`done` is the terminal settlement (`--note 'commit …'`). A settled decision RE-OPENS only on evidence that
arrived AFTER its settle time — new crashes of that tool after the fix, new weak searches of
that intent after the description change; older journal events no longer feed it. Settled ids
are stable; a legacy state file is migrated in place on the next write (a `.bak` backup first).

The journal is read-only here; only `--decide` writes the state file. `--json` emits the
versioned whole-report contract, `--pending` a cheap one-line summary for a hook. Synthetic
records (bench probes, DSH card searches — `tool_usage_event_live`) are not evidence;
`with_synthetic=True` keeps them.

    python3 -m tool_.tool_usage --decisions [--json] [--all-projects] [--with-synthetic]
    python3 -m tool_.tool_usage --decide <id> accept|reject|later|done [--note …]
    python3 -m tool_.tool_usage --pending

Search: tool decisions; create improve fix remove; missing tool candidates; usage signals; retrospective tool report.
"""
import ast
import hashlib
import json
import os
import re
import subprocess
import time
from collections import Counter
from pathlib import Path

from clacoto.tool_.tool_usage import (TOOL_USAGE_WINDOW_MIN, tool_usage_event_live,
                                      tool_usage_is_crash, tool_usage_name_key, tool_usage_short_map)

# The whole-report JSON contract version: a reader checks it before trusting the fields.
TOOL_USAGE_DECISIONS_VERSION = 1
# The contributed-signal schema version (`usage_signals` hook records).
TOOL_USAGE_SIGNALS_VERSION = 1
# Decision kinds: the remedy is in the name.
TOOL_USAGE_DECISION_CREATE = 'create'
TOOL_USAGE_DECISION_IMPROVE = 'improve_description'
TOOL_USAGE_DECISION_FIX = 'fix'
TOOL_USAGE_DECISION_REMOVE = 'remove_merge'
# A tool never shown and never run over this many days is a retire candidate (low priority).
TOOL_USAGE_DECISIONS_REMOVE_DAYS = 60
# A `later` decision resurfaces after this many days…
TOOL_USAGE_DECISIONS_LATER_DAYS = 7
# …or as soon as its weight grows to this multiple of the weight at the deferral.
TOOL_USAGE_DECISIONS_LATER_GROWTH = 1.5
# Recency half-life in days (shared shape with the weak-cluster rank).
TOOL_USAGE_DECISIONS_HALF_LIFE = 14.0
# The weight formula's knobs (overridable via the `weights` argument / --weights JSON):
#   weight = occurrences × max(sessions,1) × (1 + project_bonus×max(projects-1,0))
#            × 2^(-age_days/half_life)  +  minutes_weight × minutes_lost
TOOL_USAGE_DECISIONS_WEIGHTS = {'half_life': TOOL_USAGE_DECISIONS_HALF_LIFE,
                                'project_bonus': 0.5, 'minutes_weight': 0.1}
# The machine-wide state file (outside any repo) and the cheap pending cache.
TOOL_USAGE_DECISIONS_STATE = Path.home() / '.cache' / 'clacoto' / 'usage' / 'decisions.json'
TOOL_USAGE_DECISIONS_PENDING = Path.home() / '.cache' / 'clacoto' / 'usage' / 'pending.json'
# The state-file schema: 2 — the settle-time lifecycle (accept/done leave the active list,
# re-open only on post-settle evidence). The reserved `_schema` key carries it; a legacy file
# (schema 1: a bare id map) is migrated on the next write, backed up to `<name>.bak` first.
TOOL_USAGE_DECISIONS_STATE_SCHEMA = 2
TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY = '_schema'
# The settle actions: accept — the work is taken; done — the work is finished (terminal).
TOOL_USAGE_DECISIONS_SETTLE_ACTIONS = ('accept', 'done')
# The extension hook that contributes signals, and the family it lives in.
TOOL_USAGE_SIGNALS_HOOK = 'usage_signals'
# The signal kinds a plugin may contribute; `time_sink` carries `minutes`, the rest an intent.
TOOL_USAGE_SIGNAL_KINDS = ('searched_not_found', 'hand_written', 'gate_block', 'time_sink', 'suggestion')
# Kinds that count toward the cheap "new decisions" pending line (remove is only listed).
TOOL_USAGE_DECISIONS_PENDING_KINDS = (TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_IMPROVE,
                                      TOOL_USAGE_DECISION_FIX)
# How many nearest tools to attach, and how many decisions the default short list shows.
TOOL_USAGE_DECISIONS_NEAREST = 3
TOOL_USAGE_DECISIONS_TOP = 5
# The weak-cluster grouping threshold used when the caller gives none (matches tool_usage_weak).
TOOL_USAGE_DECISIONS_JACCARD = 0.6
# "Never run" is a claim about the tracking window: with fewer distinct days the journal covers
# than this it is too young to prove absence — a migration split the history and one busy day
# proves nothing (a tool shown once and not yet run is not a decision, it is a snapshot). The gate
# guards both absence claims: shown-not-run (improve) and never-shown-never-run (remove).
TOOL_USAGE_DECISIONS_IDLE_MIN_DAYS = 3
# ── Noise filters (derived from the live journal, see docs/project_tools.md §13.3.1) ──
# A create/improve query must fold to at least this many concept tokens to be a real intent.
# The journal's weak-query token histogram (189 weak searches, 2026-12-02…13) puts every junk
# probe at 0–1 tokens ('...', 'db', a CJK-only probe, a lone Russian verb, 'a', 'b') and real
# intents at 3+; the 2-token band is sparse and borderline. Below 2 — junk (too short /
# punctuation only / a lone tool or package name), not a missing-tool decision.
TOOL_USAGE_DECISIONS_MIN_TOKENS = 2
# Generic words that appear in tool names/summaries but carry no project-domain signal: a query
# whose only overlap with the inventory is one of these is not about this project's tools. The
# set is the words observed to produce false affinity in the 2026-12-06…07 code-map / bench noise:
# a mermaid-node-color query matched only via 'page', an open-file query via 'file'/'open', a
# syntax-highlight query via 'token'/'once', a show-the-code-logic query via 'log', and a
# module-wrapper query via 'local'/'modul'.
TOOL_USAGE_DECISIONS_GENERIC_WORDS = frozenset(
    {'page', 'file', 'open', 'log', 'token', 'once', 'local', 'modul'})
# A shown-but-never-run tool is a rare alternative, not a description defect, when its package
# siblings convert shows to runs at this ratio or better (runs ≥ ratio × shows). Derived from the
# journal: release_ siblings run 166 / shown 134 = 1.24 (healthy → release_branch suppressed),
# deposit_ siblings run 22 / shown 97 = 0.23 (under-run → kept). A tool may also declare itself
# rare by design (`Rare: …` in its docstring) and is then never flagged shown-but-never-run.
TOOL_USAGE_DECISIONS_SIBLING_RATIO = 1.0
# Modules that are not tools to be searched or run: a bench / test / fixture is never a remove
# candidate (and never a shown-but-never-run improve). Matched on the underscore words of the
# module's short name (so `latest_news` is not mistaken for a `test_` module).
TOOL_USAGE_DECISIONS_NON_TOOL_WORDS = frozenset({'bench', 'test', 'tests', 'fixture', 'fixtures'})
# Action verbs (docs/code_rules.md §1): a file name carries only objects, so a suggested name
# drops these and keeps the object chain. Grounded in the code_rules action examples.
TOOL_USAGE_DECISIONS_ACTION_WORDS = frozenset(
    {'get', 'set', 'copy', 'save', 'write', 'open', 'run', 'check', 'apply', 'up', 'create',
     'send', 'rotate', 'sign', 'make', 'build', 'draw', 'render', 'add', 'remove', 'delete',
     'move', 'read', 'find', 'show', 'compare', 'convert', 'generate', 'update', 'merge',
     'push', 'pull', 'tag', 'release', 'deploy', 'wait', 'clean', 'purge', 'scan', 'watch',
     'trace', 'mask', 'record', 'query', 'align', 'fix', 'rollout', 'count', 'capture'})


def tool_usage_signals() -> list:
    """Contributed signals from every `claude_hook_ext_*` module that defines `usage_signals`.

    Search: contributed signals from hook ext modules, usage signals from extensions, gather usage signal contributions

    The harness extension mechanism (`claude_plugin_ext`) walks `sys.path`; a plugin that
    wants to contribute lies a floor on the path and defines `usage_signals() -> list`.
    No extension — an empty list, nothing contributed. Each record is normalized to the
    versioned schema (see `docs/project_tools.md` §13); a malformed record is dropped, a
    module that throws is skipped by the caller — an extension never knocks the report down.

    Returns:
        list: normalized signal dicts `{source, ts, session, project, kind, what, minutes,
        card, note, version}`; `what` is the intent text (query/what), `minutes` a float.
    """
    try:
        from claude_plugin import claude_plugin_ext
    except ImportError:
        return []                       # no harness plugin package — nothing contributed
    out = []
    for batch in claude_plugin_ext.claude_plugin_ext_call(
            claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, TOOL_USAGE_SIGNALS_HOOK):
        if not isinstance(batch, (list, tuple)):
            continue
        for record in batch:
            normalized = _signal_normalize(record)
            if normalized is not None:
                out.append(normalized)
    return out


def tool_usage_decisions(events: list, inventory: list | None = None, signals: list | None = None,
                         state: dict | None = None, now: float | None = None,
                         jaccard: float | None = None, remove_days: int = TOOL_USAGE_DECISIONS_REMOVE_DAYS,
                         days: int = 0, scope: str = 'project', weights: dict | None = None,
                         search=None, light: bool = False, with_synthetic: bool = False) -> dict:
    """The unified tool-decisions report: every signal weighed together, ranked, settled.

    Args:
        events: journal events (`tool_usage_load`), all kinds.
        inventory: `[{'module', 'summary'}]` — the project's tools; without it the
            shown-not-run and retire decisions are skipped (no listing to judge).
        signals: contributed signals (`tool_usage_signals`); empty — journal only.
        state: the settled-decisions state (`tool_usage_decisions_state_load`); empty — all new.
        now: unix time the recency is measured against; empty — the current time.
        jaccard: the weak-cluster grouping threshold; empty — the default.
        remove_days: the never-shown-never-run window for a retire candidate.
        days: the window the events were loaded for (0 — all time); a retire candidate needs
            `days == 0` or `days >= remove_days` (a shorter window cannot prove "never").
        scope: `'project'` or `'all-projects'` — metadata for the contract.
        weights: overrides for the weight formula knobs (`half_life`, `project_bonus`,
            `minutes_weight`).
        search: `search(query, limit) -> [hit]` for the nearest-tools lookup; empty — the
            layer's `tool_find`. Ignored when `light`.
        light: skip the expensive nearest-tools lookup and name suggestion (the default
            short list and `--pending` use this).
        with_synthetic: keep synthetic records (bench probes, DSH card searches) as evidence;
            by default they are dropped (`tool_usage_event_live`, also for old unmarked records).

    Returns:
        dict: the versioned report `{version, generated, days, scope, jaccard, remove_days,
        weights, finds, counts, decisions, ready_to_close, settled}`. `decisions` — active rows
        (status `new`, including re-opened settled ones; rejected, hidden `later` and settled
        rows dropped), each `{id, kind, key, title, status, weight, occurrences, sessions,
        projects, days, first_t, last_t, first, last, minutes, evidence, nearest, suggest}`.
        `ready_to_close` — accepted improve/fix rows quiet since their settle time (suggest
        `done`); `settled` — accepted (create awaiting its tool) and done rows. A settled row
        carries `settled_t`/`settled`/`settle_note`; a re-opened row carries `reopened: True`
        and only post-settle evidence.
    """
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_clusters

    now = time.time() if now is None else now
    weights = {**TOOL_USAGE_DECISIONS_WEIGHTS, **(weights or {})}
    threshold = TOOL_USAGE_DECISIONS_JACCARD if jaccard is None else jaccard
    signals = [s for s in (_signal_normalize(x) for x in (signals or [])) if s is not None]
    state = state or {}
    # Rule 1 — synthetic events are not evidence: drop bench / A-B probes marked at the source
    # and DSH card searches (also old unmarked records, judged by the record-decidable rules).
    # A session-less event is not blanket-dropped (real intents sometimes lack a session id);
    # the probe-like ones fall to the junk filter and the topic gate below.
    if not with_synthetic:
        events = [e for e in events if tool_usage_event_live(e)]
    vocab = _inventory_vocab(inventory) if inventory else None
    # One key per tool in the shown-vs-run join: the journal carries `clacoto.`-prefixed layer
    # names and short stems too; unnormalized they split one tool into several "never run" rows.
    short_map = tool_usage_short_map(inventory)
    runs_at = [(e.get('t', 0), tool_usage_name_key(e.get('name', ''), short_map))
               for e in events if e.get('kind') == 'run']
    weak = [e for e in events if e.get('kind') == 'find' and e.get('weak')]
    clusters = tool_usage_weak_clusters(weak, runs_at, jaccard=threshold, now=now)

    decisions: list[dict] = []
    by_key: dict[str, dict] = {}
    for cluster in clusters:
        query = cluster['examples'][0] if cluster['examples'] else cluster['key']
        if _junk_query(query):                       # too short / punctuation / a lone name
            continue
        if vocab is not None and not _topic_affinity(query, vocab):
            continue                                 # not about this project's tools
        kind = (TOOL_USAGE_DECISION_CREATE if cluster['class'] == 'no_tool'
                else TOOL_USAGE_DECISION_IMPROVE)
        decision = _cluster_decision(cluster, kind, now, weights)
        decisions.append(decision)
        by_key.setdefault(decision['key'], decision)
    _merge_signals(decisions, by_key, signals, now, weights, threshold, vocab,
                   meaning=not light)
    decisions.extend(_crash_decisions(events, signals, now, weights, inventory, short_map))
    if inventory:
        decisions.extend(_idle_decisions(events, inventory, by_key, days, remove_days, now,
                                         weights, short_map))
    decisions.extend(_memory_decisions(now, weights, light, inventory))
    _apply_state(decisions, state, now, inventory, events, signals, weights, threshold, short_map)
    if not light:
        for decision in decisions:
            if decision['status'] != 'new':
                continue                         # settled rows need no expensive lookup
            if decision['kind'] in (TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_IMPROVE):
                decision['nearest'] = _nearest_tools(decision.get('query', ''), search)
            if decision['kind'] == TOOL_USAGE_DECISION_CREATE and not decision.get('suggest'):
                decision['suggest'] = _suggest_name_place(decision.get('query', ''),
                                                          decision['projects'])
    rank = lambda d: (-d['weight'], _kind_order(d['kind']), -d['last_t'], d['key'])  # noqa: E731
    active = sorted((d for d in decisions if d['status'] == 'new'), key=rank)
    ready = sorted((d for d in decisions if d['status'] == 'ready_to_close'), key=rank)
    settled = sorted((d for d in decisions if d['status'] in ('accepted', 'done')), key=rank)
    counts = _counts(active)
    counts['ready_to_close'] = len(ready)
    counts['accepted'] = sum(1 for d in settled if d['status'] == 'accepted')
    counts['done'] = sum(1 for d in settled if d['status'] == 'done')
    counts['settled'] = len(settled)
    finds = [e for e in events if e.get('kind') == 'find']
    # `days` in the contract is the window the events were loaded for; with no window asked (0 —
    # all time) it reports the span the journal actually covers, not a bare zero.
    return {'version': TOOL_USAGE_DECISIONS_VERSION, 'generated': int(now),
            'days': days or _days_span(events),
            'scope': scope, 'jaccard': threshold,
            'remove_days': remove_days, 'weights': weights,
            'finds': {'total': len(finds), 'weak': sum(1 for e in finds if e.get('weak')),
                      'zero': sum(1 for e in finds if not e.get('hits'))},
            'counts': counts, 'decisions': active,
            'ready_to_close': ready, 'settled': settled}


def tool_usage_decisions_state_path() -> Path:
    """The machine-wide state file; `TOOL_USAGE_DECISIONS_STATE` overrides the default.

    Search: machine wide state file path, decisions state location with override, where usage decisions state lives
    """
    return Path(os.environ.get('TOOL_USAGE_DECISIONS_STATE') or TOOL_USAGE_DECISIONS_STATE)


def tool_usage_decisions_state_load(path: str = '') -> dict:
    """The settled-decisions state `{id: {action, note, ts, weight, name, done}}`; empty when absent.

    A legacy file (schema 1, no `_schema` key) is returned as it is — the fields the lifecycle
    needs (`action`, `ts`) are already there; the migration to schema 2 happens on the next
    write (`tool_usage_decisions_state_save`), never on a read.

    Search: load the decisions state, read settled tool decisions, the decisions state file.
    """
    target = Path(path) if path else tool_usage_decisions_state_path()
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def tool_usage_decisions_migrate_state(state: dict) -> dict:
    """A settled-decisions state normalized to the current schema; ids and actions kept.

    Every entry gains the full field set (`action, note, ts, weight, name, done`); an `accept`
    stays `accept`, a `done` carries `done: True`, nothing is dropped. The reserved `_schema`
    key marks the version — it is never a decision id (ids are 12-hex hashes). A malformed
    entry is kept as it is: a migration must not lose a settlement it cannot parse.

    Search: migrate the decisions state, normalize the legacy decision schema, keep decision ids.
    """
    out = {key: value for key, value in (state or {}).items()
           if key != TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY}
    for key, entry in out.items():
        if not isinstance(entry, dict):
            continue
        action = str(entry.get('action') or '')
        try:
            ts = int(entry.get('ts') or 0)
        except (TypeError, ValueError):
            ts = 0
        try:
            weight = float(entry.get('weight') or 0)
        except (TypeError, ValueError):
            weight = 0.0
        out[key] = {'action': action, 'note': str(entry.get('note') or ''), 'ts': ts,
                    'weight': weight, 'name': str(entry.get('name') or ''),
                    'done': bool(entry.get('done')) or action == 'done'}
    out[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] = TOOL_USAGE_DECISIONS_STATE_SCHEMA
    return out


def tool_usage_decisions_state_save(state: dict, path: str = '') -> bool:
    """Write the state file (0600, outside any repo); never throws. True — written.

    The state is migrated to the current schema first. A legacy file on disk is backed up to
    `<name>.bak` before the rewrite (once — the backup keeps the pre-migration original);
    ids, actions and notes survive the migration unchanged.

    Search: save the decisions state, write settled decisions, back up the legacy state file.
    """
    target = Path(path) if path else tool_usage_decisions_state_path()
    state = tool_usage_decisions_migrate_state(state)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            raw = target.read_text(encoding='utf-8')
            try:
                old = json.loads(raw)
            except ValueError:
                old = None
            if not (isinstance(old, dict)
                    and old.get(TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY) == TOOL_USAGE_DECISIONS_STATE_SCHEMA):
                backup = target.with_name(target.name + '.bak')
                backup.write_text(raw, encoding='utf-8')
                os.chmod(backup, 0o600)
        target.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
        os.chmod(target, 0o600)
        return True
    except (OSError, TypeError, ValueError):
        return False


def tool_usage_decisions_decide(decision_id: str, action: str, note: str = '', path: str = '',
                                report: dict | None = None, now: float | None = None) -> dict:
    """Settle one decision: `accept`, `reject`, `later` or `done`; persists the state.

    `accept` also returns the ready task text (`tool_usage_decisions_task`) for the decision
    found in `report` (build it with `light=False` so the name and nearest tools are present).
    `done` is the terminal settlement — the work is finished (`--note 'commit …'`); it works
    on a ready-to-close or settled row, and even on an id that left the current report's
    window entirely, as long as the state file knows it. A settled decision re-opens only on
    evidence that arrived after its settle time (`_apply_state`).

    Args:
        decision_id: the stable decision id.
        action: `accept` | `reject` | `later` | `done`.
        note: a free note kept with the settlement.
        path: a custom state file; empty — the machine-wide one.
        report: the decisions report to look the decision up in (active, ready-to-close and
            settled rows are all searched).
        now: the settlement time; empty — the report's `generated` time, else the current time
            (the same reference the report's recency uses, so a deferral ages consistently).

    Returns:
        dict: `{ok, id, action, task, state}`; `ok` False on an unknown action or id, `task`
        the English task text on accept (empty otherwise).

    Search: settle a tool decision, accept reject later done a tool, mark a decision done.
    """
    if action not in ('accept', 'reject', 'later', 'done'):
        return {'ok': False, 'id': decision_id, 'action': action,
                'task': '', 'error': 'action must be accept, reject, later or done'}
    report = report or {}
    pool = (list(report.get('decisions', [])) + list(report.get('ready_to_close', []))
            + list(report.get('settled', [])))
    decision = next((d for d in pool if d['id'] == decision_id), None)
    stamp = int(now if now is not None else report.get('generated') or time.time())
    state = tool_usage_decisions_state_load(path)
    if decision is None:
        prior = state.get(decision_id)
        if action == 'done' and isinstance(prior, dict):
            # The evidence aged out of the report window, but the settlement is known: close it.
            state[decision_id] = {'action': 'done', 'note': note, 'ts': stamp,
                                  'weight': prior.get('weight', 0), 'name': prior.get('name', ''),
                                  'done': True}
            tool_usage_decisions_state_save(state, path)
            return {'ok': True, 'id': decision_id, 'action': action, 'task': '', 'state': state}
        return {'ok': False, 'id': decision_id, 'action': action,
                'task': '', 'error': 'no such decision in the current report'}
    prior = state.get(decision_id) if isinstance(state.get(decision_id), dict) else {}
    name = (decision.get('suggest') or {}).get('name', '') or prior.get('name', '')
    state[decision_id] = {'action': action, 'note': note, 'ts': stamp,
                          'weight': decision['weight'], 'name': name, 'done': action == 'done'}
    tool_usage_decisions_state_save(state, path)
    task = tool_usage_decisions_task(decision) if action == 'accept' else ''
    return {'ok': True, 'id': decision_id, 'action': action, 'task': task, 'state': state}


def tool_usage_decisions_task(decision: dict) -> str:
    """A ready English task text for a subagent: name, place, nearest tools, evidence, layer rules.

    Search: the ready task text for a tool decision, a subagent task for a new tool, name place nearest tools.
    """
    suggest = decision.get('suggest') or {}
    name = suggest.get('name') or decision['key']
    place = suggest.get('place') or 'the project tools or the shared layer (see docs/naming_rules.md)'
    lines = [f"Task: {decision['kind']} — {decision.get('title') or decision['key']}",
             f"Decision id: {decision['id']}  (weight {decision['weight']})",
             f"Suggested name: {name}", f"Suggested place: {place}",
             f"Scope: {suggest.get('scope', 'project')} — naming rules: docs/naming_rules.md "
             "(project packages keep the trailing underscore; the layer keeps it when in doubt)."]
    nearest = decision.get('nearest') or []
    if nearest:
        lines.append('Nearest existing tools (check before writing — reuse if one fits):')
        lines += [f"  - {t['key']}: {t['summary']}" for t in nearest]
    lines.append('Evidence:')
    lines += [f'  {line}' for line in _evidence_lines(decision)]
    memory = decision.get('memory') or {}
    if memory.get('source') == 'other-tool' and decision.get('search_words'):
        lines += ['', 'Search-line improvement (apply with one command):',
                  f"  tool: {decision.get('module')}",
                  f"  add to its Search: line: {', '.join(decision['search_words'])}",
                  f"  apply: cct usage --apply {decision['id']}  (edits the Search line, runs the probe",
                  '         check; when the tool ranks confident the learned record turns redundant and fades)']
    elif memory.get('source') == 'avoid':
        lines += ['', 'Clarify the wrongly offered tool:',
                  f"  {decision.get('module')} was offered for this intent but not used.",
                  '  Narrow its Search line / summary so it stops matching this intent; the ranking already',
                  '  demotes it for this intent through the learned Avoid penalty (it is never hidden).']
    elif memory.get('source') in ('own-code', 'shell') and decision['kind'] == TOOL_USAGE_DECISION_CREATE:
        item = ((decision.get('evidence') or {}).get('memory') or [{}])[0]
        lines += ['', 'Draft task from the learned outcome (Do/Look):']
        lines += [f'  Do: {step}' for step in item.get('do') or []]
        lines += [f'  Look: {ref}' for ref in item.get('look') or []]
    lines += ['', 'Layer rules (docs/code_rules.md):',
              '  - encapsulate the logic in one module; no smeared duplicates;',
              '  - a test next to the code (NAME_test.py) on synthetic data;',
              '  - a "Search:" line in the docstring so the intent is findable;',
              '  - public functions above private ones; the __main__ guard last;',
              f'  - verify `cct find "{decision.get("title") or name}"` returns the new tool.']
    return '\n'.join(lines)


def tool_usage_decisions_format(report: dict, top: int | None = None) -> str:
    """The full decisions report in words: active decisions, ready-to-close and settled rows.

    Search: print the decisions report, format tool decisions in words, active and settled rows.
    """
    decisions = report.get('decisions', [])
    counts = report.get('counts', {})
    head = (f"Tool decisions: {counts.get('active', len(decisions))} active "
            f"(create {counts.get('create', 0)}, improve {counts.get('improve_description', 0)}, "
            f"fix {counts.get('fix', 0)}, remove {counts.get('remove_merge', 0)}); "
            f"{counts.get('new', 0)} new")
    if counts.get('ready_to_close'):
        head += f"; {counts['ready_to_close']} ready to close"
    if counts.get('settled'):
        head += f"; {counts['settled']} settled ({counts.get('done', 0)} done)"
    lines = [head + ':']
    if not decisions:
        lines.append('  none — no signal in the window')
    shown = decisions[:top] if top else decisions
    for decision in shown:
        lines.append('')
        status = '  [reopened]' if decision.get('reopened') else ''
        lines.append(f"  {decision['id']}  {decision['kind']}  weight {decision['weight']}{status}")
        lines.append(f"    {decision.get('title') or decision['key']}")
        lines.append(f"    occurrences {decision['occurrences']}, sessions {decision['sessions']}, "
                     f"projects {decision['projects']}, days {decision['days']}, "
                     f"last {decision['last']}" + (f", minutes lost {decision['minutes']}"
                                                   if decision['minutes'] else ''))
        if decision.get('suggest'):
            lines.append(f"    suggest: {decision['suggest']['name']} → {decision['suggest']['place']}")
        for nearest in decision.get('nearest') or []:
            lines.append(f"    nearest: {nearest['key']} — {nearest['summary']}")
        lines += [f'    evidence: {line}' for line in _evidence_lines(decision)]
    ready = report.get('ready_to_close', [])
    if ready:
        lines += ['', 'Ready to close — accepted, no new evidence since the settle time '
                      '(close: `cct usage --decide <id> done --note "commit …"`):']
        for decision in ready:
            lines.append(f"  {decision['id']}  {decision['kind']}  settled {decision.get('settled', '?')}"
                         f"  {decision.get('title') or decision['key']}")
    settled = report.get('settled', [])
    if settled:
        lines += ['', f"Settled: {counts.get('accepted', 0)} accepted, {counts.get('done', 0)} done "
                      '(left the active list; re-open only on evidence after the settle time):']
        for decision in settled:
            note = f"  note: {_trim(decision['settle_note'], 60)}" if decision.get('settle_note') else ''
            lines.append(f"  {decision['id']}  {decision['kind']}  [{decision['status']}]"
                         f"  settled {decision.get('settled', '?')}"
                         f"  {decision.get('title') or decision['key']}{note}")
    return '\n'.join(lines)


def tool_usage_decisions_top(report: dict, top: int = TOOL_USAGE_DECISIONS_TOP) -> str:
    """The short top list for the default `cct usage` output: one line per active decision.

    Search: short tool decisions list, cct usage top lines, one line per active decision.
    """
    decisions = report.get('decisions', [])
    ready = report.get('counts', {}).get('ready_to_close', 0)
    lines = []
    if decisions:
        lines.append(f'Tool decisions (top {min(top, len(decisions))}, full — `--decisions`):')
        for decision in decisions[:top]:
            status = ' [reopened]' if decision.get('reopened') else ''
            title = _trim(decision.get('title') or decision['key'], 48)
            lines.append(f"  {decision['id']}  {decision['kind']:<18} w={decision['weight']:<6}{status}  {title}")
    if ready:
        lines.append(f'{ready} accepted decisions ready to close — `--decisions` lists them, '
                     '`--decide <id> done` closes one')
    return '\n'.join(lines) if lines else 'Tool decisions: none new'


def tool_usage_decisions_pending(events: list, inventory: list | None = None, signals: list | None = None,
                                 state: dict | None = None, days: int = 0, scope: str = 'project',
                                 jaccard: float | None = None, cache: bool = True,
                                 journal_mtime: float | None = None,
                                 with_synthetic: bool = False) -> str:
    """The cheap one-line summary for a hook: "N new tool decisions (create X, improve Y, fix Z)".

    Light decisions (no nearest-tools lookup, no name suggestion), cached keyed by the
    journal and state mtimes so a repeat call is a file read. Exit code is always 0.

    Search: pending tool decisions count, the hook decisions summary, N new tool decisions.
    """
    state = state if state is not None else tool_usage_decisions_state_load()
    key = _pending_key(journal_mtime, days, scope, jaccard, with_synthetic)
    if cache:
        cached = _pending_cache_read(key)
        if cached is not None:
            return cached
    report = tool_usage_decisions(events, inventory, signals, state, days=days, scope=scope,
                                  jaccard=jaccard, light=True, with_synthetic=with_synthetic)
    counts = report['counts']
    line = (f"{counts.get('new', 0)} new tool decisions "
            f"(create {counts.get('new_create', 0)}, improve {counts.get('new_improve_description', 0)}, "
            f"fix {counts.get('new_fix', 0)})")
    if cache:
        _pending_cache_write(key, line)
    return line


def tool_usage_decisions_sections() -> dict:
    """What this tile contributes to the usage table: the tool-decisions report and the finder.

    Search: decisions report section provider, usage hub reads the decisions report, the findability
    probe finder.

    `probe` carries the layer's own finder: `tool_usage.tool_usage_catalog_probe` asks which catalog
    tools the search cannot surface, and the search is this tile's business too (`_nearest_tools`
    resolves it the same way) — the hub, which sits below the search floor, must not name it.
    Contributing here is the contract of `usage_signals` (`docs/ecosystem.md` §3.3) turned one
    floor inward: the hub reads the table `tool_usage_sections` collects, it imports no tile.
    """
    def _finder(query: str, limit: int, root=None, roots=()):
        from clacoto.tool_.tool_find import tool_find
        return tool_find(query, limit=limit, root=root, roots=list(roots or []))

    return {'decisions': {'report': tool_usage_decisions, 'decide': tool_usage_decisions_decide,
                          'format': tool_usage_decisions_format,
                          'pending': tool_usage_decisions_pending, 'top': tool_usage_decisions_top,
                          'signals': tool_usage_signals,
                          'state_load': tool_usage_decisions_state_load,
                          'suggest_name': _suggest_name_place},
            'probe': {'find': _finder}}


# ── implementation details ──


def _kind_order(kind: str) -> int:
    return {TOOL_USAGE_DECISION_CREATE: 0, TOOL_USAGE_DECISION_IMPROVE: 1,
            TOOL_USAGE_DECISION_FIX: 2, TOOL_USAGE_DECISION_REMOVE: 3}.get(kind, 9)


def _decision_id(kind: str, key: str) -> str:
    """Stable id: a short hash of kind + normalized key — the same intent keeps its id across runs."""
    return hashlib.sha1(f'{kind}:{key}'.encode('utf-8')).hexdigest()[:12]


def _jaccard(left: frozenset, right: frozenset) -> float:
    """Token overlap |intersection| / |union|; two empty sets do not meet here (raw text decides)."""
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _recency(last_t: float, now: float, half_life: float) -> float:
    age_days = max(0.0, (now - last_t) / 86400)
    return 2 ** (-age_days / half_life) if half_life > 0 else 1.0


def _weight(occurrences: int, sessions: int, projects: int, last_t: float, minutes: float,
            now: float, weights: dict) -> float:
    base = occurrences * max(sessions, 1) * (1 + weights['project_bonus'] * max(projects - 1, 0))
    return round(base * _recency(last_t, now, weights['half_life'])
                 + weights['minutes_weight'] * minutes, 2)


def _cluster_decision(cluster: dict, kind: str, now: float, weights: dict) -> dict:
    query = cluster['examples'][0] if cluster['examples'] else cluster['key']
    projects = len(cluster['projects'])
    return {'id': _decision_id(kind, cluster['key']), 'kind': kind, 'key': cluster['key'],
            'title': query, 'query': query, 'status': 'new',
            'occurrences': cluster['count'], 'sessions': cluster['sessions'],
            'projects': projects, 'days': cluster['days'],
            'first_t': cluster['first_t'], 'last_t': cluster['last_t'],
            'first': cluster['first'], 'last': cluster['last'], 'minutes': 0.0,
            'weight': _weight(cluster['count'], cluster['sessions'], projects,
                              cluster['last_t'], 0.0, now, weights),
            'evidence': {'search_journal': [{'count': cluster['count'], 'examples': cluster['examples'],
                                             'sessions': cluster['sessions'], 'projects': cluster['projects'],
                                             'first': cluster['first'], 'last': cluster['last'],
                                             'best': cluster['best'], 'followed': cluster['followed']}]},
            'nearest': [], 'suggest': {}}


def _merge_signals(decisions: list, by_key: dict, signals: list, now: float, weights: dict,
                   jaccard: float, vocab: set | None = None, meaning: bool = True) -> None:
    """Fold contributed signals into CREATE decisions by intent overlap (create when absent).

    A signal joins the CREATE decision whose token set overlaps it most (Jaccard, the same
    threshold the weak clusters use), so "fax to email" folds into the "send a fax to email"
    cluster instead of standing apart; a `time_sink` adds its lost minutes, the other kinds
    add an occurrence. No close decision — a new CREATE candidate keyed by the signal. A junk
    intent is dropped; a new candidate must be about this project's tools when an inventory
    is present (the same topic gate the weak clusters pass).

    `meaning` (tool-loop card 2) adds the second look the outcome memory uses: when the token
    overlap finds no home, `outcome_match_best` — the ONE embedding matcher shared with
    `tool_find_memory`, threshold `memory.similarity` — folds a signal phrased in different
    words into the nearest CREATE row by meaning. The cheap pending path runs it off.
    """
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    for signal in signals:
        what = signal.get('what') or signal.get('note') or ''
        if _junk_query(what):
            continue
        tokens = tool_usage_weak_tokens(what)
        raw = ' '.join(str(what or '').split()).casefold()
        decision, best_sim = None, -1.0
        for candidate in decisions:
            if candidate['kind'] != TOOL_USAGE_DECISION_CREATE:
                continue
            ckey = candidate['key']
            if tokens and not ckey.startswith('raw:'):
                sim = _jaccard(tokens, frozenset(ckey.split()))
            elif not tokens and ckey.startswith('raw:'):
                sim = 1.0 if raw == ckey[4:] else 0.0
            else:
                sim = 0.0
            if sim >= jaccard and sim > best_sim:
                decision, best_sim = candidate, sim
        if decision is None and meaning:
            # one need in different words: the shared meaning matcher of the outcome memory
            from clacoto.tool_.outcome.outcome_match import outcome_match_best
            hit = outcome_match_best(what, [(one['id'], one.get('title') or one.get('query') or '')
                                            for one in decisions
                                            if one['kind'] == TOOL_USAGE_DECISION_CREATE])
            if hit:
                decision = next(one for one in decisions if one['id'] == hit['key'])
        if decision is None:
            if vocab is not None and not _topic_affinity(what, vocab):
                continue                             # not about this project's tools
            key = ' '.join(sorted(tokens)) or f'raw:{raw}'
            decision = {'id': _decision_id(TOOL_USAGE_DECISION_CREATE, key),
                        'kind': TOOL_USAGE_DECISION_CREATE, 'key': key, 'title': what, 'query': what,
                        'status': 'new', 'occurrences': 0, 'sessions': 0, 'projects': 0, 'days': 0,
                        'first_t': signal['ts'], 'last_t': signal['ts'],
                        'first': _day(signal['ts']), 'last': _day(signal['ts']), 'minutes': 0.0,
                        'weight': 0.0, 'evidence': {}, 'nearest': [], 'suggest': {},
                        '_sessions': set(), '_projects': set(), '_days': set()}
            decisions.append(decision)
            by_key[key] = decision
        sessions = decision.setdefault('_sessions', set())
        projects = decision.setdefault('_projects', set())
        dayset = decision.setdefault('_days', set())
        if signal['session']:
            sessions.add(signal['session'])
        if signal['project']:
            projects.add(signal['project'])
        dayset.add(_day(signal['ts']))
        if signal['kind'] == 'time_sink':
            decision['minutes'] += signal['minutes']
        else:
            decision['occurrences'] += 1
        decision['first_t'] = min(decision['first_t'], signal['ts'])
        decision['last_t'] = max(decision['last_t'], signal['ts'])
        decision['first'], decision['last'] = _day(decision['first_t']), _day(decision['last_t'])
        decision['evidence'].setdefault('contributed', []).append(
            {'source': signal['source'], 'kind': signal['kind'], 'date': _day(signal['ts']),
             'session': signal['session'], 'card': signal['card'], 'project': signal['project'],
             'minutes': signal['minutes'], 'note': signal['note'], 'what': what})
    for decision in decisions:
        if '_sessions' in decision:
            decision['sessions'] = max(decision['sessions'], len(decision['_sessions'] - {''}))
            decision['projects'] = max(decision['projects'], len(decision['_projects'] - {''}))
            decision['days'] = max(decision['days'], len(decision['_days']))
            for aux in ('_sessions', '_projects', '_days'):
                decision.pop(aux, None)
            decision['weight'] = _weight(decision['occurrences'], decision['sessions'],
                                         decision['projects'], decision['last_t'],
                                         decision['minutes'], now, weights)


def _crash_decisions(events: list, signals: list, now: float, weights: dict,
                     inventory: list | None = None, short_map: dict | None = None) -> list:
    """FIX decisions: a tool that crashes, counted with its last error line.

    A crash is the sure traceback code (70), a signal-killed process, or a code the tool
    declares a crash in its docstring (`Crash codes: …`). Every other non-zero code is a
    working refusal (not found / bad args / a gate) and is not a fix decision. Crashes of the
    same tool under different journal name forms (`clacoto.x_.x_`, short `x`) are one decision:
    the key is normalized through the inventory map before counting.
    """
    by_module: dict[str, list] = {}
    for event in events:
        if event.get('kind') == 'run' and event.get('name'):
            module = tool_usage_name_key(event['name'], short_map)
            by_module.setdefault(module, []).append(event)
    out = []
    for module, runs in by_module.items():
        crash_codes = _declarations(module, inventory)['crash']
        rows = [e for e in runs if tool_usage_is_crash(e.get('rc', 0), crash_codes)]
        if not rows:
            continue
        stamps = [e.get('t', 0) for e in rows]
        sessions = {str(e.get('session')) for e in rows if e.get('session')}
        projects = sorted({_project(e) for e in rows} - {''})
        last_t = max(stamps)
        last_error = _last_error_line(module, signals)
        out.append({'id': _decision_id(TOOL_USAGE_DECISION_FIX, module), 'kind': TOOL_USAGE_DECISION_FIX,
                    'key': module, 'title': f'{module} crashes', 'query': module, 'status': 'new',
                    'occurrences': len(rows), 'sessions': len(sessions), 'projects': len(projects),
                    'days': len({_day(t) for t in stamps}), 'first_t': min(stamps), 'last_t': last_t,
                    'first': _day(min(stamps)), 'last': _day(last_t), 'minutes': 0.0,
                    'weight': _weight(len(rows), len(sessions), len(projects), last_t, 0.0, now, weights),
                    'evidence': {'run_journal': [{'crashes': len(rows), 'days': len({_day(t) for t in stamps}),
                                                  'rc': sorted({e.get('rc', 0) for e in rows}),
                                                  'last': _day(last_t), 'last_error': last_error}]},
                    'nearest': [], 'suggest': {}})
    return out


def _tool_first_commit_t(file: Path) -> float | None:
    """The commit time that first added the file (renames followed); None — untracked or no git there."""
    try:
        out = subprocess.run(['git', 'log', '--follow', '--format=%ct', '--', str(file)],
                             capture_output=True, text=True, timeout=10, cwd=str(file.parent))
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    try:
        return float(out.stdout.strip().splitlines()[-1])
    except ValueError:
        return None


def _tool_age_days(path: str, now: float) -> float | None:
    """How old the tool file is in days: its first git commit date, or the file mtime when
    untracked or git is not there. None — the age cannot be told (no path, no file)."""
    if not path:
        return None
    file = Path(path)
    if not file.is_file():
        return None
    first = _tool_first_commit_t(file)
    if first is None:
        try:
            first = file.stat().st_mtime
        except OSError:
            return None
    return max((now - first) / 86400.0, 0.0)


def _idle_decisions(events: list, inventory: list, by_key: dict, days: int, remove_days: int,
                    now: float, weights: dict, short_map: dict | None = None) -> list:
    """IMPROVE for shown-not-run tools, REMOVE for never-shown-never-run over the long window.

    Both are absence claims: they need a tracking window of at least
    `TOOL_USAGE_DECISIONS_IDLE_MIN_DAYS` distinct days the journal covers — a journal that covers
    only a day or two cannot prove a tool was never run (a migration split the history; the counts
    below are normalized so one tool's runs and shows join as one tool). An empty journal has no
    window to judge and the inventory alone decides (a remove candidate over `remove_days`)."""
    if events and _days_span(events) < TOOL_USAGE_DECISIONS_IDLE_MIN_DAYS:
        return []
    runs, shown = Counter(), Counter()
    show_events: dict[str, list] = {}
    for event in events:
        if event.get('kind') == 'run':
            runs[tool_usage_name_key(event.get('name', ''), short_map)] += 1
        elif event.get('kind') == 'find':
            for hit in event.get('hits') or []:
                key = tool_usage_name_key(hit, short_map)
                shown[key] += 1
                show_events.setdefault(key, []).append(event)
    reword_hits = {d.get('evidence', {}).get('search_journal', [{}])[0].get('best', {}).get('hit')
                   for d in by_key.values() if d['kind'] == TOOL_USAGE_DECISION_IMPROVE}
    out = []
    for tool in inventory:
        module = tool['module']
        key = tool_usage_name_key(module, short_map)
        if runs[key]:
            continue
        if _is_non_tool_module(module):
            continue                                 # a bench / test / fixture is not a tool to retire
        if shown[key]:
            if key in reword_hits:
                continue
            decl = _declarations(module, inventory)
            sib_runs, sib_shown = _sibling_stats(module, inventory, runs, shown, short_map)
            if decl['rare']:
                continue                             # rare by design — being shown is not a defect
            if sib_shown and sib_runs >= sib_shown * TOOL_USAGE_DECISIONS_SIBLING_RATIO:
                continue                             # the family converts shows to runs: a rare alternative
            rows = show_events.get(key, [])
            sessions = {str(e.get('session')) for e in rows if e.get('session')}
            projects = sorted({_project(e) for e in rows} - {''})
            last_t = max((e.get('t', 0) for e in rows), default=now)
            out.append({'id': _decision_id(TOOL_USAGE_DECISION_IMPROVE, module),
                        'kind': TOOL_USAGE_DECISION_IMPROVE, 'key': module,
                        'title': f'{module} shown but never run', 'query': tool.get('summary', module),
                        'status': 'new', 'occurrences': shown[key], 'sessions': len(sessions),
                        'projects': len(projects), 'days': len({_day(e.get('t', 0)) for e in rows}),
                        'first_t': min((e.get('t', 0) for e in rows), default=now), 'last_t': last_t,
                        'first': _day(min((e.get('t', 0) for e in rows), default=now)), 'last': _day(last_t),
                        'minutes': 0.0,
                        'weight': _weight(shown[key], len(sessions), len(projects), last_t, 0.0, now, weights),
                        'evidence': {'search_journal': [{'shown': shown[key], 'run': 0,
                                                         'sibling_runs': sib_runs, 'sibling_shown': sib_shown,
                                                         'summary': tool.get('summary', '')}]},
                        'nearest': [], 'suggest': {}})
        elif days == 0 or days >= remove_days:
            age = _tool_age_days(str(tool.get('path') or ''), now)
            if age is not None and age < remove_days:
                continue                             # younger than the window — "never" is not proved yet
            out.append({'id': _decision_id(TOOL_USAGE_DECISION_REMOVE, module),
                        'kind': TOOL_USAGE_DECISION_REMOVE, 'key': module,
                        'title': f'{module} never shown, never run', 'query': tool.get('summary', module),
                        'status': 'new', 'occurrences': 0, 'sessions': 0, 'projects': 0, 'days': 0,
                        'first_t': now, 'last_t': now, 'first': _day(now), 'last': _day(now),
                        'minutes': 0.0, 'weight': 0.0,
                        'evidence': {'inventory': [{'module': module, 'summary': tool.get('summary', ''),
                                                    'window_days': days or remove_days,
                                                    'age_days': round(age) if age is not None else None}]},
                        'nearest': [], 'suggest': {}})
    return out


def _memory_decisions(now: float, weights: dict, light: bool, inventory, probe: bool = True) -> list:
    """The learned-outcome decisions (search memory M5): improve_description and create from memory.

    Search: memory decisions feed, improve description from learned outcome, create from repeated own code,
    avoid clarify proposal, redundant record skipped

    Each trusted outcome feeds a proposal (design §1 P5), nothing auto-applied:
    * other-tool → improve_description for the used tool with the exact Search words; the redundancy
      probe (full report only) marks the record redundant and drops the proposal once the tool ranks
      confident alone;
    * Avoid naming a catalog tool → improve_description to clarify the wrongly offered tool (the
      ranking penalty itself lives in `tool_find_memory`);
    * own-code / shell → create with the record's Do/Look as the draft task, placed by the tool-new rule.
    Unproven drafts feed create only at 3+ identical successful repeats. No store / memory off — empty.
    """
    from clacoto.tool_.tool_find_memory import tool_find_memory_off
    from clacoto.tool_.outcome.outcome import outcome_avoid_tool, outcome_stale_tools_all
    from clacoto.tool_.tool_usage import tool_usage_name_key
    from clacoto.tool_ import tool_usage_memory as mem
    if tool_find_memory_off():
        return []
    from clacoto.tool_.outcome.outcome_store import outcome_store_dirs
    dirs = outcome_store_dirs()
    if dirs is None:
        return []
    root = dirs[0]
    records = mem.tool_usage_memory_records()
    drafts = mem.tool_usage_memory_drafts()
    if not records and not drafts:
        return []                             # nothing to decide: skip the layer scan and the catalog walk
    bases = mem._memory_bases()
    roots = [one['base'] for one in bases]
    gone = outcome_stale_tools_all([item['data'] for item in records], roots) if records else []
    out, trusted_intents = [], set()
    for item, missing in zip(records, gone):
        if missing:
            continue                              # a stale record (Do tool gone) feeds nothing
        record, intent, state = item['record'], item['intent'], item['state']
        redundant = item['redundant']
        trusted_intents.add(intent)
        do_mods = mem._memory_do_modules(record)
        if record.kind == 'other-tool' and not redundant and not light and probe:
            redundant = mem.tool_usage_memory_redundant_check(root, intent, record, bases)
        if record.kind == 'other-tool' and not redundant:
            for module in do_mods:
                target = mem.tool_usage_memory_target(module, bases)
                words = mem.tool_usage_memory_words_search(record, target)
                if not target or not words:
                    continue
                out.append(_memory_decision(
                    TOOL_USAGE_DECISION_IMPROVE, f'{module}#{intent[:12]}', record.outcome,
                    max(int(state.get('repeats') or 0), 1), state, now, weights,
                    source='other-tool', intent=intent, module=module, path=str(target['path']),
                    queries=list(record.queries), search_words=words, record=record))
        wrong = outcome_avoid_tool(record)
        if wrong:
            wrong_key = tool_usage_name_key(wrong)
            if wrong_key not in do_mods and mem.tool_usage_memory_target(wrong_key, bases):
                out.append(_memory_decision(
                    TOOL_USAGE_DECISION_IMPROVE, f'{wrong_key}#{intent[:12]}',
                    f'clarify {wrong_key}: offered for "{record.outcome}" but not used',
                    max(int(state.get('repeats') or 0), 1), state, now, weights,
                    source='avoid', intent=intent, module=wrong_key, clarify=True, record=record))
        if record.kind in ('own-code', 'shell'):
            occ = mem.tool_usage_memory_occurrences_create(record, state, trusted=True)
            if occ >= mem.TOOL_USAGE_MEMORY_CREATE_TRUSTED:
                out.append(_memory_create_decision(record, intent, state, occ, now, weights,
                                                   root, bases, inventory))
    for draft in drafts:
        intent, state, record = draft['intent'], draft['state'], draft['record']
        if intent in trusted_intents or record.kind not in ('own-code', 'shell'):
            continue
        occ = mem.tool_usage_memory_occurrences_create(record, state, trusted=False)
        if occ >= mem.TOOL_USAGE_MEMORY_CREATE_DRAFTS:
            out.append(_memory_create_decision(record, intent, state, occ, now, weights,
                                               root, bases, inventory))
    return out


def _memory_decision(kind, key, title, occurrences, state, now, weights, source, intent, record, **extra):
    """One memory-fed decision in the standard report shape, with its memory evidence and extras."""
    stamp = float(state.get('t') or now)
    decision = {'id': _decision_id(kind, key), 'kind': kind, 'key': key, 'title': title, 'query': title,
                'status': 'new', 'occurrences': occurrences, 'sessions': 1, 'projects': 1, 'days': 1,
                'first_t': stamp, 'last_t': stamp, 'first': _day(stamp), 'last': _day(stamp),
                'minutes': 0.0, 'weight': _weight(occurrences, 1, 1, stamp, 0.0, now, weights),
                'evidence': {'memory': [{'intent': intent, 'source': source, 'kind': record.kind,
                                         'outcome': record.outcome, 'queries': list(record.queries),
                                         'do': list(record.do), 'look': list(record.look),
                                         'avoid': record.avoid,
                                         'repeats': int(state.get('repeats') or 0)}]},
                'nearest': [], 'suggest': {}, 'memory': {'intent': intent, 'source': source}}
    decision.update(extra)
    return decision


def _memory_create_decision(record, intent, state, occurrences, now, weights, root, bases, inventory):
    """A create proposal from a hand-solved outcome: the Do/Look draft task and the tool-new place."""
    from clacoto.tool_ import tool_usage_memory as mem
    decision = _memory_decision(TOOL_USAGE_DECISION_CREATE, f'memory-create:{intent}', record.outcome,
                                occurrences, state, now, weights, source=record.kind, intent=intent,
                                record=record)
    decision['suggest'] = mem.tool_usage_memory_place(record, root, bases, inventory)
    return decision


def _nearest_tools(query: str, search) -> list:
    """The nearest existing tools for an intent: the layer's search on the representative query."""
    if not str(query or '').strip():
        return []
    was = os.environ.get('TOOL_USAGE_OFF')
    os.environ['TOOL_USAGE_OFF'] = '1'      # a diagnostic lookup is not a person's search
    try:
        if search is None:
            from clacoto.tool_.tool_find import tool_find
            hits = tool_find(query, limit=TOOL_USAGE_DECISIONS_NEAREST)
        else:
            hits = search(query, TOOL_USAGE_DECISIONS_NEAREST)
        from clacoto.tool_.tool_usage import tool_usage_key
        out = []
        for hit in list(hits)[:TOOL_USAGE_DECISIONS_NEAREST]:
            key = tool_usage_key(hit) or hit.get('name', '')
            out.append({'key': key, 'summary': _trim(hit.get('summary', ''), 80),
                        'weight': round(float(hit.get('weight', 0.0)), 2)})
        return out
    except Exception:                        # noqa: BLE001 — a lookup must not break the report
        return []
    finally:
        if was is None:
            os.environ.pop('TOOL_USAGE_OFF', None)
        else:
            os.environ['TOOL_USAGE_OFF'] = was


def _suggest_name_place(query: str, projects: int) -> dict:
    """A suggested name and place for a new tool, or {} when no valid name can be formed.

    The name follows docs/code_rules.md §1 / docs/naming_rules.md: a file carries only
    objects (`object[_object…]`), starts with its folder (namespace) word, and never an
    action verb — actions live in function names. Action words are dropped from the concept
    tokens; the surviving object chain (up to three words) is the name, its first word the
    namespace folder. No object word remains — the suggestion is omitted rather than invented
    (no `task_task` / `count_error_issu` nonsense).
    """
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    objects = [t for t in sorted(tool_usage_weak_tokens(query))
               if re.fullmatch(r'[a-z0-9]+', t) and t not in TOOL_USAGE_DECISIONS_ACTION_WORDS]
    if not objects:
        return {}
    namespace = objects[0]
    name = '_'.join(objects[:3])
    universal = projects >= 2
    place = (f'src/clacoto/{namespace}_/{name}.py' if universal
             else f'.clacoto/tools/{namespace}_/{name}.py')
    return {'name': name, 'place': place, 'scope': 'universal' if universal else 'project',
            'rule': 'docs/naming_rules.md'}


def _inventory_vocab(inventory: list) -> set:
    """The distinctive domain words of a project's tools, for the topic gate.

    Module-name words plus summary content words, stemmed the way the search stems them,
    minus the generic words that carry no project-domain signal. A query shares affinity
    with the project when at least one of its concept tokens lands in this vocabulary.
    """
    from clacoto.tool_.tool_find import _stem

    vocab: set = set()
    for tool in inventory or []:
        for word in re.split(r'[^a-z0-9]+', str(tool.get('module', '')).lower()):
            if word:
                vocab.add(_stem(word))
        for word in re.split(r'[^a-z0-9]+', str(tool.get('summary', '')).lower()):
            if len(word) > 2:
                vocab.add(_stem(word))
    return vocab - TOOL_USAGE_DECISIONS_GENERIC_WORDS


def _topic_affinity(query: str, vocab: set) -> bool:
    """Whether a query is about this project's tools: a concept token in the inventory vocabulary."""
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    return bool(tool_usage_weak_tokens(query) & vocab)


def _junk_query(query: str) -> bool:
    """Whether a create/improve query is junk: punctuation only, or too few concept tokens.

    A real missing-tool intent folds to several concept words; a probe like `...`, `db`,
    a CJK-only string or a lone Russian verb folds to none or one (the journal histogram puts
    junk at 0–1 tokens).
    """
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    text = str(query or '').strip()
    if not re.search(r'[a-z\u0430-\u044f0-9]', text, re.IGNORECASE):
        return True                                  # punctuation / whitespace only
    return len(tool_usage_weak_tokens(text)) < TOOL_USAGE_DECISIONS_MIN_TOKENS


def _is_non_tool_module(module: str) -> bool:
    """Whether a module is a bench / test / fixture rather than a tool to search or run."""
    words = set(str(module).split('.')[-1].lower().split('_'))
    return bool(words & TOOL_USAGE_DECISIONS_NON_TOOL_WORDS)


def _sibling_stats(module: str, inventory: list, runs: Counter, shown: Counter,
                   short_map: dict | None = None) -> tuple:
    """Run and show counts of a module's package siblings (the family it belongs to).

    The counters are keyed by the normalized journal key, so a sibling is looked up through the
    same name map — its runs and shows under every journal name form count toward the family."""
    package = str(module).split('.')[0]
    sib_runs = sib_shown = 0
    for tool in inventory or []:
        other = tool['module']
        if other != module and str(other).split('.')[0] == package:
            key = tool_usage_name_key(other, short_map)
            sib_runs += runs[key]
            sib_shown += shown[key]
    return sib_runs, sib_shown


_DOC_DECL_CACHE: dict = {}


def _declarations(module: str, inventory: list | None) -> dict:
    """A tool's docstring declarations: `Crash codes: …`, `Refusal codes: …`, `Rare: …`.

    Read from the module file named in the inventory (`path`); a tool with no file or no
    declaration gets the defaults (only 70 / a signal is a crash, not rare by design).
    """
    path = next((t.get('path', '') for t in (inventory or []) if t.get('module') == module), '')
    if path in _DOC_DECL_CACHE:
        return _DOC_DECL_CACHE[path]
    doc = ''
    if path:
        try:
            doc = ast.get_docstring(ast.parse(Path(path).read_text(encoding='utf-8'))) or ''
        except (OSError, SyntaxError, ValueError):
            doc = ''
    crash, refusal, rare = set(), set(), False
    for line in doc.splitlines():
        match = re.match(r'\s*(crash codes|refusal codes|rare)\s*:\s*(.*)', line, re.IGNORECASE)
        if not match:
            continue
        kind, rest = match.group(1).lower(), match.group(2)
        if kind == 'rare':
            rare = True
        else:
            codes = {int(x) for x in re.findall(r'-?\d+', rest)}
            (crash if kind == 'crash codes' else refusal).update(codes)
    decl = {'crash': crash, 'refusal': refusal, 'rare': rare}
    _DOC_DECL_CACHE[path] = decl
    return decl


def _apply_state(decisions: list, state: dict, now: float, inventory: list | None,
                 events: list, signals: list, weights: dict, jaccard: float,
                 short_map: dict | None) -> None:
    """Set the status of each decision from the state: the settle-time lifecycle.

    rejected/hidden are dropped by the caller; `later` resurfaces on age or weight growth.
    An accepted or done decision leaves the active list: it RE-OPENS (status `new`, only
    post-settle evidence) when evidence arrived AFTER its settle time — new crashes of that
    tool, new weak searches of that intent. Quiet since settle: an accepted improve/fix is
    `ready_to_close` (suggest `done`), an accepted create is `done` when its suggested tool
    appeared in the inventory and `accepted` while the tool is still to write; `done` stays done.
    """
    names = {tool['module'] for tool in (inventory or [])}
    short = {module.split('.')[-1] for module in names}
    for decision in decisions:
        entry = state.get(decision['id'])
        if not isinstance(entry, dict) or not entry:
            decision['status'] = 'new'
            continue
        action = entry.get('action')
        if action == 'reject':
            decision['status'] = 'rejected'
        elif action == 'later':
            grown = decision['weight'] >= entry.get('weight', 0) * TOOL_USAGE_DECISIONS_LATER_GROWTH
            aged = now - entry.get('ts', 0) >= TOOL_USAGE_DECISIONS_LATER_DAYS * 86400
            decision['status'] = 'new' if (grown or aged) else 'hidden'
        elif action in TOOL_USAGE_DECISIONS_SETTLE_ACTIONS:
            settle = float(entry.get('ts') or 0)
            decision['settled_t'] = settle
            decision['settled'] = _day(settle)
            decision['settle_note'] = str(entry.get('note') or '')
            fresh = _fresh_evidence(decision, events, signals, settle, now, weights,
                                    jaccard, inventory, short_map)
            if fresh is not None:
                decision.update(fresh)           # re-opened: only post-settle evidence feeds it
                decision['status'] = 'new'
                decision['reopened'] = True
            elif action == 'done':
                decision['status'] = 'done'
            else:
                name = entry.get('name', '')
                appeared = bool(name) and (name in names or name in short
                                           or any(module.endswith('.' + name) for module in names))
                if appeared:
                    decision['status'] = 'done'
                elif decision['kind'] in (TOOL_USAGE_DECISION_IMPROVE, TOOL_USAGE_DECISION_FIX):
                    decision['status'] = 'ready_to_close'
                else:
                    decision['status'] = 'accepted'
        else:
            decision['status'] = 'new'


def _fresh_evidence(decision: dict, events: list, signals: list, settle: float, now: float,
                    weights: dict, jaccard: float, inventory: list | None,
                    short_map: dict | None) -> dict | None:
    """The decision's evidence strictly AFTER the settle time, rebuilt; None — quiet since settle.

    Old journal events no longer feed a settled decision: a fix is judged by crashes after the
    settle, a description change by weak searches of the intent after it. The rebuilt fields
    (occurrences, sessions, projects, days, first/last, weight, evidence) replace the full-window
    ones when the decision re-opens.
    """
    kind, key = decision['kind'], decision['key']
    if kind == TOOL_USAGE_DECISION_REMOVE:
        return None                              # an absence claim has no journal evidence to refresh
    if kind == TOOL_USAGE_DECISION_FIX:
        crash_codes = _declarations(key, inventory)['crash']
        rows = [e for e in events if e.get('kind') == 'run' and e.get('t', 0) > settle
                and tool_usage_name_key(e.get('name', ''), short_map) == key
                and tool_usage_is_crash(e.get('rc', 0), crash_codes)]
        if not rows:
            return None
        stamps = [e.get('t', 0) for e in rows]
        sessions = {str(e.get('session')) for e in rows if e.get('session')}
        projects = sorted({_project(e) for e in rows} - {''})
        days = len({_day(t) for t in stamps})
        last_t = max(stamps)
        return {'occurrences': len(rows), 'sessions': len(sessions), 'projects': len(projects),
                'days': days, 'first_t': min(stamps), 'last_t': last_t,
                'first': _day(min(stamps)), 'last': _day(last_t), 'minutes': 0.0,
                'weight': _weight(len(rows), len(sessions), len(projects), last_t, 0.0, now, weights),
                'evidence': {'run_journal': [{'crashes': len(rows), 'days': days,
                                              'rc': sorted({e.get('rc', 0) for e in rows}),
                                              'last': _day(last_t),
                                              'last_error': _last_error_line(
                                                  key, [s for s in signals if s['ts'] > settle])}]}}
    if kind == TOOL_USAGE_DECISION_IMPROVE and any(
            'shown' in item for item in decision.get('evidence', {}).get('search_journal', [])):
        # shown-but-never-run: fresh shows after the settle and still no run of the tool since
        shows = [e for e in events if e.get('kind') == 'find' and e.get('t', 0) > settle
                 and any(tool_usage_name_key(hit, short_map) == key for hit in e.get('hits') or [])]
        ran = any(e.get('kind') == 'run' and e.get('t', 0) > settle
                  and tool_usage_name_key(e.get('name', ''), short_map) == key for e in events)
        if not shows or ran:
            return None
        stamps = [e.get('t', 0) for e in shows]
        sessions = {str(e.get('session')) for e in shows if e.get('session')}
        projects = sorted({_project(e) for e in shows} - {''})
        last_t = max(stamps)
        summary = next((t.get('summary', '') for t in (inventory or [])
                        if tool_usage_name_key(t['module'], short_map) == key), '')
        return {'occurrences': len(shows), 'sessions': len(sessions), 'projects': len(projects),
                'days': len({_day(t) for t in stamps}), 'first_t': min(stamps), 'last_t': last_t,
                'first': _day(min(stamps)), 'last': _day(last_t), 'minutes': 0.0,
                'weight': _weight(len(shows), len(sessions), len(projects), last_t, 0.0, now, weights),
                'evidence': {'search_journal': [{'shown': len(shows), 'run': 0, 'summary': summary}]}}
    # A weak-cluster / contributed intent (create, or improve of the reword kind): fresh weak
    # searches of the same intent after the settle, plus fresh contributed signals for a create.
    matched = [e for e in events if e.get('kind') == 'find' and e.get('weak') and e.get('t', 0) > settle
               and _intent_matches(key, str(e.get('query') or ''), jaccard)]
    fresh_signals = ([s for s in signals if s['ts'] > settle
                      and _intent_matches(key, s.get('what') or s.get('note') or '', jaccard)]
                     if kind == TOOL_USAGE_DECISION_CREATE else [])
    if not matched and not fresh_signals:
        return None
    stamps = [e.get('t', 0) for e in matched] + [s['ts'] for s in fresh_signals]
    sessions = ({str(e.get('session')) for e in matched if e.get('session')}
                | {s['session'] for s in fresh_signals if s['session']})
    projects = sorted((({_project(e) for e in matched} | {s['project'] for s in fresh_signals}) - {''}))
    minutes = sum(s['minutes'] for s in fresh_signals if s['kind'] == 'time_sink')
    occurrences = len(matched) + sum(1 for s in fresh_signals if s['kind'] != 'time_sink')
    first_t, last_t = min(stamps), max(stamps)
    evidence: dict = {}
    if matched:
        best_event = max(matched, key=lambda e: (float(e.get('best') or 0.0), e.get('t', 0)))
        hits = list(best_event.get('hits') or [])
        counts = Counter(str(e.get('query') or '').strip() for e in matched)
        examples = [q for q, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        runs_at = [(e.get('t', 0), tool_usage_name_key(e.get('name', ''), short_map))
                   for e in events if e.get('kind') == 'run' and e.get('t', 0) > settle]
        evidence['search_journal'] = [{
            'count': len(matched), 'examples': examples,
            'sessions': len({str(e.get('session')) for e in matched if e.get('session')}),
            'projects': sorted({_project(e) for e in matched} - {''}),
            'first': _day(min(e.get('t', 0) for e in matched)),
            'last': _day(max(e.get('t', 0) for e in matched)),
            'best': {'score': round(float(best_event.get('best') or 0.0), 2),
                     'hit': str(hits[0]) if hits else ''},
            'followed': any(t >= e.get('t', 0) and t - e.get('t', 0) <= TOOL_USAGE_WINDOW_MIN * 60
                            and name in (e.get('hits') or [])
                            for e in matched for t, name in runs_at)}]
    if fresh_signals:
        evidence['contributed'] = [
            {'source': s['source'], 'kind': s['kind'], 'date': _day(s['ts']), 'session': s['session'],
             'card': s['card'], 'project': s['project'], 'minutes': s['minutes'], 'note': s['note'],
             'what': s.get('what') or s.get('note') or ''} for s in fresh_signals]
    return {'occurrences': occurrences, 'sessions': len(sessions), 'projects': len(projects),
            'days': len({_day(t) for t in stamps}), 'first_t': first_t, 'last_t': last_t,
            'first': _day(first_t), 'last': _day(last_t), 'minutes': minutes,
            'weight': _weight(occurrences, len(sessions), len(projects), last_t, minutes, now, weights),
            'evidence': evidence}


def _intent_matches(key: str, text: str, jaccard: float) -> bool:
    """Whether a query/signal text is the same intent as a decision key (the cluster grouping rule)."""
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    if key.startswith('raw:'):
        return ' '.join(str(text or '').split()).casefold() == key[4:]
    tokens = tool_usage_weak_tokens(text)
    return bool(tokens) and _jaccard(tokens, frozenset(key.split())) >= jaccard


def _counts(decisions: list) -> dict:
    counts = Counter(d['kind'] for d in decisions)
    new = Counter(d['kind'] for d in decisions if d['status'] == 'new')
    pending = sum(new[kind] for kind in TOOL_USAGE_DECISIONS_PENDING_KINDS)
    return {'create': counts[TOOL_USAGE_DECISION_CREATE],
            'improve_description': counts[TOOL_USAGE_DECISION_IMPROVE],
            'fix': counts[TOOL_USAGE_DECISION_FIX], 'remove_merge': counts[TOOL_USAGE_DECISION_REMOVE],
            'active': len(decisions), 'new': pending,
            'new_create': new[TOOL_USAGE_DECISION_CREATE],
            'new_improve_description': new[TOOL_USAGE_DECISION_IMPROVE],
            'new_fix': new[TOOL_USAGE_DECISION_FIX]}


def _signal_normalize(record) -> dict | None:
    """One contributed record to the versioned schema; None — malformed (dropped)."""
    if not isinstance(record, dict):
        return None
    kind = record.get('kind')
    if kind not in TOOL_USAGE_SIGNAL_KINDS:
        return None
    what = str(record.get('query') or record.get('what') or '').strip()
    if not what and kind != 'time_sink':
        return None
    try:
        ts = float(record.get('ts') or 0)
    except (TypeError, ValueError):
        ts = 0.0
    try:
        minutes = float(record.get('minutes') or 0)
    except (TypeError, ValueError):
        minutes = 0.0
    return {'source': str(record.get('source') or 'extension'), 'ts': ts,
            'session': str(record.get('session') or ''), 'project': str(record.get('project') or ''),
            'kind': kind, 'what': what, 'minutes': minutes, 'card': str(record.get('card') or ''),
            'note': str(record.get('note') or ''), 'version': TOOL_USAGE_SIGNALS_VERSION}


def _last_error_line(module: str, signals: list) -> str:
    """The last error line for a crashing tool, when a contributed signal carries it (the journal keeps no error text)."""
    best = None
    for signal in signals:
        text = f"{signal.get('what', '')} {signal.get('note', '')}"
        if module and module in text and signal['kind'] in ('time_sink', 'gate_block'):
            if best is None or signal['ts'] >= best['ts']:
                best = signal
    return _trim(best.get('note') or best.get('what') or '', 120) if best else ''


def _evidence_lines(decision: dict) -> list:
    lines = []
    for source, items in decision.get('evidence', {}).items():
        for item in items:
            if source == 'search_journal':
                if 'count' in item:
                    lines.append(f"search: {item['count']} weak searches, {item['sessions']} sessions, "
                                 f"{item['first']}…{item['last']}, best {item['best']['hit'] or '—'} "
                                 f"({item['best']['score']})")
                else:
                    lines.append(f"search: shown {item['shown']}×, never run")
            elif source == 'run_journal':
                err = f", last error: {item['last_error']}" if item.get('last_error') else ''
                lines.append(f"run: {item['crashes']} crashes on {item['days']} days, "
                             f"rc {item['rc']}, last {item['last']}{err}")
            elif source == 'inventory':
                lines.append(f"inventory: never shown/run in {item['window_days']} days")
            elif source == 'contributed':
                who = item.get('card') or item.get('session') or '?'
                minutes = f", {item['minutes']} min lost" if item.get('minutes') else ''
                lines.append(f"{item['source']}/{item['kind']} ({who}, {item['date']}){minutes}: "
                             f"{_trim(item.get('note') or item.get('what') or '', 80)}")
            elif source == 'memory':
                repeats = f", {item['repeats']} repeats" if item.get('repeats') else ''
                lines.append(f"memory/{item['source']} ({item['kind']}{repeats}): "
                             f"{_trim(item.get('outcome') or '', 80)}")
                if item.get('queries'):
                    lines.append(f"  queries: {_trim('; '.join(item['queries']), 80)}")
    return lines


def _project(event: dict) -> str:
    label = str(event.get('project') or '').strip()
    if label:
        return label
    cwd = str(event.get('cwd') or '')
    if not cwd:
        return ''
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
    return tool_usage_bash_owner(Path(cwd))


def _day(stamp) -> str:
    try:
        return time.strftime('%Y-%m-%d', time.localtime(float(stamp)))
    except (TypeError, ValueError, OSError):
        return '1970-01-01'


def _days_span(events: list) -> int:
    """Distinct days the events cover — the tracking window an absence claim is judged against,
    and the honest `days` when no window was asked (0, all time)."""
    return len({_day(e.get('t', 0)) for e in events})


def _trim(text: str, cap: int) -> str:
    text = ' '.join(str(text or '').split())
    return text if len(text) <= cap else text[:cap].rstrip() + '…'


def _pending_key(journal_mtime, days: int, scope: str, jaccard, with_synthetic: bool = False) -> dict:
    state_path = tool_usage_decisions_state_path()
    state_mtime = state_path.stat().st_mtime if state_path.is_file() else 0
    return {'journal_mtime': journal_mtime or 0, 'state_mtime': state_mtime,
            'days': days, 'scope': scope, 'jaccard': jaccard, 'with_synthetic': with_synthetic}


def _pending_cache_read(key: dict) -> str | None:
    target = Path(os.environ.get('TOOL_USAGE_DECISIONS_PENDING') or TOOL_USAGE_DECISIONS_PENDING)
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
        return data.get('line') if data.get('key') == key else None
    except (OSError, ValueError):
        return None


def _pending_cache_write(key: dict, line: str) -> None:
    target = Path(os.environ.get('TOOL_USAGE_DECISIONS_PENDING') or TOOL_USAGE_DECISIONS_PENDING)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({'key': key, 'line': line}, ensure_ascii=False), encoding='utf-8')
    except (OSError, TypeError, ValueError):
        pass
