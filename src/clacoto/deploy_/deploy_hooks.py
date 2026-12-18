"""
The live check of the hook wiring: every registered hook is run, on a made-up event, three times.

    python -m clacoto.deploy_.deploy_hooks            # the checkout is the current directory
    python -m clacoto.deploy_.deploy_hooks /path/to/plugin

## ⚠⚠ Why this check exists when a suite and a smoke exist

The suite imports hook modules and calls functions — it never asks whether the wiring still
points at them. The wiring is a JSON file, and a JSON file is edited by hand, by a rename, by a
`git mv`: `hooks.json` says «run this file at this event», the file says «I am a `PostToolUse`
hook», and nothing in the repository compared the two sentences until now. Two such breaks are
invisible to every other check: a registered path that no longer exists (the hook quietly stops
guarding anything), and a hook moved to another event while `hooks.json` stayed (it runs where
its answer means nothing). Both look like a working agent.

The smoke already runs `hooks/hook.sh` for two events — the launcher, once. This check is the
other half: the **whole registry**, one process per registered hook, the same way `hook.sh`
would call it (`python <file>`, the event on stdin), plus the static side — the registry against
the files, in both directions.

## What it answers

| Question | Finding |
|----------|---------|
| Is every registered path a real file? | `stop` — the wiring points at nothing, the check it names guards no call |
| Is every hook file of the tree registered? | `look` — a hook nobody calls does nothing; it is debt, not a broken deploy |
| Does the `HOOK` card name the event the wiring calls it at? | `stop` — the hook answers at an event its author did not write |
| Do the registered files carry a `HOOK` card at all? | one `look` for the lot — with no card nothing times them |
| Does the hook answer on a plausible event? | `stop` on a traceback, on exit code `1`, on an answer that is not JSON |
| Does it answer in time? | `look` when the measured median passes `budget_ms`; a `stop` needs the overrun to be the hook's own: the fastest of five cold runs also past twice the budget, on a machine whose load per CPU is under `DEPLOY_HOOKS_LOAD_PER_CPU` — the number is always named, next to the reason it is not standing |
| Is the budget itself honest? | `look` when the budget is more than 5x the measured median — such a budget waves a 2-3x regression through |

A gate that stops the made-up event exits `2` and is **not** a finding — it worked. A `show` that
exits `2` is one: a show has nothing to stop.

## How it runs

One temporary directory plays the whole world: it is the event's `cwd`, the `HOME` the hooks write
to, and the place the transcript lies. Nothing of the checked run reaches the real `HOME` — the
same contract `hooks/claude_hook/claude_hook_files_test.py` holds the suite to. The environment is
the smoke's clean one (`deploy_smoke_env_clean`: no `PYTHONPATH`, no `CLACOTO_*`, no session ids,
the probe mark on), with `PYTHONPATH` set to the checkout, as `hook.sh` sets it. Events are made
from the matcher, so a hook registered on `Write|Edit` is handed a `Write`. The sample never names
a tool that reaches the network. Every hook is run three cold times and the everyday number is their
**median** — one process start is the weather of the moment, three starts are a measurement; a single
slow sample therefore never passes the budget line, the median swallows it. The `stop` line asks the
machine and the hook once more before it stands (it measured wrong on 2026-12-18, with two test suites
running beside it): past twice the budget the 1-minute load per CPU is read first — a busy machine owns
the seconds, the finding degrades to a `look` naming the load, and no further start is spent — and only
on a quiet machine the hook gets two more cold runs, five in all, and the stop stands on the **fastest**
of them: a hook that once made it under twice its budget proved it is not a broken deploy, while a hook
slow by nature is slow in every run and stops anyway. The median is what the card's `budget_ms` is
measured against in both directions (a hook over its budget, a budget over five times the hook). The
extra starts are paid only by a hook already past the stop line, so a healthy check costs what it cost;
the whole check still lives in 60 seconds, like the smoke, and a hook left without time is a note, not
a finding. A verdict held by a timing line is never cached by the deploy gate — a retry after a false
hold re-measures instead of re-reading the same line (`DEPLOY_HOOKS_TIMING_STOP_RE`,
`hooks/claude_hook/gate/claude_hook_gate_deploy.py`).

A registered command may name a dispatcher rather than a hook file: an event target (`Stop`,
`PostToolUse:Write|Edit|MultiEdit`) expands through the tables of the core dispatcher — the
checks behind the argument are the ones run against samples, and the timing is measured
per dispatcher process, as the agent pays for it: one line, not one per check.

Search: check the hook wiring before a layer push; run every registered hook live; hooks.json
against the hook files; is a hook registered and missing.
"""
import ast
import json
import os
import re
import sys
import tempfile
import time

