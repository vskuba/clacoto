"""Checks for `clacoto_stats_sections`: entry-point discovery is failure-soft, collect is time-boxed,
a broken/slow section degrades to one "unavailable" line, and the model folds a section in. The
plugin-mode sidecar (`.clacoto/stats_sections.json`) is the second discovery source — an installed
Claude Code plugin has no pip entry points, so the hourly refresh reads the sidecar instead. A
discovered registration carries the `plugin` name (the menu folds a plugin's pages under it), and
the `clacoto.retro_sources` group / sidecar rows feed the base's Retro section records.

Search: clacoto_stats_sections tests, fake report section entry point, unavailable section degrade,
plugin sidecar section discovery, fake installed plugin tree, retro sources discovery, plugin name.
"""
import importlib.metadata
import json
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import clacoto_tools.path
import clacoto.clacoto.clacoto_stats_sections as cs
from clacoto.tool_.tool_stats import _tool_stats_aggregate, tool_stats_model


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
    assert found[0]['description'] == ''      # not declared — normalization still fills the key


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
    assert one['description'] == ''           # an optional summary: absent — the title stands alone


def test_widget_hidden_default_rides_the_seam(monkeypatch):
    """A section spec may mark a pre-made block hidden by default; the flag and the data ride
    discovery/collect unchanged so the dashboard can list it under Add block and never lose it."""
    reg = _registration(widgets=[{'type': 'kpi', 'metric': 'runs', 'title': 'Runs',
                                 'hidden': True}])
    _points(monkeypatch, [_Point('subagents', reg)])
    found = cs.clacoto_stats_sections()
    assert found[0]['widgets'][0]['hidden'] is True
    sec = cs.clacoto_stats_sections_collect({'now': time.time()}, [found[0]])[0]
    assert sec['widgets'][0]['hidden'] is True
    assert sec['data']          # the hidden block's buckets are still in the model


def test_containers_ride_the_seam(monkeypatch):
    """A section's default containers pass discovery into the collected model, normalized:
    unique ids, trimmed titles (empty means titleless), a clamped 12-column width and widget ids."""
    reg = _registration(widgets=[{'type': 'kpi', 'metric': 'runs', 'title': 'Runs', 'id': 'runs'},
                                 {'type': 'list', 'title': 'Notes', 'id': 'notes'}],
                        containers=[
                            {'id': ' charts ', 'title': ' Charts ', 'w': 99,
                             'blocks': ['runs', 'notes']},
                            {'id': 'charts', 'title': 'duplicate', 'w': 4, 'blocks': ['runs']},
                            {'id': '', 'title': 'no id', 'blocks': ['runs']},
                            {'id': 'notes', 'w': 'bad', 'blocks': ['notes', '', 7]},
                        ])
    _points(monkeypatch, [_Point('subagents', reg)])
    found = cs.clacoto_stats_sections()
    assert found[0]['containers'] == [
        {'id': 'charts', 'title': 'Charts', 'w': 12, 'blocks': ['runs', 'notes']},
        {'id': 'notes', 'title': '', 'w': 12, 'blocks': ['notes']},
    ]
    sec = cs.clacoto_stats_sections_collect({'now': time.time()}, [found[0]])[0]
    assert sec['containers'] == found[0]['containers']


def test_containers_are_optional_and_not_in_collect_without_them(monkeypatch):
    """An older registration without containers keeps its exact shape; the renderer's fallback
    still lays out the page."""
    _points(monkeypatch, [_Point('subagents', _registration())])
    found = cs.clacoto_stats_sections()
    assert 'containers' not in found[0]
    sec = cs.clacoto_stats_sections_collect({'now': time.time()}, [found[0]])[0]
    assert 'containers' not in sec


