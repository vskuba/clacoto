"""One event journal for the layer: append-only facts about work, one stream, bounded disk.

Search: append an event to the unified journal, read journal events by kind and session,
rotate journal segments, the event envelope, journal kinds and their text fields.
Documentation: clacoto_journal

The layer kept three append-only JSONL streams (usage, search-show, search-miss) with one
discipline but accidental differences, and nothing ever rotated. This module is the substrate
of the unified event journal (`docs` recon: one stream, cross-kind correlation by session and
time, real retention). The legacy streams keep their own files during the transition: their
writers dual-write here (`tool.<kind>`, `find.show`, `find.miss`) and the legacy records stay
byte-identical. The four readers (`tool_usage_load`, `tool_usage_session_counts`,
`tool_find_journal_load`, `tool_missing_load`) are cut over to this stream: they project the
envelopes back into the legacy record shapes (`clacoto_journal_legacy`) and merge the legacy
file as the compat fallback (`clacoto_journal_merge`) — the legacy copy wins a dedupe tie
while dual-write runs, so the frozen format stays authoritative; journal-only events (a
failed legacy write, or the later dual-write retirement) flow through. `CLACOTO_JOURNAL_READ=0`
turns the journal half off and the readers answer from the legacy files alone.

    ~/.cache/clacoto/journal/            0700
      events.jsonl                       the live segment, 0600, O_APPEND
      events-20261216-214500.jsonl       rotated segments, oldest-first by name
      events.lock                      the flock sidecar rotation holds

One call, one fact — the envelope is the only validated part, the payload is kind-specific
and opaque to the transport:

    clacoto_journal_append('tool.run', {'name': 'web_.web_shot', 'rc': 0, 'sec': 1.2},
                           project='clacoto')      # session/cwd/synthetic filled by the API

    {"v": 1, "t": 1765900000.123, "kind": "tool.run", "session": "…", "project": "clacoto",
     "cwd": "/home/dev/projects/app", "payload": {"name": "web_.web_shot", "rc": 0, "sec": 1.2}}

A windowed read does not parse the whole stream: a segment last written before the window is
skipped whole, a few byte-positioned probes (`clacoto_journal_window_text`) start the rest of
the files near the window's edge, and a line whose head already shows a foreign kind or an
older stamp passes by unparsed — `clacoto_journal_line_is_out` keeps the verdict conservative,
so the answer equals the full parse line for line.

Discipline copied from the proven writers (`tool_usage_log`, `tool_find_journal_add`):
a write never throws — the journal must not break the tool; `TOOL_USAGE_OFF=1` is the one
kill switch; under pytest without an explicit path or `CLACOTO_JOURNAL_FILE` nothing is
written or read; files are 0600, the directory 0700; one `json.dumps(ensure_ascii=False)`
line per event, `O_WRONLY|O_APPEND|O_CREAT`. The session id comes from the command
environment exactly as `clacoto_journal_session_id` (the caller's `session` outranks it), and the
synthetic/probe marking uses the envelope rules below so decisions keep filtering correctly.

Privacy is enforced here, in the one API, not per writer: every payload string passes
`logging_.logging_secret.logging_secret_clean` (secret JSON pairs, URL passwords, auth
headers → `•••`) and a length cap; `prompt`/`answer`/`transcript`/run-argument fields are
refused by policy (the envelope lists them under `refused`); a line over the size cap is
replaced by a truncation marker. The journal stores facts about work, not the work's text.

Rotation: when the live segment exceeds `CLACOTO_JOURNAL_MAX_BYTES` (default 8 MiB — above
the session reader's 4 MiB tail), the next appender renames it under the flock and starts a
fresh one; the same lock keeps the newest `CLACOTO_JOURNAL_KEEP` rotated segments (default 40,
sized from the measured ~3.3 MiB/day so the count cap does not silently cut the age cap's
horizon short: 90 d ≈ 297 MiB ≈ 37 segments — the stats page reads a 90-day window and its
find.show trail must outlive it, recon 19.12 fix 7) and drops segments older than
`CLACOTO_JOURNAL_DAYS` (default 90). Append itself needs no lock — a single bounded O_APPEND
write. Readers glob the segments oldest→newest and tolerate a segment disappearing mid-read.

The dependency direction (`code_deps`, `docs/rule/ecosystem.md`): this is core — it builds on the
universal libraries (`logging_`, `config_`) only; it owns the session/synthetic envelope rules
(`tool_` re-exports them and reads down into the journal, never the reverse); a
universal package never imports it. Extensions own their kind namespaces and register them
through the discovery mechanisms (a later step); unknown kinds are appendable — registration
adds policy and docs, never blocks writes. `CLACOTO_JOURNAL_VERSION` is the envelope handshake.

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_journal --kinds    # the base-owned kinds
    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_journal --rotate   # rotate + gc now
"""
import json
import os
import re
import time
from pathlib import Path

# The console/marker env names live in the env registry (`config_.config_env`) — the single
# source. The session/synthetic envelope rules below read them; core → universal is legal.
from clacoto_tools.config_.config_env import (TOOL_USAGE_DSH_SHELL_ENV, TOOL_USAGE_PROBE_ENV,
                                        TOOL_USAGE_SESSION_ENV, TOOL_USAGE_SYNTHETIC_ENV)