from pathlib import Path

from clacoto.code_.code_lint import code_lint_hook_card, code_lint_is_hook
from clacoto.deploy_.deploy_smoke import deploy_smoke_env_clean, deploy_smoke_probe
from clacoto.file_.file_walk import file_walk

# The check name and the two strictness levels — the shape the precheck findings use.
DEPLOY_HOOKS_CHECK = 'hooks'
DEPLOY_HOOKS_STOP = 'stop'
DEPLOY_HOOKS_LOOK = 'look'

# Where the wiring is written, relative to a repository root — the same place for the layer and
# for a plugin, which is the point: the check does not care whose hooks it reads.
DEPLOY_HOOKS_REGISTRY = ('hooks', 'hooks.json')
# The group names of the retired group route: a registry that still carries one runs nothing
# behind it. Same list the launcher passes in silence (`claude_plugin_launcher`).
DEPLOY_HOOKS_RETIRED_GROUPS = ('pre-write', 'pre-bash', 'post-bash')
# The core dispatcher module: its tables are the registration of every event, read through
# `ast` — a registry argument like `Stop` names the dispatcher.
DEPLOY_HOOKS_CORE_DISPATCH = ('src', 'clacoto', 'clacoto', 'clacoto_hook.py')
DEPLOY_HOOKS_TARGET_RE = re.compile(r'^[A-Za-z]+(?::[^:]*)?$')
# `hook.sh` arguments that are not hooks: the launcher routes them itself (`claude_plugin_hook.py`).
DEPLOY_HOOKS_LAUNCH_ARGS = ('session',)

# The whole check, seconds — the same promise the smoke makes (`DEPLOY_SMOKE_BUDGET`).
DEPLOY_HOOKS_BUDGET = 60.0
# A hook with no card in it: how long the check waits for it before it calls that a hang.
DEPLOY_HOOKS_TIMEOUT_FLOOR = 5.0
# How many times one hook is run: the everyday number is the median of these — one start is the
# weather of the moment, three starts are a measurement.
DEPLOY_HOOKS_RUNS = 3

# How many times more a hook already past the stop line is run before the stop is declared: the
# decision then stands on the fastest of five cold runs, not on three samples of one moment. The
# extra starts cost nothing on a healthy check — they are paid only where a stop is being made.
DEPLOY_HOOKS_CONFIRM = 2

# The load average (1 minute) per CPU under which a timing `stop` may stand: above it the machine
# carries more runnable-or-blocked work than three quarters of its cores can chew at any moment,
# and a slow cold start there measures the machine, not the hook — the finding names the load and
# drops to a `look`. A quiet desk sits at 0.1-0.3; a machine running test suites climbs past 0.5
# (the false stop of 2026-12-18 was measured under a load average of ~11).
DEPLOY_HOOKS_LOAD_PER_CPU = 0.75

# The line of a timing `stop`, as the deploy report prints it: the deploy gate recognizes such a
# verdict by this very pattern and keeps it out of the verdict cache — timing is the one number
# the machine of the moment can lie about (`claude_hook_gate_deploy`, "The verdict cache").
DEPLOY_HOOKS_TIMING_STOP_RE = re.compile(r'^\s*stop\b.*\btook \d+ ms against its card', re.M)
# Past these shares of `budget_ms` come the two findings: a slow hook, a hook that is not coming back.
DEPLOY_HOOKS_SLOW = 1.0
DEPLOY_HOOKS_HANG = 2.0
# The other direction: a budget past this share of the measured median waves through a 2-3x
# slowdown — the ruler is too loose to be a check.
DEPLOY_HOOKS_LOOSE = 5.0

