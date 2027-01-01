"""Search memory M3 tests: the read side — learned block first, staleness, the result cache, flags.

Every test stands in a temp project (a temp `.clacoto/`, a temp cache dir): the real home and the
real project's memory are never touched. The cache tests drop the suite's probe marker so the cache
is exercised for real; the memory tests read a temp store. No network, no models, no live reranker.
"""
import hashlib
import json
import os
import time
from pathlib import Path

import pytest

import clacoto.tool_.tool_find as find
import clacoto.tool_.tool_find_memory as mem
import clacoto.tool_.tool_find_journal as journal
import clacoto.tool_.section_.tool_stats_section_rows as section_rows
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
    # The sandbox marks test runs synthetic; these tests exercise a person's search.
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.delenv('TOOL_USAGE_SYNTHETIC', raising=False)
    return tmp_path


@pytest.fixture(autouse=True)
def event_notes(monkeypatch):
    """Capture core event notes so no test touches the real token or outbox."""
    notes = []
    import clacoto.event_.event_note as event_note_mod
    monkeypatch.setattr(event_note_mod, 'event_note',
                        lambda *a, **k: notes.append((a, k)) or {'ok': True, 'error': ''})
    return notes


# ── L1 memory read ──


def test_no_clacoto_is_a_noop(tmp_path, monkeypatch):
    """No `.clacoto/` at the root: nothing is read, nothing prints — the search is unchanged."""
    monkeypatch.chdir(tmp_path)
    read = mem.tool_find_memory_read('find a tool by intent in words')
    assert read['memory'] == 'none' and read['record'] is None
    assert mem.tool_find_memory_lines(read) == []


def test_trusted_record_prints_the_learned_block_first(proj):
    """A trusted record whose Do tool exists: the from-memory answer comes first."""
    query = 'find a tool by intent in words'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record())
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'trusted'
    lines = mem.tool_find_memory_lines(read)
    assert lines[0] == 'from memory: tool_.tool_find ✓'
    body = '\n'.join(lines)
    assert 'Outcome: Search the layer by intent' in body
    assert 'Do:' in body and 'Look:' in body and 'Avoid:' in body and 'Guard:' in body


def test_stale_record_is_forgotten_not_learned(proj, event_notes):
    """A trusted record whose Do tool is gone: not shown, and forgotten with its local state."""
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(do='cct tool_.no_such_module_xyz "<query>"'))
    read = mem.tool_find_memory_read(query)
    assert read['memory'] != 'trusted'
    assert read['gone'] == ['tool_.no_such_module_xyz']
    assert 'relearn' not in read
    assert not any(line.startswith(('from memory:', 'solved by hand before:'))
                   for line in mem.tool_find_memory_lines(read))
    assert store.outcome_store_trusted_one(proj, intent) is None
    assert store.outcome_store_local_load(proj, intent) is None
    assert len(event_notes) == 1
    args, kwargs = event_notes[0]
    assert args == ('Memory', 'info',
                    f'Search memory: "{query}" forgotten, its tool tool_.no_such_module_xyz is gone')
    assert kwargs == {'project': proj.name}


def test_stale_record_is_kept_by_an_explicit_root_search(proj, monkeypatch):
    """`cct find --root DIR` is an inspection: a gone record is reported but never forgotten."""
    _m4_env(proj, monkeypatch)
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(proj / 'recipes.jsonl'))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(proj / 'events.jsonl'))
    query = 'render a widget by name'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct tool_.no_such_module_xyz "<query>"', queries=[query]))
    find.tool_find_main([query, '--root', str(proj / 'src'), '--flat'])
    assert store.outcome_store_trusted_one(proj, intent) is not None
    assert store.outcome_store_local_load(proj, intent) is None


def test_stale_record_is_kept_by_a_probe_and_a_bench(proj, monkeypatch):
    """A probe search and a bench are not a person's search: neither forgets a gone record."""
    from clacoto.tool_.tool_usage import tool_usage_scope_probe, tool_usage_synthetic_scope
    query = 'render a widget by name'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct tool_.no_such_module_xyz "<query>"', queries=[query]))
    with tool_usage_scope_probe():
        read = mem.tool_find_memory_read(query)
    assert read['gone'] == ['tool_.no_such_module_xyz']
    assert store.outcome_store_trusted_one(proj, intent) is not None
    with tool_usage_synthetic_scope():
        read = mem.tool_find_memory_read(query)
    assert read['gone'] == ['tool_.no_such_module_xyz']
    assert store.outcome_store_trusted_one(proj, intent) is not None


def test_hand_solved_records_are_never_stale(proj, event_notes):
    """Own-code and shell records have no Do module: a search never forgets them."""
    own = OutcomeRecord(outcome='Wrote an export script', kind='own-code',
                        do=['wrote scripts/export_chart.py'], queries=['export the sales chart'])
    shell = OutcomeRecord(outcome='Ran the test suite', kind='shell',
                          do=['ran pytest -q'], queries=['run the test suite'])
    store.outcome_store_trusted_save(proj, outcome_intent_id('export the sales chart'), own)
    store.outcome_store_trusted_save(proj, outcome_intent_id('run the test suite'), shell)
    assert mem.tool_find_memory_read('export the sales chart')['memory'] == 'trusted'
    assert mem.tool_find_memory_read('run the test suite')['memory'] == 'trusted'
    assert store.outcome_store_trusted_one(proj, outcome_intent_id('export the sales chart'))
    assert store.outcome_store_trusted_one(proj, outcome_intent_id('run the test suite'))
    assert event_notes == []


