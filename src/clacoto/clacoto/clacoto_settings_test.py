"""Tests for `clacoto_settings`: the journalled entrance to the one settings store.

The store keeps values; this facade adds what only the core side may do — the `setting.set`
events (rule 8) — and is what `cct settings` and the dashboard page actually call. These
tests point both files (the store, the journal) at scratch paths through their env overrides,
so nothing here touches the machine.
"""
import json
import threading

import pytest

from clacoto.api_.api_server import api_server_open
from clacoto.clacoto import clacoto_settings
from clacoto.clacoto.clacoto_settings import (clacoto_settings_reset, clacoto_settings_set,
                                              clacoto_settings_state)
from clacoto.event_.event_page import event_page_collect
from clacoto_tools.config_ import config_setting as cs
from clacoto.token_.token_filter import TOKEN_FILTER_RATE
from clacoto_tools.config_.config_setting import config_setting_get, config_setting_set



def test_collections_order_lives_on_the_memory_tab():
    """Only the row's tab moved: collections_order is a memory setting, and search has no tab."""
    from clacoto.settings_.settings import settings_registration
    rows = settings_registration()['settings']
    row = next(one for one in rows if one['key'] == 'search.collections_order')
    assert row['tab'] == 'memory' and row['group'] == 'collections'
    assert 'search' not in {one['tab'] for one in rows}

def test_a_stored_change_writes_one_setting_set_event(tmp_path, monkeypatch):
    """One save, one history line: the key, the effective old and new, the who; the page gets
    the same change through the API and shows it once."""
    journal = _scratch(tmp_path, monkeypatch)
    answer = clacoto_settings_set({'tests.slots': 4}, who='dashboard', env={})
    assert answer['ok'] and len(answer['changed']) == 1
    events = _events(journal)
    assert [event['kind'] for event in events] == [cs.SETTING_SET_KIND, 'event.note']
    payload = events[0]['payload']
    assert payload['key'] == 'tests.slots' and payload['old'] == 2 and payload['new'] == 4
    assert payload['stored'] == 4 and payload['source'] == 'setting'
    assert payload['who'] == 'dashboard' and payload['reset'] is False
    assert payload['repo'] == 'clacoto'
    data, items = {}, {}
    event_page_collect(events, data, items)
    assert len(items['events']) == 1
    payload = events[1]['payload']
    assert payload['area'] == 'Settings' and payload['level'] == 'info'
    assert payload['title'] == 'setting tests.slots changed'
    assert payload['source'] == 'clacoto'


def test_a_no_op_and_a_refusal_write_no_event(tmp_path, monkeypatch):
    """The journal is history, not noise: a same-value save and a refused save add nothing."""
    journal = _scratch(tmp_path, monkeypatch)
    clacoto_settings_set({'tests.slots': 4}, who='cli', env={})
    before = len(_events(journal))
    assert clacoto_settings_set({'tests.slots': 4}, who='cli', env={})['changed'] == []
    assert not clacoto_settings_set({'tests.slots': 999}, who='cli', env={})['ok']
    assert len(_events(journal)) == before


def test_a_stale_etag_refuses_the_batch_and_writes_nothing(tmp_path, monkeypatch):
    """The conflict path journals nothing: only real changes become history."""
    journal = _scratch(tmp_path, monkeypatch)
    stale = clacoto_settings_state(env={})['etag']
    assert clacoto_settings_set({'tests.slots': 5}, who='other', env={})['ok']
    answer = clacoto_settings_set({'tests.slots': 6}, who='me', etag=stale, env={})
    assert answer['conflict'] is True
    assert [event['kind'] for event in _events(journal)] == [cs.SETTING_SET_KIND, 'event.note']                     # only the 'other' change is history


def test_a_reset_is_journalled_as_a_reset(tmp_path, monkeypatch):
    """Resetting to the default is a change — and the event says so."""
    journal = _scratch(tmp_path, monkeypatch)
    clacoto_settings_set({'memory.similarity': 0.90}, who='cli', env={})
    assert clacoto_settings_reset('memory.similarity', who='dashboard', env={})['ok']
    fact, last = [event['payload'] for event in _events(journal)[-2:]]
    assert fact['reset'] is True and fact['new'] == 0.70 and fact['source'] == 'default'
    assert last['area'] == 'Settings' and last['title'] == 'setting memory.similarity changed'
    assert config_setting_get('memory.similarity', env={}) == 0.70


