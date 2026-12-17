"""Search memory M3 tests: the read side — learned block first, staleness, the result cache, flags.

Every test stands in a temp project (a temp `.clacoto/`, a temp cache dir): the real home and the
real project's memory are never touched. The cache tests drop the suite's probe marker so the cache
is exercised for real; the memory tests read a temp store. No network, no models, no live reranker.
"""
import json
import os
import time
from pathlib import Path

import pytest

import clacoto.tool_.tool_find_memory as mem
import clacoto.tool_.tool_find_journal as journal
import clacoto.tool_.tool_stats as stats
from clacoto.tool_.outcome.outcome import OutcomeRecord, outcome_intent_id
from clacoto.tool_.outcome import outcome_store as store
from clacoto.tool_.tool_catalog import tool_catalog
from clacoto.tool_.tool_find import _roots


@pytest.fixture
def proj(tmp_path, monkeypatch):
    """A temp clacoto project: `.clacoto/memory/local` exists, cwd stands inside it, cache → temp."""
    (tmp_path / '.clacoto' / 'memory' / 'local').mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(mem.TOOL_FIND_CACHE_DIR_ENV, str(tmp_path / 'find-cache'))
    monkeypatch.delenv(mem.TOOL_FIND_MEMORY_ENV, raising=False)
    return tmp_path


# ── L1 memory read ──


def test_no_clacoto_is_a_noop(tmp_path, monkeypatch):
    """No `.clacoto/` at the root: nothing is read, nothing prints — the search is unchanged."""
    monkeypatch.chdir(tmp_path)
    read = mem.tool_find_memory_read('find a tool by intent in words')
    assert read['memory'] == 'none' and read['record'] is None
    assert mem.tool_find_memory_lines(read) == []


def test_trusted_record_prints_the_learned_block_first(proj):
    """A trusted record whose Do tool exists: the Outcome block, marked '✓ learned', comes first."""
    query = 'find a tool by intent in words'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record())
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'trusted'
    lines = mem.tool_find_memory_lines(read)
    assert lines[0].startswith('✓ learned')
    body = '\n'.join(lines)
    assert 'Outcome: Search the layer by intent' in body
    assert 'Do:' in body and 'Look:' in body and 'Avoid:' in body and 'Guard:' in body


def test_stale_record_is_not_learned_and_marked_for_relearning(proj):
    """A trusted record whose Do tool is gone: not shown as learned, marked for re-learning in local/."""
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(do='cct tool_.no_such_module_xyz "<query>"'))
    read = mem.tool_find_memory_read(query)
    assert read['memory'] != 'trusted'
    assert read['gone'] == ['tool_.no_such_module_xyz'] and read['relearn'] is True
    assert not any('✓ learned' in line for line in mem.tool_find_memory_lines(read))
    state = store.outcome_store_local_load(proj, intent)
    assert state and state.get('relearn') is True


def test_draft_only_prints_one_unconfirmed_line(proj):
    """A draft only (no trusted record): one grey 'last time (unconfirmed)' line, no learned block."""
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_local_save(proj, intent, {'record': _record().to_dict(), 'intent': intent})
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'draft'
    lines = mem.tool_find_memory_lines(read)
    assert len(lines) == 1 and lines[0].startswith('last time (unconfirmed):')
    assert '✓ learned' not in lines[0]


def test_new_since_last_time_announces_a_confident_new_tool(proj):
    """Fingerprint changed since learning + a confident new tool above the learned one → announced first."""
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record())
    store.outcome_store_local_save(proj, intent, {'fp': 'old-fingerprint'})
    bases = _roots(None)[0]                       # the real search bases: the project plus the layer
    read = mem.tool_find_memory_read(query, bases)
    assert read['memory'] == 'trusted' and read['learn_fp'] == 'old-fingerprint'
    found = [{'name': 'acme_widget', 'weight': 9.0, 'coverage': 1.0}]
    lines = mem.tool_find_memory_lines(read, found, 'confident', bases)
    assert lines[0].startswith('new since last time: acme_widget')
    assert any(line.startswith('✓ learned') for line in lines)


