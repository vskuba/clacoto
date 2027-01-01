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
the path, `TOOL_USAGE_OFF=1` turns it off). Module names, return codes, seconds and the words of
the search query are written; a failed run also keeps its command arguments as one masked line (the
home folder becomes `~`, and secrets are masked before the 300-character cut). A write never throws:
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
    python3 -m tool_.tool_usage --decisions --shown   # the waiting rows of the stats page
    python3 -m tool_.tool_usage --decide <id> accept|reject|later|done [--note …]
    python3 -m tool_.tool_usage --pending                            # one-line hook summary
    python3 -m tool_.tool_usage --probe-catalog                      # findability of shared-layer functions

Search: tool usage statistics; tool decisions; missing tools candidates; weak searches; run frequencies; search outcomes.
Documentation: tool_usage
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
from clacoto_tools.config_.config_env import (TOOL_USAGE_DSH_SHELL_ENV, TOOL_USAGE_PROBE_ENV,
                                        TOOL_USAGE_SESSION_ENV, TOOL_USAGE_SYNTHETIC_ENV)

# The session/synthetic envelope rules live in the journal (the record's owner) — core below
# `tool_`. Re-exported here under the frozen names so every existing `tool_usage.<name>` importer
# keeps the very same objects; the dependency points down (tool_ → journal), cutting the journal's
# former upward reference (the core SCC). See `clacoto.clacoto.clacoto_journal`.
from clacoto.clacoto.clacoto_journal import (TOOL_USAGE_DSH_SESSION_PREFIX,
                                             TOOL_USAGE_DSH_WORKTREE_PARTS,
                                             TOOL_USAGE_DSH_WORKTREE_PREFIX,
                                             TOOL_USAGE_SESSION_MAX, TOOL_USAGE_SMOKE_DIR_PREFIX)
from clacoto.clacoto.clacoto_journal import clacoto_journal_session_id as tool_usage_session_id
from clacoto.clacoto.clacoto_journal import clacoto_journal_synthetic_origin as tool_usage_synthetic_origin
from clacoto.clacoto.clacoto_journal import _clacoto_journal_synthetic_origin_env as _synthetic_origin_env

# The journal READER half — the path constant, the live filter and the key normalizers — lives in the
# `tool_usage_journal` leaf, which stands above the journal only and below everything that reads
# events (the graduation report among them). Re-imported here under the frozen names (the same
# stance as the journal re-exports above) so every existing `tool_usage.<name>` importer keeps the
# very same objects; the hub keeps the writer half (`tool_usage_log`) and the reports.
from clacoto.tool_.tool_usage_journal import (TOOL_USAGE_FILE, TOOL_USAGE_LAYER_PREFIX,
                                              tool_usage_journal_path)
from clacoto.tool_.tool_usage_journal import _usage_merge_key
from clacoto.tool_.tool_usage_journal import tool_usage_journal_event_actor
from clacoto.tool_.tool_usage_journal import tool_usage_journal_event_live as tool_usage_event_live
from clacoto.tool_.tool_usage_journal import tool_usage_journal_load as tool_usage_load
from clacoto.tool_.tool_usage_journal import tool_usage_journal_name_key as tool_usage_name_key
from clacoto.tool_.tool_usage_journal import tool_usage_journal_short_map as tool_usage_short_map
# The report halves (`tool_usage_weak`, `tool_usage_decisions`, `tool_usage_memory`) sit ABOVE the
# search floor, and the search floor reads this hub — so the hub importing them closed a circle over
# the whole usage family. They contribute into a table instead (`tool_usage_sections`, the core twin
# of the `usage_signals` contract in docs/rule/ecosystem.md §1) and this module reads the table: the
# writer, the stats and the CLI stay here, the report sections arrive from the tiles that own them.
from clacoto.tool_.tool_usage_sections import tool_usage_sections_get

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
# session-less event is not synthetic by itself — the junk filter and the topic check remove the
# probe-like ones.
# The explicit opt-out for a verification query: `CLACOTO_USAGE_PROBE=1` (or `cct find --probe`)
# marks the search synthetic at the source (`origin: probe`) — an agent runs a probe to check
# that a tool works, the query is not a person's intent, and the record must not feed the
# decisions. Intent is never guessed from the query text: a real session keeps its searches real.
# The DSH agent-shell marker: every shell tool execution of a DSH session carries it. Without a
# Claude Code console session beside it the shell is a DSH card worker, not the person's console.
# The DSH-session / worktree / smoke prefixes and the session length cap are re-exported from the
# journal above (the record's owner); their semantic notes live there.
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