def test_two_concurrent_searches_forget_a_gone_record_without_failing(proj, event_notes):
    """Two searches racing on one stale record both answer and only one forgets it."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct tool_.no_such_module_xyz "<query>"'))
    barrier = Barrier(2)

    def search():
        barrier.wait()
        return mem.tool_find_memory_read(query)

    with ThreadPoolExecutor(max_workers=2) as pool:
        reads = list(pool.map(lambda _: search(), range(2)))
    assert all(one['memory'] != 'trusted' for one in reads)
    assert all(one['gone'] == ['tool_.no_such_module_xyz'] for one in reads)
    assert store.outcome_store_trusted_one(proj, intent) is None
    assert len(event_notes) == 1


def test_old_local_relearn_key_is_ignored(proj):
    """An old local file carrying `relearn` neither hides a fresh record nor leaks into the answer."""
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record())
    store.outcome_store_local_save(proj, intent, {'relearn': True})
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'trusted' and 'relearn' not in read
    state = store.outcome_store_local_load(proj, intent)
    assert state and state.get('relearn') is True     # ignored, not rewritten


def test_draft_only_prints_one_unconfirmed_line(proj):
    """A draft only (no trusted record): one grey prior-attempt line, no learned block."""
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_local_save(proj, intent, {'record': _record().to_dict(), 'intent': intent})
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'draft'
    lines = mem.tool_find_memory_lines(read)
    assert len(lines) == 1 and lines[0].startswith('prior attempt (draft):')
    assert '✓' not in lines[0]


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
    assert any(line == 'from memory: tool_.tool_find ✓' for line in lines)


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
    # reword the tool's first docstring line (a ranking-relevant edit) and rebuild the inventory
    # without rewriting the file back (the catalog re-walks under pytest)
    (proj / 'src' / 'acme_' / 'acme_widget.py').write_text(
        'def acme_widget(name):\n    """Render a widget by name, now with flair.\n\n'
        '    Search: render a widget; draw a widget by name."""\n', encoding='utf-8')
    mem._FP_MEMO.clear()
    bases = _bases(proj, write=False)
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


# ── inventory fingerprint: per root, content of the ranking slice ──

_WIDGET_SRC = '''def acme_widget(name):
    """Render a widget by name.

    Args:
        name: the widget to draw.

    Search: render a widget; draw a widget by name.
    """
    return name
'''

_NOTIFY_SRC = '''def notify_send(text):
    """Send a widget notification to a channel.

    Args:
        text: the message body.

    Search: send a widget notification; notify a widget channel.
    """
    return text
'''

_LEDGER_SRC = '''def beta_ledger_open(day):
    """Open the daily beta ledger.

    Args:
        day: the date to open.

    Search: open the daily ledger; beta ledger for a day.
    """
    return day
'''

_README_SRC = '''# Contents

| File | Contents |
|------|----------|
| `tool_widget.md` | How the widget renderer lays out. |

The index prose below the table is not a topic row.
'''


@pytest.fixture
def fp_roots(tmp_path, monkeypatch):
    """Two roots of one search: a shared layer (tools + docs/readme.md) and a consumer project."""
    monkeypatch.setenv('TOOL_CATALOG_CACHE', '0')          # the disk cache must not answer the replay
    layer = tmp_path / 'layer'
    project = tmp_path / 'project'
    for sub, name, src in (('acme_', 'acme_widget.py', _WIDGET_SRC),
                           ('notify_', 'notify_send.py', _NOTIFY_SRC)):
        (layer / sub).mkdir(parents=True)
        (layer / sub / name).write_text(src, encoding='utf-8')
    (layer / 'docs').mkdir(parents=True)
    (layer / 'docs' / 'readme.md').write_text(_README_SRC, encoding='utf-8')
    (project / 'beta_').mkdir(parents=True)
    (project / 'beta_' / 'beta_ledger.py').write_text(_LEDGER_SRC, encoding='utf-8')
    return layer, project


def test_fingerprint_survives_bodies_touches_and_prose(fp_roots):
    """Body edits, mtime-only touches, docstring middle prose and index-file prose move no digest."""
    layer, project = fp_roots
    widget, ledger = layer / 'acme_' / 'acme_widget.py', project / 'beta_' / 'beta_ledger.py'
    bases = _fp_bases(layer, project)
    mem._FP_MEMO.clear()
    before = mem.tool_find_memory_inventory_fingerprint(bases)
    for i in range(3):                                     # code bodies: no indexed word moved
        widget.write_text(_WIDGET_SRC + f'\ndef _helper_{i}(x):\n    return x\n', encoding='utf-8')
    for i in range(3):                                     # middle prose: not the first, not the Search line
        widget.write_text(_WIDGET_SRC.replace('    Args:', f'    Prose note {i}: internals.\n\n    Args:', 1),
                          encoding='utf-8')
    for i in range(3):                                     # stamps: a checkout/build rewriting mtimes
        moment = 1_600_000_000_000_000_000 + i * 10 ** 9
        os.utime(widget, ns=(moment, moment))
        os.utime(ledger, ns=(moment, moment))
    for i in range(3):                                     # the index file away from a Contents row
        (layer / 'docs' / 'readme.md').write_text(_README_SRC + f'\nMore prose {i}.\n', encoding='utf-8')
    bases = _fp_bases(layer, project)
    mem._FP_MEMO.clear()
    assert mem.tool_find_memory_inventory_fingerprint(bases) == before


