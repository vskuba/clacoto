"""
Tool decisions: one report that weighs every signal together — what to create, reword, fix, retire.

The retrospective and `cct usage` are one system here. The weak-search clusters
(`tool_usage_weak`), the run journal's crashes, the inventory's untouched tools, the
signals contributed by other plugins (`usage_signals` extension hook) and the search-memory
outcomes (`tool_usage_memory`) are folded into a single ranked list of **decisions**, each
with a stable id, a weight, evidence grouped by source, the nearest existing tools and —
for a new tool — a suggested name and place.

Four kinds, each a different remedy:

* `create` — a weak-search cluster with no same-project target, a contributed signal
  (`searched_not_found`, or a reusable `hand_written`; `hook_block` / `suggestion` only add
  weight to a matching row and a `time_sink` only adds its lost minutes to one), or a repeated
  own-code/shell outcome from search memory: there is no tool for the intent, write one. A
  contributed intent stands on its own only when REPEATED across cards, or when it is this
  project's own evidence in a project-scoped report — the machine-wide store is a stream of
  one-off notes. When the intent names the nearest existing tool, that match clears the search's
  found threshold, and the target is the SAME project's own tool that covers the need, the CREATE
  is reclassified as IMPROVE of that tool (same id, `improve_from_create`, `improve_tool`,
  `missing`, `intent_key`) so a missing option or behaviour extends the existing tool instead of
  creating another. A shared-layer or foreign hit never turns the need into their IMPROVE by its
  words alone. Two facts do more: a need the search answers confidently today with a tool that covers
  it is settled and leaves the list (`counts.found`), and a need after which the agent RAN one of the
  offered tools first is an IMPROVE of that tool, whoever owns it — it exists, its words fail;
* `improve_description` — a weak cluster of class "described with other words" whose best hit is
  this project's own tool and whose namespace or summary shares a concept token with the query
  (the target is named in `improve_tool`), a tool the search offers first but nobody runs, a search-memory
  proposal (an other-tool outcome or an Avoid clarification), or a converted CREATE whose nearest
  same-project tool is the target: fix the docstring / "Search:" line or extend the existing
  tool, not a new one. A reword cluster with only a shared-layer or unrelated hit stays a CREATE
  of the need;
* `fix` — a tool that crashes (code 70, a signal, or a code its docstring declares a crash):
  counts, distinct days, the last error line when a contributed signal carries it;
* `remove_merge` — a tool never shown and never run over a long window (default 60 days);
  a tool younger than the window (its first git commit date, or the file mtime when
  untracked) is not a candidate until it is older than `remove_days` — "never" needs a
  window longer than the tool's own life:
  low priority, only listed.

The weight is a configurable formula over occurrences, distinct sessions, distinct
projects, recency and the minutes lost to contributed `time_sink`s. Decisions are settled
on the machine (`~/.cache/clacoto/usage/decisions.json`, outside any repo):
`cct usage --decide <id> accept|reject|later|done [--note]`. A rejected decision stays hidden
for `loop.answer_keep_days` days (default 90), then it is forgotten and may be proposed again;
a `later` one resurfaces after 7 days or when its weight grows by half; an accepted one
prints a ready task text and leaves the active list. An accepted `create` is marked done
when a tool of the suggested name appears; an accepted `improve`/`fix` whose evidence went
quiet after the settle time is shown as **ready to close** (suggest `done`); a shown-but-never-run
improve whose tool ran after the settle resolves entirely (the absence claim is no longer true).
`done` is the terminal settlement (`--note 'commit …'`). A settled decision RE-OPENS only on evidence that
arrived AFTER its settle time — new crashes of that tool after the fix, new weak searches of
that intent after the description change; older journal events no longer feed it. Settled ids
are stable; a legacy state file is migrated in place on the next write (a `.bak` backup first).
The state file itself lives in `tool_usage_decisions_store` — the one locked, atomic owner
of its path, format and schema; every answer changes one entry through it.

A human answer to the loop nudge (`cct-loop-answer <id> yes|later|never`) writes the
same state (`yes` accept, `later` snooze for `loop.answer_later_days`, `never` reject for
`loop.answer_keep_days` days) and journals `loop.answer`. The journal is read-only here; only `--decide` and the answer CLI write
the state file. `--json` emits the
versioned whole-report contract, `--pending` a cheap one-line summary for a hook. Synthetic
records (bench probes, DSH card searches — `tool_usage_event_live`) are not evidence;
`with_synthetic=True` keeps them.

    python3 -m tool_.tool_usage --decisions [--json] [--all-projects] [--with-synthetic]
    python3 -m tool_.tool_usage --decide <id> accept|reject|later|done [--note …]
    python3 -m tool_.tool_usage --pending

Search: tool decisions; create improve fix remove; missing tool candidates; usage signals; retrospective tool report.
Documentation: tool_usage
"""
import ast
import copy
import hashlib
import json
import os
import re
import subprocess
import time
from collections import Counter
from pathlib import Path

from clacoto.tool_.tool_usage import (TOOL_USAGE_WINDOW_MIN, tool_usage_event_live,
                                      tool_usage_event_project,
                                      tool_usage_is_crash, tool_usage_name_key, tool_usage_short_map)
# The state file lives in tool_usage_decisions_store (file-prefixed names there); the
# present names are re-exported here, so no caller and no add-on changes.
from clacoto.tool_.tool_usage_decisions_store import (
    TOOL_USAGE_DECISIONS_STATE, TOOL_USAGE_DECISIONS_STATE_SCHEMA,
    TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY,
    tool_usage_decisions_store_migrate_state as tool_usage_decisions_migrate_state,
    tool_usage_decisions_store_state_change as _tool_usage_decisions_store_state_change,
    tool_usage_decisions_store_state_change_many as _tool_usage_decisions_store_state_change_many,
    tool_usage_decisions_store_state_keep as _tool_usage_decisions_store_state_keep,
    tool_usage_decisions_store_state_load as _tool_usage_decisions_store_state_load,
    tool_usage_decisions_store_state_path as tool_usage_decisions_state_path,
    tool_usage_decisions_store_state_save as _tool_usage_decisions_store_state_save)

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
# The cheap pending cache (the decisions state file itself lives in tool_usage_decisions_store).
TOOL_USAGE_DECISIONS_PENDING = Path.home() / '.cache' / 'clacoto' / 'usage' / 'pending.json'
# The settle actions: accept — the work is taken; done — the work is finished (terminal).
TOOL_USAGE_DECISIONS_SETTLE_ACTIONS = ('accept', 'done')
# What an answer keeps of its row: enough to draw it after the journal forgot the searches behind it.
_ANSWER_FIELDS = ('kind', 'key', 'title', 'query', 'weight', 'occurrences', 'sessions', 'projects', 'days',
                  'first_t', 'last_t', 'first', 'last', 'minutes', 'marks', 'evidence', 'suggest', 'nearest',
                  'improve_tool', 'module', 'reason', 'instead', 'members', 'project_names',
                  'chain_id', 'chain_tools', 'chain_key', 'chain_root', 'chain_task')
# The extension hook that contributes signals, and the family it lives in.
TOOL_USAGE_SIGNALS_HOOK = 'usage_signals'
# The signal kinds a plugin may contribute; `time_sink` carries `minutes`, the rest an intent.
TOOL_USAGE_SIGNAL_KINDS = ('searched_not_found', 'hand_written', 'hook_block', 'time_sink', 'suggestion')
# Kinds that count toward the cheap "new decisions" pending line (remove is only listed).
TOOL_USAGE_DECISIONS_PENDING_KINDS = (TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_IMPROVE,
                                      TOOL_USAGE_DECISION_FIX)
# How many nearest tools to attach, and how many decisions the default short list shows.
TOOL_USAGE_DECISIONS_NEAREST = 3
# How many answers to ask the search for: learned records take places of the answer and are not tools.
TOOL_USAGE_DECISIONS_NEAREST_SEARCH = 12
TOOL_USAGE_DECISIONS_TOP = 5
# The weak-cluster grouping threshold used when the caller gives none (matches tool_usage_weak).
TOOL_USAGE_DECISIONS_JACCARD = 0.6
# "Never run" is a claim about the tracking window: with fewer distinct days the journal covers
# than this it is too young to prove absence — a migration split the history and one busy day
# proves nothing (a tool shown once and not yet run is not a decision, it is a snapshot). The check
# guards both absence claims: shown-not-run (improve) and never-shown-never-run (remove).
TOOL_USAGE_DECISIONS_IDLE_MIN_DAYS = 3
# ── Noise filters (derived from the live journal, see docs/guide/project_usage.md §6) ──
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
# A contributed intent stands as its own create candidate only when repeated: one card writing
# "searched X, found nothing" once is a note, the same intent from two cards (or two sessions)
# is a decision. (The live store: 1335 signals → 1253 one-shot creates with no check; the same
# store with the rule gives 27 repeated intents — §9.2 of the tool-loop recon.)
TOOL_USAGE_DECISIONS_SIGNAL_INTENTS_MIN = 2
# Modules that are not tools to be searched or run: a bench / test / fixture is never a remove
# candidate (and never a shown-but-never-run improve). Matched on the underscore words of the
# module's short name (so `latest_news` is not mistaken for a `test_` module).
TOOL_USAGE_DECISIONS_NON_TOOL_WORDS = frozenset({'bench', 'test', 'tests', 'fixture', 'fixtures'})
# Action verbs (docs/rule/code.md §2.1): a file name carries only objects, so a suggested name
# drops these and keeps the object chain. Grounded in the `code.md` action examples.
TOOL_USAGE_DECISIONS_ACTION_WORDS = frozenset(
    {'get', 'set', 'copy', 'save', 'write', 'open', 'run', 'check', 'apply', 'up', 'create',
     'send', 'rotate', 'sign', 'make', 'build', 'draw', 'render', 'add', 'remove', 'delete',
     'move', 'read', 'find', 'show', 'compare', 'convert', 'generate', 'update', 'merge',
     'push', 'pull', 'tag', 'release', 'deploy', 'wait', 'clean', 'purge', 'scan', 'watch',
     'trace', 'mask', 'record', 'query', 'align', 'fix', 'rollout', 'count', 'capture'})
# Words that name no object, on top of the actions above: every one was met in a real request of the
# journal where it became a part of a suggested name.
TOOL_USAGE_DECISIONS_NAME_SKIP_WORDS = frozenset(
    {'sync', 'land', 'acquire', 'follow', 'resolve', 'take', 'keep', 'skip', 'raise', 'edit', 'split',
     'measure', 'parse', 'rename', 'change', 'search', 'collect', 'retry', 'remember', 'refused', 'list',
     'launch', 'design', 'pay', 'match', 'mix', 'anonymize', 'rewrites', 'click', 'ask', 'names', 'counts',
     'replace', 'whether', 'who', 'what', 'which', 'how', 'why', 'our', 'own', 'its', 'one', 'both', 'several',
     'many', 'much', 'bump', 'look', 'bring', 'let', 'new', 'old', 'last', 'first', 'recent', 'recently', 'ready', 'single', 'alive',
     'after', 'before', 'between', 'across', 'over', 'through', 'instead', 'per', 'via', 'without', 'with',
     'into', 'from', 'them', 'all', 'the', 'and', 'for', 'answers', 'wrote', 'chosen', 'stored', 'no', 'not',
     'tool', 'python', 'python3', 'clacoto', 'agent', 'signed', 'expiring', 'filtered', 'pinned', 'installed',
     'landed', 'failed', 'imported', 'missing', 'deleting', 'keeping', 'optional', 'self', 'contained'})


def tool_usage_decisions_signals() -> list:
    """Contributed signals from every extension that declares a `usage_signals` provider.

    Search: contributed signals from extensions, usage signals gather, signals pip mode

    One route, both install modes — the extension resolver
    (`clacoto.clacoto.clacoto_extensions.clacoto_extensions_usage_signal_providers`): the
    `usage_signals = "module:func"` field of the `clacoto.extensions` registrations (the pip
    mode: a consumer venv with the layer pinned sees its extensions' signals), and the
    `usage_signals` rows of the installed plugins' sidecar (the plugin mode). A checkout where
    no registration answers at all still gets the harness contribution: the name-based walk of
    `claude_hook_ext_*` modules (`claude_plugin_ext`) — the floors' route, kept only as the
    fallback it is. No extension — an empty list, nothing contributed. Each record is normalized
    to the versioned schema (see `docs/reference/project_usage_contract.md` §3); a malformed record is dropped,
    a provider that throws is skipped — an extension never knocks the report down. Two providers
    naming the same records (a plugin both pip-installed and floored) are counted once: rows
    deduplicate by their content.

    Returns:
        list: normalized signal dicts `{source, ts, session, project, kind, what, minutes,
        card, note, version}`; `what` is the intent text (query/what), `minutes` a float.
    """
    rows, _providers = _gather_signals()
    return rows


def tool_usage_decisions_signals_check() -> dict:
    """The signals probe: every source, its row count, its import or call failure — `--signals-check`.

    Search: usage signals probe, signals sources check, extension import failures

    Returns:
        dict: `{providers: [{name, mode, ref, rows, error}], total, deduped, harness}` —
        `mode` is 'entry point', 'plugin sidecar' or 'harness floors' (the fallback, used only
        when the resolver discovered no provider at all), `rows` the normalized count that
        provider contributed before dedup, `error` the import/call failure naming why a provider
        contributed nothing, `deduped` the rows two addresses named identically (counted once).
    """
    rows, providers = _gather_signals()
    return {'providers': providers, 'total': len(rows),
            'version': TOOL_USAGE_SIGNALS_VERSION,
            'deduped': sum(int(one.get('rows') or 0) for one in providers) - len(rows),
            'harness': any(one['mode'] == 'harness floors' for one in providers)}


def tool_usage_decisions_signals_text() -> str:
    """The probe in words — one block for `cct usage --signals-check` from either entry.

    Search: signals probe text, signals check human readable, provider list with failures
    """
    check = tool_usage_decisions_signals_check()
    lines = [f"signals version {check['version']}; {check['total']} unique rows from "
             f'{len(check["providers"])} source(s)']
    for one in check['providers']:
        state = f'{one["rows"]} rows' if one['call_ok'] else f'FAILED: {one["error"]}'
        lines.append(f"  [{one['mode']}] {one['name']}  {one['ref']}  ->  {state}")
    if not check['providers']:
        lines.append('  no provider discovered — neither an extension registration with a '
                     '`usage_signals` field, nor a plugin sidecar row, nor a `claude_hook_ext_*` '
                     'module on the floors: the loop cannot close here (docs/rule/extension_contract.md` §4)')
    if check['deduped']:
        lines.append(f"  {check['deduped']} row(s) arrived through two addresses and counted once")
    return '\n'.join(lines)



def tool_usage_decisions_inventory(root: str = '') -> list:
    """The real tool catalog as the report's inventory rows `[{module, summary, path}]`.

    Search: decisions report inventory, the real tool catalog for the report, report inventory rows

    The rows every report call must pass so the topic check judges against what the machine's
    search actually indexes: the project's own tool roots, the installed extensions' floors,
    the shared layer — the one root resolver `tool_find_roots` (extra=`root` when the caller
    names one). `root` is a project root or a tool root: a project root expands to its real
    tool directories (`.clacoto/tools` first), so the project's tools reach the check too.
    A `root` that is the home folder is the machine-wide report: its extra floors are the
    tool directories of the registered projects (`_tool_stats_project_roots`), and the home
    folder itself is never walked; the shared layer is its own there. Records fold to one row per module, the first record's
    summary riding.

    Returns:
        list: `[{'module', 'summary', 'path', 'project_owned', 'same_project'}]`; empty — the
        floor walk failed (an unchecked report stays what it was: journal-only topics).
        `same_project` marks a row whose file lies under the reported project root — the
        shared layer and another project's/extension's floor are not the same project.
    """
    from clacoto.project.project import clacoto_tool_dirs
    from clacoto.tool_.tool_catalog import tool_catalog_module_name
    from clacoto.tool_.tool_find_roots import tool_find_roots

    extra = None
    machine = bool(root) and Path(root).resolve() == Path.home().resolve()
    if root:
        if machine:
            from clacoto.tool_.tool_stats_base import _tool_stats_project_roots
            floors = []
            for row in _tool_stats_project_roots():
                floors.extend(str(one) for one in clacoto_tool_dirs(row.get('root') or ''))
            # The home is never walked; with no registered project the null device keeps the
            # resolver from falling back to its cwd auto-root.
            extra = floors or [os.devnull]
        else:
            extra = [str(one) for one in clacoto_tool_dirs(root)] or [root]
    try:
        bases, _skipped = tool_find_roots(extra=extra)
    except Exception:  # noqa: BLE001 — an unresolvable catalog leaves the report unchecked
        return []
    out, seen = [], set()
    owner = Path(root).resolve() if root and Path(root).is_dir() else None
    for base in bases:
        # Absence claims ("never shown, never run") belong to the project's OWN floors: the
        # shared layer's default floor rides in every report for the topic check and the
        # accepted-name check, but a CONSUMER project must not retire the layer — while a report
        # OF the layer (its checkout is the root) owns it outright. Extension floors are the
        # machine's installed tools: their claims stand wherever they are indexed.
        floor = Path(base['base']).resolve() if base.get('base') else None
        # The machine-wide report speaks for the layer too: it is one of the projects it shows.
        owned = (machine or not base.get('default')
                 or (owner is not None and floor is not None and floor == owner))
        for record in base['records'] or []:
            if record.get('kind') != 'func':
                continue
            where = str(record.get('where') or '')
            if not where.endswith('.py'):
                continue
            module = tool_catalog_module_name(where)
            if not module or module in seen:
                continue
            seen.add(module)
            where_path = (Path(base['base']) / where).resolve()
            out.append({'module': module, 'summary': str(record.get('summary') or ''),
                        'path': str(where_path), 'project_owned': owned,
                        'same_project': bool(owner is not None and (where_path == owner
                                                                    or owner in where_path.parents)),
                        'exit': record.get('exit') or {},
                        'rare': bool(record.get('rare'))})
    return out


