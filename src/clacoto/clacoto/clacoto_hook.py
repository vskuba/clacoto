"""
The hook dispatcher: one process per event, the checks of that event inside one parsed stdin.

    echo '<event json>' | PYTHONPATH=src:. python3 -m clacoto.clacoto.clacoto_hook UserPromptSubmit
    echo '<event json>' | PYTHONPATH=src:. python3 -m clacoto.clacoto.clacoto_hook 'PostToolUse:Write|Edit|MultiEdit'

This is the core side of the hook pattern (`docs/rule/pattern_hook.md`): `hooks/hook.sh` and its
launcher reach this module with the **event target** as the argument — `Event` or
`Event:matcher` for one row, `every:Event` for the whole event with all add-ons, the form that
stands in `hooks/hooks.json` (`clacoto_hook_event`). One interpreter start,
one stdin read, one JSON object on stdout — instead of a list of commands whose processes
each parse the same pipe and each answer separately.

## The records are the only registration

The core's checks are `HOOKS` in `clacoto.hook_.hook` — one `HookRecord` per `(name, event)`,
discovered through the `clacoto.hooks` entry point like every package's. The two dict tables
below are **derived** from it for the readers that still want the dict shape:

* `CLACOTO_HOOK_CHECKS` — every check: its file, module, entry function, the tools it answers
  for, its kind and its time budget.
* `CLACOTO_HOOK_EVENTS` — `(event, matcher) → the checks of the event, in their order`.

⚠ The matcher of an event lives **only** in `CLACOTO_HOOK_EVENTS`: `hooks/hooks.json` is
generated from it, `project_setup` writes its settings entries from it, `deploy_hooks` checks
the wiring against it, `code_lint` counts registered files through it. A row here is a
migration: adding a row wires the event, removing one hands it back to the group route.
M3 moved the last of the routes — every hook event the layer registers answers from this
module, and the old group dispatcher (`src/clacoto/hook_/claude_hook/claude_hook_dispatch.py`) is gone
with its `pre-write`/`pre-bash`/`post-bash` arguments.

The tables are **parameters**, not constants: `clacoto_hook_run` and the public entry
`clacoto_hook_main(argv, checks=..., events=...)` run the caller's tables through this very
loop, defaulting to the globals below. An extension's own dispatcher module passes its own
`CLACOTO_<NAME>_HOOK_CHECKS`/`_EVENTS` and answers with one merged JSON under the same
contract — the base names no extension (`docs/guide/hook_dispatcher.md`).

## Three kinds of checks

| kind | may | skipped? |
|------|-----|----------|
| `gate` | deny/block the call | after the first deny — a stopped call has no second audience |
| `record` | nothing — writes a journal or a snapshot | **never**: bookkeeping must not depend on the luck of another check (`tool_usage`) |
| `show` | speak (context, `systemMessage`) | when the event's budget is spent, or after a deny — an explanation is not worth the turn when the call is already stopped |

Order: records and gates run in the table's order, shows last — a show speaks about what the
checks before it decided, not about half of them. **The first deny wins**: gates and shows
after it do not run, but *records registered before it have already run, and records after it
still run* — their side effects are the event's bookkeeping, they are cheap, and losing them
would silently corrupt the journals. `deny` from a later check is ignored, as is the second one.

One check may wear a different kind at a different event — `kind_by_event` in its entry says
where.

Records are also the only checks cut off by the wall clock: a record never has the right to
delay the tool it watches, so a record past `CLACOTO_HOOK_RECORD_CAP_MS` is interrupted, its
answer dropped, one line said in `stderr`. Gates keep waiting — a deny is worth the wait.

## The per-check contract

* its valve is checked **before its module is imported** (`claude_hook_policy_off`, the command
  form included) — a released check costs nothing, not even an import;
* its own stumble is one line in `stderr`, the event goes on — as in any hook, a broken check
  must not silence the others, and must not forbid anything;
* its time is measured; the answer is merged into one JSON (see below). The same numbers land
  in the unified event journal as one `hook.timing` event **by default** (the append costs a
  hundredth of a millisecond, the wall time is unchanged); `CLACOTO_HOOK_TIMING=0` turns the
  event off — except when a record check is cut by the ceiling and its answer dropped: that
  loss always leaves its `hook.timing` record; with `CLACOTO_HOOK_TIMING=1` one `stderr` line
  lists the per-check milliseconds and the total as well.
* a check of the `gate` kind that **decided** — denied, allowed, asked, or was released by
  its valve — is journaled as one `gate.decision` event here, in the dispatcher, which is
  the one place seeing every check's raw answer: name, verdict, target (`key` — a written
  path or a command's first token, never a command body or a prompt), valve used. A silent
  pass is not a decision and writes nothing; the gate's reason text never rides along.

## One merged JSON object per call

One process, so one answer: `additionalContext` pieces joined with `\n`, `systemMessage`
pieces joined with `\n`, the first deny/block reason kept. The output keeps **one form** —
event-specific fields go inside `hookSpecificOutput` with `hookEventName`: a flat
`additionalContext` next to a `hookSpecificOutput` in the same session makes each drop the
other's context (anthropics/claude-code#31658), so this module never emits the flat form.
`PreToolUse` carries its decision as `permissionDecision` inside `hookSpecificOutput`;
`UserPromptSubmit`, `PostToolUse` and `Stop` keep the top-level `decision`/`reason` the docs
make current for those events. Of a check's decision only **deny** is carried: an `allow` of its
own would answer the human's permission prompt, and that prompt is not a check's to waive —
the same check run as its own hook answers nothing there either. The exit code is always `0`:
every decision rides in the JSON,
and a dispatcher that crashed itself exits `0` in silence — the session is never broken by it.

## The direction rule

The core may import tools; universal tools never import the core. The checks live on the
`src/clacoto/hook_/claude_hook` floor, which is core where it stands (`code_deps`), so the floor is
importable from here; the floor imports the core, never the other way at module top. Heavy
floor imports go inside the run, the module top is stdlib only — `project_setup` and
`deploy_hooks` read these tables without dragging the hook floors in.

Search: one dispatcher process per event, checks table events matcher, hook answer merge one JSON,
extension own tables public entry
Documentation: clacoto_hook

    PYTHONPATH=src:. python3 -m clacoto.clacoto.clacoto_hook                    # the tables
"""
import contextlib
import importlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path



# The event target of the launcher argument: `Event`, or `Event:matcher`.
CLACOTO_HOOK_TARGET_RE = re.compile(r'^(?P<event>[A-Za-z]+)(?::(?P<matcher>[^:]*))?$')

# Events that carry a tool call: only they are filtered by the check's `tools`.
CLACOTO_HOOK_TOOL_EVENTS = ('PreToolUse', 'PostToolUse')

# The env of the dispatcher's timing. Unset — the `hook.timing` journal event is written
# anyway (measured at a hundredth of a millisecond per append, the wall time unchanged);
# `0` — off entirely, the journal event included — except a record check cut by the wall-time
# ceiling: a dropped answer always leaves its `hook.timing` record, so the loss is never
# silent; any other value — the same numbers additionally print one `stderr` line. The
# journal's own kill switches keep governing the write (`TOOL_USAGE_OFF`, the pytest guard).
CLACOTO_HOOK_TIMING_ENV = 'CLACOTO_HOOK_TIMING'

