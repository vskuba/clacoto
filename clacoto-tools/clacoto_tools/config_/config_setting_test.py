"""Tests for `config_setting`: the one settings store — registry, precedence, the sparse file.

The store is the machine's single answer for every knob: declared rows, env > setting > default,
sparse writes under a lock with a file-version (etag) conflict check, and the one-time legacy
import marker. These tests point the file at a scratch path (`CLACOTO_SETTINGS_FILE`) and pass
the environment explicitly, so nothing here reads or writes the machine's real config.
"""
import json
import os
import stat

from clacoto_tools.config_ import config_setting as cs
from clacoto_tools.config_.config_setting import (ConfigSetting,
                                            ConfigSettingError, config_setting_cli,
                                            config_setting_get, config_setting_legacy_import,
                                            config_setting_migrated, config_setting_path,
                                            config_setting_register, config_setting_reset,
                                            config_setting_set, config_setting_state)


# --------------------------------------------------------------------------- the value's sources

def test_a_fresh_machine_needs_no_file(tmp_path, monkeypatch):
    """Nothing stored: every row answers its declared default, and no file exists yet."""
    path = _store(tmp_path, monkeypatch)
    assert config_setting_get('tests.sandbox_keep_max_age_hours', env={}) == 24.0
    row = config_setting_state(env={})['rows']['tests.sandbox_keep_max_age_hours']
    assert row['source'] == 'default' and row['stored'] is None
    assert not path.exists()                       # sparse: defaults need no file at all


def test_precedence_env_over_stored_over_default(tmp_path, monkeypatch):
    """env > setting > default, and a stored value the env outranks is reported `shadowed`."""
    _store(tmp_path, monkeypatch)
    answer = config_setting_set({'tests.sandbox_keep_max_age_hours': 30.0}, env={})
    assert answer['ok'] and answer['changed'][0]['new'] == 30.0
    assert config_setting_get('tests.sandbox_keep_max_age_hours', env={}) == 30.0
    env = {'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS': '999.0'}  # outside bounds — and it still stands
    assert config_setting_get('tests.sandbox_keep_max_age_hours', env=env) == 999.0
    row = config_setting_state(env=env)['rows']['tests.sandbox_keep_max_age_hours']
    assert row['source'] == 'env' and row['shadowed'] is True
    assert row['value'] == 999.0 and row['stored'] == 30.0  # the page shows both, honest


def test_env_that_does_not_parse_falls_underneath(tmp_path, monkeypatch):
    """An env value that cannot be read as the row's kind is ignored and named `env_invalid`."""
    _store(tmp_path, monkeypatch)
    config_setting_set({'tests.sandbox_keep_max_age_hours': 30.0}, env={})
    env = {'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS': 'almost'}
    assert config_setting_get('tests.sandbox_keep_max_age_hours', env=env) == 30.0
    row = config_setting_state(env=env)['rows']['tests.sandbox_keep_max_age_hours']
    assert row['source'] == 'setting' and row['env_invalid'] is True and row['env_raw'] == 'almost'


def test_undeclared_key_raises_unless_the_reader_carries_a_floor(tmp_path, monkeypatch):
    """A key nobody declares raises — unless the call names its own local fallback."""
    _store(tmp_path, monkeypatch)
    try:
        config_setting_get('nobody.knows', env={})
        assert False, 'an undeclared key must raise'
    except ConfigSettingError as err:
        assert 'nobody.knows' in str(err)
    assert config_setting_get('nobody.knows', default='quiet', env={}) == 'quiet'


def test_a_stored_value_out_of_bounds_reads_the_default_and_flags(tmp_path, monkeypatch):
    """A stored bug is not a runtime license: an out-of-bounds value reads as the default, `valid` False."""
    path = _store(tmp_path, monkeypatch)
    path.write_text(json.dumps({'schema': 1,
                                'values': {'tests.sandbox_keep_max_age_hours': 9999.0},
                                'meta': {'tests.sandbox_keep_max_age_hours':
                                         {'t': 1.0, 'who': 'junk'}}}),
                    encoding='utf-8')
    assert config_setting_get('tests.sandbox_keep_max_age_hours', env={}) == 24.0
    row = config_setting_state(env={})['rows']['tests.sandbox_keep_max_age_hours']
    assert row['valid'] is False and row['source'] == 'default'


