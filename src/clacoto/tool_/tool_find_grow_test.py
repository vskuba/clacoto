"""Test of the growth module: weak queries, orphans, row proposals — all without a live model."""
import json
from pathlib import Path

import pytest

import clacoto.tool_.tool_find as tool_find_mod
from clacoto.tool_.tool_find_grow import (tool_find_grow, tool_find_grow_orphans,
                                  tool_find_grow_propose, tool_find_grow_text,
                                  tool_find_grow_vocab, tool_find_grow_weak)

REPO = Path(__file__).resolve().parents[3]
# The live catalog is English now: the weak query and the model's picks walk in English
# (the Russian morphology is still covered by the hermetic fixtures below).
QUERY = 'rewrite bureaucratic language more plainly'


def test_weak_unique_newest_first(tmp_path):
    """Weak find queries: the newest in front, case repeats removed."""
    journal = _journal(tmp_path, [
        {'t': 100, 'kind': 'find', 'query': 'Закрыть Браузер', 'hits': [], 'n': 1, 'weak': True},
        {'t': 300, 'kind': 'find', 'query': 'закрыть браузер', 'hits': [], 'n': 1, 'weak': True},
        {'t': 200, 'kind': 'find', 'query': 'сильный запрос', 'hits': [], 'n': 9},
        {'t': 250, 'kind': 'run', 'name': 'что-то', 'weak': True},
        {'t': 400, 'kind': 'find', 'query': '   ', 'weak': True},
    ])
    assert tool_find_grow_weak(path=str(journal)) == ['закрыть браузер']


def test_orphans_length_stops_and_stem_forms():
    """Orphans: no filler words, no familiar forms; particles and tails thrown away."""
    vocab = set()
    for word in ('вкладка', 'browser', 'закрыть'):
        vocab.add(word)
        vocab.add(tool_find_mod._stem(word))
    got = tool_find_grow_orphans('закрыть вкладку единорога как чтобы через это mcp', vocab)
    assert got == ['единорога']


def test_propose_drops_words_not_in_list():
    """What is not in the supplied word list does not enter the line."""
    proposal = tool_find_grow_propose(
        QUERY, call=lambda system, prompt: '{"bureaucratic": ["plain", "zzznotaword"]}',
        root=REPO)
    assert proposal is not None
    assert proposal['lines'] == ['bureaucratic; plain']


def test_propose_none_when_ranking_unchanged(tmp_path, monkeypatch):
    """A line that shifted neither coverage nor the first tool — no proposal."""
    from clacoto.tool_ import tool_find_roots as roots_mod
    monkeypatch.setattr('clacoto.clacoto.clacoto_versions.clacoto_tools_state',
                        lambda: {'source': 'missing', 'version': ''})
    monkeypatch.setattr(roots_mod, 'tool_collections', lambda: [])
    monkeypatch.setattr(roots_mod, 'tool_collections_by_name', lambda name: None)
    roots_mod.tool_find_roots_tools_layer.cache_clear()
    (tmp_path / 'ns_').mkdir()
    (tmp_path / 'ns_' / 'a.py').write_text(
        'def show():\n    """Показать расписание и список."""\n    return None\n',
        encoding='utf-8')
    (tmp_path / 'ns_' / 'b.py').write_text(
        'def files():\n    """Файлы и список."""\n    return None\n', encoding='utf-8')
    asked = []

    def call(system, prompt):
        asked.append(prompt)
        return '{"единорог": ["файлы"]}'

    try:
        assert tool_find_grow_propose('расписание список единорог', call=call,
                                      root=tmp_path) is None
        assert asked and 'единорог' in asked[0] and 'файлы' in asked[0]
    finally:
        roots_mod.tool_find_roots_tools_layer.cache_clear()


def test_synonyms_state_restored(tmp_path, monkeypatch):
    """After propose — with a call or with a failure — the file, constant and cache are in place."""
    sentinel = tmp_path / 'synonyms.txt'
    sentinel.write_text('зюкзюк; тестовыймаркер\n', encoding='utf-8')
    monkeypatch.setattr(tool_find_mod, 'TOOL_FIND_SYNONYMS_FILE', sentinel)

    def boom(system, prompt):
        raise ConnectionError('local model down')

    with pytest.raises(ConnectionError):
        tool_find_grow_propose(QUERY, call=boom, root=REPO)
    assert tool_find_mod.TOOL_FIND_SYNONYMS_FILE == sentinel

    before = sentinel.read_bytes()
    proposal = tool_find_grow_propose(QUERY, call=lambda system, prompt: '{"bureaucratic": ["plain"]}',
                                      root=REPO)
    assert proposal is not None
    assert tool_find_mod.TOOL_FIND_SYNONYMS_FILE == sentinel
    assert sentinel.read_bytes() == before
    assert any('зюкзюк' in group for group in tool_find_mod._synonym_groups())


