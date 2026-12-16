"""Shared glue for the git_ tests: every commit and cherry-pick carries a test identity.

Git identity comes from the environment, never from `git config` — the module's own git calls
inherit it, so a cherry-pick continue or a worktree commit does not stop at «Committer identity
unknown» under the test isolation (which redirects HOME away from the global gitconfig).
"""
import pytest

_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    """Every git call of a test carries the test identity from the environment."""
    for key, value in _IDENTITY.items():
        monkeypatch.setenv(key, value)