def test_description_rides_the_seam(monkeypatch):
    """Model 17 (owner 19.12): a declared one-line description passes discovery into the collected
    report-model section — the page reads it next to the title (the dropped `Reset layout` place)."""
    reg = _registration(description='  Cards the robot agents ran  ')
    _points(monkeypatch, [_Point('subagents', reg)])
    found = cs.clacoto_stats_sections()
    assert found[0]['description'] == 'Cards the robot agents ran'      # normalized: trimmed
    sec = cs.clacoto_stats_sections_collect({'now': time.time()}, [found[0]])[0]
    assert sec['description'] == 'Cards the robot agents ran'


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
    # The model carries the section's bucket; the SELECTED project list is the base registry's answer,
    # so a key an extension invented is not offered as a project (owner 19.12).
    assert 'projX' in model['meta']['project_keys']
    assert 'projX' not in model['meta']['projects']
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


def test_sidecar_discovers_a_plugin_section(tmp_path, monkeypatch):
    """With no pip entry points, an enabled installed plugin's sidecar still yields its section."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch)
    found = cs.clacoto_stats_sections()
    assert len(found) == 1
    assert found[0]['id'] == 'subagents' and found[0]['title'] == 'Subagents'
    assert callable(found[0]['collect']) and found[0]['widgets'][0]['type'] == 'kpi'


def test_sidecar_entry_point_wins_a_duplicate_id(tmp_path, monkeypatch):
    """The pip entry point is canonical: a sidecar section with the same id does not double it."""
    _points(monkeypatch, [_Point('subagents', _registration(id='subagents', title='from-ep'))])
    _fake_plugin(tmp_path, monkeypatch)
    found = cs.clacoto_stats_sections()
    assert len(found) == 1 and found[0]['title'] == 'from-ep'


def test_sidecar_disabled_plugin_is_skipped(tmp_path, monkeypatch):
    """A plugin turned off in the settings contributes nothing (the floors' enabled decision)."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, enabled=False)
    assert cs.clacoto_stats_sections() == []


def test_sidecar_without_clacoto_dependency_is_skipped(tmp_path, monkeypatch):
    """A plugin that does not depend on clacoto is not a clacoto extension — its sidecar is ignored."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, depends=False)
    assert cs.clacoto_stats_sections() == []


def test_sidecar_broken_json_is_failure_soft(tmp_path, monkeypatch):
    """An unreadable sidecar degrades to nothing, never a crash."""
    _points(monkeypatch, [])
    install, _mod = _fake_plugin(tmp_path, monkeypatch)
    (install / '.clacoto' / 'stats_sections.json').write_text('not json', encoding='utf-8')
    assert cs.clacoto_stats_sections() == []


def test_sidecar_wrong_contract_is_skipped(tmp_path, monkeypatch):
    """An unknown sidecar contract version is not understood — skipped."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, sidecar={'contract': 99, 'sections': []})
    assert cs.clacoto_stats_sections() == []


def test_sidecar_missing_module_is_failure_soft(tmp_path, monkeypatch):
    """A sidecar naming a module that does not import degrades to nothing."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch,
                 sidecar={'contract': 1, 'sections': [
                     {'name': 'x', 'path': 'scripts', 'module': 'no_such_module_xyz', 'factory': 'f'}]})
    assert cs.clacoto_stats_sections() == []


def test_sidecar_factory_raise_is_failure_soft(tmp_path, monkeypatch):
    """A factory that throws drops its section, never breaks discovery."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, module_src='def subagents():\n    raise RuntimeError("boom")\n')
    assert cs.clacoto_stats_sections() == []


def test_sidecar_slow_factory_is_timeboxed(tmp_path, monkeypatch):
    """A factory past the time-box is abandoned and its section dropped."""
    _points(monkeypatch, [])
    monkeypatch.setattr(cs, 'CLACOTO_STATS_SECTION_TIMEOUT_S', 0.05)
    _fake_plugin(tmp_path, monkeypatch,
                 module_src='import time\ndef subagents():\n    time.sleep(0.5)\n    return {}\n')
    assert cs.clacoto_stats_sections() == []


def test_sidecar_path_escape_is_rejected(tmp_path, monkeypatch):
    """A sidecar path pointing outside the install path is refused (no arbitrary sys.path entry)."""
    _points(monkeypatch, [])
    install, mod = _fake_plugin(tmp_path, monkeypatch)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / (mod + '.py')).write_text('def subagents():\n    return {}\n', encoding='utf-8')
    (install / '.clacoto' / 'stats_sections.json').write_text(json.dumps(
        {'contract': 1, 'sections': [
            {'name': 'x', 'path': '../outside', 'module': mod, 'factory': 'subagents'}]}),
        encoding='utf-8')
    assert cs.clacoto_stats_sections() == []


