"""`project_release_test`: the plan/status/run of a release over an imaginary GitHub layer.

There is no network: `GithubOps` is replaced wholesale (FakeGithub), git is not called, the run
 traces go to tmp. The services and environments are of an imaginary shop.
"""
import sys

import pytest

import clacoto.project.project_release as release_module
from clacoto.project.project_env import EnvRegistry
from clacoto.project.project_release import (GithubOps, ReleaseFlow, ReleaseStep, _main,
                                      project_release_flow, project_release_text)
from clacoto.project.project_services import ServiceRegistry


class FakeGithub(GithubOps):
    """A GitHub made of dictionaries: branches, PRs, checks, tags; merge moves the base head."""

    def __init__(self):
        self.branches = {}                     # (repo, branch) -> sha
        self.heads = {}                        # (repo, 'heads/master') -> sha
        self.prs = {}                          # (repo, head, base) -> {'number','state'}
        self.checks = {}                       # sha -> 'success' | 'pending'
        self.tagmap = {}                       # repo -> {tag: sha}
        self.log = []
        self._next = 100

    def branch_sha(self, repo, branch):
        return self.branches.get((repo, branch), '')

    def head_sha(self, repo, ref):
        return self.heads.get((repo, ref), '')

    def create_branch(self, repo, branch, from_ref):
        self.log.append(('branch', repo))
        self.branches[(repo, branch)] = self.heads.get((repo, f'heads/{from_ref}'), 'b' * 40)

    def pr_ensure(self, repo, head, base, title):
        key = (repo, head, base)
        if key not in self.prs:
            self.log.append(('pr', repo))
            self._next += 1
            self.prs[key] = {'number': self._next, 'state': 'open'}
        return {'number': self.prs[key]['number'], 'url': '', 'state': self.prs[key]['state']}

    def pr_state(self, repo, head, base):
        return self.prs.get((repo, head, base), {}).get('state', '')

    def pr_merge(self, repo, number):
        self.log.append(('merge', repo))
        for (r, head, base), pr in self.prs.items():
            if r == repo and pr['number'] == number:
                pr['state'] = 'merged'
                self.heads[(repo, f'heads/{base}')] = self.branches[(repo, head)]

    def checks_pass(self, repo, sha):
        return self.checks.get(sha) == 'success'

    def tags(self, repo):
        return dict(self.tagmap.get(repo, {}))

    def tag_create(self, repo, tag, sha, message):
        self.log.append(('tag', repo))
        self.tagmap.setdefault(repo, {})[tag] = sha

    def contains(self, repo, ref, sha):
        return bool(sha) and self.head_sha(repo, 'heads/master') == sha


