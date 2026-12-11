"""Тесты CLI сохранения: сборка рецепта, сверка с поиском, запись в папку рецептов.

Хранилище тестов — обход `TOOL_RECIPE_DIR`: ни один тест не пишет в живые проекты.
Правила размещения нет — куда бы ни вели функции шагов, рецепт ложится в `.recipe/`
своего проекта; проверяются коды возврата и текст, который видит сохраняющий.
"""
import json

import pytest

import tool_.recipe.tool_recipe_save as save_mod
from tool_.recipe.tool_recipe_save import TOOL_RECIPE_SAVE_SLUG_SPLIT, tool_recipe_save_main

RECIPE_ARGS = [
    '--task', 'сделать скриншот страницы',
    '--step', 'снять скриншот=web_/web_shot.py:web_shot_capture',
    '--why', 'hidden_step', '--why-text', 'скрытый шаг от поиска',
]


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Проектный корень с живой `web_shot_capture`; папка рецептов — обход `TOOL_RECIPE_DIR`."""
    _write(tmp_path / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Снять скриншот страницы."""
        ''')
    monkeypatch.setenv('TOOL_RECIPE_DIR', str(tmp_path / '.recipe'))
    return tmp_path


def test_slug_splits_on_junk_and_lowercases():
    """Слаг id: нижний регистр, `ё`→`е`, мусор — одиночное `-`, пустая задача — заглушка."""
    assert TOOL_RECIPE_SAVE_SLUG_SPLIT.sub('-',
        'Сделать Скриншот Ё-страницы?!'.lower().replace('ё', 'е')).strip('-') \
        == 'сделать-скриншот-е-страницы'
    from tool_.recipe.tool_recipe_save import _tool_recipe_slug
    assert _tool_recipe_slug('!!!') == 'рецепт'


def test_save_cli_writes_area_file(tree, capsys):
    """Годные аргументы — запись в `<папка>/<область>.jsonl`, id из задачи, дата сегодня."""
    code = tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)])
    assert code == 0
    out = capsys.readouterr().out
    assert 'Сохранено' in out and 'web_.jsonl' in out  # путь и область сказаны вслух
    assert 'область «web_»' in out                     # почему файл так называется — тоже

    path = tree / '.recipe' / 'web_.jsonl'
    assert path.exists()
    recipe = json.loads(path.read_text(encoding='utf-8'))
    assert recipe['id'] == 'сделать-скриншот-страницы'   # слаг из задачи
    assert recipe['task'] == 'сделать скриншот страницы'
    assert recipe['steps'][0]['fn'] == 'web_/web_shot.py:web_shot_capture'
    assert len(recipe['added']) == 10 and recipe['added'][4] == '-'


def test_save_cli_phrases_and_area_file(tree):
    """`--phrase` собирается списком; файл области — namespace первого шага."""
    _write(tree / 'telegram_/telegram_ask.py', '''
        def telegram_ask_send(text, chat):
            """Отправить сообщение в телеграм."""
        ''')
    code = tool_recipe_save_main([
        '--task', 'скинуть скрин страницы боту', '--phrase', 'скриншот в телеграм',
        '--step', 'снять=web_/web_shot.py:web_shot_capture',
        '--step', 'отправить=telegram_/telegram_ask.py:telegram_ask_send',
        '--why', 'order', '--why-text', 'порядок важен', '--root', str(tree)])
    assert code == 0
    recipe = json.loads((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8'))
    assert recipe['phrases'] == ['скриншот в телеграм']
    assert len(recipe['steps']) == 2


def test_save_cli_explicit_id_creates_area(tree):
    """`--id` и `--note` переопределяют автоформу; файл области — по первому шагу."""
    _write(tree / 'a_/a.py', 'def fn(): pass\n')
    code = tool_recipe_save_main([
        '--task', 'завести задачу', '--id', 'мой-рецепт', '--note', 'короткая заметка',
        '--step', 'шаг=a_/a.py:fn', '--why', 'order', '--why-text', 'порядок шагов важен',
        '--root', str(tree)])
    assert code == 0
    recipe = json.loads((tree / '.recipe' / 'a_.jsonl').read_text(encoding='utf-8'))
    assert recipe['id'] == 'мой-рецепт' and recipe['note'] == 'короткая заметка'
    assert len(recipe['added']) == 10 and recipe['added'][4] == '-'  # YYYY-MM-DD


def test_save_cli_refuses_step_missing_everywhere(tree, monkeypatch, capsys):
    """Шага нет ни в одном корне — отказ кодом 2 и внятная строка; файл не пишется."""
    _patch_probe(monkeypatch, [
        {'text': 'шаг', 'variants': ['шаг'],
         'found': [{'where': 'other_/other.py', 'name': 'other_fn'}]},
    ])
    code = tool_recipe_save_main([
        '--task', 'задача', '--step', 'шаг=b_/b.py:gone_fn',
        '--why', 'split', '--why-text', 'текст', '--root', str(tree)])
    assert code == 2
    err = capsys.readouterr().err
    assert 'Шаг не найден' in err and 'b_/b.py' in err
    assert not (tree / '.recipe' / 'b_.jsonl').exists()


def test_save_cli_normalizes_src_prefixed_step(tree, capsys):
    """Путь шага с лишним `src/` правится при сохранении — рецепт ложится живым."""
    src = tree / 'src'
    _write(src / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Снять скриншот страницы."""
        ''')
    code = tool_recipe_save_main(RECIPE_ARGS + ['--step',
        'снять скриншот=src/web_/web_shot.py:web_shot_capture', '--root', str(src)])
    assert code == 0
    assert 'путь шага поправлен' in capsys.readouterr().err
    recipe = json.loads((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8'))
    assert all(s['fn'].startswith('web_/') for s in recipe['steps'])


def test_save_cli_duplicate_id_is_error(tree, capsys):
    """Второй рецепт с тем же `id` — код 1 со ссылкой на файл; файл остаётся целым."""
    assert tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)]) == 0
    assert tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)]) == 1
    assert 'уже есть' in capsys.readouterr().err
    assert len((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8').splitlines()) == 1


def test_save_cli_broken_args_are_code_two(tree, capsys):
    """Пустой `--task` и битый `--step` — аргументы не разобраны, код 2, файл не пишется."""
    assert tool_recipe_save_main(['--task', '   ', '--step', 'шаг=web.py:fn',
                                  '--why', 'order', '--why-text', 'текст']) == 2
    assert tool_recipe_save_main(['--task', 'задача', '--step', 'шаг без ссылки',
                                  '--why', 'order', '--why-text', 'текст']) == 2
    assert 'пустой' in capsys.readouterr().err
    assert not (tree / '.recipe').exists()


def test_save_cli_requires_why(tree):
    """Нет `--why` — argparse не пропускает к записи: выход с кодом 2 до всякой логики."""
    args = [a for a in RECIPE_ARGS if a != '--why']
    args.remove('hidden_step')
    with pytest.raises(SystemExit) as exc:  # argparse выходит сам, не возвращая код
        tool_recipe_save_main(args + ['--root', str(tree)])
    assert exc.value.code == 2
    assert not (tree / '.recipe').exists()


def test_save_cli_search_already_finds_refuses(tree, monkeypatch, capsys):
    """Поиск и так выводит все функции цепочки — отказ с точным текстом, файл не пишется."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'web_/web_shot.py', 'name': 'web_shot_capture'}]},
    ])
    code = tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)])
    assert code == 1
    assert 'поиск и так находит эту цепочку — не сохраняю' in capsys.readouterr().err
    assert not (tree / '.recipe').exists()  # запись не состоялась


def test_save_cli_force_overrides_search_check(tree, monkeypatch):
    """`--force` сохраняет вопреки сверке с поиском; в записи появляется `force: true`."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'web_/web_shot.py', 'name': 'web_shot_capture'}]},
    ])
    code = tool_recipe_save_main(RECIPE_ARGS + ['--force', '--root', str(tree)])
    assert code == 0
    recipe = json.loads((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8'))
    assert recipe['force'] is True  # запись честна: сохранена вопреки сверке


def test_save_cli_search_miss_saves_without_force(tree, monkeypatch):
    """Поиск цепочку не находит (шаг не в топ-3) — рецепт сохраняется без `--force`, поля force нет."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'browser_/browser_capture.py', 'name': 'browser_capture_shot'}]},
    ])
    code = tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)])
    assert code == 0
    recipe = json.loads((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8'))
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
