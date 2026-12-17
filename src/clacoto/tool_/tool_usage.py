"""
Tool statistics: what gets run and how often, how searches end, and why a tool stays invisible.

Two questions that had no way to be answered before: which tools are called most and which are never
called; and — if never called — **why**. There are three reasons, and they are treated differently:

* `unfindable` — search does not return the tool even by its own description: a defect in the listing or
  docstring, fix the code;
* `shown_not_run` — search showed it, but nobody ran it: the description misleads
  or the tool is not needed;
* `never_surfaced` — no runs, no shows: just a rare task.

The journal is an append-only JSONL `~/.cache/tool_usage/usage.jsonl` (0600; `TOOL_USAGE_FILE` changes
the path, `TOOL_USAGE_OFF=1` turns it off). Only module names, return codes, seconds and the words of
the search query are written; **run arguments are not written** — they can hold keys. A write never throws:
the journal must not break the tool. Every event is also dual-written to the unified event journal
(`clacoto.clacoto.clacoto_journal`), and the readers are cut over to that stream: `tool_usage_load`
projects the `tool.*` events back into this record shape and merges the legacy file as the fallback
(the legacy copy wins a dedupe tie while dual-write runs; `CLACOTO_JOURNAL_READ=0` reads legacy only). The search project hangs a record in `ToolFindProject.search`, a run —
the project entry point (`cct`). Every record is marked with a session number: the agent console (Claude Code —
`CLAUDE_CODE_SESSION_ID`, subagent consoles — `DSH_SESSION_ID`) puts it into the command environment.

Weak searches are not just listed: `tool_usage_weak` counts and clusters them into missing-tool
candidates (repeated and recent first, each with a class — "no tool" vs "described with other
words"), and the summary prints them as a "Missing tools — candidates" table. `--weak` shows all
clusters, `--all-projects` — the whole machine journal.

`tool_usage_decisions` folds every signal — the weak clusters, the run journal's crashes, the
inventory's untouched tools and the `usage_signals` contributed by other plugins — into one ranked
"Tool decisions" report (create / improve description / fix / remove-merge), each with a stable id,
a weight, evidence by source, nearest tools and a suggested name. A short top list rides along with
the default summary; `--decisions` prints the full report, `--json` the versioned whole-report
contract, `--pending` a cheap one-line summary for a hook, `--decide <id> accept|reject|later|done`
settles one on the machine (`~/.cache/clacoto/usage/decisions.json`); an accepted or done decision
leaves the active list and re-opens only on evidence that arrived after its settle time.

Synthetic records are not people's work: bench probes (`TOOL_USAGE_SYNTHETIC=1`), DSH agent-card
shells (`DSH_SHELL=1` without a Claude Code console), board card sessions (`continuous-…`) and
calls from `.claude/worktrees/dsh-*` worktrees are marked `synthetic: true` (+ `origin`) at the
source; old unmarked records are judged by the record-decidable rules at read time. The stats,
the weak clusters and the decisions report exclude them; `--with-synthetic` shows them.

    python3 -m tool_.tool_usage --days 30 --project <project-name>   # summary from the journal
    python3 -m tool_.tool_usage --project tool_find                  # finds by direct `tool_find`
    python3 -m tool_.tool_usage --weak [--all-projects]              # missing-tool candidates
    python3 -m tool_.tool_usage --decisions [--json] [--all-projects]  # the unified tool decisions
    python3 -m tool_.tool_usage --decide <id> accept|reject|later|done [--note …]
    python3 -m tool_.tool_usage --pending                            # one-line hook summary
    python3 -m tool_.tool_usage --probe-catalog                      # findability of shared-layer functions

Search: tool usage statistics; tool decisions; missing tools candidates; weak searches; run frequencies; search outcomes.
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

# The console/marker env names live in the env registry (`config_.config_env`) — the single
# source. Imported here (core → tool is the legal direction) so existing `tool_usage.<NAME>`
# importers keep the very same objects; the semantic notes below describe each marker.
from clacoto.config_.config_env import (TOOL_USAGE_DSH_SHELL_ENV, TOOL_USAGE_PROBE_ENV,
                                        TOOL_USAGE_SESSION_ENV, TOOL_USAGE_SYNTHETIC_ENV)

# The default journal path — part of the frozen plugin-facing surface (docs/ecosystem.md §4.1):
# an extension reads the journal through `tool_usage_session_counts`, the format is documented there.
TOOL_USAGE_FILE = Path.home() / '.cache' / 'tool_usage' / 'usage.jsonl'
# A run within this window after a search counts as its outcome: the search "worked".
TOOL_USAGE_WINDOW_MIN = 10
# How many first search findings to remember: a human reads the top of the output.
TOOL_USAGE_HITS = 5
# How many top findings to look at in the probe: the same cap as the search output.
TOOL_USAGE_PROBE_LIMIT = 8
# The sure-crash code: `tool_run` exits `TOOL_RUN_CRASH` (EX_SOFTWARE) on an unhandled
# exception / traceback. A signal-killed process is a crash too (negative rc, or the shell
# 128+N convention). Every other non-zero code is a working refusal unless the tool's
# docstring declares it a crash (`Crash codes: …`, see `tool_usage_decisions`).
TOOL_USAGE_CRASH_RC = 70
# The shell signal convention: 128+N means the process died on signal N — a crash, not an answer.
TOOL_USAGE_SIGNAL_RC_MIN = 128
# A synthetic event (a bench / A-B probe / measurement run / agent-card verification, not a
# person's live work) is marked at the source: `TOOL_USAGE_SYNTHETIC=1` in the environment makes
# `tool_usage_log` write `synthetic: true`. The bench (`tool_find_bench`) and the visibility measure
# (`tool_find_semantic_measure`) set it through `tool_usage_synthetic_scope`. An explicit
# verification probe — `CLACOTO_USAGE_PROBE=1`, or `cct find --probe` — marks the search synthetic
# at the source too (`origin: probe`); intent is never guessed from the query text, a real session
# without the marker keeps its searches real. A DSH agent shell (`DSH_SHELL=1` without a Claude
# Code console session) and a DSH board card session (`continuous-…` session id) are marked the
# same way, with an `origin` label; so is a call from a `.claude/worktrees/dsh-*` card worktree.
# The decisions report and the weak-query stats drop synthetic events (`tool_usage_event_live`,
# also applied to old unmarked records at read time); `--with-synthetic` shows them. A
# session-less event is not synthetic by itself — the junk filter and the topic gate remove the
# probe-like ones.
# The explicit opt-out for a verification query: `CLACOTO_USAGE_PROBE=1` (or `cct find --probe`)
# marks the search synthetic at the source (`origin: probe`) — an agent runs a probe to check
# that a tool works, the query is not a person's intent, and the record must not feed the
# decisions. Intent is never guessed from the query text: a real session keeps its searches real.
# The DSH agent-shell marker: every shell tool execution of a DSH session carries it. Without a
# Claude Code console session beside it the shell is a DSH card worker, not the person's console.
# A DSH board card session id starts with this prefix (`continuous-<uuid>`); a Claude Code
# session id is a bare uuid. Decidable from the journal record alone — also at read time.
TOOL_USAGE_DSH_SESSION_PREFIX = 'continuous-'
# A card worktree path carries `.claude/worktrees/dsh-<card>` — a verification probe run from it
# is not a person's search. Decidable from the record's `cwd` alone — also at read time.
TOOL_USAGE_DSH_WORKTREE_PARTS = ('.claude', 'worktrees')
TOOL_USAGE_DSH_WORKTREE_PREFIX = 'dsh-'
# The deploy smoke check runs its probes in a `deploy_smoke_*` temp directory; records from there
# are its probes, not a person's search — decidable from `cwd`, so old unmarked records drop too.
TOOL_USAGE_SMOKE_DIR_PREFIX = 'deploy_smoke_'
# The session number is put into the command environment by the agent console: Claude Code —
# `CLAUDE_CODE_SESSION_ID`, the sub-agent console — `DSH_SESSION_ID`. The first non-empty is taken;
# the Bash hook passes its `session_id` in the `session` field of `tool_usage_log` — it outranks the
# environment. A manual terminal gives no number.
TOOL_USAGE_SESSION_MAX = 64         # the number length cap: a uuid with a prefix; junk does not bloat the journal
# The project name in the journal records: the dispatcher `project_tools_main` writes it (from
# `CLACOTO_NAME` or the root directory name). Without its value the label is the entry name.
TOOL_USAGE_PROJECT_ENV = 'CLACOTO_NAME'
# The service modules of the search and diagnostics themselves do not count as tool runs:
# diagnostics and search are not work with tools, and one finding is already counted in `finds`
# (the search writes the journal itself). Prefix match: `clacoto.tool_.tool_usage` covers both
# `clacoto.tool_.tool_usage_bash` and `clacoto.tool_.tool_usage_session`. Used by both the journal
# writers (the Bash hook) and the session counter — old journal records (short keys) are cleaned
# by the same rule.
TOOL_USAGE_SERVICE_PREFIXES = ('clacoto.tool_.tool_usage', 'clacoto.tool_.tool_find',
                               'clacoto.tool_.tool_recipe', 'clacoto.tool_.recipe.',
                               'tool_.tool_usage', 'tool_.tool_find', 'tool_.tool_recipe', 'tool_.recipe.')


def tool_usage_session_id() -> str:
    """Session number from the command environment; empty — the run is not from an agent console (manual terminal).

    Search: session number from the command environment, is this run from an agent console, the usage session id
    """
    for name in TOOL_USAGE_SESSION_ENV:
        value = str(os.environ.get(name) or '').strip()
        if value:
            return value[:TOOL_USAGE_SESSION_MAX]
    return ''


def tool_usage_is_crash(rc, crash_codes=()) -> bool:
    """Whether a run's return code is a crash (a defect) rather than a working refusal.

    Search: is a return code a crash not a refusal, defect versus working refusal, classify the exit as crash

    A crash is the sure traceback code `TOOL_USAGE_CRASH_RC` (70, `tool_run`'s unhandled
    exception), a signal-killed process (negative rc, or the shell 128+N convention), or a
    code the tool itself declares a crash (`Crash codes: …` in its docstring). Every other
    non-zero code is a refusal — the tool answered "no" (not found / bad args / a gate);
    0 is success. `crash_codes` is the tool's declared extra crash codes.
    """
    try:
        rc = int(rc)
    except (TypeError, ValueError):
        return False
    if rc == 0:
        return False
    return rc == TOOL_USAGE_CRASH_RC or rc < 0 or rc >= TOOL_USAGE_SIGNAL_RC_MIN or rc in crash_codes


def tool_usage_event_live(event: dict) -> bool:
    """Whether a journal event is live work (counts toward decisions and the weak-query stats).

    A synthetic event — a bench / A-B probe / measurement run / DSH card verification marked
    `synthetic: true` at the source — is not live work. Old records written before the marking
    are judged by the same rules where the record alone decides (`tool_usage_synthetic_origin`):
    a `continuous-…` board session id or a `cwd` inside a `.claude/worktrees/dsh-*` card worktree.
    Absence of a session alone is NOT taken as synthetic: the live journal shows real project
    intents recorded without a session id (8 of 12 session-less weak clusters of a consumer project are genuine
    intents), so a blanket no-session rule would drop real decisions. The probe-like session-less
    events are removed instead by the topic gate and the junk filter in `tool_usage_decisions`
    (they carry no project affinity / no content word).

    Search: is a journal event live, does a search count toward decisions, exclude synthetic events.
    """
    if event.get('synthetic'):
        return False
    return not tool_usage_synthetic_origin(str(event.get('session') or ''), str(event.get('cwd') or ''))


def tool_usage_synthetic_origin(session: str = '', cwd: str = '') -> str:
    """The synthetic origin of a journal record judged by the record alone; '' — live work.

    Two rules are decidable from the record itself, so they apply to old unmarked records at
    read time exactly as to new ones at the source:

    * a DSH board card session (`continuous-<uuid>` session id — a Claude Code session id is a
      bare uuid) → `dsh-session`;
    * a working directory inside a `.claude/worktrees/dsh-*` card worktree → `dsh-worktree`
      (the card's own searches and the verification probes run from it are not a person's intent);
    * a working directory inside a `deploy_smoke_*` temp directory → `smoke` (the deploy smoke
      check's own probes).

    The environment markers (the explicit probe flag, the DSH agent shell) are judged at the
    source only — `tool_usage_log` — an old record carries no environment.

    Args:
        session: the record's session id.
        cwd: the record's working directory.

    Returns:
        str: the origin label (`dsh-session`, `dsh-worktree`, `smoke`); '' — nothing synthetic decidable.

    Search: is a record synthetic, judge an old journal record, board session worktree probe origin.
    """
    if str(session or '').startswith(TOOL_USAGE_DSH_SESSION_PREFIX):
        return 'dsh-session'
    parts = Path(str(cwd or '')).parts
    left, right = TOOL_USAGE_DSH_WORKTREE_PARTS
    for i in range(len(parts) - 2):
        if parts[i] == left and parts[i + 1] == right and parts[i + 2].startswith(TOOL_USAGE_DSH_WORKTREE_PREFIX):
            return 'dsh-worktree'
    if any(part.startswith(TOOL_USAGE_SMOKE_DIR_PREFIX) for part in parts):
        return 'smoke'
    return ''


def tool_usage_is_probe() -> bool:
    """Does the command environment declare a probe or synthetic run (not a person's intent).

    Search: is this run a probe, verification search flag, synthetic environment marker.
    """
    return _synthetic_origin_env() == 'probe'


def tool_usage_synthetic_scope(env: str = TOOL_USAGE_SYNTHETIC_ENV):
    """Context manager marking every journal write inside it synthetic (`synthetic: true`).

    The bench and the visibility measure run real searches over real tools, but the queries
    are probes, not a person's intent — their journal events must not feed the decisions
    report. Wrap the probe run: `with tool_usage_synthetic_scope(): …`. `env` — the marker
    the scope sets; the default is the bench marker, `TOOL_USAGE_PROBE_ENV` the probe one.

    Search: mark journal writes synthetic, wrap a bench probe run, the synthetic scope.
    """
    import contextlib

    @contextlib.contextmanager
    def _scope():
        was = os.environ.get(env)
        os.environ[env] = '1'
        try:
            yield
        finally:
            if was is None:
                os.environ.pop(env, None)
            else:
                os.environ[env] = was
    return _scope()


def tool_usage_scope_probe():
    """The scope of a verification probe: `cct find --probe` and a programmatic probe run
    mark every journal write inside it synthetic at the source (`origin: probe`) — the
    explicit opt-out for an agent's verification queries. Intent is never guessed from the

    Search: mark a verification probe, cct find --probe synthetic, opt probe queries out of decisions.
    query text: a real session without the marker keeps its searches real."""
    return tool_usage_synthetic_scope(TOOL_USAGE_PROBE_ENV)


def tool_usage_key(hit: dict) -> str:
    """Tool key from a search hit: `package.module`; empty — the hit is not about a module.

    Search: tool key from a search hit, package module of a hit, the module key of a find
    """
    if hit.get('module'):
        try:
            from clacoto_path import clacoto_path_module_alias
            return clacoto_path_module_alias(hit['module'])   # former names — to the current keys
        except ImportError:
            return hit['module']                              # a wheel: the keys are already canonical
    where = str(hit.get('where') or '')
    if not where.endswith('.py'):
        return ''
    from clacoto.tool_.tool_catalog import tool_catalog_module_name
    return tool_catalog_module_name(where)


def tool_usage_func_key(hit: dict) -> str:
    """Function key from a hit: `package.module:function`; empty — the hit is not about a module function.

    Search: function key from a hit, package module colon function, the function key of a find
    """
    module = tool_usage_key(hit)
    return f'{module}:{hit.get("name")}' if module and hit.get('name') else ''


# The layer prefix the Bash hook writes for layer modules (`clacoto.mysql_.mysql_remote`); the
# dispatcher writes the bare module (`mysql_.mysql_remote`). One journal key per tool: both forms
# count as the same tool.
TOOL_USAGE_LAYER_PREFIX = 'clacoto.'


def tool_usage_short_map(inventory) -> dict:
    """`stem -> full module name` from an inventory of `{'module': 'pkg.stem'}` records.

    Search: stem to full module name map, expand short module names, the short name inventory map

    The journal carries short keys too (`db_query` for `db_.db_query`); the map resolves a short
    key to the same tool the full forms count. First record wins when two packages share a stem
    (the inventory is ordered: `.clacoto/` overrides the inherited layer).
    """
    short: dict = {}
    for tool in inventory or []:
        module = str((tool or {}).get('module') or '')
        stem = module.rsplit('.', 1)[-1] if '.' in module else module
        if stem:
            short.setdefault(stem, module)
    return short


def tool_usage_name_key(name, short_map: dict | None = None) -> str:
    """One journal key per tool: strip the `clacoto.` layer prefix and expand a short key.

    Search: one journal key per tool, strip layer prefix and expand short key, normalize a tool key

    `clacoto.mysql_.mysql_remote` → `mysql_.mysql_remote`; `db_query` → `db_.db_query` through
    the inventory map. A name without a dot and without a map entry stays as it is — there is
    nothing better to resolve it to.
    """
    name = str(name or '').strip()
    if name.startswith(TOOL_USAGE_LAYER_PREFIX):
        name = name[len(TOOL_USAGE_LAYER_PREFIX):]
    if short_map and '.' not in name:
        return short_map.get(name, name)
    return name


def tool_usage_catalog_probe(root=None, limit: int = TOOL_USAGE_PROBE_LIMIT) -> dict:
    """
    Findability probe of shared-layer functions: each public function is searched by the first line of its docstring.

    Search: findability probe of layer functions, search each function by its first line, can every tool be found

    Tests, private functions, functions without a description, `main` and `tool_find` itself (it excludes itself
    from the output on purpose) do not take part. Rank 0 for a low-level function behind a facade —
    usually a correct output, not a defect: look at who stands above. About 0.15 s per function —
    fifteen hundred functions is minutes; probe queries are not written to the journal.

    Args:
        root: listing root; empty — `clacoto` itself.

    Returns:
        `{'package.module:function': rank | 0}`.
    """
    from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog, tool_catalog_module_name
    from clacoto.tool_.tool_find import tool_find, tool_find_is_self
    base = root or TOOL_CATALOG_ROOT
    inventory = [{'module': f'{tool_catalog_module_name(r["where"])}:{r["name"]}', 'summary': r.get('summary', '')}
                 for r in tool_catalog(base)
                 if r.get('kind') == 'func' and r.get('summary') and not r['name'].startswith(('_', 'test_'))
                 and not r['where'].endswith('_test.py')
                 # `main` is the CLI entry, not a tool; the search excludes itself from the output on purpose
                 and r['name'] != 'main' and not tool_find_is_self(r['where'])]
    return tool_usage_probe(inventory, lambda q, n: tool_find(q, limit=n, root=base, roots=[]),
                            limit, key=tool_usage_func_key)


def tool_usage_log(kind: str, project: str, path: str = '', **fields) -> bool:
    """
    Append an event to the journal; never throws.

    The event is also dual-written to the unified event journal (`clacoto_journal_append`,
    kind `tool.<kind>`) — failure-soft, and the legacy record here stays byte-identical
    (the frozen plugin surface, `docs/ecosystem.md` §4.1).

    Args:
        kind: `find` (search: `query`, `hits`, `n`, `best` — best coverage of the query words, `weak` —
            below the search's trust threshold), `run` (run: `name`, `rc`, `sec`) or `recipe`
            (a recipe shown to the session: `recipe`, `root`; one record per recipe — the "℞"
            column counts them, they do not enter run or find statistics). `find` and `run` events
            also get a `cwd` field — the working directory the record was written from: by it the stats
            assign the event to a project when the `project` label is unreliable (old records
            without `cwd` stay as they are). A synthetic call — the explicit probe flag
            (`TOOL_USAGE_SYNTHETIC=1`), the verification-probe marker (`CLACOTO_USAGE_PROBE=1`,
            or `cct find --probe`), a DSH agent shell, a board card session or a card-worktree
            `cwd` — gets `synthetic: true` and an `origin` label; the stats and decisions exclude
            such records (`tool_usage_event_live`).
        project: whose journal (project name — `CLACOTO_NAME` or the root name); by it
            the statistics filters.
        path: journal file; empty — `TOOL_USAGE_FILE` from the environment or the default.

    Returns:
        True — written; False — turned off (`TOOL_USAGE_OFF`, or pytest runs without an explicit path)
        or the write failed.

    Search: append a journal event, log a tool search or run, write the usage journal.
    """
    if os.environ.get('TOOL_USAGE_OFF') == '1':
        return False
    if not path and 'PYTEST_CURRENT_TEST' in os.environ and not os.environ.get('TOOL_USAGE_FILE'):
        return False  # tests do not write the real journal: an explicit `path` or TOOL_USAGE_FILE — allowed
    try:
        target = Path(path or os.environ.get('TOOL_USAGE_FILE') or TOOL_USAGE_FILE)
        target.parent.mkdir(parents=True, exist_ok=True)
        # The session number to reconcile by — from the command environment (`tool_usage_session_id`):
        # the Bash hook and `cct` take it the same way; by it the session table counts the session's
        # tools (`tool_usage_session`). The caller's `session` field (the hook payload) overrides the
        # environment.
        session = tool_usage_session_id()
        extra = {'session': session} if session else {}
        try:
            cwd = str(fields.get('cwd') or os.getcwd())
        except OSError:
            cwd = str(fields.get('cwd') or '')
        # Synthetic at the source: the explicit probe flag, a DSH agent shell (a card worker,
        # not the person's console), or the record-level rules (board session, card worktree).
        origin = _synthetic_origin_env() or tool_usage_synthetic_origin(
            str(fields.get('session') or session), cwd)
        if origin:
            extra['synthetic'] = True       # a bench / probe / card run, not a person's live work
            extra['origin'] = origin
        if kind in ('find', 'run'):
            # where the project lay: the search's own `project` label is sometimes a module name
            # (tool_find_steps), so the statistics' project binding goes by `cwd`; the caller's explicit
            # field is stronger
            extra['cwd'] = cwd
        line = json.dumps({'t': int(time.time()), 'kind': kind, 'project': project,
                           **extra, **fields}, ensure_ascii=False)
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as out:
            out.write(line + '\n')
        _usage_journal_note(kind, project, fields, session)   # the unified journal's half of the dual-write
        return True
    except (OSError, TypeError, ValueError):
        return False


def tool_usage_load(path: str = '', days: int = 0, project: str = '') -> list:
    """Journal events in order; broken lines are skipped, `days`/`project` are filters.

    The unified event journal is the stream read (`tool.*` events projected into the legacy
    record shape); the legacy file is the compat fallback merged in — it goes back further
    than the journal, and a writer without the dual-write still lands there. A dual-written
    pair is deduped by `(kind, t, name/session)` and the legacy copy wins the tie (the frozen
    byte-format). An explicit `path` names the legacy file as the only source;
    `CLACOTO_JOURNAL_READ=0` turns the journal half off entirely.

    Search: journal events in order with filters, read the usage journal by days and project, load tool usage events
    """
    target = Path(path or os.environ.get('TOOL_USAGE_FILE') or TOOL_USAGE_FILE)
    events = _usage_legacy_load(target, days, project)
    if path or os.environ.get('CLACOTO_JOURNAL_READ') == '0':
        return events
    from clacoto.clacoto.clacoto_journal import (clacoto_journal_legacy, clacoto_journal_load,
                                                 clacoto_journal_merge)
    envelopes = clacoto_journal_load(days=days, project=project, prefix='tool.')
    rows = [row for row in (clacoto_journal_legacy(e) for e in envelopes) if row is not None]
    return clacoto_journal_merge(rows, events, _usage_merge_key, slack=1)


def tool_usage_probe(inventory: list, search, limit: int = TOOL_USAGE_PROBE_LIMIT, key=None) -> dict:
    """
    Is every tool findable by its own description: a search defect, not a rarity.

    Args:
        inventory: `[{'module': 'pkg.mod', 'summary': '…'}]` — what the project can do.
        search: `search(query, limit) -> [hit]` — the project's search (`ToolFindProject.search`).
        limit: how many top hits count as "found".
        key: hit → key compared with the listing `module`; empty — `tool_usage_key` (module).
            For a function-level probe — `tool_usage_func_key`.

    Returns:
        `{module: rank (from 1) | 0}` — 0: it is not in the top `limit`. A tool without a description
        gets 0: there is nothing to search it by, and that is also a defect.
    """
    ranks, was = {}, os.environ.get('TOOL_USAGE_OFF')
    os.environ['TOOL_USAGE_OFF'] = '1'  # probe queries are not people's searches: they do not go to the journal
    try:
        for tool in inventory:
            summary = str(tool.get('summary') or '').strip()
            rank = 0
            if summary:
                keys = _tool_usage_unique((key or tool_usage_key)(hit) for hit in search(summary, limit))[:limit]
                rank = keys.index(tool['module']) + 1 if tool['module'] in keys else 0
            ranks[tool['module']] = rank
    finally:
        if was is None:
            os.environ.pop('TOOL_USAGE_OFF', None)
        else:
            os.environ['TOOL_USAGE_OFF'] = was
    return ranks


def tool_usage_stats(events: list, inventory: list | None = None, probe: dict | None = None,
                     window_min: int = TOOL_USAGE_WINDOW_MIN) -> dict:
    """
    Summarize the journal: run frequencies, search outcomes, a diagnosis for each untouched tool.

    Search: summarize the journal run frequencies and outcomes, diagnosis for untouched tools, usage statistics summary

    Args:
        events: `tool_usage_load` events.
        inventory: `[{'module', 'summary'}]` — all project tools; without it there are no "untouched".
        probe: `tool_usage_probe` result; without it `unfindable` is not determined.

    Returns:
        `{'finds': {'total','zero','weak','followed'}, 'runs': [(module, count)],
        'failed': [(module, count)] — crashes (rc 70 / a signal / a declared crash code),
        'declined': [(module, count)] — working refusals (any other non-zero rc), 'shown': {module: count}, 'idle': {diagnosis: [modules]}, 'misses': [query, …],
        'weak': [query, …] — for a query there is no tool or it is badly described,
        'weak_events': [event, …] — the weak find events themselves (the material of the
        missing-tool clusters, `tool_usage_weak`), 'runs_at': [(t, name), …] — run times for
        the follow-up check, 'inventory_run': int — inventory tools with at least one run}` —
        `followed`: after a search, within the window, one of its top results was run; `misses` — queries
        without hits or without a follow-up run (material for description edits).
    """
    runs, failed, declined, shown = Counter(), Counter(), Counter(), Counter()
    finds = {'total': 0, 'zero': 0, 'weak': 0, 'followed': 0}
    misses, weak, weak_events = [], [], []
    # One key per tool: the journal carries `clacoto.`-prefixed and short names too — they must
    # not split the counts of the same tool (the shown-vs-run join below compares these keys).
    short_map = tool_usage_short_map(inventory)
    runs_at = [(e['t'], tool_usage_name_key(e.get('name', ''), short_map))
               for e in events if e.get('kind') == 'run']
    for event in events:
        if event.get('kind') == 'run':
            name = tool_usage_name_key(event.get('name', ''), short_map)
            runs[name] += 1
            rc = event.get('rc', 0)
            if tool_usage_is_crash(rc):
                failed[name] += 1
            elif rc:
                declined[name] += 1
        elif event.get('kind') == 'find':
            hits = list(event.get('hits') or [])
            finds['total'] += 1
            shown.update(tool_usage_name_key(hit, short_map) for hit in hits)
            if event.get('weak'):
                finds['weak'] += 1
                weak.append(event.get('query', ''))
                weak_events.append(event)
            if not hits:
                finds['zero'] += 1
                misses.append(event.get('query', ''))
            else:
                hit_keys = {tool_usage_name_key(hit, short_map) for hit in hits}
                if any(t >= event['t'] and t - event['t'] <= window_min * 60 and name in hit_keys
                       for t, name in runs_at):
                    finds['followed'] += 1
                else:
                    misses.append(event.get('query', ''))
    idle = {'unfindable': [], 'shown_not_run': [], 'never_surfaced': []}
    for tool in inventory or []:
        module = tool['module']
        key = tool_usage_name_key(module, short_map)   # the counters' key — the same normalization
        if runs[key]:
            continue
        if probe is not None and probe.get(module, 1) == 0:
            idle['unfindable'].append(module)
        elif shown[key]:
            idle['shown_not_run'].append(module)
        else:
            idle['never_surfaced'].append(module)
    # The inventory tools that actually ran — the distinct-run count is larger: the journal
    # carries foreign and external tool names too, so "X of Y" must not read as a subset.
    inventory_keys = {tool_usage_name_key(tool['module'], short_map) for tool in inventory or []}
    inventory_run = sum(1 for key in runs if key in inventory_keys)
    return {'finds': finds, 'runs': runs.most_common(), 'failed': failed.most_common(),
            'declined': declined.most_common(), 'shown': dict(shown), 'idle': idle,
            'misses': misses, 'weak': weak, 'weak_events': weak_events, 'runs_at': runs_at,
            'inventory_run': inventory_run}


def tool_usage_format(stats: dict, top: int = 10, total_tools: int = 0,
                      weak_all: bool = False, all_projects: bool = False,
                      jaccard: float | None = None) -> str:
    """Summary in words: most frequent, untouched by reasons, search outcome, missing-tool candidates.

    The weak searches are shown as the "Missing tools — candidates" table of
    `tool_usage_weak` (counted, clustered, ranked, classified) instead of a raw query list;
    `weak_all` lifts the top cap (`--weak`), `all_projects` adds the projects column,
    `jaccard` sets the grouping threshold. A stats dict without `weak_events` (built by
    hand, an old caller) falls back to the raw list of the last weak queries.

    Search: format the usage summary, most frequent tools, missing tool candidates, the usage report in words.
    """
    finds, lines = stats['finds'], []
    rate = f'{100 * finds["followed"] // finds["total"]}%' if finds['total'] else '—'
    lines.append(f'Search: {finds["total"]} queries, weak {finds.get("weak", 0)} (no tool or it is '
                 f'badly described), ended with a run of a found one {finds["followed"]} ({rate})')
    runs_sum = sum(n for _, n in stats['runs'])
    tail = ''
    if total_tools:
        tail = (f' (inventory tools run {stats["inventory_run"]} of {total_tools})'
                if 'inventory_run' in stats else f' of {total_tools}')
    lines.append(f'Runs: {runs_sum}, distinct tools {len(stats["runs"])}' + tail)
    lines += ['', f'Most often ({top}):'] + [f'  {n:>5}  {name}' for name, n in stats['runs'][:top]]
    if stats['failed']:
        lines += ['', 'Crash (traceback or signal — a defect):'] + [f'  {n:>5}  {name}' for name, n in stats['failed'][:top]]
    if stats.get('declined'):
        lines += ['', 'Answer "no" (a non-zero refusal code — a working refusal, not a failure):'] + [
            f'  {n:>5}  {name}' for name, n in stats['declined'][:top]]
    notes = {'unfindable': 'not findable even by their own description — fix the listing/docstring',
             'shown_not_run': 'search showed them, nobody ran them — description or unneeded',
             'never_surfaced': 'no runs, no shows — a rare task'}
    for key, text in notes.items():
        names = stats['idle'][key]
        if names:
            lines += ['', f'{len(names)} {text}:'] + [f'  {name}' for name in names]
    if stats.get('weak_events'):
        from clacoto.tool_.tool_usage_weak import tool_usage_weak_clusters, tool_usage_weak_table
        clusters = tool_usage_weak_clusters(stats['weak_events'], stats.get('runs_at') or (),
                                            jaccard=jaccard)
        lines += ['', tool_usage_weak_table(clusters, top=None if weak_all else top,
                                            all_projects=all_projects)]
    elif stats.get('weak'):
        lines += ['', 'Weak queries — no tool or the description uses the wrong words:'] + [
            f'  "{q}"' for q in list(dict.fromkeys(stats['weak']))[-10:]]
    if stats['misses']:
        lines += ['', 'Queries without an outcome (latest):'] + [
            f'  "{q}"' for q in list(dict.fromkeys(stats['misses']))[-10:]]
    return '\n'.join(lines)


def _tool_usage_unique(keys) -> list:
    """Keys without repeats and empties, in first-occurrence order: a module can have several function hits."""
    return list(dict.fromkeys(key for key in keys if key))


def _synthetic_origin_env() -> str:
    """The synthetic origin the command environment declares; '' — no environment marker.

    `TOOL_USAGE_SYNTHETIC=1` — an explicit bench / probe scope. `CLACOTO_USAGE_PROBE=1` — an
    explicit verification probe (`cct find --probe` sets it): the query checks a tool, not a
    person's intent. `DSH_SHELL=1` without a Claude Code console session — a DSH agent shell:
    every shell of a DSH card worker carries it, and its searches are the card's work (often
    verification probes), not the person's live intent. A Claude Code session id beside it means
    the shell serves the person's console — live.
    """
    if os.environ.get(TOOL_USAGE_SYNTHETIC_ENV) == '1':
        return 'probe'
    if os.environ.get(TOOL_USAGE_PROBE_ENV) == '1':
        return 'probe'
    if (os.environ.get(TOOL_USAGE_DSH_SHELL_ENV) == '1'
            and not os.environ.get(TOOL_USAGE_SESSION_ENV[0])):
        return 'dsh-subagent'
    return ''


def _usage_legacy_load(target: Path, days: int, project: str) -> list:
    """The legacy usage file's events in order; broken lines skipped, `days`/`project` filters."""
    if not target.is_file():
        return []
    since = time.time() - days * 86400 if days else 0
    events = []
    for line in target.read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (isinstance(event, dict) and event.get('t', 0) >= since
                and (not project or event.get('project') == project)):
            events.append(event)
    return sorted(events, key=lambda e: e.get('t', 0))


def _usage_merge_key(event: dict) -> tuple:
    """The usage dedupe key: kind, whole second, the tool/query/recipe name, the session."""
    return (event.get('kind'), int(event.get('t') or 0),
            str(event.get('name') or event.get('query') or event.get('recipe') or ''),
            str(event.get('session') or ''))


def _usage_journal_note(kind: str, project: str, fields: dict, session: str) -> None:
    """The unified-journal half of the dual-write: a `tool.<kind>` event beside the legacy record.

    The legacy line stays byte-identical (the frozen plugin surface, `docs/ecosystem.md`
    §4.1); this note is failure-soft — the unified journal must not change the legacy
    writer's answer. The payload keeps the caller's fields (a later reader cutover projects
    them back into the legacy shape); the envelope's session is the effective one — the
    caller's `session` field outranks the environment, exactly as in the legacy record.
    `tool_` is core-side during the transition, so the import of the core journal is legal
    (`code_deps`); it is lazy so the module top stays light and no import cycle forms.
    """
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        clacoto_journal_append('tool.' + str(kind), dict(fields),
                               session=str(fields.get('session') or session), project=project)
    except Exception:                    # noqa: BLE001 — the dual-write must not break the legacy journal
        pass


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='tool_usage', description=__doc__.split('\n')[1])
    ap.add_argument('--days', type=int, default=0, help='how many days back; 0 — all time')
    ap.add_argument('--project', default='', help='whose journal (project name)')
    ap.add_argument('--file', default='')
    ap.add_argument('--top', type=int, default=10)
    ap.add_argument('--weak', action='store_true',
                    help='show all missing-tool clusters, not only the top ones')
    ap.add_argument('--json', action='store_true',
                    help='machine output: the versioned whole tool-decisions report')
    ap.add_argument('--all-projects', action='store_true',
                    help='aggregate the whole machine journal, not one project')
    ap.add_argument('--roots', nargs='+', default=[], metavar='DIR',
                    help='only events whose cwd lies under these directories (implies --all-projects)')
    ap.add_argument('--jaccard', type=float, default=None,
                    help='token-overlap threshold for grouping near-duplicate weak queries (default 0.6)')
    ap.add_argument('--decisions', action='store_true',
                    help='the full unified tool-decisions report (create/improve/fix/remove)')
    ap.add_argument('--decide', nargs=2, metavar=('ID', 'ACTION'), default=None,
                    help='settle a decision: accept | reject | later | done')
    ap.add_argument('--apply', metavar='ID', default='',
                    help='apply a memory improve_description proposal: edit the Search line, run the probe check')
    ap.add_argument('--note', default='', help='a note kept with --decide')
    ap.add_argument('--with-synthetic', action='store_true',
                    help='include synthetic records (bench probes, DSH card searches) in the stats and decisions')
    ap.add_argument('--pending', action='store_true',
                    help='a cheap one-line summary of new decisions (for a hook)')
    ap.add_argument('--remove-days', type=int, default=60,
                    help='never-shown-never-run window for a retire candidate (default 60)')
    ap.add_argument('--weights', default='', help='weight-formula knobs as JSON (half_life, project_bonus, minutes_weight)')
    ap.add_argument('--probe-catalog', action='store_true',
                    help='findability probe of all shared-layer functions (minutes)')
    a = ap.parse_args(argv)
    if a.probe_catalog:
        ranks = tool_usage_catalog_probe()
        lost = sorted(name for name, rank in ranks.items() if rank == 0)
        spread = Counter(ranks.values())
        print(f'functions: {len(ranks)}; first: {spread[1]}; in top {TOOL_USAGE_PROBE_LIMIT}: '
              f'{len(ranks) - len(lost)}; not findable by their own description: {len(lost)}')
        print('\n'.join(f'  {name}' for name in lost))
        return 1 if lost else 0
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions, tool_usage_decisions_decide,
                                             tool_usage_decisions_format, tool_usage_decisions_pending,
                                             tool_usage_decisions_top, tool_usage_signals,
                                             tool_usage_decisions_state_load)
    cross = bool(a.all_projects or a.roots)
    scope = 'all-projects' if cross else 'project'
    events = tool_usage_load(a.file, a.days, '' if cross else a.project)
    if a.roots:
        from clacoto.tool_.tool_usage_weak import tool_usage_weak_under_roots
        events = [e for e in events if tool_usage_weak_under_roots(e, a.roots)]
    if not a.with_synthetic:
        events = [e for e in events if tool_usage_event_live(e)]
    weights = json.loads(a.weights) if a.weights else None
    signals = tool_usage_signals()
    state = tool_usage_decisions_state_load()
    common = dict(days=a.days, scope=scope, jaccard=a.jaccard, remove_days=a.remove_days,
                  weights=weights, with_synthetic=a.with_synthetic)
    if a.apply:
        from clacoto.tool_.tool_usage_memory import tool_usage_memory_apply
        report = tool_usage_decisions(events, [], signals, state, light=False, **common)
        decision = next((d for d in report['decisions'] if d['id'] == a.apply), None)
        if decision is None:
            print(f'no active decision {a.apply}', file=sys.stderr)
            return 2
        result = tool_usage_memory_apply(decision)
        print(result['text'] or result['error'])
        return 0 if result['ok'] else 1
    if a.decide:
        report = tool_usage_decisions(events, [], signals, state, light=False, **common)
        result = tool_usage_decisions_decide(a.decide[0], a.decide[1], a.note, report=report)
        if not result['ok']:
            print(result.get('error', 'cannot decide'), file=sys.stderr)
            return 2
        print(f"{result['action']} {result['id']}")
        if result['task']:
            print('\n' + result['task'])
        return 0
    if a.pending:
        target = Path(a.file or os.environ.get('TOOL_USAGE_FILE') or TOOL_USAGE_FILE)
        mtime = target.stat().st_mtime if target.is_file() else 0
        print(tool_usage_decisions_pending(events, [], signals, state, a.days, scope, a.jaccard,
                                           journal_mtime=mtime, with_synthetic=a.with_synthetic))
        return 0
    if a.json:
        report = tool_usage_decisions(events, [], signals, state, light=False, **common)
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    if a.decisions:
        report = tool_usage_decisions(events, [], signals, state, light=False, **common)
        print(tool_usage_decisions_format(report))
        # A ready domain is a graduation candidate (docs/ecosystem.md). The note is shown
        # only from the layer checkout, where graduation is actionable — the graph walk it
        # needs stays out of the consumer-project report. Failure-soft, names no extension.
        if (Path.cwd() / 'src' / 'clacoto').is_dir():
            from clacoto.clacoto.code_.code_graduation import code_graduation_candidates
            from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT
            for line in code_graduation_candidates(TOOL_CATALOG_ROOT):
                print(line)
        return 0
    if not events:
        print('journal is empty')
        return 0
    text = tool_usage_format(tool_usage_stats(events), a.top, weak_all=a.weak,
                             all_projects=cross, jaccard=a.jaccard)
    report = tool_usage_decisions(events, [], signals, state, light=True, **common)
    print(text + '\n\n' + tool_usage_decisions_top(report))
    return 0
if __name__ == '__main__':
    sys.exit(_main())
