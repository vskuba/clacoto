"""Recipe block tests: exact headers, a dead step, a note, the switch, silence on failure.

Checked: the header `'recipes (reranker):'` and `'recipes (without a reranker):'` — exactly
the lines the spec promises; the `℞` sign by the recipe; the mark `'⚠ step is outdated'` by a
dead step; the note line; `TOOL_RECIPE=0` — an empty line; the counter — one `recipe`/`tool_find`
record per shown recipe (a journal failure does not break the block); a failed search leaves
an empty line and one warning in stderr — not a crash of the calling code.
"""
import json

import pytest

import clacoto.tool_.tool_find_roots as roots_module   # the roots law lives in its own leaf
import clacoto.tool_.recipe.tool_recipe_block as block
import clacoto.tool_.recipe.tool_recipe_search as search


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A root with a two-step recipe in `.recipe/`; the catalog and the meaning cache — temporary."""
    _write(tmp_path / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    _write(tmp_path / '.recipe' / 'web_.jsonl', json.dumps({
        'id': 'screenshot-to-telegram', 'task': 'take a screenshot and send to telegram',
        'phrases': ['capture a snapshot and forward'],
        'steps': [{'text': 'take a screenshot', 'fn': 'web_/web_shot.py:web_shot_capture'},
                  {'text': 'send to the bot', 'fn': 'telegram_/gone.py:telegram_ask_send'}],
        'why': 'hidden_step', 'why_text': 'sending to telegram is hidden from search',
        'note': 'the bot receives text', 'added': '2026-12-07'}, ensure_ascii=False) + '\n')
    monkeypatch.setenv('TOOL_RECIPE_DIR', str(tmp_path / '.recipe'))
    monkeypatch.setattr(roots_module, 'TOOL_CATALOG_ROOT', tmp_path)
    monkeypatch.setattr(search, 'TOOL_RECIPE_SEMANTIC_CACHE', tmp_path / 'recipes.npz')
    return tmp_path


def test_block_headers_exact(monkeypatch, tree):
    """The block headers — the exact lines of the spec: the reranker and the RRF fallback."""
    rerank_block = block.tool_recipe_block('screenshot', roots=[tree], encoder=_encoder,
                                           rerank=lambda q, texts: [(0, 0.9)], use_rerank=True)
    assert rerank_block.startswith(block.TOOL_RECIPE_HEADER_RERANK)
    assert block.TOOL_RECIPE_HEADER_RERANK == 'recipes (reranker):'

    rrf_block = block.tool_recipe_block('screenshot', roots=[tree], encoder=_encoder,
                                        use_rerank=False)
    assert rrf_block.startswith(block.TOOL_RECIPE_HEADER_RRF)
    assert block.TOOL_RECIPE_HEADER_RRF == 'recipes (without a reranker):'


def test_block_lines_steps_dead_mark_and_note(tree):
    """The block lines: a recipe with a score, steps `N. text → fn`, a dead step is marked, a note is present."""
    text = block.tool_recipe_block('screenshot', roots=[tree], encoder=_encoder, use_rerank=False)
    lines = text.split('\n')
    assert any('℞ screenshot-to-telegram' in line for line in lines)       # the recipe is named with the ℞ sign
    assert any(line.strip().startswith('1. take a screenshot → web_/web_shot.py:web_shot_capture')
               for line in lines)                                       # step one
    assert any(block.TOOL_RECIPE_DEAD_MARK in line for line in lines)   # the dead step is marked
    assert any('the bot receives text' in line for line in lines)          # the note is in place
    assert text.endswith('\n')                                          # after the recipe — an empty separator line


def test_kill_switch_silence(monkeypatch, tree):
    """`TOOL_RECIPE=0` — the block is an empty line: no header, no recipe, no stderr."""
    monkeypatch.setenv(search.TOOL_RECIPE_ENV, '0')
    assert block.tool_recipe_block('screenshot', roots=[tree], encoder=_encoder) == ''


def test_no_recipes_empty(monkeypatch, tree):
    """No recipes folder — the block is an empty line, the calling code is unharmed."""
    import shutil
    shutil.rmtree(tree / '.recipe')
    assert block.tool_recipe_block('anything', roots=[tree], encoder=_encoder) == ''


def test_usage_counter_logs_each_shown_recipe(monkeypatch, tree):
    """To each shown recipe — one `recipe`/`tool_find` counter record; a journal failure does not break the block."""
    import clacoto.tool_.tool_usage as usage
    calls = []

    def record(kind, project, **fields):
        calls.append((kind, project, fields))
    monkeypatch.setattr(usage, 'tool_usage_log', record)

    text = block.tool_recipe_block('screenshot', roots=[tree], encoder=_encoder)
    assert text  # the recipe is shown — the counter fired
    assert calls == [('recipe', 'tool_find',
                      {'recipe': 'screenshot-to-telegram',
                       'root': str(tree / '.recipe')})]  # exactly one call per recipe; the root — the recipes folder (bypass)

    def boom(*args, **kwargs):
        raise RuntimeError('the journal is not written')
    monkeypatch.setattr(usage, 'tool_usage_log', boom)
    assert block.tool_recipe_block('screenshot', roots=[tree], encoder=_encoder) == text  # the failure is swallowed


def test_usage_records_land_in_file(monkeypatch, tree, tmp_path):
    """The counter records land in `TOOL_USAGE_FILE`: a `recipe`/`tool_find` line per shown recipe."""
    import clacoto.tool_.tool_usage as usage
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'usage.jsonl'))
    block.tool_recipe_block('screenshot', roots=[tree], encoder=_encoder)

    lines = [json.loads(line) for line in
             (tmp_path / 'usage.jsonl').read_text(encoding='utf-8').splitlines()]
    recipes = [line for line in lines if line.get('kind') == 'recipe']
    assert len(recipes) == 1  # one recipe — one record
    assert recipes[0]['project'] == 'tool_find' and recipes[0]['recipe'] == 'screenshot-to-telegram'
    assert recipes[0]['root'] == str(tree / '.recipe')


def test_failure_swallowed_with_one_warning(monkeypatch, tree, capsys):
    """A failure inside the search — the block is empty, stderr has exactly one warning, no exception."""
    monkeypatch.setattr(block, '_BLOCK_WARNED', False)  # the "already complained" flag — reset

    def boom(*args, **kwargs):
        raise RuntimeError('recipe search crashed')
    monkeypatch.setattr(block, 'tool_recipe_search_hits', boom)

    assert block.tool_recipe_block('screenshot', roots=[tree]) == ''
    captured = capsys.readouterr()
    assert captured.err.count('\n') == 1 and captured.err.strip()  # one line, not silence
    assert 'recipe' in captured.err.lower() or 'recipe' in captured.err.lower()


def _encoder(texts):
    """A one-dimensional encoder: all vectors are identical — the ordering is decided by the lexicon."""
    return [[1.0, 0.0] for _ in texts]


# ── implementation details ──

def _write(path, text: str) -> None:
    """Write a file, creating the parents."""
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')