def test_plugin_retro_channels_come_from_the_sidecar(tmp_path, monkeypatch):
    """The optional retro_channels rows of an enabled plugin's sidecar reach the retro reader."""
    _points(monkeypatch, [])
    rows = [
        {'name': 'toy', 'tool': 'Bash', 'out': '^toytask', 'in': '^toytask wait'},
        {'name': 'toy-file', 'tool': 'Read', 'in': 'answer'},
    ]
    _fake_plugin(tmp_path, monkeypatch, sidecar={
        'contract': 1, 'sections': [], 'retro_channels': rows})
    assert cs._plugin_retro_channels() == rows
    monkeypatch.setattr(cs, '_plugin_newest_installs', lambda: {})
    assert cs._plugin_retro_channels() == rows


def test_plugin_console_scripts_come_from_the_sidecar(tmp_path, monkeypatch):
    """The optional console_scripts rows of an enabled plugin's sidecar reach the name resolver
    with the registry plugin name attached; junk and repeats drop."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, sidecar={
        'contract': 1, 'sections': [], 'console_scripts': ['toy-cli', ' toy-board ', 'toy-board', '', 42]})
    assert cs.clacoto_stats_plugin_console_scripts() == [('toy-cli', 'fake-ext'), ('toy-board', 'fake-ext')]
    monkeypatch.setattr(cs, '_plugin_newest_installs', lambda: {})
    assert cs.clacoto_stats_plugin_console_scripts() == [('toy-cli', 'fake-ext'), ('toy-board', 'fake-ext')]


def test_plugin_tool_roots_come_from_the_sidecar(tmp_path, monkeypatch):
    """The optional tool_roots resolve inside the install path — the stats origin reads them."""
    _points(monkeypatch, [])
    install, _mod = _fake_plugin(tmp_path, monkeypatch)
    roots = cs.clacoto_stats_plugin_tool_roots()
    assert roots == [str((install / 'scripts').resolve())]


def test_plugin_tool_root_rows_name_the_plugin(tmp_path, monkeypatch):
    """The rows carry the registry plugin name — the search floor's Retro chip reads it."""
    _points(monkeypatch, [])
    install, _mod = _fake_plugin(tmp_path, monkeypatch, name='fake-ext')
    assert cs.clacoto_stats_plugin_tool_root_rows() == [(install.resolve() / 'scripts', 'fake-ext')]