# The envelope schema version — the handshake a contributor checks before feeding
# (the `TOOL_USAGE_SIGNALS_VERSION` pattern).
CLACOTO_JOURNAL_VERSION = 1
# The documented default layout. Resolution re-reads the home at call time (`_target`), so a
# temporary home (the test isolation plugin) redirects the journal without a re-import.
CLACOTO_JOURNAL_DIR = Path.home() / '.cache' / 'clacoto' / 'journal'
CLACOTO_JOURNAL_FILE = CLACOTO_JOURNAL_DIR / 'events.jsonl'
# Rotation defaults: 8 MiB live segment (above the session reader's 4 MiB tail, so live
# sessions never lose their records), a 90-day age cap, and a count cap that does not cut that
# horizon short: the machine measures ~3.3 MiB/day, so 90 d ≈ 297 MiB ≈ 37 rotated segments —
# 40 kept (≈320 MiB) with the age cap as the real trimmer (recon 19.12 fix 7: at the old 8,
# ≈64 MiB ≈ 20 days, the unified journal rotated its find.show trail away inside the stats
# page's own window; a compact per-day rollup was weighed and rejected — the journal pass needs
# per-record events for the hook funnel and the verdict rates, and the flags now ride the never-
# rotating merged show stream, so the raw horizon is the whole price of an honest 90-day page).
CLACOTO_JOURNAL_MAX_BYTES = 8 * 1024 * 1024
CLACOTO_JOURNAL_KEEP = 40
CLACOTO_JOURNAL_DAYS = 90
# One event line is bounded: a bigger payload keeps its short fields beside a truncation marker, so
# an O_APPEND write stays atomic-ish and one event cannot bloat the file.
CLACOTO_JOURNAL_LINE_BYTES = 16 * 1024
CLACOTO_JOURNAL_SHORT_CHARS = 120
CLACOTO_JOURNAL_SHORT_FIELDS = 20
# The prose cap for payload strings — the `TOOL_MISSING_CONTEXT_CHARS` precedent.
CLACOTO_JOURNAL_TEXT_CHARS = 400
CLACOTO_JOURNAL_ELLIPSIS = '…'
# The tail reader's default budget — the session counts reader's 4 MiB tail semantics.
CLACOTO_JOURNAL_TAIL_BYTES = 4 * 1024 * 1024
# Envelope identifier caps: junk does not bloat the journal (the session cap comes from
# `tool_usage` at call time — one source).
CLACOTO_JOURNAL_KIND_CHARS = 128
CLACOTO_JOURNAL_PROJECT_CHARS = 128
CLACOTO_JOURNAL_CWD_CHARS = 1024
# The reader's probe margin: the writer puts `t` and `kind` at the line's head (`v`, `t`,
# `kind` in this order, `t` a short float), so for written lines the head answers both cheap
# filters; a field past the margin — a hand-written line — stays opaque and is parsed.
CLACOTO_JOURNAL_PROBE_BYTES = 128
# The line head's whole-second stamp — the prefilter's cheap `t`, parsed only as a number.
CLACOTO_JOURNAL_STAMP_RE = re.compile(r'"t":\s*(\d+)')
# How far left of the binary-searched window edge the read starts: events inside the margin
# are re-checked by the line filter anyway, so a clock nudge out-orders nothing that is lost.
CLACOTO_JOURNAL_WINDOW_MARGIN_BYTES = 256 * 1024
# Payload fields refused by policy: the work's text never enters the journal — prompts,
# answers, transcripts and run arguments (the existing `tool_usage` rule, now in one place).
CLACOTO_JOURNAL_REFUSED_FIELDS = ('prompt', 'answer', 'transcript', 'args', 'arguments')
# The env names — declared in `config_.config_env`, the one registry.
CLACOTO_JOURNAL_DIR_ENV = 'CLACOTO_JOURNAL_DIR'
CLACOTO_JOURNAL_FILE_ENV = 'CLACOTO_JOURNAL_FILE'
CLACOTO_JOURNAL_KEEP_ENV = 'CLACOTO_JOURNAL_KEEP'
CLACOTO_JOURNAL_MAX_BYTES_ENV = 'CLACOTO_JOURNAL_MAX_BYTES'
CLACOTO_JOURNAL_DAYS_ENV = 'CLACOTO_JOURNAL_DAYS'
# The one kill switch — the same as the legacy streams.
CLACOTO_JOURNAL_OFF_ENV = 'TOOL_USAGE_OFF'
# The reader valve: '0' makes the four cut-over readers answer from the legacy files alone
# (the rollback of the reader cutover; the writers keep dual-writing regardless).
CLACOTO_JOURNAL_READ_ENV = 'CLACOTO_JOURNAL_READ'
# '1' makes a record mismatch an error: the append still writes (marked), then raises.
CLACOTO_JOURNAL_STRICT_ENV = 'CLACOTO_JOURNAL_STRICT'
# The base-owned kinds and their policy: `text_fields` are prose-bearing fields (redaction
# and report-quoting rules), `human_fields` are people's words — a report must not quote them
# outside the project (`docs/reference/project_usage_contract.md` §1 and `docs/guide/project_usage.md` §4). `*` walks a list of dicts.
# Extension namespaces (`dsh.*`, `session.*`, …) register through the discovery mechanisms
# (a later step); the base never names them here.
CLACOTO_JOURNAL_KINDS = {
    'tool.run': {'text_fields': ('name',), 'human_fields': ()},
    'tool.find': {'text_fields': ('query',), 'human_fields': ('query',)},
    'tool.find_docs': {'text_fields': ('query',), 'human_fields': ('query',)},
    'tool.recipe': {'text_fields': ('recipe', 'root'), 'human_fields': ()},
    'find.show': {'text_fields': ('query', 'steps.*.text', 'saved_recipe.title',
                                  'choices.*.label', 'choices.*.summary', 'choices.*.run',
                                  'steps.*.choices.*.label', 'steps.*.choices.*.summary',
                                  'steps.*.choices.*.run'),
                  'human_fields': ('query', 'steps.*.text')},
    'find.miss': {'text_fields': ('query', 'step', 'context'),
                  'human_fields': ('query', 'step', 'context')},
    'find.choice': {'text_fields': ('query', 'tool', 'name', 'run', 'run_name', 'via',
                                   'note', 'overrides'),
                    'human_fields': ('query',)},
    # The observability kinds: the dispatcher's own timings, the hook verdicts, the
    # integration steps. None carries people's words — the payloads are machine facts
    # (the hook's reason never rides along; the check's note is its own text).
    'hook.timing': {'text_fields': ('skipped',), 'human_fields': ()},
    'hook.decision': {'text_fields': ('key', 'valve_used'), 'human_fields': ()},
    # One creation-hook evaluation at a Stop: the verdict counts, the thresholds, the mode and the
    # suppression reason (`tool_loop_creation`). Machine facts — the candidate name is a snake_case
    # tool suggestion, the detail an exception line; no prompt text ever rides along.
    'loop.verdict': {'text_fields': ('name', 'detail'), 'human_fields': ()},
    # One human answer to a loop nudge: the decision id, the answer and the machine facts only.
    'loop.answer': {'text_fields': ('id', 'choice', 'action', 'kind', 'key', 'name'),
                    'human_fields': ()},
    'deploy.integrate': {'text_fields': ('repo', 'step', 'log', 'summary', 'run',
                                                  'reason', 'error', 'branch', 'branches'),
                       'human_fields': ()},
    # One finished release action: release (bump), switch (ship) or rollback (ship), per package.
    'deploy.release': {'text_fields': ('repo', 'action', 'package', 'version_from',
                                       'version_to', 'result'),
                       'human_fields': ()},
    # The disk ran out of space or a filesystem errored, or the temp volume dropped below its
    # warning line before a heavy step.
    'machine.disk': {'text_fields': ('repo', 'free_gb', 'need_gb', 'device', 'what'),
                     'human_fields': ()},
    # One kernel OOM kill report: the task name, pid, the limit (group or machine) and the unit
    # from oom_memcg. No command line, no people's words.
    'machine.oom': {'text_fields': ('name', 'unit'), 'human_fields': ()},
    # An installed user service failed or scheduled a restart, matched by the systemd message id.
    'machine.service': {'text_fields': ('unit', 'state'), 'human_fields': ()},
    # The search memory lifecycle (docs/guide/search_memory.md): a draft captured, a record trusted,
    # a trusted record demoted on drift. The query is people's words; the outcome phrase and the
    # intent id are machine facts.
    'memory.draft': {'text_fields': ('query', 'outcome'), 'human_fields': ('query',)},
    'memory.trusted': {'text_fields': ('query', 'outcome'), 'human_fields': ('query',)},
    'memory.demoted': {'text_fields': ('query', 'outcome'), 'human_fields': ('query',)},
    'memory.skipped': {'text_fields': ('query',), 'human_fields': ('query',)},
    # One pytest session's outcome: the suite's machine facts (counts, seconds, the slowest
    # and the failing test ids). No test output, no people's words — the ids are repo-relative node ids.
    'tests.run': {'text_fields': ('repo', 'suite', 'trigger', 'slowest.*.id', 'failing.*.id',
                                  'heavy.*.id', 'heavy_below.*.id'),
                  'human_fields': ()},
    # One run that wrote into the real home (the live-HOME guard): the count, the first
    # `~`-relative paths, the caller and the repository. Paths are machine facts, no people's words.
    'tests.home_write': {'text_fields': ('repo', 'caller', 'paths'), 'human_fields': ()},
    # The same session's memory watch: per-worker peaks, the summed total, the run's cgroup cap,
    # the top RSS-growth ids. Machine facts only — ids and numbers, no test output.
    'tests.memory': {'text_fields': ('repo', 'suite', 'run', 'top.*.id'), 'human_fields': ()},
    # One day's module-coverage snapshot of a repo (the Tests page trend): how many tool modules
    # have a co-located *_test.py, over all tool modules. Counts and the repo name only.
    'tests.coverage': {'text_fields': ('repo',), 'human_fields': ()},
    # One deploy precheck run's lint debt: per-rule `--full` counts of one repo (the ratchet's
    # trail, `docs/tool/code_lint.md`). Machine facts only — rule ids and integer counts.
    'lint.debt': {'text_fields': ('repo',), 'human_fields': ()},
    # One run of `lekalo14 check` (`deploy_lekalo14`): the repository, the stage, the counts and the
    # faults per rule. Machine facts only — rule names and numbers.
    'lekalo14.check': {'text_fields': ('repo', 'stage'), 'human_fields': ()},
    # One page kept as it is after its tool changed (`docs_lint --sync --unchanged "<why>"`):
    # the page, the reason given and the tools behind it.
    'docs.unchanged': {'text_fields': ('page', 'reason'), 'human_fields': ()},
    # One stored change of a settings knob (the settings store, `config_/config_setting.py`):
    # the key, the effective old/new values, who asked (cli/dashboard), the source the change
    # leaves behind. Machine facts — keys, typed values, the env spelling; no people's words.
    'setting.set': {'text_fields': ('repo', 'key', 'who', 'source', 'source_after', 'env_raw'),
                    'human_fields': ()},
    # The legacy spelling of the slots-cap change (`tests_budget` journaled the key under its
    # own kind before the store): the slots doorway still writes it for one release — released
    # dashboard plugin copies assert the kind in their dependent suite; the settings facade
    # writes `setting.set`.
    'tests.slots.set': {'text_fields': ('repo', 'who', 'source', 'env_raw'), 'human_fields': ()},
    # One note event declared by an add-on, service or script (the API route and `event_note`):
    # the area, level, title, optional detail, project, time and who says it. The detail may run
    # to 2000 chars, so this kind asks for a larger prose cap; every string still goes through
    # the same secret scrub. The title and detail are people's words.
    'event.note': {'text_fields': ('area', 'level', 'title', 'detail', 'project', 'source',
                                  'id', 'subject'),
                   'human_fields': ('title', 'detail'), 'text_chars': 2000},
}