def tool_usage_decisions(events: list, inventory: list | None = None, signals: list | None = None,
                         state: dict | None = None, now: float | None = None,
                         jaccard: float | None = None, remove_days: int = TOOL_USAGE_DECISIONS_REMOVE_DAYS,
                         days: int = 0, scope: str = 'project', weights: dict | None = None,
                         search=None, light: bool = False, with_synthetic: bool = False,
                         projects: set | None = None) -> dict:
    """The unified tool-decisions report: every signal weighed together, ranked, settled.

    Args:
        events: journal events (`tool_usage_load`), all kinds.
        inventory: `[{'module', 'summary'}]` — the project's tools; without it the
            shown-not-run and retire decisions are skipped (no listing to judge).
        signals: contributed signals (`tool_usage_decisions_signals`); empty — journal only.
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
        projects: the project names this report is about (the project CLIs pass their journal
            labels + the root's name). The retro store is machine-wide; in a project report a
            signal naming one of these projects is OWN evidence and stands alone, while a
            foreign-project note stands only when REPEATED across cards (an intent seen twice is
            a real need, once is a note). `None` — nothing is own: only repeated intents stand
            (the machine view, `--all-projects` and the base's own report). Either way the topic
            check (inventory) still judges every new candidate.

    Returns:
        dict: the versioned report `{version, generated, days, scope, jaccard, remove_days,
        weights, archive_days, finds, counts, decisions, ready_to_close, settled, archived,
        rejected}`.
        `decisions` — active rows
        (status `new`, including re-opened settled ones; rejected, hidden `later`, archived and
        settled rows stand elsewhere), each `{id, kind, key, title, status, weight, occurrences, sessions,
        projects, days, first_t, last_t, first, last, minutes, marks, evidence, nearest, suggest}`.
        `marks` — one `[t, project, who]` entry per piece of evidence (who: 0 the journal,
        1 a contributed signal): the stamps behind the row, so a renderer (the Retro section)
        can bucket a decision per day×project without a second grouping of its own.
        `ready_to_close` — accepted improve/fix rows quiet since their settle time (suggest
        `done`); `settled` — accepted (create awaiting its tool) and done rows. A settled row
        carries `settled_t`/`settled`/`settle_note`; `rejected` — rows the owner refused, kept so
        that a repeated need shows its answer; a re-opened row carries `reopened: True`
        and only post-settle evidence. `archived` — active rows whose last signal is older than
        `loop.archive_days`; they leave the active list and carry `archived_t`/`archived`.
    """
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_clusters

    now = time.time() if now is None else now
    weights = {**TOOL_USAGE_DECISIONS_WEIGHTS, **(weights or {})}
    threshold = TOOL_USAGE_DECISIONS_JACCARD if jaccard is None else jaccard
    signals = [s for s in (_signal_normalize(x) for x in (signals or [])) if s is not None]
    # A project-scoped report knows whose evidence is whose: the store is machine-wide, and a
    # foreign card's one-off note is not this project's decision; a REPEATED intent is (it is a
    # real need wherever the card worked). `projects=None` (the machine view) judges no signal as
    # own, so only repeated intents stand on their own there.
    wanted = {str(one).lower() for one in projects if one} if projects is not None else None
    state = tool_usage_decisions_state_keep(state, now=now) if state else {}
    # Rule 1 — synthetic events are not evidence: drop bench / A-B probes marked at the source
    # and DSH card searches (also old unmarked records, judged by the record-decidable rules).
    # A session-less event is not blanket-dropped (real intents sometimes lack a session id);
    # the probe-like ones fall to the junk filter and the topic check below.
    if not with_synthetic:
        events = [e for e in events if tool_usage_event_live(e)]
    vocab = _inventory_vocab(inventory) if inventory else None
    # One key per tool in the shown-vs-run join: the journal carries `clacoto.`-prefixed layer
    # names and short stems too; unnormalized they split one tool into several "never run" rows.
    short_map = tool_usage_short_map(inventory)
    runs_at = [(e.get('t', 0), tool_usage_name_key(e.get('name', ''), short_map))
               for e in events if e.get('kind') == 'run']
    weak = [e for e in events if e.get('kind') == 'find' and e.get('weak')]
    clusters = tool_usage_weak_clusters(weak, runs_at, jaccard=threshold, now=now,
                                        with_queries=True)

    decisions: list[dict] = []
    by_key: dict[str, dict] = {}
    for cluster in clusters:
        query = cluster['examples'][0] if cluster['examples'] else cluster['key']
        if _junk_query(query):                       # too short / punctuation / a lone name
            continue
        if vocab is not None and not _topic_affinity(query, vocab):
            continue                                 # not about this project's tools
        target = None
        if cluster['class'] != 'no_tool':
            hit = str((cluster.get('best') or {}).get('hit') or '')
            target = _improve_target(query, hit, inventory)
        kind = (TOOL_USAGE_DECISION_IMPROVE if target else TOOL_USAGE_DECISION_CREATE)
        decision = _cluster_decision(cluster, kind, now, weights)
        if target:
            decision['improve_tool'] = str(target.get('module') or '')
        decisions.append(decision)
        by_key.setdefault(decision['key'], decision)
    _merge_signals(decisions, by_key, signals, now, weights, threshold, vocab,
                   meaning=not light, own=wanted)
    decisions.extend(_crash_decisions(events, signals, now, weights, inventory, short_map))
    if inventory:
        decisions.extend(_idle_decisions(events, inventory, by_key, days, remove_days, now,
                                         weights, short_map))
    decisions.extend(_memory_decisions(now, weights, light, inventory))
    decisions.extend(_chain_decisions(events, now, weights, {d['id'] for d in decisions}))
    _apply_state(decisions, state, now, inventory, events, signals, weights, threshold, short_map)
    from clacoto_tools.config_.config_retro import config_retro_archive_days
    archive_days = config_retro_archive_days()
    for decision in decisions:
        if decision.get('status') != 'new':
            continue
        if decision['kind'] == TOOL_USAGE_DECISION_REMOVE:
            continue            # a retire date is not fresh evidence: the row stays listed as before
        last_t = float(decision.get('last_t') or 0)
        if last_t and now - last_t >= archive_days * 86400:
            decision['status'] = 'archived'
            decision['archived_t'] = int(now)
            decision['archived'] = _day(now)
    if not light:
        namespaces = _inventory_namespaces(inventory)
        for decision in decisions:
            if decision['status'] != 'new':
                continue                         # settled rows need no expensive lookup
            if decision['kind'] in (TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_IMPROVE):
                decision['nearest'] = _nearest_tools(decision.get('query', ''), search)
            if decision['kind'] == TOOL_USAGE_DECISION_CREATE and not decision.get('chain_id'):
                _reclassify_create(decision, inventory)
            if decision['kind'] == TOOL_USAGE_DECISION_CREATE and not decision.get('chain_id'):
                _create_with_ready_tool(decision, events, short_map)
            if decision['status'] != 'new':
                continue
            if (decision['kind'] == TOOL_USAGE_DECISION_CREATE and not decision.get('suggest')
                    and not decision.get('chain_id')):
                decision['suggest'] = _suggest_name_place(decision.get('query', ''),
                                                          decision['projects'], namespaces)
    _attach_search_looks(decisions, events, short_map)
    _join_improves(decisions, inventory, short_map, now, weights)
    _improve_reasons(decisions, events, short_map, inventory)
    for decision in decisions:
        decision['project_names'] = _decision_project_names(decision)
    def _rank_stamp(decision: dict) -> float:
        # A retire row is dated the day it became a candidate; its place keeps the build stamp
        # so the order of the rows does not move when that date changes.
        return now if decision['kind'] == TOOL_USAGE_DECISION_REMOVE else decision['last_t']
    rank = lambda d: (-d['weight'], _kind_order(d['kind']), -_rank_stamp(d), d['key'])  # noqa: E731
    decisions += _answered_rows(state, decisions, projects if scope == 'project' else None)
    active = sorted((d for d in decisions if d['status'] == 'new'), key=rank)
    ready = sorted((d for d in decisions if d['status'] == 'ready_to_close'), key=rank)
    settled = sorted((d for d in decisions if d['status'] in ('accepted', 'done')), key=rank)
    archived = sorted((d for d in decisions if d['status'] == 'archived'), key=rank)
    rejected = sorted((d for d in decisions if d['status'] == 'rejected'), key=rank)
    counts = _report_counts(active, ready, settled, archived,
                            found=sum(1 for d in decisions if d['status'] == 'found'))
    settle_log = []
    for did, entry in (state or {}).items():
        if not isinstance(entry, dict):
            continue
        action = str(entry.get('action') or '')
        try:
            stamp = int(entry.get('ts') or 0)
        except (TypeError, ValueError):
            stamp = 0
        if not stamp or action not in ('accept', 'reject', 'later', 'snooze', 'done'):
            continue
        settle_log.append({'id': did, 'action': action, 'ts': stamp,
                           'date': _day(stamp), 'name': str(entry.get('name') or ''),
                           'weight': entry.get('weight', 0), 'note': str(entry.get('note') or '')})
    settle_log.sort(key=lambda row: (-row['ts'], row['id']))
    finds = [e for e in events if e.get('kind') == 'find']
    # `days` in the contract is the window the events were loaded for; with no window asked (0 —
    # all time) it reports the span the journal actually covers, not a bare zero.
    return {'version': TOOL_USAGE_DECISIONS_VERSION, 'generated': int(now),
            'days': days or _days_span(events),
            'scope': scope, 'jaccard': threshold,
            'remove_days': remove_days, 'weights': weights,
            'archive_days': archive_days,
            'later_days': tool_usage_decisions_answer_later_days(),
            'later_growth': TOOL_USAGE_DECISIONS_LATER_GROWTH,
            'finds': {'total': len(finds), 'weak': sum(1 for e in finds if e.get('weak')),
                      'zero': sum(1 for e in finds if not e.get('hits'))},
            'counts': counts, 'decisions': active,
            'ready_to_close': ready, 'settled': settled, 'archived': archived,
            'rejected': rejected, 'settle_log': settle_log}


def tool_usage_decisions_complete(decision: dict, root: str = '') -> list[str]:
    """Fill the task-text fields a stored decision row lacks, cheaply; return the still missing.

    Search: complete stored decision row for task text, fill nearest suggest memory decision

    The stored model normally carries every field the full build gave a row. An older or
    partial row may lack `nearest`, `suggest` or `memory`; those are derived for this one
    decision from its own query and evidence (the same helpers the full build uses) instead of
    rebuilding the whole report. The returned names are fields that still need a full build.
    """
    missing = []
    query = decision.get('query') or decision.get('title') or decision.get('key') or ''
    evidence = decision.get('evidence') or {}
    if decision.get('nearest') is None:
        try:
            decision['nearest'] = _nearest_tools(query, None)
        except Exception:                                  # noqa: BLE001 — a fallback caller builds
            missing.append('nearest')
    if decision.get('suggest') is None:
        try:
            if decision.get('kind') == TOOL_USAGE_DECISION_CREATE:
                inventory = tool_usage_decisions_inventory(root)
                decision['suggest'] = _suggest_name_place(
                    query, decision.get('projects') or 1, _inventory_namespaces(inventory))
            else:
                decision['suggest'] = {}
        except Exception:                                  # noqa: BLE001 — a fallback caller builds
            missing.append('suggest')
    if 'memory' not in decision and isinstance(evidence.get('memory'), list) and evidence['memory']:
        item = evidence['memory'][0] if isinstance(evidence['memory'][0], dict) else {}
        decision['memory'] = {'intent': item.get('intent'), 'source': item.get('source')}
    if not isinstance(decision.get('evidence'), dict):
        missing.append('evidence')
    if isinstance(evidence.get('memory'), list) and evidence['memory'] and 'memory' not in decision:
        missing.append('memory')
    if (decision.get('memory') or {}).get('source') == 'other-tool' and 'search_words' not in decision:
        missing.append('search_words')
    if decision.get('improve_from_create') and 'improve_tool' not in decision:
        missing.append('improve_tool')
    return missing


def tool_usage_decisions_reconcile(report: dict, state: dict | None = None,
                                   now: float | None = None) -> dict:
    """Re-derive a stored decisions report against the current settle state, without rebuilding it.

    Search: reconcile stored decisions report with the settle state, update decisions report counts

    The stored model is what the Retro page serves. A settle writes the state file first; this
    applies that state to the rows already in the report (moving accepted/rejected/ready rows
    between lists and correcting the counts and settle log), so a report built before the
    answer agrees with it. Evidence is not collected again: the rows keep the fields the full
    build gave them. `archived` rows are kept as archived; the `found` count is preserved
    because found rows are not stored.
    """
    if not isinstance(report, dict) or not report:
        return report
    now = time.time() if now is None else now
    if state is None:
        state = tool_usage_decisions_state_load()
    state = tool_usage_decisions_state_keep(state, now=now)
    weights = {**TOOL_USAGE_DECISIONS_WEIGHTS, **(report.get('weights') or {})}
    threshold = report.get('jaccard')
    threshold = TOOL_USAGE_DECISIONS_JACCARD if threshold is None else threshold
    rows, seen = [], set()
    for key in ('decisions', 'ready_to_close', 'settled', 'rejected'):
        for row in report.get(key) or []:
            if not isinstance(row, dict) or row.get('id') in seen:
                continue
            seen.add(row.get('id'))
            rows.append(copy.deepcopy(row))
    entries = dict(state or {})
    for row in rows:
        # A joined row whose every member is answered is answered: the answers may stand under
        # the ids of its members alone, given before the members were joined.
        answers = [entries.get(one) for one in row.get('members') or []]
        if row.get('id') not in entries and answers and all(isinstance(one, dict) for one in answers):
            entries[row.get('id')] = max(answers, key=lambda one: float(one.get('ts') or 0))
    needs_state = []
    for row in rows:
        entry = entries.get(row.get('id'))
        try:
            entry_ts = int(entry.get('ts') or 0) if isinstance(entry, dict) else 0
        except (TypeError, ValueError):
            entry_ts = 0
        if (isinstance(entry, dict) and entry.get('action') in TOOL_USAGE_DECISIONS_SETTLE_ACTIONS
                and entry_ts and int(row.get('settled_t') or 0) == entry_ts):
            # The row already carries this settlement's stamp: a fresh build may have re-opened
            # it on post-settle evidence, which this evidence-free pass cannot see — keep it.
            continue
        needs_state.append(row)
    _apply_state(needs_state, entries, now, [], [], [], weights, threshold, None)
    rank = lambda d: (-d['weight'], _kind_order(d['kind']),  # noqa: E731
                      -float(d.get('last_t') or 0), d.get('key', ''))
    active = sorted((d for d in rows if d.get('status') == 'new'), key=rank)
    ready = sorted((d for d in rows if d.get('status') == 'ready_to_close'), key=rank)
    settled = sorted((d for d in rows if d.get('status') in ('accepted', 'done')), key=rank)
    archived = list(report.get('archived') or [])
    rejected = sorted((d for d in rows if d.get('status') == 'rejected'), key=rank)
    counts = _report_counts(active, ready, settled, archived,
                            found=int((report.get('counts') or {}).get('found') or 0))
    settle_log = []
    for did, entry in (state or {}).items():
        if not isinstance(entry, dict):
            continue
        action = str(entry.get('action') or '')
        try:
            stamp = int(entry.get('ts') or 0)
        except (TypeError, ValueError):
            stamp = 0
        if not stamp or action not in ('accept', 'reject', 'later', 'snooze', 'done'):
            continue
        settle_log.append({'id': did, 'action': action, 'ts': stamp, 'date': _day(stamp),
                           'name': str(entry.get('name') or ''),
                           'weight': entry.get('weight', 0),
                           'note': str(entry.get('note') or '')})
    settle_log.sort(key=lambda row: (-row['ts'], row['id']))
    return {**report, 'counts': counts, 'decisions': active, 'ready_to_close': ready,
            'settled': settled, 'archived': archived, 'rejected': rejected,
            'settle_log': settle_log}