def test_off_switch_disables_memory_and_cache(proj, monkeypatch):
    """`TOOL_FIND_MEMORY=0`: no memory read, no cache — the read side is fully off."""
    monkeypatch.setenv(mem.TOOL_FIND_MEMORY_ENV, '0')
    query = 'find a tool by intent in words'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record())
    assert mem.tool_find_memory_read(query)['memory'] == 'none'
    bases = _bases(proj)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is None
    mem.tool_find_memory_cache_store(query, bases, 5, False, [{'name': 'x'}], 'confident')
    assert not (proj / 'find-cache').exists() or not list((proj / 'find-cache').glob('*.json'))


# ── the result cache ──


def test_cache_miss_then_hit(proj, monkeypatch):
    """First search misses and stores; the second hits and reuses the ranking, verdict included."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    bases = _bases(proj)
    query = 'render a widget'
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is None
    assert mem.tool_find_memory_cache_status() == 'miss'
    found = [{'name': 'acme_widget', 'weight': 4.2, 'coverage': 1.0}]
    mem.tool_find_memory_cache_store(query, bases, 5, False, found, 'confident')
    again = mem.tool_find_memory_cache_lookup(query, bases, 5, False)
    assert again == found and mem.tool_find_memory_cache_status() == 'hit'
    payload = json.loads(next((proj / 'find-cache').glob('*.json')).read_text(encoding='utf-8'))
    assert payload['verdict'] == 'confident'


def test_cache_invalidates_when_a_tool_is_edited(proj, monkeypatch):
    """A tool edited → a new inventory fingerprint → the next lookup misses."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    bases = _bases(proj)
    query = 'render a widget'
    mem.tool_find_memory_cache_store(query, bases, 5, False, [{'name': 'acme_widget'}], 'confident')
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is not None
    # edit the tool's docstring and rebuild the inventory (the catalog re-walks under pytest)
    (proj / 'src' / 'acme_' / 'acme_widget.py').write_text(
        'def acme_widget(name):\n    """Render a widget by name, now with flair.\n\n'
        '    Search: render a widget; draw a widget by name."""\n', encoding='utf-8')
    mem._FP_MEMO.clear()
    bases = _bases(proj)
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is None
    assert mem.tool_find_memory_cache_status() == 'miss'


def test_cache_options_are_part_of_the_key(proj, monkeypatch):
    """A different limit (an option) is a different key: the cached ranking is not reused across options."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    bases = _bases(proj)
    query = 'render a widget'
    mem.tool_find_memory_cache_store(query, bases, 5, False, [{'name': 'acme_widget'}], 'confident')
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is not None
    assert mem.tool_find_memory_cache_lookup(query, bases, 9, False) is None     # another limit — another slot


def test_cache_bypassed_under_probe(proj, monkeypatch):
    """A probe/bench bypasses the cache read AND write: a stored entry is not served, nothing is written."""
    bases = _bases(proj)
    query = 'render a widget'
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    mem.tool_find_memory_cache_store(query, bases, 5, False, [{'name': 'acme_widget'}], 'confident')
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is None
    assert mem.tool_find_memory_cache_status() == 'miss'
    before = set((proj / 'find-cache').glob('*.json'))
    mem.tool_find_memory_cache_store(query + ' other', bases, 5, False, [{'name': 'y'}], 'weak')
    assert set((proj / 'find-cache').glob('*.json')) == before     # the probe wrote nothing


def test_cache_lru_bound(proj, monkeypatch):
    """The store holds at most TOOL_FIND_CACHE_MAX entries: the least recently used go out."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setattr(mem, 'TOOL_FIND_CACHE_MAX', 3)
    bases = _bases(proj)
    for i in range(6):
        mem.tool_find_memory_cache_store(f'render a widget {i}', bases, 5, False, [{'name': f'w{i}'}], 'weak')
    assert len(list((proj / 'find-cache').glob('*.json'))) <= 3