def test_fingerprint_moves_on_ranking_relevant_edits(fp_roots):
    """Every edit that can move the ranking moves the digest: name, path, first line, Search, add, drop.

    A `docs/readme.md` topic row moves nothing: search reads page heads, not the readme."""
    layer, project = fp_roots
    widget = layer / 'acme_' / 'acme_widget.py'

    def fp():
        mem._FP_MEMO.clear()
        return mem.tool_find_memory_inventory_fingerprint(_fp_bases(layer, project))

    moves = [
        ('rename', lambda: widget.write_text(_WIDGET_SRC.replace('acme_widget', 'acme_draw'),
                                             encoding='utf-8')),
        ('first line', lambda: widget.write_text(_WIDGET_SRC.replace('Render a widget by name.',
                                                                     'Draw a widget now.'), encoding='utf-8')),
        ('search line', lambda: widget.write_text(_WIDGET_SRC.replace('render a widget', 'paint a widget'),
                                                  encoding='utf-8')),
        ('new tool', [lambda: (layer / 'extra_').mkdir(),
                      lambda: (layer / 'extra_' / 'extra_run.py').write_text(
                          'def extra_run():\n    """Run the extra step.\n\n    Search: run extra."""\n',
                          encoding='utf-8')]),
        ('dropped tool', lambda: widget.unlink()),
    ]
    for case, steps in moves:
        seen = fp()
        for step in ([steps] if callable(steps) else steps):
            step()
        assert fp() != seen, case


def test_fingerprint_is_per_root(fp_roots):
    """One root's slice answers for that root alone: a project edit never moves the layer's digest."""
    layer, project = fp_roots
    layer_records = tool_catalog(layer)
    before = mem.tool_find_memory_root_fingerprint(layer, layer_records, 'layer')
    (project / 'beta_' / 'extra.py').write_text(
        'def extra_note():\n    """Write an extra note.\n\n    Search: note."""\n', encoding='utf-8')
    assert mem.tool_find_memory_root_fingerprint(layer, tool_catalog(layer), 'layer') == before
    assert mem.tool_find_memory_root_fingerprint(layer, tool_catalog(layer), 'other') != before


def test_fingerprint_churn_replay_keeps_cached_answers(fp_roots, monkeypatch):
    """The measured cascade (24 fingerprint changes in ~32 h) replayed on a fixture: the old digest
    moved on every event and orphaned the cached ranking; the new one survived all 24 and moved only
    on the ranking-relevant edit that ended the sequence."""
    layer, project = fp_roots
    tmp_path = project.parent
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(mem.TOOL_FIND_CACHE_DIR_ENV, str(tmp_path / 'find-cache'))
    monkeypatch.delenv(mem.TOOL_FIND_MEMORY_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    widget, notify = layer / 'acme_' / 'acme_widget.py', layer / 'notify_' / 'notify_send.py'
    ledger, readme = project / 'beta_' / 'beta_ledger.py', layer / 'docs' / 'readme.md'

    # the 32 h of the shop cache: layer and project bodies, checkout touches, prose, index prose
    seq = ([('body', widget), ('body', notify), ('touch', widget), ('touch', notify),
            ('prose', widget), ('prose', notify), ('readme', readme), ('body', ledger),
            ('touch', ledger), ('prose', ledger)] * 2
           + [('body', widget), ('touch', notify), ('body', ledger), ('touch', widget)])
    assert len(seq) == 24
    bases = _fp_bases(layer, project)
    mem._FP_MEMO.clear()
    old_fp, new_fp = _legacy_inventory_fingerprint(bases), mem.tool_find_memory_inventory_fingerprint(bases)
    query, ranking = 'render a widget by name', [{'name': 'acme_widget', 'weight': 6.0}]
    mem.tool_find_memory_cache_store(query, bases, 5, False, ranking, 'confident')
    old_moves = new_moves = 0
    for i, (kind, path) in enumerate(seq):
        if kind == 'body':
            path.write_text(path.read_text(encoding='utf-8') + f'\ndef _helper_{i}(x):\n    return x\n',
                            encoding='utf-8')
        elif kind == 'touch':
            moment = 1_600_000_000_000_000_000 + i * 10 ** 9
            os.utime(path, ns=(moment, moment))
        elif kind == 'prose':
            path.write_text(path.read_text(encoding='utf-8').replace(
                '    Args:', f'    Prose {i}: internals.\n\n    Args:', 1), encoding='utf-8')
        else:
            path.write_text(path.read_text(encoding='utf-8') + f'\nMore prose {i}.\n', encoding='utf-8')
        bases = _fp_bases(layer, project)
        mem._FP_MEMO.clear()
        legacy, fresh = _legacy_inventory_fingerprint(bases), mem.tool_find_memory_inventory_fingerprint(bases)
        old_moves += legacy != old_fp
        new_moves += fresh != new_fp
        old_fp, new_fp = legacy, fresh
    assert old_moves == 24 and new_moves == 0                        # the churn, and none of it ranking
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) == ranking
    assert mem.tool_find_memory_cache_status() == 'hit'              # the answer of 4 minutes ago survives
    widget.write_text(_WIDGET_SRC.replace('Render a widget by name.', 'Draw the widget panel.'),
                      encoding='utf-8')                              # now a real ranking edit
    bases = _fp_bases(layer, project)
    mem._FP_MEMO.clear()
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is None
    assert mem.tool_find_memory_cache_status() == 'miss'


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
    """Model 30 (the Search redesign): the exact/similar/cache rates left the KPI row for the
    pipeline's Memory stage; ONE honest answered-rate tile (`s_mem`) stays on top. The stage rows
    are ordinary num/den metric reads, so the DOM-vs-JSON mirror reads them like tiles did."""
    search = next(s for s in stats._tool_stats_sections() if s['id'] == 'search')
    widgets = search['widgets']
    ids = {w['id'] for w in widgets}
    pipe = next(w for w in widgets if w['type'] == 'pipeline')
    stage = next(s for s in pipe['stages'] if s.get('step', '').endswith('Memory'))
    seen = set()
    for r in stage['rows']:
        seen.add(r.get('metric') or r.get('num') or r.get('agg'))
    assert {'memory_trusted', 'memory_similar', 'cache_hits', 'memory_records'} <= seen
    assert stage['mirrors'] == 's_mem'
    mem = next(w for w in widgets if w['id'] == 's_mem')
    assert mem['format'] == 'pct' and mem['num'] == 'memory_answered' and mem['den'] == 'memory_total'
    # six tiles answer the page; the old rate kpilist and the duplicate count tile are gone
    tiles = [w for w in widgets if w['type'] == 'kpi']
    assert {w['id'] for w in tiles} == {'s_miss', 's_zero', 's_weak', 's_used', 's_offered', 's_mem', 's_volume'}
    assert 'outcome_other_count' not in ids and 'memory_kpis' not in ids