def test_live_proposal_moves_text_humanize_first():
    """A live catalog: the picked line brings text_humanize to first on the weak query."""
    proposal = tool_find_grow_propose(
        QUERY, call=lambda system, prompt: '{"bureaucratic": ["plain", "human"]}',
        root=REPO)
    assert proposal is not None
    assert 'text_humanize' in proposal['after']['top']
    assert proposal['after']['coverage'] > proposal['before']['coverage']
    assert proposal['lines'] == ['bureaucratic; plain; human']


def test_text_lists_lines_and_hint():
    """Printing: coverage in percents, the new first, the good lines and the reminder about the file."""
    out = tool_find_grow_text([{'query': QUERY,
                                'before': {'coverage': 1 / 3, 'top': 'clacoto-tools/docs/tool/web_links.md'},
                                'after': {'coverage': 0.71, 'top': 'text_humanize'},
                                'lines': ['bureaucratic; human; plain']}])
    assert '33% → 71%' in out
    assert 'first: text_humanize (was clacoto-tools/docs/tool/web_links.md)' in out
    assert '  + bureaucratic; human; plain' in out
    assert 'tool_find_synonyms.txt' in out and 'not edited' in out


def test_grow_walks_journal(tmp_path, monkeypatch):
    """A run over the journal: every weak query reaches the model, silence — an empty list."""
    journal = _journal(tmp_path, [
        {'t': 100, 'kind': 'find', 'query': QUERY, 'hits': [], 'n': 3, 'best': 0.33, 'weak': True},
    ])
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    asked = []

    def call(system, prompt):
        asked.append(prompt)
        return '{}'

    assert tool_find_grow(call=call, root=REPO) == []
    assert asked and 'bureaucratic' in asked[0]


def test_apply_writes_the_cache_without_duplicates(tmp_path, monkeypatch):
    """`--apply` law: new lines only, the directory is created, the group is seen right away."""
    import clacoto.tool_.tool_find as tf
    from clacoto.tool_.tool_find_grow import tool_find_grow_apply

    cache = tmp_path / 'learned' / 'tool_find_synonyms.txt'
    monkeypatch.setattr(tf, 'TOOL_FIND_SYNONYMS_CACHE', cache)
    tf._synonym_groups.cache_clear()

    spot = tool_find_grow_apply(['новая; готовая', 'новая; готовая', 'empty; vacant'], cache=cache)
    assert spot == cache and cache.read_text(encoding='utf-8').splitlines() == \
        ['новая; готовая', 'empty; vacant']
    assert any('новая' in group and 'готовая' in group for group in tf._synonym_groups())

    tool_find_grow_apply(['новая; готовая', '# comment'], cache=cache)
    assert len(cache.read_text(encoding='utf-8').splitlines()) == 2      # dedup against the table


def test_cli_apply_writes_the_cache(tmp_path, monkeypatch, capsys):
    """CLI: without `--apply` nothing is written; with it the proposal lines land in the cache."""
    import clacoto.tool_.tool_find as tf
    import clacoto.tool_.tool_find_grow as grow

    cache = tmp_path / 'learned' / 'tool_find_synonyms.txt'
    monkeypatch.setattr(tf, 'TOOL_FIND_SYNONYMS_CACHE', cache)
    monkeypatch.setattr(grow, 'tool_find_grow_propose',
                        lambda query, **kw: {'query': query, 'lines': ['новая; готовая'],
                                            'before': {'coverage': 0.0, 'top': ''},
                                            'after': {'coverage': 0.4, 'top': 'go_tool'}})

    assert grow._main(['--query', 'новая']) == 0
    assert not cache.exists()
    capsys.readouterr()
    assert grow._main(['--query', 'новая', '--apply']) == 0
    assert cache.read_text(encoding='utf-8') == 'новая; готовая\n'
    assert str(cache) in capsys.readouterr().out


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch, tmp_path):
    """No external roots, no foreign journal, no learned cache and no working directory behind the window."""
    monkeypatch.delenv('TOOL_FIND_ROOTS', raising=False)
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    monkeypatch.setattr(tool_find_mod, 'TOOL_FIND_SYNONYMS_CACHE', tmp_path / 'no-cache.txt')
    monkeypatch.chdir(tmp_path)
    tool_find_mod._synonym_groups.cache_clear()


def _journal(tmp_path, events):
    journal = tmp_path / 'usage.jsonl'
    journal.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in events) + '\n',
                       encoding='utf-8')
    return journal
