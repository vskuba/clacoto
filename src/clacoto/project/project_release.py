"""
The release flow of a task: branch → PR → checks → merge → tag → deploy → verify over all services, one step at a time.

Search: release flow of a task step by step, branch pr merge tag deploy verify, the path from worktree to production
Documentation: project_release

"Ship the task" is the same ladder in every service the task touches, and every step reaches
outward: create a branch by the task key, open a PR, wait for green checks, merge, set a tag,
deploy to an environment, make sure it lives. The git/GitHub mechanics here is shared (branches,
PRs, checks, tags — through `commit_`/`circleci_`/`config_root_git`), while only the project knows the
meaning of the `deploy` and `verify` steps: it declares the flow in
`.clacoto/tools/clacoto_/clacoto_release.py` (`clacoto_release_flow()`).

    cct project.project_release plan SHOP-42
    cct project.project_release status SHOP-42 --env stage
    cct project.project_release run SHOP-42 --until merge --apply
    cct project.project_release run SHOP-42 --until deploy --env stage --apply

Safety is the essence of the module. A `run` without `--apply` changes nothing: it prints a plan
(dry-run by default). Execution reaches exactly the `--until` step and no further. A step into an
environment that `EnvRegistry` marks production, without `--yes-prod`, is refused; prod is never
deployed "as a bonus": deploy is a step that has to be named in words. Every step is idempotent:
`status` determines what is already done (the branch on origin, the PR open, the check green, the
merge in the base, the tag on the head), a repeat skips the finished part. Step results are run
traces (`project_run_save`), they are not overwritten.
"""
import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from clacoto.project.project_env import project_env_is_prod
from clacoto.project.project_run_artifact import project_run_save
from clacoto.project.project_services import project_service
from clacoto.project.project_tools import (PROJECT_TOOLS_RELEASE_FILE, PROJECT_TOOLS_NS, project_tools_declaration,
                                project_tools_load)

# The release steps in order; `--until` names any of them.
PROJECT_RELEASE_STEPS = ('branch', 'pr', 'checks', 'merge', 'tag', 'deploy', 'verify')
# The version name in a tag: `v1.2.3`; the prefix is configurable, semver is the default bump rule.
PROJECT_RELEASE_SEMVER = re.compile(r'^[A-Za-z]*?(\d+)\.(\d+)\.(\d+)$')


# ---------------------------------------------------------------------- model

@dataclass
class ReleaseStep:
    """One plan step: a service × a step, with a status and an explanation.

    Args:
        service: the canonical service name from `ServiceRegistry`.
        step: a step from `PROJECT_RELEASE_STEPS`.
        task: the task key — `branch_fmt` names the branch by it.
        env: the environment for `deploy`/`verify`; empty — the flow `default_env`.
        done: whether the step counts as done (idempotence: a repeat skips it).
        detail: what is visible: the PR number, sha, tag, version in the environment.
    """
    service: str = ''
    step: str = ''
    task: str = ''
    env: str = ''
    done: bool = False
    detail: str = ''

    def __str__(self) -> str:
        return (f'{"✅" if self.done else "·  "} {self.step:<7} {self.service}'
                + (f' [{self.env}]' if self.env else '')
                + (f'  {self.detail}' if self.detail else ''))


# ---------------------------------------------------------------- the github layer