# The stems of the search machinery's own modules: a bench/probe record with no project to bind
# to is named by the writer after itself (`tool_find`, `tool_find_steps`), so these labels name
# NO project (the Dec 6–7 burst; `tool_stats` marks the same records synthetic — data bug 6).
TOOL_USAGE_MACHINERY_STEMS = tuple(dict.fromkeys(
    one.rstrip('.').rsplit('.', 1)[-1] for one in TOOL_USAGE_SERVICE_PREFIXES))


def tool_usage_machinery_label(label: str) -> bool:
    """Whether a journal project label is the search machinery naming itself, not a project.

    Search: bench probe label is not a project, tool_find tool_find_steps module label, machinery
    stems of the journal records

    The writer binds an unattributed record to its own module (`tool_find`, `tool_find_steps`, a
    dotted `clacoto.tool_.tool_recipe` form); the sub-module of a stem reads `stem_…`. A real
    repository is never shaped like this: `tool_findings` (a name that only begins like a stem)
    stays a project — the bar is the whole stem or the stem plus its underscore.
    """
    tail = str(label or '').strip().rsplit('.', 1)[-1]
    return bool(tail) and any(tail == stem or tail.startswith(stem + '_')
                              for stem in TOOL_USAGE_MACHINERY_STEMS)


def tool_usage_event_project(event: dict) -> str:
    """The project an event speaks of: the working directory when it has one, else its label.

    Search: event project attribution, which project a journal record belongs to, bench label no
    project, cwd outranks stale project label

    One rule for every reader of the journal (the weak clusters, the decisions report, the Retro
    buckets): the cwd is where the work really happened, so it outranks the label a caller may
    have inherited from another project. A bench/probe record labels itself with the writer
    module and has no project cwd; with neither a cwd nor a usable label the record belongs to NO
    project. A machinery label counted as a project doubles the row's project count, and a single
    repo's need reads as a cross-project one — `tool_usage_decisions` then suggests a universal
    place for a project tool (`credential_select`, the live case).
    """
    cwd = str(event.get('cwd') or '').strip()
    if cwd:
        from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
        owner = tool_usage_bash_owner(Path(cwd))
        if owner:
            return owner
    label = str(event.get('project') or '').strip()
    if label and not tool_usage_machinery_label(label):
        return label
    return ''


def tool_usage_is_crash(rc, crash_codes=()) -> bool:
    """Whether a run's return code is a crash (a defect) rather than a working refusal.

    Search: is a return code a crash not a refusal, defect versus working refusal, classify the exit as crash

    A crash is the sure traceback code `TOOL_USAGE_CRASH_RC` (70, `tool_run`'s unhandled
    exception), a signal the shared classifier calls a crash (SIGKILL, SIGSEGV, SIGABRT and
    other signals except the outside stops), or a code the tool itself declares a crash
    (`Crash codes: …` in its docstring). A run stopped from outside — SIGTERM, SIGINT, SIGHUP
    or `timeout`'s 124 — is not a crash. Every other non-zero code is a refusal — the tool
    answered "no" (not found / bad args / a check); 0 is success. `crash_codes` is the tool's
    declared extra crash codes. This is the one deciding place; it delegates to
    `tool_crash_cause`, so the journal readers, the report and the pages cannot disagree.
    """
    from clacoto.tool_.tool_crash import tool_crash_cause  # noqa: PLC0415 — leaf import, no circle
    try:
        return bool(tool_crash_cause(rc, None, crash_codes).get('crash'))
    except Exception:  # noqa: BLE001 — a junk rc is not a crash, like the buckets' `or 0`
        return False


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
            from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_module_alias
            return clacoto_alias_path_module_alias(hit['module'])   # former names — to the current keys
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
    from clacoto.tool_.tool_find_score import tool_find_score_is_self
    finder = (tool_usage_sections_get('probe') or {}).get('find')
    base = root or TOOL_CATALOG_ROOT
    inventory = [{'module': f'{tool_catalog_module_name(r["where"])}:{r["name"]}', 'summary': r.get('summary', '')}
                 for r in tool_catalog(base)
                 if r.get('kind') == 'func' and r.get('summary') and not r['name'].startswith(('_', 'test_'))
                 and not r['where'].endswith('_test.py')
                 # `main` is the CLI entry, not a tool; the search excludes itself from the output on purpose
                 and r['name'] != 'main' and not tool_find_score_is_self(r['where'])]
    if finder is None:
        return {}
    return tool_usage_probe(inventory, lambda q, n: finder(q, limit=n, root=base, roots=[]),
                            limit, key=tool_usage_func_key)


