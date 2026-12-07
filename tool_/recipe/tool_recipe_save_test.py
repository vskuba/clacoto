"""Тесты CLI сохранения рецептов: коды выхода, автоматический слаг, файл области, сверка с поиском.

Проверяются: рецепт с проектными функциями ложится под проектный корень (`--root`),
автоматический `id` — слаг из задачи, `--id` переопределяет, дубликат id — код 1,
битые аргументы (пустая задача, шаг без `=`, нет обязательной пары `why`/`why-text`) —
код 2; если поиск и так находит цепочку — отказ с точным текстом, обход — `--force`
(в записи появляется `force: true`); в stdout — куда и почему сохранено.
"""
import json

import pytest

import tool_.recipe.tool_recipe_save as save_mod


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Проектный корень с `web_/web_shot.py`; общий слой — тот же корень (герметично)."""
    _write(tmp_path / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    monkeypatch.setattr(save_mod, 'TOOL_CATALOG_ROOT', tmp_path)
    return tmp_path


def test_save_cli_writes_area_file(tree, capsys):
    """CLI сохраняет рецепт под указанный корень в файл области первого шага."""
    code = save_mod.tool_recipe_save_main([
        '--task', 'сделать скриншот страницы', '--phrase', 'снять снимок страницы',
        '--step', 'снять скриншот=web_/web_shot.py:web_shot_capture',
        '--why', 'hidden_step', '--why-text', 'скрытый шаг от поиска',
        '--root', str(tree)])
    assert code == 0
    out = capsys.readouterr().out
    assert 'Сохранено' in out and 'web_.jsonl' in out  # куда сохранено названо

    saved = list((tree / 'tool_/recipe/data').glob('*.jsonl'))
    assert len(saved) == 1 and saved[0].name == 'web_.jsonl'
    recipe = json.loads(saved[0].read_text(encoding='utf-8'))
    assert recipe['task'] == 'сделать скриншот страницы'
    assert recipe['phrases'] == ['снять снимок страницы']
    assert recipe['steps'] == [{'text': 'снять скриншот',
                                'fn': 'web_/web_shot.py:web_shot_capture'}]
    assert recipe['id'] == 'сделать-скриншот-страницы'  # слаг из задачи, авто
    assert recipe['why'] == 'hidden_step' and recipe['why_text'] == 'скрытый шаг от поиска'


def test_save_cli_duplicate_id_is_error(tree, capsys):
    """Дубликат id в том же файле области — код 1 и причина в stderr."""
    args = ['--task', 'задача', '--step', 'шаг=web_/web_shot.py:web_shot_capture',
            '--why', 'split', '--why-text', 'задача распадается на два шага',
            '--root', str(tree)]
    assert save_mod.tool_recipe_save_main(args) == 0
    capsys.readouterr()
    assert save_mod.tool_recipe_save_main(args) == 1
    assert 'уже есть' in capsys.readouterr().err


def test_save_cli_bad_args_is_code_two(tree):
    """Битые аргументы — код 2: нет обязательного аргумента (argparse) и шаг без `=`."""
    with pytest.raises(SystemExit) as exc:  # argparse сам завершает кодом 2
        save_mod.tool_recipe_save_main(['--step', 'шаг=a_/a.py:fn'])
    assert exc.value.code == 2
    assert save_mod.tool_recipe_save_main(
        ['--task', 'задача', '--step', 'шаг без равенства',
         '--why', 'split', '--why-text', 'текст', '--root', str(tree)]) == 2


def test_save_cli_missing_why_is_code_two(tree):
    """Без обязательной пары `--why`/`--why-text` argparse завершает кодом 2."""
    with pytest.raises(SystemExit) as exc:  # нет --why и --why-text
        save_mod.tool_recipe_save_main(['--task', 'задача',
                                        '--step', 'шаг=web_/web_shot.py:web_shot_capture',
                                        '--root', str(tree)])
    assert exc.value.code == 2


def test_save_cli_explicit_id_creates_area(tree, capsys):
    """`--id` и `--note` переопределяют автоформу; файл области — по первому шагу."""
    _write(tree / 'a_/a.py', 'def fn(): pass\n')
    code = save_mod.tool_recipe_save_main([
        '--task', 'завести задачу', '--id', 'мой-рецепт', '--note', 'короткая заметка',
        '--step', 'шаг=a_/a.py:fn', '--why', 'order', '--why-text', 'порядок шагов важен',
        '--root', str(tree)])
    assert code == 0
    recipe = json.loads((tree / 'tool_/recipe/data' / 'a_.jsonl').read_text(encoding='utf-8'))
    assert recipe['id'] == 'мой-рецепт' and recipe['note'] == 'короткая заметка'
    assert len(recipe['added']) == 10 and recipe['added'][4] == '-'  # YYYY-MM-DD


def test_save_cli_unplaceable_is_error(tmp_path, monkeypatch):
    """Ни один корень не покрывает функции шагов — рецепт не размещается, код 1."""
    _write(tmp_path / 'a_/a.py', 'def fn(): pass\n')
    monkeypatch.setattr(save_mod, 'TOOL_CATALOG_ROOT', tmp_path)
    assert save_mod.tool_recipe_save_main([
        '--task', 'задача', '--step', 'шаг=b_/b.py:gone_fn',
        '--why', 'split', '--why-text', 'текст', '--root', str(tmp_path)]) == 1


def test_save_cli_search_already_finds_refuses(tree, monkeypatch, capsys):
    """Поиск и так выводит все функции цепочки — отказ с точным текстом, файл не пишется."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'web_/web_shot.py', 'name': 'web_shot_capture'}]},
    ])
    code = save_mod.tool_recipe_save_main([
        '--task', 'сделать скриншот страницы',
        '--step', 'снять скриншот=web_/web_shot.py:web_shot_capture',
        '--why', 'hidden_step', '--why-text', 'скрытый шаг от поиска', '--root', str(tree)])
    assert code == 1
    assert 'поиск и так находит эту цепочку — не сохраняю' in capsys.readouterr().err
    assert not list((tree / 'tool_/recipe/data').glob('*.jsonl'))  # запись не состоялась