# A leading `NAME=value` assignment of a command line: the journal key of a Bash decision
# is the command word, the assignments before it are not the command.
_CLACOTO_HOOK_JOURNAL_ASSIGN = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=\S*\s+')

# The wall-time ceiling of one record check, in ms, and the env that declares it: a record says
# something *about* the call that already happened, so a slow one must not make the agent wait —
# past the ceiling it is stopped, its answer dropped, and the line says so. `0` — no ceiling.
# A gate is not cut: its answer is the reason the call may not go, waiting is its job.
CLACOTO_HOOK_RECORD_CAP_ENV = 'CLACOTO_HOOK_RECORD_CAP_MS'
CLACOTO_HOOK_RECORD_CAP_MS = 500

# Where a cancel-once gate remembers it already cancelled this session's call: the second
# attempt passes silently, and only this state lets the dispatcher tell "the second try" from
# an ordinary silent pass — without it the converted fraction has no numerator.
CLACOTO_HOOK_CANCEL_FILE = 'CLACOTO_HOOK_CANCEL_FILE'
CLACOTO_HOOK_CANCEL_KEEP = 200



def clacoto_hook_parse_target(arg: str):
    """The event target `Event[:matcher]` as `(event, matcher)`; a foreign argument — None.

    Search: dispatcher target parse, Event:matcher argument split

    Returns:
        tuple|None: ('UserPromptSubmit', '') for `UserPromptSubmit`,
            ('PostToolUse', 'Write|Edit|MultiEdit') for the argument with a matcher.
    """
    match = CLACOTO_HOOK_TARGET_RE.match(str(arg or ''))
    if not match or (match.group('event') or '').lower() in ('pre-write', 'pre-bash', 'post-bash'):
        return None
    return match.group('event'), (match.group('matcher') or '')


def clacoto_hook_is_target(arg: str) -> bool:
    """Whether a wiring argument names this dispatcher: a registered `(event, matcher)` row.

    It tells a dispatcher event target (`Stop`, `PostToolUse:Write|Edit|MultiEdit`) from a
    group name or a hook path by membership in `CLACOTO_HOOK_EVENTS`. The hooks.json readers
    consult that table directly today; this is the string-in-hand predicate the test exercises.

    Search: dispatcher event target wiring argument check
    """
    parsed = clacoto_hook_parse_target(arg)
    return bool(parsed and parsed in CLACOTO_HOOK_EVENTS)


def clacoto_hook_target_checks(arg: str) -> tuple:
    """The check names of a wiring argument's event target, in the table's order; none — ().

    Search: dispatcher target expand check files
    """
    parsed = clacoto_hook_parse_target(arg)
    return CLACOTO_HOOK_EVENTS.get(parsed, ()) if parsed else ()


def clacoto_hook_target_names(events: dict = None) -> tuple:
    """The wiring strings of every migrated event — `Event` or `Event:matcher`.

    Args:
        events: the wiring table to name; None — the module's `CLACOTO_HOOK_EVENTS`.

    Search: migrated events list hooks.json generation
    """
    events = CLACOTO_HOOK_EVENTS if events is None else events
    return tuple(f'{event}:{matcher}' if matcher else event
                 for event, matcher in events)


def clacoto_hook_answer_merge(event: str, answers: list) -> dict:
    """The one answer object of one dispatcher call, out of the answers of its checks.

    One output form: event-specific fields ride inside `hookSpecificOutput` with
    `hookEventName` (a flat `additionalContext` and a `hookSpecificOutput` in one session
    drop each other — anthropics/claude-code#31658), `systemMessage` stays top-level, and
    the first stop keeps its reason: `permissionDecision: deny` inside `hookSpecificOutput`
    for `PreToolUse`, top-level `decision: block` for the events whose docs keep the
    top-level form (`UserPromptSubmit`, `PostToolUse`, `Stop`).

    Args:
        event: the event name the answers belong to.
        answers: the check answers, in the order the checks ran.

    Returns:
        dict: the merged object; {} — nothing to say.
        Search: hook answers merge one JSON, hookSpecificOutput one form, first deny wins

    The first deny wins: a later deny or block is dropped with its reason.
    """
    context, messages, said = [], [], ''
    updated = {}

    for answer in answers or []:
        if not isinstance(answer, dict):
            continue
        specific = answer.get('hookSpecificOutput')
        specific = specific if isinstance(specific, dict) else {}
        for piece in (specific.get('additionalContext'), answer.get('additionalContext')):
            if piece:
                context.append(str(piece))
        is_stop = (answer.get('permissionDecision') == 'deny'
                   or answer.get('decision') == 'block')
        if answer.get('systemMessage') and not (is_stop and said):
            messages.append(str(answer['systemMessage']))
        updated_input = specific.get('updatedInput') or answer.get('updatedInput')
        if isinstance(updated_input, dict):
            updated.update(updated_input)
        if not said and is_stop:
            said = str(answer.get('permissionDecisionReason') or answer.get('reason') or '')

    out: dict = {}
    specific: dict = {}
    if event == 'PreToolUse':
        if said:
            specific['permissionDecision'] = 'deny'
            specific['permissionDecisionReason'] = said
        elif updated:
            specific['updatedInput'] = updated
    elif said:
        out['decision'] = 'block'
        out['reason'] = said
    if context:
        specific['additionalContext'] = '\n'.join(context)
    if specific:
        specific = {'hookEventName': event, **specific}
        out['hookSpecificOutput'] = specific
    if messages:
        out['systemMessage'] = '\n'.join(messages)
    return out


