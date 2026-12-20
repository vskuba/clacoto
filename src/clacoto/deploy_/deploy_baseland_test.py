"""Tests for the base-at-master overlay an extension's test step runs against.

Every repository is a throwaway git repo in `tmp_path`; the overlay venv is built from the
interpreter running the suite or a plain venv, so no shared environment is ever modified and
no network or real base checkout is touched.
"""
import json
import os
import subprocess
import sys

from pathlib import Path

from clacoto.deploy_ import deploy_baseland as bl


def test_depends_reads_profile_pyproject_optional_deps_and_manifest(tmp_path):
    """The declaration may be the profile key, a project dependency, or the plugin manifest."""
    repo = tmp_path / 'ext'
    repo.mkdir()
    assert bl.deploy_baseland_depends(repo) is False

    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext"\ndependencies = ["PyYAML>=6", "clacoto>=0.1.0"]\n',
        encoding='utf-8')
    assert bl.deploy_baseland_depends(repo) is True

    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext"\ndependencies = ["PyYAML>=6"]\n'
        '[project.optional-dependencies]\ndev = ["clacoto[api] @ git+https://example/base.git"]\n',
        encoding='utf-8')
    assert bl.deploy_baseland_depends(repo) is True

    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext"\ndependencies = ["PyYAML>=6"]\n', encoding='utf-8')
    manifest = repo / '.claude-plugin' / 'plugin.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({'dependencies': ['clacoto@marketplace']}), encoding='utf-8')
    assert bl.deploy_baseland_depends(repo) is True

    manifest.write_text(json.dumps({'dependencies': ['other@marketplace']}), encoding='utf-8')
    assert bl.deploy_baseland_depends(repo) is False
    assert bl.deploy_baseland_depends(repo, {'depends_on_base': True}) is True
    assert bl.deploy_baseland_depends(
        repo, {'depends_on_base': True, 'depends_on_base_off': True}) is True
    assert bl.deploy_baseland_depends(
        tmp_path, {'depends_on_base': False}) is False


def test_explicit_base_path_wins_and_relative_paths_resolve_against_the_extension(tmp_path):
    """`base_repo` (and its aliases/object form) names the checkout; a relative path joins root."""
    repo = tmp_path / 'ext'
    repo.mkdir()
    base = tmp_path / 'fakelab'
    base.mkdir()
    assert bl.deploy_baseland_repo(repo, {'base_repo': str(base)}) == base
    assert bl.deploy_baseland_repo(repo, {'base_path': '../fakelab'}) == tmp_path / 'fakelab'
    assert bl.deploy_baseland_repo(repo, {'base_repo': {'repo': str(base)}}) == base
    assert bl.deploy_baseland_repo(repo, {'depends_on_base': str(base)}) == base


def test_sha_is_the_current_local_default_branch_tip(tmp_path):
    """The base sha follows the base repo's local default branch as it stands now."""
    base = _base_repo(tmp_path)
    branch, first = bl.deploy_baseland_sha(base)
    assert branch == 'master'
    _commit(base, 'src/clacoto/__init__.py', "MARK = 'second'\n", 'move master')
    branch2, second = bl.deploy_baseland_sha(base)
    assert branch2 == 'master' and second != first


def test_prepare_builds_a_cached_land_venv_seeing_the_base_src(tmp_path):
    """The land venv imports the base snapshot, not an installed snapshot, and caches by sha."""
    base = _base_repo(tmp_path)
    ext = tmp_path / 'ext'
    ext.mkdir()
    branch, sha = bl.deploy_baseland_sha(base)
    land_root = tmp_path / 'land'

    first = bl.deploy_baseland_prepare(ext, base, sha, land_root, fallback_python=sys.executable)
    assert first['mode'] == 'venv', first['error']
    assert first['base_sha'] == sha
    assert Path(first['venv']).is_relative_to(land_root / sha)
    assert Path(first['python']).is_relative_to(Path(first['venv']))
    done = subprocess.run([first['python'], '-c',
                           'import clacoto; print(clacoto.MARK)'],
                          capture_output=True, text=True, check=False, cwd=str(tmp_path))
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'first'

    again = bl.deploy_baseland_prepare(ext, base, sha, land_root, fallback_python=sys.executable)
    assert again['python'] == first['python']
    assert again['base_src'] == first['base_src']

    _commit(base, 'src/clacoto/__init__.py', "MARK = 'second'\n", 'move master')
    _, moved = bl.deploy_baseland_sha(base)
    second = bl.deploy_baseland_prepare(ext, base, moved, land_root, fallback_python=sys.executable)
    assert second['python'] != first['python']
    assert second['base_sha'] == moved
    done = subprocess.run([second['python'], '-c',
                           'import clacoto; print(clacoto.MARK)'],
                          capture_output=True, text=True, check=False, cwd=str(tmp_path))
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'second'


def test_prepare_keeps_the_fallback_interpreter_untouched(tmp_path):
    """The overlay lives only in the land dir; the fallback interpreter's files stay untouched."""
    base = _base_repo(tmp_path)
    ext = tmp_path / 'ext'
    ext.mkdir()
    _, sha = bl.deploy_baseland_sha(base)
    fallback = Path(sys.executable)
    fallback_root = fallback.absolute().parent.parent
    before = {str(one): one.stat().st_mtime_ns
              for one in fallback_root.rglob('*') if one.is_file()}
    prepared = bl.deploy_baseland_prepare(ext, base, sha, tmp_path / 'land',
                                          fallback_python=str(fallback))
    assert prepared['mode'] == 'venv', prepared['error']
    assert not Path(prepared['python']).resolve().is_relative_to(fallback_root.resolve())
    after = {str(one): one.stat().st_mtime_ns
             for one in fallback_root.rglob('*') if one.is_file()}
    assert after == before


def _base_repo(tmp_path) -> Path:
    """A fake base repo on master whose src/clacoto package exposes a marker."""
    repo = tmp_path / 'fakelab'
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, 'src/clacoto/__init__.py', "MARK = 'first'\n", 'base')
    return repo


def _commit(repo, file, text, message) -> None:
    """Write one file and commit it under the test identity."""
    target = repo / file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


def _git(repo, *args) -> str:
    """A git call that must succeed; this standalone test file keeps a deliberate duplicate."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **_IDENTITY}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()
