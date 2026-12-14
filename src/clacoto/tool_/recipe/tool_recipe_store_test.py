"""Tests of the recipe store: root parsing, fields, writing to `.recipe/`, the lock and reading.

Root parsing is checked on live git repositories in temporary directories: an ordinary checkout,
a linked worktree (agent worktrees see the same root), a submodule checkout (the root is the
superproject) and a directory outside git. Storage: a save creates the `.recipe/` folder with a
self-ignoring `.gitignore` (git status stays clean), a duplicate `id` is rejected, sequential
writes keep the file integrity, the `TOOL_RECIPE_DIR` override sets the folder directly.
"""
import json
import subprocess
import textwrap
from pathlib import Path

import pytest

import clacoto.tool_.recipe.tool_recipe_store as store
from clacoto.tool_.recipe.tool_recipe_store import (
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
    """The root cache is clean, storage is via the `TOOL_RECIPE_DIR` override: the tests do not write into live projects."""
    monkeypatch.setattr(store, '_ROOT_CACHE', None)
    monkeypatch.setenv(TOOL_RECIPE_DIR_ENV, str(tmp_path / '.recipe'))


def _recipe(recipe_id: str, fn: str = 'web_/web_shot.py:web_shot_capture') -> dict:
    """A fit recipe with one step — the common constructor of the write tests."""
    return {'id': recipe_id, 'task': 'задача', 'phrases': [],
            'steps': [{'text': 'шаг', 'fn': fn}],
            'why': 'hidden_step', 'why_text': 'скрытый шаг', 'added': '2026-12-07'}


def test_split_fn_parses_where_and_name():
    """A step reference parses into a path and a name; a broken reference — None."""
    assert tool_recipe_split_fn('web_/web_shot.py:web_shot_capture') == \
        ('web_/web_shot.py', 'web_shot_capture')
    assert tool_recipe_split_fn('tool_find.py:tool_find') == ('tool_find.py', 'tool_find')
    assert tool_recipe_split_fn('без двоеточия') is None
    assert tool_recipe_split_fn('файл.py:1начало') is None  # the name starts with a digit


def test_area_is_first_step_namespace():
    """The area is the first step's namespace directory; a root file — the file name without the extension."""
    assert tool_recipe_area([{'text': 'a', 'fn': 'web_/web_shot.py:fn'}]) == 'web_'
    assert tool_recipe_area([{'text': 'a', 'fn': 'deep/nested/x_/a.py:fn'}]) == 'deep'
    assert tool_recipe_area([{'text': 'a', 'fn': 'tool_find.py:tool_find'}]) == 'tool_find'
    assert tool_recipe_area([]) == ''       # no steps — no area (save will substitute its own)
    assert tool_recipe_area([{'text': 'a', 'fn': 'битая-ссылка'}]) == ''  # fn does not parse


def test_check_accepts_good_and_lists_problems():
    """A fit recipe — an empty list of violations; broken fields — a reason for each."""
    assert tool_recipe_check(_recipe('рецепт-1')) == []

    problems = tool_recipe_check({'id': 'плохой и!', 'task': '', 'phrases': 'не список',
                                  'steps': [{'text': 'шаг', 'fn': 'без-двоеточия'}],
                                  'added': 'сегодня'})
    assert len(problems) >= 4  # id, task, phrases, step, added — every violation named
    assert tool_recipe_check('не объект')  # not a recipe — exactly one problem


def test_check_requires_why_category_and_text():
    """`why` is one of four categories, `why_text` a non-empty text; without them the recipe is unfit."""
    base = {key: value for key, value in _recipe('рецепт-1').items() if key != 'added'}
    for why in ('context_choice', 'hidden_step', 'order', 'split'):
        assert tool_recipe_check({**base, 'why': why, 'why_text': 'чем-то полезен'}) == []
    assert tool_recipe_check({**base, 'why': 'потому-то', 'why_text': 'текст'})
    assert tool_recipe_check({key: value for key, value in base.items()
                              if key != 'why_text'})  # no why_text — unfit
    assert tool_recipe_check({**base, 'why': 'hidden_step', 'why_text': '   '})


# ── writing to the recipe folder ──

def test_save_creates_folder_with_self_ignoring_gitignore(tmp_path):
    """The first save creates a folder with a `.gitignore` of `'*'` — the folder does not enter git itself."""
    path = tool_recipe_save(_recipe('рецепт-1'))
    assert path == tmp_path / '.recipe' / 'web_.jsonl'  # the area is the first step's namespace
    assert json.loads(path.read_text(encoding='utf-8'))['id'] == 'рецепт-1'
    ignore = (tmp_path / '.recipe' / '.gitignore')
    assert ignore.read_text(encoding='utf-8') == '*\n'


def test_save_in_git_repo_leaves_status_clean(tmp_path, monkeypatch):
    """A save in a git project: `.recipe/` at the root, `git status` clean — no `.gitignore` edit."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(repo)

    path = tool_recipe_save(_recipe('рецепт-1'))
    assert path == repo / TOOL_RECIPE_FOLDER / 'web_.jsonl'
    assert _git(repo, 'status', '--porcelain') == ''  # the folder ignores itself
    assert (repo / '.gitignore').exists() is False    # a foreign .gitignore is not created


def test_save_rejects_duplicate_id(tmp_path):
    """A duplicate `id` in the area file — a `ValueError` referencing the file; the file does not change."""
    tool_recipe_save(_recipe('дубль'))
    with pytest.raises(ValueError) as exc:
        tool_recipe_save(_recipe('дубль'))
    assert 'дубль' in str(exc.value) and 'web_.jsonl' in str(exc.value)
    lines = (tmp_path / '.recipe' / 'web_.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(lines) == 1


def test_save_sequential_keeps_file_integrity(tmp_path):
    """A lock on the area file: sequential writes of different sessions all read, the order intact."""
    first = tool_recipe_save(_recipe('первый'))
    assert tool_recipe_save(_recipe('второй')) == first  # the same sessions — the same area file
    tool_recipe_save(_recipe('третий'))
    lines = [json.loads(line) for line in first.read_text(encoding='utf-8').splitlines()
             if line.strip()]
    assert [recipe['id'] for recipe in lines] == ['первый', 'второй', 'третий']


def test_save_appends_after_file_without_trailing_newline(tmp_path):
    """A file edited by hand without a trailing newline does not glue records."""
    path = tool_recipe_save(_recipe('a-first'))
    path.write_text(path.read_text(encoding='utf-8').rstrip('\n'), encoding='utf-8')
    tool_recipe_save(_recipe('a-second'))
    lines = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()
             if line.strip()]
    assert [recipe['id'] for recipe in lines] == ['a-first', 'a-second']


def test_save_rejects_unfit_recipe():
    """An unfit recipe does not reach the disk: a `ValueError` with the list of violations."""
    with pytest.raises(ValueError):
        tool_recipe_save({'id': 'плохой и!', 'task': '', 'steps': []})# ── reading ──

def test_load_tags_and_skips_bad_lines(tmp_path, capsys):
    """A broken line and an unfit recipe — skipped with `⚠` in stderr; the fit ones get `_root` and `_area`."""
    (tmp_path / '.recipe').mkdir(parents=True, exist_ok=True)
    (tmp_path / '.recipe' / 'web_.jsonl').write_text(
        json.dumps(_recipe('целый'), ensure_ascii=False) + '\n' +
        '{битая строка\n' +
        json.dumps({**_recipe('негодный'), 'why': 'потому-то'}, ensure_ascii=False) + '\n',
        encoding='utf-8')

    loaded = tool_recipe_load()
    assert [recipe['id'] for recipe in loaded] == ['целый']
    assert loaded[0]['_area'] == 'web_'
    assert loaded[0]['_root'] == str(tmp_path / '.recipe')  # override: the owner is the folder itself
    err = capsys.readouterr().err
    assert 'web_.jsonl:2' in err and 'потому-то' in err  # both skipped lines are named


def test_load_reads_only_the_project_folder(tmp_path):
    """The old placement is no longer read: files outside the recipe folder are not visible."""
    _write(tmp_path / 'proj' / 'tool_' / 'recipe' / 'data' / 'web_.jsonl',
           json.dumps(_recipe('из-старого-корня'), ensure_ascii=False) + '\n')
    assert tool_recipe_load() == []  # the recipe folder is empty — foreign directories are not called


def test_load_missing_folder_is_empty(tmp_path):
    """No recipe folder — an empty list without warnings: this is a project's ordinary state."""
    assert tool_recipe_load() == []


# ── parsing the project root ──

def test_root_plain_repo_and_nested_dir(tmp_path, monkeypatch):
    """In a git repository the root is its toplevel; from a nested directory — the same root."""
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
    """A linked worktree (the agent `<repo>/.claude/worktrees/…`) sees the main checkout's root."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _git(repo, 'commit', '-q', '--allow-empty', '-m', 'start')
    worktree = tmp_path / 'wt'
    _git(repo, 'worktree', 'add', '-q', str(worktree), 'HEAD')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(worktree)

    assert tool_recipe_root() == repo  # not the worktree's toplevel — one recipe folder for all sessions


def test_root_inside_submodule_is_superproject(tmp_path, monkeypatch):
    """A submodule checkout: the root is the superproject, not the submodule (`clacoto` in a project)."""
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
    """A submodule worktree — the same shared recipes: the root is still the superproject."""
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
    """Outside git the root is the current directory: recipes live without a repository too."""
    plain = tmp_path / 'plain'
    plain.mkdir()
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(plain)
    assert tool_recipe_root() == plain


def test_root_resolved_once_and_cached(tmp_path, monkeypatch):
    """Parsing is once per process: a cwd change mid-run does not change the root."""
    repo_a = tmp_path / 'a'
    repo_b = tmp_path / 'b'
    for repo in (repo_a, repo_b):
        repo.mkdir()
        _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)

    monkeypatch.chdir(repo_a)
    assert tool_recipe_root() == repo_a
    monkeypatch.chdir(repo_b)
    assert tool_recipe_root() == repo_a  # the process cache
    monkeypatch.setattr(store, '_ROOT_CACHE', None)
    assert tool_recipe_root() == repo_b  # a new process would parse anew


def test_dir_env_override_skips_git(tmp_path, monkeypatch):
    """`TOOL_RECIPE_DIR` is the absolute path of the folder itself: neither git nor `.recipe` is parsed."""
    monkeypatch.setenv(TOOL_RECIPE_DIR_ENV, str(tmp_path / 'recetas'))
    assert tool_recipe_dir() == tmp_path / 'recetas'


def test_dir_without_env_is_folder_under_root(tmp_path, monkeypatch):
    """Without the override the folder is `<project root>/.recipe/`."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(repo)
    assert tool_recipe_dir() == repo / TOOL_RECIPE_FOLDER


# ── implementation details ──

def _git(cwd: Path, *args: str) -> str:
    """One git command with neutral settings; a misfire — the test fails with stderr."""
    done = subprocess.run(['git', '-c', 'user.email=test@test', '-c', 'user.name=test',
                           '-c', 'commit.gpgsign=false', '-c', 'init.defaultBranch=main',
                           '-c', 'protocol.file.allow=always', *args],
                          cwd=str(cwd), capture_output=True, text=True)
    assert done.returncode == 0, f'git {" ".join(args)}: {done.stderr}'
    return done.stdout.strip()


def _write(path: Path, text: str) -> None:
    """Write a file, creating the parents; the triple-quote indentation is stripped."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip('\n'), encoding='utf-8')
