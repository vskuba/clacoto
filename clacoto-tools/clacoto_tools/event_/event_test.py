"""Tests for the event record: declaration validation and the shipped EVENTS list."""
import pytest

from clacoto_tools.event_.event import EVENTS, EventField, EventRecord


def test_event_record_accepts_a_well_formed_declaration():
    """A dotted kind, one-line meaning, unique fields and version 1 build fine."""
    record = EventRecord(kind='sample.test', meaning='One sample test fact.',
                         fields=(EventField('name', 'str', required=True),))
    assert record.kind == 'sample.test' and record.version == 1


def test_event_record_rejects_bad_kind_and_multiline_meaning():
    """A bare kind, a dotted-capital kind and a two-line meaning are rejected."""
    with pytest.raises(ValueError):
        EventRecord(kind='sample', meaning='One fact.')
    with pytest.raises(ValueError):
        EventRecord(kind='Sample.test', meaning='One fact.')
    with pytest.raises(ValueError):
        EventRecord(kind='sample.test', meaning='One fact.\nSecond line.')


def test_event_record_rejects_duplicate_field_and_bad_type():
    """A field declared twice and a type outside the vocabulary are rejected."""
    with pytest.raises(ValueError):
        EventRecord(kind='sample.test', meaning='One fact.',
                    fields=(EventField('name', 'str'), EventField('name', 'str')))
    with pytest.raises(ValueError):
        EventField('name', 'integer')
    with pytest.raises(ValueError):
        EventField('name', 'int', allowed=(1, 2))


def test_shipped_events_cover_the_base_kinds_once():
    """Every shipped EVENTS record is valid, unique by kind, and the base kinds are present."""
    kinds = [record.kind for record in EVENTS]
    assert len(kinds) == len(set(kinds))
    assert set(kinds) >= {'tests.run', 'tests.memory', 'tests.slots.set', 'setting.set'}
    for record in EVENTS:
        assert record.meaning and '\n' not in record.meaning
        assert record.fields