def test_cache_failure_is_soft(proj, monkeypatch):
    """A cache path that cannot be a directory: lookup misses, store does not throw — the answer lives."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    blocked = proj / 'blocked'
    blocked.write_text('not a directory', encoding='utf-8')
    monkeypatch.setenv(mem.TOOL_FIND_CACHE_DIR_ENV, str(blocked))
    bases = _bases(proj)
    assert mem.tool_find_memory_cache_lookup('render a widget', bases, 5, False) is None
    mem.tool_find_memory_cache_store('render a widget', bases, 5, False, [{'name': 'x'}], 'weak')   # no throw


def test_cache_default_lives_under_the_main_local_dir(proj, monkeypatch):
    """Without an override the cache sits in the project's local memory dir; a subfolder shares the main root."""
    import subprocess
    subprocess.run(['git', 'init', '-q', str(proj)], check=True)   # a real repo: a subfolder resolves to the root
    monkeypatch.delenv(mem.TOOL_FIND_CACHE_DIR_ENV, raising=False)
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)   # exercise the real default placement (temp cwd)
    sub = proj / 'src' / 'deep'
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    assert mem.tool_find_memory_cache_dir() == proj / '.clacoto' / 'memory' / 'local' / 'find-cache'


def test_find_reuses_the_cached_ranking(proj, monkeypatch):
    """`tool_find` itself: a second identical search is served from the cache (status hit), same ranking."""
    from clacoto.tool_.tool_find import tool_find
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setenv('TOOL_FIND_ROOTS', str(proj / 'src'))
    _bases(proj)
    query = 'render a widget by name'
    first = tool_find(query, limit=5)
    assert mem.tool_find_memory_cache_status() == 'miss'
    second = tool_find(query, limit=5)
    assert mem.tool_find_memory_cache_status() == 'hit'
    assert [h['name'] for h in second] == [h['name'] for h in first]


# ── journal flags ──


def test_flat_journal_carries_cache_and_memory(proj, monkeypatch):
    """The flat record and its step carry the cache/memory flags passed by the search body."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(proj / 'recipes.jsonl'))
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's-mem')
    assert journal.tool_find_journal_flat('render a widget', [{'name': 'acme_widget'}],
                                          cache='hit', memory='trusted')
    record, = journal.tool_find_journal_load()
    assert record['cache'] == 'hit' and record['memory'] == 'trusted'
    assert record['steps'][0]['cache'] == 'hit' and record['steps'][0]['memory'] == 'trusted'


def test_chain_journal_aggregates_step_flags(proj, monkeypatch):
    """A chain: cache 'hit' only when every step hit; memory the strongest any step read."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(proj / 'recipes.jsonl'))
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's-mem')
    result = {'steps': [
        {'text': 'a', 'found': [{'name': 'x'}], 'cache': 'hit', 'memory': 'draft'},
        {'text': 'b', 'found': [{'name': 'y'}], 'cache': 'miss', 'memory': 'trusted'}]}
    journal.tool_find_journal_chain('a then b', result)
    record, = journal.tool_find_journal_load()
    assert record['cache'] == 'miss'          # not every step hit
    assert record['memory'] == 'trusted'      # the strongest step read
    assert [s['memory'] for s in record['steps']] == ['draft', 'trusted']


