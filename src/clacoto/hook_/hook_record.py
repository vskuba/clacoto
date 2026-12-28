"""The hook record: one declaration per check, discovered through one entry-point group.

Search: hook record, hook declaration, discover clacoto.hooks entry point, hook HOOKS.

A package describes its hooks in `hook_/hook.py` as `HOOKS`, a list of `HookRecord` objects,
and registers the file in `[project.entry-points."clacoto.hooks"]` with the one spelling
`<package>.hook_.hook:HOOKS` — the same shape the package checks use (`clacoto.checks`,
`clacoto.data`). Declaring never imports the hook: `run` is a string, `<module>:<function>`,
resolved at run time. The order of a list is the order of running.

The record is frozen and self-validating, in the words style of `CheckRecord`: a bad
declaration is refused at import, a broken package is reported by `hook_record_discover`
with its distribution name and the rest go on.

Documentation: hook_records
"""
from __future__ import annotations

import importlib.metadata
import re
from dataclasses import asdict, dataclass

HOOK_RECORD_EXTENSION_GROUP = 'clacoto.hooks'
_HOOK_RECORD_CORE = 'clacoto'
_HOOK_RECORD_SUFFIX = '.hook_.hook'
_HOOK_RECORD_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.@-]*$')
_HOOK_RECORD_PACKAGE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*$')
_HOOK_RECORD_KINDS = frozenset(('gate', 'show', 'record'))
# The events a hook may stand at — every event of the catalogue.
try:
    from clacoto.hook_.hook_event import HOOK_EVENT_NAMES as _HOOK_RECORD_EVENTS_NAMES
except ImportError:                                               # pragma: no cover — path fallback
    _HOOK_RECORD_EVENTS_NAMES = ('PreToolUse', 'PostToolUse', 'UserPromptSubmit',
                                 'Notification', 'Stop', 'SubagentStop', 'SessionStart',
                                 'SessionEnd', 'PreCompact')
_HOOK_RECORD_EVENTS = frozenset(_HOOK_RECORD_EVENTS_NAMES)


@dataclass(frozen=True)
class HookRecord:
    """One hook check of one package: where it stands, what it answers, how it is run.

    Search: hook record declaration, hook kind gate show record, hook run module function.

    `events` is the events the check stands at (at least one known event); `kind` is
    `gate` (may deny/block), `show` (speaks) or `record` (never skipped, writes a journal).
    `run` is `<module>:<function>` — a string, so declaring never imports the hook.
    `tools` are the tool names the check answers for (empty — any tool, and every
    non-tool event); `hosts` are the host names the check stands at (empty — every host).
    `budget_ms` is the check's own time budget (the timing line); `timeout` is how long
    a whole package may take at an event, in seconds. `cancel_once` marks a gate whose
    deny is the one cancel of its episode; `valve` is the env that releases a gate once;
    `asks`/`follow` say what the gate asks the agent to do after a deny and how the
    report measures it was followed. `does` is one short line of what the hook does —
    the subject of its common widget and the page's note; `widget_on` is whether its
    message is shown until the person decides in `hooks.widgets_on`/`hooks.widgets_off`.
    `package` is filled by discovery — the distribution name, the plugin name of the
    on/off switch — and is empty in the declaration file.
    """
    name: str
    events: tuple
    kind: str
    run: str
    tools: tuple = ()
    hosts: tuple = ()
    budget_ms: int = 100
    timeout: float = 10.0
    cancel_once: bool = False
    valve: str = ''
    asks: str = ''
    follow: str = ''
    does: str = ''
    widget_on: bool = False
    badges: tuple = ()
    outcomes: tuple = ()
    package: str = ''

    def __post_init__(self):
        _validate_hook_name(self.name)
        object.__setattr__(self, 'events', _validate_hook_events(self.name, self.events))
        if self.kind not in _HOOK_RECORD_KINDS:
            raise ValueError(
                f"hook {self.name!r}: field 'kind' must be 'gate', 'show' or 'record', "
                f"found {self.kind!r}")
        _validate_hook_run(self.name, self.run)
        object.__setattr__(self, 'tools', _validate_hook_names_field(self.name, 'tools', self.tools))
        object.__setattr__(self, 'hosts', _validate_hook_names_field(self.name, 'hosts', self.hosts))
        if isinstance(self.budget_ms, bool) or not isinstance(self.budget_ms, (int, float)) \
                or not 0 < float(self.budget_ms) <= 60000:
            raise ValueError(
                f"hook {self.name!r}: field 'budget_ms' must be a number of milliseconds in "
                f"(0, 60000], found {self.budget_ms!r}")
        if isinstance(self.timeout, bool) or not isinstance(self.timeout, (int, float)) \
                or not 0 < float(self.timeout) <= 3600:
            raise ValueError(
                f"hook {self.name!r}: field 'timeout' must be a number of seconds in (0, 3600], "
                f"found {self.timeout!r}")
        if not isinstance(self.cancel_once, bool):
            raise ValueError(
                f"hook {self.name!r}: field 'cancel_once' must be a boolean, "
                f"found {self.cancel_once!r}")
        for field in ('valve', 'asks', 'follow'):
            value = getattr(self, field)
            if not isinstance(value, str):
                raise ValueError(
                    f"hook {self.name!r}: field {field!r} must be a string, found {value!r}")
            if '\x00' in value:
                raise ValueError(
                    f"hook {self.name!r}: field {field!r} must not contain a NUL byte")
        if not isinstance(self.does, str):
            raise ValueError(
                f"hook {self.name!r}: field 'does' must be a string, found {self.does!r}")
        if '\n' in self.does or '\r' in self.does or '\x00' in self.does:
            raise ValueError(
                f"hook {self.name!r}: field 'does' must be one line, found {self.does!r}")
        if len(self.does) > 80:
            raise ValueError(
                f"hook {self.name!r}: field 'does' must be at most 80 characters, "
                f"found {len(self.does)}")
        if not isinstance(self.widget_on, bool):
            raise ValueError(
                f"hook {self.name!r}: field 'widget_on' must be a boolean, "
                f"found {self.widget_on!r}")
        object.__setattr__(self, 'badges', _validate_hook_badges(self.name, self.badges))
        object.__setattr__(self, 'outcomes',
                           _validate_hook_outcomes(self.name, self.outcomes, self.events))
        if self.package:
            _validate_hook_package(self.name, self.package)


