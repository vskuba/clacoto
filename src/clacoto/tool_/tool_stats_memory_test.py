"""Search memory M6 tests: the collector behind the learned-outcome card — rows, projects, privacy.

Every test stands in temp projects (a temp `.clacoto/`), never the real stores: the ones that count
rows pin the machine's own roots out (`only_temp_roots`), because a machine-wide report legitimately
includes what THIS machine learned — the layer checkout among them. Nothing here writes outside
`tmp_path`.

Search: tool_stats_memory tests, search memory page rows collect, learned outcome rows machine-wide.
"""
import time
from datetime import datetime

import pytest

from clacoto.tool_.outcome import outcome_store as store
from clacoto.tool_.outcome.outcome import OutcomeRecord, outcome_intent_id
from clacoto.tool_.tool_stats import (TOOL_STATS_MODEL_VERSION, tool_stats_model)
from clacoto.tool_.tool_stats_memory import (tool_stats_memory_collect, tool_stats_memory_roots)


@pytest.fixture
def only_temp_roots(monkeypatch):
    """Pin the machine's own roots (the layer checkout, the extensions) out: the temp dirs are the world.

    A machine-wide report legitimately lists what THIS machine learned, so the collector takes the
    known roots too; these tests count rows, so they ask for the temp stores only.
    """
    monkeypatch.setattr('clacoto.tool_.tool_stats_base._tool_stats_known_roots',
                        lambda root='': [])
    monkeypatch.setattr('clacoto.tool_.tool_stats_memory._tool_stats_memory_project_roots',
                        lambda root='': [])
    # The sandbox marks test runs synthetic; these tests exercise a person's report refresh.
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.delenv('TOOL_USAGE_SYNTHETIC', raising=False)


