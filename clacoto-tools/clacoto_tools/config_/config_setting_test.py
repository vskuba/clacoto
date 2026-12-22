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
from clacoto_tools.config_.config_setting import (CLACOTO_SETTINGS_BASE, ConfigSetting,
                                            ConfigSettingError, config_setting_cli,
                                            config_setting_get, config_setting_legacy_import,
                                            config_setting_migrated, config_setting_path,
                                            config_setting_register, config_setting_reset,
                                            config_setting_set, config_setting_state)


# --------------------------------------------------------------------------- the value's sources

def test_a_fresh_machine_needs_no_file(tmp_path, monkeypatch):
    """Nothing stored: every row answers its declared default, and no file exists yet."""
    path = _store(tmp_path, monkeypatch)
    assert config_setting_get('memory.similarity', env={}) == 0.70
    row = config_setting_state(env={})['rows']['memory.similarity']
    assert row['source'] == 'default' and row['stored'] is None
    assert not path.exists()                       # sparse: defaults need no file at all


def test_precedence_env_over_stored_over_default(tmp_path, monkeypatch):
    """env > setting > default, and a stored value the env outranks is reported `shadowed`."""
    _store(tmp_path, monkeypatch)
    answer = config_setting_set({'memory.similarity': 0.85}, env={})
    assert answer['ok'] and answer['changed'][0]['new'] == 0.85
    assert config_setting_get('memory.similarity', env={}) == 0.85
    env = {'CLACOTO_MEMORY_SIMILARITY': '0.42'}     # outside the bounds — and it still stands
    assert config_setting_get('memory.similarity', env=env) == 0.42
    row = config_setting_state(env=env)['rows']['memory.similarity']
    assert row['source'] == 'env' and row['shadowed'] is True
    assert row['value'] == 0.42 and row['stored'] == 0.85   # the page shows both, honest


def test_env_that_does_not_parse_falls_underneath(tmp_path, monkeypatch):
    """An env value that cannot be read as the row's kind is ignored and named `env_invalid`."""
    _store(tmp_path, monkeypatch)
    config_setting_set({'memory.similarity': 0.85}, env={})
    env = {'CLACOTO_MEMORY_SIMILARITY': 'almost'}
    assert config_setting_get('memory.similarity', env=env) == 0.85
    row = config_setting_state(env=env)['rows']['memory.similarity']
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
                                'values': {'memory.similarity': 5.0},
                                'meta': {'memory.similarity': {'t': 1.0, 'who': 'junk'}}}),
                    encoding='utf-8')
    assert config_setting_get('memory.similarity', env={}) == 0.70
    row = config_setting_state(env={})['rows']['memory.similarity']
    assert row['valid'] is False and row['source'] == 'default'


# ---------------------------------------------------------------------------- types and bounds

def test_spellings_land_typed(tmp_path, monkeypatch):
    """The CLI/HTTP spellings parse to the row's kind: numbers from strings, bools on/off."""
    _store(tmp_path, monkeypatch)
    assert config_setting_set({'report.refresh_s': '1200', 'tests.slots': '3'}, env={})['ok']
    assert config_setting_get('report.refresh_s', env={}) == 1200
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
    answer = config_setting_set({'memory.similarity': 5.0}, env={})
    assert not answer['ok'] and 'memory.similarity' in answer['errors']
    assert 'bounds' in answer['errors']['memory.similarity'].lower() or \
           'between' in answer['errors']['memory.similarity'].lower()
    answer = config_setting_set({'tests.slots': 'many'}, env={})
    assert not answer['ok'] and 'tests.slots' in answer['errors']
    assert not path.exists()                       # a refused write leaves no file behind


def test_a_batch_is_all_or_nothing(tmp_path, monkeypatch):
    """One refusal cancels the whole batch — the valid sibling is not half-stored."""
    path = _store(tmp_path, monkeypatch)
    answer = config_setting_set({'report.refresh_s': 600, 'memory.similarity': 5.0}, env={})
    assert not answer['ok'] and set(answer['errors']) == {'memory.similarity'}
    assert config_setting_get('report.refresh_s', env={}) == 900   # the valid one did not land
    assert not path.exists()


# ------------------------------------------------------------------------------- the file rules