def hook_record_discover() -> dict:
    """Every hook record installed packages declare, with the packages that failed.

    Search: read package hooks, discover clacoto.hooks, installed hook declarations.

    The one spelling is `<package>.hook_.hook:HOOKS`, where `HOOKS` is a list of
    `HookRecord` objects. A package whose entry point is misspelled, does not load, or is
    not that list is reported in `errors` with its package and reason. The records carry
    the distribution name (`point.dist.name`) — the plugin name the on/off switch reads.
    A `(name, event)` repeated inside one package keeps its first record and is an error
    of that package.

    The core that runs is always in: a checkout, or a plugin copy newer than its environment, has
    no entry point of its own, and without this its hooks would fall silent.

    Returns:
        dict: `{records, errors}`; records carry the package name that declared them.
        The order of a list is the order of running.
    """
    records, errors = [], []
    try:
        points = importlib.metadata.entry_points(group=HOOK_RECORD_EXTENSION_GROUP)
    except Exception as err:                              # noqa: BLE001 — report broken discovery
        return {'records': records,
                'errors': [{'package': HOOK_RECORD_EXTENSION_GROUP,
                            'reason': f'{type(err).__name__}: {err}'}]}
    for point in points:
        package = _hook_record_package(point)
        value = str(getattr(point, 'value', '') or '')
        module, _, name = value.partition(':')
        if name != 'HOOKS' or not module.endswith(_HOOK_RECORD_SUFFIX) \
                or len(module.split('.')) < 3:
            errors.append({'package': package,
                           'reason': f'entry point must be <package>{_HOOK_RECORD_SUFFIX}:HOOKS, '
                                     f'found {value!r}'})
            continue
        try:
            loaded = _hook_record_registration(point.load(), package)
        except Exception as err:                          # noqa: BLE001 — report broken package
            errors.append({'package': package, 'reason': f'{type(err).__name__}: {err}'})
            continue
        records.extend(loaded[0])
        errors.extend(loaded[1])
    if _HOOK_RECORD_CORE not in {_hook_record_package(point) for point in points}:
        from clacoto.hook_.hook import HOOKS                # noqa: PLC0415 — it imports this module
        records[:0] = _hook_record_registration(HOOKS, _HOOK_RECORD_CORE)[0]
    return {'records': records, 'errors': errors}


def _hook_record_registration(raw, package: str) -> tuple:
    """One package's records rebuilt with its package, first `(name, event)` wins.

    Returns:
        tuple: `(records, errors)` — the records, and one error per repeated (name, event).
    """
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f'expected a list of HookRecord, found {type(raw).__name__}')
    out, errors, seen = [], [], set()
    for row in raw:
        if not isinstance(row, HookRecord):
            name = row.get('name') if isinstance(row, dict) else ''
            where = f' {name!r}' if isinstance(name, str) and name else ''
            raise ValueError(
                f'hook record{where}: expected HookRecord, found {type(row).__name__}')
        record = HookRecord(**{**asdict(row), 'package': package})
        for event in record.events:
            if (record.name, event) in seen:
                errors.append({'package': package,
                               'reason': f'hook {record.name!r} repeats event {event!r}'})
                break
        else:
            seen.update((record.name, event) for event in record.events)
            out.append(record)
    return out, errors


