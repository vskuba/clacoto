"""Checks for `clacoto_stats_sections`: entry-point discovery is failure-soft, collect is time-boxed,
a broken/slow section degrades to one "unavailable" line, and the model folds a section in.

Search: clacoto_stats_sections tests, fake report section entry point, unavailable section degrade.
"""
import importlib.metadata
import time
from datetime import datetime

import clacoto.clacoto.clacoto_stats_sections as cs
from clacoto.tool_.tool_stats import tool_stats_model


def test_discovery_normalizes_a_registration(monkeypatch):
    """A dict registration becomes the fixed schema; collect and widgets ride through."""
    _points(monkeypatch, [_Point('subagents', _registration())])
    found = cs.clacoto_stats_sections()
    assert len(found) == 1
    assert found[0]['id'] == 'subagents'
    assert found[0]['title'] == 'Subagents'
    assert found[0]['group'] == 'Extensions'
    assert found[0]['order'] == 9
    assert callable(found[0]['collect'])
    assert found[0]['widgets'][0]['type'] == 'kpi'


def test_callable_registration_is_called(monkeypatch):
    """An entry point may resolve to a factory returning the registration."""
    _points(monkeypatch, [_Point('subagents', lambda: _registration(id='made'))])
    assert cs.clacoto_stats_sections()[0]['id'] == 'made'


def test_defaults_fill_group_order_and_title(monkeypatch):
    """A minimal registration gets the default group/order and the id as its title."""
    _points(monkeypatch, [_Point('bare', {'contract': 1, 'id': 'bare', 'collect': _collect_ok,
                                          'widgets': [{'type': 'list'}]})])
    one = cs.clacoto_stats_sections()[0]
    assert one['group'] == cs.CLACOTO_STATS_SECTIONS_GROUP_DEFAULT
    assert one['order'] == cs.CLACOTO_STATS_SECTIONS_ORDER_DEFAULT
    assert one['title'] == 'bare'


def test_bad_registrations_are_dropped(monkeypatch):
    """Failure-soft: wrong contract, non-dict, throwing load, non-callable collect, no widgets."""
    _points(monkeypatch, [
        _Point('bad_contract', _registration(contract=99)),
        _Point('not_dict', 'a string'),
        _Point('broken', RuntimeError('boom')),
        _Point('no_collect', _registration(collect='not callable')),
        _Point('no_widgets', _registration(widgets=[])),
        _Point('good', _registration(id='good'))])
    assert [one['id'] for one in cs.clacoto_stats_sections()] == ['good']


def test_duplicate_ids_count_once(monkeypatch):
    """One registration per id; the first wins."""
    _points(monkeypatch, [_Point('a', _registration(id='dup', title='first')),
                          _Point('b', _registration(id='dup', title='second'))])
    found = cs.clacoto_stats_sections()
    assert len(found) == 1 and found[0]['title'] == 'first'


def test_entry_points_failure_is_empty_not_a_crash(monkeypatch):
    """No metadata backend / a broken install discovers nothing, never raises."""
    def _boom(group=None):
        raise RuntimeError('no backend')
    monkeypatch.setattr(importlib.metadata, 'entry_points', _boom)
    assert cs.clacoto_stats_sections() == []
    assert cs.clacoto_stats_sections_collect({'now': time.time()}) == []


def test_collect_success_builds_a_section():
    """A good collect lands its data/items/widgets in the report-model section shape."""
    now = time.time()
    sections = cs.clacoto_stats_sections_collect({'now': now}, [_registration()])
    assert len(sections) == 1
    sec = sections[0]
    assert {'id', 'title', 'group', 'order', 'data', 'items', 'widgets'} <= set(sec)
    day = datetime.fromtimestamp(now).strftime('%Y-%m-%d')
    assert sec['data'][day]['projX']['runs'] == 5
    assert sec['items']['note']['0']['label'] == 'hi'
    assert sec['widgets'][0]['type'] == 'kpi'