# ---------------------------------------------------------------------------- types and bounds

def test_spellings_land_typed(tmp_path, monkeypatch):
    """The CLI/HTTP spellings parse to the row's kind: numbers from strings, bools on/off."""
    _store(tmp_path, monkeypatch)
    assert config_setting_set({'tests.sandbox_keep_failed': '7', 'tests.slots': '3'},
                              env={})['ok']
    assert config_setting_get('tests.sandbox_keep_failed', env={}) == 7
    assert config_setting_get('tests.slots', env={}) == 3
    probe = ConfigSetting(key='probe.flag', label='Flag', kind='bool', default=False)
    assert config_setting_register([probe]) == 1
    assert config_setting_set({'probe.flag': 'off'}, env={})['ok']
    assert config_setting_get('probe.flag', env={}) is False
    assert config_setting_set({'probe.flag': True}, env={})['ok']
    assert config_setting_get('probe.flag', env={}) is True


def test_bounds_and_junk_are_refused_by_key(tmp_path, monkeypatch):
    """A value outside the bounds or of another shape refuses with the key named; nothing lands."""
    path = _store(tmp_path, monkeypatch)
    answer = config_setting_set({'tests.sandbox_keep_max_age_hours': 9999.0}, env={})
    assert not answer['ok'] and 'tests.sandbox_keep_max_age_hours' in answer['errors']
    assert 'bounds' in answer['errors']['tests.sandbox_keep_max_age_hours'].lower() or \
           'between' in answer['errors']['tests.sandbox_keep_max_age_hours'].lower()
    answer = config_setting_set({'tests.slots': 'many'}, env={})
    assert not answer['ok'] and 'tests.slots' in answer['errors']
    assert not path.exists()                       # a refused write leaves no file behind


def test_a_batch_is_all_or_nothing(tmp_path, monkeypatch):
    """One refusal cancels the whole batch — the valid sibling is not half-stored."""
    path = _store(tmp_path, monkeypatch)
    answer = config_setting_set({'tests.sandbox_keep_failed': 7,
                                 'tests.sandbox_keep_max_age_hours': 9999.0}, env={})
    assert not answer['ok'] and set(answer['errors']) == {'tests.sandbox_keep_max_age_hours'}
    assert config_setting_get('tests.sandbox_keep_failed', env={}) == 3  # the valid one did not land
    assert not path.exists()


# ------------------------------------------------------------------------------- the file rules

def test_the_file_is_sparse_private_and_survives_unknown_keys(tmp_path, monkeypatch):
    """Only non-default values are stored, the file is 0600, and unknown keys keep their place."""
    path = _store(tmp_path, monkeypatch)
    config_setting_set({'tests.sandbox_keep_failed': 3}, env={})  # equal to the default
    assert json.loads(path.read_text(encoding='utf-8'))['values'] == {}   # ... so nothing stores
    path.unlink()
    path.write_text(json.dumps({'schema': 1, 'values': {'gone.plugin.mode': 'loud'},
                                'meta': {}, 'migrated': {}}), encoding='utf-8')
    assert config_setting_set({'tests.slots': 4}, env={})['ok']
    doc = json.loads(path.read_text(encoding='utf-8'))
    assert doc['values'] == {'gone.plugin.mode': 'loud', 'tests.slots': 4}   # unknown key stands
    assert doc['meta']['tests.slots']['who'] == 'cli'
    assert 'gone.plugin.mode' in config_setting_state(env={})['orphaned']
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_file_that_does_not_parse_is_not_overwritten(tmp_path, monkeypatch):
    """The store refuses to eat its own values: an unreadable file stands until a human fixes it."""
    path = _store(tmp_path, monkeypatch)
    path.write_text('{oops', encoding='utf-8')
    answer = config_setting_set({'tests.slots': 5}, env={})
    assert not answer['ok'] and 'does not parse' in answer['errors']['_file']
    assert path.read_text(encoding='utf-8') == '{oops'