def clacoto_journal_register(record) -> bool:
    """Register one `EventRecord` (an add-on's kind) with the write-time check.

    Search: register journal event record, add-on event kind, clacoto_journal_register.

    The core and universal packages' records are loaded once at import (static imports,
    no entry-point discovery on the hot path); an add-on imports its `event_/event.py`
    and registers its `EVENTS` once — a kind never registered still writes, marked
    `undeclared`. Returns True when the record was stored (a second registration of the
    same kind replaces the first).
    """
    try:
        from clacoto_tools.event_.event import EventRecord
        if not isinstance(record, EventRecord):
            return False
        _EVENT_RECORDS[record.kind] = record
        return True
    except Exception:                    # noqa: BLE001 — registration must not break an import
        return False


def clacoto_journal_record(kind: str):
    """The declared `EventRecord` for one kind, or None when the kind is undeclared.

    Search: journal event record for kind, declared event record lookup.
    """
    return _EVENT_RECORDS.get(str(kind or ''))


def clacoto_journal_check(kind: str, payload: dict) -> tuple:
    """Check one payload against its record; returns `(status, issues)`.

    Search: check journal payload against record, event record mismatch, validate journal event.

    Status is `ok` for a declared kind whose payload satisfies the record, `mismatch`
    when a required field is missing, a value has the wrong type or sits outside its
    allowed set, and `undeclared` when no record declares the kind. Fields the record
    does not list are not issues — the record may grow a field before the writer does.
    """
    record = _EVENT_RECORDS.get(str(kind or ''))
    if record is None:
        return 'undeclared', [f'no EventRecord declares {kind!r}']
    if not isinstance(payload, dict):
        return 'mismatch', ['payload must be a dict']
    issues = []
    for field in record.fields:
        if field.name not in payload:
            if field.required:
                issues.append(f'missing required field {field.name!r}')
            continue
        value = payload[field.name]
        if not _event_field_type_ok(field, value):
            issues.append(f'field {field.name!r} must be {field.type}, found {type(value).__name__}')
        elif field.allowed and value not in field.allowed:
            issues.append(f'field {field.name!r} must be one of {list(field.allowed)}, '
                          f'found {value!r}')
    return ('mismatch' if issues else 'ok'), issues