class ShopFlow(ReleaseFlow):
    """The project flow: only it knows deploy/verify."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.deployed = []

    def deploy(self, service, env):
        self.deployed.append((service, env))
        return f'{service}@{env}'

    def verify(self, service, env):
        return f'{service}@{env} ok'


# ------------------------------------------------------------------ the plan

def test_plan_phase_first_order_and_env():
    flow = _flow()
    steps = flow.plan('SHOP-1', env='stage')
    assert [s.step for s in steps] == ['branch', 'branch', 'pr', 'pr', 'checks', 'checks',
                                        'merge', 'merge', 'tag', 'tag', 'deploy', 'deploy',
                                        'verify', 'verify']
    assert all(s.env == 'stage' for s in steps if s.step in ('deploy', 'verify'))
    assert all(s.env == '' for s in steps if s.step in ('branch', 'merge'))


def test_services_for_branch_presence():
    gh = FakeGithub()
    flow = _flow(gh)
    assert flow.services_for('SHOP-1') == ['orders', 'pay']          # no branches — all of them
    gh.branches[('/r/orders', 'SHOP-1')] = 'a' * 40
    assert flow.services_for('SHOP-1') == ['orders']
    assert flow.services_for('SHOP-1', ('pay',)) == ['pay']
    with pytest.raises(ValueError):                                   # a foreign service is not there
        flow.services_for('SHOP-1', ('ghost',))


# ---------------------------------------------------------------- the status

def test_status_detects_done_steps():
    gh = FakeGithub()
    flow = _flow(gh)
    gh.heads[('/r/orders', 'heads/master')] = 'm' * 40
    gh.branches[('/r/orders', 'SHOP-1')] = 'a' * 40
    gh.prs[('/r/orders', 'SHOP-1', 'master')] = {'number': 7, 'state': 'open'}
    gh.checks['a' * 40] = 'success'
    got = {s.step: s.done for s in flow.status('SHOP-1', ('orders',))}
    assert got == {'branch': True, 'pr': True, 'checks': True, 'merge': False,
                   'tag': False, 'deploy': False, 'verify': False}
    gh.prs[('/r/orders', 'SHOP-1', 'master')]['state'] = 'merged'
    gh.heads[('/r/orders', 'heads/master')] = 'a' * 40
    got = {s.step: (s.done, s.detail) for s in flow.status('SHOP-1', ('orders',))}
    assert got['merge'][0] is True and got['tag'][0] is False
    gh.tag_create('/r/orders', 'v9.9.9', 'a' * 40, '')
    tag = [s for s in flow.status('SHOP-1', ('orders',)) if s.step == 'tag'][0]
    assert tag.done and tag.detail == 'v9.9.9'


def test_status_deploy_state_hook():
    gh = FakeGithub()
    flow = ShopFlow(services=ServiceRegistry(services={'orders': {'path': '/r/o'}}),
                    github=gh)
    flow.deploy_state = lambda service, env: 'v1.2.3'
    step = [s for s in flow.status('SHOP-1', ('orders',), env='stage') if s.step == 'deploy'][0]
    assert step.done and step.detail == 'v1.2.3'


# ----------------------------------------------------------------- the run

def test_run_dry_changes_nothing(tmp_path):
    gh = FakeGithub()
    flow = _flow(gh, repos_root='')
    steps = flow.run('SHOP-1', until='pr', services=('orders',), apply=False)
    assert gh.log == [] and [s.step for s in steps] == ['branch', 'pr']


def test_run_until_merge_and_idempotent_repeat(tmp_path):
    gh = FakeGithub()
    flow = _flow(gh)
    gh.heads[('/r/orders', 'heads/master')] = 'm' * 40
    gh.checks['m' * 40] = 'success'                    # the branch is created from master
    steps = flow.run('SHOP-1', until='merge', services=('orders',), apply=True)
    assert [s for s in steps if s.step == 'checks'][0].done
    assert gh.prs[('/r/orders', 'SHOP-1', 'master')]['state'] == 'merged'
    assert gh.log == [('branch', '/r/orders'), ('pr', '/r/orders'), ('merge', '/r/orders')]
    gh.log.clear()
    flow.run('SHOP-1', until='merge', services=('orders',), apply=True)
    assert gh.log == []                                # a repeat does nothing


def test_repeat_after_the_merged_branch_is_deleted_does_nothing():
    """A repeat run creates the branch and the PR again once the merged branch is deleted."""
    gh = FakeGithub()
    flow = _flow(gh)
    gh.heads[('/r/orders', 'heads/master')] = 'm' * 40
    gh.prs[('/r/orders', 'SHOP-1', 'master')] = {'number': 7, 'state': 'merged'}
    assert flow.services_for('SHOP-1') == ['orders']
    steps = flow.run('SHOP-1', until='merge', apply=True)
    assert gh.log == [] and all(s.done for s in steps)


def test_new_commits_after_a_merged_pr_are_not_merged_yet():
    """An earlier merged PR passes for the merge of a branch that has new commits."""
    gh = FakeGithub()
    flow = _flow(gh)
    gh.heads[('/r/orders', 'heads/master')] = 'm' * 40
    gh.branches[('/r/orders', 'SHOP-1')] = 'n' * 40
    gh.prs[('/r/orders', 'SHOP-1', 'master')] = {'number': 7, 'state': 'merged'}
    merge = [s for s in flow.status('SHOP-1', ('orders',)) if s.step == 'merge'][0]
    assert not merge.done


@pytest.mark.parametrize('answer, state', [('OPEN', 'open'), ('MERGED', 'merged'), ('CLOSED', '')])
def test_pr_state_reads_the_upper_case_answer_of_gh(monkeypatch, answer, state):
    """The upper-case state of gh reads as no PR at all."""
    monkeypatch.setattr(release_module, '_project_release_gh',
                        lambda repo, *argv: '[{"number": 7, "state": "%s"}]' % answer)
    assert GithubOps().pr_state('/r/orders', 'SHOP-1', 'master') == state


def test_run_stops_on_pending_checks():
    gh = FakeGithub()
    flow = _flow(gh)
    gh.heads[('/r/orders', 'heads/master')] = 'm' * 40
    gh.checks['m' * 40] = 'pending'
    with pytest.raises(ValueError):
        flow.run('SHOP-1', until='merge', services=('orders',), apply=True)


def test_run_prod_deploy_needs_yes_prod():
    gh = FakeGithub()
    gh.heads[('/r/o', 'heads/master')] = 'm' * 40
    gh.checks['m' * 40] = 'success'
    flow = ShopFlow(services=ServiceRegistry(services={'orders': {'path': '/r/o'}}),
                    env_reg=EnvRegistry(envs=('stage', 'prod'), key_prefix='shop'),
                    github=gh, default_env='prod')
    with pytest.raises(ValueError):
        flow.run('SHOP-1', until='deploy', services=('orders',), apply=True)
    assert flow.deployed == [] and gh.log == []        # the refusal comes before the first outward step
    flow.run('SHOP-1', until='deploy', services=('orders',), yes_prod=True, apply=True)
    assert flow.deployed == [('orders', 'prod')]


def test_run_deploy_needs_env_and_project_hook(tmp_path):
    gh = FakeGithub()
    gh.heads[('/r/orders', 'heads/master')] = 'm' * 40
    gh.checks['m' * 40] = 'success'
    flow = _flow(gh)
    with pytest.raises(ValueError):                    # no environment in --env nor in default
        flow.run('SHOP-1', until='deploy', services=('orders',), apply=True)
    flow.default_env = 'stage'
    with pytest.raises(NotImplementedError):           # deploy is not declared
        flow.run('SHOP-1', until='deploy', services=('orders',), apply=True)


def test_run_unknown_until_lists_steps():
    flow = _flow()
    with pytest.raises(ValueError) as err:
        flow.run('SHOP-1', until='launch')
    assert 'branch' in str(err.value)


def test_run_saves_step_artifact(tmp_path, monkeypatch):
    saved = []
    monkeypatch.setattr(release_module, 'project_run_save',
                        lambda payload, **kw: saved.append(payload))
    gh = FakeGithub()
    gh.heads[('/r/orders', 'heads/master')] = 'm' * 40
    flow = _flow(gh)
    flow.run('SHOP-1', until='branch', services=('orders',), apply=True)
    assert saved[0] == {'task': 'SHOP-1', 'service': 'orders', 'step': 'branch',
                        'env': '', 'detail': 'm' * 8}


# ------------------------------------------------------------ tags and text

def test_next_tag_semver_bump():
    gh = FakeGithub()
    flow = _flow(gh)
    assert flow.next_tag('orders') == 'v1.0.0'
    gh.tagmap['/r/orders'] = {'v1.2.3': 'x', 'v1.10.0': 'y', 'old-name': 'z'}
    assert flow.next_tag('orders') == 'v1.10.1'


def test_text_marks_dry_run():
    text = project_release_text([ReleaseStep(service='orders', step='branch', done=True)],
                                'SHOP-1', dry=True)
    assert 'SHOP-1' in text and '✅' in text and 'dry-run' in text


# ------------------------------------------------- the project declaration and CLI

PROJECT_FILE = """
from project_.project_env import EnvRegistry
from project_.project_release import ReleaseFlow
from project_.project_services import ServiceRegistry

