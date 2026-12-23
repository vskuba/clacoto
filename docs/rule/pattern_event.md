# Event pattern — one record per kind of journal event, checked when written

> A journal kind is one frozen `EventRecord` in the package's `event_/event.py`: its meaning,
> its payload field table (name, type, required, allowed values when finite) and its format
> version. `clacoto_journal_append` checks every payload against its record and marks the
> envelope; the `pattern_event` lint reads the declarations by `ast`.

Search: event record shape, one record per journal kind, journal kind declaration, EventRecord, event_/event.py, journal event field table

The frozen classes live in `clacoto-tools/clacoto_tools/event_/event.py` and the check in
`src/clacoto/pattern_/pattern_event.py`. The journal itself is
[`clacoto_journal.md`](../tool/clacoto_journal.md).

## 1. What it is for

The journal is plain files: the dashboard reads them without the core, so the file format is a
contract between the writer and every reader. Today the fields of a kind live only in the
writers that build its payload. Renaming a field in one writer breaks a chart that reads the
old name, silently — no error, just a zero. One record per kind gives the writer and the reader
one owner: the payload is checked against the record when it is written, and the source is
checked against the record by the lint, so a renamed field stops at the commit, not at the
dashboard.

## 2. What counts as one

One kind is one `EventRecord` declaration, made in `event_/event.py` of the writing package;
a declaration found in any other file is still that kind and earns an `event_place` finding.
A call to `clacoto_journal_append`, `tool_usage_log` or a tests-seam emit with a kind is a
write site of that kind.

A kind is one dotted name (`tool.run`, `find.show`, …). A package may declare several kinds;
each kind is declared once. `CLACOTO_JOURNAL_KINDS` in `clacoto_journal.py` is not a record: it
carries the prose policy (which fields are people's words), not the field table. A kind written
from two packages is declared by the package that owns the kind's meaning — the universal
kinds (`tests.run`, `tests.memory`, `tests.slots.set`, `setting.set`) live with
`clacoto_tools`, the core kinds with `clacoto`.

## 3. Where it lives

The declaration file is `event_/event.py` inside the package (for example
`sample_plugin/event_/event.py`). The frozen classes `EventRecord` and `EventField` live in
`clacoto-tools/clacoto_tools/event_/event.py`, so the universal layer names no core module;
the checker is `src/clacoto/pattern_/pattern_event.py`. There is no entry-point discovery:
`clacoto_journal` imports the core and universal declaration files once at import time, and
an add-on imports its own `event_/event.py` and registers its `EVENTS` once with
`clacoto_journal_register`. A kind never registered still writes — the envelope marks it
`undeclared` — so registration never gates a write, only the check.

## 4. The shape

Every declaration is a frozen `EventRecord`:

```python
EventRecord(
    kind='tool.run',
    meaning='One tool run: the tool name, the return code and the seconds when known.',
    version=1,
    fields=(
        EventField('name', 'str', required=True),
        EventField('rc', 'number'),
        EventField('sec', 'number'),
    ),
)
```

`kind` is the dotted journal kind, `meaning` one line saying what fact one event carries,
`fields` the payload table, `version` the payload format (1 — the current shape; a breaking
field change bumps it, and old rows stay readable). A field is `EventField(name, type,
required, allowed)`: `type` is one of `str`, `int`, `number` (an int or a float, not a bool),
`bool`, `list`, `list[dict]`, `dict`, `any`; `allowed` is empty when the values are not finite
and holds the full set for `str` and `bool` fields. `clacoto_journal_check(kind, payload)`
returns `(status, issues)`: `ok` when a declared kind's payload satisfies the record,
`mismatch` when a required field is missing, a value has the wrong type or sits outside its
allowed set, and `undeclared` when no record declares the kind. A field the record does not
list is not an issue — the record may grow a field before the writer does.

`clacoto_journal_append` runs the check on the cleaned payload and stamps the envelope:
`check: 'ok' | 'mismatch' | 'undeclared'`, plus `check_issues` naming the fields when there
are any. The write is never broken by the check (a journal write must not break the tool), and
`CLACOTO_JOURNAL_STRICT=1` makes a non-`ok` append raise after writing — in tests it is an
error. `cct stats --json` carries the counts under `meta.event_checks` (`ok`, `mismatch`,
`undeclared`, `unmarked` for rows written before the check, and `by_kind` naming the kinds
with a bad write).

Reading one kind is `clacoto_journal_events(kind, *, path='', days=0, since=0.0, until=0.0,
session='', project='')` — the one public reader yielding envelopes of one kind for a period.
Old rows are tolerated as written: a row predating a field is yielded without an error, and a
row with no `check` mark yields as-is. It reads files only; no hook and no running service.

The blocks below, each headed by a `file:` marker, assemble into one copyable repository:

```toml
# file: pyproject.toml
[project]
name = "sample-plugin"
version = "0.1.0"
```

```python
# file: sample_plugin/__init__.py
"""The sample plugin package."""
```

```python
# file: sample_plugin/event_/event.py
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

```python
# file: sample_plugin/writer.py
from clacoto.clacoto.clacoto_journal import clacoto_journal_append


def write_sample():
    return clacoto_journal_append('sample.test', {'name': 'x'})
```

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `event_place` | stop | lint | the package declares records only in `event_/event.py` | two places for one declaration make the owner ambiguous |
| `event_unique` | stop | lint | each journal kind is declared once across the repository | two records for one kind disagree on its fields |
| `event_declared` | stop | lint | every kind written in a file has a declaration somewhere in the repository | a written kind with no record is checked by nothing |
| `event_unwritten` | stop | lint | every declared kind is written somewhere in the repository | a record with no writer describes a kind that does not exist |
| `event_fields` | stop | lint | every literal payload field at a write site is in the kind's record | a field typo is a second name for the same fact, and the chart reads one of them |

## 6. Exceptions

Exceptions ride the `pattern_lint: allow <rule> — <why>` marker of
[`pattern.md`](pattern.md) § 6; an exception without its reason stops the lint. A kind written
from a package outside this repository is not an exception to `event_declared` in that package:
the record lives with the writer, and this repository's lint does not see it. A new field is
not an exception to `event_fields`: add the field to the record first, then write it.

```text
❌ pattern_lint: allow event_fields — the field is new
✅ pattern_lint: allow event_fields — the legacy writer keeps `shown` until the dual-write retires
```

The bad line hides a new field; the good line states why it stays and when it may end.

## 7. Moving old ones

1. List every kind written in the repository and its sibling checkouts: the kind, its fields
   with types, which are optional, who writes it and who reads it. A kind only in the
   `CLACOTO_JOURNAL_KINDS` policy table and never written is a policy entry, not a kind.
2. Declare one `EventRecord` per kind in the writing package's `event_/event.py`, with its
   meaning and field table; keep the universal kinds with `clacoto_tools`.
3. Let `clacoto_journal_append` check the payload and mark the envelope; add
   `CLACOTO_JOURNAL_STRICT=1` to the tests of the writers.
4. Run `python -m clacoto.pattern_.pattern_lint .` and fix `event_declared`,
   `event_unwritten` and `event_fields` at the source.
5. Move the one-kind readers onto `clacoto_journal_events` where the call is a plain
   simplification; keep the multi-kind and prefix reads on `clacoto_journal_load`.