def _hook_record_package(point) -> str:
    """The distribution name of an entry point — the plugin name of the on/off switch."""
    dist = getattr(point, 'dist', None)
    name = str(getattr(dist, 'name', '') or '')
    if name:
        return name
    value = str(getattr(point, 'value', '') or '')
    module = value.partition(':')[0]
    parts = module.split('.')
    package = '.'.join(parts[:-2]) if len(parts) >= 3 else ''
    return package or str(getattr(point, 'name', '') or '') or '<unknown>'


def _validate_hook_name(name) -> None:
    if not isinstance(name, str) or not _HOOK_RECORD_NAME_RE.match(name):
        raise ValueError(
            f"hook {name!r}: field 'name' must be a simple record name, found {name!r}")


def _validate_hook_package(name: str, package) -> None:
    if not isinstance(package, str) or not _HOOK_RECORD_PACKAGE_RE.match(package):
        raise ValueError(
            f"hook {name!r}: field 'package' must be a package name, found {package!r}")


def _validate_hook_events(name: str, events) -> tuple:
    if isinstance(events, str) or not isinstance(events, (tuple, list)) or not events:
        raise ValueError(
            f"hook {name!r}: field 'events' must be a non-empty tuple of events, "
            f"found {events!r}")
    for event in events:
        if event not in _HOOK_RECORD_EVENTS:
            raise ValueError(
                f"hook {name!r}: field 'events' has an unknown event {event!r}, "
                f"found {events!r}")
    if len(set(events)) != len(events):
        raise ValueError(f"hook {name!r}: field 'events' repeats an event, found {events!r}")
    return tuple(events)


def _validate_hook_names_field(name: str, field: str, values) -> tuple:
    if isinstance(values, str) or not isinstance(values, (tuple, list)):
        raise ValueError(
            f"hook {name!r}: field {field!r} must be a tuple of names, found {values!r}")
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"hook {name!r}: field {field!r} has an empty or non-string name {value!r}")
    if len(set(values)) != len(values):
        raise ValueError(f"hook {name!r}: field {field!r} repeats a name, found {values!r}")
    return tuple(values)


def _validate_hook_run(name: str, run) -> None:
    if not isinstance(run, str) or run.count(':') != 1:
        raise ValueError(
            f"hook {name!r}: field 'run' must be '<module>:<function>', found {run!r}")
    module, _, func = run.partition(':')
    if not module or not all(part.isidentifier() for part in module.split('.')) \
            or not func.isidentifier():
        raise ValueError(
            f"hook {name!r}: field 'run' must be '<module>:<function>', found {run!r}")


def _validate_hook_badges(name: str, badges) -> tuple:
    """The own badges of a hook: (badge id, word, colour) triples, in declaration order."""
    if isinstance(badges, (list, tuple)):
        out = []
        for one in badges:
            if not (isinstance(one, (list, tuple)) and len(one) == 3
                    and all(isinstance(part, str) and part for part in one)):
                raise ValueError(
                    f"hook {name!r}: field 'badges' entries must be (id, word, colour) "
                    f"triples, found {one!r}")
            if one[1] != one[1].strip() or len(one[1]) > 16 or one[1] != one[1].upper():
                raise ValueError(
                    f"hook {name!r}: badge {one[0]!r} word must be 1-16 capital letters, "
                    f"digits or spaces, found {one[1]!r}")
            if one[2] not in ('pink', 'yellow', 'green', 'blue', 'violet', 'orange', 'gray'):
                raise ValueError(
                    f"hook {name!r}: badge {one[0]!r} colour must be one of pink, yellow, "
                    f"green, blue, violet, orange, gray, found {one[2]!r}")
            out.append((one[0], one[1], one[2]))
        return tuple(out)
    raise ValueError(
        f"hook {name!r}: field 'badges' must be a tuple of (id, word, colour) triples, "
        f"found {badges!r}")




def _validate_hook_outcomes(name: str, outcomes, events) -> tuple:
    """The outcomes a hook declares: catalogue ids, each held by one of its events.

    A wrong id is an error naming the allowed ones; a duplicate id is an error.
    """
    if not isinstance(outcomes, (list, tuple)):
        raise ValueError(
            f"hook {name!r}: field 'outcomes' must be a tuple of outcome ids, "
            f"found {outcomes!r}")
    try:
        from clacoto.hook_.hook_event import HOOK_EVENT_NAMES, hook_event_outcomes
    except ImportError:                                               # pragma: no cover — path fallback
        HOOK_EVENT_NAMES, hook_event_outcomes = _HOOK_RECORD_EVENTS_NAMES, lambda e: ()
    allowed = []
    for event in events:
        for outcome in hook_event_outcomes(event):
            if outcome not in allowed:
                allowed.append(outcome)
    out = []
    for outcome in outcomes:
        if outcome not in allowed:
            raise ValueError(
                f"hook {name!r}: outcome {outcome!r} is not one of its events' "
                f"outcomes: {', '.join(allowed)}")
        if outcome in out:
            raise ValueError(f"hook {name!r}: outcome {outcome!r} is repeated")
        out.append(outcome)
    return tuple(out)