def test_stats_buckets_count_cache_and_memory_hits():
    """A `find.show` with flags feeds the bucket metrics; an old record without them does not."""
    data = {'search': {}, 'hooks': {}, 'deploy': {}}
    items = {'search': {}, 'hooks': {}, 'deploy': {}}
    now = time.time()
    journal_events = [
        {'kind': 'find.show', 't': now, 'session': 's', 'cwd': '/tmp/x',
         'payload': {'steps': [{'verdict': 'confident'}], 'cache': 'hit', 'memory': 'trusted'}},
        {'kind': 'find.show', 't': now, 'session': 's', 'cwd': '/tmp/x',
         'payload': {'steps': [{'verdict': 'confident'}], 'cache': 'miss', 'memory': 'none'}},
        {'kind': 'find.show', 't': now, 'session': 's', 'cwd': '/tmp/x',
         'payload': {'steps': [{'verdict': 'confident'}], 'cache': 'miss', 'memory': 'similar'}},
        {'kind': 'find.show', 't': now, 'session': 's', 'cwd': '/tmp/x',
         'payload': {'steps': [{'verdict': 'confident'}], 'cache': 'miss', 'memory': 'draft'}},
        {'kind': 'find.show', 't': now, 'session': 's', 'cwd': '/tmp/x',
         'payload': {'steps': [{'verdict': 'confident'}]}},          # an old record: no flags
    ]
    section_rows._tool_stats_journal_buckets(journal_events, data, items, recipes_path='', root='')
    bucket = next(iter(next(iter(data['search'].values())).values()))
    assert bucket['cache_total'] == 4 and bucket['cache_hits'] == 1
    assert bucket['memory_total'] == 4 and bucket['memory_trusted'] == 1
    assert bucket['memory_similar'] == 1                           # M4: the similar half, apart
    assert bucket['memory_answered'] == 2                        # trusted + similar; a draft never answers
    assert bucket['shown'] == 5                                  # every show counts in the denominator


# ── the memory bench rows ──


@pytest.mark.clacoto_bench
def test_memory_bench_rows(proj):
    """The read-side bench: the learned block, the stale record, the M4 wording rows, the M5 rows.

    Bench level: it runs the whole memory bench (`tool_find_memory_bench`), the heaviest read-side
    pass; it sits out the default run and comes back with `-m clacoto_bench` or CLACOTO_TESTS_BENCH=1.
    """
    rows = mem.tool_find_memory_bench(proj)
    assert [row['name'] for row in rows] == ['trusted learned block printed first',
                                             'stale record ignored (not learned)',
                                             'paraphrase (Russian words) reaches the learned record',
                                             'unrelated query does not reach the learned records',
                                             'confident real tool stays above a weak learned row',
                                             'avoid penalty demotes the wrong tool but never removes it',
                                             'redundant learned record stops being shown first']
    assert all(row['ok'] for row in rows), rows


