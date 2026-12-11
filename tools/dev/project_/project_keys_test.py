"""`project_keys_test`: корень ключей из worktree, чтение `.env`+`.env.local`, ошибка по имени ключа.

Проект подменный: git-репозиторий во временном каталоге с linked worktree — так
`project_keys_root` проверяется на настоящей выкладке, а не на догадке. Значения ключей
в проверках только выдуманные; проверка, что текст ошибки значения не печатает, — часть
контракта.
"""
import subprocess
from pathlib import Path

import pytest

from project_.project_keys import project_key, project_keys, project_keys_root


def _git(cwd, *args):
    done = subprocess.run(['git', *args], cwd=str(cwd), capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def _checkout(tmp_path):
    """Репозиторий с одним коммитом и `.env` в рабочей копии."""
    (tmp_path / 'pyproject.toml').write_text('[project]\nname="x"\n', encoding='utf-8')
    (tmp_path / '.env').write_text('SHOP_PROD_MYSQL_USER=root\n', encoding='utf-8')
    _git(tmp_path, 'init', '-q', '-b', 'main')
    _git(tmp_path, 'config', 'user.email', 't@t')
    _git(tmp_path, 'config', 'user.name', 't')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, '-c', 'commit.gpgsign=false', 'commit', '-qm', 'init')
    return tmp_path


def test_keys_root_from_linked_worktree_is_main_checkout(tmp_path):
    _checkout(tmp_path)
    worktree = tmp_path / 'wt'
    _git(tmp_path, 'worktree', 'add', '-q', '-b', 'wt', str(worktree))
    assert project_keys_root(worktree) == tmp_path.resolve()


def test_keys_root_without_git_is_the_checkout_itself(tmp_path):
    assert project_keys_root(tmp_path) == tmp_path.resolve()


def test_keys_reads_both_files_uppercase_and_local_wins(tmp_path):
    (tmp_path / '.env').write_text('shop_prod_token=base\nOTHER=1\n', encoding='utf-8')
    (tmp_path / '.env.local').write_text('SHOP_PROD_TOKEN=local\n', encoding='utf-8')
    keys = project_keys(str(tmp_path))
    assert keys == {'SHOP_PROD_TOKEN': 'local', 'OTHER': '1'}


def test_project_key_builds_name_from_parts(tmp_path):
    (tmp_path / '.env').write_text('SHOP_STAGE_MYSQL_USER=svc\n', encoding='utf-8')
    assert project_key('shop', 'stage', 'mysql_user', root=str(tmp_path)) == 'svc'


def test_project_key_error_names_the_key_never_the_value(tmp_path):
    (tmp_path / '.env').write_text('SHOP_SECRET=s3cr3t\n', encoding='utf-8')
    with pytest.raises(ValueError) as err:
        project_key('shop', 'prod', 'mysql_password', root=str(tmp_path))
    assert 'SHOP_PROD_MYSQL_PASSWORD' in str(err.value)
    assert 's3cr3t' not in str(err.value)


def test_project_key_empty_value_is_missing_value(tmp_path):
    (tmp_path / '.env').write_text('SHOP_DEV_TOKEN=\n', encoding='utf-8')
    with pytest.raises(ValueError):
        project_key('shop', 'dev', 'token', root=str(tmp_path))


def test_project_key_default_root_hits_project_keys_root(tmp_path, monkeypatch):
    import project_.project_keys as mod
    monkeypatch.setattr(mod, 'project_keys_root', lambda root=None: tmp_path)
    (tmp_path / '.env').write_text('SHOP_PROD_TOKEN=v\n', encoding='utf-8')
    assert project_key('shop', 'prod', 'token') == 'v'
