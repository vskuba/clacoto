"""Тесты поиска рецептов: лексика, смысл, реранкер с откатом на RRF, выключатель.

Хранилище — папка `.recipe/` проекта (через обход `TOOL_RECIPE_DIR`): из чужих
каталогов рецепты не читаются. Кодировщик поддельный (векторы по ключевым словам) и
реранкер подменяется — тесты проверяют путь реранкера (`via == 'rerank'`), выключенный
реранкер и `None` от него (оба — откат на RRF, `via == 'rrf'`), порог оценок,
выключатель `TOOL_RECIPE=0` и быстрый путь пустой папки — без bge-m3, без сети и без
настоящего реранкера.
"""
import json
import shutil

import pytest

import tool_.tool_find as find_module
import tool_.recipe.tool_recipe_search as search


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Корень с живой цепочкой; рецепты — в папке `.recipe/`; кэш смыслов — временный."""
    _write(tmp_path / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    _write(tmp_path / 'telegram_/telegram_ask.py', 'def telegram_ask_send(client, text): pass\n')
    _write(tmp_path / '.recipe' / 'web_.jsonl', json.dumps({
        'id': 'скриншот-в-телеграм', 'task': 'сделать скриншот страницы и отправить в телеграм',
        'phrases': ['снять снимок экрана и переслать боту'],
        'steps': [{'text': 'снять скриншот', 'fn': 'web_/web_shot.py:web_shot_capture'},
                  {'text': 'отправить боту', 'fn': 'telegram_/telegram_ask.py:telegram_ask_send'}],
        'why': 'hidden_step', 'why_text': 'отправка в телеграм скрыта от поиска'},
        ensure_ascii=False) + '\n')
    _write(tmp_path / '.recipe' / 'mysql_.jsonl', json.dumps({
        'id': 'запрос-к-mysql', 'task': 'запрос к mysql и выгрузка в файл', 'phrases': [],
        'steps': [{'text': 'выполнить sql', 'fn': 'web_/web_shot.py:web_shot_capture'}],
        'why': 'split', 'why_text': 'запрос и выгрузка — два шага'},
        ensure_ascii=False) + '\n')
    monkeypatch.setenv('TOOL_RECIPE_DIR', str(tmp_path / '.recipe'))
    monkeypatch.setattr(find_module, 'TOOL_CATALOG_ROOT', tmp_path)  # общий слой — фикстура
    monkeypatch.setattr(search, 'TOOL_RECIPE_SEMANTIC_CACHE', tmp_path / 'recipes.npz')
    return tmp_path


def _fake_encoder(texts):
    """Векторы по ключевым словам: скриншот/телеграм — в одну сторону, mysql — в другую."""
    vectors = []
    for text in texts:
        low = text.lower()
        if 'скриншот' in low or 'телеграм' in low or 'снимок' in low:
            vectors.append([1.0, 0.1, 0.0])
        else:
            vectors.append([0.0, 1.0, 0.0])
    return vectors


def test_kill_switch(monkeypatch, tree):
    """`TOOL_RECIPE=0` — поиск выключен: находок нет, блок пустая строка."""
    monkeypatch.setenv(search.TOOL_RECIPE_ENV, '0')
    assert search.tool_recipe_enabled() is False
    assert search.tool_recipe_hits('скриншот', roots=[tree], encoder=_fake_encoder) == []


def test_hits_rerank_path(tree):
    """Реранкер вернул оценки — `via == 'rerank'`, сортировка по убыванию, порог 0.2 режет."""
    def rerank(query, texts):  # оценки по содержанию: порядок загрузки файлов не важен
        return [(i, 0.9 if 'скриншот' in text else 0.05) for i, text in enumerate(texts)]

    hits = search.tool_recipe_hits('скриншот страницы', roots=[tree], encoder=_fake_encoder,
                                   rerank=rerank, use_rerank=True)
    assert hits[0]['id'] == 'скриншот-в-телеграм' and hits[0]['via'] == 'rerank'
    assert hits[0]['score'] == 0.9
    assert [hit['id'] for hit in hits] == ['скриншот-в-телеграм']  # 0.05 < порога — отсечён


def test_hits_rerank_disabled_falls_to_rrf(tree):
    """`use_rerank=False` — fusion RRF: `via == 'rrf'`, положительная оценка, списки приложены."""
    hits = search.tool_recipe_hits('скриншот страницы', roots=[tree], encoder=_fake_encoder,
                                   use_rerank=False)
    assert hits and hits[0]['via'] == 'rrf' and hits[0]['score'] > 0
    assert set(hits[0]['lists']) == {'лексика', 'смысл'}  # оба списка дали рецепт


def test_hits_rerank_none_falls_to_rrf(tree):
    """Реранкер вернул `None` (выключен или недоступен) — откат на RRF без падения."""
    hits = search.tool_recipe_hits('скриншот страницы', roots=[tree], encoder=_fake_encoder,
                                   rerank=lambda q, texts: None, use_rerank=True)
    assert hits and hits[0]['via'] == 'rrf'


def test_hits_semantic_encoder_orders(tree):
    """Поддельный кодировщик Ordering: рецепт под запрос «скриншот и телеграм» выше."""
    hits = search.tool_recipe_hits('снимок экрана телеграм', roots=[tree], encoder=_fake_encoder,
                                   use_rerank=False)
    assert hits[0]['id'] == 'скриншот-в-телеграм'  # смысл совпал, а не только лексика


def test_hits_no_recipes(tree):
    """Папки рецептов нет вовсе — находок нет, исключения нет: обычное состояние проекта."""
    shutil.rmtree(tree / '.recipe')
    assert search.tool_recipe_hits('что угодно', roots=[tree], encoder=_fake_encoder) == []


def test_empty_folder_loads_no_model(tree):
    """Папка рецептов есть, но пуста — поиск возвращает [] сразу: кодировщик не звался."""
    shutil.rmtree(tree / '.recipe')
    (tree / '.recipe').mkdir()  # пустая папка — рецепты ещё не сохранены

    calls = []

    def counting_encoder(texts):
        calls.append(len(texts))
        return [[1.0, 0.0] for _ in texts]

    assert search.tool_recipe_hits('что угодно', roots=[tree], encoder=counting_encoder) == []
    assert not calls  # быстрый путь: до смысловой ветки и модели дело не дошло


def test_reads_only_the_project_folder(tree):
    """Старое размещение не читается: файл вне `.recipe/` в находках не появляется."""
    _write(tree / 'tool_' / 'recipe' / 'data' / 'old_.jsonl', json.dumps({
        'id': 'из-старого-корня', 'task': 'скриншот страницы скриншот страницы', 'phrases': [],
        'steps': [{'text': 'шаг', 'fn': 'web_/web_shot.py:web_shot_capture'}],
        'why': 'order', 'why_text': 'порядок важен'}, ensure_ascii=False) + '\n')
    hits = search.tool_recipe_hits('скриншот страницы', roots=[tree], encoder=_fake_encoder,
                                   use_rerank=False)
    assert hits and 'из-старого-корня' not in [hit['id'] for hit in hits]


def test_rerank_text_shape():
    """Текст для реранкера — «Задача: … . Шаги: … (fn); …» — ровно та форма, что в спеке."""
    text = search._rerank_text({'task': 'задача', 'steps': [
        {'text': 'шаг один', 'fn': 'a_/a.py:fn_one'}, {'text': 'шаг два', 'fn': 'b_/b.py:fn_two'}]})
    assert text == 'Задача: задача. Шаги: шаг один (a_/a.py:fn_one); шаг два (b_/b.py:fn_two).'


# ── детали реализации ──

def _write(path, text: str) -> None:
    """Записать файл, создав родителей."""
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