def test_paraphrase_reaches_the_learned_record(proj, monkeypatch):
    """No exact record for the wording, but the learned entry is the confident top: block first."""
    from clacoto.tool_.tool_find import tool_find
    _m4_env(proj, monkeypatch)
    # coined words: nothing in the catalog carries them, so only the learned line can match —
    # the confidence, then, belongs to the record alone
    stored, learned = 'fuzzle the quokka wamble sledger', 'The learned sledger audit flow'
    store.outcome_store_trusted_save(proj, outcome_intent_id(stored), _record(
        do='cct acme_.acme_widget "<query>"', outcome=learned, queries=[stored]))
    query = 'fuzzle the quokka wamble'                        # same record, other words: 'sledger' fell out
    found = tool_find(query, limit=5)
    assert all(row.get('kind') != 'memory' for row in found)  # the tools list never carries a memory row
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'similar'
    assert read['similar']['confident'] is True
    assert read['similar']['matched'] == stored
    assert read['similar']['outcome'] == learned
    lines = mem.tool_find_memory_lines(read)
    assert lines[0] == 'from memory: acme_.acme_widget ✓'
    assert f"matched wording: '{stored}'" in lines
    assert f'Outcome: {learned}' in '\n'.join(lines)
    # the block above the list is the row's voice — the list itself stays the tools, row hidden
    shown = mem.tool_find_memory_rows(read, found, 'confident')
    assert [row.get('kind') for row in shown] == [row.get('kind') for row in found]


def test_weak_learned_row_sits_below_a_confident_tool(proj, monkeypatch):
    """A learned record that only ranked: one `learned:` row among the tools, never first."""
    from clacoto.tool_.tool_find import tool_find, tool_find_text
    _m4_env(proj, monkeypatch)
    stored = 'the widget carousel'                            # shares one concept with the query
    store.outcome_store_trusted_save(proj, outcome_intent_id(stored), _record(
        do='cct acme_.acme_widget "<query>"', outcome='Draw the carousel of widgets',
        queries=[stored]))
    query = 'render a widget by name'                         # the tool's own wording: a confident real hit
    found = tool_find(query, limit=5)
    assert found and found[0]['name'] == 'acme_widget'
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'similar' and read['similar']['confident'] is False
    assert mem.tool_find_memory_lines(read) == []            # no block for a row that only ranked
    shown = mem.tool_find_memory_rows(read, found, 'confident')
    kinds = [row.get('kind') for row in shown]
    assert kinds[0] != 'memory'                              # a confident tool keeps the first line
    assert 'memory' in kinds and kinds.index('memory') > 0
    assert 'learned: Draw the carousel of widgets' in tool_find_text(shown)


def test_unrelated_query_neither_memory_nor_noise(proj, monkeypatch):
    """A query with nothing learned about it: no row, no line — and the tools list is exactly the old one."""
    from clacoto.tool_.tool_find import tool_find
    _m4_env(proj, monkeypatch)
    store.outcome_store_trusted_save(proj, outcome_intent_id('find a tool by intent in words'),
                                     _record(do='cct acme_.acme_widget "<query>"'))
    query = 'rotate the api signing key'
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')         # both runs rank for real: nothing cached between them
    found = tool_find(query, limit=5)
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'none' and read.get('similar') is None
    assert mem.tool_find_memory_lines(read) == []
    assert mem.tool_find_memory_rows(read, found, 'weak') == found
    # memory off, the same query runs: the learned line only joins the vocabulary, it cannot answer
    # a query it shares no word with — the tools stand in the same order (weights may shift by the
    # one-document rarity drift of the bigger corpus, order never)
    monkeypatch.setenv(mem.TOOL_FIND_MEMORY_ENV, '0')
    assert [row['name'] for row in tool_find(query, limit=5)] == [row['name'] for row in found]


def test_drafts_are_not_indexed(proj, monkeypatch):
    """A draft is unproven: it never joins the corpus, so a paraphrase does not pretend it is learned."""
    from clacoto.tool_.tool_find import tool_find
    _m4_env(proj, monkeypatch)
    intent = outcome_intent_id('find a tool by intent in words')
    store.outcome_store_local_save(proj, intent, {'record': _record(
        do='cct acme_.acme_widget "<query>"').to_dict(), 'intent': intent})
    assert mem.tool_find_memory_entries() == []
    tool_find('search the layer by intent', limit=5)
    read = mem.tool_find_memory_read('search the layer by intent')
    assert read['memory'] == 'none'                          # the draft belongs to another intent, unproven
    assert mem.tool_find_memory_read('find a tool by intent in words')['memory'] == 'draft'


def test_stale_record_is_not_indexed(proj, monkeypatch):
    """A record whose Do tool is gone stays out of the corpus: the search must not remember a gone tool."""
    from clacoto.tool_.tool_find import tool_find
    _m4_env(proj, monkeypatch)
    store.outcome_store_trusted_save(proj, outcome_intent_id('find a tool by intent in words'),
                                     _record(do='cct tool_.no_such_module_xyz "<query>"'))
    assert mem.tool_find_memory_entries() == []
    tool_find('search the layer by intent', limit=5)
    assert not any(row.get('kind') == 'memory' for row in mem.tool_find_memory_rank())
    read = mem.tool_find_memory_read('search the layer by intent')
    assert read['memory'] != 'similar'


def test_learning_invalidates_the_result_cache(proj, monkeypatch):
    """A new trusted record changes the inventory fingerprint: the cached ranking must not be served."""
    from clacoto.tool_.tool_find import tool_find
    _m4_env(proj, monkeypatch)
    query = 'rotate the api signing key'
    tool_find(query, limit=5)
    assert mem.tool_find_memory_cache_status() == 'miss'
    assert not any(row.get('kind') == 'memory' for row in mem.tool_find_memory_rank())
    store.outcome_store_trusted_save(proj, outcome_intent_id('rotate api keys periodically'), _record(
        do='cct acme_.acme_widget "<query>"', outcome='Turn the api signing key',
        queries=['rotate api keys periodically']))
    tool_find(query, limit=5)                                # the fingerprint moved: not the old slot
    assert mem.tool_find_memory_cache_status() == 'miss'
    assert mem.tool_find_memory_read(query)['memory'] == 'similar'


