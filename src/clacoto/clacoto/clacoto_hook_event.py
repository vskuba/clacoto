"""
One launch per event: the checks of the core and of every switched-on add-on in one process.

    echo '<event json>' | PYTHONPATH=src:. python3 -m clacoto.clacoto.clacoto_hook every:PreToolUse

Claude Code starts one process per line of `hooks/hooks.json`. With a line per matcher and a
list per plugin one `Bash` call started a process for each of them, and every one of them started
Python, read the same input and looked for the same project. Now the core has one line per event
(`every:<Event>`), an add-on has none, and this module asks everybody in turn.

## How an add-on joins

It ships `hooks/registry.json` next to an empty `hooks/hooks.json`:

    {"contract": 1, "declare": "claude_sample.claude_sample_hook:claude_sample_hook_declare"}

`declare` is a function without arguments that answers `{'checks': …, 'events': …, 'timeouts': …}`:
the same tables an add-on's own dispatcher runs (`clacoto_hook_main`), and the seconds its checks may
take at an event. The core names no add-on: the list is read from the installations registry at run
time. An add-on without the file still starts its own process, as before.

## What one of them cannot do to the others

* a broken declaration, an exception, a `sys.exit` — one line in `stderr`, the rest go on;
* more time than its `timeouts` allow — it is stopped, the line and the journal say so;
* a stop — it does not hide the stop of another one: all reasons are shown together.

Inside one add-on the rules of the engine hold unchanged (`clacoto_hook_run`).

Search: one process per hook event, hooks of all plugins in one launch, add-on hook declaration,
registry.json of a plugin
Documentation: clacoto_hook
"""
import contextlib
import importlib
import json
import os
import sys
from pathlib import Path

from clacoto.clacoto import clacoto_hook as engine

# The argument of the launcher for a whole event: `every:PreToolUse`.
CLACOTO_HOOK_EVENT_PREFIX = 'every'

# The declaration an add-on ships, and the version of its form this core reads.
CLACOTO_HOOK_EVENT_FILE = 'hooks/registry.json'
CLACOTO_HOOK_EVENT_CONTRACT = 1

# Exactly these plugin roots instead of the switched-on ones (`:` between them): a host that has
# its own list of plugins, and a sandbox.
CLACOTO_HOOK_EVENT_PLUGINS_ENV = 'CLACOTO_HOOK_PLUGINS'

# Seconds an add-on may take at an event it named no time for.
CLACOTO_HOOK_EVENT_WAIT_S = 10

# The folders of a plugin its modules are imported from; they stand behind the core's own.
CLACOTO_HOOK_EVENT_FLOORS = ('src', 'hooks', 'scripts')

# What Claude Code says about the plugin it started — the core, so an add-on must not read it.
CLACOTO_HOOK_EVENT_FOREIGN_ENVS = ('CLAUDE_PLUGIN_ROOT', 'CLAUDE_PLUGIN_DATA')


def clacoto_hook_event_target(target: str) -> str:
    """The event of an `every:<Event>` argument; another argument — ''.

    Search: whole event launcher argument, every event target.
    """
    head, _, event = str(target or '').partition(':')
    return event if head == CLACOTO_HOOK_EVENT_PREFIX and event.isalpha() else ''


def clacoto_hook_event_plugins(cwd=None, home=None) -> list:
    """The add-ons that hand their hooks to this process: `(name, root, declaration)`.

    Search: plugins with a hook declaration, switched-on add-ons with registry.json.

    Args:
        cwd: the project whose settings switch plugins on and off.
        home: the home with the installations registry; empty — the current one.
    """
    from clacoto.clacoto import clacoto_extensions as installed                     # noqa: PLC0415
    named = os.environ.get(CLACOTO_HOOK_EVENT_PLUGINS_ENV, '').strip()
    if named:
        roots = {Path(one).name: one for one in named.split(os.pathsep) if one}
    else:
        roots = {}
        rows = installed.clacoto_plugin_registry_records(home or os.path.expanduser('~'))
        for name, root, *_ in sorted(rows, key=lambda one: one[3]):       # the newest record wins
            if installed.clacoto_plugin_enabled(name, cwd=cwd, home=home):
                roots[name] = root
    found = []
    for name, root in roots.items():
        try:
            declared = json.loads((Path(root) / CLACOTO_HOOK_EVENT_FILE).read_text(encoding='utf-8'))
        except FileNotFoundError:
            continue                                    # it starts its own process
        except (OSError, ValueError) as bad:
            _say(name, f'its {CLACOTO_HOOK_EVENT_FILE} does not read: {bad}')
            continue
        found.append((name, str(root), declared))
    return found