def clacoto_hook_run(event: str, matcher: str, data: dict,
                     checks: dict = None, events: dict = None) -> dict:
    """The checks of `(event, matcher)` over one parsed event; the merged answer, no printing.

    The contract of the loop — order, the kinds' skipping, valves before import, crash
    isolation, timing — is described in the module docstring; nothing here prints or exits,
    `clacoto_hook_main` turns the returned dict into one JSON on stdout and the codes.

    Args:
        event: the event name from the target argument (and checked against `data`).
        matcher: the matcher from the table; '' — the event without a tool filter.
        data: the parsed hook input.
        checks: the checks table to run — an extension's own; None — the module's
            `CLACOTO_HOOK_CHECKS`, so the base's behaviour is exactly the tables above.
        events: the `(event, matcher) → checks` wiring to read the row from; None —
            the module's `CLACOTO_HOOK_EVENTS`.

    Returns:
        dict: {'answer': the merged object, 'ran': [check names that spoke],
               'timings': {check: ms}, 'skipped': {check: why},
               'budget_ms': ..., 'total_ms': ...}.
        Search: dispatcher run checks order skip budget crash, extension own tables parameterized

    An event whose name disagrees with the target passes in silence: the row is a wiring
    statement, and a wrong stdin means the wiring is not about this call.
    """
    checks = CLACOTO_HOOK_CHECKS if checks is None else checks
    events = CLACOTO_HOOK_EVENTS if events is None else events
    began = time.monotonic()
    ran, timings, skipped, answers = [], {}, {}, []

    if str((data or {}).get('hook_event_name') or event) != event:
        return {'answer': {}, 'ran': ran, 'timings': timings, 'skipped': skipped,
                'budget_ms': 0.0, 'total_ms': (time.monotonic() - began) * 1000}

    row = tuple(events.get((event, matcher), ()))
    pairs = [(name, checks[name]) for name in row if name in checks]
    absent = [one for one in row if one not in checks]
    if absent:
        # Registry drift: the wiring outlives the installed version — a registered name with
        # no entry fell out of the run in silence (`test_sandbox` judged no event for days,
        # journal recon 2026-12-18). One stderr line names the gap; the run goes on without it.
        print('clacoto hook dispatcher: ' + ', '.join(absent)
              + f' registered for {event}{":" + matcher if matcher else ""} but missing from'
                ' the installed checks — not run; update the plugin or re-run'
                ' `cct setup --claude-hooks`',
              file=sys.stderr)
    budget_ms = sum(float(entry.get('budget_ms') or 0) for _, entry in pairs)
    gate_off = _clacoto_hook_policy_off()
    wanted = _clacoto_hook_wanted()
    denied = ''

    for name, entry in pairs:                           # records and gates, the table's order
        kind = _clacoto_hook_kind(entry, event)
        if kind == 'show':
            continue
        if denied and kind != 'record':                 # gate: a stopped call has no audience
            skipped.setdefault(name, 'the event is already stopped')
            continue                                  # record: never skipped, it runs anyway
        answer, why, ms = _clacoto_hook_check_one(entry, event, kind, data, gate_off, wanted)
        timings[name] = ms
        if why:
            skipped.setdefault(name, why)

        _clacoto_hook_journal_decision(name, entry, event, kind, data, answer, why)

        if not answer:                                # {} — silent; None — its own crash, logged
            _clacoto_hook_widget_add(name, entry, event, answer)  # a record hook staged a line
            if answer is None or not answer.get('systemMessage'):
                continue
        answers.append(answer)
        ran.append(name)
        stopped = answer.get('permissionDecision') == 'deny' or answer.get('decision') == 'block'
        _clacoto_hook_widget_record(name, entry, event, answer, allowed=not denied)
        if stopped and not denied:            # asked before the record: a hidden block of a Stop loses its `decision`
            denied = 'the event is already stopped'

    budget_spent = (time.monotonic() - began) * 1000 > budget_ms

    for name, entry in pairs:                                       # shows, table order, last
        kind = _clacoto_hook_kind(entry, event)
        if kind != 'show':
            continue
        if denied or budget_spent:            # an explanation is not worth the turn now
            skipped.setdefault(name, denied or 'the event budget is spent')
            continue
        answer, why, ms = _clacoto_hook_check_one(entry, event, kind, data, gate_off, wanted)
        timings[name] = ms
        if why:
            skipped.setdefault(name, why)

        _clacoto_hook_journal_decision(name, entry, event, kind, data, answer, why)

        if not answer:
            _clacoto_hook_widget_add(name, entry, event, answer)  # a record hook staged a line
            if answer is None or not answer.get('systemMessage'):
                continue
        answers.append(answer)
        ran.append(name)
        _clacoto_hook_widget_record(name, entry, event, answer, allowed=True)

    return {'answer': clacoto_hook_answer_merge(event, answers), 'ran': ran,
            'timings': timings, 'skipped': skipped, 'budget_ms': budget_ms,
            'total_ms': (time.monotonic() - began) * 1000}


class ClacotoHookCut(BaseException):
    """The cut itself, raised into the check that outlived its ceiling.

    A `BaseException` on purpose: a check wrapped in `except Exception` must not swallow its
    own stop — that is exactly the check the ceiling exists for.
    """


@contextlib.contextmanager
def clacoto_hook_ceiling(cap_ms: int):
    """The wall-time ceiling of the block: past `cap_ms` the block is stopped, here and now.

    Search: stop a hook check over its time, wall time ceiling with an alarm.

    SIGALRM of the main thread — a hook is one process of one thread, so the alarm lands exactly
    where the time is spent. No SIGALRM, another thread, the ceiling off — the block simply
    runs: a ceiling that cannot be armed must not cost a check its answer. Ceilings nest: the
    inner one never outlasts the outer, and the outer gets its remaining time back.
    """
    def _cut(signum, frame):                          # noqa: ARG001 — the signal carries no reason
        raise ClacotoHookCut(f'over {cap_ms} ms')

    armed, outer, began = False, 0.0, time.monotonic()
    if cap_ms > 0 and hasattr(signal, 'SIGALRM') and hasattr(signal, 'setitimer'):
        try:
            previous = signal.signal(signal.SIGALRM, _cut)
            outer = signal.getitimer(signal.ITIMER_REAL)[0]
            signal.setitimer(signal.ITIMER_REAL, min(cap_ms / 1000.0, outer or cap_ms / 1000.0))
            armed = True
        except (ValueError, OSError, RuntimeError):
            armed = False                             # not the main thread — no ceiling here
    try:
        yield
    finally:
        if armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
            if outer:
                signal.setitimer(signal.ITIMER_REAL, max(0.001, outer - (time.monotonic() - began)))


def clacoto_hook_report(label: str, data: dict, outcome: dict) -> None:
    """The timing of one run: the `stderr` line on request, the journal event by default.

    Search: hook timing line, write hook timing to the journal.

    `CLACOTO_HOOK_TIMING=0` turns both off — except a dropped answer: the cut must leave a record.
    """
    timing = str(os.environ.get(CLACOTO_HOOK_TIMING_ENV) or '').strip()
    if timing and timing != '0':
        parts = ' '.join(f'{name}={ms:.0f}' for name, ms in sorted((outcome.get('timings') or {}).items()))
        print(f'clacoto_hook {label}: {parts} total={outcome.get("total_ms") or 0:.0f} '
              f'budget={outcome.get("budget_ms") or 0:.0f} ms', file=sys.stderr)
    if timing != '0' or _clacoto_hook_has_drop(outcome):
        _clacoto_hook_journal_timing(label, data, outcome)


