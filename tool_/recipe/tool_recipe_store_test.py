"""Тесты хранилища рецептов: разбор ссылок, проверка, правило размещения, чтение и запись.

Фикстуры — маленькое дерево проекта: проектный корень с namespace `web_` и общий слой
с namespace `telegram_`. Проверяются: разбор `path.py:name`, поля рецепта (включая
обязательную пару `why`/`why_text`), правило размещения (смешанный рецепт → проектный
корень; чистый общий → общий слой; ни один файл не найден → None), отклонение битых
строк при чтении и дубликата id при записи.
"""
import json
import textwrap
from pathlib import Path

import pytest

from tool_.recipe.tool_recipe_store import (
    tool_recipe_area,
    tool_recipe_check,
    tool_recipe_load,
    tool_recipe_load_roots,
    tool_recipe_place,
    tool_recipe_place_check,
    tool_recipe_save,
    tool_recipe_split_fn,
)


@pytest.fixture
def tree(tmp_path):
    """Проектный корень `web_/web_shot.py` и общий слой `telegram_/telegram_ask.py`."""
    project = tmp_path / 'proj'
    shared = tmp_path / 'shared'
    _write(project / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Снять скриншот страницы."""
        ''')
    _write(shared / 'telegram_/telegram_ask.py', '''
        def telegram_ask_send(client, text):
            """Отправить текст боту."""
        ''')
    return project, shared


def test_split_fn_parses_where_and_name():
    """Ссылка шага разбирается на путь и имя; битая ссылка — None."""
    assert tool_recipe_split_fn('web_/web_shot.py:web_shot_capture') == \
        ('web_/web_shot.py', 'web_shot_capture')
    assert tool_recipe_split_fn('tool_find.py:tool_find') == ('tool_find.py', 'tool_find')
    assert tool_recipe_split_fn('без двоеточия') is None
    assert tool_recipe_split_fn('файл.py:1начало') is None  # имя начинается с цифры


def test_area_is_first_step_namespace():
    """Область — namespace-каталог первого шага; корневой файл — имя файла без расширения."""
    assert tool_recipe_area([{'text': 'a', 'fn': 'web_/web_shot.py:fn'}]) == 'web_'
    assert tool_recipe_area([{'text': 'a', 'fn': 'deep/nested/x_/a.py:fn'}]) == 'deep'
    assert tool_recipe_area([{'text': 'a', 'fn': 'tool_find.py:tool_find'}]) == 'tool_find'
    assert tool_recipe_area([]) == ''       # шагов нет — области нет (save подставит свою)
    assert tool_recipe_area([{'text': 'a', 'fn': 'битая-ссылка'}]) == ''  # fn не разбирается


def test_check_accepts_good_and_lists_problems():
    """Годный рецепт — пустой список нарушений; битые поля — причина для каждого."""
    good = {'id': 'рецепт-1', 'task': 'задача', 'phrases': ['фраза'],
            'steps': [{'text': 'шаг', 'fn': 'web_/web_shot.py:web_shot_capture'}],
            'why': 'hidden_step', 'why_text': 'скрытый шаг от поиска'}
    assert tool_recipe_check(good) == []

    problems = tool_recipe_check({'id': 'плохой и!', 'task': '', 'phrases': 'не список',
                                  'steps': [{'text': 'шаг', 'fn': 'без-двоеточия'}],
                                  'added': 'сегодня'})
    assert len(problems) >= 4  # id, task, phrases, шаг, added — каждое нарушение названо
    assert tool_recipe_check('не объект')  # не рецепт — ровно одна проблема


def test_check_requires_why_category_and_text():
    """`why` — одна из четырёх категорий, `why_text` — непустой текст; без них рецепт не годен."""
    base = {'id': 'рецепт-1', 'task': 'задача', 'phrases': ['фраза'],
            'steps': [{'text': 'шаг', 'fn': 'web_/web_shot.py:web_shot_capture'}]}
    for why in ('context_choice', 'hidden_step', 'order', 'split'):
        assert tool_recipe_check({**base, 'why': why, 'why_text': 'чем отличается'}) == []

    problems = tool_recipe_check(base)  # пары why нет вовсе — названы оба нарушения
    assert any(p.startswith('why:') for p in problems)
    assert any(p.startswith('why_text:') for p in problems)
    assert tool_recipe_check({**base, 'why': 'просто так', 'why_text': 'текст'})  # категории нет в списке
    assert tool_recipe_check({**base, 'why': 'split', 'why_text': '  '})          # why_text пустой
    assert tool_recipe_check({**base, 'why': 'split', 'why_text': 'текст',
                              'force': 'да'})                                     # force — не bool


def test_place_mixed_goes_to_project_shared_pure_stays():
    """Правило размещения: смешанный рецепт — в проектный корень; чистый общий — в общий."""
    project, shared = _trees()
    mixed = [{'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'},
             {'text': 'отправить', 'fn': 'telegram_/telegram_ask.py:telegram_ask_send'}]
    # оба шага покрыты обоими корнями по очереди: проектный покрывает свой шаг,
    # общий — свой; при равном покрытии побеждает проектный корень (первый в списке)
    assert tool_recipe_place(mixed, [project, shared]) == project
    pure_shared = [{'text': 'отправить', 'fn': 'telegram_/telegram_ask.py:telegram_ask_send'}]
    assert tool_recipe_place(pure_shared, [project, shared]) == shared
    assert tool_recipe_place(mixed, [shared]) == shared  # единственный корень — он
    assert tool_recipe_place(mixed, []) is None          # корней нет — разместить некуда
    assert tool_recipe_place([{'text': 'x', 'fn': 'нет_/нет.py:fn'}], [project]) is None


def test_place_check_lists_missing_fns(tree):
    """Проверка размещения называет ссылки шагов, которых под корнем нет."""
    project, shared = tree
    recipe = {'steps': [{'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'},
                        {'text': 'отправить', 'fn': 'telegram_/telegram_ask.py:telegram_ask_send'}]}
    assert tool_recipe_place_check(recipe, project) == \
        ['telegram_/telegram_ask.py:telegram_ask_send']
    assert tool_recipe_place_check(recipe, shared) == ['web_/web_shot.py:web_shot_capture']
    assert tool_recipe_place_check({'steps': []}, project) == []  # шагов нет — нечего проверять


def test_save_writes_area_file_and_rejects_bad(tree, tmp_path):
    """Запись: рецепт ложится в файл области корня; битый рецепт и дубликат id — ошибка."""
    project, shared = tree
    recipe = {'id': 'скриншот-в-телеграм', 'task': 'задача', 'phrases': [],
              'steps': [{'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'}],
              'why': 'hidden_step', 'why_text': 'скрытый шаг от поиска',
              'added': '2026-12-07'}
    path = tool_recipe_save(recipe, project)
    assert path.parent == project / 'tool_/recipe/data'
    assert path.name == 'web_.jsonl'  # файл области — namespace первого шага, не id
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['id'] == 'скриншот-в-телеграм'  # рецепт внутри файла области

    with pytest.raises(ValueError):
        tool_recipe_save({'id': 'плохой', 'task': '', 'phrases': [], 'steps': []}, project)
    with pytest.raises(ValueError):  # дубликат id в том же файле области
        tool_recipe_save(recipe, project)


def test_load_skips_bad_lines_and_tags_roots(tree):
    """Чтение: годные строки читаются, битые пропускаются с предупреждением, корень и область приложены."""
    project, shared = tree
    data = project / 'tool_/recipe/data'
    data.mkdir(parents=True)
    good = {'id': 'рецепт-1', 'task': 'задача', 'phrases': [],
            'steps': [{'text': 'шаг', 'fn': 'web_/web_shot.py:web_shot_capture'}],
            'why': 'split', 'why_text': 'задача распадается на два шага'}
    (data / 'web_.jsonl').write_text(json.dumps(good, ensure_ascii=False) + '\n'
                                     + '{битый json\n' + '\n', encoding='utf-8')
    loaded = tool_recipe_load(project)
    assert len(loaded) == 1
    assert loaded[0]['_root'] == str(project) and loaded[0]['_area'] == 'web_'

    # два корня: дубликаты по id сняты, первый корень в списке побеждает
    (shared / 'tool_/recipe/data').mkdir(parents=True)
    twin = {**good, 'task': 'другая задача'}
    (shared / 'tool_/recipe/data' / 'web_.jsonl').write_text(
        json.dumps(twin, ensure_ascii=False) + '\n', encoding='utf-8')
    combined = tool_recipe_load_roots([project, shared])
    assert [r['id'] for r in combined] == ['рецепт-1']
    assert combined[0]['task'] == 'задача'  # из первого корня, не из второго


# ── детали реализации ──

def _trees():
    """Пара (проектный, общий) корень для тестов без фикстур — те же два namespace."""
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    project, shared = tmp / 'proj', tmp / 'shared'
    _write(project / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    _write(shared / 'telegram_/telegram_ask.py', 'def telegram_ask_send(client, text): pass\n')
    return project, shared


def _write(path: Path, text: str) -> None:
    """Записать файл, создав родителей; отступы трёхстрочника сняты."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip('\n'), encoding='utf-8')


def test_save_appends_after_file_without_trailing_newline(tree):
    """Файл, поправленный руками без перевода строки в конце, не склеивает записи."""
    project, _ = tree

    def recipe(recipe_id):
        return {'id': recipe_id, 'task': 'задача', 'phrases': [],
                'steps': [{'text': 'снять', 'fn': 'web_/web_shot.py:web_shot_capture'}],
                'why': 'hidden_step', 'why_text': 'скрытый шаг', 'added': '2026-12-07'}

    path = tool_recipe_save(recipe('a-first'), project)
    path.write_text(path.read_text(encoding='utf-8').rstrip('\n'), encoding='utf-8')
    tool_recipe_save(recipe('a-second'), project)
    lines = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    assert [r['id'] for r in lines] == ['a-first', 'a-second']
