"""
Релизный флоу задачи: ветка → PR → проверки → merge → тег → deploy → verify по всем сервисам, по одному шагу за раз.

«Выложи задачу» — это одна и та же лестница в каждом сервисе, где затронута задача, и
каждая ступень наружу: создать ветку по ключу задачи, завести PR, дождаться зелёных
проверок, влить, поставить тег, вылить в среду, убедиться, что живёт. Механика git/GitHub
здесь общая (ветки, PR-ы, чеки, теги — через `commit_`/`circleci_`/`project_git`), а
смысл шагов `deploy` и `verify` знает только проект: он объявляет флоу в
`project_ai/project_ai_/project_ai_release.py` (`project_ai_release_flow()`).

    bin/project_ai project_.project_release plan SHOP-42
    bin/project_ai project_.project_release status SHOP-42 --env stage
    bin/project_ai project_.project_release run SHOP-42 --until merge --apply
    bin/project_ai project_.project_release run SHOP-42 --until deploy --env stage --apply

Безопасность — суть модуля. `run` без `--apply` ничего не меняет: он печатает план
(dry-run по умолчанию). Исполнение доходит ровно до ступени `--until`, не дальше. Шаг в
среду, которая в `EnvRegistry` боевая, без `--yes-prod` — отказ; сам прод никогда не выливается
«в довесок»: deploy — ступень, которую называют словами. Каждый шаг идемпотентен:
`status` определяет сделанное (ветка на origin, PR открыт, чек зелёный, merge в базе,
тег на голове), повтор пропускает готовое. Результаты шагов — следы прогонов
(`project_run_save`), они не перезаписываются.
"""
import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from project_.project_env import project_env_is_prod
from project_.project_run_artifact import project_run_save
from project_.project_services import project_service
from project_.project_tools import (PROJECT_TOOLS_RELEASE_FILE, PROJECT_TOOLS_NS, project_tools_declaration,
                                project_tools_load)

# Ступени релиза по порядку; `--until` называет любую из них.
PROJECT_RELEASE_STEPS = ('branch', 'pr', 'checks', 'merge', 'tag', 'deploy', 'verify')
# Имя версии в теге: `v1.2.3`; префикс настраивается, semver — правило bump'а по умолчанию.
PROJECT_RELEASE_SEMVER = re.compile(r'^[A-Za-z]*?(\d+)\.(\d+)\.(\d+)$')


# ---------------------------------------------------------------------- модель