def tool_usage_decisions_find(report: dict, decision_id: str) -> dict | None:
    """Find a decision row by its id or by any of its member ids (a joined improve row).

    Search: find a decision row by id, resolve an old member id, joined improve row lookup

    The report's active, ready-to-close and settled lists are searched in that order, so an
    active row wins over an old settlement with the same id; the row itself is returned, never a
    copy, so callers see `members` and `applies`.
    """
    pool = (list((report or {}).get('decisions') or [])
            + list((report or {}).get('ready_to_close') or [])
            + list((report or {}).get('settled') or []))
    for row in pool:
        if isinstance(row, dict) and row.get('id') == decision_id:
            return row
    for row in pool:
        if isinstance(row, dict) and decision_id in (row.get('members') or []):
            return row
    return None


def tool_usage_decisions_member_view(decision: dict, member_id: str) -> dict:
    """The apply fields of one joined member on its decision row, as a copy, for `--apply <member>`.

    Search: apply one joined memory member, member view of a joined decision, old member id apply

    A memory proposal keeps its one-command `--apply <member id>`; the joined row stores each
    member's module, Search words, memory and record under `applies`. A member that has no such
    entry (the common tool-level row) returns the row unchanged.
    """
    if not decision or not member_id or member_id == decision.get('id'):
        return decision
    for option in decision.get('applies') or []:
        if not isinstance(option, dict) or option.get('id') != member_id:
            continue
        view = copy.deepcopy(decision)
        for field in ('module', 'search_words', 'memory', 'queries', 'path', 'record'):
            if field in option:
                view[field] = copy.deepcopy(option[field])
        view['id'] = member_id
        return view
    return decision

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
        dict: `{ok, id, action, task, state}`; `ok` False on an unknown action or id, on a
        failed save (with an `error` naming the file), `task` the English task text on accept
        (empty otherwise).

    Search: settle a tool decision, accept reject later done a tool, mark a decision done.
    """
    if action not in ('accept', 'reject', 'later', 'done'):
        return {'ok': False, 'id': decision_id, 'action': action,
                'task': '', 'error': 'action must be accept, reject, later or done'}
    if action in ('done', 'reject') and not str(note or '').strip():
        return {'ok': False, 'id': decision_id, 'action': action, 'task': '',
                'error': f'What was done? Pass --note with what was done for {action}.'}
    report = report or {}
    decision = tool_usage_decisions_find(report, decision_id)
    stamp = int(now if now is not None else report.get('generated') or time.time())
    if decision is None:
        if action != 'done':
            return {'ok': False, 'id': decision_id, 'action': action,
                    'task': '', 'error': 'no such decision in the current report'}

        def build_done(prior):
            # The evidence aged out of the report window, but the settlement is known: close it.
            if not isinstance(prior, dict):
                return None
            return {'action': 'done', 'note': note, 'ts': stamp,
                    'weight': prior.get('weight', 0), 'name': prior.get('name', ''),
                    'done': True, **({'row': prior['row']} if prior.get('row') else {})}

        saved = tool_usage_decisions_state_change(decision_id, build_done, path, now=stamp)
        if saved is None:
            return {'ok': False, 'id': decision_id, 'action': action,
                    'task': '', 'error': 'no such decision in the current report'}
        if 'error' in saved:
            return {'ok': False, 'id': decision_id, 'action': action,
                    'task': '', 'error': saved['error']}
        _chain_decision_dismiss((saved or {}).get('row') if isinstance(saved, dict) else None,
                                action, stamp)
        return {'ok': True, 'id': decision_id, 'action': action, 'task': '',
                'state': tool_usage_decisions_state_keep(tool_usage_decisions_state_load(path),
                                                         now=stamp)}

    def build(prior):
        name = (decision.get('suggest') or {}).get('name', '') or (prior or {}).get('name', '')
        return {'action': action, 'note': note, 'ts': stamp,
                'weight': decision['weight'], 'name': name, 'done': action == 'done'}

    def build_own(prior):
        # The row itself rides with its answer: when the journal forgets the searches behind it,
        # the page still shows what was decided. Its other ids point at the same answer without it.
        return {**build(prior), 'row': {key: copy.deepcopy(decision[key]) for key in _ANSWER_FIELDS
                                        if decision.get(key) is not None}}

    own = str(decision.get('id') or decision_id)
    # A joined improve row is settled as the row id, its tool-level id and every member id in
    # one locked write: a reader never sees half an answer, and an old member id resolves the
    # same row. Earlier single-member settlements remain valid; a settled member is not part of
    # a later active joined row.
    ids = list(dict.fromkeys(
        [str(decision_id), str(decision.get('id') or '')]
        + [str(one) for one in (decision.get('members') or [])]))
    ids = [one for one in ids if one]
    saved = tool_usage_decisions_state_change_many(
        ids, lambda entry_id, prior: (build_own if entry_id == own else build)(prior), path,
        now=stamp)
    if isinstance(saved, dict) and 'error' in saved:
        return {'ok': False, 'id': decision_id, 'action': action,
                'task': '', 'error': saved['error']}
    if not saved:
        return {'ok': False, 'id': decision_id, 'action': action,
                'task': '', 'error': 'no such decision in the current report'}
    _chain_decision_dismiss(decision, action, stamp)
    task = tool_usage_decisions_task(decision) if action == 'accept' else ''
    return {'ok': True, 'id': decision_id, 'action': action, 'task': task,
            'state': tool_usage_decisions_state_keep(tool_usage_decisions_state_load(path),
                                                     now=stamp)}


def tool_usage_decisions_task(decision: dict) -> str:
    """A ready English task text for a subagent: name, place, nearest tools, evidence, layer rules.

    Search: the ready task text for a tool decision, a subagent task for a new tool, name place nearest tools.
    """
    suggest = decision.get('suggest') or {}
    improve = decision['kind'] == TOOL_USAGE_DECISION_IMPROVE
    target = (decision.get('improve_tool') or decision['key']) if improve else ''
    name = suggest.get('name') or decision['key']
    place = suggest.get('place') or 'the project tools or the shared layer (see docs/rule/naming.md)'
    if improve:
        lines = [f"Task: improve — {decision.get('title') or target}",
                 f"Decision id: {decision['id']}  (weight {decision['weight']})",
                 f"Target tool: {target}",
                 'Improve the existing tool — do not create a separate tool for this intent.']
        reason = decision.get('reason') or ('misdescription' if improve else '')
        lines.append(f"Reason: {reason}")
        if reason == 'ranking':
            if decision.get('instead'):
                lines.append(f"Instead tool: {decision['instead']}")
            lines += [
                'Ranking was wrong: these searches wanted another tool instead of this one.',
                'Take the common words away from this tool\'s Search: line and give them to the '
                'instead tool\'s Search: line; keep both tools\' own searches ranking first; do not '
                'change the ranking code.']
            if decision.get('instead'):
                lines.append('Verify with `cct find --probe "<phrase>"`: the instead tool comes first '
                             'for these phrases, this tool still comes first for its own searches.')
        else:
            lines += [
                'The search offered the tool and the agent did not take it: its description is wrong '
                'for these phrases.',
                'The tool fits the phrases: add their words to its Search: line (and summary when '
                'the summary is misleading); do not create a separate tool. Verify each phrase with '
                '`cct find --probe "<phrase>"`: the tool comes first with confidence at least 80 %.',
                'The tool does not fit them: take the common words out of its Search: line. Verify '
                'with the same command that the tool is no longer offered for these phrases and is '
                'still found for its own need.']
        phrases = _decision_phrases(decision)
        if phrases:
            lines.append('Phrases behind this decision:')
            lines += [f'  - {phrase}' for phrase in phrases]
        if decision.get('missing'):
            lines.append(f"Missing option or behaviour: {decision['missing']}")
        lines.append(f"Tool place: {place} (its module path is {target}).")
    else:
        lines = [f"Task: {decision['kind']} — {decision.get('title') or decision['key']}",
                 f"Decision id: {decision['id']}  (weight {decision['weight']})"]
        if decision.get('chain_id'):
            lines.append(f"Chain that ran: {' → '.join(decision.get('chain_tools') or [])}")
            lines.append(f"It ran {decision.get('occurrences', 0)} times on "
                         f"{decision.get('days', 0)} different days — the days are its threshold, "
                         "one session is enough. Join the chain into one command: that is the tool "
                         "to create.")
        if not (decision.get('chain_id') and not suggest.get('name')):
            lines += [f"Suggested name: {name}", f"Suggested place: {place}",
                      f"Scope: {suggest.get('scope', 'project')} — naming rules: docs/rule/naming.md "
                      "(project packages keep the trailing underscore; the layer keeps it when in doubt)."]
    nearest = decision.get('nearest') or []
    if nearest:
        lines.append('Nearest existing tools (check before writing — reuse if one fits):')
        lines += [f"  - {t['key']}: {t['summary']}" for t in nearest]
    lines.append('Evidence:')
    lines += [f'  {line}' for line in _evidence_lines(decision)]
    memory = decision.get('memory') or {}
    applies = decision.get('applies') or []
    if memory.get('source') == 'other-tool' and decision.get('search_words'):
        lines += ['', 'Search-line improvement (apply with one command):']
        rows = applies or [{'id': decision['id'], 'module': decision.get('module'),
                            'search_words': decision.get('search_words')}]
        for option in rows:
            if not option.get('id') or not option.get('search_words'):
                continue
            lines += [f"  tool: {option.get('module') or decision.get('module')}",
                      f"  add to its Search: line: {', '.join(option.get('search_words') or [])}",
                      f"  apply: cct usage --apply {option['id']}  (edits the Search line, runs the probe",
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
    lines += ['', 'Layer rules (docs/rule/code.md):',
              '  - encapsulate the logic in one module; no smeared duplicates;',
              '  - a test next to the code (NAME_test.py) on synthetic data;',
              '  - a "Search:" line in the docstring so the intent is findable;',
              '  - public functions above private ones; the __main__ guard last;',
              f'  - verify `cct find "{decision.get("title") or name}"` returns the '
              f'{"improved" if improve else "new"} tool.',
              '', 'When the work is finished, close the proposal:',
              f"  cct tool_.tool_usage --decide {decision['id']} done"]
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
    if counts.get('archived'):
        head += f"; {counts['archived']} archived"
    lines = [head + ':']
    if not decisions:
        lines.append('  none — no signal in the window')
    shown = decisions[:top] if top else decisions
    for decision in shown:
        lines.append('')
        status = '  [reopened]' if decision.get('reopened') else ''
        lines.append(f"  {decision['id']}  {decision['kind']}  weight {decision['weight']}{status}")
        if decision['kind'] == TOOL_USAGE_DECISION_IMPROVE and decision.get('reason'):
            extra = f", instead {decision['instead']}" if decision.get('instead') else ''
            lines.append(f"    reason: {decision['reason']}{extra}")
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
    archived = report.get('archived', [])
    if archived:
        lines += ['', f"Archived: {counts.get('archived', 0)} with no new signal for "
                      f"{report.get('archive_days', '?')} days (left the active list; new "
                      "evidence returns them):"]
        for decision in archived:
            lines.append(f"  {decision['id']}  {decision['kind']}  archived "
                         f"{decision.get('archived', '?')}  {decision.get('title') or decision['key']}")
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
                                 with_synthetic: bool = False, root: str = '',
                                 projects: set | None = None) -> str:
    """The cheap one-line summary for a hook: "N new tool decisions (create X, improve Y, fix Z)".

    Light decisions (no nearest-tools lookup, no name suggestion), cached keyed by the
    journal and state mtimes plus the project root, the inventory stamp and the signals
    fingerprint (see `tool_usage_decisions_pending_info`), so a repeat call is a file read.
    Exit code is always 0.

    Search: pending tool decisions count, the hook decisions summary, N new tool decisions.
    """
    return tool_usage_decisions_pending_info(
        events, inventory, signals, state, days, scope, jaccard, cache,
        journal_mtime=journal_mtime, with_synthetic=with_synthetic, root=root,
        projects=projects)['line']


def tool_usage_decisions_pending_info(events: list, inventory: list | None = None,
                                      signals: list | None = None,
                                      state: dict | None = None, days: int = 0,
                                      scope: str = 'project', jaccard: float | None = None,
                                      cache: bool = True, journal_mtime: float | None = None,
                                      with_synthetic: bool = False, root: str = '',
                                      projects: set | None = None) -> dict:
    """The pending line with the cache key it was served under: `{line, key, cached}`.

    `--pending --json` prints this — the hook and the person see WHICH report the line came
    from, so a stale cross-project line is now visible, not silent.

    Search: pending line with key, which report the pending line came from, pending cache key
    """
    state = state if state is not None else tool_usage_decisions_state_load()
    state = tool_usage_decisions_state_keep(state)
    key = _pending_key(journal_mtime, days, scope, jaccard, with_synthetic,
                       root=root, inventory=inventory, signals=signals)
    if cache:
        cached = _pending_cache_read(key)
        if cached is not None:
            return {'line': cached, 'key': key, 'cached': True}
    report = tool_usage_decisions(events, inventory, signals, state, days=days, scope=scope,
                                  jaccard=jaccard, light=True, with_synthetic=with_synthetic,
                                  projects=projects)
    counts = report['counts']
    line = (f"{counts.get('new', 0)} new tool decisions "
            f"(create {counts.get('new_create', 0)}, improve {counts.get('new_improve_description', 0)}, "
            f"fix {counts.get('new_fix', 0)})")
    if cache:
        _pending_cache_write(key, line)
    return {'line': line, 'key': key, 'cached': False}


def tool_usage_decisions_sections() -> dict:
    """What this tile contributes to the usage table: the tool-decisions report and the finder.

    Search: decisions report section provider, usage hub reads the decisions report, the findability
    probe finder.

    `probe` carries the layer's own finder: `tool_usage.tool_usage_catalog_probe` asks which catalog
    tools the search cannot surface, and the search is this tile's business too (`_nearest_tools`
    resolves it the same way) — the hub, which sits below the search floor, must not name it.
    Contributing here is the contract of `usage_signals` (`docs/rule/extension_contract.md` §4) turned one
    floor inward: the hub reads the table `tool_usage_sections` collects, it imports no tile.
    """
    def _finder(query: str, limit: int, root=None, roots=()):
        from clacoto.tool_.tool_find import tool_find
        return tool_find(query, limit=limit, root=root, roots=list(roots or []))

    return {'decisions': {'report': tool_usage_decisions, 'decide': tool_usage_decisions_decide,
                          'format': tool_usage_decisions_format,
                          'pending': tool_usage_decisions_pending, 'top': tool_usage_decisions_top,
                          'pending_info': tool_usage_decisions_pending_info,
                          'inventory': tool_usage_decisions_inventory,
                          'signals': tool_usage_decisions_signals, 'signals_check': tool_usage_decisions_signals_check,
                          'signals_check_text': tool_usage_decisions_signals_text,
                          'state_load': tool_usage_decisions_state_load,
                          'suggest_name': _suggest_name_place},
            'probe': {'find': _finder}}


def tool_usage_decisions_answer_later_days() -> int:
    """How many days a human `later` answer snoozes a decision (the loop setting, at least 1).

    Search: answer later days, snooze a tool decision, loop answer_later_days.
    """
    try:
        from clacoto.tool_.tool_loop_answer import tool_loop_answer_later_days
        return tool_loop_answer_later_days()
    except Exception:                        # noqa: BLE001 — a missing answer module keeps 7
        return 7


def tool_usage_decisions_answer_keep_days() -> int:
    """How many days an answer to a proposed tool is remembered (the loop setting, at least 1).

    Search: answer keep days, remember a tool answer, forget tool answers, loop answer_keep_days.
    """
    try:
        from clacoto.tool_.tool_loop_answer import tool_loop_answer_keep_days
        return tool_loop_answer_keep_days()
    except Exception:                        # noqa: BLE001 — a missing answer module keeps 90
        return 90


def _processed_days(setting: str) -> int:
    """The days an answered row stays shown, clamped to the declared bounds (default 7).

    Search: processed days setting, answered row shown days, badges processed days.
    """
    from clacoto_tools.config_.config_setting import config_setting_get
    try:
        number = int(config_setting_get(setting))
    except (TypeError, ValueError):
        number = 7
    return max(1, min(90, number))


def tool_usage_decisions_candidate_processed_days() -> int:
    """How many days an answered candidate stays shown (the day of the answer included).

    Search: candidate processed days, answered candidate shown for, badges.candidate_processed_days.
    """
    return _processed_days('badges.candidate_processed_days')


def tool_usage_decisions_proposal_processed_days() -> int:
    """How many days an answered proposal stays shown (the day of the answer included).

    Search: proposal processed days, answered proposal shown for, badges.proposal_processed_days.
    """
    return _processed_days('badges.proposal_processed_days')


def tool_usage_decisions_state_keep(state: dict, now: float | None = None,
                                    keep_days: int | None = None) -> dict:
    """The state without answers older than the keep-days setting; malformed entries stay.

    Search: forget old tool answers, filter expired decisions state, keep answers for days.
    """
    keep = tool_usage_decisions_answer_keep_days() if keep_days is None else keep_days
    return _tool_usage_decisions_store_state_keep(state, keep_days=keep, now=now)


def tool_usage_decisions_state_load(path: str = '', now: float | None = None,
                                    keep_days: int | None = None) -> dict:
    """The settled-decisions state with answers older than the keep-days setting left out.

    Search: load the decisions state, read settled tool decisions, the decisions state file.
    """
    keep = tool_usage_decisions_answer_keep_days() if keep_days is None else keep_days
    return _tool_usage_decisions_store_state_load(path, now=now, keep_days=keep)


def tool_usage_decisions_state_save(state: dict, path: str = '', now: float | None = None,
                                    keep_days: int | None = None) -> bool:
    """Save the state, physically dropping answers older than the keep-days setting.

    Search: save the decisions state, write settled decisions, drop forgotten answers.
    """
    keep = tool_usage_decisions_answer_keep_days() if keep_days is None else keep_days
    return _tool_usage_decisions_store_state_save(state, path, now=now, keep_days=keep)


def tool_usage_decisions_state_change(entry_id: str, build, path: str = '',
                                      now: float | None = None,
                                      keep_days: int | None = None):
    """Change one state entry, physically dropping answers older than the keep-days setting.

    Search: change one decisions state entry, locked read modify write decisions, update a settled decision entry.
    """
    keep = tool_usage_decisions_answer_keep_days() if keep_days is None else keep_days
    return _tool_usage_decisions_store_state_change(entry_id, build, path, now=now, keep_days=keep)


def tool_usage_decisions_state_change_many(entry_ids, build, path: str = '',
                                           now: float | None = None,
                                           keep_days: int | None = None):
    """Change several state entries under one lock, dropping answers older than the keep-days setting.

    Search: settle joined decision atomically, change many decision entries, one state write.
    """
    keep = tool_usage_decisions_answer_keep_days() if keep_days is None else keep_days
    return _tool_usage_decisions_store_state_change_many(entry_ids, build, path, now=now,
                                                         keep_days=keep)


# ── implementation details ──

def _gather_signals() -> tuple:
    """Call every discovered provider, normalize, deduplicate: `(rows, provider report rows)`.

    Failure-soft per provider — an import that already failed at discovery, a call that throws,
    a wrong-shaped answer: the provider row carries the reason, the walk continues with the next.
    """
    out, seen, report = [], set(), []
    providers = []
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions_usage_signal_providers
        providers = clacoto_extensions_usage_signal_providers()
    except Exception as exc:  # noqa: BLE001 — a broken discovery leaves the harness fallback
        providers = []
        report.append({'name': 'resolver', 'mode': 'entry point', 'ref': '', 'rows': 0,
                       'error': f'{type(exc).__name__}: {exc}'})
    for one in providers:
        count = 0
        row = {'name': one['name'], 'mode': one['mode'], 'ref': one['ref'], 'rows': 0,
               'call_ok': one.get('call') is not None, 'error': one.get('error') or ''}
        report.append(row)
        if one.get('call') is None:
            continue
        try:
            batch = one['call']()
        except Exception as exc:  # noqa: BLE001 — one extension's breakage is not the report's
            row['error'], row['call_ok'] = f'{type(exc).__name__}: {exc}', False
            continue
        if not isinstance(batch, (list, tuple)):
            row['error'] = f'the provider returned {type(batch).__name__}, not a list'
            row['call_ok'] = False
            continue
        for record in batch:
            normalized = _signal_normalize(record)
            if normalized is None:
                continue
            count += 1
            key = (normalized['source'], normalized['ts'], normalized['kind'],
                   normalized['what'], normalized['card'], normalized['minutes'])
            if key in seen:
                continue                       # the same record through a second address
            seen.add(key)
            out.append(normalized)
        row['rows'] = count
    # The core's own retro store: the IN hook ingests subagent retro blocks as decision
    # signals, never as trusted memory. It rides beside the plugins' providers and is deduped
    # by the same record key below.
    try:
        from clacoto.tool_.tool_retro_signal import tool_retro_signal_rows
        batch = tool_retro_signal_rows()
    except Exception:  # noqa: BLE001 — a broken core store contributes nothing
        batch = []
    if batch:
        row = {'name': 'retro', 'mode': 'core store', 'ref': 'tool_/tool_retro_signal.py',
               'rows': 0, 'call_ok': True, 'error': ''}
        report.append(row)
        count = 0
        for record in batch:
            normalized = _signal_normalize(record)
            if normalized is None:
                continue
            count += 1
            key = (normalized['source'], normalized['ts'], normalized['kind'],
                   normalized['what'], normalized['card'], normalized['minutes'])
            if key in seen:
                continue
            seen.add(key)
            out.append(normalized)
        row['rows'] = count
    if not providers:
        # The fallback for a checkout that lays the floors on the path: the harness walk.
        rows, harness_report = _gather_signals_harness(seen)
        out.extend(rows)
        report.extend(harness_report)
    return out, report


def _gather_signals_harness(seen: set) -> tuple:
    """The name-based floors walk (`claude_plugin_ext`) — the checkout fallback, failure-soft."""
    try:
        from clacoto.claude_ import claude_plugin_ext
    except ImportError:
        return [], []
    out, report = [], []
    try:
        modules = claude_plugin_ext.claude_plugin_ext_modules(
            claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK)
    except Exception as exc:  # noqa: BLE001 — a broken walk contributes nothing, and says why
        return [], [{'name': 'claude_plugin_ext', 'mode': 'harness floors', 'ref': 'sys.path',
                     'rows': 0, 'call_ok': False, 'error': f'{type(exc).__name__}: {exc}'}]
    for module in modules:
        func = getattr(module, TOOL_USAGE_SIGNALS_HOOK, None)
        if func is None:
            continue                                 # the module contributes no signals
        name = str(getattr(module, '__name__', module))
        row = {'name': name, 'mode': 'harness floors', 'ref': f'{name}:{TOOL_USAGE_SIGNALS_HOOK}',
               'rows': 0, 'call_ok': True, 'error': ''}
        report.append(row)
        try:
            batch = func()
        except Exception as exc:  # noqa: BLE001 — a throwing module is skipped by the contract
            row['error'] = f'{type(exc).__name__}: {exc}'
            continue
        if not isinstance(batch, (list, tuple)):
            row['error'] = f'the provider returned {type(batch).__name__}, not a list'
            continue
        for record in batch:
            normalized = _signal_normalize(record)
            if normalized is None:
                continue
            row['rows'] += 1
            key = (normalized['source'], normalized['ts'], normalized['kind'],
                   normalized['what'], normalized['card'], normalized['minutes'])
            if key in seen:
                continue                       # the same record through a second address
            seen.add(key)
            out.append(normalized)
    return out, report

def _project_name(label: str) -> str:
    """A project label or path → the project's name; the harness worktree copy → its project.

    `tool_usage_bash_owner` folds `<project>/.claude/worktrees/<copy>` to `<project>`, so a card
    that worked in a checkout copy is attributed like the checkout itself. A bare name answers
    itself. Empty in — empty out.
    """
    text = str(label or '').strip().rstrip('/')
    if not text:
        return ''
    if '/' not in text and not text.startswith('~'):
        return text.lower()
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
    try:
        return tool_usage_bash_owner(Path(text)).lower()
    except (OSError, ValueError):
        return text.rsplit('/', 1)[-1].lower()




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




def _same_tool_name(left, right, short_map: dict | None = None) -> bool:
    """Whether two journal/tool names are the same tool: full module, short stem, function form.

    `tool_usage_name_key` folds the layer prefix and expands a short key through the inventory;
    a short name still resolves by its last word when the inventory does not know it. A function
    key (`module:function`) is its module for a tool-level question.
    """
    lkey = tool_usage_name_key(str(left or ''), short_map).split(':', 1)[0].split('#', 1)[0]
    rkey = tool_usage_name_key(str(right or ''), short_map).split(':', 1)[0].split('#', 1)[0]
    if not lkey or not rkey:
        return False
    if lkey == rkey:
        return True
    if '.' not in lkey or '.' not in rkey:
        return lkey.rsplit('.', 1)[-1] == rkey.rsplit('.', 1)[-1]
    return False


def _improve_module_of(decision: dict, inventory: list | None, short_map: dict | None) -> str:
    """The tool-level module a decision speaks of, whatever name form its key/memory carries."""
    raw = decision.get('improve_tool') or decision.get('module') or decision.get('key') or ''
    raw = str(raw).split('#', 1)[0].split(':', 1)[0]
    if inventory:
        tool = _inventory_tool(inventory, raw)
        if tool and tool.get('module'):
            return str(tool['module'])
    return tool_usage_name_key(raw, short_map)


def _search_look_index(events: list, short_map: dict | None):
    """One pass over the journal: finds by (query, second), newest find per query, runs by session."""
    finds_by_key, latest_by_query, runs_by_session = {}, {}, {}
    for event in events:
        kind = event.get('kind')
        if kind == 'find':
            query = ' '.join(str(event.get('query') or '').split())
            if not query:
                continue
            stamp = int(float(event.get('t') or 0))
            finds_by_key[(query, stamp)] = event
            old = latest_by_query.get(query)
            if old is None or float(event.get('t') or 0) > float(old.get('t') or 0):
                latest_by_query[query] = event
        elif kind == 'run':
            sid = str(event.get('session') or '')
            runs_by_session.setdefault(sid, []).append(
                (float(event.get('t') or 0), str(event.get('name') or '')))
    sessions = {}
    for sid, rows in runs_by_session.items():
        rows.sort(key=lambda one: one[0])
        sessions[sid] = ([one[0] for one in rows], rows)
    return finds_by_key, latest_by_query, sessions


def _short_tool_name(name) -> str:
    """The display name of a tool: its last module word, without a layer prefix or function suffix."""
    text = str(name or '').split(':', 1)[0].split('#', 1)[0]
    for prefix in ('clacoto_tools.', 'clacoto.'):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text.rsplit('.', 1)[-1] if '.' in text else text


def _offered_look(event: dict, short_map: dict | None) -> list:
    """The tools a search showed, up to three, each once, with a percent when the row carries one.

    A new find row stores `offered` as `[tool, percent]` pairs in the order shown; an old row has
    no such field, so the names come from `hits`: the best hit has the percent
    of the search itself when it was written, the others none (never guessed).
    A search that found nothing offered nothing: its nearest tools stand in `closest`, as the same pairs.
    """
    rows, seen = [], set()
    raw = (event.get('offered') or event.get('closest')) if isinstance(event, dict) else None
    if isinstance(raw, (list, tuple)):
        for one in raw:
            tool, percent = '', None
            if isinstance(one, (list, tuple)) and one:
                tool = one[0]
                percent = one[1] if len(one) > 1 else None
            elif isinstance(one, dict):
                tool = one.get('tool') or one.get('name')
                percent = one.get('percent', one.get('confidence'))
            tool = str(tool or '').strip()
            key = tool_usage_name_key(tool, short_map)
            if not tool or key in seen:
                continue
            seen.add(key)
            try:
                value = None if percent is None else round(float(percent), 1)
            except (TypeError, ValueError):
                value = None
            rows.append({'tool': tool, 'name': _short_tool_name(tool), 'percent': value})
            if len(rows) >= 3:
                break
        if rows:
            return rows
    for hit in (event.get('hits') or []) if isinstance(event, dict) else []:
        tool = str(hit or '').strip()
        key = tool_usage_name_key(tool, short_map)
        if not tool or key in seen:
            continue
        seen.add(key)
        sure = event.get('confidence') if not rows else None   # the search's own percent is the best hit's
        rows.append({'tool': tool, 'name': _short_tool_name(tool),
                     'percent': round(float(sure), 1) if isinstance(sure, (int, float)) else None})
        if len(rows) >= 3:
            break
    return rows


def _first_run_after(event: dict, sessions: dict, short_map: dict | None) -> str:
    """The first tool run in the same session within the window that is among the search's hits."""
    import bisect
    hits = [str(hit) for hit in (event.get('hits') or []) if str(hit or '').strip()]
    if not hits:
        return ''
    times, runs = sessions.get(str(event.get('session') or ''), ([], []))
    if not runs:
        return ''
    start = float(event.get('t') or 0)
    end = start + TOOL_USAGE_WINDOW_MIN * 60
    place = bisect.bisect_left(times, start)
    while place < len(runs) and runs[place][0] <= end:
        name = runs[place][1]
        if any(_same_tool_name(name, hit, short_map) for hit in hits):
            return name
        place += 1
    return ''


