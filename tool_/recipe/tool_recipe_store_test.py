"""Тесты хранилища рецептов: разбор корня, поля, запись в `.recipe/`, замок и чтение.

Разбор коренья проверяется на живых git-репозиториях во временных директориях: обычный
checkout, linked worktree (агентские worktree-и видят тот же корень), checkout
сабмодля (корень — суперпроект) и директория вне git. Хранение: сохранение создаёт
папку `.recipe/` с самоигнорирующим `.gitignore` (git status остаётся чистым), дубликат
`id` отклоняется, последовательные записи сохраняют целостность файла, обход
`TOOL_RECIPE_DIR` задаёт папку напрямую.
"""
import json
import subprocess
import textwrap
from pathlib import Path

import pytest

import tool_.recipe.tool_recipe_store as store
from tool_.recipe.tool_recipe_store import (
    TOOL_RECIPE_DIR_ENV,
    TOOL_RECIPE_FOLDER,
    tool_recipe_area,
    tool_recipe_check,
    tool_recipe_dir,
    tool_recipe_load,
    tool_recipe_root,
    tool_recipe_save,
    tool_recipe_split_fn,
)


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    """Кэш корня — чист, хранение — в обход `TOOL_RECIPE_DIR`: тесты не пишут в живые проекты."""
    monkeypatch.setattr(store, '_ROOT_CACHE', None)
    monkeypatch.setenv(TOOL_RECIPE_DIR_ENV, str(tmp_path / '.recipe'))


def _recipe(recipe_id: str, fn: str = 'web_/web_shot.py:web_shot_capture') -> dict:
    """Годный рецепт с одним шагом — общий конструктор тестов записи."""
    return {'id': recipe_id, 'task': 'задача', 'phrases': [],
            'steps': [{'text': 'шаг', 'fn': fn}],
            'why': 'hidden_step', 'why_text': 'скрытый шаг', 'added': '2026-12-07'}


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
    assert tool_recipe_check(_recipe('рецепт-1')) == []

    problems = tool_recipe_check({'id': 'плохой и!', 'task': '', 'phrases': 'не список',
                                  'steps': [{'text': 'шаг', 'fn': 'без-двоеточия'}],
                                  'added': 'сегодня'})
    assert len(problems) >= 4  # id, task, phrases, шаг, added — каждое нарушение названо
    assert tool_recipe_check('не объект')  # не рецепт — ровно одна проблема


def test_check_requires_why_category_and_text():
    """`why` — одна из четырёх категорий, `why_text` — непустой текст; без них рецепт не годен."""
    base = {key: value for key, value in _recipe('рецепт-1').items() if key != 'added'}
    for why in ('context_choice', 'hidden_step', 'order', 'split'):
        assert tool_recipe_check({**base, 'why': why, 'why_text': 'чем-то полезен'}) == []
    assert tool_recipe_check({**base, 'why': 'потому-то', 'why_text': 'текст'})
    assert tool_recipe_check({key: value for key, value in base.items()
                              if key != 'why_text'})  # нет why_text — не годен
    assert tool_recipe_check({**base, 'why': 'hidden_step', 'why_text': '   '})


# ── запись в папку рецептов ──

def test_save_creates_folder_with_self_ignoring_gitignore(tmp_path):
    """Первое сохранение создаёт папку с `.gitignore` из `'*'` — папка не попадает в git сама."""
    path = tool_recipe_save(_recipe('рецепт-1'))
    assert path == tmp_path / '.recipe' / 'web_.jsonl'  # область — namespace первого шага
    assert json.loads(path.read_text(encoding='utf-8'))['id'] == 'рецепт-1'
    ignore = (tmp_path / '.recipe' / '.gitignore')
    assert ignore.read_text(encoding='utf-8') == '*\n'