def test_exact_record_wins_and_its_row_stays_hidden(proj, monkeypatch):
    """The exact intent answers: the trusted block speaks, and the record does not row again below."""
    from clacoto.tool_.tool_find import tool_find
    _m4_env(proj, monkeypatch)
    query = 'find a tool by intent in words'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query),
                                     _record(do='cct acme_.acme_widget "<query>"'))
    found = tool_find(query, limit=5)
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'trusted' and read.get('similar') is None
    lines = mem.tool_find_memory_lines(read)
    assert lines[0] == 'from memory: acme_.acme_widget ✓'
    shown = mem.tool_find_memory_rows(read, found, 'confident')
    assert all(row.get('kind') != 'memory' for row in shown)   # own row hidden: the block is its voice


def test_cached_ranking_still_yields_similar(proj, monkeypatch):
    """A served-from-cache ranking carries the learned rows too: the read works on the second find."""
    from clacoto.tool_.tool_find import tool_find
    _m4_env(proj, monkeypatch)
    stored = 'fuzzle the quokka wamble sledger'
    store.outcome_store_trusted_save(proj, outcome_intent_id(stored), _record(
        do='cct acme_.acme_widget "<query>"', outcome='The learned sledger audit flow', queries=[stored]))
    query = 'fuzzle the quokka wamble'
    tool_find(query, limit=5)
    assert mem.tool_find_memory_cache_status() == 'miss'
    tool_find(query, limit=5)
    assert mem.tool_find_memory_cache_status() == 'hit'
    read = mem.tool_find_memory_read(query)
    assert read['memory'] == 'similar' and read['similar']['matched'] == stored


def test_similar_outranks_draft_in_the_record(proj):
    """The journal record shows the strongest read across steps: a real record beats an unproven draft."""
    assert journal._record_memory([{'memory': 'draft'}, {'memory': 'similar'}]) == 'similar'
    assert journal._record_memory([{'memory': 'trusted'}, {'memory': 'similar'}]) == 'trusted'
    assert journal._record_memory([{'memory': 'none'}, {'memory': 'draft'}]) == 'draft'


# ── M6: the read counters the learned-outcome card shows ──


def test_exact_read_counts_the_record_and_the_pattern_stays_clean(proj, monkeypatch):
    """A search that hit the record by its own intent: reads grow in `local/`, the committed pattern does not."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)      # a real search, not a probe
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record())
    store.outcome_store_local_save(proj, intent, {'mine': True})   # an unrelated local key must survive
    mem.tool_find_memory_read(query)
    mem.tool_find_memory_read(query)
    state = store.outcome_store_local_load(proj, intent)
    assert state['mine'] is True                                    # the mark merged, never replaced
    assert state['reads'] == 2 and state['reads_exact'] == 2
    assert state.get('reads_similar', 0) == 0
    assert isinstance(state['last_read'], (int, float)) and state['last_read'] > 0
    text = (proj / '.clacoto' / 'memory' / f'{intent}.json').read_text(encoding='utf-8')
    assert 'reads' not in text and 'last_read' not in text          # a pattern ships no counters


def test_similar_read_counts_the_record_it_reached(proj, monkeypatch):
    """A different wording that reached the record through the corpus: the record gains a similar read."""
    from clacoto.tool_.tool_find import tool_find
    _m4_env(proj, monkeypatch)
    stored = 'fuzzle the quokka wamble sledger'
    intent = outcome_intent_id(stored)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct acme_.acme_widget "<query>"', outcome='The learned sledger audit flow', queries=[stored]))
    tool_find('fuzzle the quokka wamble', limit=5)
    read = mem.tool_find_memory_read('fuzzle the quokka wamble')
    assert read['memory'] == 'similar'
    state = store.outcome_store_local_load(proj, intent)
    assert state['reads'] == 1 and state['reads_similar'] == 1 and state.get('reads_exact', 0) == 0


def test_draft_line_counts_a_draft_read(proj, monkeypatch):
    """The grey unconfirmed line is a read too — counted as `draft`, so the page can say it was demoted."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    mem.tool_find_memory_rank([])                             # nothing ranked in this context: no L2
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_local_save(proj, intent, {'record': _record().to_dict(), 'intent': intent})
    assert mem.tool_find_memory_read(query)['memory'] == 'draft'
    state = store.outcome_store_local_load(proj, intent)
    assert state['reads'] == 1 and state['reads_draft'] == 1


def test_probe_search_counts_nothing(proj, monkeypatch):
    """A `--probe` search (the marker the cache and the journal already obey): the record is not counted."""
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    query = 'find a tool by intent in words'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record())
    assert mem.tool_find_memory_read(query)['memory'] == 'trusted'
    state = store.outcome_store_local_load(proj, intent) or {}
    assert 'reads' not in state and 'last_read' not in state


# ── card 2: L2 by meaning (the shared embedding matcher) ──


