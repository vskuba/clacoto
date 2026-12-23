# The universal event record classes — declare a kind once, check it at write

> `clacoto_tools.event_.event` holds the two frozen classes a journal-kind declaration is
> built from, plus the declarations for the kinds this universal package writes itself.

Search: universal event record classes, frozen event declaration types, tests run record shape, setting set record shape

## 1. Purpose

A kind's meaning and field table must sit in one place a writer and a reader can both
trust. The classes here are that place's vocabulary: a declaration names the kind, says in
one line what one event carries, lists its fields with types and allowed values, and names
the payload format version. The universal kinds — `tests.run`, `tests.memory`,
`tests.slots.set`, `setting.set` — are declared in this module beside the classes; kinds of
other packages are declared in their own `event_/event.py` and import the classes from
here, so the universal layer never names a core module.

## 2. How to use

```python
from clacoto_tools.event_.event import EventField, EventRecord

EVENTS = [
    EventRecord(
        kind='sample.test',
        meaning='One sample test fact.',
        version=1,
        fields=(
            EventField('name', 'str', required=True),
        ),
    ),
]
```

A field type is one of `str`, `int`, `number` (an int or a float, not a bool), `bool`,
`list`, `list[dict]`, `dict`, `any`; `allowed` holds the full set of values for `str` and
`bool` fields. `clacoto_journal` checks each payload against its record at write time and
marks the envelope; the core package's kinds live in `clacoto/event_/event.py`, and an
add-on registers its declarations with `clacoto_journal_register`.

## 3. Known problems

- A declaration here must stay free of core imports: the class file is universal, and a
  core import would pull the whole core into every universal tool that reads a record.
- `EVENTS` in this module covers only the universal kinds. A core kind added here by
  mistake would check against a record its writer never declared near.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          324d1faf
event         2a1c031a  unverified
-->
