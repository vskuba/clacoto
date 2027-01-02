"""The event record: one frozen declaration per journal kind, checked when written.

Search: event record, journal kind declaration, event field table, declare a journal kind,
EventRecord, event_/event.py

Documentation: event

A journal kind is described once, in the package's `event_/event.py`, as a frozen
`EventRecord`. The universal kinds of this package live here beside the class; a package
that writes its own kinds declares them in its own `event_/event.py` and imports the class
from here, so the universal layer names no core module. `clacoto_journal_append` checks
every payload against its record (a mismatch is marked on the envelope, never a broken
write), and the `lekalo14` event validators read the declarations by `ast` — a kind written but
not declared, a literal field the record does not know, a record declared twice are stops.

The field table is a tuple of `EventField` rows: name, type, required, and the allowed
values when the set is finite. Types are names, not Python types, so a declaration stays
a literal the lint can read: `str`, `int`, `number` (an int or a float, not a bool),
`bool`, `list`, `list[dict]`, `dict`, `any`. A payload field the record does not list is
not an error at write time — the record may grow a field first — but the lint stops it,
and a required field missing or a value of the wrong type or outside its allowed set is
a mismatch.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_EVENT_KIND_RE = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$')
_EVENT_FIELD_TYPES = frozenset(('str', 'int', 'number', 'bool', 'list', 'list[dict]',
                                'dict', 'any'))


@dataclass(frozen=True)
class EventField:
    """One payload field of an event record: name, type, required, allowed values.

    Search: event field, journal payload field, allowed values of an event field.

    `type` is one of `str`, `int`, `number`, `bool`, `list`, `list[dict]`, `dict`, `any`.
    `allowed` is empty when the values are not finite; when it is not empty the value must
    be one of them (only for `str` and `bool` fields).
    """
    name: str
    type: str
    required: bool = False
    allowed: tuple = ()

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name \
                or not re.match(r'^[a-z][a-z0-9_]*$', self.name):
            raise ValueError(f'event field name must be a lowercase snake_case word, '
                             f'found {self.name!r}')
        if self.type not in _EVENT_FIELD_TYPES:
            raise ValueError(f'event field {self.name!r}: type must be one of '
                             f'{sorted(_EVENT_FIELD_TYPES)}, found {self.type!r}')
        if not isinstance(self.required, bool):
            raise ValueError(f'event field {self.name!r}: required must be a boolean, '
                             f'found {self.required!r}')
        if isinstance(self.allowed, str) or not isinstance(self.allowed, (tuple, list)):
            raise ValueError(f'event field {self.name!r}: allowed must be a tuple, '
                             f'found {self.allowed!r}')
        if self.allowed and self.type not in ('str', 'bool'):
            raise ValueError(f'event field {self.name!r}: allowed values only for str or '
                             f'bool fields, found type {self.type!r}')


@dataclass(frozen=True)
class EventRecord:
    """One journal kind: its meaning, its payload field table, its format version.

    Search: event record declaration, journal kind record, EventRecord fields version.

    `kind` is the dotted journal kind (`tests.run`, `setting.set`, …), `meaning` one line
    saying what fact one event carries, `fields` the payload table, `version` the payload
    format (1 — the current shape; a breaking field change bumps it, old rows stay read).
    """
    kind: str
    meaning: str
    fields: tuple = ()
    version: int = 1

    def __post_init__(self):
        if not isinstance(self.kind, str) or not _EVENT_KIND_RE.match(self.kind):
            raise ValueError(f'event kind must be a dotted lowercase name, '
                             f'found {self.kind!r}')
        if not isinstance(self.meaning, str) or not self.meaning.strip() \
                or '\n' in self.meaning or '\r' in self.meaning:
            raise ValueError(f'event {self.kind!r}: meaning must be one non-empty line, '
                             f'found {self.meaning!r}')
        if isinstance(self.version, bool) or not isinstance(self.version, int) \
                or self.version < 1:
            raise ValueError(f'event {self.kind!r}: version must be an integer from 1, '
                             f'found {self.version!r}')
        if isinstance(self.fields, str) or not isinstance(self.fields, (tuple, list)):
            raise ValueError(f'event {self.kind!r}: fields must be a tuple of EventField, '
                             f'found {self.fields!r}')
        names = []
        for field in self.fields:
            if not isinstance(field, EventField):
                raise ValueError(f'event {self.kind!r}: every field must be an EventField, '
                                 f'found {field!r}')
            if field.name in names:
                raise ValueError(f'event {self.kind!r}: field {field.name!r} declared '
                                 f'twice')
            names.append(field.name)


# The kinds this universal package writes (through the tests seam or the settings store).
# The core package's kinds live in `clacoto.event_.event`; an add-on's kinds live in its
# own `event_/event.py`.
EVENTS = [
    EventRecord(
        kind='tests.run',
        meaning='One pytest session outcome: counts, seconds, workers, the slowest and the failing ids.',
        version=1,
        fields=(
            EventField('repo', 'str', required=True),
            EventField('suite', 'str', required=True),
            EventField('collected', 'int', required=True),
            EventField('passed', 'int', required=True),
            EventField('failed', 'int', required=True),
            EventField('skipped', 'int', required=True),
            EventField('errors', 'int', required=True),
            EventField('seconds', 'number', required=True),
            EventField('workers', 'dict', required=True),
            EventField('exitstatus', 'int', required=True),
            EventField('trigger', 'str', required=True),
            EventField('fast', 'bool', required=True),
            EventField('slowest', 'list[dict]', required=True),
            EventField('heavy', 'list[dict]'),
            EventField('heavy_below', 'list[dict]'),
            EventField('failing', 'list[dict]'),
            EventField('slot_wait_s', 'number'),
        ),
    ),
    EventRecord(
        kind='tests.home_write',
        meaning='One pytest session that wrote into the real home: the count, the first paths, the caller.',
        version=1,
        fields=(
            EventField('repo', 'str', required=True),
            EventField('caller', 'str', required=True),
            EventField('count', 'int', required=True),
            EventField('paths', 'list', required=True),
        ),
    ),
    EventRecord(
        kind='tests.memory',
        meaning='One pytest session memory watch: per-worker peaks, the summed total, the cap.',
        version=1,
        fields=(
            EventField('run', 'str', required=True),
            EventField('repo', 'str', required=True),
            EventField('suite', 'str', required=True),
            EventField('ts', 'number', required=True),
            EventField('workers', 'dict', required=True),
            EventField('peak', 'number', required=True),
            EventField('total_mib', 'number', required=True),
            EventField('cap_mib', 'number', required=True),
            EventField('fast', 'bool', required=True),
            EventField('top', 'list[dict]', required=True),
        ),
    ),
    EventRecord(
        kind='tests.slots.set',
        meaning='One stored test-slot cap change: old to new effective, requested, who.',
        version=1,
        fields=(
            EventField('repo', 'str', required=True),
            EventField('old', 'number', required=True),
            EventField('new', 'number', required=True),
            EventField('requested', 'any', required=True),
            EventField('stored', 'any', required=True),
            EventField('who', 'str', required=True),
            EventField('source', 'str', required=True),
            EventField('env_raw', 'any', required=True),
            EventField('shadowed', 'bool', required=True),
        ),
    ),
    EventRecord(
        kind='setting.set',
        meaning='One stored settings change: the key, old and new values, source and who.',
        version=1,
        fields=(
            EventField('repo', 'str', required=True),
            EventField('key', 'str', required=True),
            EventField('old', 'any', required=True),
            EventField('new', 'any', required=True),
            EventField('stored', 'any', required=True),
            EventField('source', 'str', required=True),
            EventField('shadowed', 'bool', required=True),
            EventField('env_raw', 'any', required=True),
            EventField('reset', 'bool', required=True),
            EventField('who', 'str', required=True),
        ),
    ),
]