def tool_usage_log(kind: str, project: str, path: str = '', **fields) -> bool:
    """
    Append an event to the journal; never throws.

    The event is also dual-written to the unified event journal (`clacoto_journal_append`,
    kind `tool.<kind>`) — failure-soft, and the legacy record here stays byte-identical
    (the frozen plugin surface, `docs/reference/api_names.md`).

    Args:
        kind: `find` (search: `query`, `hits`, `n`, `best` — best coverage of the query words,
            `weak` — not a confident answer, `verdict` — the one confidence verdict and
            `top_weight` — the top hit's weight), `run` (run: `name`, `rc`, `sec`; a failed
            run, `rc` != 0, also carries `args` — the command arguments as one masked line,
            at most 300 chars; a crash, `rc` 70, also carries `error` — `{'type', 'text',
            'where'}`, masked and cut) or `recipe`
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
        target = tool_usage_journal_path(path)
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
    from clacoto.tool_.tool_find_roots import tool_find_roots_scope
    ranks, was = {}, os.environ.get('TOOL_USAGE_OFF')
    os.environ['TOOL_USAGE_OFF'] = '1'  # probe queries are not people's searches: they do not go to the journal
    # one command: the whole probe shares the roots and the catalog the first search resolved
    with tool_find_roots_scope():
        try:
            for tool in inventory:
                summary = str(tool.get('summary') or '').strip()
                rank = 0
                if summary:
                    keys = _tool_usage_unique((key or tool_usage_key)(hit)
                                              for hit in search(summary, limit))[:limit]
                    rank = keys.index(tool['module']) + 1 if tool['module'] in keys else 0
                ranks[tool['module']] = rank
        finally:
            if was is None:
                os.environ.pop('TOOL_USAGE_OFF', None)
            else:
                os.environ['TOOL_USAGE_OFF'] = was
    return ranks


def tool_usage_stats(events: list, inventory: list | None = None, probe: dict | None = None,
                     window_min: int = TOOL_USAGE_WINDOW_MIN,
                     choice_outcomes: dict | None = None) -> dict:
    """
    Summarize the journal: run frequencies, search outcomes, a diagnosis for each untouched tool.

    Search: summarize the journal run frequencies and outcomes, diagnosis for untouched tools, usage statistics summary

    Args:
        events: `tool_usage_load` events.
        inventory: `[{'module', 'summary'}]` — all project tools; without it there are no "untouched".
        probe: `tool_usage_probe` result; without it `unfindable` is not determined.
        choice_outcomes: effective `find.choice` rows (`tool_find_choices_journal_outcomes`);
            a `used_after_pick` row lets the matching search count as followed even when the
            run landed after the usage window's 10 minutes, because the choice link window is
            the bounded one that actually linked it.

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
    links = []
    rows = (choice_outcomes.values() if isinstance(choice_outcomes, dict)
            else (choice_outcomes or []))
    for row in rows:
        if isinstance(row, dict) and str(row.get('outcome') or '') == 'used_after_pick':
            links.append(row)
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
                followed = any(t >= event['t'] and t - event['t'] <= window_min * 60
                               and name in hit_keys for t, name in runs_at)
                if not followed and links:
                    followed = _tool_usage_choice_followed(event, hit_keys, links, short_map,
                                                           window_min)
                if followed:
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
    weak = tool_usage_sections_get('weak')
    if stats.get('weak_events') and weak:
        clusters = weak['clusters'](stats['weak_events'], stats.get('runs_at') or (),
                                    jaccard=jaccard)
        lines += ['', weak['table'](clusters, top=None if weak_all else top,
                                    all_projects=all_projects)]
    elif stats.get('weak'):
        lines += ['', 'Weak queries — no tool or the description uses the wrong words:'] + [
            f'  "{q}"' for q in list(dict.fromkeys(stats['weak']))[-10:]]
    if stats['misses']:
        lines += ['', 'Queries without an outcome (latest):'] + [
            f'  "{q}"' for q in list(dict.fromkeys(stats['misses']))[-10:]]
    return '\n'.join(lines)