def clacoto_journal_events(kind: str, *, path: str = '', days: int = 0, since: float = 0.0,
                           until: float = 0.0, session: str = '', project: str = ''):
    """Yield the envelope dicts of one kind for a period, oldest first.

    Search: read journal events of one kind, journal events by period, kind journal reader.

    The one public reader for one kind: a period is `days` (from now) and/or absolute
    `since`/`until` epoch bounds; `path`, `session` and `project` filter as in
    `clacoto_journal_load`. Old rows are tolerated as written — a row predating a field
    is yielded without an error, and a row with no `check` mark (written before the
    record check) yields as-is. Needs no hook and no running service: it reads files.
    """
    for event in clacoto_journal_load(path, days=int(days or 0), kind=str(kind or ''),
                                      session=session, project=project, since=since):
        stamp = event.get('t', 0)
        if since and stamp < since:
            continue
        if until and stamp > until:
            continue
        yield event


# The session / synthetic envelope rules.
# These decide the envelope's `session` and `synthetic`/`origin` fields, so the journal owns
# them (the record's semantics live with the record). `tool_` re-exports them under the frozen
# `tool_usage_*` names for its readers (`tool_usage_event_live`, the decisions/weak/stats
# filters) — the dependency points down (tool_ → journal), never up. Moved here from
# `tool_.tool_usage` to cut the journal's one upward reference (the core SCC); behavior is
# unchanged. The `TOOL_USAGE_*` constants keep their frozen names (re-exported by `tool_`).
# The session number length cap: a uuid with a prefix; junk does not bloat the journal.
TOOL_USAGE_SESSION_MAX = 64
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


def clacoto_journal_session_id() -> str:
    """Session number from the command environment; empty — the run is not from an agent console (manual terminal).

    Search: session number from the command environment, is this run from an agent console, the usage session id
    """
    for name in TOOL_USAGE_SESSION_ENV:
        value = str(os.environ.get(name) or '').strip()
        if value:
            return value[:TOOL_USAGE_SESSION_MAX]
    return ''


def clacoto_journal_synthetic_origin(session: str = '', cwd: str = '') -> str:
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


def clacoto_journal_append(kind: str, payload: dict, *, session: str = '', project: str = '',
                           cwd: str = '', ts: float | None = None, path: str = '',
                           live: bool = False) -> bool:
    """Append one event to the unified journal; never throws, unless strict checking is on.

    Search: append a journal event, log a fact to the event journal, write the unified journal.

    The envelope (`v`, float `t`, `kind`, `session`, `project`, `cwd`, `payload`) is filled
    by the API: the session from the caller or the command environment, the synthetic/probe
    marking by the `tool_usage` rules (`synthetic: true` + `origin` when decidable). Every
    payload string is secret-scrubbed and capped; refused fields (prompt/answer/transcript/
    run arguments) are dropped and listed under the envelope's `refused`; an over-cap line
    becomes a truncation marker. When the live segment grows past the rotation threshold,
    the append rotates it under the flock (failure-soft — the event is already written).

    Args:
        kind: the namespaced event kind (`tool.run`, `find.show`, …); unknown kinds land too.
        payload: the kind-specific fact, a dict; opaque to the transport.
        session: the session id; empty — the command environment (`clacoto_journal_session_id`).
        project: the project label the stats filter by.
        cwd: the working folder the record happened in; empty — the process cwd.
        ts: the event time (float epoch); empty — now.
        path: the live segment file; empty — `CLACOTO_JOURNAL_FILE`/`CLACOTO_JOURNAL_DIR`
            from the environment or the default layout.
        live: the event is a machine fact (not a person's or a card's work): the session and
            cwd are taken as given (empty stays empty) and the synthetic rules are not
            applied — a stats refresh run from a DSH card or a worktree still writes live.

    Returns:
        bool: True — written; False — turned off (`TOOL_USAGE_OFF`, or pytest without an
        explicit path), a bad kind/payload, or a write failure.
    """
    if os.environ.get(CLACOTO_JOURNAL_OFF_ENV) == '1':
        return False
    target = _target(path)
    if target is None:
        return False                     # under pytest without a path the home journal is not written
    try:
        # the session/synthetic envelope rules live in this module (above) — the journal owns its
        # record's semantics; no upward import of `tool_` (the core SCC cut).
        kind = str(kind or '').strip()[:CLACOTO_JOURNAL_KIND_CHARS]
        if not kind or not isinstance(payload, dict):
            return False
        if live:
            session = str(session or '')[:TOOL_USAGE_SESSION_MAX]
            cwd = str(cwd or '')
            origin = ''
        else:
            session = str(session or clacoto_journal_session_id())[:TOOL_USAGE_SESSION_MAX]
            if not cwd:
                try:
                    cwd = os.getcwd()
                except OSError:
                    cwd = ''
            cwd = str(cwd)
            origin = (_clacoto_journal_synthetic_origin_env()
                      or clacoto_journal_synthetic_origin(session, cwd))
        clean, refused = _payload_clean(payload, kind)
        status, issues = clacoto_journal_check(kind, clean)
        event = {'v': CLACOTO_JOURNAL_VERSION, 't': float(time.time() if ts is None else ts),
                 'kind': kind, 'session': session, 'project': str(project or '')[:CLACOTO_JOURNAL_PROJECT_CHARS],
                 'cwd': cwd[:CLACOTO_JOURNAL_CWD_CHARS], 'payload': clean,
                 'check': status}
        if issues:
            event['check_issues'] = issues
        if origin:
            event['synthetic'] = True    # a bench / probe / card run, not a person's live work
            event['origin'] = origin
        if refused:
            event['refused'] = refused
        line = json.dumps(event, ensure_ascii=False)
        size = len(line.encode('utf-8'))
        if size > CLACOTO_JOURNAL_LINE_BYTES:
            event['payload'] = {**_journal_short_fields(clean), 'truncated': True, 'bytes': size}
            line = json.dumps(event, ensure_ascii=False)
        created = not target.parent.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        if created:
            os.chmod(target.parent, 0o700)
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as out:
            out.write(line + '\n')
        _maybe_rotate(target)
    except Exception:                    # noqa: BLE001 — a journal write must not break the tool
        return False
    if status != 'ok' and os.environ.get(CLACOTO_JOURNAL_STRICT_ENV) == '1':
        raise ValueError(f'{kind}: {status} — ' + '; '.join(issues))
    return True