def test_the_file_is_sparse_private_and_survives_unknown_keys(tmp_path, monkeypatch):
    """Only non-default values are stored, the file is 0600, and unknown keys keep their place."""
    path = _store(tmp_path, monkeypatch)
    config_setting_set({'memory.similarity': 0.70}, env={})       # equal to the default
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
    config_setting_set({'memory.similarity': 0.90}, who='cli', env={})
    answer = config_setting_reset('memory.similarity', who='dashboard', env={})
    assert answer['ok'] and answer['changed'][0]['reset'] is True
    assert answer['changed'][0]['source_after'] == 'default'
    assert config_setting_get('memory.similarity', env={}) == 0.70
    assert 'memory.similarity' not in json.loads(path.read_text(encoding='utf-8'))['meta']


# ---------------------------------------------------------------------------- registry & plugins

def test_registered_rows_join_the_registry_and_first_owner_wins():
    """`config_setting_register` lands new keys, refuses a key someone already owns, both loudly."""
    row = ConfigSetting(key='probe.mock', label='Mock', kind='enum', default='soft',
                        choices=('soft', 'firm'), tab='probe')
    assert config_setting_register([row]) == 1
    assert config_setting_register([row]) == 0                       # the same owner again: no
    assert config_setting_register([ConfigSetting(key='memory.similarity', label='Mine',
                                                  kind='float', default=0.5)]) == 0
    rows = config_setting_state(env={})['rows']
    assert 'probe.mock' in rows and rows['probe.mock']['tab'] == 'probe'
    # the base owner stands untouched: a refused registration changed nothing.
    assert rows['memory.similarity']['owner'] == 'tool_/outcome/outcome_match.py'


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
    assert 'memory.similarity = 0.7 [default]' in out
    assert 'tests.slots = 2 [default]' in out
    assert config_setting_cli(['set', 'report.refresh_s', '1200'], apply=_spy([], [])) == 0
    assert config_setting_cli(['get', 'report.refresh_s'], apply=_spy([], [])) == 0
    line = capsys.readouterr().out.splitlines()[-1]
    assert line.split('\t') == ['1200', 'setting']
    assert config_setting_cli(['reset', 'report.refresh_s'], apply=_spy([], [])) == 0
    assert config_setting_cli(['get', 'nobody.knows'], apply=_spy([], [])) == 2
    assert config_setting_cli(['set', 'report.refresh_s', '5'], apply=_spy([], [])) == 2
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

