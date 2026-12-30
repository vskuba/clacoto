"""Checks for `clacoto_extensions`: entry-point discovery is failure-soft and version-checked.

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


def test_registration_keeps_retro_channels_rows(tmp_path, monkeypatch):
    """Optional retro_channels rows survive normalization as plain dicts; non-dicts drop."""
    _points(monkeypatch, [_Point('ext_one', _registration(tmp_path, retro_channels=[
        {'name': 'toy', 'tool': 'Bash', 'out': '^toy', 'in': '^toy claim', 'extra': 'dropped'},
        'not-a-row', {'tool': 'Read', 'in': 'answer'},
    ]))])
    found = ce.clacoto_extensions()[0]
    assert found['retro_channels'] == [
        {'name': 'toy', 'tool': 'Bash', 'out': '^toy', 'in': '^toy claim'},
        {'tool': 'Read', 'in': 'answer'},
    ]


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
    """`X.Y[.Z]` compares as ints; a trailing suffix or junk part does not break the check."""
    assert ce._version_tuple('0.2') == (0, 2)
    assert ce._version_tuple('0.2.1rc1') == (0, 2, 1)
    assert ce._version_tuple('0.2') > ce._version_tuple('0.1.9')


def test_min_api_level_defaults_to_zero_and_coerces(tmp_path, monkeypatch):
    """Absent min_api_level is 0 (no requirement); a numeric string coerces; junk degrades to 0."""
    _points(monkeypatch, [
        _Point('absent', _registration(tmp_path, name='absent')),
        _Point('str', _registration(tmp_path, name='str', min_api_level='1')),
        _Point('junk', _registration(tmp_path, name='junk', min_api_level='nonsense'))])
    found = {one['name']: one['min_api_level'] for one in ce.clacoto_extensions()}
    assert found == {'absent': 0, 'str': 1, 'junk': 0}


def test_newer_min_api_level_is_skipped(tmp_path, monkeypatch):
    """An extension needing a newer API level than installed is skipped, not crashed."""
    _points(monkeypatch, [
        _Point('needs_new', _registration(tmp_path, name='needs-new',
                                          min_api_level=ce.CLACOTO_API_LEVEL + 1)),
        _Point('fits', _registration(tmp_path, name='fits', min_api_level=ce.CLACOTO_API_LEVEL))])
    assert [one['name'] for one in ce.clacoto_extensions()] == ['fits']


def test_report_keeps_skipped_registrations_with_reasons(tmp_path, monkeypatch):
    """The report names every entry point — usable and skipped — each with its verdict."""
    _points(monkeypatch, [
        _Point('good', _registration(tmp_path, name='good')),
        _Point('broken', RuntimeError('boom')),
        _Point('bad_contract', _registration(tmp_path, name='bad-contract', contract=99)),
        _Point('needs_new', _registration(tmp_path, name='needs-new',
                                          min_api_level=ce.CLACOTO_API_LEVEL + 1))])
    rows = {one['name']: one for one in ce.clacoto_extensions_report()}
    assert rows['good']['problem'] == ''
    assert rows['broken']['problem'] == 'the registration did not load'
    assert rows['bad_contract']['problem'] == 'not a contract-1 registration dict'
    assert 'needs base API level' in rows['needs-new']['problem']
    assert 'tool_roots' not in rows['broken']          # a non-loading row is name/version/problem only


def test_report_duplicate_name_is_flagged(tmp_path, monkeypatch):
    """The second registration of a name is kept in the report with 'duplicate name'."""
    _points(monkeypatch, [_Point('a', _registration(tmp_path, name='dup')),
                          _Point('b', _registration(tmp_path, name='dup'))])
    rows = ce.clacoto_extensions_report()
    assert rows[0]['problem'] == ''
    assert rows[1]['problem'] == 'duplicate name'


def test_report_carries_the_distribution_version(tmp_path, monkeypatch):
    """A registration's row carries its pip distribution version; '' when unreadable."""
    import types
    point = _Point('ext_one', _registration(tmp_path))
    point.dist = types.SimpleNamespace(version='1.2.3')
    _points(monkeypatch, [point, _Point('no_dist', _registration(tmp_path, name='no-dist'))])
    rows = {one['name']: one['version'] for one in ce.clacoto_extensions_report()}
    assert rows['ext-one'] == '1.2.3'
    assert rows['no-dist'] == ''