def clacoto_hook_main(argv=None, checks: dict = None, events: dict = None,
                      target_env: str = '', timeouts: dict = None) -> int:
    """The CLI: `clacoto_hook <Event>[:<matcher>]`, the hook JSON on stdin. Always a silent 0.

    A row of the table prints its one merged JSON on stdout; an unknown target, unparsable
    input, a check that crashed, this module's own crash — all of them exit `0`: the
    dispatcher has no right to break the session (every check's crash is the single
    exception: one line in `stderr`, the event goes on).

    This is the **one public entry an extension calls from its own module**: pass the
    extension's argv and its own `checks`/`events` tables and the same loop answers for the
    extension's table — one dispatcher process per event, the base's behaviour untouched
    when the tables stay None (`docs/guide/hook_dispatcher.md`). An extension whose
    wiring cannot bake the event into the command line names it through `target_env`, and
    says how long its rows may take through `timeouts`.

    Search: dispatcher cli main exit code stdin one json, extension public entry own tables

    Args:
        argv: the arguments; None — this process's `sys.argv[1:]`.
        checks: the checks table to run; None — the module's `CLACOTO_HOOK_CHECKS`.
        events: the wiring to answer from; None — the module's `CLACOTO_HOOK_EVENTS`.
        target_env: the name of the env var holding the target string when argv carries no
            argument — and with no env value either, the payload's own event picks the row.
            Omitted — the behaviour is exactly what it was without this parameter.
        timeouts: `{(event, matcher): seconds}` — the wall the extension's wiring gives the
            row; the budget the timing line and the journal show is then the smaller of the
            table's budget and that wait. Omitted — exactly the old behaviour.
    """
    raw = list(sys.argv[1:] if argv is None else argv)
    args = [one for one in raw if not one.startswith('-')]
    if '-h' in raw or (not args and not target_env):
        print('usage: clacoto_hook <' + '|'.join(sorted(clacoto_hook_target_names(events)))
              + '>  — the event JSON on stdin', file=sys.stderr)
        return 0
    target = args[0] if args else (os.environ.get(target_env) or '').strip()
    try:
        if checks is None and target.startswith('every:'):
            return _clacoto_hook_main_every(target, raw)
        if target:
            parsed = clacoto_hook_parse_target(target)
            if not parsed:
                return 0                                              # not our target — silent pass
            try:
                data = json.loads(sys.stdin.buffer.read().decode('utf-8', 'replace') or '{}')
            except (ValueError, TypeError):
                return 0                                              # a broken pipe is not a suspicion
            if not isinstance(data, dict):
                return 0
            if (target_env or timeouts is not None) and parsed not in (
                    CLACOTO_HOOK_EVENTS if events is None else events):
                return 0                              # another extension's row — silent pass
        else:
            # No target string anywhere: the extension's wiring fired blind, the payload
            # says which of its rows this call belongs to.
            try:
                data = json.loads(sys.stdin.buffer.read().decode('utf-8', 'replace') or '{}')
            except (ValueError, TypeError):
                return 0                                              # a broken pipe is not a suspicion
            if not isinstance(data, dict):
                return 0
            parsed = _clacoto_hook_target_from_payload(data, events)
            if not parsed:
                return 0                                 # no row for this event — silent pass
        label = target or (f'{parsed[0]}:{parsed[1]}' if parsed[1] else parsed[0])
        outcome = clacoto_hook_run(*parsed, data, checks=checks, events=events)
        budget_ms = outcome['budget_ms']
        wait = (timeouts or {}).get(parsed)
        if wait is not None:
            budget_ms = min(budget_ms, float(wait) * 1000)
        spoken = outcome if budget_ms == outcome['budget_ms'] else {**outcome, 'budget_ms': budget_ms}
        clacoto_hook_report(label, data, spoken)
        if outcome['answer']:
            print(json.dumps(outcome['answer'], ensure_ascii=False))
        return 0
    except Exception:                                             # noqa: BLE001 — the session stands
        return 0                                                  # ⚠ silent on purpose, per the design


# ————— internals —————
# The floor helpers come at call time, not at import: `project_setup` and `deploy_hooks`
# import these tables on their own startup.

def _clacoto_hook_load_hooks() -> list:
    """The core's `HOOKS` records — importable, and by file path when run by path.

    Search: load core hook records, HOOKS from clacoto.hook_.hook
    """
    if __package__ in (None, ''):
        src_root = str(Path(__file__).resolve().parents[2])
        if src_root not in sys.path:
            sys.path.insert(0, src_root)
    from clacoto.hook_.hook import HOOKS
    return HOOKS


def _clacoto_hook_checks_from_hooks(hooks: list) -> dict:
    """The legacy `CLACOTO_HOOK_CHECKS` dict shape, derived from the records.

    One entry per check name, in first-seen order: `file` from the record's module,
    `tools` the union of its records' tools, `kind` the most common kind of its records
    with `kind_by_event` for the rest, `budget_ms`/`cancel_once`/`valve`/`asks`/`follow`
    the first record's (identical across a check's records).

    Search: derive checks table from hook records, CLACOTO_HOOK_CHECKS from HOOKS
    """
    out, grouped = {}, {}
    for record in hooks:
        grouped.setdefault(record.name, []).append(record)
    for name, records in grouped.items():
        module, _, func = str(records[0].run).partition(':')
        kinds = [one.kind for one in records]
        base = max(dict.fromkeys(kinds), key=kinds.count)
        entry = {'file': 'src/' + module.replace('.', '/') + '.py',
                 'module': module, 'func': func,
                 'tools': tuple(dict.fromkeys(one for record in records for one in record.tools)),
                 'kind': base, 'budget_ms': records[0].budget_ms}
        if len(set(kinds)) > 1:
            entry['kind_by_event'] = {}
            for one in records:
                if one.kind != base:
                    for event in one.events:
                        entry['kind_by_event'][event] = one.kind
        if any(one.cancel_once for one in records):
            entry['cancel_once'] = True
        for field in ('valve', 'asks', 'follow'):
            value = next((getattr(one, field) for one in records if getattr(one, field)), '')
            if value:
                entry[field] = value
        entry['does'] = next((str(getattr(one, 'does', '') or '') for one in records
                              if getattr(one, 'does', '')), '')
        entry['widget_on'] = any(bool(getattr(one, 'widget_on', False)) for one in records)
        entry['badges'] = any(bool(getattr(one, 'badges', ())) for one in records)
        out[name] = entry
    return out


def _clacoto_hook_events_from_hooks(hooks: list) -> dict:
    """The legacy `CLACOTO_HOOK_EVENTS` wiring, derived by grouping records on (event, tools).

    Records keep their order: the first record of a (event, tools) group opens the row,
    later records of the same group append their names. An empty `tools` is the row
    without a tool filter; otherwise the matcher is its tools joined with `|`.

    Search: derive events wiring from hook records, CLACOTO_HOOK_EVENTS from HOOKS
    """
    out = {}
    for record in hooks:
        for event in record.events:
            key = (event, '|'.join(record.tools))
            names = out.setdefault(key, [])
            if record.name not in names:
                names.append(record.name)
    return {key: tuple(names) for key, names in out.items()}


# The checks below are derived from `HOOKS` (clacoto.hook_.hook) — one source, no second
# hand-written table. `file` is the registration string the wiring checks against, derived
# from the record's module; `tools` are the tools the check answers for (empty — any tool,
# and every non-tool event); `kind`: gate | record | show, and `kind_by_event` — the events
# where the check wears another kind. `cancel_once`: the gate's deny is the one cancel of its
# episode (the next attempt passes) — the journal names such a deny `cancel_once`, a plain
# stop stays `deny`. `asks` + `follow`: what the gate asks the agent to DO after a deny, and
# how the report measures it was followed (owner 20.12, the Hooks funnel — data bug 7):
# `follow` is 'search' (a search inside the funnel window answers the ask), 'retry' (the
# same action passes after the ask was honoured) or the token of the tool the gate redirects
# to (a run of it, rc 0). An undeclared follow means the ask has no measurable answer — the
# page says so, never 0 %. Budgets mirror the `HOOK` cards; `valve` mirrors the card's valve.