class GithubOps:
    """GitHub/git primitives for the default steps; replaced wholesale (tests, custom APIs).

    Every implementation answers its own question knowing nothing about releases; `repo` is the
    path to the local clone of the service.
    """

    def branch_sha(self, repo: str, branch: str) -> str:
        """The sha of the branch on origin; '' — there is no branch there."""
        return _project_release_ls_remote(repo, f'refs/heads/{branch}')

    def head_sha(self, repo: str, ref: str) -> str:
        """The sha of the head of a ref (a branch or a tag) on origin."""
        return _project_release_ls_remote(repo, f'refs/{ref}')

    def create_branch(self, repo: str, branch: str, from_ref: str) -> None:
        """Create a branch on origin from a ref without touching the clone working tree."""
        _project_release_git(repo, 'fetch', 'origin', '--quiet')
        _project_release_git(repo, 'push', '--quiet', 'origin',
                             f'origin/{from_ref}:refs/heads/{branch}')

    def pr_ensure(self, repo: str, head: str, base: str, title: str) -> dict:
        """The open PR head→base; if none — open one. Return {'number', 'url', 'state'}."""
        from clacoto.commit_.commit_pr_ship import commit_pr_ship_pr_ensure
        number = commit_pr_ship_pr_ensure(repo, head, base, title, '')
        state = 'open'
        return {'number': number, 'url': _project_release_pr_url(repo, number), 'state': state}

    def pr_state(self, repo: str, head: str, base: str) -> str:
        """'' | 'open' | 'merged' — the state of the PR head→base."""
        rows = _project_release_gh(repo, 'pr', 'list', '--head', head, '--base', base,
                                   '--state', 'all', '--json', 'number,state')
        for row in json.loads(rows or '[]'):
            return {'open': 'open', 'merged': 'merged'}.get(str(row.get('state', '')).lower(), '')
        return ''

    def pr_merge(self, repo: str, number) -> None:
        """Merge the PR with a merge commit (squash rewrites history and breaks syncs)."""
        _project_release_gh(repo, 'pr', 'merge', str(number), '--merge')

    def checks_pass(self, repo: str, sha: str) -> bool:
        """Whether all checks of a commit are green; pending/running — not green yet."""
        from clacoto_tools.git_.git_commit_status import git_commit_status_checks
        got = git_commit_status_checks(sha, repo_dir=repo)
        states = [c['state'] for c in got['checks'].values()]
        return bool(states) and all(s == 'success' for s in states)

    def tags(self, repo: str) -> dict:
        """{tag name: commit sha} on origin (an annotated tag — by its peeled line)."""
        out = _project_release_git(repo, 'ls-remote', '--tags', 'origin')
        got = {}
        for line in out.splitlines():
            sha, _, ref = line.partition('\t')
            ref = ref.strip()
            if not ref:
                continue
            name = ref.removeprefix('refs/tags/')
            if name.endswith('^{}'):                   # annotated: the commit sha matters more
                got[name[:-3]] = sha
            else:
                got.setdefault(name, sha)
        return got

    def tag_create(self, repo: str, tag: str, sha: str, message: str) -> None:
        """An annotated tag on a sha and its push."""
        _project_release_git(repo, 'tag', '-a', tag, sha, '-m', message)
        _project_release_git(repo, 'push', '--quiet', 'origin', f'refs/tags/{tag}')

    def contains(self, repo: str, ref: str, sha: str) -> bool:
        """Whether a sha is reachable from a ref (is the branch already merged?). Fetch first: judged on origin, not on stales."""
        _project_release_git(repo, 'fetch', 'origin', '--quiet')
        import subprocess
        return subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', sha, ref],
                              capture_output=True).returncode == 0


# ----------------------------------------------------------------------- the flow