def _outcome_look(run_name: str, event: dict, short_map: dict | None) -> list:
    """The Needs-table outcome shape for one search: the tool that ran, or an empty list."""
    if not run_name:
        return []
    offered = _offered_look(event, short_map)
    shown = any(_same_tool_name(run_name, one.get('tool'), short_map) for one in offered)
    return [{'kind': 'used' if shown else 'other',
             'label': 'Found tool used' if shown else 'Other tool',
             'count': 1, 'tool': _short_tool_name(run_name)}]


def _attach_search_looks(decisions: list, events: list, short_map: dict | None) -> None:
    """Put `offered` and `outcome` on every search behind every decision, in one journal pass."""
    finds_by_key, latest_by_query, sessions = _search_look_index(events, short_map)
    for decision in decisions:
        for item in (decision.get('evidence') or {}).get('search_journal') or []:
            if not isinstance(item, dict):
                continue
            for row in item.get('search_queries') or []:
                if not isinstance(row, dict):
                    continue
                query = ' '.join(str(row.get('query') or '').split())
                stamp = int(float(row.get('t') or 0))
                event = finds_by_key.get((query, stamp)) or latest_by_query.get(query)
                if event is None:
                    row['offered'] = row.get('offered') or []
                    row['outcome'] = row.get('outcome') or []
                    continue
                row['offered'] = _offered_look(event, short_map)
                row['outcome'] = _outcome_look(_first_run_after(event, sessions, short_map),
                                               event, short_map)


def _need_fits_better(event: dict, other: str, target: str, inventory: list | None) -> bool:
    """Whether `other` carries half of a search's topic words, and more of them than `target`."""
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    words = set(tool_usage_weak_tokens(str(event.get('query') or '')))
    ours, first = (len(words & _tool_topic_vocab(_inventory_tool(inventory, key) or {'module': key}))
                   for key in (other, target))
    return ours > first and ours * 2 >= len(words)