def _clacoto_hook_main_every(target: str, raw: list) -> int:
    """`every:<Event>`: the checks of the core and of every add-on, one JSON on stdout."""
    from clacoto.clacoto.clacoto_hook_event import (clacoto_hook_event_run,            # noqa: PLC0415
                                                    clacoto_hook_event_target)
    data = json.loads(sys.stdin.buffer.read().decode('utf-8', 'replace') or '{}')
    project = next((one.partition('=')[2] for one in raw if one.startswith('--project=')), '')
    answer = clacoto_hook_event_run(clacoto_hook_event_target(target), data, project)
    if answer:
        print(json.dumps(answer, ensure_ascii=False))
    return 0


def _clacoto_hook_target_from_payload(data: dict, events: dict = None):
    """The row a payload names for itself: the event by name, a tool by the matcher.

    Search: hook payload target row match, derive dispatcher target from event json

    Returns:
        tuple|None: the `(event, matcher)` whose event is the payload's `hook_event_name`
            and whose matcher admits the payload's tool — an empty matcher matches any
            tool, a tool row needs the tool among its `|` alternatives; None — no row fits.
    """
    events = CLACOTO_HOOK_EVENTS if events is None else events
    name = str((data or {}).get('hook_event_name') or '')
    tool = str((data or {}).get('tool_name') or '')
    for event, matcher in events:
        if event != name:
            continue
        if not matcher or (tool and tool in matcher.split('|')):
            return event, matcher
    return None


def _clacoto_hook_policy_off():
    """The floor's valve reader, or None where the floor is unreachable (a wheel install)."""
    try:
        from clacoto.hook_.claude_hook.claude_hook_policy import claude_hook_policy_off      # noqa: PLC0415
        return claude_hook_policy_off
    except ImportError:
        return None


def _clacoto_hook_valve_names(valve):
    """Both spellings of a valve, new first — via the floor's policy, or a prefix swap alone."""
    try:
        from clacoto.hook_.claude_hook.claude_hook_policy import claude_hook_policy_valve_names  # noqa: PLC0415
        return claude_hook_policy_valve_names(valve)
    except ImportError:
        text = str(valve or '')
        if text.startswith('CLAUDE_HOOK_'):
            return (text, 'CLAUDE_GATE_' + text[len('CLAUDE_HOOK_'):])
        if text.startswith('CLAUDE_GATE_'):
            return ('CLAUDE_HOOK_' + text[len('CLAUDE_GATE_'):], text)
        return (text,) if text else ()


def _clacoto_hook_wanted():
    """The floor's tool matcher, or None: without it the dispatcher trusts the event's matcher."""
    try:
        from clacoto.hook_.claude_hook.claude_hook import claude_hook_wanted                  # noqa: PLC0415
        return claude_hook_wanted
    except ImportError:
        return None


def _clacoto_hook_check_one(entry: dict, event: str, kind: str, data: dict, gate_off, wanted):
    """One check: valve, tool, import, call, timing — (answer|None, why, ms).

    `answer` {} means "ran, silent"; {} with a `why` — "skipped, the reason is this";
    None — the check stumbled or answered a wrong shape: its one `stderr` line is printed
    here, the event goes on. The valve is read before the module is imported, so a released
    check costs nothing, not even an import.

    `kind` decides whether the check waits for the call or is cut off: a record carries
    `CLACOTO_HOOK_RECORD_CAP_MS` of wall time, the rest run to their end.
    """
    began = time.monotonic()
    command = str(((data or {}).get('tool_input') or {}).get('command') or '')

    if entry.get('valve') and gate_off is not None and gate_off(entry['valve'], command=command):
        return {}, f'valve {entry["valve"]} is open', (time.monotonic() - began) * 1000

    if (event in CLACOTO_HOOK_TOOL_EVENTS and wanted is not None and entry.get('tools')
            and not wanted(data, entry['tools'])):
        return {}, 'not its tool', (time.monotonic() - began) * 1000

    cap_ms = _clacoto_hook_record_cap(kind)
    try:
        with clacoto_hook_ceiling(cap_ms):
            func = getattr(importlib.import_module(entry['module']), entry['func'])
            answer = func(data)
    except ClacotoHookCut:                                       # the record ran over its ceiling
        if not cap_ms:
            raise                                                 # the ceiling of the whole add-on
        ms = (time.monotonic() - began) * 1000
        print(f'clacoto hook {entry["func"]} ran over its {cap_ms} ms ceiling and was stopped, '
              f'the answer is dropped', file=sys.stderr)
        return {}, f'stopped over the {cap_ms} ms ceiling', ms
    except Exception as bad:                                      # noqa: BLE001 — the group goes on
        print(f'clacoto hook {entry["func"]} skipped due to its own breakage: {bad}',
              file=sys.stderr)
        return None, f'{type(bad).__name__}: {bad}', (time.monotonic() - began) * 1000

    if not isinstance(answer, dict):                              # a scalar answer is not the shape
        print(f'clacoto hook {entry["func"]} answered a {type(answer).__name__}, not an object '
              '— the answer is ignored', file=sys.stderr)
        return None, f'answered {type(answer).__name__}', (time.monotonic() - began) * 1000

    return answer, '', (time.monotonic() - began) * 1000


def _clacoto_hook_cancel_path():
    """The pending-cancel state file: `CLACOTO_HOOK_CANCEL_FILE` or the cache home."""
    from pathlib import Path
    named = str(os.environ.get(CLACOTO_HOOK_CANCEL_FILE) or '').strip()
    return Path(named) if named else Path.home() / '.cache' / 'clacoto' / 'hook_cancel_once.json'


def _clacoto_hook_cancel_read() -> dict:
    """The pending cancels by `session\\0hook\\0key` → epoch; `{}` when absent or unreadable."""
    try:
        return json.loads(_clacoto_hook_cancel_path().read_text(encoding='utf-8')) \
            if _clacoto_hook_cancel_path().is_file() else {}
    except (OSError, ValueError):
        return {}


def _clacoto_hook_cancel_write(state: dict) -> None:
    """Persist the pending cancels, newest first and capped — the state is a hint, not a log."""
    try:
        path = _clacoto_hook_cancel_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        trimmed = dict(sorted(state.items(), key=lambda one: -one[1])[:CLACOTO_HOOK_CANCEL_KEEP])
        path.write_text(json.dumps(trimmed), encoding='utf-8')
    except OSError:
        pass


def _clacoto_hook_cancel_mark(name: str, data: dict) -> str:
    """One call of one hook in one session: the written path, or the digest of the whole command.

    The journal key of a command is its first word, so two different `git` commands share it; a
    second try is the SAME command again. The digest keeps the command itself out of the file.
    """
    import hashlib
    tool_input = (data or {}).get('tool_input')
    command = str(tool_input.get('command') or '') if isinstance(tool_input, dict) else ''
    target = hashlib.sha256(command.encode('utf-8', 'replace')).hexdigest() if command \
        else _clacoto_hook_journal_key(data)
    return f"{str((data or {}).get('session_id') or '')}\x00{name}\x00{target}"


def _clacoto_hook_cancel_spend(mark: str) -> bool:
    """Whether this call was cancelled before; the memory of it is used up by the answer."""
    state = _clacoto_hook_cancel_read()
    if mark not in state:
        return False
    del state[mark]
    _clacoto_hook_cancel_write(state)
    return True