def _tool_usage_choice_followed(event: dict, hit_keys: set, links: list, short_map: dict,
                                window_min: int = TOOL_USAGE_WINDOW_MIN) -> bool:
    """Whether a search's effective `used_after_pick` row links a hit outside the usage window."""
    query = str(event.get('query') or '').strip().lower()
    if not query:
        return False
    session = str(event.get('session') or '')
    try:
        from clacoto.tool_.tool_find_choices import tool_find_choices_link_limits
        link_minutes = float(tool_find_choices_link_limits()[0])
    except Exception:                                      # noqa: BLE001 — keep the base window
        link_minutes = float(window_min)
    limit = max(float(window_min), link_minutes) * 60
    for row in links:
        if str(row.get('query') or '').strip().lower() != query:
            continue
        row_session = str(row.get('session') or '')
        if session and row_session and session != row_session:
            continue
        try:
            t = float(row.get('t') or 0)
            found_t = float(event.get('t') or 0)
        except (TypeError, ValueError):
            continue
        if t < found_t or (limit >= 0 and t - found_t > limit):
            continue
        names = (row.get('run_name'), row.get('tool'), row.get('name'))
        keys = {tool_usage_name_key(str(name or ''), short_map) for name in names}
        if keys & hit_keys:
            return True
    return False


def _tool_usage_unique(keys) -> list:
    """Keys without repeats and empties, in first-occurrence order: a module can have several function hits."""
    return list(dict.fromkeys(key for key in keys if key))


