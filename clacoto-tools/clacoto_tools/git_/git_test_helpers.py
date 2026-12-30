"""Shared real-git test helpers for the concrete project-ownership scenarios.

Search: real git test repository helper, local git identity commit, worktree fixture.
Documentation: config_env
"""
import subprocess
from pathlib import Path


def _git(repo, *args):
    """One git call in a test repository with its own identity and no signing."""
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t',
                    '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                   check=True, capture_output=True)


def _real_repo(tmp_path, name: str) -> Path:
    """A fresh real git repository under `tmp_path`."""
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, 'init', '-q')
    return repo


def _commit(repo) -> None:
    """Track everything in `repo` and commit it."""
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'base')