def test_the_base_rows_are_the_seams_the_card_named():
    """The base rows: the original three seams, the tool-loop settings, the sandbox retention."""
    rows = {row.key: row for row in CLACOTO_SETTINGS_BASE}
    assert set(rows) == {'memory.similarity', 'tests.slots', 'report.refresh_s',
                         'search.found_min_percent', 'search.weak_min_percent',
                         'search.ambiguous_margin', 'search.choices_k',
                         'search.choice_link_minutes', 'search.choice_link_calls',
                         'tests.sandbox_keep_failed', 'tests.sandbox_keep_max_age_hours',
                         'retro.channels', 'loop.enabled', 'loop.ask_every',
                         'loop.daily_max', 'loop.min_weight', 'loop.quiet_hours',
                         'loop.create_min_occurrences', 'loop.create_min_sessions',
                         'loop.create_min_days', 'loop.improve_min_occurrences',
                         'loop.archive_days', 'loop.universal_checkout',
                         'loop.universal_min_occurrences', 'loop.universal_min_sessions',
                         'loop.universal_min_days', 'dashboard.layout.project',
                         'dashboard.layout.global'}
    assert rows['memory.similarity'].env == 'CLACOTO_MEMORY_SIMILARITY'
    assert rows['memory.similarity'].default == 0.70
    assert rows['search.found_min_percent'].env == 'CLACOTO_SEARCH_FOUND_MIN_PERCENT'
    assert rows['search.found_min_percent'].default == 80.0
    assert rows['search.found_min_percent'].tab == 'memory'
    assert rows['search.weak_min_percent'].env == 'CLACOTO_SEARCH_WEAK_MIN_PERCENT'
    assert rows['search.weak_min_percent'].default == 50.0
    assert rows['search.weak_min_percent'].tab == 'memory'
    assert rows['search.ambiguous_margin'].env == 'CLACOTO_SEARCH_AMBIGUOUS_MARGIN'
    assert rows['search.ambiguous_margin'].default == 1.5
    assert rows['search.ambiguous_margin'].tab == 'memory'
    assert rows['search.choices_k'].env == 'CLACOTO_SEARCH_CHOICES_K'
    assert rows['search.choices_k'].default == 3
    assert rows['search.choices_k'].tab == 'memory'
    assert rows['search.choice_link_minutes'].env == 'CLACOTO_SEARCH_CHOICE_LINK_MINUTES'
    assert rows['search.choice_link_minutes'].default == 15
    assert rows['search.choice_link_minutes'].tab == 'memory'
    assert rows['search.choice_link_calls'].env == 'CLACOTO_SEARCH_CHOICE_LINK_CALLS'
    assert rows['search.choice_link_calls'].default == 5
    assert rows['search.choice_link_calls'].tab == 'memory'
    assert rows['tests.slots'].tab == 'tests'
    assert rows['tests.sandbox_keep_failed'].env == 'CLACOTO_TESTS_SANDBOX_KEEP'
    assert rows['tests.sandbox_keep_failed'].default == 3
    assert rows['tests.sandbox_keep_failed'].tab == 'tests'
    assert rows['tests.sandbox_keep_max_age_hours'].env == 'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS'
    assert rows['tests.sandbox_keep_max_age_hours'].default == 24.0
    assert rows['tests.sandbox_keep_max_age_hours'].tab == 'tests'
    assert rows['report.refresh_s'].env == 'CLACOTO_STATS_REFRESH'
    assert rows['report.refresh_s'].default == 900
    assert rows['retro.channels'].kind == 'json'
    assert rows['dashboard.layout.project'].kind == 'json'
    assert rows['dashboard.layout.project'].default == {}
    assert rows['dashboard.layout.global'].kind == 'json'
    assert rows['dashboard.layout.project'].tab == 'report'
    assert rows['dashboard.layout.project'].group == 'layout'
    assert rows['retro.channels'].default == [{'name': 'native', 'tool': 'Agent', 'out': '',
                                               'in': '', 'out_field': 'prompt'}]
    assert rows['loop.enabled'].default is True
    assert rows['loop.ask_every'].default == 60
    assert rows['loop.daily_max'].default == 3
    assert rows['loop.min_weight'].default == 1.0
    assert rows['loop.quiet_hours'].kind == 'text'
    assert rows['loop.create_min_occurrences'].default == 3
    assert rows['loop.create_min_sessions'].default == 2
    assert rows['loop.create_min_days'].default == 2
    assert rows['loop.improve_min_occurrences'].default == 3
    assert rows['loop.archive_days'].default == 30
    assert rows['loop.universal_checkout'].default == ''
    assert rows['loop.universal_min_occurrences'].default == 0
    assert rows['loop.universal_min_sessions'].default == 0
    assert rows['loop.universal_min_days'].default == 0


def test_search_percent_floors_follow_env_over_setting_over_default(tmp_path, monkeypatch):
    """The two search verdict floors are one declaration in the registry and obey the store's
    precedence: environment overrides a saved value, which overrides the declared default."""
    _store(tmp_path, monkeypatch)
    for name in ('CLACOTO_SEARCH_FOUND_MIN_PERCENT', 'CLACOTO_SEARCH_WEAK_MIN_PERCENT'):
        monkeypatch.delenv(name, raising=False)
    assert config_setting_get('search.found_min_percent', env={}) == 80.0
    assert config_setting_get('search.weak_min_percent', env={}) == 50.0
    assert config_setting_set({'search.found_min_percent': 40.0, 'search.weak_min_percent': 5.0},
                              who='test', env={})['ok']
    assert config_setting_get('search.found_min_percent', env={}) == 40.0
    assert config_setting_get('search.weak_min_percent', env={}) == 5.0
    env = {'CLACOTO_SEARCH_FOUND_MIN_PERCENT': '10', 'CLACOTO_SEARCH_WEAK_MIN_PERCENT': '2'}
    assert config_setting_get('search.found_min_percent', env=env) == 10.0
    assert config_setting_get('search.weak_min_percent', env=env) == 2.0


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