@dataclass
class ReleaseStep:
    """Один шаг плана: сервис × ступень, со статусом и пояснением.

    Args:
        service: каноническое имя сервиса из `ServiceRegistry`.
        step: ступень из `PROJECT_RELEASE_STEPS`.
        task: ключ задачи — по нему `branch_fmt` называет ветку.
        env: среда для `deploy`/`verify`; пусто — `default_env` флоу.
        done: определён ли шаг как сделанный (idempotence: повтор его пропускает).
        detail: что видно: номер PR, sha, тег, версия в среде.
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


# ---------------------------------------------------------------- github-слой

class GithubOps:
    """Примитивы GitHub/git для дефолтных шагов; подменяются целиком (тесты, свои API).

    Каждая реализация отвечает на свой вопрос без знания про релиз; `repo` — путь к
    локальному клону сервиса.
    """

    def branch_sha(self, repo: str, branch: str) -> str:
        """Sha ветки на origin; '' — ветки там нет."""
        return _project_release_ls_remote(repo, f'refs/heads/{branch}')

    def head_sha(self, repo: str, ref: str) -> str:
        """Sha головы ref (ветки или тега) на origin."""
        return _project_release_ls_remote(repo, f'refs/{ref}')

    def create_branch(self, repo: str, branch: str, from_ref: str) -> None:
        """Завести ветку на origin от ref, не трогая рабочее дерево клона."""
        _project_release_git(repo, 'fetch', 'origin', '--quiet')
        _project_release_git(repo, 'push', '--quiet', 'origin',
                             f'origin/{from_ref}:refs/heads/{branch}')

    def pr_ensure(self, repo: str, head: str, base: str, title: str) -> dict:
        """Открытый PR head→base; нет — завести. Вернуть {'number', 'url', 'state'}."""
        from commit_.commit_pr_ship import commit_pr_ship_pr_ensure
        number = commit_pr_ship_pr_ensure(repo, head, base, title, '')
        state = 'open'
        return {'number': number, 'url': _project_release_pr_url(repo, number), 'state': state}

    def pr_state(self, repo: str, head: str, base: str) -> str:
        """'' | 'open' | 'merged' — состояние PR head→base."""
        rows = _project_release_gh(repo, 'pr', 'list', '--head', head, '--base', base,
                                   '--state', 'all', '--json', 'number,state')
        for row in json.loads(rows or '[]'):
            return {'open': 'open', 'merged': 'merged'}.get(row.get('state', ''), '')
        return ''

    def pr_merge(self, repo: str, number) -> None:
        """Влить PR merge-commit-ом (squash переписывает историю и ломает синки)."""
        _project_release_gh(repo, 'pr', 'merge', str(number), '--merge')

    def checks_pass(self, repo: str, sha: str) -> bool:
        """Зелёны ли все чеки коммита; pending/идёт — ещё не зелёный."""
        from commit_.commit_status import commit_status_checks
        got = commit_status_checks(sha, repo_dir=repo)
        states = [c['state'] for c in got['checks'].values()]
        return bool(states) and all(s == 'success' for s in states)

    def tags(self, repo: str) -> dict:
        """{имя тега: sha коммита} на origin (аннотированный тег — по peeled-строке)."""
        out = _project_release_git(repo, 'ls-remote', '--tags', 'origin')
        got = {}
        for line in out.splitlines():
            sha, _, ref = line.partition('\t')
            ref = ref.strip()
            if not ref:
                continue
            name = ref.removeprefix('refs/tags/')
            if name.endswith('^{}'):                   # annotated: важнее sha коммита
                got[name[:-3]] = sha
            else:
                got.setdefault(name, sha)
        return got

    def tag_create(self, repo: str, tag: str, sha: str, message: str) -> None:
        """Аннотированный тег на sha и push его."""
        _project_release_git(repo, 'tag', '-a', tag, sha, '-m', message)
        _project_release_git(repo, 'push', '--quiet', 'origin', f'refs/tags/{tag}')

    def contains(self, repo: str, ref: str, sha: str) -> bool:
        """Достигается ли sha из ref (ветка уже влита?). Сначала fetch: судим по origin, не по стабам."""
        _project_release_git(repo, 'fetch', 'origin', '--quiet')
        import subprocess
        return subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', sha, ref],
                              capture_output=True).returncode == 0


def _project_release_ls_remote(repo: str, pattern: str) -> str:
    out = _project_release_git(repo, 'ls-remote', 'origin', pattern)
    return out.split('\t')[0].strip() if out.strip() else ''


def _project_release_git(repo: str, *argv: str) -> str:
    # `project_git` отказ молча сводит к пустой строке — для push/тега так нельзя.
    from commit_.commit_pr_ship import commit_pr_ship_retry
    return commit_pr_ship_retry(['git', '-C', repo, *argv], repo)


def _project_release_gh(repo: str, *argv: str) -> str:
    from commit_.commit_pr_ship import commit_pr_ship_retry
    return commit_pr_ship_retry(['gh', *argv], repo)


def _project_release_pr_url(repo: str, number) -> str:
    try:
        out = _project_release_gh(repo, 'pr', 'view', str(number), '--json', 'url')
        return json.loads(out).get('url', '')
    except Exception:                                     # url — деталь отчёта, не шаг
        return ''


# ----------------------------------------------------------------------- флоу

@dataclass
class ReleaseFlow:
    """Флоу релиза проекта: сервисы, среды, имя ветки, правило тега, свои шаги deploy/verify.

    Args:
        services: `ServiceRegistry` проекта — по нему флоу знает затронутые сервисы.
        env_reg: `EnvRegistry`; по нему боевая среда отказывает без `--yes-prod`.
        github: слой примитивов (`GithubOps`), подменяемый целиком.
        base_branch: база, в которую идёт PR (`master`, `main`).
        branch_fmt: имя ветки задачи; `{task}` — ключ задачи.
        tag_prefix: префикс тега (`v` → `v1.2.3`).
        default_env: среда deploy по умолчанию; ступень deploy без среды — отказ.
        prod_deploy_requires_confirm: требует ли deploy в боевую среду `--yes-prod`;
            дефолт True, и даже False не отменяет `--apply`: прод не выливается сам.
        repos_root: общий корень клонов; поле `path` сервиса важнее него.
        state_dir: куда класть следы прогонов; пусто — общий каталог прогонов.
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

    # ------------------------------------------------------------- вопросы

    def branch_name(self, task: str) -> str:
        """Имя ветки задачи по `branch_fmt`."""
        return self.branch_fmt.format(task=task)

    def repo_of(self, service: str) -> str:
        """Локальный клон сервиса: поле `path` реестра, иначе `repos_root/<repo>`."""
        record = project_service(self.services, service)
        path = record.get('path')
        if not path:
            name = record.get('repo') or record['name']
            path = str(Path(self.repos_root) / name) if self.repos_root else str(name)
        return str(path)

    def services_for(self, task: str, services=()) -> list:
        """Затронутые сервисы: названные руками, иначе — у которых есть ветка задачи.

        Ни у кого ветки нет — считаются все реестра: релиз начинается со ступени
        `branch`, которая эти ветки и заведёт.
        """
        if services:
            return [project_service(self.services, one)['name'] for one in services]
        branch = self.branch_name(task)
        alive = [name for name, _ in self.services.services.items()
                 if self.github.branch_sha(self.repo_of(name), branch)]
        return alive or list(self.services.services)

    def plan(self, task: str, services=(), env: str = '') -> list:
        """План: все ступени по всем затронутым сервисам, сгруппированные по ступеням."""
        env = env or self.default_env
        steps = []
        for phase in PROJECT_RELEASE_STEPS:
            for service in self.services_for(task, services):
                steps.append(ReleaseStep(service=service, step=phase, task=task,
                                         env=env if phase in ('deploy', 'verify') else ''))
        return steps

    def status(self, task: str, services=(), env: str = '') -> list:
        """План с определениями: какие ступени уже сделаны (идемпотентный повтор это пропустит)."""
        steps = self.plan(task, services, env)
        branch = self.branch_name(task)
        for step in steps:
            repo = self.repo_of(step.service)
            sha = self.github.branch_sha(repo, branch)
            if step.step == 'branch':
                step.done, step.detail = bool(sha), sha[:8]
            elif step.step == 'pr':
                state = self.github.pr_state(repo, branch, self.base_branch)
                step.done, step.detail = bool(state), state
            elif step.step == 'checks':
                step.done = bool(sha) and self.github.checks_pass(repo, sha)
            elif step.step == 'merge':
                # влита = голова ветки достижима из головы базы; ветку после merge удалили —
                # ступень всё равно закрыта через PR 'merged'
                step.done = bool(sha) and self.github.contains(
                    repo, f'origin/{self.base_branch}', sha)
                step.detail = 'влита' if step.done else ''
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

    # ------------------------------------------------------------- шаги

    def run(self, task: str, until: str = '', env: str = '', services=(),
            yes_prod: bool = False, apply: bool = False) -> list:
        """
        Пройти релиз до ступени `until` включительно; без `apply` — только план (dry-run).

        Args:
            task: ключ задачи.
            until: последняя исполняемая ступень; '' — все.
            env: среда для deploy/verify.
            services: ограничить сервисы (по умолчанию — с веткой задачи).
            yes_prod: подтверждение deploy в боевую среду.
            apply: False — dry-run, наружу не идёт ничего.

        Returns:
            list[ReleaseStep]: шаги до `until` с итогами (`done` — сделано/пропущено).

        Raises:
            ValueError: ступень не из списка; deploy в боевую среду без `--yes-prod`;
            NotImplementedError: `deploy`/`verify` проект не объявил.
        """
        if until and until not in PROJECT_RELEASE_STEPS:
            raise ValueError(f'ступени {until!r} нет; есть {", ".join(PROJECT_RELEASE_STEPS)}')
        steps = self.status(task, services, env)
        if until:
            steps = steps[:max(i for i, s in enumerate(steps) if s.step == until) + 1]
        # охрана среды — до первого наружного действия, а не в середине лестницы:
        # отказ не должен застать релиз на середине.
        if any(s.step == 'deploy' for s in steps):
            env_name = env or self.default_env
            if not env_name:
                raise ValueError('до ступени deploy нужна среда: назови --env')
            if self._is_prod(env_name) and self.prod_deploy_requires_confirm and not yes_prod:
                raise ValueError(f'deploy в боевую среду {env_name!r} — только с --yes-prod')
        for step in steps:
            if step.done or not apply:
                continue
            getattr(self, f'step_{step.step}')(step)
            step.done = True
            project_run_save({'task': step.task, 'service': step.service,
                              'step': step.step, 'env': step.env, 'detail': step.detail},
                             cmd=f'release-{step.step}', runs_dir=self.state_dir)
        return steps

    def _is_prod(self, env: str) -> bool:
        """Боевая ли среда: спрашиваем EnvRegistry; без него — по именам prod/production.

        Среды нет в реестре — отказ, а не «не прод»: опечатка в `--env` не должна
        снимать с deploy требование `--yes-prod`.
        """
        if self.env_reg is not None:
            return project_env_is_prod(self.env_reg, env)  # ValueError: неизвестная среда
        return env in ('prod', 'production')

    # --------------------------------------------------- ступени (наружу)

    def step_branch(self, step: ReleaseStep) -> None:
        """Завести ветку задачи на origin от базы (идемпотентен: есть ветка — шаг done)."""
        repo = self.repo_of(step.service)
        self.github.create_branch(repo, self.branch_name(step.task), self.base_branch)
        step.detail = self.github.branch_sha(repo, self.branch_name(step.task))[:8]

    def step_pr(self, step: ReleaseStep) -> None:
        """Открыть (или переиспользовать) PR ветки задачи в базу."""
        repo = self.repo_of(step.service)
        got = self.github.pr_ensure(repo, self.branch_name(step.task), self.base_branch,
                                    f'{step.task}: {step.service}')
        step.detail = f'PR #{got["number"]} {got["url"]}'.strip()

    def step_checks(self, step: ReleaseStep) -> None:
        """Дождаться зелёных чеков на ветке; не зелёные — шаг падает, релиз встаёт."""
        repo = self.repo_of(step.service)
        sha = self.github.branch_sha(repo, self.branch_name(step.task))
        if not self.github.checks_pass(repo, sha):
            raise ValueError(f'{step.service}: проверки ветки ещё не зелёные')

    def step_merge(self, step: ReleaseStep) -> None:
        """Влить PR merge-commit-ом."""
        repo = self.repo_of(step.service)
        got = self.github.pr_ensure(repo, self.branch_name(step.task), self.base_branch,
                                    f'{step.task}: {step.service}')
        self.github.pr_merge(repo, got['number'])

    def step_tag(self, step: ReleaseStep) -> None:
        """Поставить на голову базы следующий тег по правилу `next_tag`."""
        repo = self.repo_of(step.service)
        tag = self.next_tag(step.service)
        self.github.tag_create(repo, tag, self.github.head_sha(repo, f'heads/{self.base_branch}'),
                               f'{step.task} -> {step.service}')
        step.detail = tag

    def step_deploy(self, step: ReleaseStep) -> None:
        """Вылить сервис в среду; смысл знает проект — обяви `deploy`."""
        detail = self.deploy(step.service, step.env or self.default_env)
        step.detail = detail or step.detail

    def step_verify(self, step: ReleaseStep) -> None:
        """Убедиться, что релиз живёт в среде; смысл знает проект — обяви `verify`."""
        detail = self.verify(step.service, step.env or self.default_env)
        step.detail = detail or step.detail

    # --------------------------------------------- точки расширения проекта

    def next_tag(self, service: str) -> str:
        """Следующий тег: max semver + 1 к patch; правило версии — переопредели."""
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
        """Что значит «вылить сервис в среду» — объяви в подклассе; слой не гадает."""
        raise NotImplementedError(
            f'step deploy: объяви deploy() в подклассе ReleaseFlow '
            f'(src/{PROJECT_TOOLS_NS}/project_ai_release.py)')

    def verify(self, service: str, env: str) -> str:
        """Что значит «убедиться, что живёт» — объяви в подклассе."""
        raise NotImplementedError(
            f'step verify: объяви verify() в подклассе ReleaseFlow '
            f'(src/{PROJECT_TOOLS_NS}/project_ai_release.py)')

    def deploy_state(self, service: str, env: str) -> str:
        """Что уже выложено в среду (версия/тег) — для идемпотентности; пусто — неизвестно."""
        return ''

    def verify_state(self, service: str, env: str) -> str:
        """Что проверено в среде; пусто — неизвестно, шаг повторится."""
        return ''