def test_installed_reader_lists_distribution_metadata_without_loading(monkeypatch):
    """Installed add-ons come from the distribution metadata, sorted and deduplicated by id."""
    import types
    first = _Point('first', RuntimeError('must not load'))
    first.dist = types.SimpleNamespace(name='zeta-addon', version='2.0.0')
    second = _Point('second', RuntimeError('must not load'))
    second.dist = types.SimpleNamespace(name='alpha-addon', version='1.2.3')
    duplicate = _Point('duplicate', RuntimeError('must not load'))
    duplicate.dist = types.SimpleNamespace(name='alpha-addon', version='1.2.3')
    _points(monkeypatch, [first, duplicate, second])
    assert ce.clacoto_extensions_installed() == [
        {'id': 'alpha-addon', 'version': '1.2.3'},
        {'id': 'zeta-addon', 'version': '2.0.0'},
    ]


def test_installed_reader_is_failure_soft(monkeypatch):
    """A broken metadata backend lists no add-ons instead of raising."""
    def _boom(group=None):
        raise RuntimeError('no backend')
    monkeypatch.setattr(importlib.metadata, 'entry_points', _boom)
    assert ce.clacoto_extensions_installed() == []


def test_api_level_helper_is_failure_soft():
    """`_api_level` coerces to a non-negative int; absent or unreadable is 0."""
    assert ce._api_level(None) == 0
    assert ce._api_level('2') == 2
    assert ce._api_level(-3) == 0
    assert ce._api_level('junk') == 0
    assert ce._api_level(object()) == 0


def test_the_read_only_words_of_a_command_come_from_its_add_on(tmp_path, monkeypatch):
    """`console_reads` folds into command → words; a row of a wrong shape drops."""
    _points(monkeypatch, [_Point('ext_one', _registration(tmp_path, console_reads={
        'toy-cli': ['status', 'status', 7], 'toy-empty': [], 3: ['x'], 'toy-odd': 'status'}))])
    assert ce.clacoto_extensions_cli_reads() == {'toy-cli': ('status',)}


def test_registration_keeps_console_scripts(tmp_path, monkeypatch):
    """Optional console_scripts keep clean deduplicated names through normalization; junk drops."""
    _points(monkeypatch, [_Point('ext_one', _registration(tmp_path, console_scripts=[
        'toy-cli', ' toy-board ', 'toy-board', '', 42, {'no': 'string'}]))])
    assert ce.clacoto_extensions()[0]['console_scripts'] == ['toy-cli', 'toy-board']


def test_cli_names_merge_both_routes_the_entry_point_keeps_the_name(tmp_path, monkeypatch):
    """A pip registration and a plugin sidecar fold into one owner list; a name declared on
    both routes belongs to the entry point."""
    _points(monkeypatch, [_Point('ext_one', _registration(
        tmp_path, console_scripts=['toy-board', 'pip-only']))])
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections.clacoto_stats_plugin_console_scripts',
                        lambda: [('toy-board', 'other-plugin'), ('side-only', 'other-plugin')])
    assert ce.clacoto_extensions_cli_names() == [
        ('toy-board', 'ext-one'), ('pip-only', 'ext-one'), ('side-only', 'other-plugin')]


def test_cli_names_without_any_declaration_are_empty(monkeypatch):
    """No extension declares a console name — the resolver is empty too (the base names no CLI)."""
    _points(monkeypatch, [])
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections.clacoto_stats_plugin_console_scripts',
                        lambda: [])
    assert ce.clacoto_extensions_cli_names() == []


def test_base_version_comes_from_the_running_checkout_not_a_stale_dist_info(monkeypatch):
    """A land env runs newer code over an older bridged dist-info: the code's version wins."""
    import tomllib
    from pathlib import Path
    expected = tomllib.loads(
        (Path(ce.__file__).resolve().parents[3] / 'pyproject.toml')
        .read_text(encoding='utf-8')).get('project', {}).get('version')
    monkeypatch.setattr(importlib.metadata, 'version', lambda name: '0.0.1')
    assert ce._base_version() == expected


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
