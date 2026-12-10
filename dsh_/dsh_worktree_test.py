"""`dsh_worktree`: land сливает работу туда, откуда карточка, drop снимает копию.

git здесь настоящий, в `tmp_path`: слияние и съём копии на подставном subprocess не
проверяются — разойдутся именно те места, где git говорит одно, а код ждёт другого
(конфликт, автостэш, подмодуль, репозиторий, сам живущий в `git worktree`). База копии
проверяется на checkout'е с bare-remote: дефолтная ветка origin, названный ref, `HEAD`
и мёртвый remote — каждая строка с настоящим git, без сети.
"""
import os
import subprocess
import threading

import pytest

from dsh_ import dsh_worktree
from dsh_.dsh_worktree import DshWorktreeError, dsh_worktree_diff, dsh_worktree_dirt, dsh_worktree_drop, \
    dsh_worktree_identity, dsh_worktree_land, dsh_worktree_merged, dsh_worktree_new, dsh_worktree_snapshot


def _git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], check=True, capture_output=True, text=True).stdout


def _rc(cwd, *args) -> int:
    return subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True).returncode


@pytest.fixture
def git_identity(monkeypatch):
    """git коммитит сам — и в заготовке репозитория, и внутри `dsh_worktree_land`."""
    for key, value in {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                       'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}.items():
        monkeypatch.setenv(key, value)


def _repo(tmp_path) -> 'os.PathLike':
    """Репозиторий с двумя файлами: `f.txt` правит субагент, `keep.txt` — владелец копии."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'master')
    _git(repo, 'commit', '-q', '--allow-empty', '-m', 'init')
    (repo / 'f.txt').write_text('A\n')
    (repo / 'keep.txt').write_text('base\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'base')
    return repo


def _copy(repo, name: str) -> str:
    return dsh_worktree_new(str(repo), name)['path']


def _submoduled(tmp_path, name: str) -> str:
    """Копия репозитория с подмодулем `subm`, в котором побывало `submodule update --init`."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'master')
    _git(repo, 'commit', '-q', '--allow-empty', '-m', 'init')
    sub = tmp_path / 'sub'
    sub.mkdir()
    _git(sub, 'init', '-q', '-b', 'master')
    (sub / 's.txt').write_text('s\n')
    _git(sub, 'add', '-A')
    _git(sub, 'commit', '-q', '-m', 'подмодуль')
    _git(repo, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(sub), 'subm')
    _git(repo, 'commit', '-q', '-m', 'подмодуль')
    copy = _copy(repo, name)
    _git(copy, '-c', 'protocol.file.allow=always', 'submodule', 'update', '--init', '-q')
    return copy


def _secondary(tmp_path, branch: str = 'task/CORE-1') -> tuple:
    """Главная копия репозитория на `mainline` и вторая копия (`git worktree`) на своей ветке.

    Так живёт боевой репозиторий: карточку заводят из второстепенной копии (задача на свою
    ветку), а `--git-common-dir` указывает на главную — по ней `land` и уезжал не туда.
    """
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'mainline')
    _git(repo, 'commit', '-q', '--allow-empty', '-m', 'init')
    (repo / 'f.txt').write_text('A\n')
    (repo / 'keep.txt').write_text('base\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'base')
    other = tmp_path / 'secondary'
    _git(repo, 'worktree', 'add', '-q', '-b', branch, str(other))
    return repo, other


def test_land_skips_outward_links_and_merges(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'master')
    _git(repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'init')
    outside = tmp_path / 'host-venv'
    outside.mkdir()
    tree = dsh_worktree_new(str(repo), 'правка')
    copy = tree['path']
    (open(os.path.join(copy, 'work.txt'), 'w')).write('работа\n')
    os.symlink(outside, os.path.join(copy, '.venv'))                  # хостовая ссылка — не работа
    os.symlink('work.txt', os.path.join(copy, 'inner-link'))          # ссылка внутрь — работа
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    old = os.environ.copy()
    os.environ.update(env)
    try:
        dsh_worktree_land(copy, 'работа субагента')
    finally:
        os.environ.clear()
        os.environ.update(old)
    files = _git(repo, 'ls-files').split()
    assert 'work.txt' in files and 'inner-link' in files
    assert '.venv' not in files
    assert not os.path.exists(copy)


def test_land_refuses_main_copy_and_empty_path(tmp_path):
    """Основная копия (ветка не `dsh/…`) и пустой путь — отказ до любого git, меняющего дерево."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'master')
    _git(repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'init')
    (repo / 'dirty.txt').write_text('чужая правка\n')
    with pytest.raises(DshWorktreeError, match='не копия субагента'):
        dsh_worktree_land(str(repo), 'работа')
    with pytest.raises(DshWorktreeError, match='сливать нечего'):
        dsh_worktree_land('', 'работа')
    assert _git(repo, 'status', '--porcelain').strip() == '?? dirty.txt'


def test_land_keeps_owner_dirty_files_and_deletes_branch(tmp_path, git_identity):
    """Чужой незакоммиченный файл — не часть работы: land его не трогает, ветку удаляет."""
    repo = _repo(tmp_path)
    copy = _copy(repo, 'грязная основная')
    (repo / 'keep.txt').write_text('правка владельца\n')              # чужое, к работе не относится
    open(os.path.join(copy, 'f.txt'), 'w').write('B\n')

    result = dsh_worktree_land(copy, 'работа субагента')

    assert (repo / 'keep.txt').read_text() == 'правка владельца\n'    # цела в дереве
    assert 'keep.txt' not in _git(repo, 'show', '--name-only', '--format=', 'HEAD').split()  # и в слитое
    assert 'B' in (repo / 'f.txt').read_text()                        # работа на месте
    assert not _git(repo, 'stash', 'list').strip()                    # автостэш разобран, хвостов нет
    assert result['merged'] == _git(repo, 'rev-parse', '--short', 'HEAD').strip()
    assert not os.path.isdir(copy) and not _git(repo, 'branch', '--list', 'dsh/*').strip()


def test_land_conflict_names_files_and_restores_main_copy(tmp_path, git_identity):
    """Конфликт слияния: отказ поимённо, в основной копии — прежний HEAD и прежняя грязь."""
    repo = _repo(tmp_path)
    copy = _copy(repo, 'конфликт')
    open(os.path.join(copy, 'f.txt'), 'w').write('B\n')               # работу коммитит сам land
    (repo / 'f.txt').write_text('MAIN\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'правку в основную')
    head = _git(repo, 'rev-parse', 'HEAD').strip()
    (repo / 'keep.txt').write_text('правка владельца\n')              # её конфликт не касается

    with pytest.raises(DshWorktreeError) as bad:
        dsh_worktree_land(copy, 'работа субагента')

    assert 'f.txt' in str(bad.value) and 'CONFLICT' in str(bad.value).upper()   # файлы и причина
    assert _git(repo, 'rev-parse', 'HEAD').strip() == head             # HEAD не двинулся
    assert (repo / 'keep.txt').read_text() == 'правка владельца\n'     # автостэш вернулся в дерево
    assert _rc(repo, 'rev-parse', '-q', '--verify', 'MERGE_HEAD') != 0  # слияние откачено
    assert os.path.isdir(copy) and _git(repo, 'branch', '--list', 'dsh/*').strip()


def test_land_conflict_of_untracked_file_names_it(tmp_path, git_identity):
    """Файл ветки лежит в основной копии неотслеженным: git отказывает — имя обязано быть в ответе."""
    repo = _repo(tmp_path)
    copy = _copy(repo, 'неотслеженный')
    open(os.path.join(copy, 'new.txt'), 'w').write('работа\n')
    (repo / 'new.txt').write_text('моё\n')                             # тот же путь, но не в git

    with pytest.raises(DshWorktreeError) as bad:
        dsh_worktree_land(copy, 'работа субагента')

    assert 'new.txt' in str(bad.value)                                 # git пишет его в stderr
    assert (repo / 'new.txt').read_text() == 'моё\n'                   # ничто не перезаписано
    assert os.path.isdir(copy)


def test_land_keeps_owner_changes_when_autostash_conflicts(tmp_path, git_identity):
    """Слияние прошло, но правка владельца поверх него не легла: ничего не потеряно, всё откачено."""
    repo = _repo(tmp_path)
    copy = _copy(repo, 'автостэш')
    open(os.path.join(copy, 'keep.txt'), 'w').write('работа субагента\n')
    head = _git(repo, 'rev-parse', 'HEAD').strip()
    (repo / 'keep.txt').write_text('правка владельца\n')

    with pytest.raises(DshWorktreeError) as bad:
        dsh_worktree_land(copy, 'работа субагента')

    assert 'keep.txt' in str(bad.value)
    assert _git(repo, 'rev-parse', 'HEAD').strip() == head             # слитое откачено
    assert (repo / 'keep.txt').read_text() == 'правка владельца\n'      # правка вернулась в дерево
    assert not _git(repo, 'stash', 'list').strip()                      # и не осталась в засолке
    assert os.path.isdir(copy)


def test_land_merges_into_the_secondary_copy_it_came_from(tmp_path, git_identity):
    """Карточка вышла из второстепенной копии — слить работу в неё, главную не трогать."""
    repo, other = _secondary(tmp_path)
    tree = dsh_worktree_new(str(other), 'правка')
    copy = tree['path']
    assert tree['root'] == str(other) and tree['origin_branch'] == 'task/CORE-1'   # родная копия и ветка
    assert copy.startswith(str(other))                                              # копия — внутри неё
    main_head = _git(repo, 'rev-parse', 'HEAD').strip()
    open(os.path.join(copy, 'f.txt'), 'w').write('B\n')

    result = dsh_worktree_land(copy, 'работа субагента')

    assert 'B' in (other / 'f.txt').read_text()                             # работа ушла к своим
    assert len(_git(other, 'rev-list', '--parents', '-n', '1', 'HEAD').split()) == 2 + 1  # коммит слияния
    assert _git(other, 'rev-parse', '--abbrev-ref', 'HEAD').strip() == 'task/CORE-1'      # та же ветка
    assert result['merged'] == _git(other, 'rev-parse', '--short', 'HEAD').strip()
    assert (repo / 'f.txt').read_text() == 'A\n'                            # главная — нетронута
    assert _git(repo, 'rev-parse', 'HEAD').strip() == main_head
    assert not os.path.isdir(copy) and not _git(repo, 'branch', '--list', 'dsh/*').strip()


def test_land_refuses_when_target_moved_to_another_branch(tmp_path, git_identity):
    """Целевая копия за время работы уехала на другую ветку: отказ, а не слияние не туда."""
    repo, other = _secondary(tmp_path)
    copy = dsh_worktree_new(str(other), 'правка')['path']
    open(os.path.join(copy, 'f.txt'), 'w').write('B\n')
    _git(other, 'checkout', '-q', '-b', 'task/DRIFT')

    with pytest.raises(DshWorktreeError) as bad:
        dsh_worktree_land(copy, 'работа субагента')

    assert 'task/CORE-1' in str(bad.value) and 'task/DRIFT' in str(bad.value)   # названы обе
    assert 'B' not in (other / 'f.txt').read_text() and 'B' not in (repo / 'f.txt').read_text()
    assert os.path.isdir(copy) and _git(repo, 'branch', '--list', 'dsh/*').strip()   # всё ждёт разбора


def test_land_refuses_dirty_target_on_landing_files(tmp_path, git_identity):
    """Чужая незакоммиченная правка — ровно на тот файл, что принёс бы land: отказ до слияния."""
    repo, other = _secondary(tmp_path)
    copy = dsh_worktree_new(str(other), 'правка')['path']
    open(os.path.join(copy, 'f.txt'), 'w').write('B\n')
    (other / 'f.txt').write_text('правка владельца\n')                    # тот же путь в дереве цели
    head = _git(other, 'rev-parse', 'HEAD').strip()

    with pytest.raises(DshWorktreeError) as bad:
        dsh_worktree_land(copy, 'работа субагента')

    assert 'f.txt' in str(bad.value)
    assert _git(other, 'rev-parse', 'HEAD').strip() == head                # ни одного коммита в цель
    assert (other / 'f.txt').read_text() == 'правка владельца\n'           # чужое цело
    assert os.path.isdir(copy)


def test_land_secondary_keeps_owner_other_files(tmp_path, git_identity):
    """Грязь второстепенной копии вне файлов работы — не помеха: `--autostash` её возвращает."""
    repo, other = _secondary(tmp_path)
    copy = dsh_worktree_new(str(other), 'правка')['path']
    open(os.path.join(copy, 'f.txt'), 'w').write('B\n')
    (other / 'keep.txt').write_text('правка владельца\n')

    dsh_worktree_land(copy, 'работа субагента')

    assert (other / 'keep.txt').read_text() == 'правка владельца\n'
    assert 'B' in (other / 'f.txt').read_text()
    assert not _git(other, 'stash', 'list').strip()                       # хвостов не осталось
    assert (repo / 'f.txt').read_text() == 'A\n'


def test_diff_of_secondary_copy_ignores_other_worktrees(tmp_path, git_identity):
    """База diff — ветка родной копии, а не главной: чужие коммиты не считаются работой карточки."""
    repo, other = _secondary(tmp_path)
    (other / 'own.txt').write_text('работа самой копии\n')
    _git(other, 'add', '-A')
    _git(other, 'commit', '-q', '-m', 'коммит второстепенной копии')
    (repo / 'late.txt').write_text('позже в главной\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'коммит главной копии')
    copy = dsh_worktree_new(str(other), 'правка')['path']

    assert dsh_worktree_diff(copy) == 'изменений нет'                     # своей работы ещё нет
    assert dsh_worktree_merged(copy) is False                             # и слить нечего


def test_drop_removes_clean_copy_with_submodule(tmp_path, git_identity):
    """Копия с подмодулем: git не отдаёт её без `--force`, а правок в ней нет — снимаем."""
    copy = _submoduled(tmp_path, 'подмодуль')

    assert dsh_worktree_dirt(copy) == []                               # это не незакоммиченная работа
    dsh_worktree_drop(copy)
    assert not os.path.isdir(copy)


def test_drop_refuses_copy_with_moved_submodule_pointer(tmp_path, git_identity):
    """Коммит внутри подмодуля — работа, хотя в копии видна одна строка ` M subm`: без force не снять."""
    copy = _submoduled(tmp_path, 'указатель')
    _git(os.path.join(copy, 'subm'), 'commit', '-q', '--allow-empty', '-m', 'указатель уехал')
    assert 'subm' in _git(copy, 'status', '--porcelain').split()   # git не говорит, что это работа

    assert dsh_worktree_dirt(copy) == ['subm']
    with pytest.raises(DshWorktreeError, match='subm'):
        dsh_worktree_drop(copy)
    assert os.path.isdir(copy)


def test_drop_refuses_copy_dirty_inside_submodule(tmp_path, git_identity):
    """Правка внутри подмодуля — настоящая работа: без force копия не снимается, файл назван."""
    copy = _submoduled(tmp_path, 'грязный подмодуль')
    open(os.path.join(copy, 'subm', 'работа.txt'), 'w').write('работа\n')

    assert dsh_worktree_dirt(copy) == ['subm/работа.txt']
    with pytest.raises(DshWorktreeError, match='subm/работа.txt'):
        dsh_worktree_drop(copy)
    assert os.path.isdir(copy)
    dsh_worktree_drop(copy, force=True)
    assert not os.path.isdir(copy)


# ── надзор: снимок проекта «до круга» (ретроспектива 12.05) ──

def test_snapshot_shows_head_and_dirt(tmp_path, git_identity):
    """Чистый снимок — HEAD и пустой porcelain; круг сдвинул HEAD или правит файл — видно в снимке после."""
    repo = _repo(tmp_path)
    snap = dsh_worktree_snapshot(str(repo))
    assert snap['path'] == os.path.realpath(str(repo))
    assert snap['head'] == _git(repo, 'rev-parse', '--short', 'HEAD').strip()
    assert snap['dirty'] == ''
    (repo / 'f.txt').write_text('B\n')
    assert dsh_worktree_snapshot(str(repo))['dirty'] != snap['dirty']   # самовольная правка видна
    _git(repo, 'commit', '-q', '-am', 'правлю без спроса')
    assert dsh_worktree_snapshot(str(repo))['head'] != snap['head']     # и сдвиг HEAD виден


def test_snapshot_outside_repo_is_empty(tmp_path):
    """Вне git-репозитория сравнивать нечего: пустой dict, git не зовём."""
    assert dsh_worktree_snapshot('') == {}
    assert dsh_worktree_snapshot(str(tmp_path)) == {}


# ── база: откуда растёт ветка копии ──

def _remoted(tmp_path) -> tuple:
    """Чек-аут на чужой фичевой ветке: bare-remote `origin` с дефолтной веткой `master`.

    Так живёт боевой checkout 08.12: он стоит на фичевой ветке, а карточке нужна дефолтная
    ветка удалённого — копия обязана расти от неё, а не от застался-на-ней HEAD.
    """
    repo = _repo(tmp_path)
    bare = tmp_path / 'bare.git'
    _git(tmp_path, 'init', '-q', '--bare', str(bare))
    _git(bare, 'symbolic-ref', 'HEAD', 'refs/heads/master')   # дефолтная ветка bare — master
    _git(repo, 'remote', 'add', 'origin', str(bare))
    _git(repo, 'push', '-q', '-u', 'origin', 'master')
    _git(repo, 'checkout', '-q', '-b', 'feature/unrelated')
    (repo / 'feature.txt').write_text('feature\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'фичевая работа')
    return repo, bare


def test_new_default_base_is_remote_default_not_checkout_branch(tmp_path, git_identity):
    """Без `base`: ветка копии растёт от дефолтной ветки origin, а не от ветки checkout'а."""
    repo, bare = _remoted(tmp_path)
    remote_head = _git(repo, 'rev-parse', 'origin/master').strip()

    tree = dsh_worktree_new(str(repo), 'правка')

    assert tree['base_ref'] == 'origin/master'                # удалённая дефолтная, не фичевая
    assert tree['origin_branch'] == 'feature/unrelated'       # ветка checkout'а — рядом, для справки
    assert tree['base_warn'] == ''
    assert tree['base'] == f"origin/master @ {_git(repo, 'rev-parse', '--short', 'origin/master').strip()}"
    assert _git(tree['path'], 'rev-parse', 'HEAD').strip() == remote_head   # копия — с неё
    assert _git(tree['path'], 'rev-parse', '--abbrev-ref', 'HEAD').strip() == tree['branch']
    assert not os.path.exists(os.path.join(tree['path'], 'feature.txt'))   # фичи checkout'а в копии нет
    assert os.path.exists(os.path.join(tree['path'], 'f.txt'))


def test_new_default_base_follows_origin_head_of_a_clone(tmp_path, git_identity):
    """Clone знает `refs/remotes/origin/HEAD`: база берётся из него, а не из угаданной ветки."""
    repo, bare = _remoted(tmp_path)
    clone = tmp_path / 'clone'
    _git(tmp_path, 'clone', '-q', str(bare), str(clone))
    _git(clone, 'checkout', '-q', '-b', 'side')               # clone стоит на своей ветке
    _git(clone, 'commit', '-q', '--allow-empty', '-m', 'своя работа')

    tree = dsh_worktree_new(str(clone), 'правка')

    assert tree['base_ref'] == 'origin/master'                # symbolic-ref origin/HEAD
    assert tree['origin_branch'] == 'side'


def test_new_explicit_base_ref_and_refusal(tmp_path, git_identity):
    """`base=REF`: копия растёт от названного ref; ref, которого нет, — отказ, а не тихая подмена."""
    repo, bare = _remoted(tmp_path)
    _git(repo, 'tag', 'v1', 'origin/master')

    tree = dsh_worktree_new(str(repo), 'правка', base='v1')

    assert tree['base_ref'] == 'v1'
    assert tree['base'] == f"v1 @ {_git(repo, 'rev-parse', '--short', 'v1').strip()}"
    assert _git(tree['path'], 'rev-parse', 'HEAD').strip() == _git(repo, 'rev-parse', 'v1').strip()

    with pytest.raises(DshWorktreeError, match='no-such-ref'):
        dsh_worktree_new(str(repo), 'правка', base='no-such-ref')


def test_new_base_head_keeps_checkout_behaviour(tmp_path, git_identity):
    """`base=HEAD` — старое поведение: ветка копии растёт от HEAD checkout'а, fetch не нужен."""
    repo, bare = _remoted(tmp_path)

    tree = dsh_worktree_new(str(repo), 'правка', base='HEAD')

    assert tree['base_ref'] == 'feature/unrelated'            # HEAD checkout'а — фичевая ветка
    assert tree['base_warn'] == ''
    assert os.path.exists(os.path.join(tree['path'], 'feature.txt'))   # фичи в копии есть


def test_new_fetch_failure_warns_and_falls_back(tmp_path, git_identity):
    """Мёртвый remote: fetch не удался — задача не падает, копия растёт от HEAD checkout'а, warn сказано."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-q', '-b', 'feature/unrelated')
    (repo / 'feature.txt').write_text('feature\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'фичевая работа')
    _git(repo, 'remote', 'add', 'origin', str(tmp_path / 'нет-такого.git'))

    tree = dsh_worktree_new(str(repo), 'правка')

    assert tree['base_ref'] == 'feature/unrelated'            # откат на локальную ссылку (HEAD)
    assert 'fetch' in tree['base_warn']                       # но сказали вслух
    assert os.path.isdir(tree['path'])


def test_new_without_remote_grows_from_current_head(tmp_path, git_identity):
    """Репозиторий без remote: fetchать нечего, копия растёт от HEAD checkout'а, без предупреждения."""
    repo = _repo(tmp_path)

    tree = dsh_worktree_new(str(repo), 'правка')

    assert tree['base_ref'] == 'master'
    assert tree['base_warn'] == ''
    assert tree['base'].startswith('master @ ')


def test_land_of_remote_based_copy_merges_into_checkout_branch(tmp_path, git_identity):
    """Копия от `origin/master` — land всё равно сливает в ветку checkout'а, откуда карточка."""
    repo, bare = _remoted(tmp_path)
    copy = dsh_worktree_new(str(repo), 'правка')['path']
    with open(os.path.join(copy, 'f.txt'), 'w') as handle:
        handle.write('B\n')

    dsh_worktree_land(copy, 'работа субагента')

    assert 'B' in (repo / 'f.txt').read_text()                # работа доехала до checkout'а
    assert _git(repo, 'rev-parse', '--abbrev-ref', 'HEAD').strip() == 'feature/unrelated'
    assert not os.path.isdir(copy)                            # копия убрана, ветка осталась


# ── личность автора копии (коммит под владельцем репозитория, а не машины) ──

def _owned(tmp_path, monkeypatch):
    """Репозиторий со своей личностью в локальном конфиге; чужой global не мешает."""
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.setenv('GIT_CONFIG_SYSTEM', os.devnull)
    repo = _repo(tmp_path)
    _git(repo, 'config', 'user.name', 'vskuba')
    _git(repo, 'config', 'user.email', 'vskuba@protonixltd.com')
    return repo


def test_new_carries_source_identity_into_env(tmp_path, git_identity, monkeypatch):
    """`new` отдаёт личность исходной копии репозитория четырьмя GIT_*-переменными:
    ими коммит агента ляжет на владельца репозитория, а не на пользователя машины харнесса."""
    repo = _owned(tmp_path, monkeypatch)

    tree = dsh_worktree_new(str(repo), 'личность')

    assert tree['identity'] == {'GIT_AUTHOR_NAME': 'vskuba', 'GIT_AUTHOR_EMAIL': 'vskuba@protonixltd.com',
                                'GIT_COMMITTER_NAME': 'vskuba', 'GIT_COMMITTER_EMAIL': 'vskuba@protonixltd.com'}
    assert tree['identity_warn'] == ''


def test_identity_beats_wrong_agent_env_in_copy_commit(tmp_path, git_identity, monkeypatch):
    """Env перебивает окружение процесса: коммит в копии — под владельцем репозитория,
    даже когда процесс агента напичкан чужими GIT_* (так и было: 'vasyl <vasyl@example.com>')."""
    repo = _owned(tmp_path, monkeypatch)
    tree = dsh_worktree_new(str(repo), 'личность')
    with open(os.path.join(tree['path'], 'f.txt'), 'w') as handle:
        handle.write('B\n')
    env = {**os.environ, **tree['identity']}
    subprocess.run(['git', '-C', tree['path'], 'add', '-A'], check=True, capture_output=True)
    subprocess.run(['git', '-C', tree['path'], 'commit', '-q', '-m', 'работа'], check=True,
                   capture_output=True, env=env)

    assert _git(tree['path'], 'log', '-1', '--format=%an <%ae>').strip() == 'vskuba <vskuba@protonixltd.com>'


def test_land_commits_and_merges_under_owner(tmp_path, git_identity, monkeypatch):
    """Коммит работы и слияние land'а — под личностью репозитория: процессные чужие GIT_*
    (fixture ставит 't') перебиваются, а не дополняются."""
    repo = _owned(tmp_path, monkeypatch)
    copy = dsh_worktree_new(str(repo), 'правка')['path']
    with open(os.path.join(copy, 'f.txt'), 'w') as handle:
        handle.write('B\n')

    dsh_worktree_land(copy, 'работа субагента')

    author = _git(repo, 'log', '--all', '-1', '--grep=работа субагента', '--format=%ae').strip()
    assert author == 'vskuba@protonixltd.com'
    assert _git(repo, 'log', '-1', '--format=%ce').strip() == 'vskuba@protonixltd.com'


def test_new_without_identity_warns_and_invents_nothing(tmp_path, git_identity, monkeypatch):
    """Личности в репозитории нет ни локально, ни в global — копия заводится, но с
    предупреждением и пустым identity: выдуманного автора коммитам не выдаём."""
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.setenv('GIT_CONFIG_SYSTEM', os.devnull)
    repo = _repo(tmp_path)

    tree = dsh_worktree_new(str(repo), 'личность')

    assert tree['identity'] == {}
    assert 'личность' in tree['identity_warn']


def test_identity_outside_repo_is_empty(tmp_path):
    """Вне репозитория личность не ищется и не выдумывается — пустой ответ, молча."""
    assert dsh_worktree_identity(str(tmp_path)) == {}


# ── гонка параллельного заведения копий ──

def test_two_copies_from_two_threads_both_succeed(tmp_path, git_identity):
    """Две `new` одного репозитория в одну секунду — обе успешны: заведение сериализовано
    замком, а upstream в общий `.git/config` не пишется вовсе (иначе — 'could not lock
    config file … unable to write upstream branch configuration')."""
    repo, bare = _remoted(tmp_path)                      # база — origin/master: на ней гонка и была
    trees, errors = [], []

    def go():
        try:
            trees.append(dsh_worktree_new(str(repo), 'гонка'))
        except Exception as error:                      # noqa: BLE001 — разбор ниже, на русском assert
            errors.append(error)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(trees) == 2 and trees[0]['path'] != trees[1]['path']
    assert len(_git(repo, 'worktree', 'list').splitlines()) == 3          # обе встали
    # и в общем конфиге — ни одной записи upstream, которую git сводил бы в драке:
    listing = _git(repo, 'config', '--list').splitlines()
    assert not [line for line in listing for t in trees if line.startswith(f"branch.{t['branch']}.")]


def test_add_retries_on_config_lock_and_succeeds(tmp_path, git_identity, monkeypatch):
    """Первая попытка `worktree add` наткнулась на чужой замок config — повтор с `-B`
    (сорванный add оставляет ветку) доводит дело, копия встает."""
    repo = _repo(tmp_path)
    real_run = subprocess.run
    calls = {'add': 0}

    def flaky(cmd, *args, **kwargs):
        if 'worktree' in cmd and 'add' in cmd:
            calls['add'] += 1
            if calls['add'] == 1:
                return subprocess.CompletedProcess(cmd, 255, '',
                                                   "error: could not lock config file .git/config: File exists\n"
                                                   "fatal: unable to write upstream branch configuration")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(dsh_worktree.subprocess, 'run', flaky)

    tree = dsh_worktree_new(str(repo), 'гонка')

    assert calls['add'] == 2 and os.path.isdir(tree['path'])