def _improve_reasons(decisions: list, events: list, short_map: dict | None,
                     inventory: list | None = None) -> None:
    """Set `reason` (and `instead` for ranking) on every improve decision, one pass for all rows.

    Rules, in this order: ranking when the first tool run after a search whose first hit is the
    target is another tool, seen in at least two such searches and more often than the target
    itself (`instead` — that most frequent tool). A session runs some tools after everything it
    does, so the other tool counts only when it fits the words of the search better. Every other row is misdescription: whether
    the tool is used elsewhere does not matter, the search offered it out of place.
    """
    targets: dict[str, list] = {}
    for decision in decisions:
        if decision.get('kind') != TOOL_USAGE_DECISION_IMPROVE:
            continue
        raw = decision.get('improve_tool') or decision.get('module') or decision.get('key') or ''
        key = _improve_module_of(decision, None, short_map)
        if not key:
            key = tool_usage_name_key(str(raw), short_map)
        if not key:
            continue
        targets.setdefault(key, []).append(decision)
    if not targets:
        return
    by_full = {key: key for key in targets}
    by_stem: dict[str, set] = {}
    for key in targets:
        stem = _short_tool_name(key)
        by_stem.setdefault(stem, set()).add(key)

    def matches(name: str) -> set:
        key = tool_usage_name_key(str(name or ''), short_map).split(':', 1)[0]
        if not key:
            return set()
        found = set()
        if key in by_full:
            found.add(key)
        found |= by_stem.get(_short_tool_name(key), set())
        return found if key in by_full else {one for one in found if _same_tool_name(key, one, short_map)}

    finds, sessions = [], {}
    for event in events:
        kind = event.get('kind')
        if kind == 'run':
            name = str(event.get('name') or '')
            sessions.setdefault(str(event.get('session') or ''), []).append(
                (float(event.get('t') or 0), name))
        elif kind == 'find':
            finds.append(event)
    run_times = {}
    for sid, rows in sessions.items():
        rows.sort(key=lambda one: one[0])
        run_times[sid] = ([one[0] for one in rows], rows)
    self_count: Counter = Counter()
    other_counts: dict[str, Counter] = {}
    first_seen: dict[str, dict[str, int]] = {}
    for order, event in enumerate(finds):
        hits = list(event.get('hits') or [])
        if not hits:
            continue
        first_targets = matches(hits[0])
        if not first_targets:
            continue
        ran = _first_run_after(event, run_times, short_map)
        if not ran:
            continue
        ran_targets = matches(ran)
        instead = tool_usage_name_key(ran, short_map).split(':', 1)[0]
        for target in first_targets:
            if target in ran_targets:
                self_count[target] += 1
            elif _need_fits_better(event, instead, target, inventory):
                other_counts.setdefault(target, Counter())[instead] += 1
                first_seen.setdefault(target, {}).setdefault(instead, order)
    for target, rows in targets.items():
        others = other_counts.get(target) or Counter()
        best = None
        if others:
            chosen = sorted(others.items(),
                            key=lambda kv: (-kv[1], first_seen.get(target, {}).get(kv[0], 1 << 30), kv[0]))[0]
            if chosen[1] >= 2 and chosen[1] > self_count.get(target, 0):
                best = chosen[0]
        for decision in rows:
            if best:
                decision['reason'] = 'ranking'
                decision['instead'] = best
            else:
                decision['reason'] = 'misdescription'
                decision.pop('instead', None)