def test_an_older_schema_backs_the_file_up_before_migrating(tmp_path, monkeypatch):
    """A schema bump keeps `.bak` of the file it replaces; the new file carries the new schema."""
    path = _store(tmp_path, monkeypatch)
    path.write_text(json.dumps({'schema': 0, 'values': {'tests.slots': 5}, 'meta': {}}),
                    encoding='utf-8')
    assert config_setting_set({'tests.slots': 6}, env={})['ok']
    bak = path.with_name(path.name + '.bak')
    assert json.loads(bak.read_text(encoding='utf-8'))['schema'] == 0
    assert json.loads(path.read_text(encoding='utf-8'))['schema'] == cs.CLACOTO_SETTINGS_SCHEMA


def test_the_env_names_the_store_file(tmp_path, monkeypatch):
    """`CLACOTO_SETTINGS_FILE` relocates the whole store — the promise the tests themselves use."""
    target = tmp_path / 'elsewhere' / 'conf.json'
    monkeypatch.setenv(cs.CLACOTO_SETTINGS_FILE_ENV, str(target))
    assert config_setting_path() == target
    assert config_setting_set({'tests.slots': 7}, env={})['ok']
    assert target.is_file()


# ------------------------------------------------------------------------ etag, change, journal

def test_a_stale_etag_is_refused_as_a_conflict(tmp_path, monkeypatch):
    """A save that read an older file version loses politely: conflict, nothing written, fresh state."""
    _store(tmp_path, monkeypatch)
    mine = config_setting_state(env={})['etag']
    assert config_setting_set({'tests.slots': 4}, who='other', env={})['ok']   # meanwhile someone
    answer = config_setting_set({'tests.slots': 9}, who='me', etag=mine, env={})
    assert not answer['ok'] and answer['conflict'] is True and answer['changed'] == []
    assert answer['errors']['_file'].startswith('the settings file changed')
    assert config_setting_get('tests.slots', env={}) == 4                     # the other's write stands
    assert answer['etag'] != mine                                             # the fresh state rides along


def test_only_real_changes_are_reported_as_changed(tmp_path, monkeypatch):
    """`changed` is the journaling line: a no-op set changes nothing and reports nothing."""
    _store(tmp_path, monkeypatch)
    first = config_setting_set({'tests.slots': 5}, env={})
    assert len(first['changed']) == 1
    entry = first['changed'][0]
    assert entry == {**entry, 'key': 'tests.slots', 'old': 2, 'new': 5, 'stored': 5,
                     'source_after': 'setting', 'reset': False}
    again = config_setting_set({'tests.slots': 5}, env={})
    assert again['ok'] and again['changed'] == []     # the same number again: no event to write


def test_reset_lands_on_the_default_and_resets_the_meta(tmp_path, monkeypatch):
    """Reset stores nothing (sparse), answers `default` and marks the change as a reset."""
    path = _store(tmp_path, monkeypatch)
    config_setting_set({'tests.sandbox_keep_failed': 7}, who='cli', env={})
    answer = config_setting_reset('tests.sandbox_keep_failed', who='dashboard', env={})
    assert answer['ok'] and answer['changed'][0]['reset'] is True
    assert answer['changed'][0]['source_after'] == 'default'
    assert config_setting_get('tests.sandbox_keep_failed', env={}) == 3
    assert 'tests.sandbox_keep_failed' not in json.loads(path.read_text(encoding='utf-8'))['meta']


# ---------------------------------------------------------------------------- registry & plugins

def test_registered_rows_join_the_registry_and_first_owner_wins():
    """`config_setting_register` lands new keys, refuses a key someone already owns, both loudly."""
    row = ConfigSetting(key='probe.mock', label='Mock', kind='enum', default='soft',
                        choices=('soft', 'firm'), tab='probe')
    assert config_setting_register([row]) == 1
    assert config_setting_register([row]) == 0                       # the same owner again: no
    assert config_setting_register([ConfigSetting(key='tests.slots', label='Mine',
                                                  kind='int', default=5)]) == 0
    rows = config_setting_state(env={})['rows']
    assert 'probe.mock' in rows and rows['probe.mock']['tab'] == 'probe'
    # the tools owner stands untouched: a refused registration changed nothing.
    assert rows['tests.slots']['owner'] == 'tests_/tests_budget.py'