def _clacoto_hook_journal_decision(name: str, entry: dict, event: str, kind: str,
                                   data: dict, answer, why: str) -> None:
    """One `hook.decision` journal event beside the merged answer — the verdict, never the body.

    The dispatcher is the one place that sees every check's raw answer, so the journaling
    lives here instead of in each hook. What lands: the check's name, the verdict
    (`deny`; `cancel_once` for a row whose deny is the one cancel of the episode; `allow`;
    `ask`; `second_try` for the silent pass that follows a `cancel_once` on the same call),
    the event, the decision target (`key`: a written path, or a command reduced to
    its first token — never a prompt, never the rest of a command), and the valve that
    released the gate, if a valve decided. A silent pass on a gate that never cancelled
    writes nothing — the absence of a decision; a check's own crash is on `stderr`. The
    gate's reason text never rides along: the reason a call stopped is readable from the
    gate by name.

    Failure-soft and import-lazy: the common no-decision path stays a few dict reads.
    """
    if kind != 'gate':                                      # records and shows speak, not decide
        return

    verdict, valve = '', ''
    if answer is None:                                      # the check broke — not a verdict
        return
    if answer:
        specific = answer.get('hookSpecificOutput')
        specific = specific if isinstance(specific, dict) else {}
        decision = str(answer.get('permissionDecision') or specific.get('permissionDecision') or '')
        if answer.get('permissionDecision') == 'deny' or answer.get('decision') == 'block':
            verdict = 'cancel_once' if entry.get('cancel_once') else 'deny'
        elif decision in ('allow', 'ask'):
            verdict = decision
            if decision == 'allow' and entry.get('valve') and any(
                    one in str(answer) for one in _clacoto_hook_valve_names(entry['valve'])):
                names = _clacoto_hook_valve_names(entry['valve'])
                valve = names[0] if names else str(entry['valve'])   # the answer names its own release
    elif why.startswith('valve '):                          # the valve decided in the gate's place
        names = _clacoto_hook_valve_names(entry.get('valve') or '')
        verdict, valve = 'allow', names[0] if names else str(entry.get('valve') or '')
    elif not why and entry.get('cancel_once'):
        # A silent pass: the second try of a call this gate already cancelled once — only
        # the pending state (written at the `cancel_once` below) tells it from a plain pass.
        if not _clacoto_hook_cancel_spend(_clacoto_hook_cancel_mark(name, data)):
            return
        verdict = 'second_try'
    else:
        return

    if verdict == 'cancel_once':
        state = _clacoto_hook_cancel_read()
        state[_clacoto_hook_cancel_mark(name, data)] = time.time()
        _clacoto_hook_cancel_write(state)
    elif verdict in ('deny', 'allow', 'ask') and entry.get('cancel_once'):
        _clacoto_hook_cancel_spend(_clacoto_hook_cancel_mark(name, data))

    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        clacoto_journal_append('hook.decision',
                               {'hook': name, 'verdict': verdict, 'event': event,
                                'key': _clacoto_hook_journal_key(data), 'valve_used': valve},
                               session=str((data or {}).get('session_id') or ''))
    except Exception:                                       # noqa: BLE001 — the journal must not break the event
        pass


def _clacoto_hook_has_drop(outcome: dict) -> bool:
    """Whether a record check was cut by the wall-time ceiling and its answer dropped.

    Search: record ceiling dropped answer journal record

    The dispatcher already names the cut in `skipped` (`stopped over the N ms ceiling`) and
    prints it to stderr; this predicate makes the existing `hook.timing` journal record
    unconditional, so `CLACOTO_HOOK_TIMING=0` cannot turn a lost answer silent.
    """
    return any(str(why).startswith('stopped over the ') and 'ceiling' in str(why)
               for why in ((outcome or {}).get('skipped') or {}).values())


def _clacoto_hook_journal_key(data: dict) -> str:
    """What the decision was about: a written path, or a command's first token — its head only.

    `NAME=value` leading an assignment is stripped first (`FOO=1 git push` → `git`); the
    command contributes its first word and nothing else — no arguments, no bodies, no text
    the prompt carried. A tool with neither a path nor a command gives an empty key.
    """
    tool_input = (data or {}).get('tool_input')
    tool_input = tool_input if isinstance(tool_input, dict) else {}

    for field in ('file_path', 'notebook_path', 'path'):
        value = str(tool_input.get(field) or '')
        if value:
            return value

    head = str(tool_input.get('command') or '').lstrip()
    while True:
        cut = _CLACOTO_HOOK_JOURNAL_ASSIGN.match(head)
        if not cut:
            break
        head = head[cut.end():]

    return re.split(r'[\s;&|(<>]+', head, maxsplit=1)[0]


def _clacoto_hook_journal_timing(target: str, data: dict, outcome: dict) -> None:
    """The run's timings as one `hook.timing` event, the journaling half of the timing switch.

    What lands: the event target, the per-check milliseconds, the total and the event's
    budget, and who was skipped with why — the record-cap cuts among them. On by default
    (a measured hundredth of a millisecond per append, the wall time unchanged);
    `CLACOTO_HOOK_TIMING=0` turns the event off — except a dropped answer, which always
    leaves this record; the `stderr` line stays the opt-in half of the flag. The journal's
    own kill switches (`TOOL_USAGE_OFF`, the pytest guard) keep governing the write.
    """
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        clacoto_journal_append(
            'hook.timing',
            {'event': str(target),
             'timings': {str(one): round(float(ms), 1)
                         for one, ms in (outcome.get('timings') or {}).items()},
             'total_ms': round(float(outcome.get('total_ms') or 0.0), 1),
             'budget_ms': round(float(outcome.get('budget_ms') or 0.0), 1),
             'skipped': {str(one): str(why) for one, why in (outcome.get('skipped') or {}).items()}},
            session=str((data or {}).get('session_id') or ''))
    except Exception:                                       # noqa: BLE001 — timings must not break the event
        pass


def _clacoto_hook_kind(entry: dict, event: str) -> str:
    """The kind of the check at this event: `kind_by_event` wins over the check's own `kind`."""
    return (entry.get('kind_by_event') or {}).get(event) or entry.get('kind') or ''


def _clacoto_hook_record_cap(kind: str) -> int:
    """The wall-time ceiling of this check in ms: the declared one for a record, 0 — no ceiling.

    `CLACOTO_HOOK_RECORD_CAP_MS` = `0` turns the ceiling off; a value that is not a number is
    read as the default — a typo in the env must not leave the tool call at the mercy of a
    check that hangs.
    """
    if kind != 'record':
        return 0
    raw = str(os.environ.get(CLACOTO_HOOK_RECORD_CAP_ENV) or '').strip()
    try:
        return max(0, int(float(raw)))
    except ValueError:
        return CLACOTO_HOOK_RECORD_CAP_MS