@dataclass
class ReleaseFlow:
    """The release flow of a project: services, environments, branch name, tag rule, custom deploy/verify steps.

    Args:
        services: the project `ServiceRegistry` — the flow knows the touched services by it.
        env_reg: `EnvRegistry`; by it a production environment refuses without `--yes-prod`.
        github: the primitives layer (`GithubOps`), replaceable wholesale.
        base_branch: the base the PR goes into (`master`, `main`).
        branch_fmt: the task branch name; `{task}` is the task key.
        tag_prefix: the tag prefix (`v` → `v1.2.3`).
        default_env: the default deploy environment; a deploy step without an environment — refused.
        prod_deploy_requires_confirm: whether a deploy into production requires `--yes-prod`;
            the default is True, and even False does not cancel `--apply`: prod is never deployed
            on its own.
        repos_root: the shared root of clones; the service `path` field outranks it.
        state_dir: where to put the run traces; empty — the shared runs directory.
    """
    services: object = None
    env_reg: object = None
    github: GithubOps = field(default_factory=GithubOps)
    base_branch: str = 'master'
    branch_fmt: str = '{task}'
    tag_prefix: str = 'v'
    default_env: str = ''
    prod_deploy_requires_confirm: bool = True
    repos_root: str = ''
    state_dir: str = ''

    # ------------------------------------------------------------- questions

    def branch_name(self, task: str) -> str:
        """The task branch name according to `branch_fmt`."""
        return self.branch_fmt.format(task=task)

    def repo_of(self, service: str) -> str:
        """The local clone of a service: the registry `path` field, otherwise `repos_root/<repo>`."""
        record = project_service(self.services, service)
        path = record.get('path')
        if not path:
            name = record.get('repo') or record['name']
            path = str(Path(self.repos_root) / name) if self.repos_root else str(name)
        return str(path)

    def services_for(self, task: str, services=()) -> list:
        """The touched services: the ones named by hand, otherwise the ones that have a task branch.

        Nobody has a branch — the whole registry counts: a release starts with the `branch` step,
        which is the one to create those branches.
        """
        if services:
            return [project_service(self.services, one)['name'] for one in services]
        branch = self.branch_name(task)
        alive = [name for name, _ in self.services.services.items()
                 if self.github.branch_sha(self.repo_of(name), branch)
                 or self.github.pr_state(self.repo_of(name), branch, self.base_branch) == 'merged']
        return alive or list(self.services.services)

    def plan(self, task: str, services=(), env: str = '') -> list:
        """A plan: all steps over all touched services, grouped by steps."""
        env = env or self.default_env
        steps = []
        for phase in PROJECT_RELEASE_STEPS:
            for service in self.services_for(task, services):
                steps.append(ReleaseStep(service=service, step=phase, task=task,
                                         env=env if phase in ('deploy', 'verify') else ''))
        return steps

    def status(self, task: str, services=(), env: str = '') -> list:
        """A plan with determinations: which steps are already done (an idempotent repeat skips them)."""
        steps = self.plan(task, services, env)
        branch = self.branch_name(task)
        for step in steps:
            repo = self.repo_of(step.service)
            sha = self.github.branch_sha(repo, branch)
            if step.step in ('branch', 'pr', 'checks', 'merge') and not sha and \
                    self.github.pr_state(repo, branch, self.base_branch) == 'merged':
                # the branch was deleted after its merge: everything up to the merge is behind,
                # a repeat must not create the branch and the PR again
                step.done, step.detail = True, 'merged'
            elif step.step == 'branch':
                step.done, step.detail = bool(sha), sha[:8]
            elif step.step == 'pr':
                state = self.github.pr_state(repo, branch, self.base_branch)
                step.done, step.detail = bool(state), state
            elif step.step == 'checks':
                step.done = bool(sha) and self.github.checks_pass(repo, sha)
            elif step.step == 'merge':
                # merged = the branch head is reachable from the base head: a live branch with new
                # commits after an earlier merged PR is not merged yet
                step.done = bool(sha) and self.github.contains(
                    repo, f'origin/{self.base_branch}', sha)
                step.detail = 'merged' if step.done else ''
            elif step.step == 'tag':
                base_sha = self.github.head_sha(repo, f'heads/{self.base_branch}')
                hit = [t for t, t_sha in self.github.tags(repo).items() if t_sha == base_sha]
                step.done, step.detail = bool(hit), max(hit) if hit else ''
            elif step.step == 'deploy':
                detail = self.deploy_state(step.service, step.env or self.default_env)
                step.done, step.detail = bool(detail), detail
            elif step.step == 'verify':
                detail = self.verify_state(step.service, step.env or self.default_env)
                step.done, step.detail = bool(detail), detail
        return steps

    # ------------------------------------------------------------- steps

    def run(self, task: str, until: str = '', env: str = '', services=(),
            yes_prod: bool = False, apply: bool = False) -> list:
        """
        Walk the release up to the `until` step inclusive; without `apply` — only a plan (dry-run).

        Args:
            task: the task key.
            until: the last executable step; '' — all of them.
            env: the environment for deploy/verify.
            services: limit the services (by default — those with a task branch).
            yes_prod: the confirmation of a deploy into production.
            apply: False — dry-run, nothing goes outward.

        Returns:
            list[ReleaseStep]: the steps up to `until` with their outcomes (`done` — done/skipped).

        Raises:
            ValueError: a step that is not on the list; a deploy into production without `--yes-prod`;
            NotImplementedError: the project has not declared `deploy`/`verify`.
        """
        if until and until not in PROJECT_RELEASE_STEPS:
            raise ValueError(f'there is no step {until!r}; there are {", ".join(PROJECT_RELEASE_STEPS)}')
        steps = self.status(task, services, env)
        if until:
            steps = steps[:max(i for i, s in enumerate(steps) if s.step == until) + 1]
        # the environment guard runs before the first outward action, not in the middle of the
        # ladder: a refusal must not catch a release halfway.
        if any(s.step == 'deploy' for s in steps):
            env_name = env or self.default_env
            if not env_name:
                raise ValueError('an environment is needed before the deploy step: name --env')
            if self._is_prod(env_name) and self.prod_deploy_requires_confirm and not yes_prod:
                raise ValueError(f'a deploy into the production environment {env_name!r} only goes with --yes-prod')
        for step in steps:
            if step.done or not apply:
                continue
            getattr(self, f'step_{step.step}')(step)
            step.done = True
            project_run_save({'task': step.task, 'service': step.service,
                              'step': step.step, 'env': step.env, 'detail': step.detail},
                             cmd=f'release-{step.step}', runs_dir=self.state_dir)
        return steps

    # --------------------------------------------------- the steps (outward)

    def step_branch(self, step: ReleaseStep) -> None:
        """Create the task branch on origin from the base (idempotent: a branch exists — the step is done)."""
        repo = self.repo_of(step.service)
        self.github.create_branch(repo, self.branch_name(step.task), self.base_branch)
        step.detail = self.github.branch_sha(repo, self.branch_name(step.task))[:8]

    def step_pr(self, step: ReleaseStep) -> None:
        """Open (or reuse) the PR of the task branch into the base."""
        repo = self.repo_of(step.service)
        got = self.github.pr_ensure(repo, self.branch_name(step.task), self.base_branch,
                                    f'{step.task}: {step.service}')
        step.detail = f'PR #{got["number"]} {got["url"]}'.strip()

    def step_checks(self, step: ReleaseStep) -> None:
        """Wait for the green checks on the branch; not green — the step fails and the release stops."""
        repo = self.repo_of(step.service)
        sha = self.github.branch_sha(repo, self.branch_name(step.task))
        if not self.github.checks_pass(repo, sha):
            raise ValueError(f'{step.service}: the branch checks are not green yet')

    def step_merge(self, step: ReleaseStep) -> None:
        """Merge the PR with a merge commit."""
        repo = self.repo_of(step.service)
        got = self.github.pr_ensure(repo, self.branch_name(step.task), self.base_branch,
                                    f'{step.task}: {step.service}')
        self.github.pr_merge(repo, got['number'])

    def step_tag(self, step: ReleaseStep) -> None:
        """Put the next tag from the `next_tag` rule on the base head."""
        repo = self.repo_of(step.service)
        tag = self.next_tag(step.service)
        self.github.tag_create(repo, tag, self.github.head_sha(repo, f'heads/{self.base_branch}'),
                               f'{step.task} -> {step.service}')
        step.detail = tag

    def step_deploy(self, step: ReleaseStep) -> None:
        """Deploy the service into the environment; only the project knows the meaning — declare `deploy`."""
        detail = self.deploy(step.service, step.env or self.default_env)
        step.detail = detail or step.detail

    def step_verify(self, step: ReleaseStep) -> None:
        """Make sure the release lives in the environment; only the project knows the meaning — declare `verify`."""
        detail = self.verify(step.service, step.env or self.default_env)
        step.detail = detail or step.detail

    # --------------------------------------------- the project extension points

    def next_tag(self, service: str) -> str:
        """The next tag: the max semver with +1 to patch; override it for another version rule."""
        names = sorted(self.github.tags(self.repo_of(service)))
        best = None
        for name in names:
            m = PROJECT_RELEASE_SEMVER.match(name.removeprefix(self.tag_prefix)
                                            if self.tag_prefix else name)
            if m:
                parts = tuple(int(p) for p in m.groups())
                best = max(best or parts, parts)
        bump = (best[0], best[1], best[2] + 1) if best else (1, 0, 0)
        return f'{self.tag_prefix}{bump[0]}.{bump[1]}.{bump[2]}'

    def deploy(self, service: str, env: str) -> str:
        """What "deploy a service into an environment" means — declare it in a subclass; the layer does not guess."""
        raise NotImplementedError(
            f'step deploy: declare deploy() in a ReleaseFlow subclass '
            f'({PROJECT_TOOLS_RELEASE_FILE})')

    def verify(self, service: str, env: str) -> str:
        """What "make sure it lives" means — declare it in a subclass."""
        raise NotImplementedError(
            f'step verify: declare verify() in a ReleaseFlow subclass '
            f'({PROJECT_TOOLS_RELEASE_FILE})')

    def deploy_state(self, service: str, env: str) -> str:
        """What is already deployed into the environment (version/tag) — for idempotence; empty — unknown."""
        return ''

    def verify_state(self, service: str, env: str) -> str:
        """What has been verified in the environment; empty — unknown, the step will repeat."""
        return ''

    def _is_prod(self, env: str) -> bool:
        """Whether the environment is production: EnvRegistry is asked; without it — by the names prod/production.

        An environment missing from the registry is a refusal, not a "not prod": a typo in `--env`
        must not lift the `--yes-prod` requirement from a deploy.
        """
        if self.env_reg is not None:
            return project_env_is_prod(self.env_reg, env)  # ValueError: an unknown environment
        return env in ('prod', 'production')