def clacoto_journal_line_is_out(line: str, since: float = 0, prefix: str = '') -> bool:
    """The cheap verdict on one journal line: True — a reader of this filter surely drops it.

    Search: journal line prefilter, skip parsing old or foreign events, envelope head probe

    The envelope's own fields sit at the line's head, so two questions answer without
    parsing: a `kind` visible and not the wanted prefix means the event is foreign, a
    whole-second `t` below the window floor means the event is too old. An unseen field
    answers unknown — False, parse it. The verdict is conservative in one direction only:
    the reader may waste a parse, it can never lose an event. `t` compares whole seconds
    down (`floor(t) < floor(since)`), so a line whose second merely touches the floor is
    parsed and the real comparison keeps or drops it.

    Args:
        line: the raw journal line, unparsed.
        since: the window floor (float epoch); 0 — the window asks nothing.
        prefix: the wanted kind prefix (`tool.`); empty — the kind asks nothing.

    Returns:
        bool: True — the line is certainly out; False — the line still needs parsing.
    """
    if not since and not prefix:
        return False
    head = line[:CLACOTO_JOURNAL_PROBE_BYTES]
    if prefix and '"kind":' in head and ('"kind": "' + prefix) not in head \
            and ('"kind":"' + prefix) not in head:
        return True                            # a visible kind of another family: out certain
    if since:
        stamp = CLACOTO_JOURNAL_STAMP_RE.search(head)
        if stamp is not None and int(stamp.group(1)) < int(since):
            return True                        # a visible whole second under the floor: out certain
    return False


def clacoto_journal_window_text(path: str, since: float) -> str:
    """The file's tail a window still needs, as text; the body older than the window is not read.

    Search: read journal window tail, byte binary search first line in window, skip old history bytes

    Append-only files arrive in time order, so a line whose stamp is certainly old says the
    same about every line above it: a dozen stamp-only probes (`clacoto_journal_line_is_out`
    with no kind asked) land on the window's edge, and the read starts there, pulled left by
    `CLACOTO_JOURNAL_WINDOW_MARGIN_BYTES` — the lines inside that margin pass the line filter
    anyway, so a clock nudge cannot hide an event. An unknown line answers "look left":
    the reading may cover more than the window, never less. A cut inside a line drops the
    fragment only; a cut on a line boundary drops nothing; a half-written tail simply ends
    the text. Unreadable — empty, exactly as a segment read failure was before.
    """
    try:
        with open(path, 'rb') as handle:
            lo, hi = 0, handle.seek(0, os.SEEK_END)
            while since and hi - lo > 1:
                mid = (lo + hi) // 2
                handle.seek(mid)
                handle.readline()                                   # the partial line at mid
                line = handle.readline()
                if line and clacoto_journal_line_is_out(line.decode('utf-8', 'replace'), since):
                    lo = mid
                else:
                    hi = mid                          # in window, junk or the end: look left
            cut = max(0, lo - CLACOTO_JOURNAL_WINDOW_MARGIN_BYTES)
            handle.seek(cut)
            if cut:
                handle.seek(cut - 1)
                if handle.read(1) != b'\n':
                    handle.readline()                        # the cut fell inside a line: drop it
            return handle.read().decode('utf-8', 'replace')
    except OSError:
        return ''


def clacoto_journal_normalize_row(event: dict) -> dict:
    """One journal row in the new words: `gate.decision`/`gate.stray_file` become `hook.*`.

    Search: normalize journal row old words, gate to hook journal reader.

    The rename (gate becomes hook) landed on the writers; the journals of 90 days keep the
    old words on disk. This is the ONE reader seam: every statistics pass sends its rows
    through here, and nothing after it knows the old words. A `gate.decision` row's payload
    field `gate` (the check's name) becomes `hook`; a stray-file row carries no such field.
    The input row is never mutated — a new dict (and a new payload dict when one changes)
    comes back. A row already in the new words, or of any other kind, passes through as is.
    """
    if not isinstance(event, dict):
        return event
    kind = str(event.get('kind') or '')
    if kind not in ('gate.decision', 'gate.stray_file'):
        return event
    out = {**event, 'kind': kind.replace('gate.', 'hook.', 1)}
    if kind == 'gate.decision':
        payload = event.get('payload')
        if isinstance(payload, dict) and 'gate' in payload:
            new_payload = {key: value for key, value in payload.items() if key != 'gate'}
            new_payload['hook'] = payload['gate'] if 'hook' not in payload else payload['hook']
            out['payload'] = new_payload
    return out