def test_find_show_payload_carries_the_flags(proj, monkeypatch):
    """The unified `find.show` event carries record-level cache/memory beside the steps."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(proj / 'recipes.jsonl'))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(proj / 'events.jsonl'))
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's-mem')
    journal.tool_find_journal_flat('render a widget', [{'name': 'acme_widget'}],
                                   cache='hit', memory='draft')
    events = [json.loads(line) for line in (proj / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
    show = next(e for e in events if e.get('kind') == 'find.show')
    assert show['payload']['cache'] == 'hit' and show['payload']['memory'] == 'draft'


# ── stats KPIs ──


def test_search_section_has_memory_and_cache_kpis():
    """The two M3 rates ride in the right-column stack as a kpilist, not as extra top tiles."""
    search = next(s for s in stats._tool_stats_sections() if s['id'] == 'search')
    widgets = search['widgets']
    ids = {w['id'] for w in widgets}
    assert 'memory_hit_rate' in ids and 'cache_hit_rate' in ids
    # a kpilist covers exactly the two rates and sits in the right stack beside the funnel
    klist = next(w for w in widgets if w['type'] == 'kpilist' and w['id'] == 'memory_kpis')
    assert klist['ids'] == ['memory_hit_rate', 'cache_hit_rate']
    assert search['layout']['right'] == ['funnel', 'memory_kpis']
    # the covered KPIs drop out of the top tile row (renderSection): twelve tiles stay, not fourteen
    covered = {i for w in widgets if w['type'] == 'kpilist' for i in (w.get('ids') or [])}
    tiles = [w for w in widgets if w['type'] == 'kpi' and w['id'] not in covered]
    assert len(tiles) == 12
    assert all(w['id'] not in covered for w in tiles)
    # both rates are ordinary num/den pct KPIs, so the DOM-vs-JSON mirror reads them like any tile
    for kid in ('memory_hit_rate', 'cache_hit_rate'):
        kw = next(w for w in widgets if w['id'] == kid)
        assert kw['format'] == 'pct' and kw.get('num') and kw.get('den')


def test_stats_buckets_count_cache_and_memory_hits():
    """A `find.show` with flags feeds the cache/memory bucket metrics; an old record without them does not."""
    data = {'search': {}, 'hooks': {}, 'deploy': {}}
    items = {'search': {}, 'hooks': {}, 'deploy': {}}
    now = time.time()
    journal_events = [
        {'kind': 'find.show', 't': now, 'session': 's', 'cwd': '/tmp/x',
         'payload': {'steps': [{'verdict': 'confident'}], 'cache': 'hit', 'memory': 'trusted'}},
        {'kind': 'find.show', 't': now, 'session': 's', 'cwd': '/tmp/x',
         'payload': {'steps': [{'verdict': 'confident'}], 'cache': 'miss', 'memory': 'none'}},
        {'kind': 'find.show', 't': now, 'session': 's', 'cwd': '/tmp/x',
         'payload': {'steps': [{'verdict': 'confident'}]}},          # an old record: no flags
    ]
    stats._tool_stats_journal_buckets(journal_events, data, items, recipes_path='', root='')
    bucket = next(iter(next(iter(data['search'].values())).values()))
    assert bucket['cache_total'] == 2 and bucket['cache_hits'] == 1
    assert bucket['memory_total'] == 2 and bucket['memory_trusted'] == 1
    assert bucket['shown'] == 3                                  # every show counts in the denominator


# ── the memory bench rows ──


def test_memory_bench_rows(proj):
    """The read-side bench: the learned block prints first for a trusted record, ignored for a stale one."""
    rows = mem.tool_find_memory_bench(proj)
    assert [row['name'] for row in rows] == ['trusted learned block printed first',
                                             'stale record ignored (not learned)']
    assert all(row['ok'] for row in rows), rows


def _record(do='cct tool_.tool_find "<query>"', outcome='Search the layer by intent'):
    return OutcomeRecord(outcome=outcome, kind='tool', do=[do], look=['docs/tool_find.md'],
                         avoid=['guessing a module name'], guard=['read the docstring first'],
                         queries=['find a tool by intent in words'])


def _bases(base: Path):
    """A one-tool inventory base: a temp src with a single documented function."""
    src = base / 'src'
    (src / 'acme_').mkdir(parents=True, exist_ok=True)
    (src / 'acme_' / 'acme_widget.py').write_text(
        'def acme_widget(name):\n    """Render a widget by name.\n\n'
        '    Search: render a widget; draw a widget by name."""\n', encoding='utf-8')
    return [{'base': src, 'tag': 'project', 'records': tool_catalog(src)}]