def test_plugin_tool_roots_take_the_newest_record_only(tmp_path, monkeypatch):
    """Several installed records per plugin — only the newest version's sidecar roots count.

    The cache keeps old versions and the registry can list them all; a stale record declares
    the same namespaces at an old path. The version wins over the update stamps; a name absent
    from the readable records keeps its rows (no filtering, not a guess).
    """
    _points(monkeypatch, [])
    home = tmp_path / 'home'
    (home / '.claude' / 'plugins').mkdir(parents=True)
    installs = {}
    for ver in ('0.1.5', '0.1.9'):
        install = tmp_path / 'install' / ver
        (install / '.claude-plugin').mkdir(parents=True)
        (install / '.clacoto').mkdir()
        (install / 'scripts').mkdir()
        (install / '.claude-plugin' / 'plugin.json').write_text(
            json.dumps({'name': 'fake-ext', 'dependencies': ['clacoto']}), encoding='utf-8')
        (install / '.clacoto' / 'stats_sections.json').write_text(
            json.dumps({'contract': 1, 'tool_roots': ['scripts']}), encoding='utf-8')
        installs[ver] = install
    # the OLD record is the last-updated one: the version must win the pick
    (home / '.claude' / 'plugins' / 'installed_plugins.json').write_text(json.dumps({'plugins': {
        'fake-ext@mp': [
            {'installPath': str(installs['0.1.9']), 'version': '0.1.9',
             'lastUpdated': '2026-01-01T00:00:00.000Z'},
            {'installPath': str(installs['0.1.5']), 'version': '0.1.5',
             'lastUpdated': '2026-12-01T00:00:00.000Z'}]}}), encoding='utf-8')
    (home / '.claude' / 'settings.json').write_text(
        json.dumps({'enabledPlugins': {'fake-ext@mp': True}}), encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.chdir(tmp_path)

    assert cs.clacoto_stats_plugin_tool_roots() == [str((installs['0.1.9'] / 'scripts').resolve())]


def test_plugin_tool_roots_stay_when_records_are_unreadable(tmp_path, monkeypatch):
    """No readable records (a wheel ships no `clacoto_path`, a broken registry): no filtering.

    The newest-record rule is a refinement, not a check — with nothing to compare, the sidecar
    rows the plugin checks already let through stand, deduplicated by real path.
    """
    _points(monkeypatch, [])
    install, _mod = _fake_plugin(tmp_path, monkeypatch)
    monkeypatch.setattr(cs, '_plugin_newest_installs', lambda: {})
    assert cs.clacoto_stats_plugin_tool_root_rows() == [(install.resolve() / 'scripts', 'fake-ext')]


def test_plugin_tool_roots_dedup_by_real_path(tmp_path, monkeypatch):
    """Two sidecar rows naming the same directory — one row survives."""
    _points(monkeypatch, [])
    install, _mod = _fake_plugin(tmp_path, monkeypatch)
    (install / '.clacoto' / 'stats_sections.json').write_text(json.dumps(
        {'contract': 1, 'tool_roots': ['scripts', os.path.join('scripts', '..') + os.sep + 'scripts']}),
        encoding='utf-8')
    assert cs.clacoto_stats_plugin_tool_root_rows() == [(install.resolve() / 'scripts', 'fake-ext')]


def test_model_folds_a_sidecar_section_and_overview_kpi(tmp_path, monkeypatch):
    """The model discovers the sidecar section; the Overview stays its six health tiles (20.12).

    The redesign stopped the extension-KPI fold: a plugin's first KPI rides its own page only, the
    Overview answers with the tiles, the flags and the load. The fold's old ids must not appear.
    """
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch)
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=time.time(), catalog=[],
                             usage_path=str(tmp_path / 'u.jsonl'),
                             recipes_path=str(tmp_path / 'r.jsonl'),
                             missing_path=str(tmp_path / 'm.jsonl'),
                             journal_path=str(tmp_path / 'j.jsonl'),
                             tokens_cache_path=str(tmp_path / 't.json'))
    ids = [s['id'] for s in model['sections']]
    assert 'subagents' in ids
    overview = next(s for s in model['sections'] if s['id'] == 'overview')
    assert not [w for w in overview['widgets'] if str(w.get('id', '')).startswith('ext_')]
    tiles = {w['id'] for w in overview['widgets'] if w['type'] == 'kpi'}
    assert tiles == {'integrate_ok', 'denies_converted', 'tests_full_ok', 'tool_fails',
                     'not_found', 'human_wait'}


# --- the plugin name: the menu folds a plugin's sections under its real name --------------------

def test_discovery_carries_the_plugin_name(monkeypatch):
    """An entry-point section knows the distribution it was discovered under."""
    point = _Point('subagents', _registration())
    point.dist = _Dist('clacoto-fake')
    _points(monkeypatch, [point])
    assert cs.clacoto_stats_sections()[0]['plugin'] == 'clacoto-fake'


def test_plugin_name_falls_back_to_module_metadata(monkeypatch):
    """No `point.dist` (older readers): the top-level module maps through the installed dists."""
    point = _Point('subagents', _registration())
    point.module = 'fake_ext_pkg.stats'
    _points(monkeypatch, [point])
    monkeypatch.setattr(importlib.metadata, 'packages_distributions',
                        lambda: {'fake_ext_pkg': ['clacoto-fake']})
    assert cs.clacoto_stats_sections()[0]['plugin'] == 'clacoto-fake'


