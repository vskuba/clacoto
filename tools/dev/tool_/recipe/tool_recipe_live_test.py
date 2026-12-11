"""Тесты живости рецептов: мёртвый шаг помечен, а не скрыт.

Фикстуры — временные корни поиска. Проверяются: живой шаг (`dead: False`),
переименованная функция (`dead: True`), пропавший файл (`dead: True`), цепочка из
разных корней (шаг жив, если файл найден под каким-то из корней), список мёртвых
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


def _recipe(*refs: str) -> dict:
    """Рецепт с шагами по списку ссылок `path.py:fn`."""
    return {'id': 'рецепт', 'task': 'задача', 'phrases': [],
            'steps': [{'text': 'шаг', 'fn': ref} for ref in refs]}


def test_alive_step_is_not_dead(tree):
    """Существующая функция шага — `dead: False`; исходный рецепт не мутируется."""
    recipe = {'id': 'рецепт', 'task': 'задача', 'phrases': [], 'steps': [
        {'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'}]}
    annotated = live.tool_recipe_live(recipe, roots=[tree])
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
    annotated = live.tool_recipe_live(
        _recipe('web_/web_shot.py:web_shot_capture', 'web_/web_shot.py:web_shot_crop'),
        roots=[tree])
    assert [step['dead'] for step in annotated['steps']] == [False, True]
    assert live.tool_recipe_dead_steps(annotated) == ['web_/web_shot.py:web_shot_crop']


def test_missing_file_is_dead(tree):
    """Файл шага пропал — шаг мёртв наверняка, без каталога."""
    annotated = live.tool_recipe_live(_recipe('нет_/пропал.py:пропал_fn'), roots=[tree])
    assert annotated['steps'][0]['dead'] is True
    assert live.tool_recipe_dead_steps(annotated) == ['нет_/пропал.py:пропал_fn']


def test_step_alive_under_any_root(tmp_path):
    """Цепочка из разных корней: шаг жив, когда файл нашёлся хотя бы под одним корнем."""
    project, shared = tmp_path / 'proj', tmp_path / 'shared'
    _write(project / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    _write(shared / 'telegram_/telegram_ask.py', 'def telegram_ask_send(client, text): pass\n')
    steps = _recipe('web_/web_shot.py:web_shot_capture',
                    'telegram_/telegram_ask.py:telegram_ask_send')

    annotated = live.tool_recipe_live(steps, roots=[project, shared])
    assert [step['dead'] for step in annotated['steps']] == [False, False]

    partial = live.tool_recipe_live(steps, roots=[project])  # без общего слоя второй шаг мёртв
    assert [step['dead'] for step in partial['steps']] == [False, True]


def test_unparseable_file_counts_as_alive(tree):
    """Файл шага не парсится (синтаксическая ошибка) — живость по существованию файла."""
    _write(tree / 'web_/web_shot.py', 'def web_shot_capture(src, out)  # без двоеточия — SyntaxError\n')
    live._LIVE_FILE_NAMES.clear()  # кэш имён файлов — чистим после правки фикстуры
    annotated = live.tool_recipe_live(
        _recipe('web_/web_shot.py:web_shot_capture', 'нет_/пропал.py:fn'), roots=[tree])
    assert [step['dead'] for step in annotated['steps']] == [False, True]  # битый файл жив, пропавший мёртв
    live._LIVE_FILE_NAMES.clear()


def test_roots_default_to_search_roots(monkeypatch, tmp_path):
    """Без `roots` — те же авто-корни и общий слой, что у `tool_find` без `--root`."""
    import tool_.tool_find as find_module
    monkeypatch.delenv('TOOL_FIND_ROOTS', raising=False)
    monkeypatch.chdir(tmp_path)  # вне git: авто-корней нет, живость меряет общий слой
    _write(tmp_path / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    monkeypatch.setattr(find_module, 'TOOL_CATALOG_ROOT', tmp_path)

    steps = _recipe('web_/web_shot.py:web_shot_capture', 'нет_/пропал.py:fn')
    annotated = live.tool_recipe_live(steps)
    assert [step['dead'] for step in annotated['steps']] == [False, True]


# ── детали реализации ──

def _write(path: Path, text: str) -> None:
    """Записать файл, создав родителей; отступы трёхстрочника сняты."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip('\n'), encoding='utf-8')