# The exit codes a hook may answer with, and the one a block answers with (`claude_hook.md`).
DEPLOY_HOOKS_CODES = (0, 2)
DEPLOY_HOOKS_BLOCK = 2
DEPLOY_HOOKS_TRACEBACK = 'Traceback (most recent call last)'
DEPLOY_HOOKS_STDERR_LINES = 4

# The session the made-up events carry: `deploy-hooks` in every journal line the run leaves in
# the temporary `HOME`, so a leftover from the check is recognizable as one.
DEPLOY_HOOKS_SESSION = 'deploy-hooks-probe'

# What a made-up `tool_input` holds per tool: the shape the hook parses, with nothing in it that
# a hook could take seriously — no network tool, no real path, no command that changes anything.
DEPLOY_HOOKS_TOOLS = {
    'Bash': {'command': 'ls'},
    'Read': {'file_path': '{spot}/note.md'},
    'Write': {'file_path': '{spot}/note.md', 'content': 'a line\n'},
    'Edit': {'file_path': '{spot}/note.md', 'old_string': 'a', 'new_string': 'b'},
    'MultiEdit': {'file_path': '{spot}/note.md',
                  'edits': [{'old_string': 'a', 'new_string': 'b'}]},
    'NotebookEdit': {'notebook_path': '{spot}/note.ipynb', 'new_source': 'a line'},
    'Grep': {'pattern': 'a line', 'path': '{spot}'},
    'Glob': {'pattern': '*.md', 'path': '{spot}'},
    'Task': {'prompt': 'the deploy check', 'subagent_type': 'general-purpose'},
    'AskUserQuestion': {'questions': [{'question': 'Which one?', 'header': 'Check',
                                       'options': [{'label': 'one'}, {'label': 'two'}],
                                       'multiSelect': False}]},
    'TodoWrite': {'todos': []},
}

# The lines the made-up transcript holds — enough for a hook that tails it to find a turn.
DEPLOY_HOOKS_TRANSCRIPT = (
    {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text',
                                                              'text': 'the deploy check'}]}},
    {'type': 'assistant', 'message': {'role': 'assistant',
                                      'content': [{'type': 'text', 'text': 'done'}]}},
)