def test_plugin_name_empty_without_any_metadata(monkeypatch):
    """No dist, no module, no mapping — an empty plugin name, never a crash."""
    _points(monkeypatch, [_Point('subagents', _registration())])
    monkeypatch.setattr(importlib.metadata, 'packages_distributions', lambda: {})
    assert cs.clacoto_stats_sections()[0]['plugin'] == ''


def test_sidecar_section_carries_the_plugin_name(tmp_path, monkeypatch):
    """The plugin-mode route names the plugin from the registry entry."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, name='clacoto-fake')
    found = cs.clacoto_stats_sections()
    assert found[0]['plugin'] == 'clacoto-fake'


def test_collected_section_head_carries_plugin():
    """The folded report-model section keeps the plugin name for the renderer."""
    sections = cs.clacoto_stats_sections_collect(
        {'now': time.time()}, [_registration(plugin='clacoto-fake')])
    assert sections[0]['plugin'] == 'clacoto-fake'


# --- the retro sources: the extension records behind the base's Retro section -------------------

def test_retro_sources_normalizes_records(monkeypatch):
    """A source callable(window) -> list: rows land normalized, junk rows drop."""
    def collect(window):
        assert window['days'] == 30            # the base's window: days is an INT length
        return [{'ts': 100.0, 'items': {'suggestions': ['x']}},
                {'ts': 'bad', 'items': {}},    # a broken stamp drops the row
                {'ts': 0, 'items': {}},        # no stamp — drops
                {'ts': 200.0, 'items': 'not a dict'},   # a wrong items shape empties
                'not a dict']                  # a non-dict row drops
    _retro_points(monkeypatch, [_Point('dsh', collect)])
    out = cs.clacoto_retro_sources({'days': 30, 'since': 0, 'until': 0, 'now': 0})
    assert out[0] == {'ts': 100.0, 'project': '', 'session': '', 'card': '', 'source': '',
                      'items': {'suggestions': ['x']}}
    assert out[1]['items'] == {} and out[1]['ts'] == 200.0
    assert len(out) == 2


def test_retro_sources_broken_and_slow_are_dropped(monkeypatch):
    """Failure-soft: a throwing or overrunning source contributes nothing, never a crash."""
    monkeypatch.setattr(cs, 'CLACOTO_STATS_SECTION_TIMEOUT_S', 0.05)

    def _boom(window):
        raise RuntimeError('store gone')

    def _slow(window):
        time.sleep(0.5)
        return [{'ts': 1.0}]
    _retro_points(monkeypatch, [_Point('boom', _boom), _Point('slow', _slow),
                                _Point('good', lambda w: [{'ts': 5.0, 'items': {}}]),
                                _Point('not-callable', 'a string')])
    out = cs.clacoto_retro_sources({})
    assert [r['ts'] for r in out] == [5.0]


def test_retro_sources_sidecar_row(tmp_path, monkeypatch):
    """The plugin mode declares retro sources as `retro_sources` rows of the stats sidecar."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch)
    out = cs.clacoto_retro_sources({'days': 30})
    assert out == [{'ts': 1234.0, 'project': '/u/proj', 'session': '', 'card': 'c1',
                    'source': 'card', 'items': {'suggestions': ['do it']}}]


def test_retro_sources_sidecar_path_escape_is_rejected(tmp_path, monkeypatch):
    """A retro_sources row pointing outside the install path is refused like a section row."""
    _points(monkeypatch, [])
    install, mod = _fake_plugin(tmp_path, monkeypatch)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / (mod + '.py')).write_text(
        'def retro_source(window):\n    return [{"ts": 1.0}]\n', encoding='utf-8')
    (install / '.clacoto' / 'stats_sections.json').write_text(json.dumps(
        {'contract': 1, 'sections': [], 'retro_sources': [
            {'name': 'x', 'path': '../outside', 'module': mod, 'factory': 'retro_source'}]}),
        encoding='utf-8')
    assert cs.clacoto_retro_sources({}) == []