def project_release_text(steps: list, task: str, dry: bool) -> str:
    """
    The release table as text: one line per step, a dry-run is marked.

    Search: release table as text, one line per release step, render the release plan

    Args:
        steps: a list of `ReleaseStep`.
        task: the task key — into the header.
        dry: add the "no changes were made" caption.

    Returns:
        str: text ready to print.
    """
    lines = [f'release {task}: branch → ' + ' → '.join(PROJECT_RELEASE_STEPS)]
    lines += [str(s) for s in steps]
    if dry:
        lines.append('— dry-run: nothing went outward, repeat with --apply')
    return '\n'.join(lines)


def project_release_flow(root: str = '.'):
    """
    The release flow of the project from `.clacoto/tools/clacoto_/clacoto_release.py`; none — None.

    Search: release flow from the declaration file, read how this project releases, where the release steps are declared

    Args:
        root: the project root.

    Returns:
        ReleaseFlow or None — the project has not declared `clacoto_release_flow()`.
    """
    module = project_tools_load(project_tools_declaration(Path(root), PROJECT_TOOLS_RELEASE_FILE),
                                f'{PROJECT_TOOLS_NS}clacoto_release')
    factory = getattr(module, 'clacoto_release_flow', None) if module else None
    return factory() if callable(factory) else None


