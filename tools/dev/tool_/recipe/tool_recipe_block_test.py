"""Тесты блока рецептов: точные заголовки, мёртвый шаг, заметка, выключатель, тишина при сбое.

Проверяются: заголовок `'рецепты (реранкер):'` и `'рецепты (без реранкера):'` — ровно
те строки, что обещает спека; значок `℞` у рецепта; пометка `'⚠ шаг устарел'` у мёртвого
шага; строка заметки; `TOOL_RECIPE=0` — пустая строка; счётчик — по одной записи
`recipe`/`tool_find` на показанный рецепт (сбой журнала блок не ломает); сбой внутри
поиска — пустая строка и одно предупреждение в stderr, а не падение вызывающего кода.
"""
import json

import pytest

import tool_.tool_find as find_module
import tool_.recipe.tool_recipe_block as block
import tool_.recipe.tool_recipe_search as search


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Корень с рецептом из двух шагов в `.recipe/`; каталог и кеш смысла — временные."""
    _write(tmp_path / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    _write(tmp_path / '.recipe' / 'web_.jsonl', json.dumps({
        'id': 'скриншот-в-телеграм', 'task': 'сделать скриншот и отправить в телеграм',
        'phrases': ['снять снимок и переслать'],
        'steps': [{'text': 'снять скриншот', 'fn': 'web_/web_shot.py:web_shot_capture'},
                  {'text': 'отправить боту', 'fn': 'telegram_/пропал.py:telegram_ask_send'}],
        'why': 'hidden_step', 'why_text': 'отправка в телеграм скрыта от поиска',
        'note': 'бот получает текст', 'added': '2026-12-07'}, ensure_ascii=False) + '\n')
    monkeypatch.setenv('TOOL_RECIPE_DIR', str(tmp_path / '.recipe'))
    monkeypatch.setattr(find_module, 'TOOL_CATALOG_ROOT', tmp_path)
    monkeypatch.setattr(search, 'TOOL_RECIPE_SEMANTIC_CACHE', tmp_path / 'recipes.npz')
    return tmp_path


def _encoder(texts):
    """Одномерный энкодер: все векторы одинаковы — порядок решает лексика."""
    return [[1.0, 0.0] for _ in texts]


def test_block_headers_exact(monkeypatch, tree):
    """Заголовки блоков — точные строки спека: реранкер и откат на RRF."""
    rerank_block = block.tool_recipe_block('скриншот', roots=[tree], encoder=_encoder,
                                           rerank=lambda q, texts: [(0, 0.9)], use_rerank=True)
    assert rerank_block.startswith(block.TOOL_RECIPE_HEADER_RERANK)
    assert block.TOOL_RECIPE_HEADER_RERANK == 'рецепты (реранкер):'

    rrf_block = block.tool_recipe_block('скриншот', roots=[tree], encoder=_encoder,
                                        use_rerank=False)
    assert rrf_block.startswith(block.TOOL_RECIPE_HEADER_RRF)
    assert block.TOOL_RECIPE_HEADER_RRF == 'рецепты (без реранкера):'


def test_block_lines_steps_dead_mark_and_note(tree):
    """Строки блока: рецепт с оценкой, шаги `N. текст → fn`, мёртвый шаг помечен, заметка есть."""
    text = block.tool_recipe_block('скриншот', roots=[tree], encoder=_encoder, use_rerank=False)
    lines = text.split('\n')
    assert any('℞ скриншот-в-телеграм' in line for line in lines)       # рецепт назван значком ℞
    assert any(line.strip().startswith('1. снять скриншот → web_/web_shot.py:web_shot_capture')
               for line in lines)                                       # шаг один
    assert any(block.TOOL_RECIPE_DEAD_MARK in line for line in lines)   # мёртвый шаг помечен
    assert any('бот получает текст' in line for line in lines)          # заметка на месте
    assert text.endswith('\n')                                          # после рецепта — пустая строка-разделитель


def test_kill_switch_silence(monkeypatch, tree):
    """`TOOL_RECIPE=0` — блок пустая строка: ни заголовка, ни рецепта, ни stderr."""
    monkeypatch.setenv(search.TOOL_RECIPE_ENV, '0')
    assert block.tool_recipe_block('скриншот', roots=[tree], encoder=_encoder) == ''


def test_no_recipes_empty(monkeypatch, tree):
    """Папки рецептов нет — блок пустая строка, вызывающий код не страдает."""
    import shutil
    shutil.rmtree(tree / '.recipe')
    assert block.tool_recipe_block('что угодно', roots=[tree], encoder=_encoder) == ''


def test_usage_counter_logs_each_shown_recipe(monkeypatch, tree):
    """Каждому показанному рецепту — одна запись счётчика `recipe`/`tool_find`; сбой журнала блок не ломает."""
    import tool_.tool_usage as usage
    calls = []

    def record(kind, project, **fields):
        calls.append((kind, project, fields))
    monkeypatch.setattr(usage, 'tool_usage_log', record)

    text = block.tool_recipe_block('скриншот', roots=[tree], encoder=_encoder)
    assert text  # рецепт показан — счётчик сработал
    assert calls == [('recipe', 'tool_find',
                      {'recipe': 'скриншот-в-телеграм',
                       'root': str(tree / '.recipe')})]  # ровно один вызов на рецепт; корень — папка рецептов (обход)

    def boom(*args, **kwargs):
        raise RuntimeError('журнал не пишется')
    monkeypatch.setattr(usage, 'tool_usage_log', boom)
    assert block.tool_recipe_block('скриншот', roots=[tree], encoder=_encoder) == text  # сбой проглочен


def test_usage_records_land_in_file(monkeypatch, tree, tmp_path):
    """Записи счётчика ложатся в `TOOL_USAGE_FILE`: строка `recipe`/`tool_find` на показанный рецепт."""
    import tool_.tool_usage as usage
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'usage.jsonl'))
    block.tool_recipe_block('скриншот', roots=[tree], encoder=_encoder)

    lines = [json.loads(line) for line in
             (tmp_path / 'usage.jsonl').read_text(encoding='utf-8').splitlines()]
    recipes = [line for line in lines if line.get('kind') == 'recipe']
    assert len(recipes) == 1  # рецепт один — запись одна
    assert recipes[0]['project'] == 'tool_find' and recipes[0]['recipe'] == 'скриншот-в-телеграм'
    assert recipes[0]['root'] == str(tree / '.recipe')


def test_failure_swallowed_with_one_warning(monkeypatch, tree, capsys):
    """Сбой внутри поиска — блок пуст, в stderr ровно одно предупреждение, исключения нет."""
    monkeypatch.setattr(block, '_BLOCK_WARNED', False)  # флаг «уже пожаловались» — сброс

    def boom(*args, **kwargs):
        raise RuntimeError('поиск рецептов упал')
    monkeypatch.setattr(block, 'tool_recipe_hits', boom)

    assert block.tool_recipe_block('скриншот', roots=[tree]) == ''
    captured = capsys.readouterr()
    assert captured.err.count('\n') == 1 and captured.err.strip()  # одна строка, не молчание
    assert 'рецепт' in captured.err.lower() or 'recipe' in captured.err.lower()


# ── детали реализации ──

def _write(path, text: str) -> None:
    """Записать файл, создав родителей."""
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')