def test_retro_sources_none_installed_is_empty(monkeypatch):
    """The absent-plugin case the owner asked for: no sources — an empty list, no crash."""
    _retro_points(monkeypatch, [])
    assert cs.clacoto_retro_sources({'days': 30, 'now': time.time()}) == []


def test_model_retro_section_merges_contributed_records(tmp_path, monkeypatch):
    """The base Retro section: Usage right after Recipes, the seam window rides, records land.

    The window the sources receive carries `days` as the INT length (the shape that once made a
    plugin collect raise a TypeError) — a source must never subscript it.
    """
    def _fake_sources():
        now = time.time()
        # The same intent from two cards — in the machine-wide report a repeated intent is a
        # candidate; a one-off note is not (project_usage_contract.md § 3). The decisions engine groups them into one row.
        return [{'ts': now - 60, 'project': '/u/proj-b', 'card': 'c1', 'session': '',
                 'source': 'card', 'items': {'searched_not_found': ['merge two jsonl files'],
                                             'suggestions': ['add a jsonl merger']}},
                {'ts': now - 40, 'project': '/u/proj-b', 'card': 'c2', 'session': '',
                 'source': 'card', 'items': {'searched_not_found': ['merge two jsonl files']}}]
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_retro_signal_all_records',
                        lambda window=None: _fake_sources())
    monkeypatch.setattr('clacoto.tool_.tool_stats_retro._retro_nearest', lambda query: '')
    model = _model(tmp_path, monkeypatch)
    retro = next(s for s in model['sections'] if s['id'] == 'retro')
    # owner 19.12: Time took order 5 (between Recipes and Retro), Retro moved to 6
    assert retro['group'] == 'Usage' and retro['order'] == 6
    assert 'merge two jsonl files' in {d['title'] for d in retro['decisions']['decisions']}
    assert 'gaps' not in retro['items']
    # The candidate is a decision: the stable 12-hex id keys the row, marks bucket it per
    # day×project, and the two records merged into ONE row (one engine, no double list).
    merge_rows = [one for one in retro['decisions']['decisions']
                  if one['title'] == 'merge two jsonl files']
    assert len(merge_rows) == 1
    gid = merge_rows[0]['id']
    assert len(gid) == 12 and all(c in '0123456789abcdef' for c in gid)
    assert merge_rows[0]['kind'] in ('create', 'improve_description')
    assert retro['decisions']['counts']['by_source']['contributed'] >= 1
    assert 'add a jsonl merger' in {r['text'] for r in retro['items']['suggestions'].values()}
    # B2: a non-empty Retro section aggregates without choking on its heat-map vectors
    agg = _tool_stats_aggregate(model, 'retro', model['days'])
    assert agg['metrics'].get('signals', 0) >= 0
    assert isinstance(agg['metrics'].get('records_h'), list)
    # the Overview answers through the flags rule that reads the retro store, not a KPI fold
    overview = next(s for s in model['sections'] if s['id'] == 'overview')
    flags = next(w for w in overview['widgets'] if w['type'] == 'flags')
    assert any(r['id'] == 'retro' for r in flags['rules'])


