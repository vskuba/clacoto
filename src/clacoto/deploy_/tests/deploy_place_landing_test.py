"""Tests for landing, checking and baseland work when a plugin lives in a repository subfolder.
Search: place landing tests, subfolder clean copy, foreign plugin refusal.
Documentation: deploy_place
"""

import os
import subprocess
import sys

from pathlib import Path

from clacoto.deploy_ import deploy_baseland as bl
from clacoto.deploy_ import deploy_integrate as di
from clacoto.deploy_ import deploy_lekalo14 as dl
from clacoto.deploy_ import deploy_lint as dli
from clacoto.deploy_ import deploy_precheck as dp
from clacoto.deploy_ import deploy_smoke as ds
from clacoto.deploy_ import deploy_tests as dt
from clacoto.deploy_.deploy_place_test_helpers import _multi_plugin_commit, _multi_plugin_repo
from clacoto.precheck_ import precheck_base


def test_landing_refuses_a_branch_that_changes_another_plugin(tmp_path):
    """One landing carries one plugin; the error names the foreign package and its files."""
    repo = _multi_plugin_repo(tmp_path)
    alpha, beta = repo / 'alpha', repo / 'beta'
    _git(repo, 'checkout', '-q', '-b', 'feature')
    (alpha / 'src' / 'alpha.py').write_text('VALUE = "changed"\n', encoding='utf-8')
    (beta / 'src' / 'beta.py').write_text('VALUE = "changed"\n', encoding='utf-8')
    _multi_plugin_commit(repo, 'touch both plugins')

    result = di.deploy_integrate(str(alpha), ['feature'], worktree_root=str(tmp_path / 'base'))

    assert result['ok'] is False
    assert 'feature' in result['error'] and 'beta' in result['error']
    assert 'beta/src/beta.py' in result['error']
    assert any(one.get('reason') == 'foreign_plugin' for one in result['steps'])


def test_clean_copy_of_a_package_is_the_whole_repository(tmp_path):
    """A plugin package gets the whole git repository clean copy and runs in its subdirectory."""
    repo = _multi_plugin_repo(tmp_path)
    alpha = repo / 'alpha'
    (alpha / 'src' / 'alpha.py').write_text('VALUE = "dirty"\n', encoding='utf-8')

    clean, dirty = bl._baseland_clean_copy(alpha, tmp_path / 'land')

    assert (clean / 'alpha').is_dir() and (clean / 'beta').is_dir()
    assert (clean / 'README.md').is_file()
    assert dirty == ['src/alpha.py']


def test_launch_uses_the_package_subdirectory_of_the_clean_copy(tmp_path, monkeypatch):
    """The clean copy is whole-repo; the working directory, PYTHONPATH and suite start in alpha."""
    repo = _multi_plugin_repo(tmp_path)
    alpha = repo / 'alpha'

    def prepared(*_args, **_kwargs):
        return {'python': sys.executable, 'base_root': str(repo), 'base_src': str(repo / 'src'),
                'base_sha': 'a' * 40, 'mode': 'plain', 'venv': '', 'lock_sha': ''}

    monkeypatch.setattr(bl, 'deploy_baseland_prepare', prepared)
    result = bl.deploy_baseland_launch(alpha, land_root=str(tmp_path / 'land'),
                                       base_repo=str(repo), base_sha='a' * 40, profile={})

    clean = Path(result['clean_dir'])
    assert result['cwd'] == str(clean / 'alpha')
    assert (clean / 'beta').is_dir()
    assert result['suites'] and result['suites'][0]['cwd'] == result['cwd']


def test_tests_roots_find_plugin_packages_inside_the_sibling_repository(tmp_path):
    """A multi-plugin repository contributes each package root that declares tests."""
    repo = _multi_plugin_repo(tmp_path)
    for plugin in ('alpha', 'beta'):
        pyproject = repo / plugin / 'pyproject.toml'
        pyproject.write_text(pyproject.read_text(encoding='utf-8')
                             + '[tool.clacoto.tests]\nfiles = ["src/%s.py"]\n' % plugin,
                             encoding='utf-8')
    core = tmp_path / 'core'
    core.mkdir()

    found = dt.deploy_tests_roots(core)

    assert found == [core.resolve(), (repo / 'alpha').resolve(), (repo / 'beta').resolve()]


def test_precheck_reports_changed_paths_relative_to_the_package_root(tmp_path):
    """A plugin's changed path loses its subdirectory, and base reads turn it back for git."""
    repo = _multi_plugin_repo(tmp_path)
    alpha = repo / 'alpha'
    _git(repo, 'checkout', '-q', '-b', 'feature')
    (alpha / 'src' / 'alpha.py').write_text('VALUE = "changed"\n', encoding='utf-8')
    _multi_plugin_commit(repo, 'change alpha')

    assert precheck_base.precheck_base_changed(alpha) == ['src/alpha.py']
    assert precheck_base.precheck_base_show(alpha, 'src/alpha.py') == 'VALUE = "alpha"\n'


def test_a_plugin_package_lints_and_smokes_on_its_own_root(tmp_path, monkeypatch):
    """Lint reads the package pyproject and smoke probes the package plugin identity."""
    repo = _multi_plugin_repo(tmp_path)
    alpha = repo / 'alpha'
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(home))

    assert dli.deploy_lint(str(alpha), stage='land')['ok'] is True
    assert ds.deploy_smoke_applies(alpha) is True
    assert all(one['check'] == 'smoke' for one in ds.deploy_smoke(str(alpha)))


def test_lekalo14_records_the_package_name_and_root(tmp_path, monkeypatch):
    """The journal event of a plugin check names the plugin package, not the git repository."""
    repo = _multi_plugin_repo(tmp_path)
    alpha = repo / 'alpha'
    command = tmp_path / 'lekalo14'
    command.write_text("#!/bin/sh\necho 'OK      1 files, 0 patterns, 0 validators, 0.1 s'\n",
                       encoding='utf-8')
    command.chmod(0o755)
    seen = []
    monkeypatch.setattr(dl, 'deploy_lekalo14_command', lambda: command)
    monkeypatch.setattr(dl, 'clacoto_journal_append',
                        lambda kind, payload, **_rest: seen.append((kind, payload)))

    dl.deploy_lekalo14_run(alpha, 'land')

    assert seen and seen[0][1]['repo'] == 'alpha'
    assert seen[0][1]['root'] == str(alpha)


def test_precheck_selected_checks_run_in_a_plugin_package(tmp_path):
    """The tool checks judge the plugin package root without reporting a foreign path."""
    repo = _multi_plugin_repo(tmp_path)
    alpha = repo / 'alpha'

    found = dp.deploy_precheck(str(alpha), only=('conflict', 'private', 'keys', 'dead'),
                               whole=True)

    assert not [one for one in found if one.get('level') in ('stop', 'warn')]


def _git(repo, *args):
    """Run git in the synthetic repository and return its stripped stdout."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, 'GIT_AUTHOR_NAME': 'Test Author',
                               'GIT_AUTHOR_EMAIL': 'author@example.com',
                               'GIT_COMMITTER_NAME': 'Test Author',
                               'GIT_COMMITTER_EMAIL': 'author@example.com'}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()