def _unique_rows(items: list) -> list:
    """Deep copies of rows without exact repeats, preserving first order."""
    seen, out = set(), []
    for item in items or []:
        try:
            key = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            key = repr(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(copy.deepcopy(item))
    return out


def _joined_search_queries(members: list) -> list:
    """Merge the search query rows of the members by query text; the same search counts once."""
    merged = {}
    for member in members:
        for item in (member.get('evidence') or {}).get('search_journal') or []:
            if not isinstance(item, dict):
                continue
            for row in item.get('search_queries') or []:
                if not isinstance(row, dict):
                    continue
                query = ' '.join(str(row.get('query') or '').split())
                if not query:
                    continue
                old = merged.get(query)
                if old is None:
                    merged[query] = copy.deepcopy(row)
                    continue
                if (not old.get('offered')) and row.get('offered'):
                    old['offered'] = copy.deepcopy(row['offered'])
                if (not old.get('outcome')) and row.get('outcome'):
                    old['outcome'] = copy.deepcopy(row['outcome'])
                try:
                    if float((row.get('best') or {}).get('score') or 0) > float((old.get('best') or {}).get('score') or 0):
                        old['best'] = copy.deepcopy(row.get('best') or {})
                except (TypeError, ValueError):
                    pass
                try:
                    if float(row.get('t') or 0) > float(old.get('t') or 0):
                        old['t'] = row.get('t')
                except (TypeError, ValueError):
                    pass
    return sorted(merged.values(), key=lambda one: (-float(one.get('t') or 0),
                                                    str(one.get('query') or '')))


def _join_improve_rows(module: str, members: list, now: float, weights: dict) -> dict:
    """One tool's improve decisions as one row: joined evidence, marks, searches and numbers."""
    ordered = sorted(members, key=lambda d: (-float(d.get('weight') or 0),
                                             -float(d.get('last_t') or 0), str(d.get('id') or '')))
    def _join_marks(keep):
        # A repeat of the same mark inside ONE member is distinct evidence and stays; the same
        # mark carried by two members is one piece of evidence and joins once.
        out, seen = [], set()
        for member in ordered:
            if not keep(member):
                continue
            prior = set(seen)
            local = set()
            for mark in member.get('marks') or []:
                key = tuple(mark) if isinstance(mark, (list, tuple)) else repr(mark)
                if key in prior:
                    continue
                out.append(copy.deepcopy(mark))
                local.add(key)
            seen |= local
        return out

    marks = _join_marks(lambda member: True)
    search_marks = _join_marks(
        lambda member: bool((member.get('evidence') or {}).get('search_journal')))
    memory_occ = 0
    for member in ordered:
        evidence = member.get('evidence') or {}
        if evidence.get('memory'):
            for item in _unique_rows(evidence.get('memory') or []):
                try:
                    memory_occ += max(1, int(item.get('repeats') or 0))
                except (TypeError, ValueError):
                    memory_occ += 1
    occurrences = len(search_marks) + memory_occ
    if not occurrences:
        occurrences = max((int(d.get('occurrences') or 0) for d in ordered), default=0)

    queries = _joined_search_queries(ordered)
    items = [item for member in ordered
             for item in (member.get('evidence') or {}).get('search_journal') or []
             if isinstance(item, dict)]
    session_ids = sorted({str(sid) for item in items
                          for sid in (item.get('sessions_ids') or []) if sid}
                         | {str(sid) for member in ordered
                            for item in (member.get('evidence') or {}).get('memory') or []
                            for sid in (item.get('sessions_ids') or []) if sid})
    project_names: set = set()
    for member in ordered:
        for family in (member.get('evidence') or {}).values():
            for item in family or []:
                if isinstance(item, dict):
                    project_names.update(str(p) for p in (item.get('projects') or []) if p)
    for mark in marks:
        if isinstance(mark, (list, tuple)) and len(mark) > 1 and mark[1]:
            project_names.add(str(mark[1]))
    stamps = [float(mark[0]) for mark in marks
              if isinstance(mark, (list, tuple)) and mark and mark[0] is not None]
    if not stamps:
        stamps = [float(ordered[0].get('first_t') or 0), float(ordered[0].get('last_t') or 0)]
    first_t, last_t = min(stamps), max(stamps)
    sessions = len(session_ids)
    if not sessions:
        sessions = max((int(d.get('sessions') or 0) for d in ordered), default=0)
    projects = len(project_names)
    if not projects:
        projects = max((int(d.get('projects') or 0) for d in ordered), default=0)
    days = len({_day(stamp) for stamp in stamps})
    contributed = _unique_rows([item for member in ordered
                                for item in (member.get('evidence') or {}).get('contributed') or []
                                if isinstance(item, dict)])
    minutes = sum(float(item.get('minutes') or 0) for item in contributed
                  if item.get('kind') == 'time_sink')
    if not contributed:
        minutes = max((float(d.get('minutes') or 0) for d in ordered), default=0.0)

    search_item = None
    if items:
        examples, step_texts = [], []
        seen_examples, seen_steps = set(), set()
        for item in items:
            for example in item.get('examples') or []:
                if example not in seen_examples:
                    seen_examples.add(example)
                    examples.append(example)
            for step in item.get('step_texts') or []:
                key = json.dumps(step, sort_keys=True, ensure_ascii=False, default=str)
                if key not in seen_steps:
                    seen_steps.add(key)
                    step_texts.append(copy.deepcopy(step))
        best = {}
        for item in items:
            one = item.get('best') or {}
            try:
                score = float(one.get('score') or 0)
            except (TypeError, ValueError):
                score = 0.0
            if not best or score > float(best.get('score') or 0):
                best = copy.deepcopy(one)
        search_stamps = [float(mark[0]) for mark in search_marks
                         if isinstance(mark, (list, tuple)) and mark
                         and (len(mark) < 3 or int(mark[2] or 0) == 0)]
        if not search_stamps:
            search_stamps = stamps
        search_projects = sorted({str(mark[1]) for mark in search_marks
                                  if isinstance(mark, (list, tuple)) and len(mark) > 1 and mark[1]})
        shown_present = any('shown' in item for item in items)
        search_item = {
            'examples': examples, 'step_text': examples[0] if examples else '',
            'step_texts': step_texts, 'search_queries': queries,
            'sessions': len({str(sid) for item in items for sid in (item.get('sessions_ids') or []) if sid}),
            'sessions_ids': sorted({str(sid) for item in items
                                    for sid in (item.get('sessions_ids') or []) if sid}),
            'projects': search_projects,
            'first': _day(min(search_stamps)), 'last': _day(max(search_stamps)),
            'best': best,
            'followed': any(item.get('followed') for item in items)}
        if any('count' in item for item in items):
            search_item['count'] = len([m for m in search_marks if isinstance(m, (list, tuple))
                                        and len(m) > 2 and int(m[2] or 0) == 0]) or len(search_marks)
        if shown_present:
            search_item['shown'] = sum(int(item.get('shown') or 0) for item in items
                                       if 'shown' in item)
            search_item['run'] = 0
            search_item['summary'] = next((str(item.get('summary') or '') for item in items
                                           if item.get('summary')), '')
        if not search_item['examples']:
            search_item['examples'] = [row.get('query') for row in queries[:3] if row.get('query')]
            search_item['step_text'] = search_item['examples'][0] if search_item['examples'] else ''
    evidence = {}
    if search_item is not None:
        evidence['search_journal'] = [search_item]
    for family, items_of in ((name, [item for member in ordered
                                     for item in (member.get('evidence') or {}).get(name) or []
                                     if isinstance(item, dict)])
                             for name in ('memory', 'contributed', 'run_journal', 'inventory',
                                          'nearest_tool')):
        merged = _unique_rows(items_of)
        if merged:
            evidence[family] = merged
    # Any other evidence family rides through unchanged (deduplicated).
    known = {'search_journal', 'memory', 'contributed', 'run_journal', 'inventory', 'nearest_tool'}
    for name in {key for member in ordered for key in (member.get('evidence') or {})} - known:
        merged = _unique_rows([item for member in ordered
                               for item in (member.get('evidence') or {}).get(name) or []
                               if isinstance(item, dict)])
        if merged:
            evidence[name] = merged
    joined = copy.deepcopy(ordered[0])
    # A single CREATE reclassified into IMPROVE keeps its original id: an owner answer recorded
    # against the CREATE still reaches it; a joined row of several parts (or any other improve
    # row) takes the tool-level id, with the create id kept among its members.
    keep_create_id = (len(ordered) == 1 and ordered[0].get('improve_from_create')
                      and not ordered[0].get('members'))
    joined.update({
        'id': (ordered[0].get('id') if keep_create_id
               else _decision_id(TOOL_USAGE_DECISION_IMPROVE, module)),
        'kind': TOOL_USAGE_DECISION_IMPROVE,
        'key': module, 'improve_tool': module, 'module': module,
        'status': ordered[0].get('status') or 'new',
        'occurrences': occurrences, 'sessions': sessions, 'projects': projects, 'days': days,
        'first_t': first_t, 'last_t': last_t, 'first': _day(first_t), 'last': _day(last_t),
        'minutes': minutes,
        'weight': _weight(occurrences, sessions, projects, last_t, minutes, now, weights),
        'marks': marks, 'evidence': evidence,
        'members': list(dict.fromkeys(
            str(part) for d in ordered for part in (d.get('members') or [d.get('id')]) if part)),
        'suggest': {},
    })
    settled = [float(d.get('settled_t') or 0) for d in ordered if d.get('settled_t')]
    if settled:
        stamp = max(settled)
        joined['settled_t'] = stamp
        joined['settled'] = _day(stamp)
        note_member = max((d for d in ordered if d.get('settled_t')),
                          key=lambda d: float(d.get('settled_t') or 0))
        joined['settle_note'] = str(note_member.get('settle_note') or '')
    if any(d.get('reopened') for d in ordered):
        joined['reopened'] = True
    if any(d.get('improve_from_create') for d in ordered):
        joined['improve_from_create'] = True
    nearest, seen_nearest = [], set()
    for member in ordered:
        for one in member.get('nearest') or []:
            key = str(one.get('key') or '')
            if key and key not in seen_nearest:
                seen_nearest.add(key)
                nearest.append(copy.deepcopy(one))
    joined['nearest'] = nearest
    missing = []
    for member in ordered:
        text = str(member.get('missing') or '').strip()
        if text and text not in missing:
            missing.append(text)
    if missing:
        joined['missing'] = '; '.join(missing)
    applies = []
    for member in ordered:
        options = member.get('applies') or []
        if not options and (member.get('memory') or {}).get('source') == 'other-tool':
            options = [{'id': str(member.get('id') or ''), 'module': member.get('module') or '',
                        'search_words': list(member.get('search_words') or []),
                        'memory': copy.deepcopy(member.get('memory') or {}),
                        'queries': list(member.get('queries') or []),
                        'path': str(member.get('path') or '')}]
        for option in options:
            if option.get('id') and all(old.get('id') != option.get('id') for old in applies):
                applies.append(copy.deepcopy(option))
    if applies:
        joined['applies'] = applies
        first = applies[0]
        joined['memory'] = copy.deepcopy(first.get('memory') or joined.get('memory') or {})
        joined['module'] = first.get('module') or module
        joined['search_words'] = list(first.get('search_words') or [])
        joined['queries'] = list(first.get('queries') or [])
        if first.get('path'):
            joined['path'] = first['path']
    elif any(d.get('memory') for d in ordered):
        memory_member = next(d for d in ordered if d.get('memory'))
        joined['memory'] = copy.deepcopy(memory_member.get('memory') or {})
        for field in ('search_words', 'path', 'clarify', 'queries', 'record'):
            if field in memory_member:
                joined[field] = copy.deepcopy(memory_member[field])
    if any(d.get('clarify') for d in ordered):
        joined['clarify'] = True
    return joined


def _join_improves(decisions: list, inventory: list | None, short_map: dict | None,
                   now: float, weights: dict) -> None:
    """Join the improve decisions of one tool into one row (the primary status group carries it).

    The active (`new`) rows of a tool are always one row: their evidence, searches, marks and
    notes join without repeats, their numbers come from the joined evidence and their id is the
    tool-level id. When no active row is left (settled/ready/archived), the first non-empty group
    is joined the same way, so a settled joined row stays one row after a rebuild; a mixed active
    and settled tool keeps the settled member out of the active row.
    """
    groups: dict[str, list] = {}
    for decision in decisions:
        if decision.get('kind') != TOOL_USAGE_DECISION_IMPROVE:
            continue
        if decision.get('status') not in ('new', 'ready_to_close', 'accepted', 'done', 'archived'):
            continue
        module = _improve_module_of(decision, inventory, short_map)
        if not module:
            continue
        groups.setdefault(module, []).append(decision)
    replace: dict[int, dict | None] = {}
    for module, rows in groups.items():
        by_status: dict[str, list] = {}
        for row in rows:
            by_status.setdefault(str(row.get('status')), []).append(row)
        primary = next((status for status in ('new', 'ready_to_close', 'accepted', 'done', 'archived')
                        if status in by_status), None)
        if primary is None:
            continue
        chosen = by_status[primary]
        joined = _join_improve_rows(module, chosen, now, weights)
        first_index = min(decisions.index(row) for row in chosen)
        for row in chosen:
            index = decisions.index(row)
            replace[index] = joined if index == first_index else None
    if replace:
        out = []
        for index, row in enumerate(decisions):
            if index not in replace:
                out.append(row)
                continue
            if replace[index] is not None:
                out.append(replace[index])
        decisions[:] = out


def _decision_phrases(decision: dict) -> list:
    """Every phrase behind an improve row: the searches' queries and the memory records' queries."""
    out, seen = [], set()
    evidence = decision.get('evidence') or {}
    for item in evidence.get('search_journal') or []:
        if not isinstance(item, dict):
            continue
        for row in item.get('search_queries') or []:
            text = ' '.join(str((row or {}).get('query') or '').split())
            if text and text not in seen:
                seen.add(text)
                out.append(text)
    for item in evidence.get('memory') or []:
        if not isinstance(item, dict):
            continue
        for query in item.get('queries') or []:
            text = ' '.join(str(query or '').split())
            if text and text not in seen:
                seen.add(text)
                out.append(text)
    missing = str(decision.get('missing') or '').strip()
    if missing and missing not in seen:
        out.append(missing)
    return out


def _chain_decision_dismiss(decision: dict | None, action: str, stamp: int) -> None:
    """A `done` or `reject` answer of a chain decision takes the chain out of the recipes.

    Search: chain decision answer dismiss, done reject chain candidate.

    The dismiss goes through the existing recipe-candidate store, so the chain is a recipe
    candidate no longer and never becomes a decision again.
    """
    if not decision or action not in ('done', 'reject') or not decision.get('chain_id'):
        return
    from clacoto.tool_.recipe.tool_recipe_candidates import tool_recipe_candidates_dismiss
    try:
        tool_recipe_candidates_dismiss(
            str(decision['chain_id']), key=str(decision.get('chain_key') or ''),
            task=str(decision.get('chain_task') or decision.get('title') or ''),
            project=str((decision.get('project_names') or [''])[0] or ''),
            now=float(stamp), root=str(decision.get('chain_root') or ''))
    except Exception:  # noqa: BLE001 — the answer already stands; the mark follows on the next read
        pass


def _chain_decisions(events: list, now: float, weights: dict, known_ids: set) -> list:
    """A `create` decision for each repeated chain that cannot be saved as a recipe.

    Search: chain decision, repeated chain new tool, chain_decision create decision.

    The chain facts come from the one chain computation (`tool_stats_recipes_chain_rows`):
    a recipe candidate with `needs_manual` true, not saved, not dismissed, run on
    `loop.create_chain_days` different days over all time. The days are its threshold —
    the weight, session and occurrence floors of a search need do not apply, and one
    session repeating it is enough. The id is stable from the chain id, the title and
    query are the chain's `<tool> then <tool>` task, and the evidence carries the chain's
    tools, searches and runs by day.
    """
    from clacoto.tool_.recipe.tool_recipe_candidates import tool_recipe_candidates_task
    from clacoto.tool_.tool_stats_recipes import tool_stats_recipes_chain_rows

    decisions = []
    for row in tool_stats_recipes_chain_rows(events, now):
        cid = str(row.get('id') or '')
        tools = list(row.get('tools') or [])
        if not cid or not tools:
            continue
        key = f'chain:{cid}'
        decision_id = _decision_id(TOOL_USAGE_DECISION_CREATE, key)
        if decision_id in known_ids:
            continue
        known_ids.add(decision_id)
        task = tool_recipe_candidates_task(tools)
        projects = sorted(str(p) for p in (row.get('projects') or []) if p) \
            or [str(row.get('project') or '')]
        projects = [p for p in projects if p]
        occurrences = int(row.get('count') or 0)
        sessions = int(row.get('sessions') or 0)
        days = int(row.get('days') or 0)
        first_t, last_t = float(row.get('first_t') or 0), float(row.get('last_t') or 0)
        decisions.append({
            'id': decision_id, 'kind': TOOL_USAGE_DECISION_CREATE, 'key': key,
            'title': task, 'query': task, 'status': 'new',
            'occurrences': occurrences, 'sessions': sessions,
            'projects': len(projects) or 1, 'days': days,
            'first_t': first_t, 'last_t': last_t,
            'first': _day(first_t), 'last': _day(last_t), 'minutes': 0.0,
            'weight': _weight(occurrences, sessions, len(projects) or 1, last_t, 0.0,
                              now, weights),
            'marks': [[int(last_t), str(row.get('project') or ''), 0]],
            'evidence': {'chain': [{
                'tools': tools, 'count': occurrences, 'sessions': sessions, 'days': days,
                'projects': projects, 'by_day': dict(row.get('by_day') or {}),
                'searches': list(row.get('searches') or []),
                'searches_more': int(row.get('searches_more') or 0),
                'first': _day(first_t), 'last': _day(last_t)}]},
            'nearest': [], 'suggest': {},
            'chain_id': cid, 'chain_tools': tools,
            'chain_key': str(row.get('key') or ''), 'chain_root': str(row.get('root') or ''),
            'chain_task': task})
    return decisions


def _cluster_decision(cluster: dict, kind: str, now: float, weights: dict) -> dict:
    query = cluster['examples'][0] if cluster['examples'] else cluster['key']
    projects = len(cluster['projects'])
    step_texts = cluster.get('step_texts') or []
    return {'id': _decision_id(kind, cluster['key']), 'kind': kind, 'key': cluster['key'],
            'title': query, 'query': query, 'step_text': query,
            'step_texts': step_texts, 'status': 'new',
            'occurrences': cluster['count'], 'sessions': cluster['sessions'],
            'projects': projects, 'days': cluster['days'],
            'first_t': cluster['first_t'], 'last_t': cluster['last_t'],
            'first': cluster['first'], 'last': cluster['last'], 'minutes': 0.0,
            'weight': _weight(cluster['count'], cluster['sessions'], projects,
                              cluster['last_t'], 0.0, now, weights),
            'marks': [list(one) for one in cluster.get('marks') or []],
            'evidence': {'search_journal': [{'count': cluster['count'], 'examples': cluster['examples'],
                                             'step_text': query, 'step_texts': step_texts,
                                             'search_queries': cluster.get('search_queries') or [],
                                             'sessions': cluster['sessions'],
                                             'sessions_ids': list(cluster.get('session_ids') or []),
                                             'projects': cluster['projects'],
                                             'first': cluster['first'], 'last': cluster['last'],
                                             'best': cluster['best'], 'followed': cluster['followed']}]},
            'nearest': [], 'suggest': {}}


def _merge_signals(decisions: list, by_key: dict, signals: list, now: float, weights: dict,
                   jaccard: float, vocab: set | None = None, meaning: bool = True,
                   own: set | None = None) -> None:
    """Fold contributed signals into CREATE decisions by intent overlap (create when absent).

    A signal joins the CREATE decision whose token set overlaps it most (Jaccard, the same
    threshold the weak clusters use), so "fax to email" folds into the "send a fax to email"
    cluster instead of standing apart; a `time_sink` adds its lost minutes, the other kinds
    add an occurrence. A STANDALONE candidate (no close decision) must earn its row: a junk
    intent is dropped; with an inventory the new candidate must be about this project's tools
    (the same topic check the weak clusters pass); and the intent must be REPEATED — seen in
    TOOL_USAGE_DECISIONS_SIGNAL_INTENTS_MIN records, or come from a project's own card when the
    report is project-scoped (`own`). The machine-wide store is a stream of one-off notes; the
    report lists the recurring needs, and one project's decisions weigh one project's evidence
    first.

    `meaning` (tool-loop card 2) adds the second look the outcome memory uses BEFORE the
    standalone check: when the token overlap finds no home, `outcome_match_best` — the ONE
    embedding matcher shared with `tool_find_memory`, threshold `memory.similarity` — folds a
    signal phrased in different words into the nearest CREATE row by meaning. A row met this way
    is not standalone, so the repeat law does not fall on it. The cheap pending path runs it off.
    """
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    def _intent_key(what: str, tokens) -> str:
        return ' '.join(sorted(tokens)) or f'raw:{" ".join(str(what or "").split()).casefold()}'

    pre = []
    for signal in signals:
        what = signal.get('what') or signal.get('note') or ''
        if _junk_query(what):
            continue
        pre.append((signal, what, tool_usage_weak_tokens(what)))
    repeats = Counter(_intent_key(what, tokens) for _signal, what, tokens in pre)
    for decision in decisions:
        # Seed the union set with the cluster's own session ids (capped in the weak row): the
        # signals below join the same set, so a row one card searched and another card recorded
        # counts two sessions — the max of the two numbers would not.
        journal = (decision.get('evidence') or {}).get('search_journal') or []
        seed = journal[0].get('sessions_ids') if journal and isinstance(journal[0], dict) else None
        if seed and decision.get('kind') == TOOL_USAGE_DECISION_CREATE:
            decision['_sessions'] = set(seed)
            decision.setdefault('_projects', set())
            decision.setdefault('_days', set())

    for signal, what, tokens in pre:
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
            # Only a missing search or a reusable helper may open a new decision. Hook blocks,
            # time sinks and suggestions are friction: they add weight/minutes to an existing
            # matching decision and never become a row of their own (proposal item 2).
            if signal['kind'] == 'time_sink':
                continue  # minutes are weight for a matching decision, never a row of their own
            create_ok = signal['kind'] == 'searched_not_found' or (
                signal['kind'] == 'hand_written' and bool(signal.get('reusable')))
            if not create_ok:
                continue
            if vocab is not None and not _topic_affinity(what, vocab):
                continue                             # not about this project's tools
            key = _intent_key(what, tokens)
            if repeats[key] < TOOL_USAGE_DECISIONS_SIGNAL_INTENTS_MIN:
                if not (own and _project_name(signal.get('project')) in own):
                    continue                           # a one-off note from a foreign card is not a row
            decision = {'id': _decision_id(TOOL_USAGE_DECISION_CREATE, key),
                        'kind': TOOL_USAGE_DECISION_CREATE, 'key': key, 'title': what, 'query': what,
                        'status': 'new', 'occurrences': 0, 'sessions': 0, 'projects': 0, 'days': 0,
                        'first_t': signal['ts'], 'last_t': signal['ts'],
                        'first': _day(signal['ts']), 'last': _day(signal['ts']), 'minutes': 0.0,
                        'weight': 0.0, 'evidence': {}, 'nearest': [], 'suggest': {},
                        'marks': [], 'proposed': None,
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
        decision.setdefault('marks', []).append([int(signal['ts']), signal['project'], 1])
        if signal.get('proposed') and signal['ts'] >= decision.get('_prop_t', 0):
            # The card's own name for the missing tool rides the row (the freshest card saw most).
            decision['proposed'], decision['_prop_t'] = signal['proposed'], signal['ts']
        decision['evidence'].setdefault('contributed', []).append(
            {'source': signal['source'], 'kind': signal['kind'], 'date': _day(signal['ts']),
             'session': signal['session'], 'card': signal['card'], 'project': signal['project'],
             'minutes': signal['minutes'], 'note': signal['note'], 'what': what})
    for decision in decisions:
        decision.pop('_prop_t', None)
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
    working refusal (not found / bad args / a hook) and is not a fix decision. Crashes of the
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
                    'marks': [[int(e.get('t', 0)), _project(e), 0] for e in rows],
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


_GIT_ADD_MARK = '__CLACOTO_FIRST_ADD__'


def _git_toplevel_dir(file: Path) -> Path | None:
    """The nearest directory above a file that owns a `.git` entry, or None."""
    for parent in file.parents:
        if (parent / '.git').exists():
            return parent
    return None


def _tool_first_commit_many(files: list[Path]) -> dict[Path, float | None]:
    """First-add commit times for many files, one history walk per repository.

    The per-file `git log --follow` calls are the slow part of an inventory-wide report: a
    layer with hundreds of tools paid hundreds of subprocesses on every fresh worker. One
    reverse history walk per repository rebuilds the rename chains from its `--name-status`
    rows, so a file moved several times still answers with the commit that first added its
    oldest name. A path not tracked in the repository stays None for the caller's mtime.
    """
    out: dict[Path, float | None] = {file: None for file in files}
    groups: dict[Path, list[tuple[Path, str]]] = {}
    for file in files:
        root = _git_toplevel_dir(file)
        if root is None:
            continue
        try:
            rel = file.relative_to(root).as_posix()
        except ValueError:
            continue
        groups.setdefault(root, []).append((file, rel))
    for root, items in groups.items():
        try:
            got = subprocess.run(
                ['git', '-C', str(root), 'log', '--reverse',
                 '--format=' + _GIT_ADD_MARK + '%ct', '--name-status', '-M', '--no-merges'],
                capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            continue
        if got.returncode != 0:
            continue
        first: dict[str, float] = {}
        current = None
        for line in got.stdout.splitlines():
            if line.startswith(_GIT_ADD_MARK):
                try:
                    current = float(line[len(_GIT_ADD_MARK):])
                except ValueError:
                    current = None
                continue
            if current is None or '	' not in line:
                continue
            parts = line.split('	')
            status = parts[0]
            if status.startswith('A') and len(parts) >= 2:
                first.setdefault(parts[1], current)
            elif status.startswith('R') and len(parts) >= 3:
                old, new = parts[1], parts[2]
                first.setdefault(new, first.get(old, current))
        for file, rel in items:
            out[file] = first.get(rel)
    return out


_START_CACHE: dict = {}


def _tool_ages_prefill(paths: list[str]) -> None:
    """Fill the start-time cache for an inventory in batched git queries instead of one per file."""
    files = [(path, Path(path)) for path in paths if path and path not in _START_CACHE
             and Path(path).is_file()]
    if not files:
        return
    firsts = _tool_first_commit_many([file for _, file in files])
    for path, file in files:
        if path in _START_CACHE:
            continue
        first = firsts.get(file)
        if first is None:
            try:
                first = file.stat().st_mtime
            except OSError:
                _START_CACHE[path] = None
                continue
        _START_CACHE[path] = float(first)


def _tool_age_start_t(path: str) -> float | None:
    """The moment the tool file appeared: its first git commit date, or the file mtime when
    untracked or git is not there. None — the start cannot be told (no path, no file).

    Memoized per path for the life of the process: a large inventory (the shared layer answers
    every report that indexes it) means one `git log` per module otherwise, and a retire scan
    is not worth minutes of subprocesses per run. The stamp is absolute, not an age, so two
    reports built an hour apart agree on the same tool's candidate date.
    """
    if not path:
        return None
    if path in _START_CACHE:
        return _START_CACHE[path]
    file = Path(path)
    if not file.is_file():
        _START_CACHE[path] = None
        return None
    first = _tool_first_commit_t(file)
    if first is None:
        try:
            first = file.stat().st_mtime
        except OSError:
            _START_CACHE[path] = None
            return None
    _START_CACHE[path] = float(first)
    return _START_CACHE[path]


def _tool_age_days(path: str, now: float) -> float | None:
    """How old the tool file is in days: its first git commit date, or the file mtime when
    untracked or git is not there. None — the age cannot be told (no path, no file)."""
    start = _tool_age_start_t(path)
    if start is None:
        return None
    return max((now - start) / 86400.0, 0.0)


def _idle_decisions(events: list, inventory: list, by_key: dict, days: int, remove_days: int,
                    now: float, weights: dict, short_map: dict | None = None) -> list:
    """IMPROVE for shown-not-run tools, REMOVE for never-shown-never-run over the long window.

    Both are absence claims: they need a tracking window of at least
    `TOOL_USAGE_DECISIONS_IDLE_MIN_DAYS` distinct days the journal covers — a journal that covers
    only a day or two cannot prove a tool was never run (a migration split the history; the counts
    below are normalized so one tool's runs and shows join as one tool). An empty journal has no
    window to judge and the inventory alone decides (a remove candidate over `remove_days`).

    IMPROVE counts only the searches that offered the tool FIRST: lower in the list it is company
    of a better answer, and passing it by says nothing about its description. REMOVE still asks
    for a tool no search showed at any place."""
    if events and _days_span(events) < TOOL_USAGE_DECISIONS_IDLE_MIN_DAYS:
        return []
    runs, shown = Counter(), Counter()
    first_events: dict[str, list] = {}
    for event in events:
        if event.get('kind') == 'run':
            runs[tool_usage_name_key(event.get('name', ''), short_map)] += 1
        elif event.get('kind') == 'find':
            for place, hit in enumerate(event.get('hits') or []):
                key = tool_usage_name_key(hit, short_map)
                shown[key] += 1
                if place == 0:
                    first_events.setdefault(key, []).append(event)
    reword_hits = {d.get('evidence', {}).get('search_journal', [{}])[0].get('best', {}).get('hit')
                   for d in by_key.values() if d['kind'] == TOOL_USAGE_DECISION_IMPROVE}
    from clacoto_tools.config_.config_retro import config_retro_matured_improve

    from clacoto.tool_.tool_usage_weak import _weak_queries
    _tool_ages_prefill([str(tool.get('path') or '') for tool in inventory])
    out = []
    for tool in inventory:
        if tool.get('project_owned') is False:
            continue            # a shared floor answers the check and the names, never a claim here
        module = tool['module']
        key = tool_usage_name_key(module, short_map)
        if runs[key]:
            continue
        if _is_non_tool_module(module):
            continue                                 # a bench / test / fixture is not a tool to retire
        if shown[key]:
            rows = first_events.get(key, [])
            if not rows or key in reword_hits:
                continue
            decl = _declarations(module, inventory)
            sib_runs, sib_shown = _sibling_stats(module, inventory, runs, shown, short_map)
            if decl['rare']:
                continue                             # rare by design — being shown is not a defect
            if sib_shown and sib_runs >= sib_shown * TOOL_USAGE_DECISIONS_SIBLING_RATIO:
                continue                             # the family converts shows to runs: a rare alternative
            sessions = {str(e.get('session')) for e in rows if e.get('session')}
            projects = sorted({_project(e) for e in rows} - {''})
            last_t = max((e.get('t', 0) for e in rows), default=now)
            decision = {'id': _decision_id(TOOL_USAGE_DECISION_IMPROVE, module),
                        'kind': TOOL_USAGE_DECISION_IMPROVE, 'key': module,
                        'title': f'{module} shown but never run', 'query': tool.get('summary', module),
                        'status': 'new', 'occurrences': len(rows), 'sessions': len(sessions),
                        'projects': len(projects), 'days': len({_day(e.get('t', 0)) for e in rows}),
                        'first_t': min((e.get('t', 0) for e in rows), default=now), 'last_t': last_t,
                        'first': _day(min((e.get('t', 0) for e in rows), default=now)), 'last': _day(last_t),
                        'minutes': 0.0,
                        'weight': _weight(len(rows), len(sessions), len(projects), last_t, 0.0, now, weights),
                        'marks': [[int(e.get('t', 0)), _project(e), 0] for e in rows],
                        'evidence': {'search_journal': [{'shown': len(rows), 'run': 0,
                                                         'sibling_runs': sib_runs, 'sibling_shown': sib_shown,
                                                         'summary': tool.get('summary', ''),
                                                         'sessions_ids': sorted(sessions),
                                                         'search_queries': _weak_queries(rows)}]},
                        'nearest': [], 'suggest': {}}
            if not config_retro_matured_improve(decision):
                continue
            out.append(decision)
        elif days == 0 or days >= remove_days:
            path = str(tool.get('path') or '')
            age = _tool_age_days(path, now)
            if age is not None and age < remove_days:
                continue                             # younger than the window — "never" is not proved yet
            start = _tool_age_start_t(path)
            candidate_t = start + remove_days * 86400 if start is not None else now
            out.append({'id': _decision_id(TOOL_USAGE_DECISION_REMOVE, module),
                        'kind': TOOL_USAGE_DECISION_REMOVE, 'key': module,
                        'title': f'{module} never shown, never run', 'query': tool.get('summary', module),
                        'status': 'new', 'occurrences': 0, 'sessions': 0, 'projects': 0, 'days': 0,
                        'first_t': candidate_t, 'last_t': candidate_t,
                        'first': _day(candidate_t), 'last': _day(candidate_t),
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
    if os.path.realpath(os.environ.get('CLACOTO_PROJECT_ROOT') or os.sep) == os.path.realpath(Path.home()):
        # The machine view has no project of its own: the store found from the folder the
        # refresh was started in would change the page with whoever pressed Refresh.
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


def _memory_spread(state: dict, now: float) -> list:
    """The observation stamps of a memory record as `[(stamp, session), ...]`, oldest first.

    The record's own ledger (`outcome_base_observe` writes `state['obs']`) is the source of truth.
    A record written before the ledger existed falls back to the two stamps the state already
    carries (`find_t`, `t`) under its stored session — an intent first seen one day and restated
    the next is two days of evidence even without the ledger; a state with neither is one
    observation at `now`. Never empty.
    """
    obs = []
    raw = state.get('obs')
    if isinstance(raw, list):
        for one in raw:
            if not isinstance(one, (list, tuple)) or not one:
                continue
            try:
                stamp = float(one[0])
            except (TypeError, ValueError):
                continue
            if stamp <= 0:
                continue
            sid = str(one[1]).strip() if len(one) > 1 and one[1] else ''
            obs.append((stamp, sid))
    if not obs:
        session = str(state.get('session') or '').strip()
        for key in ('find_t', 't'):
            try:
                stamp = float(state.get(key) or 0)
            except (TypeError, ValueError):
                continue
            if stamp > 0 and all(abs(stamp - known) > 1e-6 for known, _ in obs):
                obs.append((stamp, session))
    return sorted(obs) or [(float(now), '')]


def _memory_decision(kind, key, title, occurrences, state, now, weights, source, intent, record, **extra):
    """One memory-fed decision in the standard report shape, with its memory evidence and extras.

    The `sessions`/`days` counts are the record's REAL spread, read from its observation ledger
    (`_memory_spread`): the maturity law for a create candidate needs an intent seen across two
    sessions or two days, and a memory candidate that repeated three times in one session of one
    day must not mature on the ledger's account alone.
    """
    obs = _memory_spread(state, now)
    stamp = max(one[0] for one in obs)
    first_t = min(one[0] for one in obs)
    sessions = max(1, len({one[1] for one in obs if one[1]}))
    days = max(1, len({_day(one[0]) for one in obs}))
    decision = {'id': _decision_id(kind, key), 'kind': kind, 'key': key, 'title': title, 'query': title,
                'status': 'new', 'occurrences': occurrences, 'sessions': sessions, 'projects': 1,
                'days': days,
                'first_t': first_t, 'last_t': stamp, 'first': _day(first_t), 'last': _day(stamp),
                'minutes': 0.0, 'weight': _weight(occurrences, sessions, 1, stamp, 0.0, now, weights),
                'marks': [[int(one[0]), '', 0] for one in obs],
                'evidence': {'memory': [{'intent': intent, 'source': source, 'kind': record.kind,
                                         'outcome': record.outcome, 'queries': list(record.queries),
                                         'do': list(record.do), 'look': list(record.look),
                                         'avoid': record.avoid, 'sessions_ids': sorted({one[1] for one in obs if one[1]}),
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


def _improve_confidence_floor() -> float:
    """The confidence a nearest-tool match needs to turn a CREATE into an IMPROVE.

    Search: nearest tool confidence threshold, improve instead of create threshold.
    """
    try:
        from clacoto.tool_.tool_find_score import tool_find_score_found_min_percent
        return float(tool_find_score_found_min_percent())
    except Exception:                        # noqa: BLE001 — a lookup must not break the report
        return 80.0


def _query_names_tool(query: str, key: str) -> bool:
    """Whether the intent literally names the candidate tool (its module stem or function name).

    A generic query (`release branch`) can score 100 on some real tool by shared tokens; that is
    a nearest-tool lookup, not evidence that the tool is the one the user meant. The live case
    said `deploy_precheck has no --base`: the stem is in the words (spaces, hyphens and
    underscores fold to underscores), so the missing option belongs to that tool.
    """
    stem = str(key or '').split(':', 1)[0].rsplit('.', 1)[-1].strip().lower()
    if not stem:
        return False
    words = re.findall(r'[a-z0-9]+', str(query or '').lower())
    return bool(words) and stem in '_'.join(words)


def _reclassify_create(decision: dict, inventory: list | None = None) -> None:
    """Turn a CREATE whose nearest existing same-project tool fits into IMPROVE of that tool.

    The live nudge asked for a new tool while the evidence named an existing tool's missing
    option (`deploy_precheck has no --base`). When the query names that tool, the search
    returns it above the confidence floor, and the target is the SAME project's tool that
    really covers the need (not a shared-layer or foreign hit), the remedy is IMPROVE of its
    module path, not a second tool. The original id stays so a recorded owner answer
    (yes/later/never) still reaches the intent.
    """
    if decision.get('kind') != TOOL_USAGE_DECISION_CREATE:
        return
    nearest = decision.get('nearest') or []
    if not nearest:
        return
    top = nearest[0]
    try:
        confidence = float(top.get('confidence') or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    key = str(top.get('key') or '')
    query = str(decision.get('query') or decision.get('title') or '')
    if (confidence < _improve_confidence_floor() or not key
            or not _query_names_tool(query, key)):
        return
    if _improve_target(query, key, inventory) is None:
        return
    intent_key = decision.get('intent_key') or decision.get('key')
    decision['kind'] = TOOL_USAGE_DECISION_IMPROVE
    decision['key'] = key
    decision['intent_key'] = intent_key
    decision['improve_from_create'] = True
    decision['improve_tool'] = key
    decision['missing'] = query
    decision['title'] = f'{key}: {query}' if query else key
    decision['suggest'] = {}
    decision['nearest'] = [top] + [one for one in nearest
                                   if str(one.get('key') or '') != key]
    decision.setdefault('evidence', {})['nearest_tool'] = [{'key': key,
                                                            'confidence': confidence}]


def _create_with_ready_tool(decision: dict, events: list, short_map: dict) -> None:
    """Take a CREATE off the list, or turn it into an IMPROVE, when the tool already exists.

    Two facts are read, never a guess by similar words alone. The search answers the need
    confidently TODAY with a tool that covers it: nothing is left to do, the row leaves with status
    `found`. The search is not confident, but the agent ran one of the offered tools right after it:
    that tool exists and its description is what fails, so the row names it. A need that names
    the tool literally asks for something the tool lacks and stays where it is.
    """
    query = str(decision.get('query') or decision.get('title') or '')
    nearest = decision.get('nearest') or []
    if not nearest:
        return
    top = nearest[0]
    if (float(top.get('confidence') or 0.0) >= _improve_confidence_floor()
            and not _query_names_tool(query, str(top.get('key') or ''))
            and _tool_covers_need(query, {'module': top.get('key'), 'summary': top.get('summary')})):
        decision['status'] = 'found'
        decision['found_tool'] = str(top.get('key') or '')
        return
    ran = _tool_ran_after(decision, nearest, events, short_map)
    if ran:
        decision['kind'] = TOOL_USAGE_DECISION_IMPROVE
        decision['improve_tool'] = ran
        decision['improve_from_create'] = True
        decision['intent_key'] = decision.get('intent_key') or decision.get('key')
        decision['suggest'] = {}


def _tool_ran_after(decision: dict, nearest: list, events: list, short_map: dict) -> str:
    """The offered tool most often run FIRST after the searches behind a decision, '' — none was."""
    queries = {str(row.get('query') or '') for one in (decision.get('evidence') or {}).get('search_journal') or []
               for row in one.get('search_queries') or []}
    if not queries:
        return ''
    offered = {}
    text = str(decision.get('query') or decision.get('title') or '')
    for one in nearest:
        # A session runs some tools after everything it does: only one about this need counts.
        if not _tool_covers_need(text, {'module': one.get('key'), 'summary': one.get('summary')}):
            continue
        offered.setdefault(_ran_stem(tool_usage_name_key(str(one.get('key') or ''), short_map)), str(one.get('key') or ''))
    runs: dict[str, list] = {}
    for event in events:
        if event.get('kind') == 'run' and event.get('session'):
            runs.setdefault(str(event['session']), []).append((float(event.get('t') or 0), str(event.get('name') or '')))
    counts: Counter = Counter()
    for event in events:
        if event.get('kind') != 'find' or ' '.join(str(event.get('query') or '').split()) not in queries:
            continue
        since = float(event.get('t') or 0)
        after = [run for run in runs.get(str(event.get('session') or ''), ())
                 if 0 <= run[0] - since <= TOOL_USAGE_WINDOW_MIN * 60]
        if after:
            stem = _ran_stem(tool_usage_name_key(min(after)[1], short_map))
            if stem in offered:
                counts[stem] += 1
    if not counts:
        return ''
    order = list(offered)
    return offered[min(counts, key=lambda stem: (-counts[stem], order.index(stem)))]


def _ran_stem(name: str) -> str:
    """The last word of a tool's address with a command's hyphens folded: `acme-board` is `acme_board`."""
    return str(name or '').rsplit('.', 1)[-1].replace('-', '_')


_NEAREST_TOOLS_CACHE: dict[tuple, list] = {}
# More than the different intents of one report: every scope walks them in the same order, and a
# smaller cache would drop each answer right before it is asked again.
_NEAREST_TOOLS_MAX = 8192


def _nearest_tools(query: str, search) -> list:
    """The nearest existing tools for an intent: the layer's search on the representative query.

    The stats refresh builds one report per project scope over the same machine-wide
    journal, so the same intent is looked up again and again; the lookup is memoized
    per query and search callable, and a hit answers from the cache. A caller may
    rebuild its own list from the answer, so a copy goes out, never the stored one.
    """
    if not str(query or '').strip():
        return []
    cache_key = (str(query), search)        # the function itself: an address may be taken again
    cached = _NEAREST_TOOLS_CACHE.get(cache_key)
    if cached is not None:
        return [dict(row) for row in cached]
    was = os.environ.get('TOOL_USAGE_OFF')
    os.environ['TOOL_USAGE_OFF'] = '1'      # a diagnostic lookup is not a person's search
    try:
        if search is None:
            from clacoto.tool_.tool_find import tool_find
            hits = tool_find(query, limit=TOOL_USAGE_DECISIONS_NEAREST_SEARCH)
        else:
            hits = search(query, TOOL_USAGE_DECISIONS_NEAREST_SEARCH)
        from clacoto.tool_.tool_usage import tool_usage_key
        out = []
        for hit in list(hits)[:TOOL_USAGE_DECISIONS_NEAREST]:
            key = tool_usage_key(hit) or hit.get('name', '')
            try:
                confidence = round(float(hit.get('confidence', 0.0)), 2)
            except (TypeError, ValueError):
                confidence = 0.0
            out.append({'key': key, 'summary': _trim(hit.get('summary', ''), 80),
                        'weight': round(float(hit.get('weight', 0.0)), 2),
                        'confidence': confidence})
        _NEAREST_TOOLS_CACHE[cache_key] = out
        while len(_NEAREST_TOOLS_CACHE) > _NEAREST_TOOLS_MAX:
            _NEAREST_TOOLS_CACHE.pop(next(iter(_NEAREST_TOOLS_CACHE)))
        return [dict(row) for row in out]
    except Exception:                        # noqa: BLE001 — a lookup must not break the report
        return []
    finally:
        if was is None:
            os.environ.pop('TOOL_USAGE_OFF', None)
        else:
            os.environ['TOOL_USAGE_OFF'] = was


def _suggest_name_place(query: str, projects: int, namespaces=frozenset()) -> dict:
    """A suggested name and place for a new tool, or {} when no valid name can be formed.

    The name follows docs/rule/code.md §2.1 / docs/rule/naming.md: a file carries only
    objects (`object[_object…]`), starts with its folder (namespace) word, and never an
    action verb — actions live in function names. The objects are whole words in the order the
    request says them, the first three; one of them that already is a namespace of the project's or the
    shared tools comes first, so a git need lands in `git_/`. No object word remains — the
    suggestion is omitted rather than invented (no `task_task` nonsense).
    """
    from clacoto.tool_.tool_loop_universal import tool_loop_universal_active
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    objects = []
    for word in re.findall(r'[^\W_]+', str(query or '').lower()):
        tokens = [one for one in sorted(tool_usage_weak_tokens(word)) if re.fullmatch(r'[a-z0-9]+', one)]
        if not tokens or word.isdigit():
            continue
        name = _name_singular(word) if re.fullmatch(r'[a-z0-9]+', word) else tokens[0]
        if {word, name, *tokens} & (TOOL_USAGE_DECISIONS_ACTION_WORDS | TOOL_USAGE_DECISIONS_NAME_SKIP_WORDS):
            continue
        name = next((one for one in (name, name + 's') if one in namespaces), name)
        if len(name) > 2 and name not in objects:
            objects.append(name)
    if not objects:
        return {}
    objects = objects[:3]
    namespace = next((one for one in objects if one in namespaces), objects[0])
    name = '_'.join([namespace, *(one for one in objects if one != namespace)])
    # A need that spans projects is universal only in maintainer mode; for a public user the
    # scope collapses to a project tool (the mode check lives in one place, tool_loop_universal).
    universal = projects >= 2 and tool_loop_universal_active()
    place = (f'src/clacoto/{namespace}_/{name}.py' if universal
             else f'.clacoto/tools/{namespace}_/{name}.py')
    return {'name': name, 'place': place, 'scope': 'universal' if universal else 'project',
            'rule': 'docs/rule/naming.md'}


def _name_singular(word: str) -> str:
    """A plain English plural as one object: `files` is `file`, `repositories` is `repository`."""
    if word == 'kubernetes':
        return word
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 4 and word.endswith(('ches', 'shes', 'sses', 'xes')):
        return word[:-2]
    if len(word) > 3 and word.endswith('s') and not word.endswith(('ss', 'us', 'is')):
        return word[:-1]
    return word


def _inventory_namespaces(inventory: list | None) -> frozenset:
    """The folder words tools already live in: `git_.git_commit` gives `git`."""
    words = set()
    for tool in inventory or []:
        parts = [one for one in str(tool.get('module') or '').split('.') if one.endswith('_')]
        if parts:
            words.add(parts[0].rstrip('_'))
    return frozenset(words)


def _inventory_tool(inventory: list | None, key: str) -> dict | None:
    """The inventory row for a tool key, full module, short stem or clacoto-prefixed alike."""
    text = str(key or '').strip()
    if not text or not inventory:
        return None
    short_map = tool_usage_short_map(inventory)
    wanted = tool_usage_name_key(text, short_map)
    for tool in inventory or []:
        if tool_usage_name_key(str(tool.get('module') or ''), short_map) == wanted:
            return tool
    return None


def _tool_same_project(tool: dict) -> bool:
    """Whether an inventory row is the reported project's OWN tool, not a shared/foreign floor."""
    return bool(tool.get('same_project'))


def _tool_topic_vocab(tool: dict) -> set:
    """One tool's concept tokens (module namespace + summary), folded like a query."""
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    text = (str(tool.get('module') or '').replace('.', ' ').replace('_', ' ')
            + ' ' + str(tool.get('summary') or ''))
    return set(tool_usage_weak_tokens(text)) - TOOL_USAGE_DECISIONS_GENERIC_WORDS


def _tool_covers_need(query: str, tool: dict) -> bool:
    """Whether a target's namespace or summary shares a concept token with the query."""
    if _query_names_tool(query, str(tool.get('module') or '')):
        return True
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    return bool(tool_usage_weak_tokens(query) & _tool_topic_vocab(tool))


def _improve_target(query: str, key: str, inventory: list | None) -> dict | None:
    """The same-project tool an IMPROVE targets, if it exists and really covers the need."""
    tool = _inventory_tool(inventory, key)
    if not tool or not _tool_same_project(tool):
        return None
    if _is_non_tool_module(str(tool.get('module') or '')):
        return None
    if not _tool_covers_need(query, tool):
        return None
    return tool


def _inventory_vocab(inventory: list) -> set:
    """The distinctive domain words of a project's tools, for the topic check.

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
    """A tool's docstring declarations: the exit contract plus `Rare: …`.

    The exit codes (`Crash codes:`, `Usage codes:`, `No-result codes:`, `Refusal codes:`) are
    parsed by the ONE contract parser in `tool_catalog`; the decisions code reads the crash set
    and treats every declared usage / no-result / refusal code as a working answer. Read from
    the module file named in the inventory (`path`); a tool with no file or no declaration gets
    the defaults (only 70 / a signal is a crash, not rare by design).
    """
    row = next((t for t in (inventory or []) if t.get('module') == module), None)
    path = str((row or {}).get('path', ''))
    if path in _DOC_DECL_CACHE:
        return _DOC_DECL_CACHE[path]
    if row is not None and 'exit' in row:
        contract = row.get('exit') if isinstance(row.get('exit'), dict) else {}
        rare = bool(row.get('rare'))
    else:
        doc = ''
        if path:
            try:
                doc = ast.get_docstring(ast.parse(Path(path).read_text(encoding='utf-8'))) or ''
            except (OSError, SyntaxError, ValueError):
                doc = ''
        from clacoto.tool_.tool_catalog import (tool_catalog_exit_contract,  # noqa: PLC0415
                                                tool_catalog_rare_doc)
        contract = tool_catalog_exit_contract(doc)
        rare = tool_catalog_rare_doc(doc)
    crash = set(contract.get('crash') or ())
    refusal = set(contract.get('refusal') or ()) | set(contract.get('usage') or ()) \
        | set(contract.get('no_result') or ())
    decl = {'crash': crash, 'refusal': refusal, 'rare': rare}
    _DOC_DECL_CACHE[path] = decl
    return decl


def _machine_settle_note(decision: dict, entry: dict) -> str:
    """The note a machine answer leaves when the owner wrote none.

    Search: machine settle note, tool appeared note, description changed note.

    A create that closed because its suggested tool appeared says so; an improve that closed
    says its description was changed; a fix that closed says its crashes stopped. A note the
    owner already wrote wins.
    """
    if str(decision.get('settle_note') or '').strip():
        return str(decision.get('settle_note') or '')
    kind = decision.get('kind')
    name = str(entry.get('name') or (decision.get('suggest') or {}).get('name') or '')
    if kind == TOOL_USAGE_DECISION_CREATE and name:
        return f'The tool {name.split(".")[-1]} appeared'
    if kind == TOOL_USAGE_DECISION_IMPROVE:
        target = str(decision.get('improve_tool') or decision.get('key') or name)
        if target:
            return f'The description of {target.split(".")[-1]} was changed'
    if kind == TOOL_USAGE_DECISION_FIX:
        target = str(decision.get('key') or name)
        if target:
            return f'The crashes of {target.split(".")[-1]} stopped'
    return ''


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
            decision['settled_t'] = float(entry.get('ts') or 0)
            decision['settled'] = _day(decision['settled_t'])
            decision['answer'] = 'rejected'
            decision['settle_note'] = str(entry.get('note') or '')
        elif action == 'later':
            grown = decision['weight'] >= entry.get('weight', 0) * TOOL_USAGE_DECISIONS_LATER_GROWTH
            aged = (now - entry.get('ts', 0)
                    >= tool_usage_decisions_answer_later_days() * 86400)
            decision['status'] = 'new' if (grown or aged) else 'hidden'
        elif action == 'snooze':
            aged = now - entry.get('ts', 0) >= tool_usage_decisions_answer_later_days() * 86400
            decision['status'] = 'new' if aged else 'hidden'
        elif action in TOOL_USAGE_DECISIONS_SETTLE_ACTIONS:
            settle = float(entry.get('ts') or 0)
            decision['settled_t'] = settle
            decision['answer'] = action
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
            if decision['status'] == 'done' and action == 'accept':
                decision['answer'] = 'done'
                decision['settle_note'] = _machine_settle_note(decision, entry)
        else:
            decision['status'] = 'new'


def _answered_rows(state: dict | None, decisions: list, projects: set | None) -> list:
    """The answered rows the journal no longer yields, taken from what was saved with the answer.

    A row that is still derived (alone or as a member of a joined one) wins over its saved copy.
    An accepted row nothing speaks of any more waits for no work: it stands among the finished ones;
    a project report takes only the rows whose evidence named one of its projects.
    """
    listed = ('new', 'ready_to_close', 'accepted', 'done', 'rejected', 'archived', 'hidden')
    known = set()
    for decision in decisions:
        if decision.get('status') in listed:
            known.update([decision.get('id'), *(decision.get('members') or [])])
    rows = []
    for did, entry in (state or {}).items():
        saved = entry.get('row') if isinstance(entry, dict) else None
        action = entry.get('action') if isinstance(entry, dict) else ''
        if (not isinstance(saved, dict) or action not in ('accept', 'done', 'reject')
                or known & {did, *(saved.get('members') or [])}):
            continue
        if projects is not None and not set(saved.get('project_names') or []) & set(projects):
            continue
        stamp = float(entry.get('ts') or 0)
        row = {**copy.deepcopy(saved), 'id': did,
               'answer': 'rejected' if action == 'reject' else 'done',
               'status': 'rejected' if action == 'reject' else 'done',
               'settled_t': stamp, 'settled': _day(stamp),
               'settle_note': str(entry.get('note') or '')}
        if row['status'] == 'done':
            row['settle_note'] = _machine_settle_note(row, entry)
        rows.append(row)
    return rows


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
    intent_key = decision.get('intent_key') or key
    if decision.get('chain_id'):
        return None                              # a chain answered once does not return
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
                'marks': [[int(e.get('t', 0)), _project(e), 0] for e in rows],
                'evidence': {'run_journal': [{'crashes': len(rows), 'days': days,
                                              'rc': sorted({e.get('rc', 0) for e in rows}),
                                              'last': _day(last_t),
                                              'last_error': _last_error_line(
                                                  key, [s for s in signals if s['ts'] > settle])}]}}
    if kind == TOOL_USAGE_DECISION_IMPROVE and any(
            'shown' in item for item in decision.get('evidence', {}).get('search_journal', [])):
        # offered first but never run: fresh first places after the settle and still no run since
        shows = [e for e in events if e.get('kind') == 'find' and e.get('t', 0) > settle
                 and any(tool_usage_name_key(hit, short_map) == key for hit in (e.get('hits') or [])[:1])]
        ran = any(e.get('kind') == 'run' and e.get('t', 0) > settle
                  and tool_usage_name_key(e.get('name', ''), short_map) == key for e in events)
        if not shows or ran:
            return None
        from clacoto_tools.config_.config_retro import config_retro_matured_improve

        from clacoto.tool_.tool_usage_weak import _weak_queries
        if not config_retro_matured_improve({'occurrences': len(shows)}):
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
                'marks': [[int(e.get('t', 0)), _project(e), 0] for e in shows],
                'evidence': {'search_journal': [{'shown': len(shows), 'run': 0, 'summary': summary,
                                                 'search_queries': _weak_queries(shows)}]}}
    # A weak-cluster / contributed intent (create, or improve of the reword kind): fresh weak
    # searches of the same intent after the settle, plus fresh contributed signals for a create.
    matched = [e for e in events if e.get('kind') == 'find' and e.get('weak') and e.get('t', 0) > settle
               and _intent_matches(intent_key, str(e.get('query') or ''), jaccard)]
    fresh_signals = ([s for s in signals if s['ts'] > settle
                      and _intent_matches(intent_key, s.get('what') or s.get('note') or '', jaccard)]
                     if (kind == TOOL_USAGE_DECISION_CREATE
                         or decision.get('improve_from_create')) else [])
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
        from clacoto.tool_.tool_usage_weak import _weak_queries
        runs_at = [(e.get('t', 0), tool_usage_name_key(e.get('name', ''), short_map))
                   for e in events if e.get('kind') == 'run' and e.get('t', 0) > settle]
        evidence['search_journal'] = [{
            'count': len(matched), 'examples': examples,
            'search_queries': _weak_queries(matched),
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
            'marks': ([[int(e.get('t', 0)), _project(e), 0] for e in matched]
                      + [[int(s['ts']), s['project'], 1] for s in fresh_signals]),
            'evidence': evidence}


def _intent_matches(key: str, text: str, jaccard: float) -> bool:
    """Whether a query/signal text is the same intent as a decision key (the cluster grouping rule)."""
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_tokens

    if key.startswith('raw:'):
        return ' '.join(str(text or '').split()).casefold() == key[4:]
    tokens = tool_usage_weak_tokens(text)
    return bool(tokens) and _jaccard(tokens, frozenset(key.split())) >= jaccard


def _decision_project_names(decision: dict) -> list:
    """The project names a decision's evidence came from — the names behind the `projects` count.

    Search: decision project names, attribute decision to project, marks projects list

    The marks stamp every piece of evidence with its project and the evidence families carry
    their own `projects` lists; both answer, sorted and deduplicated, so a per-project scope
    filters by name instead of repeating every decision for every project.
    """
    names = {str(mark[1]) for mark in (decision.get('marks') or [])
             if isinstance(mark, (list, tuple)) and len(mark) > 1 and mark[1]}
    for family in (decision.get('evidence') or {}).values():
        for item in family or []:
            if isinstance(item, dict):
                names.update(str(p) for p in (item.get('projects') or []) if p)
    return sorted(names)


def _report_counts(active: list, ready: list, settled: list, archived: list,
                   found: int = 0) -> dict:
    """The report counters derived from its five row lists (the one counts owner).

    Search: decisions report counts, active ready settled archived counters, by source counts
    """
    counts = _counts(active)
    counts['ready_to_close'] = len(ready)
    counts['accepted'] = sum(1 for d in settled if d['status'] == 'accepted')
    counts['done'] = sum(1 for d in settled if d['status'] == 'done')
    counts['settled'] = len(settled)
    counts['archived'] = len(archived)
    counts['found'] = found
    # Per active decision, which evidence families it carries (the Retro page's reach rule and
    # the card-signal reach share read this without re-walking every row on the client).
    counts['by_source'] = {
        key: sum(1 for d in active if key in ((d.get('evidence') or {})))
        for key in ('search_journal', 'contributed', 'run_journal', 'inventory', 'memory')}
    return counts


def _counts(decisions: list) -> dict:
    counts = Counter(d['kind'] for d in decisions)
    new = Counter(d['kind'] for d in decisions if d['status'] == 'new')
    pending = sum(new[kind] for kind in TOOL_USAGE_DECISIONS_PENDING_KINDS)
    improve = [d for d in decisions if d.get('kind') == TOOL_USAGE_DECISION_IMPROVE]
    improve_new = [d for d in improve if d.get('status') == 'new']
    def reasons(rows):
        values = Counter(str(d.get('reason') or 'misdescription') for d in rows)
        return {name: values.get(name, 0) for name in ('misdescription', 'ranking')}
    return {'create': counts[TOOL_USAGE_DECISION_CREATE],
            'improve_description': counts[TOOL_USAGE_DECISION_IMPROVE],
            'improve_reasons': reasons(improve),
            'fix': counts[TOOL_USAGE_DECISION_FIX], 'remove_merge': counts[TOOL_USAGE_DECISION_REMOVE],
            'active': len(decisions), 'new': pending,
            'new_create': new[TOOL_USAGE_DECISION_CREATE],
            'new_improve_description': new[TOOL_USAGE_DECISION_IMPROVE],
            'new_improve_reasons': reasons(improve_new),
            'new_fix': new[TOOL_USAGE_DECISION_FIX],
            'new_remove_merge': new[TOOL_USAGE_DECISION_REMOVE]}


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
    out = {'source': str(record.get('source') or 'extension'), 'ts': ts,
           'session': str(record.get('session') or ''), 'project': str(record.get('project') or ''),
           'kind': kind, 'what': what, 'minutes': minutes, 'card': str(record.get('card') or ''),
           'note': str(record.get('note') or ''), 'version': TOOL_USAGE_SIGNALS_VERSION}
    if kind == 'hand_written':
        out['reusable'] = bool(record.get('reusable'))
    # An optional name the contributing card chose for the missing tool (`{name, namespace,
    # scope}`) rides through — the base validates it before use (`docs/reference/project_usage_contract.md` §3).
    proposed = record.get('proposed')
    if isinstance(proposed, dict) and str(proposed.get('name') or '').strip():
        out['proposed'] = {'name': str(proposed.get('name') or '').strip().lower(),
                           'namespace': str(proposed.get('namespace') or proposed.get('folder')
                                            or '').strip().lower(),
                           'scope': proposed.get('scope') if isinstance(proposed.get('scope'),
                                                                        (str, dict)) else ''}
    return out


def _last_error_line(module: str, signals: list) -> str:
    """The last error line for a crashing tool, when a contributed signal carries it (the journal keeps no error text)."""
    best = None
    for signal in signals:
        text = f"{signal.get('what', '')} {signal.get('note', '')}"
        if module and module in text and signal['kind'] in ('time_sink', 'hook_block'):
            if best is None or signal['ts'] >= best['ts']:
                best = signal
    return _trim(best.get('note') or best.get('what') or '', 120) if best else ''


def _evidence_lines(decision: dict) -> list:
    lines = []
    for source, items in decision.get('evidence', {}).items():
        for item in items:
            if source == 'search_journal':
                if 'count' in item:
                    best = item.get('best') or {}
                    lines.append(f"search: {item['count']} weak searches, {item['sessions']} sessions, "
                                 f"{item['first']}…{item['last']}, best {best.get('hit') or '—'} "
                                 f"({best.get('score')})")
                else:
                    lines.append(f"search: offered first {item['shown']}×, never run")
            elif source == 'chain':
                lines.append(f"chain: {' → '.join(item.get('tools') or [])} — "
                             f"{item.get('count', 0)} runs on {item.get('days', 0)} days, "
                             f"{item.get('sessions', 0)} sessions, "
                             f"{item.get('first', '')}…{item.get('last', '')}")
                for search in item.get('searches') or []:
                    lines.append(f"  search: {search.get('query', '')} × {search.get('count', 0)}")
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
    """The event's project — the hub's one attribution rule, machinery labels name no project."""
    return tool_usage_event_project(event)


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


def _pending_key(journal_mtime, days: int, scope: str, jaccard, with_synthetic: bool = False,
                 root: str = '', inventory: list | None = None,
                 signals: list | None = None) -> dict:
    """The cache identity of one pending line: the inputs the COUNT depends on, all of them.

    The journal and state mtimes age the evidence; the project root says WHOSE report the line
    is (two projects sharing the machine journal must never share one line); the inventory
    stamp (size + a digest of the module names) moves when a tool appears or disappears — the
    topic check and the accepted-create close read it; the signals fingerprint (count + the
    newest record stamp) moves when a fresh retro record lands, so the pending line never
    serves a count the store has already outgrown.
    """
    state_path = tool_usage_decisions_state_path()
    state_mtime = state_path.stat().st_mtime if state_path.is_file() else 0
    key = {'journal_mtime': journal_mtime or 0, 'state_mtime': state_mtime,
           'days': days, 'scope': scope, 'jaccard': jaccard, 'with_synthetic': with_synthetic}
    if root:
        key['root'] = str(root)
    key['inventory'] = _inventory_stamp(inventory)
    key['signals'] = _signals_stamp(signals)
    return key


def _inventory_stamp(inventory) -> list:
    """[count, digest] of the inventory modules; [] — no inventory given (the unchecked report)."""
    if inventory is None:
        return []
    names = sorted(str(tool.get('module') or '') for tool in inventory)
    digest = hashlib.sha1('\n'.join(names).encode('utf-8')).hexdigest()[:12]
    return [len(names), digest]


def _signals_stamp(signals) -> list:
    """[count, newest ts] of the contributed signals — moves when a source gains or loses a row."""
    if not signals:
        return [0, 0]
    stamps = [int(s.get('ts') or 0) for s in signals]
    return [len(stamps), max(stamps)]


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