def test_collect_raise_degrades_to_unavailable():
    """A throwing collect becomes ONE unavailable line naming the error class — never a crash."""
    def _boom(window):
        raise ValueError('store is broken')
    sections = cs.clacoto_stats_sections_collect({'now': time.time()},
                                                 [_registration(collect=_boom)])
    sec = sections[0]
    assert sec['data'] == {}
    assert sec['widgets'][0]['type'] == 'list'
    row = sec['items']['unavailable']['0']
    assert row['reason'] == 'unavailable'
    assert row['error'] == 'ValueError'


def test_collect_timeout_degrades_to_unavailable(monkeypatch):
    """A collect past the time-box is abandoned and degrades to a TimeoutError line."""
    monkeypatch.setattr(cs, 'CLACOTO_STATS_SECTION_TIMEOUT_S', 0.05)

    def _slow(window):
        time.sleep(0.5)
        return {'data': {}}
    sections = cs.clacoto_stats_sections_collect({'now': time.time()},
                                                 [_registration(collect=_slow)])
    assert sections[0]['items']['unavailable']['0']['error'] == 'TimeoutError'


def test_collect_wrong_shape_is_empty_not_unavailable():
    """A collect returning a non-dict yields empty data/items, still a valid (empty) section."""
    sections = cs.clacoto_stats_sections_collect({'now': time.time()},
                                                 [_registration(collect=lambda w: 'nonsense')])
    sec = sections[0]
    assert sec['data'] == {} and sec['items'] == {}
    assert sec['widgets'][0]['type'] == 'kpi'      # the registration's widgets, not 'unavailable'


def test_collect_dedups_by_id():
    """Two registrations with one id collect once (first wins)."""
    sections = cs.clacoto_stats_sections_collect({'now': time.time()},
                                                 [_registration(id='dup'), _registration(id='dup')])
    assert len(sections) == 1


def test_model_folds_a_discovered_section(tmp_path, monkeypatch):
    """tool_stats_model discovers a fake section, folds its buckets, and lists its project."""
    _points(monkeypatch, [_Point('subagents', _registration())])
    now = time.time()
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=now, catalog=[],
                             usage_path=str(tmp_path / 'u.jsonl'),
                             recipes_path=str(tmp_path / 'r.jsonl'),
                             missing_path=str(tmp_path / 'm.jsonl'),
                             journal_path=str(tmp_path / 'j.jsonl'),
                             tokens_cache_path=str(tmp_path / 't.json'))
    ids = [s['id'] for s in model['sections']]
    assert 'subagents' in ids
    sec = next(s for s in model['sections'] if s['id'] == 'subagents')
    day = datetime.fromtimestamp(now).strftime('%Y-%m-%d')
    assert sec['data'][day]['projX']['runs'] == 5
    assert 'projX' in model['meta']['projects']
    assert day in model['days']


def test_model_broken_section_degrades_without_breaking(tmp_path, monkeypatch):
    """A broken extension section shows 'unavailable' and the base report still builds."""
    def _boom(window):
        raise RuntimeError('host down')
    _points(monkeypatch, [_Point('subagents', _registration(collect=_boom))])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=time.time(), catalog=[],
                             usage_path=str(tmp_path / 'u.jsonl'),
                             recipes_path=str(tmp_path / 'r.jsonl'),
                             missing_path=str(tmp_path / 'm.jsonl'),
                             journal_path=str(tmp_path / 'j.jsonl'),
                             tokens_cache_path=str(tmp_path / 't.json'))
    sec = next(s for s in model['sections'] if s['id'] == 'subagents')
    assert sec['items']['unavailable']['0']['error'] == 'RuntimeError'
    assert any(s['id'] == 'overview' for s in model['sections'])   # the base report is intact


def _collect_ok(window):
    day = datetime.fromtimestamp(window['now']).strftime('%Y-%m-%d')
    return {'data': {day: {'projX': {'runs': 5}}}, 'items': {'note': {'0': {'label': 'hi'}}}}


def _registration(**over):
    base = {'contract': 1, 'id': 'subagents', 'title': 'Subagents', 'group': 'Extensions',
            'order': 9, 'collect': _collect_ok,
            'widgets': [{'type': 'kpi', 'metric': 'runs', 'title': 'Runs'}]}
    base.update(over)
    return base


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
                        lambda group=None: points if group == cs.CLACOTO_STATS_SECTIONS_GROUP else [])