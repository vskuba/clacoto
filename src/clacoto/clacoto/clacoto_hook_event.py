"""
One launch per event: the hooks of the core and of every switched-on add-on in one process.

    echo '<event json>' | PYTHONPATH=src:. python3 -m clacoto.clacoto.clacoto_hook every:PreToolUse

Claude Code starts one process per line of `hooks/hooks.json`. With a line per matcher and a
list per plugin one `Bash` call started a process for each of them, and every one of them started
Python, read the same input and looked for the same project. Now the core has one line per event
(`every:<Event>`), an add-on has none, and this module asks everybody in turn.

## How an add-on joins

A package declares its hooks in `hook_/hook.py` as `HOOKS` — a list of `HookRecord` objects —
and registers it under `[project.entry-points."clacoto.hooks"]` with the one spelling
`<package>.hook_.hook:HOOKS`. `hook_record_discover()` reads every installed package's list; the
package's distribution name is the plugin name the on/off switch reads. Declaring never imports
the hook: `run` is a string. An add-on that still ships only `hooks/registry.json` joins through
the old path below; an add-on present in both runs once, through the group.

## The old path

It ships `hooks/registry.json` next to an empty `hooks/hooks.json`:

    {"contract": 1, "declare": "claude_sample.claude_sample_hook:claude_sample_hook_declare"}

`declare` is a function without arguments that answers `{'checks': …, 'events': …, 'timeouts': …}`:
the same tables an add-on's own dispatcher runs (`clacoto_hook_main`), and the seconds its checks may
take at an event. The core names no add-on: the list is read from the installations registry at run
time. An add-on without the file still starts its own process, as before.

## Host

`CLACOTO_HOOK_HOST` names the host that started the process (empty — `claude`). For `claude` an
add-on must be switched on; for any other host an installed package is enough and the Claude
switches do not apply. A record with `hosts` set stands only at those hosts. Tool names compare
without letter case, and the checks receive a copy of the input with the canonical spelling from
the record.

## What one of them cannot do to the others

* a broken package, a broken record, an exception, a `sys.exit` — one line in `stderr`, the rest go on;
* more time than the largest `timeout` of its chosen records — it is stopped, the line and the journal say so;
* a stop — it does not hide the stop of another one: all reasons are shown together.

Inside one package the rules of the engine hold unchanged (`clacoto_hook_run`).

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
from clacoto.hook_.hook_record import hook_record_discover

# The argument of the launcher for a whole event: `every:PreToolUse`.
CLACOTO_HOOK_EVENT_PREFIX = 'every'

# The declaration an add-on ships, and the version of its form this core reads.
CLACOTO_HOOK_EVENT_FILE = 'hooks/registry.json'
CLACOTO_HOOK_EVENT_CONTRACT = 1

# Exactly these plugin roots instead of the switched-on ones (`:` between them): a host that has
# its own list of plugins, and a sandbox.
CLACOTO_HOOK_EVENT_PLUGINS_ENV = 'CLACOTO_HOOK_PLUGINS'

# The host that started the process (empty — `claude`); other hosts need no Claude switch.
CLACOTO_HOOK_EVENT_HOST_ENV = 'CLACOTO_HOOK_HOST'

# Seconds an add-on may take at an event it named no time for.
CLACOTO_HOOK_EVENT_WAIT_S = 10

# The folders of a plugin its modules are imported from; they stand behind the core's own.
CLACOTO_HOOK_EVENT_FLOORS = ('src', 'hooks', 'scripts')

# What Claude Code says about the plugin it started — the core, so an add-on must not read it.
CLACOTO_HOOK_EVENT_FOREIGN_ENVS = ('CLAUDE_PLUGIN_ROOT', 'CLAUDE_PLUGIN_DATA')

# The distribution of the core: its records run first, before the add-ons.
CLACOTO_HOOK_EVENT_CORE_PACKAGE = 'clacoto'


def clacoto_hook_event_target(target: str) -> str:
    """The event of an `every:<Event>` argument; another argument — ''.

    Search: whole event launcher argument, every event target.
    """
    head, _, event = str(target or '').partition(':')
    return event if head == CLACOTO_HOOK_EVENT_PREFIX and event.isalpha() else ''


def clacoto_hook_event_host(host: str = '') -> str:
    """The host of this run: an argument, else `CLACOTO_HOOK_HOST`, else `claude`.

    Search: host of the hook run, CLACOTO_HOOK_HOST default claude
    """
    return str(host or '').strip() or str(os.environ.get(CLACOTO_HOOK_EVENT_HOST_ENV) or '').strip() or 'claude'


def clacoto_hook_event_plugins(cwd=None, home=None, host: str = '') -> list:
    """The add-ons that hand their hooks to this process: `(name, root, declaration)`.

    Search: plugins with a hook declaration, switched-on add-ons with registry.json.

    Args:
        cwd: the project whose settings switch plugins on and off.
        home: the home with the installations registry; empty — the current one.
        host: the host of this run; for `claude` an add-on must be switched on, for any
            other host an installed package is enough.
    """
    from clacoto.clacoto import clacoto_extensions as installed                     # noqa: PLC0415
    named = os.environ.get(CLACOTO_HOOK_EVENT_PLUGINS_ENV, '').strip()
    if named:
        roots = {Path(one).name: one for one in named.split(os.pathsep) if one}
    else:
        roots = {}
        rows = installed.clacoto_plugin_registry_records(home or os.path.expanduser('~'))
        for name, root, *_ in sorted(rows, key=lambda one: one[3]):       # the newest record wins
            if clacoto_hook_event_host(host) != 'claude' \
                    or installed.clacoto_plugin_enabled(name, cwd=cwd, home=home):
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


def clacoto_hook_event_run(event: str, data: dict, project='', host: str = '') -> dict:
    """The merged answer of the core and of every add-on to one event.

    Search: run all plugin hooks of one event, one answer for the whole event.

    Args:
        event: the event name.
        data: the parsed hook input.
        project: the project root; its `settings.json` may already run some rows of the core.
        host: the host of this run; empty — `CLACOTO_HOOK_HOST`, else `claude`.

    Returns:
        dict: the one answer object; {} — nobody has anything to say.
    """
    if str((data or {}).get('hook_event_name') or event) != event:
        return {}
    host = clacoto_hook_event_host(host)
    discovered = hook_record_discover()
    records = discovered.get('records') or []
    for problem in discovered.get('errors') or []:
        _say(problem.get('package') or '?', problem.get('reason') or 'its declaration does not read')
    answers = []
    for package, package_records in _packages_in_order(records):
        chosen = [one for one in package_records
                  if _record_fits(one, event, data, host, project)]
        if chosen:
            answers.append(_answer_of_records(package, event, data, chosen))
    covered = {one.package for one in records}         # what the group knows is asked nowhere else
    for name, root, declared in clacoto_hook_event_plugins(cwd=project or None, host=host):
        if name in covered:
            continue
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


def _packages_in_order(records: list) -> list:
    """Records grouped by package, the core first, the rest in discovery order."""
    grouped = {}
    for record in records:
        grouped.setdefault(record.package, []).append(record)
    order = [CLACOTO_HOOK_EVENT_CORE_PACKAGE] if CLACOTO_HOOK_EVENT_CORE_PACKAGE in grouped else []
    order += [name for name in grouped if name not in order]
    return [(name, grouped[name]) for name in order]


def _record_fits(record, event: str, data: dict, host: str, project) -> bool:
    """Whether the record stands at this event for this call: event, host, switch, tool."""
    if event not in record.events:
        return False
    if record.hosts and host not in record.hosts:
        return False
    if host == 'claude' and record.package != CLACOTO_HOOK_EVENT_CORE_PACKAGE:
        from clacoto.clacoto import clacoto_extensions as installed             # noqa: PLC0415
        if not installed.clacoto_plugin_enabled(record.package, cwd=project or None):
            return False
    if record.tools and event in engine.CLACOTO_HOOK_TOOL_EVENTS:
        tool = str((data or {}).get('tool_name') or '')
        if not tool or tool.lower() not in {str(one).lower() for one in record.tools}:
            return False
    if record.package == CLACOTO_HOOK_EVENT_CORE_PACKAGE and _record_covered(project, event, record):
        return False
    return True


def _record_covered(project, event: str, record) -> bool:
    """Whether the project's `settings.json` already runs this record's row itself."""
    if not project:
        return False
    try:
        from claude_plugin.claude_plugin_launcher import claude_plugin_launcher_registered  # noqa: PLC0415
    except ImportError:
        return False
    matcher = '|'.join(record.tools)
    return claude_plugin_launcher_registered(
        project, f'{event}:{matcher}' if matcher else event)


def _canonical_data(data: dict, chosen: list) -> dict:
    """A copy of the input with the tool name spelled as the first fitting record spells it."""
    tool = str((data or {}).get('tool_name') or '')
    if not tool:
        return data
    for record in chosen:
        for spelling in record.tools:
            if str(spelling).lower() == tool.lower():
                return {**data, 'tool_name': spelling} if spelling != tool else data
    return data


def _answer_of_records(package: str, event: str, data: dict, chosen: list) -> dict:
    """The answer of one package: its chosen records run in order under their largest timeout."""
    checks = {}
    for record in chosen:
        module, _, func = str(record.run).partition(':')
        entry = {'file': 'src/' + module.replace('.', '/') + '.py',
                 'module': module, 'func': func,
                 'tools': tuple(record.tools), 'kind': record.kind,
                 'budget_ms': record.budget_ms}
        for field in ('valve', 'asks', 'follow'):
            value = getattr(record, field, '')
            if value:
                entry[field] = value
        entry['does'] = str(getattr(record, 'does', '') or '')
        entry['widget_on'] = bool(getattr(record, 'widget_on', False))
        checks[record.name] = entry
    wait = max(float(record.timeout) for record in chosen)
    wanted = tuple(dict.fromkeys(one.name for one in chosen))
    try:
        with _package_world(package), engine.clacoto_hook_ceiling(int(wait * 1000)):
            outcome = engine.clacoto_hook_run(event, '', _canonical_data(data, chosen),
                                              checks=checks, events={(event, ''): wanted})
    except engine.ClacotoHookCut:
        why = f'stopped over the {int(wait * 1000)} ms ceiling'
        _say(package, why)
        outcome = {'answer': {}, 'skipped': {wanted[0]: why}, 'total_ms': wait * 1000}
    engine.clacoto_hook_report(event, data, outcome)
    return outcome['answer']


@contextlib.contextmanager
def _package_world(package: str):
    """The package's folders on the path, so its `run` modules import like the old path's did."""
    try:
        from importlib import metadata                                        # noqa: PLC0415
        root = str(metadata.distribution(package).locate_file(''))
    except Exception:                                                   # noqa: BLE001 — no distribution: the importer's path
        root = ''
    if root:
        for floor in (*(os.path.join(root, one) for one in CLACOTO_HOOK_EVENT_FLOORS), root):
            if os.path.isdir(floor) and floor not in sys.path:
                sys.path.append(floor)
    yield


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
