"""Tests for pattern_event: one wrong and one right sample for every rule."""
from clacoto.pattern_.pattern_event import (pattern_event_declared, pattern_event_fields,
                                            pattern_event_match, pattern_event_place,
                                            pattern_event_unique, pattern_event_unwritten)
from clacoto.pattern_.pattern_lint_test import _write_sample

_RECORD = (
    "from clacoto_tools.event_.event import EventField, EventRecord\n\n"
    "EVENTS = [EventRecord(\n"
    "    kind='sample.test', meaning='One sample test fact.', version=1,\n"
    "    fields=(EventField('name', 'str', required=True),))]\n"
)
_WRITER = (
    "from clacoto.clacoto.clacoto_journal import clacoto_journal_append\n\n"
    "def write():\n"
    "    return clacoto_journal_append('sample.test', {'name': 'x'})\n"
)


def test_pattern_event_match_recognises_declaration_and_writer(tmp_path):
    """An event_/event.py file and a file calling clacoto_journal_append match."""
    event, writer = _sample(tmp_path)
    assert pattern_event_match(event) is True
    assert pattern_event_match(writer) is True
    assert pattern_event_match(_write_sample(tmp_path, 'sample_pkg/other.py', 'x = 1\n')) is False
    assert pattern_event_match(_write_sample(tmp_path, 'sample_pkg/writer_test.py', _WRITER)) is False


def test_event_place_wrong(tmp_path):
    """A record declared outside event_/event.py is a finding."""
    event, _writer = _sample(tmp_path, event_rel='sample_pkg/wrong.py')
    found = pattern_event_place(event)
    assert len(found) == 1
    assert 'event_/event.py' in found[0]['expected']
    assert 'wrong.py' in found[0]['found']


def test_event_place_right(tmp_path):
    """A record in the package event_/event.py passes."""
    event, _writer = _sample(tmp_path)
    assert pattern_event_place(event) == []


def test_event_unique_wrong(tmp_path):
    """A second record with the same kind is a finding."""
    event, _writer = _sample(tmp_path, event_text=_RECORD + '\n' + _RECORD.split('EVENTS = ', 1)[1])
    found = pattern_event_unique(event)
    assert len(found) == 1
    assert 'declared 2 times' in found[0]['found']


def test_event_unique_right(tmp_path):
    """One record per kind passes."""
    event, _writer = _sample(tmp_path)
    assert pattern_event_unique(event) == []


def test_event_declared_wrong(tmp_path):
    """A kind written but not declared is a finding at the write site."""
    _event, writer = _sample(tmp_path, writer_text=_WRITER.replace('sample.test', 'other.kind'))
    found = pattern_event_declared(writer)
    assert len(found) == 1
    assert 'other.kind' in found[0]['found']


def test_event_declared_right(tmp_path):
    """A written kind with a declaration passes."""
    _event, writer = _sample(tmp_path)
    assert pattern_event_declared(writer) == []


def test_event_unwritten_wrong(tmp_path):
    """A declared kind with no writer is a finding."""
    event, _writer = _sample(tmp_path, writer_text=None)
    found = pattern_event_unwritten(event)
    assert len(found) == 1
    assert 'never written' in found[0]['found']


def test_event_unwritten_right(tmp_path):
    """A declared kind with a writer passes."""
    event, _writer = _sample(tmp_path)
    assert pattern_event_unwritten(event) == []


def test_event_fields_wrong(tmp_path):
    """A literal payload field absent from the record is a finding."""
    writer_text = _WRITER.replace("{'name': 'x'}", "{'name': 'x', 'typo': 1}")
    _event, writer = _sample(tmp_path, writer_text=writer_text)
    found = pattern_event_fields(writer)
    assert len(found) == 1
    assert 'typo' in found[0]['found']


def test_event_fields_right(tmp_path):
    """A payload whose literal fields are all in the record passes."""
    _event, writer = _sample(tmp_path)
    assert pattern_event_fields(writer) == []


def _sample(root, event_text=_RECORD, writer_text=_WRITER, event_rel='sample_pkg/event_/event.py',
            writer_rel='sample_pkg/writer.py'):
    """A sample repository with a marker, a declaration file and a writer file."""
    _write_sample(root, 'pyproject.toml', '[project]\nname = "sample"\nversion = "0.1.0"\n')
    _write_sample(root, 'sample_pkg/__init__.py', '')
    event = _write_sample(root, event_rel, event_text)
    writer = _write_sample(root, writer_rel, writer_text) if writer_text else None
    return event, writer


