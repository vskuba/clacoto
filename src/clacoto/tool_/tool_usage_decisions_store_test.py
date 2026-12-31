"""Tests of the decisions state store: one locked, atomic owner of `decisions.json`.

Two processes writing answers concurrently keep every entry (the lock, not luck); a broken
file on disk is never overwritten (the answer is refused, the bytes stay); a failed save
answers `ok: False` with an error. Generic phrases and a fixed clock keep the recency
deterministic; every state file lives in `tmp_path`.
"""
import json
import multiprocessing
from pathlib import Path

from clacoto.tool_ import tool_usage_decisions as decisions
from clacoto.tool_.tool_usage_decisions import tool_usage_decisions_decide
from clacoto.tool_.tool_usage_decisions_store import (
    TOOL_USAGE_DECISIONS_STATE_SCHEMA, TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY,
    tool_usage_decisions_store_migrate_state, tool_usage_decisions_store_state_change,
    tool_usage_decisions_store_state_load, tool_usage_decisions_store_state_save)

NOW = 1_900_000_000
DAY = 86400


def test_state_roundtrip(tmp_path):
    """The state loads empty, saves with a schema migration, and loads back with the full field set."""
    state_file = str(tmp_path / 'decisions.json')
    assert tool_usage_decisions_store_state_load(state_file) == {}
    assert tool_usage_decisions_store_state_save({'x': {'action': 'reject'}}, state_file)
    state = tool_usage_decisions_store_state_load(state_file)
    # The write migrates to the current schema: the entry gains the full field set, nothing lost.
    assert state[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] == TOOL_USAGE_DECISIONS_STATE_SCHEMA
    assert state['x'] == {'action': 'reject', 'note': '', 'ts': 0, 'weight': 0.0,
                          'name': '', 'done': False}


def test_legacy_state_migrates_with_backup_and_keeps_ids(tmp_path):
    """A legacy state file migrates on write, keeps its ids, and backs up the original once."""
    state_file = tmp_path / 'decisions.json'
    legacy = {'abc123abc123': {'action': 'accept', 'note': 'user accepted 2026-12-15',
                               'ts': NOW - DAY, 'weight': 75.15, 'name': '', 'done': False},
              'def456def456': {'action': 'reject', 'ts': NOW - DAY},
              'aaa111aaa111': {'action': 'later', 'note': 'wait', 'ts': NOW - DAY, 'weight': 3.0}}
    original = json.dumps(legacy, ensure_ascii=False, indent=1)
    state_file.write_text(original, encoding='utf-8')
    # A read never rewrites: the legacy file is returned as it is, no backup appears.
    loaded = tool_usage_decisions_store_state_load(str(state_file))
    assert loaded == legacy and not state_file.with_name('decisions.json.bak').exists()
    assert state_file.read_text(encoding='utf-8') == original
    # The next write migrates: backup first, ids and actions kept, accept stays accept.
    assert tool_usage_decisions_store_state_save(loaded, str(state_file))
    backup = state_file.with_name('decisions.json.bak')
    assert backup.read_text(encoding='utf-8') == original
    migrated = json.loads(state_file.read_text(encoding='utf-8'))
    assert migrated[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] == TOOL_USAGE_DECISIONS_STATE_SCHEMA
    assert set(migrated) - {TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY} == set(legacy)
    assert migrated['abc123abc123']['action'] == 'accept'
    assert migrated['abc123abc123']['note'] == 'user accepted 2026-12-15'
    assert migrated['abc123abc123']['ts'] == NOW - DAY
    assert migrated['def456def456']['action'] == 'reject'
    assert migrated['aaa111aaa111']['action'] == 'later'
    # A second write does not touch the backup: it keeps the pre-migration original.
    tool_usage_decisions_store_state_save(migrated, str(state_file))
    assert backup.read_text(encoding='utf-8') == original


def test_migration_normalizes_partial_entries_and_marks_done():
    """Migration fills the full field set, marks done entries, and keeps malformed entries untouched."""
    state = {'x1': {'action': 'done', 'ts': '17'}, 'x2': {'action': 'accept'},
             'x3': 'malformed-kept'}
    migrated = tool_usage_decisions_store_migrate_state(state)
    assert migrated['x1'] == {'action': 'done', 'note': '', 'ts': 17, 'weight': 0.0,
                              'name': '', 'done': True}
    assert migrated['x2']['done'] is False and migrated['x2']['ts'] == 0
    assert migrated['x3'] == 'malformed-kept'                     # nothing lost, even unparsable
    assert migrated[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] == TOOL_USAGE_DECISIONS_STATE_SCHEMA


