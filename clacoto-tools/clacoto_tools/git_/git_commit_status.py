"""
Commit status checks: whether the CI run of this code is alive and where it is now.

Search: what did the ci answer after the push, is the ci of this commit alive, status checks of a commit
Documentation: git_commit

A cheap oracle for the "pushed — what answered" moment. The expensive path is the CI API itself
(`circleci_`, Jenkins logs, …): authorization, uuid, call chains. The cheap one —
GitHub, which CI itself reports to along the way: `gh api
repos/<org>/<repo>/commits/<sha>/status` and `/check-runs`. Answers three
questions without a single knowledge of what CI is behind them:

* whether a run is going at all (pending — CI may not pick up the push at all: branch
  filters, setup stage, queue);
* which check ended how (`build-dev failure` — already an address to go to);
* whether the run is fresh: sha check against the branch head (`git ls-remote`).

⚠ A status check is a foreign statement, not a fact: the property "the tick is set", not
"the deploy is alive". For the fact — `deploy_.deploy_wait`, for CI analysis — `circleci_`.
⚠ Two sources, and the old API (`status`) lacks `check-runs` from applications
like setup pipelines: **both** are read, one without the other ends in a lie.
"""
import argparse
import json
import subprocess


def git_commit_status_checks(sha: str, repo: str = '', repo_dir: str = '.') -> dict:
    """All status checks and check-runs of a commit.

    Search: all status checks of a commit, check runs of a sha on github, ci checks where the commit is now,
    check the state of a github actions run

    Args:
        sha: full or short hash — GitHub will accept.
        repo: `org/repo`; empty — from the git-remote of `repo_dir`.
        repo_dir: clone directory to take the remote from.

    Returns:
        `{'sha', 'state' (overall status), 'checks': {context: {'state',
        'target_url'}}, 'branch_head' (head of the branch with this commit or '')}`;
        `state` — `pending` if CI has not reported yet (do not confuse with "failed").
    """
    repo = repo or _repo_path(repo_dir).lstrip('/')
    st = _gh(f'repos/{repo}/commits/{sha}/status')
    checks = {c['context']: {'state': c['state'], 'target_url': c.get('target_url', '')}
              for c in st.get('statuses', [])}
    try:
        for c in _gh(f'repos/{repo}/commits/{sha}/check-runs').get('check_runs', []):
            concl = c.get('conclusion')
            checks[c['name']] = {
                'state': 'success' if concl == 'success' else
                         'failure' if concl else c['status'].lower(),
                'target_url': c.get('html_url', ''),
            }
    except RuntimeError:
        pass  # ancient enterprise has no check-runs — one status is enough
    return {'sha': st.get('sha', sha), 'state': st.get('state', 'pending'),
            'checks': checks, 'branch_head': ''}


def git_commit_status_is_head(sha: str, branch: str, repo_dir: str = '.') -> bool:
    """Whether the commit lies at the branch head (just in case via ls-remote, without gh).

    Search: is the commit at the branch head, does origin head equal this sha, ls remote check without gh
    """
    try:
        head = subprocess.run(['git', '-C', repo_dir, 'ls-remote', 'origin', f'refs/heads/{branch}'],
                              capture_output=True, text=True, check=True).stdout.split()
    except subprocess.CalledProcessError:
        raise RuntimeError(f'ls-remote {branch} failed')
    return bool(head) and head[0].startswith(sha)


def _gh(path: str) -> dict:
    try:
        out = subprocess.run(['gh', 'api', path], capture_output=True, text=True, check=True)
    except FileNotFoundError:
        raise RuntimeError('gh not installed')
    except subprocess.CalledProcessError as err:
        raise RuntimeError(f'gh api {path}: {err.stderr.strip()[:200]}')
    return json.loads(out.stdout)


def _repo_path(repo_dir: str = '.') -> str:
    url = subprocess.run(['git', '-C', repo_dir, 'remote', 'get-url', 'origin'],
                         capture_output=True, text=True, check=True).stdout.strip()
    for sep in ('github.com:', 'github.com/'):
        if sep in url:
            return '/' + url.split(sep, 1)[1].removesuffix('.git').strip('/')
    raise RuntimeError(f'no github.com in remote: {url}')


def _cli(argv=None):
    ap = argparse.ArgumentParser(description='Commit status checks.')
    ap.add_argument('sha', nargs='?', default='HEAD')
    ap.add_argument('--repo', default='')
    ap.add_argument('--branch', default='', help='check against the branch head')
    a = ap.parse_args(argv)
    sha = subprocess.run(['git', 'rev-parse', a.sha], capture_output=True,
                         text=True, check=True).stdout.strip() if a.sha == 'HEAD' else a.sha
    got = git_commit_status_checks(sha, repo=a.repo)
    fresh = f" (head of {a.branch}: {'yes' if git_commit_status_is_head(sha, a.branch) else 'NO — foreign run'})" if a.branch else ''
    print(f"{got['sha'][:7]}: {got['state']}{fresh}")
    for ctx, c in sorted(got['checks'].items()):
        print(f"  {ctx}: {c['state']}")
    raise SystemExit(0 if got['state'] == 'success' else (3 if got['state'] == 'pending' else 4))


if __name__ == '__main__':
    _cli()
