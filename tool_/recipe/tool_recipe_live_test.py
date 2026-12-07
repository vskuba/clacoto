"""Тесты живости рецептов: мёртвый шаг помечен, а не скрыт.

Фикстуры — временный корень с одним namespace. Проверяются: живой шаг (`dead: False`),
переименованная функция (`dead: True`), пропавший файл (`dead: True`), список мёртвых
ссылок и мягкая мера для файла, который не парсится (живость по существованию файла).
"""
import textwrap
from pathlib import Path

import pytest

import tool_.recipe.tool_recipe_live as live


@pytest.fixture
def tree(tmp_path):
    """Корень с `web_/web_shot.py` и двумя функциями; рецепт на них."""
    _write(tmp_path / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Снять скриншот страницы."""

        def web_shot_crop(path):
            """Обрезать кадр."""
        ''')
    return tmp_path


def test_alive_step_is_not_dead(tree):
    """Существующая функция шага — `dead: False`; исходный рецепт не мутируется."""
    recipe = {'id': 'рецепт', 'task': 'задача', 'phrases': [], 'steps': [
        {'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'}]}
    annotated = live.tool_recipe_live(recipe, root=tree)
    assert annotated['steps'][0]['dead'] is False
    assert recipe['steps'][0] == {'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'}


def test_renamed_function_is_dead(tree):
    """Функцию переименовали: шаг помечен мёртвым, рецепт остался в выдаче."""
    _write(tree / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Снять скриншот страницы."""

        def crop_frame(path):  # было web_shot_crop
            """Обрезать кадр."""
        ''')
    live._LIVE_FILE_NAMES.clear()  # кэш имён файлов на процесс — чистим между правками фикстуры
    recipe = {'id': 'рецепт', 'task': 'задача', 'phrases': [], 'steps': [
        {'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'},
        {'text': 'обрезать', 'fn': 'web_/web_shot.py:web_shot_crop'}]}
    annotated = live.tool_recipe_live(recipe, root=tree)
    assert [step['dead'] for step in annotated['steps']] == [False, True]
    assert live.tool_recipe_dead_steps(annotated) == ['web_/web_shot.py:web_shot_crop']


def test_missing_file_is_dead(tree):
    """Файл шага пропал — шаг мёртв наверняка, без каталога."""
    recipe = {'id': 'рецепт', 'task': 'задача', 'phrases': [], 'steps': [
        {'text': 'снять', 'fn': 'нет_/пропал.py:пропал_fn'}]}
    annotated = live.tool_recipe_live(recipe, root=tree)
    assert annotated['steps'][0]['dead'] is True
    assert live.tool_recipe_dead_steps(annotated) == ['нет_/пропал.py:пропал_fn']


def test_unparseable_file_counts_as_alive(tree):
    """Файл шага не парсится (синтаксическая ошибка) — живость по существованию файла."""
    _write(tree / 'web_/web_shot.py', 'def web_shot_capture(src, out)  # без двоеточия — SyntaxError\n')
    live._LIVE_FILE_NAMES.clear()  # кэш имён файлов — чистим после правки фикстуры
    recipe = {'id': 'рецепт', 'task': 'задача', 'phrases': [], 'steps': [
        {'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'},
        {'text': 'пропал', 'fn': 'нет_/пропал.py:fn'}]}
    annotated = live.tool_recipe_live(recipe, root=tree)
    assert [step['dead'] for step in annotated['steps']] == [False, True]  # битый файл жив, пропавший мёртв
    live._LIVE_FILE_NAMES.clear()


def test_root_defaults_to_recipe_root(monkeypatch, tmp_path):
    """Корень берётся из `_root` рецепта; без него — из общего слоя."""
    _write(tmp_path / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    recipe = {'id': 'рецепт', 'task': 'задача', 'phrases': [], '_root': str(tmp_path),
              'steps': [{'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'}]}
    assert live.tool_recipe_live(recipe)['steps'][0]['dead'] is False
    monkeypatch.setattr(live, 'TOOL_CATALOG_ROOT', tmp_path)  # без `_root` — общий слой
    assert live.tool_recipe_live({'id': 'r', 'steps': recipe['steps']})['steps'][0]['dead'] is False


# ── детали реализации ──

def _write(path: Path, text: str) -> None:
    """Записать файл, создав родителей; отступы трёхстрочника сняты."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip('\n'), encoding='utf-8')