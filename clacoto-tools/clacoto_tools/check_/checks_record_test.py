"""Tests for package check and data records: validation, spelling and discovery.

Search: check record validation test, data record path test, package check discovery test.
"""
import importlib.metadata

import pytest

from clacoto_tools.check_.checks_record import (
    CheckRecord,
    DataRecord,
    checks_record_discover,
    checks_record_data_discover,
)


def test_check_record_requires_console_script_and_positive_timeout():
    """A check with an interpreter, zero limit, bad name or bad expectation is refused."""
    with pytest.raises(ValueError, match='check .*console script'):
        CheckRecord(name='one', command='python -m demo')
    with pytest.raises(ValueError, match='check .*timeout'):
        CheckRecord(name='one', command='demo', timeout=0)
    with pytest.raises(ValueError, match='check .*name'):
        CheckRecord(name='bad name', command='demo')
    with pytest.raises(ValueError, match='expect'):
        CheckRecord(name='one', command='demo', expect=1)


def test_data_record_rejects_paths_outside_root():
    """A data path outside its root, a bad root or a shell write command is refused."""
    with pytest.raises(ValueError, match='data .*paths'):
        DataRecord(name='store', paths=('../outside',), write='new-w', read='old-r')
    with pytest.raises(ValueError, match='data .*paths'):
        DataRecord(name='store', paths=('/absolute',), write='new-w', read='old-r')
    with pytest.raises(ValueError, match='data .*root'):
        DataRecord(name='store', paths=('.cache/demo',), root='elsewhere',
                   write='new-w', read='old-r')
    with pytest.raises(ValueError, match='data .*command'):
        DataRecord(name='store', paths=('.cache/demo',), write='sh -c true',
                   read='old-r')


def test_discovery_attaches_package_and_reports_bad_spelling(monkeypatch):
    """Discovery attaches the package and reports an entry point with the wrong spelling."""
    good = [CheckRecord(name='one', command='demo')]
    bad = [CheckRecord(name='two', command='demo')]
    points = [
        _Point('sample_pkg.check_.checks:CHECKS', good),
        _Point('other_pkg.check_.checks:WRONG', bad),
    ]
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group: points if group == 'clacoto.checks' else [])
    got = checks_record_discover()
    assert [one.name for one in got['records']] == ['one']
    assert got['records'][0].package == 'sample_pkg'
    assert got['errors'][0]['package'] == 'other_pkg'
    assert 'entry point must be' in got['errors'][0]['reason']


def test_discovery_names_an_unreadable_record(monkeypatch):
    """A malformed row is reported by package and by its own check name."""
    points = [_Point('sample_pkg.check_.checks:CHECKS',
                     [{'name': 'broken-row', 'command': 'demo'}])]
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group: points if group == 'clacoto.checks' else [])
    got = checks_record_discover()
    assert got['records'] == []
    assert got['errors'][0]['package'] == 'sample_pkg'
    assert 'broken-row' in got['errors'][0]['reason']


def test_data_discovery_attaches_package(monkeypatch):
    """Data discovery attaches the declaring package to its record."""
    records = [DataRecord(name='store', paths=('.cache/demo',), write='demo-write',
                          read='demo-read')]
    points = [_Point('sample_pkg.data_.data:DATA', records)]
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group: points if group == 'clacoto.data' else [])
    got = checks_record_data_discover()
    assert got['errors'] == []
    assert got['records'][0].name == 'store'
    assert got['records'][0].package == 'sample_pkg'


class _Point:
    def __init__(self, value, payload):
        self.value = value
        self.name = value.partition(':')[0]
        self._payload = payload

    def load(self):
        return self._payload