def test_meaning_paraphrase_answers_a_repeat_search(proj, monkeypatch, fake_encoder):
    """The same need in other words reaches the trusted record by embedding — the block prints first."""
    mem.tool_find_memory_rank([])                     # silence the lexical corpus: meaning alone
    _meaning_env(monkeypatch, fake_encoder, similarity='0.6')
    stored = 'export the sales chart to png weekly'
    store.outcome_store_trusted_save(proj, outcome_intent_id(stored),
                                     _record(outcome='Export the weekly sales chart',
                                             queries=[stored]))
    read = mem.tool_find_memory_read('export sales chart into png weekly report')
    assert read['memory'] == 'similar'
    similar = read['similar']
    assert similar['confident'] and similar['score'] >= 0.6 and not similar['pool']
    assert similar['matched'] == stored
    lines = mem.tool_find_memory_lines(read)
    assert lines[0] == 'from memory: tool_.tool_find ✓'
    assert "matched wording: 'export the sales chart to png weekly'" in lines
    assert 'Outcome: Export the weekly sales chart' in '\n'.join(lines)


def test_meaning_unrelated_stays_silent(proj, monkeypatch, fake_encoder):
    """A different need in words that do not reach the floor: no memory speaks, the ranking stands."""
    mem.tool_find_memory_rank([])
    _meaning_env(monkeypatch, fake_encoder, similarity='0.6')
    stored = 'export the sales chart to png weekly'
    store.outcome_store_trusted_save(proj, outcome_intent_id(stored),
                                     _record(outcome='Export the weekly sales chart',
                                             queries=[stored]))
    read = mem.tool_find_memory_read('rotate the api signing key quarterly')
    assert read['memory'] == 'none' and not read['similar']
    assert mem.tool_find_memory_lines(read) == []


def test_meaning_threshold_edge_and_off_switch(proj, monkeypatch, fake_encoder):
    """The floor is the setting: the exact score answers (>=), a hair above misses, ≤ 0 disables."""
    from clacoto.tool_.outcome import outcome_match as match
    mem.tool_find_memory_rank([])
    _meaning_env(monkeypatch, fake_encoder, similarity='0.1')
    stored = 'export the sales chart to png weekly'
    query = 'export sales chart into png weekly report'
    store.outcome_store_trusted_save(proj, outcome_intent_id(stored),
                                     _record(outcome='Export the weekly sales chart',
                                             queries=[stored]))
    raw = match.outcome_match_best(query, {'x': [stored]}, threshold=0.1,
                                   encoder=fake_encoder)['score']
    assert raw > 0.1
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', str(raw))           # the edge itself is a hit
    assert mem.tool_find_memory_read(query)['memory'] == 'similar'
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', str(raw + 1e-4))    # above it — silence
    assert mem.tool_find_memory_read(query)['memory'] == 'none'
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', '0')                # off: meaning matching dies
    assert mem.tool_find_memory_read(query)['memory'] == 'none'


def test_meaning_hand_solved_answers_with_honest_label(proj, monkeypatch, fake_encoder):
    """A trusted own-code outcome answers a repeated need as hand-solved and stays create material."""
    mem.tool_find_memory_rank([])
    _meaning_env(monkeypatch, fake_encoder, similarity='0.4')
    stored = 'export the sales chart to png weekly'
    hand = OutcomeRecord(outcome='Wrote an export script', kind='own-code',
                         do=['wrote scripts/export_chart.py'], queries=[stored])
    store.outcome_store_trusted_save(proj, outcome_intent_id(stored), hand)
    read = mem.tool_find_memory_read('export sales diagram as png every week')
    assert read['memory'] == 'similar' and read['similar']['confident']
    lines = mem.tool_find_memory_lines(read)
    assert lines[0] == 'solved by hand before: wrote scripts/export_chart.py'
    assert 'Outcome: Wrote an export script' in '\n'.join(lines)


def test_meaning_cross_project_rules(proj, tmp_path, monkeypatch, fake_encoder):
    """A universal outcome learned in one project answers here (shared); a project-tool one never does."""
    mem.tool_find_memory_rank([])
    _meaning_env(monkeypatch, fake_encoder, similarity='0.6',
                 pool_dir=tmp_path / 'pool')
    learner = tmp_path / 'proj-a'
    (learner / '.clacoto' / 'memory').mkdir(parents=True)
    universal = 'mirror the live browser tab into a png'
    project_tool = 'audit the widget registry snapshot'
    store.outcome_store_trusted_save(learner, outcome_intent_id(universal), _record(
        outcome='Mirror the live tab', queries=[universal]))                    # a layer tool
    store.outcome_store_trusted_save(learner, outcome_intent_id(project_tool), _record(
        outcome='Audit the widget registry', do='cct acme_.acme_widget "<id>"',
        queries=[project_tool]))                                                # a project tool
    read = mem.tool_find_memory_read('save the live browser tab as png now')
    assert read['memory'] == 'similar' and read['similar']['pool'] is True
    assert read['similar']['matched'] == universal
    lines = mem.tool_find_memory_lines(read)
    assert lines[0] == 'from memory: tool_.tool_find ✓'
    assert lines[1].startswith("shared wording: '")
    miss = mem.tool_find_memory_read('audit the widget registry snapshot list')  # would hit, but the
    # project-tool record was never mirrored: the cross-project door stays closed for it
    assert miss['memory'] == 'none' and not miss['similar']