# ----------------------------------------------------------------------- git plumbing

def _project_release_ls_remote(repo: str, pattern: str) -> str:
    out = _project_release_git(repo, 'ls-remote', 'origin', pattern)
    return out.split('\t')[0].strip() if out.strip() else ''


def _project_release_git(repo: str, *argv: str) -> str:
    # `config_root_git` silently reduces a refusal to an empty string — for a push/tag that is not allowed.
    from clacoto.commit_.commit_pr_ship import commit_pr_ship_retry
    return commit_pr_ship_retry(['git', '-C', repo, *argv], repo)


def _project_release_gh(repo: str, *argv: str) -> str:
    from clacoto.commit_.commit_pr_ship import commit_pr_ship_retry
    return commit_pr_ship_retry(['gh', *argv], repo)


def _project_release_pr_url(repo: str, number) -> str:
    try:
        out = _project_release_gh(repo, 'pr', 'view', str(number), '--json', 'url')
        return json.loads(out).get('url', '')
    except Exception:                                     # the url is a report detail, not a step
        return ''


# ----------------------------------------------------------------------------

def _main(argv=None) -> int:
    """CLI: python3 -m clacoto.project.project_release plan|status|run <task> [--until step] [--env X]."""
    parser = argparse.ArgumentParser(prog='project_release',
                                     description='A task release over services: plan, status, step')
    parser.add_argument('cmd', choices=('plan', 'status', 'run'))
    parser.add_argument('task', help='the task key (the branch name by the project convention)')
    parser.add_argument('--until', default='', help='the step: ' + ', '.join(PROJECT_RELEASE_STEPS))
    parser.add_argument('--env', default='', help='the environment for deploy/verify')
    parser.add_argument('--services', default='', help='a comma-separated list of services')
    parser.add_argument('--apply', action='store_true', help='execute (dry-run by default)')
    parser.add_argument('--yes-prod', action='store_true', dest='yes_prod',
                        help='the confirmation of a deploy into production')
    parser.add_argument('--root', default='.', help='the project root')
    ns = parser.parse_args(argv)

    flow = project_release_flow(ns.root)
    if flow is None:
        print(f'there is no flow: declare {PROJECT_TOOLS_RELEASE_FILE} '
              f'(clacoto_release_flow)', file=sys.stderr)
        return 2
    services = tuple(s for s in ns.services.split(',') if s)
    try:
        if ns.cmd == 'plan':
            print(project_release_text(flow.plan(ns.task, services, ns.env), ns.task, dry=False))
            return 0
        if ns.cmd == 'status':
            print(project_release_text(flow.status(ns.task, services, ns.env), ns.task, dry=False))
            return 0
        steps = flow.run(ns.task, until=ns.until, env=ns.env, services=services,
                         yes_prod=ns.yes_prod, apply=ns.apply)
    except NotImplementedError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (ValueError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(project_release_text(steps, ns.task, dry=not ns.apply))
    return 0


if __name__ == '__main__':
    sys.exit(_main())