def clacoto_journal_load(path: str = '', days: int = 0, kind: str = '',
                         session: str = '', project: str = '', prefix: str = '',
                         since: float = 0.0) -> list:
    """Journal events in time order across all segments; broken lines pass by.

    Search: load journal events, read the event journal by kind and session, journal events with filters.

    A window read (`days` > 0) skips whole segments whose last write predates it — a segment
    is append-only, so its newest event is no newer than its last write — starts each kept
    file near the window's edge (`clacoto_journal_window_text`), and lets
    `clacoto_journal_line_is_out` pass foreign or old lines by unparsed. The kept events are
    exactly what parsing every byte would keep; rotation, truncation and a half-written tail
    cost nothing extra because the reader keeps no state.

    Args:
        path: the live segment file; empty — environment or default.
        days: window in days from now; 0 — all time.
        kind: only this event kind; empty — all kinds.
        session: only this session id; empty — all sessions.
        project: only this project label; empty — all projects.
        prefix: only kinds starting with it (`tool.` — the usage family); empty — no prefix filter.
        since: the window's edge as an epoch instead of `days`; 0 — `days` decides.

    Returns:
        list: the envelope dicts, oldest first; no file or a read failure — an empty list.
        Under pytest without an explicit path — an empty list: the home journal is not read.
    """
    target = _target(path)
    if target is None:
        return []
    since = since or (time.time() - days * 86400 if days else 0)
    events = []
    for spot in _segments(target):
        try:
            if since and spot.stat().st_mtime < since:
                continue                     # append-only: the last write is the newest event
            text = clacoto_journal_window_text(str(spot), since)
        except OSError:
            continue                     # a segment can disappear mid-glob (rotation gc)
        for line in text.splitlines():
            if clacoto_journal_line_is_out(line, since, prefix):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get('t', 0) < since:
                continue
            if kind and event.get('kind') != kind:
                continue
            if prefix and not str(event.get('kind') or '').startswith(prefix):
                continue
            if session and event.get('session') != session:
                continue
            if project and event.get('project') != project:
                continue
            events.append(event)
    return sorted(events, key=lambda e: e.get('t', 0))


def clacoto_journal_tail(path: str = '', nbytes: int = CLACOTO_JOURNAL_TAIL_BYTES) -> list:
    """The newest events within a byte budget, walking the segments from the newest.

    Search: tail the journal, the newest journal events, read the journal tail by bytes.

    The session counts reader's semantics: only the last `nbytes` of the stream are read
    (across segments), a partial first line of a mid-file chunk is dropped. Events come
    back in time order, oldest first.

    Args:
        path: the live segment file; empty — environment or default.
        nbytes: the byte budget; 0 — nothing.

    Returns:
        list: the envelope dicts; under pytest without an explicit path — an empty list.
    """
    target = _target(path)
    if target is None:
        return []
    budget = max(0, int(nbytes))
    parts = []
    for spot in reversed(_segments(target)):
        if budget <= 0:
            break
        try:
            size = spot.stat().st_size
            take = min(size, budget)
            with open(spot, 'rb') as fh:
                fh.seek(size - take)
                chunk = fh.read(take)
        except OSError:
            continue
        budget -= take
        rows = chunk.decode('utf-8', errors='replace').splitlines()
        if take < size and rows:
            rows = rows[1:]              # the chunk started mid-line: the first row is partial
        parts.append(rows)
    events = []
    for rows in reversed(parts):
        for line in rows:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                events.append(event)
    return sorted(events, key=lambda e: e.get('t', 0))


def clacoto_journal_rotate(path: str = '', keep: int | None = None,
                           max_bytes: int | None = None, days: int | None = None) -> dict:
    """Rotate the live segment when over the size cap, then gc — all under the flock.

    Search: rotate the journal, journal segment retention, drop old journal segments.

    The live segment is renamed to `<stem>-<stamp>.jsonl` only when it exceeds `max_bytes`;
    a concurrent appender that already rotated is seen under the lock and not doubled. The
    gc keeps the newest `keep` rotated segments and drops segments older than `days` (the
    live segment is never dropped). No separate cron: every rotation is also the gc.

    Args:
        path: the live segment file; empty — environment or default.
        keep: rotated segments to keep; empty — `CLACOTO_JOURNAL_KEEP` or 40; 0 — keep none.
        max_bytes: the live size that triggers rotation; empty — `CLACOTO_JOURNAL_MAX_BYTES`
            or 8 MiB; 0 — rotate whatever is there.
        days: the age cap; empty — `CLACOTO_JOURNAL_DAYS` or 90; 0 — no age cap.

    Returns:
        dict: `{'rotated': the new segment path or '', 'dropped': [removed paths],
        'kept': how many rotated segments remain}`; a failure leaves the empty shape.
    """
    result = {'rotated': '', 'dropped': [], 'kept': 0}
    target = _target(path)
    if target is None:
        return result
    keep = _knob(keep, CLACOTO_JOURNAL_KEEP_ENV, CLACOTO_JOURNAL_KEEP)
    max_bytes = _knob(max_bytes, CLACOTO_JOURNAL_MAX_BYTES_ENV, CLACOTO_JOURNAL_MAX_BYTES)
    days = _knob(days, CLACOTO_JOURNAL_DAYS_ENV, CLACOTO_JOURNAL_DAYS)
    try:
        import fcntl
        target.parent.mkdir(parents=True, exist_ok=True)
        lock = target.with_name(target.stem + '.lock')
        with open(lock, 'a+', encoding='utf-8') as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                if target.is_file() and target.stat().st_size > max_bytes:
                    stamp = time.strftime('%Y%m%d-%H%M%S')
                    dest = target.with_name(f'{target.stem}-{stamp}.jsonl')
                    bump = 1
                    while dest.exists():         # two rotations in one second do not collide
                        bump += 1
                        dest = target.with_name(f'{target.stem}-{stamp}-{bump}.jsonl')
                    os.rename(target, dest)
                    result['rotated'] = str(dest)
                rotated = sorted(target.parent.glob(target.stem + '-*.jsonl'),
                                 key=lambda p: p.name)
                newest = set(rotated[-keep:]) if keep > 0 else set()
                now = time.time()
                for spot in rotated:
                    try:
                        aged = days > 0 and spot.stat().st_mtime < now - days * 86400
                        if spot in newest and not aged:
                            continue
                        spot.unlink()
                        result['dropped'].append(str(spot))
                    except OSError:
                        continue         # a concurrent gc already took it
                result['kept'] = len(rotated) - len(result['dropped'])
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
    except Exception:                    # noqa: BLE001 — rotation is housekeeping, never a crash
        pass
    return result


