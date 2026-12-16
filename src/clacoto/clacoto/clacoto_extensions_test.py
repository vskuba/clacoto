"""Checks for `clacoto_extensions`: entry-point discovery is failure-soft and version-gated.

Search: clacoto_extensions tests, entry point discovery fixtures.
"""
import importlib.metadata

from clacoto.clacoto import clacoto_extensions as ce


def test_discovery_normalizes_a_registration_and_resolves_roots(tmp_path, monkeypatch):
    """A dict registration becomes the fixed schema; its tool roots resolve to existing dirs."""
    _points(monkeypatch, [_Point('ext_one', _registration(tmp_path))])

    found = ce.clacoto_extensions()

    assert len(found) == 1
    assert found[0]['name'] == 'ext-one'
    assert found[0]['tool_roots'] == [(tmp_path / 'src').resolve()]
    assert ce.clacoto_extensions_tool_roots() == [(tmp_path / 'src').resolve()]


def test_callable_registration_is_called(tmp_path, monkeypatch):
    """An entry point may resolve to a factory returning the registration."""
    _points(monkeypatch, [_Point('ext_one', lambda: _registration(tmp_path))])
    assert ce.clacoto_extensions()[0]['name'] == 'ext-one'


def test_wrong_contract_non_dict_and_broken_load_are_dropped(tmp_path, monkeypatch):
    """Failure-soft: a wrong contract, a non-dict and a throwing entry point are 'not present'."""
    _points(monkeypatch, [
        _Point('bad_contract', _registration(tmp_path, contract=99)),
        _Point('not_dict', 'a string'),
        _Point('broken', RuntimeError('boom')),
        _Point('good', _registration(tmp_path, name='good'))])

    found = ce.clacoto_extensions()

    assert [one['name'] for one in found] == ['good']


def test_newer_min_base_version_is_skipped(tmp_path, monkeypatch):
    """An extension needing a newer base than installed is skipped, not crashed."""
    _points(monkeypatch, [_Point('needs_new', _registration(tmp_path, min_base_version='0.2')),
                          _Point('fits', _registration(tmp_path, name='fits', min_base_version='0.1'))])
    assert [one['name'] for one in ce.clacoto_extensions()] == ['fits']


def test_duplicate_names_count_once_and_missing_roots_filter(tmp_path, monkeypatch):
    """One registration per name; a tool root that is not a directory is dropped."""
    _points(monkeypatch, [
        _Point('a', _registration(tmp_path, name='dup')),
        _Point('b', _registration(tmp_path, name='dup')),
        _Point('c', _registration(tmp_path, name='ghost',
                                  tool_roots=[str(tmp_path / 'absent')]))])

    found = ce.clacoto_extensions()

    assert [one['name'] for one in found] == ['dup', 'ghost']
    assert next(one for one in found if one['name'] == 'ghost')['tool_roots'] == []


def test_entry_points_failure_is_empty_not_a_crash(monkeypatch):
    """No metadata backend / a broken install discovers nothing, never raises."""
    def _boom(group=None):
        raise RuntimeError('no backend')
    monkeypatch.setattr(importlib.metadata, 'entry_points', _boom)
    assert ce.clacoto_extensions() == []
    assert ce.clacoto_extensions_tool_roots() == []


def test_version_tuple_ignores_suffixes():
    """`X.Y[.Z]` compares as ints; a trailing suffix or junk part does not break the gate."""
    assert ce._version_tuple('0.2') == (0, 2)
    assert ce._version_tuple('0.2.1rc1') == (0, 2, 1)
    assert ce._version_tuple('0.2') > ce._version_tuple('0.1.9')


class _Point:
    """A stand-in entry point: a name and an object to load (or an exception to raise)."""

    def __init__(self, name, obj):
        self.name = name
        self._obj = obj

    def load(self):
        if isinstance(self._obj, Exception):
            raise self._obj
        return self._obj


def _points(monkeypatch, points):
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group=None: points if group == ce.CLACOTO_EXTENSIONS_GROUP else [])
    monkeypatch.setattr(ce, '_base_version', lambda: '0.1.0')


def _registration(tmp_path, **over):
    root = tmp_path / 'src'
    root.mkdir(exist_ok=True)
    base = {'contract': 1, 'name': 'ext-one', 'min_base_version': '0.1',
            'tool_roots': [str(root)]}
    base.update(over)
    return base
