"""Step 6 rehearsal: one synthetic multi-plugin repository lands a single plugin end to end.
Search: place rehearsal test, single plugin landing, alpha beta repository.
Documentation: deploy_place
"""

import json
import os
import subprocess

from clacoto.deploy_ import deploy_integrate as di
from clacoto.deploy_.deploy_place_test_helpers import _multi_plugin_commit, _multi_plugin_repo


def test_rehearsal_lands_alpha_tags_it_and_leaves_beta_untouched(tmp_path):
    """The whole landing path finishes on alpha, tags alpha-v0.1.1 and never edits beta."""
    repo = _multi_plugin_repo(tmp_path)
    alpha, beta = repo / 'alpha', repo / 'beta'
    beta_before = _git(repo, 'rev-parse', 'master:beta')
    _profile(alpha)
    _git(repo, 'checkout', '-q', '-b', 'alpha-feature')
    (alpha / 'src' / 'alpha.py').write_text('VALUE = "landed"\n', encoding='utf-8')
    _multi_plugin_commit(repo, 'alpha feature')
    _git(repo, 'checkout', '-q', 'master')

    result = di.deploy_integrate(str(alpha), ['alpha-feature'],
                                 worktree_root=str(tmp_path / 'base'), land=True, fast=False)

    assert result['ok'], result['error']
    assert result['repo'] == 'alpha'
    assert result['branch'] == 'alpha-integrate'
    assert result['subdir'] == 'alpha'
    assert result['head'] == _git(repo, 'rev-parse', 'master')
    assert _git(repo, 'log', '-1', '--format=%s') == 'release: alpha-v0.1.1'
    assert _git(repo, 'tag', '--list') == 'alpha-v0.1.1'
    assert _git(repo, 'rev-parse', 'master:beta') == beta_before
    assert json.loads((beta / '.claude-plugin' / 'plugin.json').read_text(
        encoding='utf-8'))['version'] == '0.1.0'


def test_rehearsal_refuses_a_branch_that_changes_both_plugins(tmp_path):
    """A branch touching alpha and beta is refused before any landing or tag."""
    repo = _multi_plugin_repo(tmp_path)
    alpha, beta = repo / 'alpha', repo / 'beta'
    _profile(alpha)
    _git(repo, 'checkout', '-q', '-b', 'both-plugins')
    (alpha / 'src' / 'alpha.py').write_text('VALUE = "both"\n', encoding='utf-8')
    (beta / 'src' / 'beta.py').write_text('VALUE = "both"\n', encoding='utf-8')
    _multi_plugin_commit(repo, 'touch both')
    _git(repo, 'checkout', '-q', 'master')
    before = _git(repo, 'rev-parse', 'master')

    result = di.deploy_integrate(str(alpha), ['both-plugins'],
                                 worktree_root=str(tmp_path / 'base'), land=True, fast=False)

    assert result['ok'] is False
    assert 'both-plugins' in result['error'] and 'beta' in result['error']
    assert 'beta/src/beta.py' in result['error']
    assert _git(repo, 'rev-parse', 'master') == before
    assert _git(repo, 'tag', '--list') == ''


def _profile(alpha):
    """A committed profile whose checks and suite are commands that only prove the launch works."""
    profile = {'precheck': 'true', 'lint': 'true', 'test': 'true', 'smoke': 'true',
               'identity_email': 'author@example.com'}
    (alpha / '.clacoto' / 'dsh.json').write_text(json.dumps(profile) + '\n', encoding='utf-8')
    _multi_plugin_commit(alpha.parent, 'check profile')


def _git(repo, *args):
    """Run git in the synthetic repository with the test identity."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, 'GIT_AUTHOR_NAME': 'Test Author',
                               'GIT_AUTHOR_EMAIL': 'author@example.com',
                               'GIT_COMMITTER_NAME': 'Test Author',
                               'GIT_COMMITTER_EMAIL': 'author@example.com'}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()