def test_a_journal_that_cannot_be_written_never_cancels_the_save(tmp_path, monkeypatch):
    """History is soft: a journal turned off loses the event, not the setting."""
    _scratch(tmp_path, monkeypatch)
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    assert clacoto_settings_set({'report.refresh_s': 1200}, who='cli', env={})['ok']
    assert config_setting_get('report.refresh_s', env={}) == 1200


def test_creation_threshold_below_three_is_clamped_on_read_and_refused_on_save(tmp_path, monkeypatch):
    """A stored threshold 2 reads as 3 with a warning; the dashboard save refuses it."""
    journal = _scratch(tmp_path, monkeypatch)
    assert config_setting_set({'loop.create_min_occurrences': 2})['ok']
    state = clacoto_settings_state(env={})
    row = state['rows']['loop.create_min_occurrences']
    assert row['value'] == 3 and row['bounds'][0] == 3
    assert row['clamped_from'] == 2
    assert 'below the minimum 3' in row['warning']
    assert 'clamped to 3' in row['warning']
    before = len(_events(journal))
    for bad in (2, 1, 2.5, '2'):
        refused = clacoto_settings_set({'loop.create_min_occurrences': bad},
                                       who='dashboard', env={})
        assert refused['ok'] is False, bad
        assert refused['errors'].get('loop.create_min_occurrences'), bad
        assert refused.get('conflict') is not True
    assert len(_events(journal)) == before
    saved = clacoto_settings_set({'loop.create_min_occurrences': 7},
                                 who='dashboard', env={})
    assert saved['ok'] is True and saved['changed']
    assert config_setting_get('loop.create_min_occurrences', env={}) == 7


def test_the_state_narrows_by_tab_for_the_page(tmp_path, monkeypatch):
    """The page asks for one tab; the answer carries its rows and the etag for its save."""
    _scratch(tmp_path, monkeypatch)
    state = clacoto_settings_state(tab='tests', env={})
    assert list(state['rows']) == ['release.joint_workers', 'release.lost_rules',
                                    'tests.check_timeout_s', 'tests.dist', 'tests.fast',
                                    'tests.log_keep', 'tests.memory_limit_mb',
                                    'tests.sandbox_keep_failed', 'tests.sandbox_keep_max_age_hours',
                                    'tests.slots', 'tests.workers']
    assert state['etag'] and state['rows']['tests.slots']['bounds'] == [1, 64]
    assert state['rows']['tests.sandbox_keep_failed']['bounds'] == [0, 100]
    assert state['rows']['tests.sandbox_keep_max_age_hours']['bounds'] == [0.0, 720.0]


def test_the_cli_entrance_journals_what_the_store_saves(tmp_path, monkeypatch, capsys):
    """`cct settings set` — the dispatch through this module — lands in the journal too."""
    journal = _scratch(tmp_path, monkeypatch)
    assert clacoto_settings._main(['set', 'report.refresh_s', '1200']) == 0
    capsys.readouterr()
    assert [event['kind'] for event in _events(journal)] == [cs.SETTING_SET_KIND, 'event.note']
    assert _events(journal)[0]['payload']['who'] == 'cli'
    assert clacoto_settings._main(['get', 'report.refresh_s']) == 0
    assert capsys.readouterr().out.splitlines()[-1].split('\t') == ['1200', 'setting']


@pytest.fixture(autouse=True)
def _settings_api(tmp_path, monkeypatch):
    """A temp HOME and the API service; setting events go through it into the env journal."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    TOKEN_FILTER_RATE.clear()
    server = api_server_open(0)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                              daemon=True)
    thread.start()
    monkeypatch.setenv('CLACOTO_API_PORT', str(server.server_address[1]))
    yield
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _scratch(tmp_path, monkeypatch):
    """Store and journal on scratch paths, writing switched on; the journal file is the answer."""
    monkeypatch.setenv(cs.CLACOTO_SETTINGS_FILE_ENV, str(tmp_path / 'settings.json'))
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    return journal


def _events(journal):
    """The journalled lines as parsed envelopes; no file — no events."""
    if not journal.is_file():
        return []
    return [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