def test_save_in_git_repo_leaves_status_clean(tmp_path, monkeypatch):
    """Сохранение в git-проекте: `.recipe/` в корню, `git status` чист — правки `.gitignore` нет."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(repo)

    path = tool_recipe_save(_recipe('рецепт-1'))
    assert path == repo / TOOL_RECIPE_FOLDER / 'web_.jsonl'
    assert _git(repo, 'status', '--porcelain') == ''  # папка игнорирует себя сама
    assert (repo / '.gitignore').exists() is False    # чужой .gitignore не создан


def test_save_rejects_duplicate_id(tmp_path):
    """Дубликат `id` в файле области — `ValueError` со ссылкой на файл; файл не меняется."""
    tool_recipe_save(_recipe('дубль'))
    with pytest.raises(ValueError) as exc:
        tool_recipe_save(_recipe('дубль'))
    assert 'дубль' in str(exc.value) and 'web_.jsonl' in str(exc.value)
    lines = (tmp_path / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(lines) == 1


def test_save_sequential_keeps_file_integrity(tmp_path):
    """Замок на файле области: последовательные записи разных сессий читаются все, порядок цел."""
    first = tool_recipe_save(_recipe('первый'))
    assert tool_recipe_save(_recipe('второй')) == first  # те же сессии — тот же файл области
    tool_recipe_save(_recipe('третий'))
    lines = [json.loads(line) for line in first.read_text(encoding='utf-8').splitlines()
             if line.strip()]
    assert [recipe['id'] for recipe in lines] == ['первый', 'второй', 'третий']


def test_save_appends_after_file_without_trailing_newline(tmp_path):
    """Файл, поправленный руками без перевода строки в конце, не склеивает записи."""
    path = tool_recipe_save(_recipe('a-first'))
    path.write_text(path.read_text(encoding='utf-8').rstrip('\n'), encoding='utf-8')
    tool_recipe_save(_recipe('a-second'))
    lines = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()
             if line.strip()]
    assert [recipe['id'] for recipe in lines] == ['a-first', 'a-second']


def test_save_rejects_unfit_recipe():
    """Негодный рецепт не доходит до диска: `ValueError` с перечнем нарушений."""
    with pytest.raises(ValueError):
        tool_recipe_save({'id': 'плохой и!', 'task': '', 'steps': []})# ── чтение ──

def test_load_tags_and_skips_bad_lines(tmp_path, capsys):
    """Битая строка и негодный рецепт — пропуск с `⚠` в stderr; у годных — `_root` и `_area`."""
    (tmp_path / '.recipe').mkdir(parents=True, exist_ok=True)
    (tmp_path / '.recipe' / 'web_.jsonl').write_text(
        json.dumps(_recipe('целый'), ensure_ascii=False) + '\n' +
        '{битая строка\n' +
        json.dumps({**_recipe('негодный'), 'why': 'потому-то'}, ensure_ascii=False) + '\n',
        encoding='utf-8')

    loaded = tool_recipe_load()
    assert [recipe['id'] for recipe in loaded] == ['целый']
    assert loaded[0]['_area'] == 'web_'
    assert loaded[0]['_root'] == str(tmp_path / '.recipe')  # обход: владелец — сама папка
    err = capsys.readouterr().err
    assert 'web_.jsonl:2' in err and 'потому-то' in err  # названы обе пропущенные строки


def test_load_reads_only_the_project_folder(tmp_path):
    """Старое размещение больше не читается: файлы вне папки рецептов не видны."""
    _write(tmp_path / 'proj' / 'tool_' / 'recipe' / 'data' / 'web_.jsonl',
           json.dumps(_recipe('из-старого-корня'), ensure_ascii=False) + '\n')
    assert tool_recipe_load() == []  # папка рецептов пуста — чужие каталоги не зовутся


def test_load_missing_folder_is_empty(tmp_path):
    """Папки рецептов нет — пустой список без предупреждений: это обычное состояние проекта."""
    assert tool_recipe_load() == []


# ── разбор корня проекта ──

def test_root_plain_repo_and_nested_dir(tmp_path, monkeypatch):
    """В git-репозитории корень — его toplevel; из вложенного каталога — тот же корень."""
    repo = tmp_path / 'repo'
    (repo / 'a' / 'b').mkdir(parents=True)
    _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)

    monkeypatch.chdir(repo)
    assert tool_recipe_root() == repo
    monkeypatch.chdir(repo / 'a' / 'b')
    monkeypatch.setattr(store, '_ROOT_CACHE', None)
    assert tool_recipe_root() == repo


def test_root_shared_with_linked_worktree(tmp_path, monkeypatch):
    """Linked worktree (агентские `<repo>/.claude/worktrees/…`) видит корень основного checkout-а."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _git(repo, 'commit', '-q', '--allow-empty', '-m', 'start')
    worktree = tmp_path / 'wt'
    _git(repo, 'worktree', 'add', '-q', str(worktree), 'HEAD')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(worktree)

    assert tool_recipe_root() == repo  # не toplevel worktree-я — папка рецептов одна на все сессии