def test_model_extension_section_carries_plugin(tmp_path, monkeypatch):
    """A folded extension section keeps its plugin name in the model (the menu's second level)."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, name='clacoto-fake')
    model = _model(tmp_path, monkeypatch)
    sec = next(s for s in model['sections'] if s['id'] == 'subagents')
    assert sec['plugin'] == 'clacoto-fake'


def test_model_a_base_section_id_owns_the_page(tmp_path, monkeypatch):
    """A plugin registered under a BASE section id does not double the base's page.

    The rule reads ids, never names: an older plugin build that still ships its own Retro page
    drops, the base keeps its ONE copy, and the Overview gains no KPI from the loser.
    """
    _points(monkeypatch, [_Point('retro', _registration(id='retro', title='Subagent retro',
                                                        group='Usage'))])
    model = _model(tmp_path, monkeypatch)
    ids = [s['id'] for s in model['sections']]
    assert ids.count('retro') == 1
    retro = next(s for s in model['sections'] if s['id'] == 'retro')
    assert retro.get('plugin', '') == '' and any(w['type'] == 'verdict' for w in retro['widgets'])
    overview = next(s for s in model['sections'] if s['id'] == 'overview')
    assert not [w for w in overview['widgets'] if str(w.get('id', '')).startswith('ext_retro_')]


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


# --- the plugin-mode sidecar: a fake installed Claude Code plugin tree -------------------------

def _fake_plugin(tmp_path, monkeypatch, *, enabled=True, depends=True, sidecar=None, module_src=None,
                 name='fake-ext'):
    """Build an installed-plugin tree (registry + settings + manifest + sidecar) under a temp HOME.

    The real `clacoto_path` helpers read it: the enabled decision, the registry, the manifest
    dependency. `sys.path` is snapshotted so the sidecar import leaves no residue; the autouse
    module-cache fixture evicts the module imported from this temp install tree.
    Returns `(install_path, module_name)`.
    """
    home = tmp_path / 'home'
    install = tmp_path / 'install'
    (install / '.claude-plugin').mkdir(parents=True)
    (install / '.clacoto').mkdir()
    (install / 'scripts').mkdir()
    mod_name = 'fake_ext_' + uuid.uuid4().hex[:8]
    src = module_src if module_src is not None else (
        "def subagents():\n"
        "    return {'contract': 1, 'id': 'subagents', 'title': 'Subagents', 'group': 'Extensions',\n"
        "            'order': 9, 'collect': lambda w: {'data': {}},\n"
        "            'widgets': [{'type': 'kpi', 'id': 'cards', 'metric': 'cards', 'label': 'Cards'}]}\n"
        "def retro_source(window):\n"
        "    return [{'ts': 1234.0, 'project': '/u/proj', 'card': 'c1', 'source': 'card',\n"
        "            'items': {'suggestions': ['do it']}}]\n")
    (install / 'scripts' / (mod_name + '.py')).write_text(src, encoding='utf-8')
    (install / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': name, 'dependencies': ['clacoto@clacoto'] if depends else []}),
        encoding='utf-8')
    if sidecar is None:
        sidecar = {'contract': 1,
                   'sections': [{'name': 'subagents', 'path': 'scripts', 'module': mod_name,
                                 'factory': 'subagents'}],
                   'retro_sources': [{'name': 'dsh', 'path': 'scripts', 'module': mod_name,
                                      'factory': 'retro_source'}],
                   'tool_roots': ['scripts']}
    (install / '.clacoto' / 'stats_sections.json').write_text(json.dumps(sidecar), encoding='utf-8')
    claude = home / '.claude'
    (claude / 'plugins').mkdir(parents=True)
    (claude / 'settings.json').write_text(
        json.dumps({'enabledPlugins': {f'{name}@mp': enabled}}), encoding='utf-8')
    (claude / 'plugins' / 'installed_plugins.json').write_text(
        json.dumps({'plugins': {f'{name}@mp': [{'installPath': str(install)}]}}), encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, 'path', list(sys.path))
    return install, mod_name


# --- helpers: the model, the stand-in dist, the retro-group points ------------------------------


def _model(tmp_path, monkeypatch, **over):
    return tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=time.time(), catalog=[],
                            usage_path=str(tmp_path / 'u.jsonl'),
                            recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(tmp_path / 'm.jsonl'),
                            journal_path=str(tmp_path / 'j.jsonl'),
                            tokens_cache_path=str(tmp_path / 't.json'),
                            outcome_cache_path=str(tmp_path / 'o.json'), **over)


class _Dist:
    """A stand-in `point.dist` (Python 3.13+ exposes the distribution on the point)."""

    def __init__(self, name):
        self.name = name


def _retro_points(monkeypatch, points):
    """Points for the retro group only (the sections group stays empty)."""
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group=None: (points if group == cs.CLACOTO_RETRO_SOURCES_GROUP
                                            else []))