def clacoto_journal_kinds() -> dict:
    """The base-owned event kinds and their text policy; a fresh copy, safe to mutate.

    Search: journal kinds, the base event kinds, which fields are people's words.

    Each kind maps to `{'text_fields': …, 'human_fields': …}` — the prose-bearing fields
    and the subset that is people's words (a report must not quote those outside the
    project). Extension namespaces register through the discovery mechanisms (a later
    step); an unknown kind is appendable regardless — registration is policy, not permission.
    """
    return {kind: dict(policy) for kind, policy in CLACOTO_JOURNAL_KINDS.items()}


def clacoto_journal_legacy(event: dict):
    """Project one journal envelope into its legacy record shape; None — no legacy shape.

    Search: project a journal event to the legacy record, the usage record from an envelope,
    journal envelope to legacy shape.

    The inverse of the dual-write: `tool.run/find/recipe` become the usage record (`int(t)`,
    the bare kind, the envelope's session/synthetic/cwd beside the payload fields — the
    caller's payload fields outrank, exactly as `**fields` did in `tool_usage_log`);
    `find.show` becomes the search-show record (float `t` kept whole — the hook's cursor
    compares floats); `find.miss` becomes the miss-registry row. Other kinds have no legacy
    file and project to None. A truncated payload (the line-cap marker) carries no faithful
    record — None; the legacy fallback keeps the real copy while dual-write runs.

    Args:
        event: one envelope dict (`clacoto_journal_load` / `clacoto_journal_tail`).

    Returns:
        dict | None: the legacy record, or None for a foreign kind / a truncated payload.
    """
    if not isinstance(event, dict):
        return None
    payload = event.get('payload')
    if not isinstance(payload, dict) or payload.get('truncated'):
        return None
    kind = str(event.get('kind') or '')
    if kind.startswith('tool.') and kind[len('tool.'):] in ('run', 'find', 'recipe'):
        bare = kind[len('tool.'):]
        record = {'t': int(event.get('t') or 0), 'kind': bare, 'project': event.get('project') or ''}
        if event.get('session'):
            record['session'] = event['session']
        if event.get('synthetic'):
            record['synthetic'] = True
            if event.get('origin'):
                record['origin'] = event['origin']
        if bare in ('find', 'run'):
            # the caller's explicit cwd outranks the append-time one, as `fields.get('cwd')` did
            record['cwd'] = payload.get('cwd') or event.get('cwd') or ''
        record.update(payload)
        return record
    if kind == 'find.show':
        return {'t': event.get('t') or 0.0, 'session': event.get('session') or '',
                'cwd': event.get('cwd') or '', **payload}
    if kind == 'find.miss':
        record = {'t': event.get('t') or 0.0, 'session': event.get('session') or '',
                  'project': event.get('project') or '',
                  'cwd': payload.get('cwd') or event.get('cwd') or ''}
        record.update(payload)
        return record
    return None


def clacoto_journal_merge(journal_rows: list, legacy_rows: list, key, slack: int = 0) -> list:
    """Merge the projected journal rows with the legacy fallback rows, deduped by `key`.

    Search: merge journal and legacy records, dedupe the dual-write overlap, the reader cutover merge.

    The compat bridge of the reader cutover: the legacy file is the fallback (it goes back
    further than the journal, and a writer without the dual-write — an older checkout, a pip
    layer — still lands there), and the legacy copy wins a dedupe tie while dual-write runs:
    it is the frozen byte-format, the journal copy may be secret-scrubbed or prose-capped.
    Journal rows without a legacy twin (a failed legacy write, or the retirement era) join
    the answer. Duplicates inside one source are kept — the dedupe is cross-source only.

    Args:
        journal_rows: the projected legacy-shape records from the journal.
        legacy_rows: the legacy file's records (already window-filtered by its reader).
        key: record -> the dedupe key, `(kind, t, name/session)` per the record family.
        slack: seconds of boundary tolerance for the usage family: the legacy `int(t)` and
            the journal's own `time.time()` can land in adjacent seconds; a journal row also
            matches a legacy key one second older. 0 — exact keys (float-`t` families).

    Returns:
        list: the merged records in time order (stable by `t`).
    """
    keys = {key(row) for row in legacy_rows}
    out = list(legacy_rows)
    for row in journal_rows:
        if key(row) in keys:
            continue
        if slack and key(dict(row, t=(row.get('t') or 0) - slack)) in keys:
            continue
        out.append(row)
    out.sort(key=lambda row: row.get('t') or 0)
    return out


def clacoto_journal_size(path: str = '') -> int:
    """Total bytes of the journal stream (the live segment and its rotated siblings).

    Search: journal stream size in bytes, how big is the event journal, the tail budget math.

    The session-counts tail splits its byte budget between the two sources: the journal
    stream's size tells how much of the budget the legacy fallback may still use.

    Returns:
        int: the summed segment sizes; 0 — no journal (or the pytest guard without a path).
    """
    target = _target(path)
    if target is None:
        return 0
    total = 0
    for spot in _segments(target):
        try:
            total += spot.stat().st_size
        except OSError:
            continue                     # a segment can disappear mid-glob (rotation gc)
    return total


def clacoto_journal_stamp(path: str = ''):
    """The live segment's `(mtime_ns, size)` — the session-counts cache key.

    Search: journal live segment stamp, the counts cache key, mtime and size of the journal.

    Rotation renames the live segment and starts a fresh one: both numbers change, so a
    cache keyed on them invalidates naturally.

    Returns:
        tuple | None: `(st_mtime_ns, st_size)`; None — no live segment (or the pytest guard).
    """
    target = _target(path)
    if target is None:
        return None
    try:
        info = target.stat()
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size)