def test_save_cli_force_overrides_search_check(tree, monkeypatch):
    """`--force` сохраняет вопреки сверке с поиском; в записи появляется `force: true`."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'web_/web_shot.py', 'name': 'web_shot_capture'}]},
    ])
    code = save_mod.tool_recipe_save_main([
        '--task', 'сделать скриншот страницы',
        '--step', 'снять скриншот=web_/web_shot.py:web_shot_capture',
        '--why', 'hidden_step', '--why-text', 'скрытый шаг от поиска',
        '--force', '--root', str(tree)])
    assert code == 0
    saved = list((tree / 'tool_/recipe/data').glob('*.jsonl'))
    recipe = json.loads(saved[0].read_text(encoding='utf-8'))
    assert recipe['force'] is True  # запись честна: сохранена вопреки сверке


def test_save_cli_search_miss_saves_without_force(tree, monkeypatch):
    """Поиск цепочку не находит (шаг не в топ-3) — рецепт сохраняется без `--force`, поля force нет."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'browser_/browser_capture.py', 'name': 'browser_capture_shot'}]},
    ])
    code = save_mod.tool_recipe_save_main([
        '--task', 'сделать скриншот страницы',
        '--step', 'снять скриншот=web_/web_shot.py:web_shot_capture',
        '--why', 'context_choice', '--why-text', 'лёгкий путь вместо браузера',
        '--root', str(tree)])
    assert code == 0
    saved = list((tree / 'tool_/recipe/data').glob('*.jsonl'))
    recipe = json.loads(saved[0].read_text(encoding='utf-8'))
    assert 'force' not in recipe  # без обхода — поля force в записи нет


# ── детали реализации ──

def _patch_probe(monkeypatch, steps):
    """Подменить сверку с поиском: `tool_find_steps` сразу возвращает заданные шаги."""
    import tool_.tool_find_steps as steps_mod
    monkeypatch.setattr(steps_mod, 'tool_find_steps',
                        lambda task, **kwargs: {'steps': steps})


def _write(path, text: str) -> None:
    """Записать файл, создав родителей."""
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')