def test_decisions_module_reexports_the_store(tmp_path):
    """The report module exposes the store path and migration and wraps the state reads and writes."""
    from clacoto.tool_ import tool_usage_decisions_store as store
    assert decisions.tool_usage_decisions_state_load is not store.tool_usage_decisions_store_state_load
    assert decisions.tool_usage_decisions_state_save is not store.tool_usage_decisions_store_state_save
    assert decisions.tool_usage_decisions_state_path is store.tool_usage_decisions_store_state_path
    assert decisions.tool_usage_decisions_migrate_state is store.tool_usage_decisions_store_migrate_state
    assert decisions.TOOL_USAGE_DECISIONS_STATE_SCHEMA == store.TOOL_USAGE_DECISIONS_STATE_SCHEMA
    state_file = str(tmp_path / 'decisions.json')
    assert decisions.tool_usage_decisions_state_save({'x': {'action': 'reject', 'ts': NOW}},
                                                     state_file, now=NOW, keep_days=90)
    assert decisions.tool_usage_decisions_state_load(state_file, now=NOW + DAY, keep_days=90)[
        'x']['action'] == 'reject'


def test_state_change_writes_one_entry_and_returns_it(tmp_path):
    """A change under the lock persists one entry, returns what was saved, sees the prior entry."""
    state_file = str(tmp_path / 'decisions.json')
    assert tool_usage_decisions_store_state_save({'x': {'action': 'reject', 'ts': 1}}, state_file)
    seen = {}

    def build(prior):
        seen['prior'] = prior
        return {'action': 'accept', 'note': 'now', 'ts': NOW, 'weight': 2.0,
                'name': 'demo', 'done': False}

    saved = tool_usage_decisions_store_state_change('x', build, state_file)
    assert seen['prior'] == {'action': 'reject', 'note': '', 'ts': 1, 'weight': 0.0,
                             'name': '', 'done': False}
    assert saved['action'] == 'accept' and saved['ts'] == NOW and saved['name'] == 'demo'
    loaded = tool_usage_decisions_store_state_load(state_file)
    assert loaded['x']['action'] == 'accept' and loaded['x']['done'] is False


def test_state_change_no_change_leaves_the_file(tmp_path):
    """A build that returns None writes nothing and answers None."""
    state_file = str(tmp_path / 'decisions.json')
    assert tool_usage_decisions_store_state_save({'x': {'action': 'reject'}}, state_file)
    before = (tmp_path / 'decisions.json').read_bytes()
    assert tool_usage_decisions_store_state_change('x', lambda prior: None, state_file) is None
    assert (tmp_path / 'decisions.json').read_bytes() == before


def test_state_change_two_processes_keep_all_answers(tmp_path):
    """Two processes, 40 different answers each: all 80 are kept (fork, no sleeps, no wall clock)."""
    state_file = str(tmp_path / 'decisions.json')
    context = multiprocessing.get_context('fork')
    workers = [context.Process(target=_write_batch, args=(worker, state_file, 40))
               for worker in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert all(worker.exitcode == 0 for worker in workers)
    state = tool_usage_decisions_store_state_load(state_file)
    assert len(state) - 1 == 80                                    # minus the `_schema` key
    for worker in range(2):
        for index in range(40):
            entry = state[f'w{worker}-{index:02d}']
            assert entry['note'] == f'answer {worker}/{index}'
            assert entry['action'] == 'accept'


def test_broken_file_is_never_overwritten(tmp_path):
    """A broken file on disk refuses the answer, names the file, and stays byte for byte."""
    state_file = tmp_path / 'decisions.json'
    state_file.write_bytes(b'{not json')
    result = tool_usage_decisions_store_state_change(
        'abc123abc123',
        lambda prior: {'action': 'accept', 'note': '', 'ts': NOW, 'weight': 0.0,
                       'name': '', 'done': False},
        str(state_file))
    assert 'error' in result and str(state_file) in result['error']
    assert state_file.read_bytes() == b'{not json'
    # A JSON value that is not a state map is refused the same way.
    state_file.write_bytes(b'[1, 2]')
    result = tool_usage_decisions_store_state_change('abc123abc123', lambda prior: {}, str(state_file))
    assert 'error' in result and state_file.read_bytes() == b'[1, 2]'


def test_failed_save_answers_an_error(tmp_path):
    """A change into an unwritable place answers an error naming the file."""
    blocker = tmp_path / 'blocker'
    blocker.write_text('not a directory', encoding='utf-8')
    state_file = str(blocker / 'decisions.json')
    result = tool_usage_decisions_store_state_change(
        'abc123abc123',
        lambda prior: {'action': 'accept', 'note': '', 'ts': NOW, 'weight': 0.0,
                       'name': '', 'done': False},
        state_file)
    assert 'error' in result and 'decisions.json' in result['error']


def test_decide_failed_save_gives_ok_false(tmp_path):
    """A decide whose save fails answers ok: False with an error, not a silent ok: True."""
    blocker = tmp_path / 'blocker'
    blocker.write_text('not a directory', encoding='utf-8')
    report = {'generated': NOW,
              'decisions': [{'id': 'abc123abc123', 'weight': 1.0}],
              'ready_to_close': [], 'settled': []}
    result = tool_usage_decisions_decide('abc123abc123', 'accept',
                                         path=str(blocker / 'decisions.json'), report=report)
    assert result['ok'] is False and 'error' in result


def test_missing_file_loads_empty(tmp_path):
    """Readers keep today's behaviour on a missing file: `{}`."""
    assert tool_usage_decisions_store_state_load(str(tmp_path / 'absent.json')) == {}


def test_verdict_state_reads_through_the_store(tmp_path, monkeypatch):
    """`tool_loop_verdict_decisions_state` reads the store file, not a second copy of the path."""
    from clacoto.tool_.tool_loop_verdict import tool_loop_verdict_decisions_state
    state_file = tmp_path / 'decisions.json'
    assert tool_usage_decisions_store_state_save({'x': {'action': 'accept', 'ts': NOW}},
                                           str(state_file))
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(state_file))
    assert tool_loop_verdict_decisions_state()['x']['action'] == 'accept'