def test_no_store_anywhere_is_no_rows(tmp_path, only_temp_roots):
    """A project with no `.clacoto/`: no rows at all — the page falls to its own honest empty state."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    items = {'memory': {}}
    assert tool_stats_memory_collect([], str(proj), items) == 0
    assert items['memory'] == {}


def test_memory_row_carries_reads_by_day(tmp_path, only_temp_roots):
    """A record's per-day read split rides the row beside the lifetime totals — a day with no
    split in the state reads as an empty map, never as a guessed zero day."""
    proj = tmp_path / 'proj'
    _seed(proj, 'send a notification', reads={'reads': 3, 'last_read': 1766300000.0, 'reads_by_day': {'2026-12-20': 2,
                                                                           '2026-12-21': 1}})
    items = {'memory': {}}
    assert tool_stats_memory_collect([], str(proj), items) >= 1
    intent = outcome_intent_id('send a notification')
    row = items['memory'][f'{proj}|{intent}']
    assert row['reads'] == 3 and row['last_t'] == 1766300000.0
    assert row['reads_by_day'] == {'2026-12-20': 2, '2026-12-21': 1}
    store = proj / '.clacoto' / 'memory' / f'{intent}.json'
    assert row['written'] == store.stat().st_mtime


def test_configured_project_roots_with_memory_are_scanned_and_labelled(tmp_path, monkeypatch):
    """A configured checkout with a memory store appears without any event, under its own project name."""
    here, other = tmp_path / 'here', tmp_path / 'acme-dashboard'
    other.mkdir(parents=True)
    monkeypatch.setattr('clacoto.tool_.tool_stats_base._tool_stats_known_roots', lambda root='': [])
    monkeypatch.setattr('clacoto.tool_.tool_stats_base._tool_stats_project_index',
                        lambda root='': {'acme-dashboard': (str(other), 'machinery')})
    _seed(other, 'compact the event store', outcome='Compact with store_compact',
          do='clacoto.tool_.store.store_compact')
    items = {'memory': {}}
    assert tool_stats_memory_collect([], str(here), items) >= 1
    row = next(iter(items['memory'].values()))
    assert row['project'] == 'acme-dashboard' and row['root'] == str(other)
    assert row['outcome'] == 'Compact with store_compact'


def test_seeded_records_become_rows_with_their_own_root(tmp_path):
    """Two learned records: one row each, keyed by root and intent, carrying the pattern and the reads."""
    proj = tmp_path / 'notify'
    _seed(proj, 'send a notification to the ops channel', outcome='Use notify_send for the ops channel',
          do='clacoto.tool_.notify.notify_send', reads={'reads': 4, 'reads_exact': 3,
                                                        'last_read': time.time()})
    _seed(proj, 'rotate the api signing key', outcome='Rotate with key_rotate (ops only)',
          do='clacoto.tool_.keys.key_rotate', reads={'reads': 1, 'reads_similar': 1})
    items = {'memory': {}}
    assert tool_stats_memory_collect([], str(proj), items) >= 2
    intent = outcome_intent_id('send a notification to the ops channel')
    row = items['memory'][f'{proj}|{intent}']
    assert row['intent'] == intent and row['project'] == 'notify' and row['root'] == str(proj)
    assert row['outcome'] == 'Use notify_send for the ops channel' and row['kind'] == 'tool'
    assert row['do'] == ['clacoto.tool_.notify.notify_send']
    assert row['queries'] == ['send a notification to the ops channel']
    assert row['reads'] == 4 and row['reads_exact'] == 3 and row['reads_similar'] == 0
    assert row['last'] == datetime.now().strftime('%Y-%m-%d')
    assert row['redundant'] is False and 'relearn' not in row
    other = items['memory'][f"{proj}|{outcome_intent_id('rotate the api signing key')}"]
    assert other['reads_similar'] == 1 and other['reads_exact'] == 0 and other['last'] == ''


def test_stores_of_the_projects_searched_are_listed_too(tmp_path):
    """A project that was searched in this window but is not the collection root: its memory is listed."""
    here, there = tmp_path / 'here', tmp_path / 'there'
    _seed(there, 'compact the event store', outcome='Compact with store_compact',
          do='clacoto.tool_.store.store_compact')
    items = {'memory': {}}
    tool_stats_memory_collect([{'kind': 'find', 'cwd': str(there)}], str(here), items)
    rows = [row for row in items['memory'].values() if row['project'] == 'there']
    assert len(rows) == 1 and rows[0]['root'] == str(there)


def test_roots_are_deduplicated_and_unreadable_paths_dropped(tmp_path, only_temp_roots):
    """The root list is deduped by store; a cwd that no longer exists is skipped, never a crash."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    roots = tool_stats_memory_roots([{'cwd': str(proj)}, {'cwd': str(proj)}, {'cwd': str(proj)}],
                                    str(proj))
    assert roots.count(str(proj)) == 1
    assert str(tmp_path / 'gone-does-not-exist') not in tool_stats_memory_roots(
        [{'cwd': str(tmp_path / 'gone-does-not-exist')}], str(proj))


def test_a_broken_record_does_not_empty_the_page(tmp_path):
    """One unreadable record is a gap, not an empty page: the rest of the store still lists."""
    proj = tmp_path / 'proj'
    _seed(proj, 'send a notification to the ops channel', outcome='Use notify_send',
          do='clacoto.tool_.notify.notify_send')
    (proj / '.clacoto' / 'memory' / ('f' * 16 + '.json')).write_text('{ not json', encoding='utf-8')
    items = {'memory': {}}
    tool_stats_memory_collect([], str(proj), items)
    assert [row['outcome'] for row in items['memory'].values() if row['project'] == 'proj'] == \
        ['Use notify_send']