class _ShopFlow(ReleaseFlow):
    def deploy(self, service, env):
        return 'done'

def clacoto_release_flow():
    return _ShopFlow(services=ServiceRegistry(services={'orders': {'path': '/srv/shop/orders'}}),
                     env_reg=EnvRegistry(envs=('stage', 'prod'), key_prefix='shop'),
                     default_env='stage')
"""


def test_flow_from_project_file(tmp_path):
    folder = tmp_path / 'src/clacoto_'
    folder.mkdir(parents=True)
    (folder / '__init__.py').write_text('', encoding='utf-8')
    (folder / 'clacoto_release.py').write_text(PROJECT_FILE, encoding='utf-8')
    flow = project_release_flow(tmp_path)
    assert isinstance(flow, ReleaseFlow) and flow.default_env == 'stage'
    assert project_release_flow(tmp_path / 'nowhere') is None


def test_cli_plan_status_and_checks(tmp_path, monkeypatch, capsys):
    """The release CLI plans and reports checks; a missing flow and bad args refuse."""
    monkeypatch.setattr(release_module, 'project_release_flow', lambda root: None)
    assert _main(['plan', 'SHOP-1']) == 2              # the flow is not declared
    flow = _flow(FakeGithub())
    flow.run = lambda *a, **kw: [ReleaseStep(service='orders', step='branch')]
    monkeypatch.setattr(release_module, 'project_release_flow', lambda root: flow)
    assert _main(['plan', 'SHOP-1']) == 0
    assert 'branch' in capsys.readouterr().out
    assert _main(['status', 'SHOP-1']) == 0
    monkeypatch.setattr(release_module, 'project_release_flow',
                        lambda root: _flow(default_env='prod'))
    assert _main(['run', 'SHOP-1', '--until', 'deploy', '--apply']) == 1   # prod without --yes-prod
    assert '--yes-prod' in capsys.readouterr().err
    assert _main(['run', 'SHOP-1', '--until', 'nope']) == 1                # there is no such step


def test_unknown_env_is_refused_not_treated_as_non_prod():
    """A typo in `--env` while an environment registry exists — a refusal before the first action, not a deploy without --yes-prod."""
    from clacoto.project.project_env import EnvRegistry
    from clacoto.project.project_release import ReleaseFlow

    flow = ReleaseFlow(services=None, env_reg=EnvRegistry(envs=['stage', 'prod'], hosts={}))
    with pytest.raises(ValueError):
        flow._is_prod('production')
    assert flow._is_prod('prod') is True and flow._is_prod('stage') is False


def _flow(github=None, **kw):
    reg = ServiceRegistry(services={'orders': {'path': '/r/orders'},
                                    'pay': {'path': '/r/pay'}})
    envs = EnvRegistry(envs=('stage', 'prod'), key_prefix='shop')
    return ReleaseFlow(services=reg, env_reg=envs, github=github or FakeGithub(), **kw)


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q']))