def test_state_keep_drops_only_answers_older_than_the_period(tmp_path):
    """An answer is forgotten strictly after its keep days; the exact edge and malformed entries stay."""
    state = {
        'old': {'action': 'reject', 'ts': NOW - 91 * DAY},
        'edge': {'action': 'done', 'ts': NOW - 90 * DAY},
        'fresh': {'action': 'snooze', 'ts': NOW - 89 * DAY},
        'unknown': {'action': 'other', 'ts': NOW - 1000 * DAY},
        'no_ts': {'action': 'accept', 'ts': 0},
        'bad_ts': {'action': 'reject', 'ts': 'not-a-number'},
        'raw': 'malformed-kept',
        TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY: TOOL_USAGE_DECISIONS_STATE_SCHEMA,
    }
    kept = decisions.tool_usage_decisions_state_keep(state, now=NOW, keep_days=90)
    assert 'old' not in kept and 'fresh' in kept and 'unknown' in kept
    assert 'edge' in kept and 'no_ts' in kept and 'bad_ts' in kept and 'raw' in kept
    assert kept[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] == TOOL_USAGE_DECISIONS_STATE_SCHEMA
    file = tmp_path / 'decisions.json'
    assert decisions.tool_usage_decisions_state_save(state, str(file), now=NOW, keep_days=90)
    loaded = decisions.tool_usage_decisions_state_load(str(file), now=NOW, keep_days=90)
    assert 'old' not in loaded and 'edge' in loaded and 'raw' in loaded
    # A read leaves the file untouched; the next write physically drops the old answer.
    raw = file.read_text(encoding='utf-8')
    decisions.tool_usage_decisions_state_load(str(file), now=NOW + 1000 * DAY, keep_days=90)
    assert file.read_text(encoding='utf-8') == raw
    later = NOW + 1000 * DAY
    decisions.tool_usage_decisions_state_save(
        {'new': {'action': 'accept', 'ts': later}}, str(file), now=later, keep_days=90)
    migrated = json.loads(file.read_text(encoding='utf-8'))
    assert 'old' not in migrated and 'edge' not in migrated and 'raw' not in migrated
    assert migrated['new']['action'] == 'accept'


def test_state_change_physically_drops_forgotten_answers(tmp_path):
    """A locked state change drops answers past the keep period while adding the new answer."""
    state_file = str(tmp_path / 'decisions.json')
    assert tool_usage_decisions_store_state_save(
        {'old': {'action': 'reject', 'ts': NOW - 100 * DAY}}, state_file)
    saved = tool_usage_decisions_store_state_change(
        'new', lambda prior: {'action': 'accept', 'ts': NOW}, state_file,
        now=NOW, keep_days=90)
    assert saved['action'] == 'accept'
    on_disk = json.loads(Path(state_file).read_text(encoding='utf-8'))
    assert 'old' not in on_disk and on_disk['new']['action'] == 'accept'


def _write_batch(worker: int, path: str, count: int) -> None:
    """One fork child: `count` distinct answers through the locked change, asserting each save."""
    from clacoto.tool_.tool_usage_decisions_store import tool_usage_decisions_store_state_change

    for index in range(count):
        entry_id = f'w{worker}-{index:02d}'

        def build(prior, entry_id=entry_id, index=index, worker=worker):
            return {'action': 'accept', 'note': f'answer {worker}/{index}', 'ts': 0,
                    'weight': 1.0, 'name': '', 'done': False}

        result = tool_usage_decisions_store_state_change(entry_id, build, path)
        assert 'error' not in result, result