def test_the_sidecar_shape_round_trips_a_plugin_row():
    """A plugin's plain-data row parses into the same shape the base declares; junk passes by."""
    raw = {'key': 'sidecar.deep', 'label': 'Deep', 'kind': 'int', 'default': 1,
           'bounds': [1, 4], 'choices': None, 'unknown-field': 'ignored'}
    row = ConfigSetting.from_dict(raw)
    assert row.bounds == (1, 4) and row.to_dict()['key'] == 'sidecar.deep'
    rows = config_setting_register([row])
    assert rows == 1
    answer = config_setting_set({'sidecar.deep': 9}, env={})         # outside its own bounds
    assert not answer['ok']


# --------------------------------------------------------------------------- the legacy import

def test_a_legacy_value_lands_once_and_the_marker_stands(tmp_path, monkeypatch):
    """`import_legacy` stores once, never overwrites a real change, and keeps the default after reset."""
    _store(tmp_path, monkeypatch)
    assert config_setting_legacy_import('tests.slots', 5) is True
    assert config_setting_get('tests.slots', env={}) == 5
    assert config_setting_migrated('tests.slots') is True
    assert config_setting_legacy_import('tests.slots', 6) is False   # the second look is too late
    assert config_setting_get('tests.slots', env={}) == 5
    row = config_setting_state(env={})['rows']['tests.slots']
    assert row['meta']['who'] == cs.CLACOTO_SETTINGS_WHO_MIGRATION
    config_setting_reset('tests.slots', env={})
    assert config_setting_legacy_import('tests.slots', 6) is False   # reset goes to default,
    assert config_setting_get('tests.slots', env={}) == 2            # not back to the old file


def test_a_legacy_junk_value_is_marked_without_landing(tmp_path, monkeypatch):
    """Nothing usable in the legacy corner: the marker still stands so the file is read exactly once."""
    path = _store(tmp_path, monkeypatch)
    assert config_setting_legacy_import('tests.slots', None) is False
    assert config_setting_migrated('tests.slots') is True
    assert json.loads(path.read_text(encoding='utf-8'))['values'] == {}
    assert config_setting_legacy_import('tests.slots', 4) is False   # marked means marked


# --------------------------------------------------------------------------------------- the cli

def test_the_cli_lists_gets_sets_and_resets(tmp_path, monkeypatch, capsys):
    """`settings list/get/set/reset` print the lines and answer the codes the card fixes."""
    _store(tmp_path, monkeypatch)
    assert config_setting_cli(['list'], apply=_spy([], [])) == 0
    out = capsys.readouterr().out
    assert 'tests.sandbox_keep_failed = 3 [default]' in out
    assert 'tests.slots = 2 [default]' in out
    assert config_setting_cli(['set', 'tests.sandbox_keep_failed', '7'], apply=_spy([], [])) == 0
    assert config_setting_cli(['get', 'tests.sandbox_keep_failed'], apply=_spy([], [])) == 0
    line = capsys.readouterr().out.splitlines()[-1]
    assert line.split('\t') == ['7', 'setting']
    assert config_setting_cli(['reset', 'tests.sandbox_keep_failed'], apply=_spy([], [])) == 0
    assert config_setting_cli(['get', 'nobody.knows'], apply=_spy([], [])) == 2
    assert config_setting_cli(['set', 'tests.sandbox_keep_failed', '999'],
                              apply=_spy([], [])) == 2
    assert 'between' in capsys.readouterr().err


def test_a_bool_prints_on_and_off(tmp_path, monkeypatch, capsys):
    """Bool spellings on the CLI are `on`/`off`, never `True`/`False`."""
    _store(tmp_path, monkeypatch)
    assert config_setting_register([ConfigSetting(key='probe.flag', label='Flag', kind='bool',
                                                  default=False)]) == 1
    assert config_setting_cli(['set', 'probe.flag', 'on'], apply=_spy([], [])) == 0
    assert config_setting_cli(['get', 'probe.flag'], apply=_spy([], [])) == 0
    assert capsys.readouterr().out.splitlines()[-1].split('\t') == ['on', 'setting']