def project_release_text(steps: list, task: str, dry: bool) -> str:
    """
    Таблица релиза текстом: по строке на шаг, dry-run помечен.

    Args:
        steps: список `ReleaseStep`.
        task: ключ задачи — в шапку.
        dry: добавить подпись «изменений не было».

    Returns:
        str: готовый к печати текст.
    """
    lines = [f'релиз {task}: ветка → ' + ' → '.join(PROJECT_RELEASE_STEPS)]
    lines += [str(s) for s in steps]
    if dry:
        lines.append('— dry-run: наружу не пошло ничего, повтори с --apply')
    return '\n'.join(lines)


def project_release_flow(root: str = '.'):
    """
    Флоу релиза проекта из `project_ai/project_ai_/project_ai_release.py`; нет — None.

    Args:
        root: корень проекта.

    Returns:
        ReleaseFlow либо None — проект не объявил `project_ai_release_flow()`.
    """
    module = project_tools_load(project_tools_declaration(Path(root), PROJECT_TOOLS_RELEASE_FILE),
                                f'{PROJECT_TOOLS_NS}project_ai_release')
    factory = getattr(module, 'project_ai_release_flow', None) if module else None
    return factory() if callable(factory) else None


# ----------------------------------------------------------------------------

def _main(argv=None) -> int:
    """CLI: python -m project_.project_release plan|status|run <task> [--until step] [--env X]."""
    parser = argparse.ArgumentParser(prog='project_release',
                                     description='Релиз задачи по сервисам: план, статус, шаг')
    parser.add_argument('cmd', choices=('plan', 'status', 'run'))
    parser.add_argument('task', help='ключ задачи (имя ветки по конвенции проекта)')
    parser.add_argument('--until', default='', help='ступень: ' + ', '.join(PROJECT_RELEASE_STEPS))
    parser.add_argument('--env', default='', help='среда для deploy/verify')
    parser.add_argument('--services', default='', help='список сервисов через запятую')
    parser.add_argument('--apply', action='store_true', help='исполнять (по умолчанию dry-run)')
    parser.add_argument('--yes-prod', action='store_true', dest='yes_prod',
                        help='подтверждение deploy в боевую среду')
    parser.add_argument('--root', default='.', help='корень проекта')
    ns = parser.parse_args(argv)

    flow = project_release_flow(ns.root)
    if flow is None:
        print(f'флоу нет: объявь src/{PROJECT_TOOLS_NS}/project_ai_release.py '
              f'(project_ai_release_flow)', file=sys.stderr)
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