def clacoto_hook_event_run(event: str, data: dict, project='') -> dict:
    """The merged answer of the core and of every add-on to one event.

    Search: run all plugin hooks of one event, one answer for the whole event.

    Args:
        event: the event name.
        data: the parsed hook input.
        project: the project root; its `settings.json` may already run some rows of the core.

    Returns:
        dict: the one answer object; {} — nobody has anything to say.
    """
    if str((data or {}).get('hook_event_name') or event) != event:
        return {}
    answers = [_answer_of('clacoto', event, data, engine.CLACOTO_HOOK_CHECKS,
                          _core_events(project))]
    for name, root, declared in clacoto_hook_event_plugins(cwd=project or None):
        with _plugin_world(root):
            try:
                tables = _declared(declared)
                wait = float((tables.get('timeouts') or {}).get(event) or CLACOTO_HOOK_EVENT_WAIT_S)
                answers.append(_answer_of(name, event, data, tables['checks'], tables['events'], wait))
            except (Exception, SystemExit) as bad:                  # noqa: BLE001 — the others go on
                _say(name, f'{type(bad).__name__}: {bad}')
    return clacoto_hook_event_join(event, answers)


def clacoto_hook_event_join(event: str, answers: list) -> dict:
    """One answer out of the merged answers of several plugins: every stop keeps its reason.

    Search: join hook answers of several plugins, all deny reasons together.
    """
    reasons, flat = [], []
    for answer in answers:
        specific = answer.get('hookSpecificOutput') or {}
        if specific.get('permissionDecision') == 'deny':
            reasons.append(specific.get('permissionDecisionReason') or '')
        elif answer.get('decision') == 'block':
            reasons.append(answer.get('reason') or '')
        flat.append({key: value for key, value in answer.items() if key not in ('decision', 'reason')})
    if reasons:
        flat.append({'decision': 'block', 'reason': '\n\n'.join(one for one in reasons if one)})
    return engine.clacoto_hook_answer_merge(event, flat)


# ————— internals —————

def _say(name: str, what: str) -> None:
    """One line about an add-on that did not answer: the session goes on."""
    print(f'clacoto hook: the hooks of {name} skipped, {what}', file=sys.stderr)


def _core_events(project) -> dict:
    """The core's rows without those the project's `settings.json` already runs itself."""
    if not project:
        return engine.CLACOTO_HOOK_EVENTS
    try:
        from claude_plugin.claude_plugin_launcher import claude_plugin_launcher_registered  # noqa: PLC0415
    except ImportError:
        return engine.CLACOTO_HOOK_EVENTS
    return {row: names for row, names in engine.CLACOTO_HOOK_EVENTS.items()
            if not claude_plugin_launcher_registered(project, ':'.join(one for one in row if one))}


def _declared(declared) -> dict:
    """The tables of an add-on: its `declare` function, imported and called."""
    if not isinstance(declared, dict) or declared.get('contract') != CLACOTO_HOOK_EVENT_CONTRACT:
        raise ValueError(f'expected contract {CLACOTO_HOOK_EVENT_CONTRACT} in {CLACOTO_HOOK_EVENT_FILE}, '
                         f'found {declared.get("contract") if isinstance(declared, dict) else declared!r}')
    module, _, func = str(declared.get('declare') or '').partition(':')
    return getattr(importlib.import_module(module), func)()


@contextlib.contextmanager
def _plugin_world(root: str):
    """The add-on's folders on the path, and none of the core's own plugin variables."""
    for floor in (*(os.path.join(root, one) for one in CLACOTO_HOOK_EVENT_FLOORS), root):
        if os.path.isdir(floor) and floor not in sys.path:
            sys.path.append(floor)
    kept = {one: os.environ.pop(one) for one in CLACOTO_HOOK_EVENT_FOREIGN_ENVS if one in os.environ}
    try:
        yield
    finally:
        os.environ.update(kept)


def _answer_of(name: str, event: str, data: dict, checks: dict, events: dict, wait: float = 0) -> dict:
    """The answer of one plugin: the checks of all its rows the call fits, in the table's order."""
    tool = str((data or {}).get('tool_name') or '')
    rows = [(matcher, names) for (row, matcher), names in events.items()
            if row == event and (not matcher or tool in matcher.split('|'))]
    wanted = tuple(dict.fromkeys(one for _, names in rows for one in names))
    if not wanted:
        return {}
    matcher = next((one for one, _ in rows if one), '')
    label = f'{event}:{matcher}' if matcher else event
    try:
        with engine.clacoto_hook_ceiling(int(wait * 1000)):
            outcome = engine.clacoto_hook_run(event, '', data, checks=checks,
                                              events={(event, ''): wanted})
    except engine.ClacotoHookCut:
        why = f'stopped over the {int(wait * 1000)} ms ceiling'
        _say(name, why)
        outcome = {'answer': {}, 'skipped': {name: why}, 'total_ms': wait * 1000}
    engine.clacoto_hook_report(label, data, outcome)
    return outcome['answer']