def test_the_apply_hook_is_the_journaling_entrance(tmp_path, monkeypatch, capsys):
    """The CLI delegates every write to `apply` — the hook the core facade uses to add events."""
    _store(tmp_path, monkeypatch)
    seen = []
    assert config_setting_cli(['set', 'tests.slots', '3'],
                              apply=lambda changes: (seen.append(changes),
                                                     config_setting_set(changes, who='cli'))[1]
                              ) == 0
    assert seen == [{'tests.slots': '3'}]
    assert seen == [{'tests.slots': '3'}]                            # the store did what was asked
    assert config_setting_get('tests.slots', env={}) == 3
    seen.clear()
    assert config_setting_cli(['reset', 'tests.slots'], apply=lambda changes:
                              (seen.append(changes), config_setting_set(changes, who='cli'))[1]
                              ) == 0
    assert seen == [{'tests.slots': None}]


# ------------------------------------------------------------------------- the shipped registry

def test_the_tools_package_rows_are_the_seams_the_card_named():
    """The tools rows: test-run knobs, retro channels and the loop knobs tools read."""
    rows = cs.config_setting_registry()['rows']
    tools_keys = {
        'tests.workers', 'tests.memory_limit_mb', 'tests.dist', 'tests.fast',
        'tests.slots', 'tests.sandbox_keep_failed', 'tests.sandbox_keep_max_age_hours',
        'tests.slow_seconds', 'tests.memory_mib',
        'retro.channels', 'loop.quiet_hours', 'loop.create_min_occurrences',
        'loop.create_min_sessions', 'loop.create_min_days', 'loop.improve_min_occurrences',
        'loop.archive_days', 'loop.universal_min_occurrences',
        'loop.universal_min_sessions', 'loop.universal_min_days'}
    assert tools_keys <= set(rows)
    assert rows['tests.slots'].env == 'CLACOTO_TESTS_SLOTS'
    assert rows['tests.slots'].default == 2
    assert rows['tests.slots'].tab == 'tests'
    assert rows['tests.sandbox_keep_failed'].env == 'CLACOTO_TESTS_SANDBOX_KEEP'
    assert rows['tests.sandbox_keep_failed'].default == 3
    assert rows['tests.sandbox_keep_failed'].tab == 'tests'
    assert rows['tests.sandbox_keep_max_age_hours'].env == 'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS'
    assert rows['tests.sandbox_keep_max_age_hours'].default == 24.0
    assert rows['tests.sandbox_keep_max_age_hours'].tab == 'tests'
    assert rows['tests.workers'].default == 8 and rows['tests.workers'].tab == 'tests'
    assert rows['tests.memory_limit_mb'].default == 3072
    assert rows['tests.dist'].default == 'worksteal'
    assert rows['tests.fast'].default is False
    assert rows['retro.channels'].kind == 'json'
    assert rows['retro.channels'].default == [{'name': 'native', 'tool': 'Agent', 'out': '',
                                               'in': '', 'out_field': 'prompt'}]
    assert rows['loop.quiet_hours'].kind == 'text'
    assert rows['loop.create_min_occurrences'].default == 3
    assert rows['loop.create_min_sessions'].default == 2
    assert rows['loop.create_min_days'].default == 2
    assert rows['loop.improve_min_occurrences'].default == 3
    assert rows['loop.archive_days'].default == 30
    assert rows['loop.universal_min_occurrences'].default == 0
    assert rows['loop.universal_min_sessions'].default == 0
    assert rows['loop.universal_min_days'].default == 0
    for key in tools_keys - {
            'tests.workers', 'tests.memory_limit_mb', 'tests.dist', 'tests.fast',
            'tests.slots', 'tests.sandbox_keep_failed', 'tests.sandbox_keep_max_age_hours'}:
        assert rows[key].owner == 'config_/config_retro.py'
    for key in ('tests.memory_limit_mb', 'tests.dist', 'tests.workers', 'tests.fast'):
        assert rows[key].owner == 'tests_/tests_budget.py'


