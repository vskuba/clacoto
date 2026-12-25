"""The mark «this state was checked»: written by the release check, asked for by the release.

Search: release check mark, was this commit checked, checked tree before release.
Documentation: pipeline

The mark names the tree of the checked state, not its commit: a landing picks the commits anew and
puts the version commit on top, the files stay the same. It also names the live release the
installation was checked against: after another package went live the installation is a new one.
"""
import json
import os
import time
from pathlib import Path

from clacoto_tools.git_.git_command import git_command_ask

PIPELINE_MARK_DIR = 'checked'
PIPELINE_MARK_BUMP = 'release: '


def pipeline_mark_path(data_dir, repo_name: str) -> Path:
    """The file of the mark of one repository.

    Search: path of the release check mark.
    """
    return Path(data_dir) / PIPELINE_MARK_DIR / f'{repo_name}.json'


def pipeline_mark_write(data_dir, repo_name: str, mark: dict) -> Path:
    """Write the mark of a repository in one move; the former one is replaced.

    Search: write release check mark.
    """
    path = pipeline_mark_path(data_dir, repo_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(f'{path.name}.{os.getpid()}')
    draft.write_text(json.dumps({**mark, 't': round(time.time(), 1)}, indent=1) + '\n', encoding='utf-8')
    draft.replace(path)
    return path


def pipeline_mark_read(data_dir, repo_name: str) -> dict:
    """The mark of a repository, `{}` when there is none or it cannot be read.

    Search: read release check mark.
    """
    try:
        mark = json.loads(pipeline_mark_path(data_dir, repo_name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return mark if isinstance(mark, dict) else {}


def pipeline_mark_fault(data_dir, repo_name: str, main, live: str, refs=(), head: str = '') -> str:
    """Why the mark does not cover this release; `''` when it does.

    Search: does the check mark fit the release, stale release check.

    Args:
        data_dir: the runtime data directory.
        repo_name: the repository.
        main: its main checkout.
        live: the stamp of the release this machine runs now.
        refs: the branches about to land; empty — the landed `head` is asked about.
        head: the landed commit.
    """
    mark = pipeline_mark_read(data_dir, repo_name)
    if not mark:
        return 'this state was never checked'
    if mark.get('live') != live:
        return 'another release went live after the check'
    if refs:
        now = {str(ref): git_command_ask(main, 'rev-parse', f'{ref}^{{commit}}') for ref in refs}
        if mark.get('refs') != now:
            return 'the branch changed after the check'
        return '' if mark.get('base') == head else 'the default branch moved after the check'
    return '' if mark.get('tree') in _trees(main, head) else 'the landed state is not the checked one'


def _trees(main, head: str) -> list:
    """The tree of `head`, and of the commit under its version commit."""
    trees = [git_command_ask(main, 'rev-parse', f'{head}^{{tree}}')]
    if git_command_ask(main, 'log', '-1', '--format=%s', head).startswith(PIPELINE_MARK_BUMP):
        trees.append(git_command_ask(main, 'rev-parse', f'{head}~1^{{tree}}'))
    return [one for one in trees if one]