def test_wordings_are_reduced_when_queries_are_hidden(tmp_path, only_temp_roots):
    """`show_queries=False` (a shareable page): a stored wording keeps up to three words, not the text."""
    proj = tmp_path / 'proj'
    query = 'please send a notification to the ops channel at once before the deploy finishes'
    _seed(proj, query, outcome='Use notify_send', do='clacoto.tool_.notify.notify_send')
    items = {'memory': {}}
    tool_stats_memory_collect([], str(proj), items, show_queries=False)
    row = items['memory'][f'{proj}|{outcome_intent_id(query)}']
    assert row['outcome'] == 'Use notify_send'                      # the phrase is the record, kept
    assert row['queries'] and all(len(q.split()) <= 3 for q in row['queries'])
    assert all(q != query for q in row['queries'])                   # the wording itself is not shown


def test_machine_wide_refresh_forgets_gone_records_before_rows(tmp_path, only_temp_roots,
                                                               monkeypatch):
    """The refresh path (record_coverage) forgets a gone Do-tool record before collecting rows."""
    notes = []
    monkeypatch.setattr('clacoto.event_.event_note.event_note',
                        lambda *a, **k: notes.append((a, k)) or {'ok': True, 'error': ''})
    proj = tmp_path / 'gone'
    intent = _seed(proj, 'send a notification', outcome='Use notify_send',
                   do='cct tool_.notify.notify_send')
    items = {'memory': {}}
    assert tool_stats_memory_collect([], str(proj), items, forget_gone=True) == 0
    assert store.outcome_store_trusted_one(proj, intent) is None
    assert items['memory'] == {}
    assert len(notes) == 1
    (args, kwargs), = notes
    assert args[0:2] == ('Memory', 'info')
    assert args[2] == ('Search memory: "send a notification" forgotten, '
                       'its tool tool_.notify.notify_send is gone')
    assert kwargs == {'project': 'gone'}


def test_filtered_read_keeps_the_store_read_only(tmp_path, only_temp_roots):
    """The default report read lists even a record with a missing Do tool and writes nothing."""
    proj = tmp_path / 'readonly'
    intent = _seed(proj, 'send a notification', outcome='Use notify_send',
                   do='clacoto.tool_.notify.notify_send')
    items = {'memory': {}}
    assert tool_stats_memory_collect([], str(proj), items) == 1
    assert items['memory'][f'{proj}|{intent}']['project'] == 'readonly'
    assert store.outcome_store_trusted_one(proj, intent) is not None


def test_refresh_builds_the_whole_catalogue_once_for_sixty_records(tmp_path, only_temp_roots,
                                                                    monkeypatch):
    """A 60-record store builds every root's catalogue once and stays under the refresh budget."""
    import clacoto.tool_.tool_collections as collections
    import clacoto.tool_.tool_find_roots as roots
    proj = tmp_path / 'proj'
    project_tools = proj / '.clacoto' / 'tools'
    (project_tools / 'proj_').mkdir(parents=True)
    (project_tools / 'proj_' / 'proj_tool.py').write_text(
        'def proj_tool():\n    """Do project work.\n\n    Search: do project work."""\n',
        encoding='utf-8')
    universal = tmp_path / 'universal'
    (universal / 'shared_').mkdir(parents=True)
    (universal / 'shared_' / 'shared_tool.py').write_text(
        'def shared_tool():\n    """Do shared work.\n\n    Search: do shared work."""\n',
        encoding='utf-8')
    core = tmp_path / 'core'
    (core / 'core_').mkdir(parents=True)
    (core / 'core_' / 'core_tool.py').write_text(
        'def core_tool():\n    """Do core work.\n\n    Search: do core work."""\n',
        encoding='utf-8')
    monkeypatch.setattr(roots, 'TOOL_CATALOG_ROOT', core)
    monkeypatch.setattr(roots, 'tool_find_roots_extension_rows', lambda: [])
    monkeypatch.setattr(collections, 'tool_collections', lambda: [{
        'name': 'clacoto-tools', 'package': 'clacoto_tools', 'version': '1', 'root': universal,
        'tag': 'clacoto-tools 1'}])
    calls = []
    real_scan = roots.tool_find_roots_scan

    def counting(base, package=''):
        calls.append(str(base))
        return real_scan(base, package=package)

    monkeypatch.setattr(roots, 'tool_find_roots_scan', counting)
    for number in range(60):
        word = f'need{chr(97 + number // 26)}{chr(97 + number % 26)}'
        _seed(proj, f'run the project tool {word}', outcome='Use proj_tool',
              do='cct proj_.proj_tool')
    items = {'memory': {}}
    started = time.perf_counter()
    assert tool_stats_memory_collect([], str(proj), items, forget_gone=True,
                                     catalog=[{'fake': True}]) == 60
    elapsed = time.perf_counter() - started
    assert elapsed < 0.3
    assert calls.count(str(project_tools.resolve())) == 1
    assert calls.count(str(universal.resolve())) == 1
    assert calls.count(str(core.resolve())) == 1