def deploy_hooks(root='.') -> list:
    """The hook wiring of `root`, checked live — findings in the precheck shape.

    Search: check the hook wiring; live check of hooks.json; every registered hook run once.

    Args:
        root: a repository with `hooks/hooks.json` — the layer, or any Claude Code plugin.

    Returns:
        list[dict]: entries `{check, level, where, what}`; an entry with an empty `level` is a
        note about the check itself («no hooks.json», «the budget is spent»).

    ⚠ The registry is the truth about what runs; the `HOOK` card is the truth about what the file
    means. The check believes both and says where they disagree.

    ⚠ A hook's own exception is not the check's exception: a broken hook is one finding, not a
    crashed check. Every hook runs in its own process, and whatever it answers — an exit code, a
    traceback, silence — is a result to report.
    """
    base = Path(root).resolve()
    registry = base.joinpath(*DEPLOY_HOOKS_REGISTRY)

    if not registry.is_file():
        return [_note(f'no {"/".join(registry.parts[-2:])} — skipped')]

    out = []
    wiring, bad = _registry_of(registry)

    if bad:
        return [_note(f'the registry does not read: {bad}')]

    dispatch = _dispatcher_of(base)
    wired: dict = {}
    targets: dict = {}

    for one in wiring:
        for rel, note in _of_argument(one, dispatch):
            if note:
                out.append(note)
                continue
            wired.setdefault(rel, []).append((one['event'], one['matcher']))
        if one['arg'] in dispatch:
            # The dispatcher answers for this argument itself — its process is timed as one.
            targets[one['arg']] = (one['event'], one['matcher'])

    on_disk = {str(one.relative_to(base)).replace(os.sep, '/') for one in _hook_files(base)}
    out += _wiring_findings(wired, on_disk, base)

    started = time.monotonic()
    quiet = []
    # ⚠⚠ The made-up world is one directory for the whole run: every hook of the repository is
    # asked about the same non-project, under the same temporary `HOME`. Per-hook directories would
    # let a hook that writes into `cwd` hide behind another hook's leftovers.
    with tempfile.TemporaryDirectory(prefix='deploy-hooks-') as tmp:
        spot = Path(tmp)
        env = _env_of(base, spot)
        _world_of(spot)

        for rel in sorted(wired):
            if not (base / rel).is_file():
                continue                          # already reported — the file is not there to run

            left = DEPLOY_HOOKS_BUDGET - (time.monotonic() - started)
            if left <= 0:
                out.append(_note(f'time budget spent — {rel} and the rest not run'))
                break

            card = code_lint_hook_card(base / rel)
            if not card:
                quiet.append(rel)

            budget = float(card.get('budget_ms') or 0)
            ceiling = max(DEPLOY_HOOKS_TIMEOUT_FLOOR, DEPLOY_HOOKS_HANG * budget / 1000)
            event, matcher = wired[rel][0]
            argv = [sys.executable, str(base / rel)]
            kind = 'gate' if '_gate_' in Path(rel).stem else 'show'
            run = _cold_run(rel, argv, spot, env, event, matcher, started, ceiling)
            samples, broken = [], False

            for _ in range(DEPLOY_HOOKS_RUNS):
                result, took_ms = run()
                if result is None:
                    break                                 # the note belongs to the next hook

                wrong = _answer_of(rel, result, event, kind, ceiling)

                if wrong:
                    out += wrong
                    broken = True
                    break                                 # it dies the same way on every run

                samples.append(took_ms)

            if not broken:
                out += _timing_of(rel, event, budget, samples, run)

        # The dispatcher processes, one per registered target: the checks above ran alone, this
        # loop asks the merged process — its cost is the sum of its checks' budgets, one line.
        core = base.joinpath(*DEPLOY_HOOKS_CORE_DISPATCH)
        for arg in sorted(targets):
            left = DEPLOY_HOOKS_BUDGET - (time.monotonic() - started)
            if left <= 0:
                out.append(_note(f'time budget spent — dispatcher `{arg}` not run'))
                break
            if not core.is_file():
                out.append(_stop(arg, 'the core dispatcher module is not there — the target runs nowhere'))
                continue

            row = dispatch.get(arg) or {}
            budget = float(row.get('budget_ms') or 0)
            ceiling = max(DEPLOY_HOOKS_TIMEOUT_FLOOR, DEPLOY_HOOKS_HANG * budget / 1000)
            event, matcher = targets[arg]
            run = _cold_run(f'{core.name} {arg}', [sys.executable, str(core), arg],
                            spot, env, event, matcher, started, ceiling)
            samples, broken = [], False

            for _ in range(DEPLOY_HOOKS_RUNS):
                result, took_ms = run()
                if result is None:
                    break                                 # the note belongs to the next target

                wrong = _dispatcher_answer_of(arg, result, event, ceiling)

                if wrong:
                    out += wrong
                    broken = True
                    break                                 # it dies the same way on every run

                samples.append(took_ms)

            if not broken:
                out += _timing_of(arg, event, budget, samples, run)

    if quiet:
        out.append(_look('', f'{len(quiet)} registered hook files carry no HOOK card — '
                             'nothing times them and no card says which event they mean'))

    return out


def _main() -> int:
    """The CLI over the check: `python -m clacoto.deploy_.deploy_hooks [root]` — exit 1 on a `stop`."""
    import argparse                                             # noqa: PLC0415
    from clacoto.deploy_.deploy_precheck import (               # noqa: PLC0415
        deploy_precheck_format, deploy_precheck_stopped)

    parser = argparse.ArgumentParser(prog='deploy_hooks',
                                     description='Live check of the hook wiring.')
    parser.add_argument('root', nargs='?', default='.', help='the repository with hooks/hooks.json')
    args = parser.parse_args()

    found = deploy_hooks(args.root)
    print(deploy_precheck_format(found))
    return 1 if deploy_precheck_stopped(found) else 0


# ————— internals —————

def _stop(where: str, what: str) -> dict:
    """A finding that holds the deploy."""
    return {'check': DEPLOY_HOOKS_CHECK, 'level': DEPLOY_HOOKS_STOP, 'where': where, 'what': what}