def _usage_journal_note(kind: str, project: str, fields: dict, session: str) -> None:
    """The unified-journal half of the dual-write: a `tool.<kind>` event beside the legacy record.

    The legacy line stays byte-identical (the frozen plugin surface, `docs/reference/api_names.md`); this note is failure-soft — the unified journal must not change the legacy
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
    ap.add_argument('--shown', action='store_true',
                    help='with --decisions: exactly the waiting rows of the stats page')
    ap.add_argument('--decide', nargs=2, metavar=('ID', 'ACTION'), default=None,
                    help='settle a decision: accept | reject | later | done')
    ap.add_argument('--apply', metavar='ID', default='',
                    help='apply a memory improve_description proposal: edit the Search line, run the probe check')
    ap.add_argument('--note', default='', help='a note kept with --decide')
    ap.add_argument('--with-synthetic', action='store_true',
                    help='include synthetic records (bench probes, DSH card searches) in the stats and decisions')
    ap.add_argument('--pending', action='store_true',
                    help='a cheap one-line summary of new decisions (for a hook)')
    ap.add_argument('--weights', default='', help='weight-formula knobs as JSON (half_life, project_bonus, minutes_weight)')
    ap.add_argument('--probe-catalog', action='store_true',
                    help='findability probe of all shared-layer functions (minutes)')
    ap.add_argument('--signals-check', action='store_true',
                    help='probe the contributed-signals feed: sources, counts, import failures per mode')
    a = ap.parse_args(argv)
    if a.probe_catalog:
        ranks = tool_usage_catalog_probe()
        lost = sorted(name for name, rank in ranks.items() if rank == 0)
        spread = Counter(ranks.values())
        print(f'functions: {len(ranks)}; first: {spread[1]}; in top {TOOL_USAGE_PROBE_LIMIT}: '
              f'{len(ranks) - len(lost)}; not findable by their own description: {len(lost)}')
        print('\n'.join(f'  {name}' for name in lost))
        return 1 if lost else 0
    # The decisions report and the memory proposal are tiles' sections (`tool_usage_sections`),
    # not imports of this hub: the hub reads the table, the tiles filled it when they loaded.
    dec = tool_usage_sections_get('decisions')
    mem = tool_usage_sections_get('memory')
    weak_tile = tool_usage_sections_get('weak')
    (tool_usage_decisions, tool_usage_decisions_decide, tool_usage_decisions_format,
     tool_usage_decisions_pending, tool_usage_decisions_top, tool_usage_decisions_signals,
     tool_usage_decisions_state_load) = (dec['report'], dec['decide'], dec['format'], dec['pending'],
                                         dec['top'], dec['signals'], dec['state_load'])
    if a.decisions and a.shown:
        from clacoto.tool_.tool_stats import tool_stats_model_stored
        from clacoto.tool_.tool_stats_retro import tool_stats_retro_decisions_shown
        report = tool_stats_retro_decisions_shown(tool_stats_model_stored())
        if not report:
            print('no stats page yet: run `cct stats` first', file=sys.stderr)
            return 2
        print(json.dumps(report, ensure_ascii=False, indent=1) if a.json else dec['format'](report))
        return 0
    if a.signals_check:
        print(dec['signals_check_text']())
        return 0
    cross = bool(a.all_projects or a.roots)
    scope = 'all-projects' if cross else 'project'
    events = tool_usage_load(a.file, a.days, '' if cross else a.project)
    if a.roots:
        under_roots = weak_tile['under_roots']
        events = [e for e in events if under_roots(e, a.roots)]
    if not a.with_synthetic:
        events = [e for e in events if tool_usage_event_live(e)]
    weights = json.loads(a.weights) if a.weights else None
    signals = tool_usage_decisions_signals()
    state = tool_usage_decisions_state_load()
    # The report always judges against the real tool catalog (not `[]`): the topic check is alive
    # and an accepted create closes when its name appears among the tools the search indexes.
    from clacoto.tool_.tool_find_roots import tool_find_roots_git_toplevel
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
    report_root = str(a.roots[0] if a.roots
                      else tool_find_roots_git_toplevel(Path.cwd()) or Path.cwd())
    inventory = dec['inventory'](report_root)
    # A project report weighs its own evidence: contributed signals are machine-wide, and a
    # foreign project's card gap is not a create decision here (`--all-projects` keeps them all).
    projects = None if cross else {a.project or tool_usage_bash_owner(Path(report_root))}
    common = dict(days=a.days, scope=scope, jaccard=a.jaccard,
                  weights=weights, with_synthetic=a.with_synthetic, projects=projects)
    if a.apply:
        report = tool_usage_decisions(events, inventory, signals, state, light=False, **common)
        decision = next((d for d in report['decisions'] if d['id'] == a.apply), None)
        if decision is None:
            print(f'no active decision {a.apply}', file=sys.stderr)
            return 2
        result = mem['apply'](decision)
        print(result['text'] or result['error'])
        return 0 if result['ok'] else 1
    if a.decide:
        # The person answers what the stats page shows: its row wins over the report of this project.
        from clacoto.tool_.tool_stats import tool_stats_model_decision_decide
        shown = None if a.file else tool_stats_model_decision_decide(a.decide[0], a.decide[1], a.note)
        result = shown
        if result is None:
            report = tool_usage_decisions(events, inventory, signals, state, light=False, **common)
            result = tool_usage_decisions_decide(a.decide[0], a.decide[1], a.note, report=report)
        if not result['ok']:
            print(result.get('error', 'cannot decide'), file=sys.stderr)
            return 2
        print(f"{result['action']} {result['id']}")
        if result['task']:
            print('\n' + result['task'])
        return 0
    if a.pending:
        target = tool_usage_journal_path(a.file)
        mtime = target.stat().st_mtime if target.is_file() else 0
        info = dec['pending_info'](events, inventory, signals, state, a.days, scope, a.jaccard,
                                   journal_mtime=mtime, with_synthetic=a.with_synthetic,
                                   root=report_root, projects=projects)
        if a.json:
            print(json.dumps(info, ensure_ascii=False, indent=1))
        else:
            print(info['line'])
        return 0
    if a.json:
        report = tool_usage_decisions(events, inventory, signals, state, light=False, **common)
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    if a.decisions:
        report = tool_usage_decisions(events, inventory, signals, state, light=False, **common)
        print(tool_usage_decisions_format(report))
        # A ready domain is a graduation candidate (docs/rule/ecosystem.md). The note is shown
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
    choice_outcomes = {}
    if not a.file:
        try:
            from clacoto.clacoto.clacoto_journal import clacoto_journal_load
            from clacoto.tool_.tool_find_choices import tool_find_choices_journal_outcomes
            choice_outcomes = tool_find_choices_journal_outcomes(clacoto_journal_load(days=a.days))
        except Exception:                                  # noqa: BLE001 — usage stands without links
            choice_outcomes = {}
    text = tool_usage_format(tool_usage_stats(events, choice_outcomes=choice_outcomes), a.top,
                             weak_all=a.weak, all_projects=cross, jaccard=a.jaccard)
    report = tool_usage_decisions(events, inventory, signals, state, light=True, **common)
    print(text + '\n\n' + tool_usage_decisions_top(report))
    return 0
if __name__ == '__main__':
    sys.exit(_main())