def test_search_section_carries_the_map_and_its_help(tmp_path, only_temp_roots):
    """The move (owner 19.12): the `memory` widget rides in the `search` section, the page is gone.

    `search_memory` no longer exists as a section; the widget declares `map` (the empty-state
    permission) and carries `help` — the "How to read this" text moved onto the card.
    """
    proj = tmp_path / 'proj'
    proj.mkdir()
    model = tool_stats_model(days=7, root=str(proj), catalog=[],
                             usage_path=str(tmp_path / 'u.jsonl'),
                             recipes_path=str(tmp_path / 'r.jsonl'),
                             missing_path=str(tmp_path / 'm.jsonl'),
                             journal_path=str(tmp_path / 'j.jsonl'),
                             tokens_cache_path=str(tmp_path / 't.json'))
    assert model['version'] == TOOL_STATS_MODEL_VERSION and TOOL_STATS_MODEL_VERSION == 64
    sections = [section['id'] for section in model['sections']]
    assert 'search_memory' not in sections
    section = next(one for one in model['sections'] if one['id'] == 'search')
    widget = next(w for w in section['widgets'] if w['type'] == 'memory')
    assert widget['map'] == 'memory' and widget['filter'] is True   # the empty state rides on `map`
    assert widget['help'] and any('learned outcome' in one for one in widget['help'])
    assert section['items']['memory'] == {}                        # an empty snapshot is still a map


def test_hooks_items_carry_the_shown_prints_and_the_approved_looks(tmp_path):
    """Model 53 (rows since 56 carry `prompt`): the hooks items hold the prints, looks, agent texts."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    model = tool_stats_model(days=7, root=str(proj), catalog=[],
                             usage_path=str(tmp_path / 'u.jsonl'),
                             recipes_path=str(tmp_path / 'r.jsonl'),
                             missing_path=str(tmp_path / 'm.jsonl'),
                             journal_path=str(tmp_path / 'j.jsonl'),
                             tokens_cache_path=str(tmp_path / 't.json'))
    section = next(one for one in model['sections'] if one['id'] == 'hooks')
    assert isinstance(section['items']['hook_widgets'], list)
    looks = section['items']['hook_looks']
    assert looks and all(set(('package', 'name', 'state', 'text', 'on', 'off_text')) <= set(row) for row in looks)
    assert any(row['name'] == 'retro_out' and row['state'] == 'appended' for row in looks)
    agent_texts = section['items']['hook_agent_texts']
    assert agent_texts and all(set(('package', 'name', 'state', 'event', 'field', 'text', 'at', 'prompt'))
                               <= set(row) for row in agent_texts)


def _seed(proj, query, outcome='Use the ready tool', do='clacoto.tool_.acme.acme_do', reads=None):
    """One trusted record in a temp store, with this machine's local state written beside it."""
    (proj / '.clacoto' / 'tools').mkdir(parents=True, exist_ok=True)  # a current-layer checkout
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, OutcomeRecord(
        outcome=outcome, kind='tool', do=[do], look=['docs/acme.md'], guard=['none'],
        queries=[query]))
    state = dict(reads or {})
    state.setdefault('queries', [query])
    store.outcome_store_local_save(proj, intent, state)
    return intent
