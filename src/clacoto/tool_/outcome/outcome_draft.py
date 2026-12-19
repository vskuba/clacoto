"""The outcome draft lifecycle: auto-capture after a find, promotion, demotion, confirmation.

Search: outcome draft after a find, build a draft from the classifier, promote a draft to trusted,
promote a stated retro outcome at once, demote on drift, confirm with --note, the Stop-hook record
check, the Stop confirmation gate block.

After each find the window closes at the next find of the session, a new user prompt, or 15
minutes (design §8, the classifier's own window). The cheap Stop-hook record check
(`hooks/claude_hook/claude_hook_outcome_draft.py`) calls `outcome_draft_refresh` incrementally
from a per-session watermark: it classifies through `tool_find_outcome` (one source of truth),
builds a DRAFT — Do (the run argv masked to `<snake_case>` placeholders), Look (paths read),
worked (rc 0, no re-search) — and writes it to the project's local store. Heavy transcript
parsing happens only for the finds the watermark has not closed yet.

Trust (design P2): a draft becomes a trusted record when the solver confirms it
(`outcome_draft_note`, `cct find --note`), when two identical successful drafts repeat for one
intent (`OUTCOME_DRAFT_PROMOTE`), or when a STATED outcome — a retro statement, the solver's own
words (`OUTCOME_DRAFT_PROMOTE_STATED`) — finalizes once: card-driven work produces no LIVE repeats,
so an inference-only bar would pin its memory empty forever; the statement is trusted as said,
and a restated correction, a `--note`, drift or the dashboard forget all heal it. A trusted record
is demoted when the last three finalized drafts all differ from it (drift, design P3). Promotion
lints first — a STOP never writes. Journal events: `memory.draft` / `memory.trusted` /
`memory.demoted` (stats later).

The Stop confirmation gate (`hooks/claude_hook/gate/claude_hook_gate_outcome.py`) blocks the turn
once with `outcome_draft_block` — the unconfirmed-draft lines plus the exact `--note` commands — so
the agent (not only the human) sees the confirmation ask; `--note "<query>" skip` dismisses a draft.

`TOOL_USAGE_OFF=1` turns the automatic capture and the confirmation gate off (the usage journal's own
switch); an explicit `--note` or retro statement still writes. Nothing here executes a Do step.
"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

from clacoto.clacoto.clacoto_journal import CLACOTO_JOURNAL_OFF_ENV
from clacoto.config_.config_root import CLACOTO_DIR
from clacoto.tool_.outcome.outcome import (OUTCOME_LOOK_MAX, OUTCOME_QUERIES_MAX, OutcomeRecord,
                                           outcome_intent_id, outcome_lint, outcome_note_fields,
                                           outcome_phrase, outcome_placeholders, outcome_render)
from clacoto.tool_.outcome.outcome_store import (OUTCOME_STORE_FOLDER, outcome_store_dirs,
                                                 outcome_store_local_list, outcome_store_local_load,
                                                 outcome_store_local_save, outcome_store_lock,
                                                 outcome_store_root, outcome_store_trusted_drop,
                                                 outcome_store_trusted_load, outcome_store_trusted_one,
                                                 outcome_store_trusted_save,
                                                 outcome_store_watermark_load,
                                                 outcome_store_watermark_save)
from clacoto.tool_.tool_find_outcome import tool_find_outcome_actions, tool_find_outcome_collect
from clacoto.tool_.tool_usage import tool_usage_event_live, tool_usage_name_key

# The classifier kind → the record kind (the OUTCOME pattern).
OUTCOME_DRAFT_KIND_MAP = {'used': 'tool', 'other': 'other-tool', 'own_code': 'own-code',
                          'shell': 'shell', 'web': 'web', 'subagent': 'subagent',
                          'answer': 'answer-only'}
# Identical successful drafts that earn trust without a confirmation (design P2).
OUTCOME_DRAFT_PROMOTE = 2
# A STATED outcome — the solver's own words, not an inference — earns trust at once. The card-driven
# half of this machine's work (DSH board sessions, probe and worktree searches) is synthetic by the
# live rule and never repeats as a LIVE draft, so an inference-only bar pins every such project's
# trusted store empty by construction. The alternative — letting card searches count repeats — was
# rejected as the less safe rule: a card's scratch queries would fabricate repetition evidence in a
# store that recon showed already misplaced. Here the trust is one person's assertion: a wrong stated
# outcome can mislead until it is healed, rather than nothing ever being trusted. The healing paths
# all stay: the promotion lints (a STOP never writes), a restated correction replaces the record, a
# `--note` confirms over it, drift demotes after three differing finalized drafts, and the dashboard
# forgets it by id (`tool_usage_memory` forget).
OUTCOME_DRAFT_PROMOTE_STATED = 1
# Draft sources whose outcome is a statement, not an inference (see OUTCOME_DRAFT_PROMOTE_STATED).
OUTCOME_DRAFT_STATED_SOURCES = ('retro',)
# The finalized drafts kept for the drift test (the last three, design P3).
OUTCOME_DRAFT_LAST = 3
# The show check's ceiling: never more than this many lines per Stop (one per new search).
OUTCOME_DRAFT_SHOW_MAX = 3
# The transcript tools whose input path is a Look reference (paths read).
OUTCOME_DRAFT_READ_TOOLS = ('Read', 'Glob', 'Grep')
# A Do argv line is cut to this length (the pattern's line ceiling).
OUTCOME_DRAFT_ARGV_MAX = 200


def outcome_draft_refresh(root=None, session='', prompt=False, now=None, events=None) -> int:
    """The record check's body: build/update the drafts of the finds the watermark has not closed.

    Search: refresh outcome drafts, the Stop record check body, incremental draft capture.

    Reads the live usage events (a day's window), keeps the finds bound to this project (the cwd
    under the main root — a worktree counts), keeps only LIVE work (`tool_usage_event_live` — the
    layer's one rule: a probe, bench, smoke or DSH card search is synthetic, not a person's intent,
    and a card's scratch searches must never become the orchestrator's drafts), classifies through
    `tool_find_outcome_collect`, and for each find newer than its session's watermark builds the
    draft. A window closed by the next find / the gap / a new user prompt (`prompt`, this session)
    is finalized once: repetition counts, promotion lints and writes, drift demotes. Open finds
    keep their provisional draft and are re-read next time. Failure-soft per find; the watermark
    advances only past closed finds.

    Args:
        root: the project root; None — the store's main root of the cwd.
        session: the hook's session id (a new prompt closes this session's windows).
        prompt: True at UserPromptSubmit — the prompt closes the open windows of `session`.
        now: the current epoch (tests); None — time.time().
        events: the usage events (tests); None — tool_usage_load(days=1).

    Returns:
        int: how many finds were drafted/finalized this pass (0 when nothing new).
    """
    if os.environ.get(CLACOTO_JOURNAL_OFF_ENV) == '1':
        return 0
    dirs = outcome_store_dirs(root)
    if dirs is None:
        return 0
    root = dirs[0]
    now = time.time() if now is None else float(now)
    if events is None:
        from clacoto.tool_.tool_usage import tool_usage_load
        events = tool_usage_load(days=1)
    bind_memo: dict = {}
    finds = [e for e in events
             if str(e.get('kind') or '') == 'find' and str(e.get('tool') or '') == 'tool_find'
             and str(e.get('query') or '').strip() and tool_usage_event_live(e)
             and _outcome_draft_under(e.get('cwd'), root, bind_memo)]
    if not finds:
        return 0
    marks = outcome_store_watermark_load(root)
    fresh = [e for e in finds
             if float(e.get('t') or 0) > float(marks.get(str(e.get('session') or ''), 0) or 0)]
    if not fresh:
        return 0
    outcomes = tool_find_outcome_collect(events, since=min(float(e.get('t') or 0) for e in fresh))
    touched = 0
    for find in sorted(fresh, key=lambda e: float(e.get('t') or 0)):
        sid = str(find.get('session') or '')
        moment = float(find.get('t') or 0)
        info = outcomes.get(id(find)) or {}
        kind = info.get('kind', 'nothing')
        if kind in ('nothing', 'unclear'):
            marks[sid] = max(float(marks.get(sid, 0) or 0), moment)
            continue
        end, actions = tool_find_outcome_actions(find, events)
        closed = end <= now or (prompt and sid == session)
        record, worked = _outcome_draft_record(find, info, actions, events, end, root)
        query = str(find.get('query') or '')
        intent = outcome_intent_id(query)
        event_kind = ''
        try:
            with outcome_store_lock(root, intent):
                state = outcome_store_local_load(root, intent) or {}
                created = not state
                queries = list(dict.fromkeys((state.get('queries') or []) + [query]))
                sig = _outcome_draft_sig(record)
                if float(state.get('find_t') or 0) != moment:
                    state.update({'intent': intent, 'query': query, 'find_t': moment,
                                  'session': sid, 'final': False, 'shown': False})
                # the source is the record's provenance, not the file's: an auto-captured draft that
                # replaced a stated one is an inference again, so the stated promotion bar cannot be
                # reached by the classifier's words alone (only the solver's own statement is stated)
                same_record = sig == (state.get('sig') or '')
                state.update({'record': record, 'sig': sig,
                              'worked': worked, 'queries': queries[:OUTCOME_QUERIES_MAX],
                              'source': (state.get('source') if same_record else '') or 'auto',
                              't': now})
                if created:
                    event_kind = 'memory.draft'
                if closed and not state.get('final'):
                    state['final'] = True
                    event_kind = _outcome_draft_settle(root, intent, state) or event_kind
                outcome_store_local_save(root, intent, state)
        except OSError:
            continue
        if event_kind:
            _outcome_draft_journal(event_kind, intent, query, record)
        if closed:
            marks[sid] = max(float(marks.get(sid, 0) or 0), moment)
        touched += 1
    outcome_store_watermark_save(root, marks)
    return touched


def outcome_draft_show(root=None, session='') -> list:
    """The show check's lines: one per new search whose draft is not used/nothing and not trusted.

    Search: outcome draft show line, the Stop show check, confirm prompt for a draft.

    At most `OUTCOME_DRAFT_SHOW_MAX` lines (never more than three per Stop); a shown draft is
    marked once and never shown again; a trusted intent and a `tool` (used) draft are silent.
    Quiet when nothing new. Each line carries the draft summary and the exact `--note` command.

    Args:
        root: the project root; None — the store's main root of the cwd.
        session: keep this session's drafts; an auto draft with no session is project-wide and
            always eligible; empty — every draft of the project. A RETRO statement belongs to the
            card that stated it: it is shown only under that card's own session, and a session-less
            retro draft (a legacy card statement, owner unknown) is never shown — it must not block
            the orchestrator's Stop (item 3).

    Returns:
        list[str]: the lines (empty when there is nothing to confirm).
    """
    if os.environ.get(CLACOTO_JOURNAL_OFF_ENV) == '1':
        return []
    dirs = outcome_store_dirs(root)
    if dirs is None:
        return []
    root = dirs[0]
    states = outcome_store_local_list(root)
    trusted = outcome_store_trusted_load(root)
    lines = []
    for intent, state in sorted(states.items(), key=lambda kv: -float(kv[1].get('find_t') or 0)):
        if len(lines) >= OUTCOME_DRAFT_SHOW_MAX:
            break
        record = state.get('record') or {}
        if state.get('shown') or record.get('kind') == 'tool' or intent in trusted:
            continue
        if session and str(state.get('session') or '') and str(state['session']) != session:
            continue
        if str(state.get('source') or '') == 'retro' and not str(state.get('session') or ''):
            continue   # a legacy card-born retro statement, owner unknown — never the orchestrator's
        if not str(state.get('query') or ''):
            continue
        lines.append(_outcome_draft_show_line(state))
        try:
            with outcome_store_lock(root, intent):
                fresh = outcome_store_local_load(root, intent) or state
                fresh['shown'] = True
                outcome_store_local_save(root, intent, fresh)
        except OSError:
            pass
    return lines


def outcome_draft_block(root=None, session='') -> str:
    """The Stop gate's block reason: the unconfirmed-draft lines plus the confirm/skip instruction.

    Search: outcome draft block reason, the Stop gate confirm prompt, note or skip instruction.

    A Stop hook's `systemMessage` reaches the human only; the agent needs a `decision: block` reason
    to close the confirmation loop (design §8.3). This builds that reason from `outcome_draft_show`
    (which marks the drafts shown — once per draft): at most three lines, each with its exact
    `--note` command, then the instruction to confirm or correct each in one line, or answer `skip`.
    Empty — nothing to confirm, the gate releases the turn.

    Args:
        root: the project root; None — the store's main root of the cwd.
        session: keep this session's drafts (a session-less explicit draft is project-wide).

    Returns:
        str: the block reason; '' — nothing new to confirm.
    """
    lines = outcome_draft_show(root=root, session=session)
    if not lines:
        return ''
    return '\n'.join([
        'Search memory: unconfirmed outcome draft(s) — the search did not settle what solved it.',
        *lines,
        '',
        'Confirm or correct each in one line with its command above, or answer `skip` — then stop.',
        'To dismiss a draft without trusting it: cct find --note "<query>" skip',
    ])


def outcome_draft_note(query: str, note: str, root=None) -> tuple:
    """Confirm/correct the draft of an intent — `cct find --note "<query>" "<Field>: ..."`.

    Search: confirm an outcome draft, the note command, correct the outcome fields, write trusted.

    The note's `Field: value` lines (a bare text is `Outcome:`) merge over the draft (or the
    trusted record, or a fresh one). The merged record must lint clean — a STOP prints why and
    writes nothing. On success the trusted record is written, the local draft marked confirmed,
    and `memory.trusted` journaled. The bare word `skip` dismisses the draft: it is marked seen
    (never shown again) without trusting it — the answer to the Stop gate when there is nothing to
    confirm.

    Args:
        query: the searched query whose intent is confirmed.
        note: the field lines (empty — confirm the existing draft as it is; `skip` — dismiss it).
        root: the project root; None — the store's main root of the cwd.

    Returns:
        (ok, text): ok True — the rendered record plus the written path; False — the reason.
    """
    dirs = outcome_store_dirs(root)
    if dirs is None:
        return False, 'no .clacoto/ project here — the outcome memory is per project'
    root = dirs[0]
    query = str(query or '').strip()
    if not query:
        return False, 'usage: cct find --note "<query>" "<Field>: ..." (a bare text is Outcome:; "skip" dismisses)'
    intent = outcome_intent_id(query)
    if str(note or '').strip().lower() == 'skip':
        return _outcome_draft_skip(root, intent, query)
    fields, err = outcome_note_fields(note)
    if err:
        return False, err
    try:
        with outcome_store_lock(root, intent):
            state = outcome_store_local_load(root, intent) or {}
            base = state.get('record') or outcome_store_trusted_one(root, intent) or {}
            if not base and not fields:
                return False, f'no draft for "{query}" and no fields given — nothing to confirm'
            data = dict(base)
            for key in ('outcome', 'kind', 'avoid', 'guard'):
                if key in fields:
                    data[key] = fields[key]
            if 'do' in fields:
                data['do'] = fields['do']
            if 'look' in fields:
                data['look'] = fields['look']
            data['queries'] = list(dict.fromkeys((data.get('queries') or []) + [query]))
            record = OutcomeRecord.from_dict(data)
            if not record.outcome:
                record.outcome = outcome_phrase(query)
            stops = [f for f in outcome_lint(record, root=root) if f['level'] == 'stop']
            if stops:
                return False, 'STOP — the record was not written:\n' + '\n'.join(
                    f'  {f["kind"]}: {f["what"]}' for f in stops)
            if not outcome_store_trusted_save(root, intent, record):
                return False, 'the trusted record could not be written (the store is failure-soft)'
            now = time.time()
            state.update({'intent': intent, 'query': query, 'record': record.to_dict(),
                          'sig': _outcome_draft_sig(record.to_dict()), 'find_t': now,
                          'session': state.get('session') or '', 'worked': True, 'final': True,
                          'shown': True, 'source': 'written', 'queries': record.queries, 't': now})
            outcome_store_local_save(root, intent, state)
    except OSError:
        return False, 'the local store could not be locked or written'
    _outcome_draft_journal('memory.trusted', intent, query, record.to_dict())
    path = root / CLACOTO_DIR / OUTCOME_STORE_FOLDER / f'{intent}.json'
    return True, outcome_render(record) + f'\nTrusted record written: {path}'


def outcome_draft_explicit(root, query: str, record, source='retro', session='') -> str:
    """Record an explicit draft (a retro statement, a solver's own words) — finalized at once.

    Search: record an explicit outcome draft, retro draft, solver stated outcome, stated retro
    trusted at once.

    The draft is successful and final by construction (the solver said it): a statement is trusted
    at its first finalization (`OUTCOME_DRAFT_PROMOTE_STATED`, the lint still gates the write) — an
    inference built by `outcome_draft_refresh` is not, it must repeat (`OUTCOME_DRAFT_PROMOTE`).
    A restated correction of the same intent replaces the trusted record; drift, a `--note` edit over
    it and the dashboard forget remain the ways back.
    `session` — the owning session the statement belongs to (a card's id when the retro feed
    hands a card's answer): the draft is shown only under that session, so a card-born statement
    never blocks the orchestrator's Stop gate (item 3). Empty — keep the stored session, or none.
    Returns the intent id, or '' when the store could not be written.
    """
    intent = outcome_intent_id(query)
    record = OutcomeRecord.from_dict(record).to_dict()
    now = time.time()
    try:
        with outcome_store_lock(root, intent):
            state = outcome_store_local_load(root, intent) or {}
            queries = list(dict.fromkeys((state.get('queries') or []) + [query]))
            state.update({'intent': intent, 'query': query, 'record': record,
                          'sig': _outcome_draft_sig(record), 'find_t': now,
                          'session': session or state.get('session') or '', 'worked': True, 'final': True,
                          'shown': False, 'source': source,
                          'queries': queries[:OUTCOME_QUERIES_MAX], 't': now})
            event_kind = _outcome_draft_settle(root, intent, state) or 'memory.draft'
            outcome_store_local_save(root, intent, state)
    except OSError:
        return ''
    _outcome_draft_journal(event_kind, intent, query, record)
    return intent


def _outcome_draft_record(find: dict, info: dict, actions: list, events: list,
                          end: float, root) -> tuple:
    """One find's draft record from the classifier kind and the window actions; (record, worked)."""
    kind = OUTCOME_DRAFT_KIND_MAP.get(info.get('kind'), '')
    query = str(find.get('query') or '')
    used = str(info.get('used') or '')
    found = tool_usage_name_key(str(info.get('found') or ''))
    do, avoid, worked = [], '', True
    if kind in ('tool', 'other-tool'):
        run = _outcome_draft_run(events, find, used, end)
        worked = bool(run) and int(run.get('rc') or 0) == 0
        argv = _outcome_draft_argv(actions, used)
        do = [argv] if argv else ['cct ' + used]
        if kind == 'other-tool' and found:
            avoid = f'{found} — offered by the search, not used'
    elif kind == 'own-code':
        do = ['write the code by hand']
    elif kind == 'shell':
        do = ['run a shell command by hand']
    elif kind == 'web':
        do = ['fetch the answer from the web']
    elif kind == 'subagent':
        do = ['hand the task to a subagent']
    look = _outcome_draft_look(actions, root)
    record = {'outcome': outcome_phrase(query), 'kind': kind, 'do': do, 'look': look,
              'avoid': avoid, 'guard': '', 'queries': [query]}
    return record, worked


def _outcome_draft_settle(root, intent: str, state: dict) -> str:
    """Finalize a draft: count repeats, promote it once proven, demote on drift.

    Proof depends on the source: a STATED draft (`OUTCOME_DRAFT_STATED_SOURCES` — the solver's own
    words, final and worked by construction) is trusted at its first finalization, and a restated
    correction replaces the trusted record directly; an inferred draft must repeat identically
    (`OUTCOME_DRAFT_PROMOTE`). All three paths lint first — a STOP keeps the draft, never writes.

    Returns the journal kind to emit ('memory.trusted' / 'memory.demoted') or '' — the caller
    journals once.
    """
    sig = state.get('sig') or ''
    if state.get('last_sig') == sig:
        state['repeats'] = int(state.get('repeats') or 0) + 1
    else:
        state['repeats'] = 1
    state['last_sig'] = sig
    state['last'] = ((state.get('last') or []) + [sig])[-OUTCOME_DRAFT_LAST:]
    stated = state.get('source') in OUTCOME_DRAFT_STATED_SOURCES
    trusted = outcome_store_trusted_one(root, intent)
    if trusted is not None:
        tsig = _outcome_draft_sig(trusted)
        last = state.get('last') or []
        if len(last) >= OUTCOME_DRAFT_LAST and all(s != tsig for s in last):
            outcome_store_trusted_drop(root, intent)
            state['repeats'] = 1
            state.pop('trust', None)
            return 'memory.demoted'
        if stated and sig and sig != tsig and state.get('worked'):
            record = state.get('record') or {}                  # the solver corrected their statement
            stops = [f for f in outcome_lint(record, root=root) if f['level'] == 'stop']
            if not stops and outcome_store_trusted_save(root, intent, record):
                state['trust'] = 'stated'
                return 'memory.trusted'
            return ''
        return ''
    need = OUTCOME_DRAFT_PROMOTE_STATED if stated else OUTCOME_DRAFT_PROMOTE
    if state.get('worked') and int(state.get('repeats') or 0) >= need:
        record = state.get('record') or {}
        stops = [f for f in outcome_lint(record, root=root) if f['level'] == 'stop']
        if not stops and outcome_store_trusted_save(root, intent, record):
            state['trust'] = 'stated' if stated else 'repeats'  # the page tells an assertion from an inference
            return 'memory.trusted'
    return ''


def _outcome_draft_under(cwd, root, memo=None) -> bool:
    """Whether an event's cwd binds to this project: its own main root IS the store's root.

    A linked worktree counts even when it sits outside the main tree (a sibling directory): the
    bind is by the resolved git main root, not by path containment. A cheap containment test answers
    the common case (a cwd under the main tree) without a git call; `memo` caches the resolution per
    cwd for one refresh pass so a day's finds do not spawn a git call each.
    """
    if not cwd:
        return False
    key = str(cwd)
    if memo is not None and key in memo:
        return memo[key]
    target = Path(root).resolve()
    ok = False
    try:
        Path(cwd).resolve().relative_to(target)
        ok = True
    except (ValueError, OSError):
        try:
            ok = outcome_store_root(cwd).resolve() == target
        except (OSError, ValueError):
            ok = False
    if memo is not None:
        memo[key] = ok
    return ok


def _outcome_draft_run(events: list, find: dict, used: str, end: float):
    """The first run of the used tool inside the find's window — its event (for rc), or None."""
    moment = float(find.get('t') or 0)
    sid = str(find.get('session') or '')
    for event in events:
        if str(event.get('kind') or '') != 'run' or str(event.get('session') or '') != sid:
            continue
        stamp = float(event.get('t') or 0)
        if moment < stamp <= end and tool_usage_name_key(str(event.get('name') or '')) == used:
            return event
    return None


def _outcome_draft_argv(actions: list, used: str) -> str:
    """The masked argv of the run that solved the task — a Bash invocation of the used tool."""
    for _t, name, tool_input in actions:
        if name != 'Bash':
            continue
        command = str((tool_input or {}).get('command') or '')
        if used and used not in command and used.split('.')[-1] not in command:
            continue
        segment = _outcome_draft_invocation(command)
        if segment:
            return outcome_placeholders(segment)[:OUTCOME_DRAFT_ARGV_MAX]
    return ''


def _outcome_draft_invocation(command: str) -> str:
    """The cct / python -m clacoto invocation segment of a shell command (env/cd prefixes dropped)."""
    for segment in re.split(r'&&|\|\||[;|]', command):
        segment = segment.strip()
        if not segment:
            continue
        match = re.search(r'\bpython3?\s+-m\s+(?:clacoto\.|tool_)', segment)
        if match:
            return segment[match.start():]
        match = re.search(r'\bcct\s+\S', segment)
        if match:
            return segment[match.start():]
    return ''


def _outcome_draft_look(actions: list, root) -> list:
    """The paths read inside the window (Read/Glob/Grep), repo-relative, at most three."""
    out: list = []
    for _t, name, tool_input in actions:
        if name not in OUTCOME_DRAFT_READ_TOOLS:
            continue
        path = str((tool_input or {}).get('file_path') or (tool_input or {}).get('path') or '')
        if not path:
            continue
        candidate = Path(path)
        if candidate.is_absolute():
            try:
                path = str(candidate.relative_to(Path(root)))
            except ValueError:
                continue
        if path not in out:
            out.append(path)
        if len(out) >= OUTCOME_LOOK_MAX:
            break
    return out


def _outcome_draft_skip(root, intent: str, query: str) -> tuple:
    """Dismiss a draft: mark it seen (never shown again) without trusting it — the `skip` answer.

    The Stop gate offers `skip` for a draft the solver cannot confirm; skipping marks it shown so the
    gate stays silent on it afterwards, and writes no trusted record. No draft — a harmless no-op.
    """
    try:
        with outcome_store_lock(root, intent):
            state = outcome_store_local_load(root, intent)
            if state is None:
                return True, f'Nothing to skip for "{query}" — no draft to dismiss.'
            state['shown'] = True
            outcome_store_local_save(root, intent, state)
    except OSError:
        return False, 'the local store could not be locked or written'
    return True, f'Draft skipped (marked seen, not trusted): "{query}".'


def _outcome_draft_show_line(state: dict) -> str:
    """One show line: the draft summary and the exact, copyable --note command."""
    import shlex
    query = str(state.get('query') or '')
    record = state.get('record') or {}
    kind = record.get('kind') or '?'
    phrase = str(record.get('outcome') or '')[:80]
    shown = query if len(query) <= 60 else query[:59] + '…'
    note = f'Outcome: {phrase}' if phrase else 'Outcome: ...'
    command = f'cct find --note {shlex.quote(query)} {shlex.quote(note)}'
    return f'Memory draft (unconfirmed): "{shown}" → {kind}. Confirm: {command}'


def _outcome_draft_sig(record) -> str:
    """The pattern signature of a record (the query keys excluded — they grow, the pattern repeats)."""
    data = OutcomeRecord.from_dict(record).to_dict()
    data.pop('queries', None)
    return hashlib.sha1(json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16]


def _outcome_draft_journal(kind: str, intent: str, query: str, record: dict) -> None:
    """One memory lifecycle event to the unified journal — failure-soft, never throws."""
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    clacoto_journal_append(kind, {'intent': intent, 'query': query,
                                  'outcome_kind': record.get('kind', ''),
                                  'outcome': record.get('outcome', '')})
