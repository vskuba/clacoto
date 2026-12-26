"""
The verdict of the pre-deploy checks, kept for the commit they looked at.

The checks run in two places, by hand (`cct deploy_.deploy_precheck`) and in a landing
(`deploy_integrate`). Both write here what came out; the hook before `git push` only reads it and
starts no check of its own.

    deploy_verdict_put('.', stopped=0, report='', by='deploy_precheck')
    deploy_verdict_get('.')       # {'stopped': 0, 'report': '', 'by': …, 'commit': …, 'at': …}

One record for one content of a repository: the key is the repository and the tree of `HEAD`, so a
linked worktree, a rebase without changes and an empty commit share it. The checks read the folder, not
the commit, so nothing is written while tracked files have uncommitted changes.

Search: verdict of the checks for a commit, was this commit checked, deploy verdict record, checked before push
Documentation: deploy_precheck
"""
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

# Where the records live; under pytest without this variable nothing is kept.
DEPLOY_VERDICT_DIR_ENV = 'CLACOTO_DEPLOY_VERDICT_CACHE_DIR'
DEPLOY_VERDICT_DIR_ENV_OLD = 'CLACOTO_DEPLOY_GATE_CACHE_DIR'
DEPLOY_VERDICT_DIR = '~/.cache/clacoto/deploy-gate'

# How many lines of the report a record keeps: the end, where the summary stands.
DEPLOY_VERDICT_REPORT_LINES = 60


def deploy_verdict_state(root) -> dict:
    """The content of the repository: `{repo, tree, commit, clean}`; `{}` — git cannot say.

    Search: git head tree of a repository, uncommitted changes of tracked files
    """
    def git(*args):
        done = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, check=False)
        return done.stdout.strip() if done.returncode == 0 else None

    try:
        names = (git('rev-parse', '--path-format=absolute', '--git-common-dir', 'HEAD^{tree}', 'HEAD') or '').split('\n')
        changed = git('status', '--porcelain', '--untracked-files=no')
    except OSError:
        return {}
    if len(names) != 3 or changed is None:
        return {}
    return {'repo': os.path.realpath(names[0]), 'tree': names[1], 'commit': names[2], 'clean': not changed}


def deploy_verdict_put(root, stopped: int, report: str = '', by: str = '') -> bool:
    """Keep the outcome of the whole set of checks for the current commit.

    Search: record that a commit passed the checks, write the deploy verdict

    Args:
        root: the repository the checks looked at.
        stopped: how many findings hold the deploy; `0` — the commit passed.
        report: the text of the findings; the last `DEPLOY_VERDICT_REPORT_LINES` lines are kept.
        by: what ran the checks.

    Returns:
        bool: whether the record was written; False — uncommitted changes, no git or no place for records.
    """
    state = deploy_verdict_state(root)
    file = _file(state)
    if file is None or not state['clean']:
        return False
    body = {'at': time.time(), 'repo': state['repo'], 'tree': state['tree'], 'commit': state['commit'],
            'stopped': int(stopped), 'by': by,
            'report': '\n'.join(str(report or '').splitlines()[-DEPLOY_VERDICT_REPORT_LINES:])}
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        draft = file.with_suffix(f'.{os.getpid()}.tmp')
        draft.write_text(json.dumps(body), encoding='utf-8')
        os.replace(draft, file)
    except OSError:
        return False
    return True


def deploy_verdict_get(root) -> dict:
    """The kept outcome for the current commit; `{}` — nobody checked it.

    Search: read the deploy verdict of a commit, is this commit checked
    """
    state = deploy_verdict_state(root)
    file = _file(state)
    if file is None:
        return {}
    try:
        kept = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    same = isinstance(kept, dict) and kept.get('tree') == state['tree'] and kept.get('repo') == state['repo']
    return {**kept, 'clean': state['clean']} if same and isinstance(kept.get('stopped'), int) else {}


def _file(state: dict):
    """The file of the record of this content; None — git did not answer or there is no place."""
    folder = os.environ.get(DEPLOY_VERDICT_DIR_ENV) or os.environ.get(DEPLOY_VERDICT_DIR_ENV_OLD)
    if not state or (not folder and 'PYTEST_CURRENT_TEST' in os.environ):
        return None
    name = hashlib.sha256(f"{state['repo']}\n{state['tree']}".encode()).hexdigest()[:24]
    return Path(os.path.expanduser(folder or DEPLOY_VERDICT_DIR)) / f'commit-{name}.json'