# ── implementation details ──

def _target(path):
    """The live segment file: explicit path, else `CLACOTO_JOURNAL_FILE`, else the layout.

    None — under pytest without an explicit path and without a path in the environment:
    the tests do not write into the home `~/.cache` (the `tool_usage_log` rule). The home
    is re-read at call time so a temporary home redirects the journal.
    """
    if path:
        return Path(path)
    override = os.environ.get(CLACOTO_JOURNAL_FILE_ENV)
    if override:
        return Path(override)
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None
    folder = os.environ.get(CLACOTO_JOURNAL_DIR_ENV)
    base = Path(folder) if folder else Path.home() / '.cache' / 'clacoto' / 'journal'
    return base / 'events.jsonl'


def _segments(target: Path) -> list:
    """The live segment and its rotated siblings, oldest first by name (the stamp sorts)."""
    spots = [target] if target.is_file() else []
    try:
        spots += list(target.parent.glob(target.stem + '-*.jsonl'))
    except OSError:
        return sorted(spots, key=lambda p: p.name)
    return sorted(spots, key=lambda p: p.name)


def _payload_clean(payload: dict, kind: str = ''):
    """The payload scrubbed for the journal: (cleaned copy, refused field names).

    Refused fields (the work's text) are dropped at the top level and named in the envelope;
    every remaining string passes the one universal redactor and the prose cap. A kind's
    policy may raise that cap for its own strings (`text_chars`), never lower the redaction.
    """
    refused = sorted(key for key in payload
                     if str(key).lower() in CLACOTO_JOURNAL_REFUSED_FIELDS)
    dropped = {key for key in payload if str(key).lower() in CLACOTO_JOURNAL_REFUSED_FIELDS}
    policy = CLACOTO_JOURNAL_KINDS.get(str(kind or ''), {})
    try:
        text_chars = max(1, int(policy.get('text_chars', CLACOTO_JOURNAL_TEXT_CHARS)))
    except (TypeError, ValueError):
        text_chars = CLACOTO_JOURNAL_TEXT_CHARS
    clean = {key: _clean_value(value, text_chars) for key, value in payload.items()
             if key not in dropped}
    return clean, refused


def _clean_value(value, text_chars: int = CLACOTO_JOURNAL_TEXT_CHARS):
    """One payload value: strings secret-scrubbed and capped, containers walked, the rest as is."""
    from clacoto_tools.logging_.logging_secret import logging_secret_clean
    if isinstance(value, str):
        text = logging_secret_clean(value)
        if len(text) > text_chars:
            text = text[:text_chars].rstrip() + CLACOTO_JOURNAL_ELLIPSIS
        return text
    if isinstance(value, dict):
        return {str(key): _clean_value(item, text_chars) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_value(item, text_chars) for item in value]
    return value


def _maybe_rotate(target: Path) -> None:
    """Rotate after an append when the live segment outgrew the cap; failure-soft."""
    try:
        cap = _knob(None, CLACOTO_JOURNAL_MAX_BYTES_ENV, CLACOTO_JOURNAL_MAX_BYTES)
        if target.is_file() and target.stat().st_size > cap:
            clacoto_journal_rotate(path=str(target))
    except Exception:                    # noqa: BLE001 — the event is written; rotation waits
        pass


def _knob(value, env: str, default: int) -> int:
    """A rotation knob: the explicit value, else the environment, else the default; never negative."""
    if value is None:
        try:
            value = int(os.environ.get(env) or default)
        except (TypeError, ValueError):
            value = default
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _clacoto_journal_synthetic_origin_env() -> str:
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


def _event_field_type_ok(field, value) -> bool:
    """Whether one payload value has the record field's declared type."""
    kind = field.type
    if kind == 'any':
        return True
    if kind == 'str':
        return isinstance(value, str)
    if kind == 'int':
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == 'number':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == 'bool':
        return isinstance(value, bool)
    if kind == 'list':
        return isinstance(value, list)
    if kind == 'list[dict]':
        return isinstance(value, list) and all(isinstance(one, dict) for one in value)
    if kind == 'dict':
        return isinstance(value, dict)
    return False


_EVENT_RECORDS = {}


def _load_event_records():
    """Load the static event records once: core and universal, no discovery, no I/O."""
    try:
        from clacoto.event_.event import EVENTS as _core_events
        for record in _core_events:
            _EVENT_RECORDS[record.kind] = record
    except Exception:                    # noqa: BLE001 — a missing declaration file never blocks writes
        pass
    try:
        from clacoto_tools.event_.event import EVENTS as _tools_events
        for record in _tools_events:
            _EVENT_RECORDS.setdefault(record.kind, record)
    except Exception:                    # noqa: BLE001 — same: the journal stays appendable
        pass


_load_event_records()


def _journal_short_fields(payload: dict) -> dict:
    """What a too long payload still says about its row: the first flags, numbers and short words."""
    short = [(key, value) for key, value in payload.items()
             if value is None or isinstance(value, (bool, int, float))
             or (isinstance(value, str) and len(value) <= CLACOTO_JOURNAL_SHORT_CHARS)]
    return dict(short[:CLACOTO_JOURNAL_SHORT_FIELDS])


def _main(argv=None) -> int:
    """CLI: `python -m clacoto.clacoto.clacoto_journal [--kinds] [--rotate] [--path FILE]`."""
    import argparse
    ap = argparse.ArgumentParser(prog='clacoto_journal', description='The unified event journal.')
    ap.add_argument('--kinds', action='store_true', help='list the base-owned event kinds')
    ap.add_argument('--rotate', action='store_true', help='rotate the live segment if over the cap, then gc')
    ap.add_argument('--path', default='', help='the live segment file; empty — environment or default')
    ns = ap.parse_args(argv)
    if ns.kinds:
        for kind, policy in clacoto_journal_kinds().items():
            human = ', '.join(policy['human_fields']) or '—'
            print(f'{kind:12} human fields: {human}')
        return 0
    if ns.rotate:
        print(json.dumps(clacoto_journal_rotate(path=ns.path), ensure_ascii=False))
        return 0
    ap.print_help()
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