def test_tools_rows_need_no_extension_discovery(monkeypatch):
    """The tools package knows its own rows with no manual, discovered or checkout rows."""
    monkeypatch.setattr(cs, '_MANUAL', {})
    monkeypatch.setattr(cs, '_DISCOVERED', {})
    monkeypatch.setattr(cs, '_DISCOVERED_AT', 0.0)
    monkeypatch.setattr(cs, '_config_setting_extension_rows', lambda: [])
    rows = cs.config_setting_registry()['rows']
    assert 'tests.sandbox_keep_failed' in rows
    assert 'retro.channels' in rows
    assert cs.config_setting_get('tests.sandbox_keep_failed', env={}) == 3


def test_discovered_rows_return_after_a_reset_and_an_empty_scan_is_kept(monkeypatch):
    """The reset between tests brings the rows back; a scan that found nothing is not repeated."""
    from clacoto_tools.tests_ import tests_isolation
    row = ConfigSetting(key='probe.discovered', label='Discovered', kind='bool', default=False)
    scans, found = [], [row]
    monkeypatch.setattr(cs, '_MANUAL', {})
    monkeypatch.setattr(cs, '_DISCOVERED', {})
    monkeypatch.setattr(cs, '_DISCOVERED_AT', None)
    monkeypatch.setattr(cs, '_config_setting_extension_rows', lambda: scans.append(1) or found)
    assert 'probe.discovered' in cs.config_setting_registry()['rows']
    tests_isolation.tests_isolation_cache_reset()
    assert 'probe.discovered' in cs.config_setting_registry()['rows']
    found.clear()
    cs.config_setting_registry(refresh=True)
    cs.config_setting_registry()
    assert len(scans) == 3


def test_tools_retention_knobs_follow_env_over_setting_over_default(tmp_path, monkeypatch):
    """The two sandbox retention knobs are tools declarations and obey the store's precedence:
    environment overrides a saved value, which overrides the declared default."""
    _store(tmp_path, monkeypatch)
    for name in ('CLACOTO_TESTS_SANDBOX_KEEP', 'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS'):
        monkeypatch.delenv(name, raising=False)
    assert config_setting_get('tests.sandbox_keep_failed', env={}) == 3
    assert config_setting_get('tests.sandbox_keep_max_age_hours', env={}) == 24.0
    assert config_setting_set({'tests.sandbox_keep_failed': 7,
                               'tests.sandbox_keep_max_age_hours': 48.0},
                              who='test', env={})['ok']
    assert config_setting_get('tests.sandbox_keep_failed', env={}) == 7
    assert config_setting_get('tests.sandbox_keep_max_age_hours', env={}) == 48.0
    env = {'CLACOTO_TESTS_SANDBOX_KEEP': '9',
           'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS': '12.0'}
    assert config_setting_get('tests.sandbox_keep_failed', env=env) == 9
    assert config_setting_get('tests.sandbox_keep_max_age_hours', env=env) == 12.0


def _spy(seen, unused):
    """A do-nothing apply hook for CLI tests that only check the printed surface."""
    return lambda changes: config_setting_set(changes, env={})


def _store(tmp_path, monkeypatch):
    """Point the store file at a scratch path; the answer is that path.

    Search: scratch settings store, redirect the store file in a test.

    The helper stands at the foot of the file: a private helper above the tests it serves would
    push every test under the `public_after_private` line of the lint.
    """
    path = tmp_path / 'settings.json'
    monkeypatch.setenv(cs.CLACOTO_SETTINGS_FILE_ENV, str(path))
    return path


def test_the_tools_own_registration_is_not_read_twice(monkeypatch):
    """The entry point of this package brings no refused duplicates of its own rows."""
    class Point:
        value = 'clacoto_tools.settings_.settings:settings_registration'

        def load(self):
            from clacoto_tools.settings_.settings import settings_registration
            return settings_registration

    monkeypatch.setattr(cs.importlib.metadata, 'entry_points', lambda group: (Point(),))
    monkeypatch.setattr(cs, '_config_setting_sidecar_paths', list)
    monkeypatch.setattr(cs, 'config_setting_source_rows', list)
    assert Point().load()()['settings']
    assert cs._config_setting_extension_rows() == []