def _clacoto_hook_widget_record(name: str, entry: dict, event: str, answer, allowed: bool) -> None:
    """Record the human text this check really emitted (one bounded local entry); never raises.

    `allowed` False — a later answer whose deny reason the merge drops: only its
    `systemMessage` (which the merge always carries) is recorded. `additionalContext` never
    lands here — it is the agent's, not a terminal line. A supported block with a reason
    in the off list is shortened here, before the merge, and its full plain text goes
    first into the event's `additionalContext`; the short line is what gets recorded.
    """
    try:
        from clacoto.clacoto import clacoto_hook_widgets as _widgets
        if _clacoto_hook_widget_short_block(name, entry, event, answer, allowed):
            _clacoto_hook_widget_retitle(name, entry, answer)
            _widgets.clacoto_hook_widgets_record(
                str(entry.get('module') or ''),
                [{'field': 'reason', 'text': str(answer['reason'])}] if answer.get('reason') else [],
                event=event, check=str(name),
                agent=_widgets.clacoto_hook_widgets_agent_fields(answer, event))
            return
        _clacoto_hook_widget_add(name, entry, event, answer)
        _clacoto_hook_widget_rebadge(name, entry, event, answer)
        _clacoto_hook_widget_retitle(name, entry, answer)
        texts = _widgets.clacoto_hook_widgets_human_texts(answer)
        if not allowed:
            texts = [one for one in texts if one.get('field') == 'systemMessage']
        if any(one.get('field') == 'systemMessage' for one in texts) \
                and (_clacoto_hook_widget_off(name, entry, answer)
                     or _clacoto_hook_widget_outcome_off(name, entry, event, answer)):
            # The person-only channel goes out of the answer itself (the merge runs after
            # this record), so the agent keeps every field that serves it — and the hidden
            # message is not recorded as printed.
            answer.pop('systemMessage', None)
            texts = [one for one in texts if one.get('field') != 'systemMessage']
        # The agent's texts come last, from the answer as it stands after every change
        # above — and ride even when the person sees nothing, so a hidden widget still
        # records what the agent got. An answer with neither text writes nothing.
        agent = _widgets.clacoto_hook_widgets_agent_fields(answer, event)
        if texts or agent:
            _widgets.clacoto_hook_widgets_record(str(entry.get('module') or ''), texts,
                                                 event=event, check=str(name), agent=agent)
    except Exception:                                       # noqa: BLE001 — the widget never breaks the event
        pass


def _clacoto_hook_widget_short_block(name: str, entry: dict, event: str, answer,
                                     allowed: bool) -> bool:
    """Give one supported block of a hidden widget its quiet form in place; True when it was changed.

    Only `Stop`, `SubagentStop` and `PostToolUse` deliver `additionalContext` to the agent
    together with the block. That context keeps the agent's own full text once, or the full
    reason colour-free when the answer brings none.
    `Stop` and `SubagentStop`: the context alone continues the turn, and Claude Code prints it as one
    gray message, so `decision` and `reason` go away — with them it prints a second, yellow one.
    `PostToolUse`: `reason` keeps the look's header or the plain first sentence, at most 100 characters.
    A failure, a hook outside the off list, or a block the merge drops stays byte for byte.
    """
    if not allowed or event not in ('Stop', 'SubagentStop', 'PostToolUse') \
            or not isinstance(answer, dict) or answer.get('decision') != 'block' \
            or not str(answer.get('reason') or ''):
        return False
    if not _clacoto_hook_widget_off(name, entry, answer):
        return False
    from clacoto.clacoto import clacoto_hook_widgets as _widgets
    reason = str(answer.get('reason') or '')
    specific = answer.get('hookSpecificOutput')
    if not isinstance(specific, dict):
        specific = {}
        answer['hookSpecificOutput'] = specific
    # The common answer brings the agent's whole text beside the look: then the look is not repeated to the agent.
    full = _widgets._clacoto_hook_widgets_plain_reason(str(answer.pop('additionalContext', '') or '') or reason)
    existing = str(specific.get('additionalContext') or '')
    specific['hookEventName'] = event
    specific['additionalContext'] = full + ('\n' + existing if existing and existing != full else '')
    answer.pop('systemMessage', None)
    if event == 'PostToolUse':
        answer['reason'] = _widgets._clacoto_hook_widgets_short_reason(reason)
    else:
        answer.pop('reason')
        answer.pop('decision')
    return True

def _clacoto_hook_widget_is_on(name: str, entry: dict) -> bool:
    """Whether the hook's message is shown — the one rule, through `clacoto_hook_widget_on`."""
    from clacoto.clacoto import clacoto_hook_widgets as _widgets
    package = str(entry.get('module') or '').split('.')[0].replace('_', '-')
    return _widgets.clacoto_hook_widget_on(package, name, bool(entry.get('widget_on')))


def _clacoto_hook_widget_off(name: str, entry: dict, answer) -> bool:
    """Whether the on/off rule takes this hook's person text out of its answer.

    A failure message always stays: the staged variant or the `[BROKEN]` mark in the
    person text or the reason says the hook broke.
    """
    from clacoto.clacoto import clacoto_hook_widgets as _widgets
    if _clacoto_hook_widget_is_on(name, entry):
        return False
    text = str(answer.get('systemMessage') or '') if isinstance(answer, dict) else ''
    reason = str(answer.get('reason') or '') if isinstance(answer, dict) else ''
    if '[BROKEN]' in text or '[BROKEN]' in reason:
        return False
    pending = _widgets._CLACOTO_HOOK_WIDGETS_PENDING.get(str(entry.get('module') or ''), {})
    return str(pending.get('variant') or '') != 'failure'


def _clacoto_hook_widget_first_sentence(text: str) -> str:
    """The first sentence of plain text, one line, at most 100 characters.

    The "what happened" line of a `show` hook's agent text and of a `gate`'s reason:
    no change in the hook itself, the dispatcher reads what it already said.
    """
    import re
    plain = ' '.join(str(text or '').split())
    end = re.search(r'[.!?](?:\s|$)', plain)
    sentence = (plain[:end.end()] if end else plain).strip()
    if len(sentence) <= 100:
        return sentence
    cut = sentence[:99].rsplit(' ', 1)[0].rstrip(' ,;:—-(')
    return cut + '…'


def _clacoto_hook_widget_happened(name: str, entry: dict, event: str, answer, kind: str) -> str:
    """The one line of what happened now, by the hook's kind; '' when nothing happened.

    A `show` hook's line is the first sentence of the plain text it gives the agent;
    a `gate`'s is the first sentence of its reason (a reason opening with the hook's
    own look header has its own look and says nothing here); a `record` hook's line
    is the one it staged itself. Nothing told, nothing staged — ''.
    """
    from clacoto.clacoto import clacoto_hook_widgets as _widgets
    if kind == 'record':
        return _widgets._clacoto_hook_widget_happened_take(str(entry.get('module') or ''))
    specific = answer.get('hookSpecificOutput') if isinstance(answer, dict) else None
    specific = specific if isinstance(specific, dict) else {}
    if kind == 'show':
        text = str(specific.get('additionalContext') or answer.get('additionalContext') or '')
        return _clacoto_hook_widget_first_sentence(text) if text else ''
    if kind == 'gate':
        reason = str(answer.get('permissionDecisionReason') or specific.get('permissionDecisionReason')
                     or answer.get('reason') or '')
        if not reason:
            return ''
        first = _widgets._clacoto_hook_widgets_plain_reason(reason.split('\n', 1)[0])
        if _widgets._CLACOTO_HOOK_WIDGETS_LOOK_HEADER.match(first):
            return ''
        return _clacoto_hook_widget_first_sentence(
            _widgets._clacoto_hook_widgets_plain_reason(reason))
    return ''


