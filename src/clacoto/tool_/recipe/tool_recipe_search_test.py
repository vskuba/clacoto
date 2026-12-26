"""Recipe search tests: lexical, semantic, RRF fusion, the switch.

The store is the project's `.recipe/` folder (via the `TOOL_RECIPE_DIR` bypass): recipes are
not read from foreign catalogs. The encoder is fake (vectors by keywords) — the tests check the
RRF merge (`via == 'rrf'`), the `TOOL_RECIPE=0` switch and the empty-folder fast path — no
bge-m3, no network and no reranker.
"""
import json
import shutil

import pytest

import clacoto.tool_.tool_find_roots as roots_module   # the roots law lives in its own leaf
import clacoto.tool_.recipe.tool_recipe_search as search


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A root with a live chain; recipes — in the `.recipe/` folder; the meanings cache — temporary."""
    _write(tmp_path / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    _write(tmp_path / 'telegram_/telegram_ask.py', 'def telegram_ask_send(client, text): pass\n')
    _write(tmp_path / '.recipe' / 'web_.jsonl', json.dumps({
        'id': 'screenshot-to-telegram', 'task': 'take a page screenshot and send to telegram',
        'phrases': ['capture a screen snapshot and forward to the bot'],
        'steps': [{'text': 'take a screenshot', 'fn': 'web_/web_shot.py:web_shot_capture'},
                  {'text': 'send to the bot', 'fn': 'telegram_/telegram_ask.py:telegram_ask_send'}],
        'why': 'hidden_step', 'why_text': 'sending to telegram is hidden from search'},
        ensure_ascii=False) + '\n')
    _write(tmp_path / '.recipe' / 'mysql_.jsonl', json.dumps({
        'id': 'query-to-mysql', 'task': 'query mysql and dump to a file', 'phrases': [],
        'steps': [{'text': 'run sql', 'fn': 'web_/web_shot.py:web_shot_capture'}],
        'why': 'split', 'why_text': 'query and dump are two steps'},
        ensure_ascii=False) + '\n')
    monkeypatch.setenv('TOOL_RECIPE_DIR', str(tmp_path / '.recipe'))
    monkeypatch.setattr(roots_module, 'TOOL_CATALOG_ROOT', tmp_path)  # the shared layer — the fixture
    monkeypatch.setattr(search, 'TOOL_RECIPE_SEMANTIC_CACHE', tmp_path / 'recipes.npz')
    return tmp_path


def test_kill_switch(monkeypatch, tree):
    """`TOOL_RECIPE=0` — the search is off: no hits, the block is an empty line."""
    monkeypatch.setenv(search.TOOL_RECIPE_ENV, '0')
    assert search.tool_recipe_enabled() is False
    assert search.tool_recipe_search_hits('screenshot', roots=[tree], encoder=_fake_encoder) == []


def test_has_data_answers_from_the_legacy_folder_and_the_trusted_store(tmp_path, monkeypatch):
    """The empty-case check: a legacy `.recipe/*.jsonl` or a trusted record — either one is data."""
    empty = tmp_path / 'empty-recipe'
    empty.mkdir()
    monkeypatch.setenv('TOOL_RECIPE_DIR', str(empty))          # no legacy recipes
    monkeypatch.chdir(tmp_path)                                # no .clacoto/ store here either
    assert search._tool_recipe_has_data() is False
    (tmp_path / '.clacoto' / 'memory').mkdir(parents=True)     # a store with no record yet
    assert search._tool_recipe_has_data() is False
    (tmp_path / '.clacoto' / 'memory' / 'a1b2c3d4e5f60718.json').write_text(
        '{"outcome": "Resend a callback"}', encoding='utf-8')  # the same file the trusted load reads
    assert search._tool_recipe_has_data() is True
    (tmp_path / '.clacoto' / 'memory' / 'a1b2c3d4e5f60718.json').unlink()
    (empty / 'legacy.jsonl').write_text('{"id": "x"}\n', encoding='utf-8')
    assert search._tool_recipe_has_data() is True              # the legacy half answers on its own


def test_hits_rrf_fusion(tree):
    """The two lists fuse by RRF: `via == 'rrf'`, a positive score, the lists are attached."""
    hits = search.tool_recipe_search_hits('page screenshot', roots=[tree], encoder=_fake_encoder)
    assert hits and hits[0]['via'] == 'rrf' and hits[0]['score'] > 0
    assert hits[0]['id'] == 'screenshot-to-telegram'
    assert set(hits[0]['lists']) == {'lexical', 'semantic'}  # both lists gave the recipe


def test_hits_semantic_encoder_orders(tree):
    """The fake encoder Ordering: the recipe for the "screenshot and telegram" query ranks higher."""
    hits = search.tool_recipe_search_hits('screen snapshot telegram', roots=[tree], encoder=_fake_encoder)
    assert hits[0]['id'] == 'screenshot-to-telegram'  # the meaning matched, not only the lexicon


def test_hits_no_recipes(tree):
    """No recipes folder at all — no hits, no exception: the ordinary state of a project."""
    shutil.rmtree(tree / '.recipe')
    assert search.tool_recipe_search_hits('anything', roots=[tree], encoder=_fake_encoder) == []


def test_empty_folder_loads_no_model(tree):
    """The recipes folder exists but is empty — the search returns [] right away: the encoder was never called."""
    shutil.rmtree(tree / '.recipe')
    (tree / '.recipe').mkdir()  # an empty folder — recipes are not saved yet

    calls = []

    def counting_encoder(texts):
        calls.append(len(texts))
        return [[1.0, 0.0] for _ in texts]

    assert search.tool_recipe_search_hits('anything', roots=[tree], encoder=counting_encoder) == []
    assert not calls  # the fast path: the semantic branch and the model were never reached


def test_reads_only_the_project_folder(tree):
    """The old placement is not read: a file outside `.recipe/` does not appear in the hits."""
    _write(tree / 'tool_' / 'recipe' / 'data' / 'old_.jsonl', json.dumps({
        'id': 'from-old-root', 'task': 'page screenshot page screenshot', 'phrases': [],
        'steps': [{'text': 'step', 'fn': 'web_/web_shot.py:web_shot_capture'}],
        'why': 'order', 'why_text': 'order matters'}, ensure_ascii=False) + '\n')
    hits = search.tool_recipe_search_hits('page screenshot', roots=[tree], encoder=_fake_encoder)
    assert hits and 'from-old-root' not in [hit['id'] for hit in hits]


def _fake_encoder(texts):
    """Vectors by keywords: screenshot/telegram — one side, mysql — the other."""
    vectors = []
    for text in texts:
        low = text.lower()
        if 'screenshot' in low or 'telegram' in low or 'snapshot' in low:
            vectors.append([1.0, 0.1, 0.0])
        else:
            vectors.append([0.0, 1.0, 0.0])
    return vectors


# ── implementation details ──

def _write(path, text: str) -> None:
    """Write a file, creating the parents."""
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