def _look(where: str, what: str) -> dict:
    """A finding to look at: debt, not a broken deploy."""
    return {'check': DEPLOY_HOOKS_CHECK, 'level': DEPLOY_HOOKS_LOOK, 'where': where, 'what': what}


def _note(what: str) -> dict:
    """A message about the check itself, not a finding: `level` is empty on purpose."""
    return {'check': DEPLOY_HOOKS_CHECK, 'level': '', 'where': '', 'what': what}


def _tail(text: str, count=DEPLOY_HOOKS_STDERR_LINES) -> str:
    """The last non-empty lines of a stream — the finding names the error, not its history."""
    # ⚠ A traceback's caret lines are noise between the frames: kept, they push the error
    # itself out of the tail a finding shows.
    lines = [line for line in (text or '').splitlines()
             if line.strip() and set(line.strip()) - set('^~')]
    return ' / '.join(lines[-count:]) or '(no output)'


def _registry_of(registry: Path) -> tuple:
    """The wiring as rows — `(event, matcher, argument)` per registered command; then an error."""
    try:
        data = json.loads(registry.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as bad:
        return [], str(bad)

    out = []
    for event, groups in (data.get('hooks') or {}).items():
        for group in groups or []:
            for one in group.get('hooks') or []:
                for arg in one.get('args') or ['']:
                    out.append({'event': event, 'matcher': str(group.get('matcher') or ''),
                                'arg': str(arg)})

    return out, ''


def _dispatcher_of(base: Path) -> dict:
    """The core dispatcher's wiring: target `Event[:matcher]` → its checks' files, kinds, budgets.

    Read through `ast`, not imported: registration is data, and the check must not hand its trust
    (nor its interpreter) to the module under check.

    Search: core dispatcher tables, event target registration, CLACOTO_HOOK_EVENTS
    """
    spot = base.joinpath(*DEPLOY_HOOKS_CORE_DISPATCH)
    if not spot.is_file():
        return {}

    try:
        tree = ast.parse(spot.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return {}

    tables = {}
    for one in tree.body:
        names = ([t.id for t in one.targets if isinstance(t, ast.Name)]
                 if isinstance(one, ast.Assign) else [])
        for name in names:
            tables[name] = one.value

    checks = tables.get('CLACOTO_HOOK_CHECKS')
    events = tables.get('CLACOTO_HOOK_EVENTS')

    if not (isinstance(checks, ast.Dict) and isinstance(events, ast.Dict)):
        return {}

    try:
        rows = {ast.literal_eval(key): ast.literal_eval(val)
                for key, val in zip(checks.keys, checks.values)}
    except ValueError:
        return {}

    out = {}
    for key, val in zip(events.keys, events.values):
        try:
            event, matcher = ast.literal_eval(key)
            names = ast.literal_eval(val)
        except ValueError:
            continue
        entries = [rows[name] for name in names if isinstance(rows.get(name), dict)]
        if len(entries) != len(names):
            continue                          # a name the checks table does not know — said below
        out[f'{event}:{matcher}' if matcher else str(event)] = {
            'event': str(event), 'matcher': str(matcher),
            'files': [str(one.get('file') or '') for one in entries],
            'kinds': tuple(str((one.get('kind_by_event') or {}).get(event) or one.get('kind') or '')
                           for one in entries),
            'budget_ms': sum(float(one.get('budget_ms') or 0) for one in entries)}

    return out


def _of_argument(one: dict, dispatch: dict) -> list:
    """The hook files one registry argument stands for: `(path, None)` per file, or a finding."""
    arg = one['arg']

    if arg in DEPLOY_HOOKS_LAUNCH_ARGS:
        return []

    if arg in DEPLOY_HOOKS_RETIRED_GROUPS:
        return [('', _look(arg, 'a group of the retired dispatcher — nothing runs for it '
                                '(`cct setup --claude-hooks` rewrites the entry)'))]

    if arg in dispatch:
        # An event target of the core dispatcher: the table names the checks it runs.
        return [(rel, None) for rel in dispatch[arg]['files'] if rel] or [
            ('', _look(arg, 'an event target whose checks have no files — nothing runs for it'))]

    if not arg.endswith('.py'):
        why = ('the core dispatcher lists no such target' if DEPLOY_HOOKS_TARGET_RE.match(arg)
               else 'neither a dispatcher target nor a hook file')
        return [('', _look(arg, f'the argument is {why} (`{arg}`) — nothing in the registry '
                                f'names what runs'))]

    return [(arg, None)]


def _hook_files(base: Path) -> list:
    """The hook files of the tree: the wiring registers them or they carry a card; plumbing,
    helpers and tests left out. Absolute paths — the answer reads the repo's own `hooks.json`."""
    spot = base / DEPLOY_HOOKS_REGISTRY[0]
    return [one for one in file_walk(spot, ('.py',)) if code_lint_is_hook(one)]


def _wiring_findings(wired: dict, on_disk: set, base: Path) -> list:
    """The two directions of the wiring, and what the cards say about the events."""
    out = []

    for rel in sorted(wired):
        calls = ', '.join(sorted({f'{event} ({matcher or "no matcher"})'
                                  for event, matcher in wired[rel]}))
        if not (base / rel).is_file():
            out.append(_stop(rel, f'registered at {calls} — the file is not there'))
            continue

        card = code_lint_hook_card(base / rel)
        claim = str(card.get('event') or '')
        if claim and claim not in {event for event, _ in wired[rel]}:
            out.append(_stop(rel, f'its card says `{claim}`, the registry calls it at {calls} '
                                  '— the hook answers at an event its author did not write'))

    for rel in sorted(on_disk - set(wired)):
        card = code_lint_hook_card(base / rel)
        why = (f'its card says `{card["event"]}`, nothing registers it' if card.get('event')
               else 'it carries no card and nothing registers it')
        out.append(_look(rel, f'a hook file no registry calls — {why}'))

    return out


def _env_of(base: Path, spot: Path) -> dict:
    """What the hook process sees: the smoke's clean environment, the checkout on the path, a new `HOME`."""
    return deploy_smoke_env_clean({'PYTHONPATH': str(base), 'HOME': str(spot / 'home')})


def _tool_input_of(tool: str, spot: Path) -> dict:
    """The `tool_input` of a made-up call: the shape the hook parses, with nothing real inside."""
    return {key: (value.replace('{spot}', str(spot)) if isinstance(value, str) else value)
            for key, value in DEPLOY_HOOKS_TOOLS.get(tool, {}).items()}


def _world_of(spot: Path) -> None:
    """The world the made-up event speaks about: a transcript, a file to read, a directory to call home."""
    (spot / 'home').mkdir(parents=True, exist_ok=True)
    (spot / 'note.md').write_text('a line\n', encoding='utf-8')
    (spot / 'transcript.jsonl').write_text(
        '\n'.join(json.dumps(one, ensure_ascii=False) for one in DEPLOY_HOOKS_TRANSCRIPT) + '\n',
        encoding='utf-8')


def _event_of(event: str, matcher: str, spot: Path) -> dict:
    """The event a hook registered at `event` for `matcher` would be handed by Claude Code."""
    tools = [one for one in re.split(r'[^A-Za-z]+', matcher or '') if one]
    data = {'hook_event_name': event, 'session_id': DEPLOY_HOOKS_SESSION,
            'transcript_path': str(spot / 'transcript.jsonl'), 'cwd': str(spot),
            'permission_mode': 'default'}

    if tools:
        data['tool_name'] = tools[0]
        data['tool_input'] = _tool_input_of(tools[0], spot)

    if event in ('Stop', 'SubagentStop'):
        # ⚠ `stop_hook_active` on: the loop-breaker Claude Code sets when a Stop hook already
        # spoke. A hook that obeys it answers silently, which is what a timing run wants.
        data['stop_hook_active'] = True
    elif event == 'UserPromptSubmit':
        data['prompt'] = 'the deploy check'
    elif event == 'SessionStart':
        data['source'] = 'startup'
    elif event == 'SessionEnd':
        data['reason'] = 'other'
    elif event == 'Notification':
        data.update({'message': 'the deploy check', 'title': 'Check'})
    elif event == 'PreCompact':
        data.update({'trigger': 'manual', 'custom_instructions': ''})

    return data


def _answer_of(rel: str, result: dict, event: str, kind: str, ceiling: float) -> list:
    """What one run says about the hook being alive: nothing, or the one way it is broken."""
    where = f'{rel} @ {event}'

    if result['rc'] is None:
        why = (f'took longer than {ceiling:g} s' if result['timed_out'] else result['err'])
        return [_stop(where, f'{why} — the hook does not answer')]

    if DEPLOY_HOOKS_TRACEBACK in result['err']:
        return [_stop(where, f'raised on a {event} event: {_tail(result["err"])}')]

    if result['rc'] == DEPLOY_HOOKS_BLOCK and kind != 'gate':
        return [_stop(where, f'a {kind} hook exited {DEPLOY_HOOKS_BLOCK} — a {kind} has nothing '
                             f'to stop: {_tail(result["err"] or result["out"])}')]

    if result['rc'] not in DEPLOY_HOOKS_CODES:
        return [_stop(where, f'exited {result["rc"]}, the protocol allows 0 and 2: '
                             f'{_tail(result["err"])}')]

    said = (result['out'] or '').strip()
    if said:
        try:
            json.loads(said)
        except json.JSONDecodeError:
            return [_stop(where, f'answered to stdout what is not JSON: {_tail(said)}')]

    return []


def _dispatcher_answer_of(arg: str, result: dict, event: str, ceiling: float) -> list:
    """What one run of the merged dispatcher process says: the dispatcher always exits 0.

    A stop travels in JSON (`decision`/`permissionDecision`), never in the exit code — so the
    `2` a single-file gate answers with is, here, a broken wiring: the launcher sent the event
    somewhere else. A check of the row that broke on its own is one quiet stderr line by design,
    which is why only a traceback indicts the process.
    """
    where = f'{arg} @ {event}'

    if result['rc'] is None:
        why = (f'took longer than {ceiling:g} s' if result['timed_out'] else result['err'])
        return [_stop(where, f'{why} — the dispatcher does not answer')]

    if DEPLOY_HOOKS_TRACEBACK in result['err']:
        return [_stop(where, f'raised on a {event} event: {_tail(result["err"])}')]

    if result['rc'] != 0:
        return [_stop(where, f'exited {result["rc"]} — a dispatcher carries its answer in JSON, '
                             f'not in the code: {_tail(result["err"] or result["out"])}')]

    said = (result['out'] or '').strip()
    if said:
        try:
            answer = json.loads(said)
        except json.JSONDecodeError:
            return [_stop(where, f'answered to stdout what is not JSON: {_tail(said)}')]
        if not isinstance(answer, dict):
            return [_stop(where, f'answered a {type(answer).__name__}, the protocol wants one object')]

    return []


def _cold_run(name: str, argv, spot: Path, env: dict, event: str, matcher: str,
              started: float, ceiling: float):
    """The factory of the cold runs of one hook: every call of the answer starts the process again.

    One call answers `(probe, ms)` — the run and its wall-clock cost; `(None, 0.0)` once the
    seconds of the whole check are spent. The confirming runs are paid from the same
    `DEPLOY_HOOKS_BUDGET`, not from extra ones — which is how the check stays as long as it was.
    """
    def one_run():
        """One start of this hook, with the seconds the check still owns."""
        left = DEPLOY_HOOKS_BUDGET - (time.monotonic() - started)
        if left <= 0:
            return None, 0.0
        began = time.monotonic()
        result = deploy_smoke_probe(name, [str(one) for one in argv], spot, env=env,
                                    timeout=min(left, ceiling),
                                    stdin=json.dumps(_event_of(event, matcher, spot),
                                                     ensure_ascii=False))
        return result, (time.monotonic() - began) * 1000

    return one_run


def _timing_of(rel: str, event: str, budget: float, samples: list, again=None) -> list:
    """The runs against the card, in both directions: the hook over its budget, the budget over the hook.

    The everyday number is the **median** of the runs, not their best or their worst: one lucky
    start hides a hook that is usually late, one unlucky start calls a healthy hook slow — a
    single slow sample therefore never passes the budget line either, the median swallows it.
    The stop line asks the machine and the hook once more before it stands — see
    `_stop_material`; `again` is the factory of cold runs (`_cold_run`) it pays with. Every
    finding here carries a `timing` mark: the deploy gate keeps a verdict held by a timing
    `stop` out of its cache (`DEPLOY_HOOKS_TIMING_STOP_RE`). The measured time stands next to
    the budget in every finding — a ratio nobody can re-measure is not a finding.
    """
    if not samples or not budget:
        return []

    number = sorted(samples)[len(samples) // 2]
    where = f'{rel} @ {event}'

    if number > DEPLOY_HOOKS_HANG * budget:
        return _marked(_stop_material(where, number, budget, samples, again))

    if number > DEPLOY_HOOKS_SLOW * budget:
        return _marked([_look(where, f'took {number:.0f} ms against its card\'s {budget:.0f} ms — '
                                     f'{number / budget:.1f} of its budget')])

    if budget > DEPLOY_HOOKS_LOOSE * number:
        return _marked([_look(where, f'its card budgets {budget:.0f} ms against a measured median of '
                                     f'{number:.0f} ms — {budget / number:.1f} of it: budget too loose '
                                     'to detect regressions, take it to about twice the measurement '
                                     '(docs/hook_pattern.md)')])

    return []


def _stop_material(where: str, number: float, budget: float, samples: list, again) -> list:
    """The stop line is crossed: is the overrun the hook's, or the machine's?

    The machine first: above `DEPLOY_HOOKS_LOAD_PER_CPU` runnable-or-blocked tasks per CPU every
    process waits for a turn, and a timing measured there belongs to the machine — the finding
    drops to a `look` naming the load, the number still shown, never silenced, and no further
    start spent (on a busy machine they would all be busy: its reason is already named). Then
    the hook: `DEPLOY_HOOKS_CONFIRM` cold runs more, and the stop stands on the **fastest** of
    all of them. Why the fastest for the stop, where the median is the everyday number: the stop
    accuses the hook, and a hook that made it under twice its budget even once has proved it is
    not a broken deploy — exactly how the false hold of 2026-12-18 was unmasked, the same hook
    measured 30 to 100 ms once the suites beside it stopped; a hook slow by nature is slow in
    every one of the runs and is stopped just the same, with the median giving it a `look` on
    every deploy until then.
    """
    load = _load_per_cpu()
    if load > DEPLOY_HOOKS_LOAD_PER_CPU:
        return [_look(where, f'took {number:.0f} ms against its card\'s {budget:.0f} ms — '
                             f'{number / budget:.1f} of its budget — measured under load '
                             f'{load:.1f} per cpu — not a stop')]

    extra = []
    for _ in range(DEPLOY_HOOKS_CONFIRM if again else 0):
        result, took = again()
        if result is None:
            break                          # the check's seconds give out the same way on confirmations
        extra.append(took)

    best, runs = min(samples + extra), len(samples) + len(extra)

    if best > DEPLOY_HOOKS_HANG * budget:
        return [_stop(where, f'took {number:.0f} ms against its card\'s {budget:.0f} ms — '
                             f'{number / budget:.1f} of its budget, and the fastest of the {runs} cold '
                             f'runs took {best:.0f} ms — reproducible, not the weather')]

    return [_look(where, f'took {number:.0f} ms against its card\'s {budget:.0f} ms — '
                         f'{number / budget:.1f} of its budget, but the fastest of the {runs} cold '
                         f'runs took {best:.0f} ms — not reproducible, not a stop')]


def _marked(found: list) -> list:
    """The findings of the timing verdict, marked `timing`: one number of one moment is a measurement,
    not a committed fact — the deploy gate reads the mark and keeps such a held verdict uncached."""
    return [dict(one, timing=True) for one in found]


def _load_per_cpu() -> float:
    """The 1-minute load average over the number of CPUs — the weather around the measurement.

    ⚠ Tests replace this function: what stands under load must not depend on the load the
    machine running the suite happens to carry.
    """
    try:
        return os.getloadavg()[0] / (os.cpu_count() or 1)
    except OSError:
        return 0.0


if __name__ == '__main__':
    sys.exit(_main())