def test_meaning_short_query_fallback_answers_below_floor(proj, monkeypatch, fake_encoder):
    """A one-word repeat ("precheck") reaches a longer stored wording through the separate fallback."""
    mem.tool_find_memory_rank([])
    _meaning_env(monkeypatch, fake_encoder, similarity='0.99')
    stored = 'precheck stops before merge'
    store.outcome_store_trusted_save(proj, outcome_intent_id(stored),
                                     _record(outcome='Precheck stops before merge',
                                             queries=[stored]))
    read = mem.tool_find_memory_read('precheck')
    assert read['memory'] == 'similar'
    assert read['similar']['confident'] and read['similar']['fallback'] is True
    lines = mem.tool_find_memory_lines(read)
    assert lines[0] == 'from memory: tool_.tool_find ✓'
    assert any(line.startswith("short-query match: '") for line in lines)


def test_corpus_answers_from_scanned_records_without_recataloguing(proj, monkeypatch):
    """The corpus keeps the bases' scanned `records`: no `tool_catalog` call per query.

    Before the fix the corpus stripped the bases to plain paths, so
    `_outcome_catalog_modules` re-scanned the whole catalog on every search.
    """
    import clacoto.tool_.tool_catalog as catalog
    query = 'draw a widget by name'
    store.outcome_store_trusted_save(
        proj, outcome_intent_id(query),
        _record(do='cct acme_.acme_widget "draw a widget"', queries=[query]))
    bases = _bases(proj)
    calls = []
    monkeypatch.setattr(catalog, 'tool_catalog',
                        lambda *args, **kwargs: calls.append(args) or tool_catalog(*args, **kwargs))
    first = mem.tool_find_memory_corpus(query, bases)
    second = mem.tool_find_memory_corpus(query, bases)
    assert first == second
    assert first[0], 'the trusted record must reach the corpus'
    assert calls == []


def _record(do='cct tool_.tool_find "<query>"', outcome='Search the layer by intent', queries=None):
    return OutcomeRecord(outcome=outcome, kind='tool', do=[do], look=['docs/tool/tool_find.md'],
                         avoid=['guessing a module name'], guard=['read the docstring first'],
                         queries=queries or ['find a tool by intent in words'])


def _meaning_env(monkeypatch, fake_encoder, similarity='0.6', pool_dir=None):
    """The meaning-match stage: the fake encoder pinned (no service, no model, no disk), the
    `memory.similarity` floor set, and — when asked — the universal pool at a temp directory."""
    from clacoto.tool_.outcome import outcome_match as match
    monkeypatch.setattr(match, '_ENCODER', fake_encoder)
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', similarity)
    if pool_dir is not None:
        monkeypatch.setattr(match, 'outcome_match_pool_root_allowed', lambda root: True)
        monkeypatch.setenv(match.OUTCOME_MATCH_POOL_ENV, str(pool_dir))


def _bases(base: Path, write: bool = True):
    """A one-tool inventory base: a temp src with a single documented function.

    `write=False` only re-walks the tree — for tests that edited the tool file and must not undo it.
    """
    src = base / 'src'
    (src / 'acme_').mkdir(parents=True, exist_ok=True)
    if write:
        (src / 'acme_' / 'acme_widget.py').write_text(
            'def acme_widget(name):\n    """Render a widget by name.\n\n'
            '    Search: render a widget; draw a widget by name."""\n', encoding='utf-8')
    return [{'base': src, 'tag': 'project', 'records': tool_catalog(src)}]


# ── M4: wording variants reach the learned record through the ranking corpus ──


def _m4_env(proj, monkeypatch):
    """The M4 stage: the search sees only the temp one-tool root — fast, deterministic, no layer."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setenv('TOOL_FIND_ROOTS', str(proj / 'src'))
    _bases(proj)


def _legacy_inventory_fingerprint(bases) -> str:
    """The pre-fix digest (0.1.44): fields + a sha1 of the whole docstring + per-file (mtime_ns,
    size) stamps + the topics index stamp. Kept only so the churn replay has its baseline."""
    digest = hashlib.sha256()
    for one in bases:
        base = Path(one['base'])
        digest.update(str(base).encode('utf-8'))
        digest.update(b'\x1f')
        records = sorted(one['records'], key=lambda r: (r.get('where') or '', r.get('name') or ''))
        seen = set()
        for record in records:
            for field in ('where', 'name', 'summary', 'search'):
                digest.update(str(record.get(field) or '').encode('utf-8'))
                digest.update(b'\x1f')
            digest.update(hashlib.sha1(str(record.get('text') or '').encode('utf-8')).digest())
            digest.update(b'\x1e')
            where = record.get('where') or ''
            if where.endswith('.py') and where not in seen:
                seen.add(where)
                try:
                    stat = (base / where).stat()
                    digest.update(f'{stat.st_mtime_ns}:{stat.st_size}'.encode('utf-8'))
                except OSError:
                    digest.update(b'gone')
                digest.update(b'\x1e')
        try:
            stat = (base / 'docs' / 'readme.md').stat()
            digest.update(f'{stat.st_mtime_ns}:{stat.st_size}'.encode('utf-8'))
        except OSError:
            digest.update(b'gone')
        digest.update(b'\x1e')
    return digest.hexdigest()[:32]


def _fp_bases(layer, project):
    return [{'base': project, 'tag': 'project', 'records': tool_catalog(project)},
            {'base': layer, 'tag': 'layer', 'records': tool_catalog(layer)}]