def test_root_inside_submodule_is_superproject(tmp_path, monkeypatch):
    """Checkout сабмодля: корень — суперпроект, а не сабмодоль (`py_modules` в проекте)."""
    sub_src = tmp_path / 'sub-src'
    sub_src.mkdir()
    _git(sub_src, 'init', '-q')
    _git(sub_src, 'commit', '-q', '--allow-empty', '-m', 'start')
    super_ = tmp_path / 'super'
    super_.mkdir()
    _git(super_, 'init', '-q')
    _git(super_, 'commit', '-q', '--allow-empty', '-m', 'start')
    _git(super_, 'submodule', 'add', '-q', str(sub_src), 'sub')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(super_ / 'sub')

    assert tool_recipe_root() == super_


def test_root_worktree_of_submodule_is_superproject(tmp_path, monkeypatch):
    """Worktree сабмодля — те же общие рецепты: корень всё так же суперпроект."""
    sub_src = tmp_path / 'sub-src'
    sub_src.mkdir()
    _git(sub_src, 'init', '-q')
    _git(sub_src, 'commit', '-q', '--allow-empty', '-m', 'start')
    super_ = tmp_path / 'super'
    super_.mkdir()
    _git(super_, 'init', '-q')
    _git(super_, 'commit', '-q', '--allow-empty', '-m', 'start')
    _git(super_, 'submodule', 'add', '-q', str(sub_src), 'sub')
    worktree = tmp_path / 'wt-of-sub'
    _git(super_ / 'sub', 'worktree', 'add', '-q', str(worktree), 'HEAD')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(worktree)

    assert tool_recipe_root() == super_


def test_root_outside_git_is_cwd(tmp_path, monkeypatch):
    """Вне git корень — текущий каталог: рецепты живут и без репозитория."""
    plain = tmp_path / 'plain'
    plain.mkdir()
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(plain)
    assert tool_recipe_root() == plain


def test_root_resolved_once_and_cached(tmp_path, monkeypatch):
    """Разбор — один на процесс: смена cwd в середине запуска корень не меняет."""
    repo_a = tmp_path / 'a'
    repo_b = tmp_path / 'b'
    for repo in (repo_a, repo_b):
        repo.mkdir()
        _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)

    monkeypatch.chdir(repo_a)
    assert tool_recipe_root() == repo_a
    monkeypatch.chdir(repo_b)
    assert tool_recipe_root() == repo_a  # кэш процесса
    monkeypatch.setattr(store, '_ROOT_CACHE', None)
    assert tool_recipe_root() == repo_b  # новый процесс разобрал бы заново


def test_dir_env_override_skips_git(tmp_path, monkeypatch):
    """`TOOL_RECIPE_DIR` — абсолютный путь самой папки: ни git, ни `.recipe` не разбираются."""
    monkeypatch.setenv(TOOL_RECIPE_DIR_ENV, str(tmp_path / 'recetas'))
    assert tool_recipe_dir() == tmp_path / 'recetas'


def test_dir_without_env_is_folder_under_root(tmp_path, monkeypatch):
    """Без обхода папка — `<корень проекта>/.recipe/`."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(repo)
    assert tool_recipe_dir() == repo / TOOL_RECIPE_FOLDER


# ── детали реализации ──

def _git(cwd: Path, *args: str) -> str:
    """Одна команда git с нейтральными настройками; осечка — падение теста со stderr."""
    done = subprocess.run(['git', '-c', 'user.email=test@test', '-c', 'user.name=test',
                           '-c', 'commit.gpgsign=false', '-c', 'init.defaultBranch=main',
                           '-c', 'protocol.file.allow=always', *args],
                          cwd=str(cwd), capture_output=True, text=True)
    assert done.returncode == 0, f'git {" ".join(args)}: {done.stderr}'
    return done.stdout.strip()


def _write(path: Path, text: str) -> None:
    """Записать файл, создав родителей; отступы трёхстрочника сняты."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip('\n'), encoding='utf-8')