def _clacoto_hook_widget_add(name: str, entry: dict, event: str, answer) -> bool:
    """Give a `systemMessage` to a hook without one, when its common widget is on.

    Only when the widget is on and there is a line of what happened. The widget
    modules are imported here, only on this path: a widget off costs nothing. The
    agent's fields stay byte for byte — only `systemMessage` is set.
    """
    if not isinstance(answer, dict) or answer.get('systemMessage'):
        return False
    if _clacoto_hook_widget_outcome_off(name, entry, event, answer):
        return False
    happened = _clacoto_hook_widget_happened(
        name, entry, event, answer, _clacoto_hook_kind(entry, event))
    if not happened or not _clacoto_hook_widget_is_on(name, entry):
        return False
    from clacoto.hook_.hook_widget import hook_widget_common              # noqa: PLC0415
    from clacoto.widget_.widget_terminal import widget_terminal          # noqa: PLC0415
    answer['systemMessage'] = widget_terminal(hook_widget_common(
        name, _clacoto_hook_kind(entry, event), str(entry.get('does') or ''), happened,
        event=event, answer=answer))
    return True


def _clacoto_hook_widget_rebadge(name: str, entry: dict, event: str, answer) -> None:
    """Put the badge in force on a hook's own drawn message; the agent's fields stay.

    The word and colour come from `hook_event_badge` on the answer's outcome.
    Hooks with their own badges (`badges=` on the record) and the `BROKEN`
    message keep theirs. Only the drawn text itself is rebadged — `reason`
    and `permissionDecisionReason` move with it only when they hold that very
    text; any other field is byte for byte.
    """
    if not isinstance(answer, dict) or not event or entry.get('badges'):
        return
    if event == 'UserPromptSubmit' and not answer.get('systemMessage'):
        return          # a block of the prompt is how a hook answers a command of the person: its own word stays
    message = _clacoto_hook_widget_message(answer)
    if not message:
        return
    try:
        from clacoto.hook_.hook_event import hook_event_badge, hook_event_outcome  # noqa: PLC0415
        from clacoto.widget_.widget_terminal import widget_terminal_rebadge  # noqa: PLC0415
    except ImportError:                                               # noqa: PLC0415
        return
    try:
        badge = hook_event_badge(event, hook_event_outcome(event, answer))
    except Exception:                                       # noqa: BLE001 — the settings never break a hook
        return
    new = widget_terminal_rebadge(message, badge['word'], badge['colour'])
    if new == message:
        return
    _clacoto_hook_widget_message_put(answer, message, new)


def _clacoto_hook_widget_message(answer: dict) -> str:
    """The drawn message the person reads; '' when there is none or it says `BROKEN`.

    `systemMessage`, or — a Stop block has no other channel — a `reason` drawn in the look
    of a hook message. A plain reason is the agent's text and is never taken for one.
    """
    from clacoto.clacoto import clacoto_hook_widgets as _widgets
    message = str(answer.get('systemMessage') or '')
    if not message:
        reason = str(answer.get('reason') or '')
        first = _widgets._clacoto_hook_widgets_plain_reason(reason.split('\n', 1)[0])
        message = reason if _widgets._CLACOTO_HOOK_WIDGETS_LOOK_HEADER.match(first) else ''
    return '' if '[BROKEN]' in message else message


def _clacoto_hook_widget_message_put(answer: dict, message: str, new: str) -> None:
    """Put the changed message into every field that holds the very same text."""
    specific = answer.get('hookSpecificOutput')
    for holder in (answer, specific if isinstance(specific, dict) else {}):
        for field in ('systemMessage', 'reason', 'permissionDecisionReason'):
            if holder.get(field) == message:
                holder[field] = new


def _clacoto_hook_widget_retitle(name: str, entry: dict, answer) -> None:
    """Put the name (`hooks.titles`) and its colour (`hooks.title_colours`) the owner chose on the message the person reads.

    That is `systemMessage`, or the block `reason` when there is none; a field that holds
    the very same text moves with it. A `BROKEN` message keeps the real name of the hook.
    """
    if not isinstance(answer, dict):
        return
    message = _clacoto_hook_widget_message(answer)
    if not message:
        return
    try:
        from clacoto.hook_.hook_title import hook_title, hook_title_colour  # noqa: PLC0415
        from clacoto.widget_.widget_terminal import widget_terminal_retitle  # noqa: PLC0415
        package = str(entry.get('module') or '').split('.')[0].replace('_', '-')
        hook = package + '/' + str(name or '')
        new = widget_terminal_retitle(message, hook_title(hook), hook_title_colour(hook))
    except Exception:                                       # noqa: BLE001 — the settings never break a hook
        return
    if new != message:
        _clacoto_hook_widget_message_put(answer, message, new)


def _clacoto_hook_widget_outcome_off(name: str, entry: dict, event: str, answer) -> bool:
    """Whether `hooks.outcomes_off` takes this hook's outcome out of its answer."""
    if not isinstance(answer, dict) or not event:
        return False
    try:
        from clacoto.hook_.hook_event import hook_event_outcome, hook_event_outcome_is_off
        package = str(entry.get('module') or '').split('.')[0].replace('_', '-')
        return hook_event_outcome_is_off(package + '/' + str(name or ''), str(event),
                                         hook_event_outcome(str(event), answer))
    except Exception:                                       # noqa: BLE001 — the settings never break a hook
        return False


if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    _layer_root = str(Path(__file__).resolve().parents[3])
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, _layer_root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_layer_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    os.environ.setdefault('CLACOTO_PATH_ROOT', _layer_root)  # the base root around the installed tools
    import clacoto_tools.path  # noqa: F401,E402  — the tools bootstrap; the floors are explicit

def _clacoto_hook_tables_build() -> None:
    """Build `CLACOTO_HOOK_CHECKS` and `CLACOTO_HOOK_EVENTS` from `HOOKS`, on first use.

    Search: build dispatcher tables lazily, derived CLACOTO_HOOK_CHECKS CLACOTO_HOOK_EVENTS
    """
    if 'CLACOTO_HOOK_CHECKS' in globals():
        return
    records = _clacoto_hook_load_hooks()
    globals()['CLACOTO_HOOK_CHECKS'] = _clacoto_hook_checks_from_hooks(records)
    # The wiring: (event, matcher) → the checks of the event, in order, derived from
    # `HOOKS` by grouping its records on (event, tools) — a row is a migrated event;
    # everything hooks.json writes for these events is generated from here. An empty
    # matcher is the event without a tool filter. The order inside the rows is the
    # order of `HOOKS` — records and gates run in that order, and the Stop row keeps
    # `loop` first (the audit of 2026-12-21: a slow sibling must never starve the
    # creation hook).
    globals()['CLACOTO_HOOK_EVENTS'] = _clacoto_hook_events_from_hooks(records)

_clacoto_hook_tables_build()
if __name__ == '__main__':
    sys.exit(clacoto_hook_main())
