"""Recipe save CLI tests: building the recipe, cross-checking with the search, writing to the recipes folder.

The test store is the `TOOL_RECIPE_DIR` bypass: no test writes into live projects.
There is no placement rule — wherever the step functions live, the recipe lands in the
`.recipe/` folder of its project; the exit codes and the text the saver sees are checked.
"""
import json

import pytest

import clacoto.tool_.recipe.tool_recipe_save as save_mod
from clacoto.tool_.recipe.tool_recipe_save import TOOL_RECIPE_SAVE_SLUG_SPLIT, tool_recipe_save_main

RECIPE_ARGS = [
    '--task', 'сделать скриншот страницы',
    '--step', 'снять скриншот=web_/web_shot.py:web_shot_capture',
    '--why', 'hidden_step', '--why-text', 'скрытый шаг от поиска',
]


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A project root with a live `web_shot_capture`; the recipes folder — the `TOOL_RECIPE_DIR` bypass."""
    _write(tmp_path / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Снять скриншот страницы."""
        ''')
    monkeypatch.setenv('TOOL_RECIPE_DIR', str(tmp_path / '.recipe'))
    return tmp_path


def test_slug_splits_on_junk_and_lowercases():
    """The id slug: lowercase, `ё`→`е`, junk — a single `-`, an empty task — a placeholder."""
    assert TOOL_RECIPE_SAVE_SLUG_SPLIT.sub('-',
        'Сделать Скриншот Ё-страницы?!'.lower().replace('ё', 'е')).strip('-') \
        == 'сделать-скриншот-е-страницы'
    from clacoto.tool_.recipe.tool_recipe_save import _tool_recipe_slug
    assert _tool_recipe_slug('!!!') == 'recipe'


def test_save_cli_writes_area_file(tree, capsys):
    """Good arguments — a write into `<folder>/<area>.jsonl`, the id from the task, the date today."""
    code = tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)])
    assert code == 0
    out = capsys.readouterr().out
    assert 'Saved' in out and 'web_.jsonl' in out  # the path and the area are said out loud
    assert 'area "web_"' in out                     # why the file is named so — too

    path = tree / '.recipe' / 'web_.jsonl'
    assert path.exists()
    recipe = json.loads(path.read_text(encoding='utf-8'))
    assert recipe['id'] == 'сделать-скриншот-страницы'   # the slug from the task
    assert recipe['task'] == 'сделать скриншот страницы'
    assert recipe['steps'][0]['fn'] == 'web_/web_shot.py:web_shot_capture'
    assert len(recipe['added']) == 10 and recipe['added'][4] == '-'


def test_save_cli_phrases_and_area_file(tree):
    """`--phrase` is collected into a list; the area file — the namespace of the first step."""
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
    """`--id` and `--note` override the automatic form; the area file — by the first step."""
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
    """The step is in no root — a refusal with code 2 and a clear line; the file is not written."""
    _patch_probe(monkeypatch, [
        {'text': 'шаг', 'variants': ['шаг'],
         'found': [{'where': 'other_/other.py', 'name': 'other_fn'}]},
    ])
    code = tool_recipe_save_main([
        '--task', 'задача', '--step', 'шаг=b_/b.py:gone_fn',
        '--why', 'split', '--why-text', 'текст', '--root', str(tree)])
    assert code == 2
    err = capsys.readouterr().err
    assert 'Step not found' in err and 'b_/b.py' in err
    assert not (tree / '.recipe' / 'b_.jsonl').exists()


def test_save_cli_normalizes_src_prefixed_step(tree, capsys):
    """A step path with a spare `src/` is fixed at save time — the recipe lands alive."""
    src = tree / 'src'
    _write(src / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Снять скриншот страницы."""
        ''')
    code = tool_recipe_save_main(RECIPE_ARGS + ['--step',
        'снять скриншот=src/web_/web_shot.py:web_shot_capture', '--root', str(src)])
    assert code == 0
    assert 'step path fixed' in capsys.readouterr().err
    recipe = json.loads((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8'))
    assert all(s['fn'].startswith('web_/') for s in recipe['steps'])


def test_save_cli_duplicate_id_is_error(tree, capsys):
    """A second recipe with the same `id` — code 1 with a reference to the file; the file stays intact."""
    assert tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)]) == 0
    assert tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)]) == 1
    assert 'already exists' in capsys.readouterr().err
    assert len((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8').splitlines()) == 1


def test_save_cli_broken_args_are_code_two(tree, capsys):
    """An empty `--task` and a broken `--step` — the arguments did not parse, code 2, no file is written."""
    assert tool_recipe_save_main(['--task', '   ', '--step', 'шаг=web.py:fn',
                                  '--why', 'order', '--why-text', 'текст']) == 2
    assert tool_recipe_save_main(['--task', 'задача', '--step', 'шаг без ссылки',
                                  '--why', 'order', '--why-text', 'текст']) == 2
    assert 'empty' in capsys.readouterr().err
    assert not (tree / '.recipe').exists()


def test_save_cli_requires_why(tree):
    """No `--why` — argparse does not let it reach the write: exit with code 2 before any logic."""
    args = [a for a in RECIPE_ARGS if a != '--why']
    args.remove('hidden_step')
    with pytest.raises(SystemExit) as exc:  # argparse exits itself, not returning a code
        tool_recipe_save_main(args + ['--root', str(tree)])
    assert exc.value.code == 2
    assert not (tree / '.recipe').exists()


def test_save_cli_search_already_finds_refuses(tree, monkeypatch, capsys):
    """The search already outputs every function of the chain — a refusal with the exact text, no file is written."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'web_/web_shot.py', 'name': 'web_shot_capture'}]},
    ])
    code = tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)])
    assert code == 1
    assert 'already finds this chain — not saving' in capsys.readouterr().err
    assert not (tree / '.recipe').exists()  # the write did not happen


def test_save_cli_force_overrides_search_check(tree, monkeypatch):
    """`--force` saves despite the cross-check with the search; the record gets `force: true`."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'web_/web_shot.py', 'name': 'web_shot_capture'}]},
    ])
    code = tool_recipe_save_main(RECIPE_ARGS + ['--force', '--root', str(tree)])
    assert code == 0
    recipe = json.loads((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8'))
    assert recipe['force'] is True  # the record is honest: saved despite the cross-check


def test_save_cli_search_miss_saves_without_force(tree, monkeypatch):
    """The search does not find the chain (a step is not in the top-3) — the recipe is saved without `--force`, no force field."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],
         'found': [{'where': 'browser_/browser_capture.py', 'name': 'browser_capture_shot'}]},
    ])
    code = tool_recipe_save_main(RECIPE_ARGS + ['--root', str(tree)])
    assert code == 0
    recipe = json.loads((tree / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8'))
    assert 'force' not in recipe  # without the override — no force field in the record


# ── implementation details ──

def _patch_probe(monkeypatch, steps):
    """Patch the cross-check with the search: `tool_find_steps` returns the given steps right away."""
    import clacoto.tool_.tool_find_steps as steps_mod
    monkeypatch.setattr(steps_mod, 'tool_find_steps',
                        lambda task, **kwargs: {'steps': steps})


def _write(path, text: str) -> None:
    """Write a file, creating the parents."""
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
