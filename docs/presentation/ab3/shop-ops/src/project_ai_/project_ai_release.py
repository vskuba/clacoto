"""Релизный флоу shop-ops: две сервисные репы, подменный PR-слой, deploy в среду.

Ступени и механика общие (`project_.project_release`); проект отвечает на три вопроса:
как зовётся ветка задачи, когда тег готов и что значит «вылить»/«убедиться». GitHub
в стенде подменный — примитивы `GithubOps` заменены целиком на `bin/pr` (локальные
голые репозитории `remotes/`), даты коммитов фиксированы, хеши предсказуемы.

    bin/project_ai project_.project_release run SHOP-77 --env stage --until deploy --apply
    bin/project_ai project_.project_release status SHOP-77 --env stage
"""
import json
import subprocess
from pathlib import Path

from project_.project_release import GithubOps, ReleaseFlow
from project_.project_services import ServiceRegistry

from project_ai_.project_ai_env import SHOPOPS_ENV

ROOT = Path(__file__).resolve().parents[2]


class StandOps(GithubOps):
    """PR-слой стенда: ветки — git ls-remote, PR и теги — `bin/pr`."""

    def _pr(self, sub: str, repo: str, *rest: str) -> str:
        """Один вызов подменного GitHub: `bin/pr <команда> <репо> …`."""
        proc = subprocess.run([str(ROOT / 'bin' / 'pr'), sub, repo, *rest], cwd=ROOT,
                              capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip() or f'bin/pr {sub} не удалось')
        return proc.stdout.strip()

    def pr_ensure(self, repo: str, head: str, base: str, title: str) -> dict:
        number = self._pr('ensure', Path(repo).name, head, base, title)
        return {'number': int(number), 'url': '', 'state': 'open'}

    def pr_state(self, repo: str, head: str, base: str) -> str:
        return self._pr('state', Path(repo).name, head, base)

    def pr_merge(self, repo: str, number) -> None:
        self._pr('merge', Path(repo).name, str(number))

    def checks_pass(self, repo: str, sha: str) -> bool:
        return self._pr('checks', Path(repo).name, sha) == 'success'

    def tag_create(self, repo: str, tag: str, sha: str, message: str) -> None:
        self._pr('tag', Path(repo).name, tag, sha, message)


class ShopOpsFlow(ReleaseFlow):
    """Выкладка shop-ops: deploy — метка в `deploy/<среда>/<сервис>.json`, verify — сверка метки."""

    def released_tag(self, service: str) -> str:
        """Тег, стоящий на голове базы: именно он уехал в среду, а не «следующий»."""
        repo = self.repo_of(service)
        base = self.github.head_sha(repo, f'heads/{self.base_branch}')
        return next((name for name, sha in sorted(self.github.tags(repo).items())
                     if sha == base), '')

    def deploy(self, service: str, env: str) -> str:
        tag = self.released_tag(service)
        if not tag:
            raise ValueError(f'{service}: на голове {self.base_branch} тега нет — '
                             'ступень tag ещё не пройдена')
        path = ROOT / 'deploy' / env / f'{service}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'env': env, 'service': service, 'tag': tag},
                                   ensure_ascii=False) + '\n')
        return f'{service}@{env} → {tag}'

    def verify(self, service: str, env: str) -> str:
        tag, want = self.deploy_state(service, env), self.released_tag(service)
        if tag != want:
            raise ValueError(f'{service}@{env}: в среде {tag or "ничего"}, ждали {want}')
        return f'{service}@{env} на {tag}'

    def deploy_state(self, service: str, env: str) -> str:
        path = ROOT / 'deploy' / env / f'{service}.json'
        if not path.exists():
            return ''
        return json.loads(path.read_text()).get('tag', '')


def project_ai_release_flow():
    return ShopOpsFlow(
        services=ServiceRegistry(services={
            'orders': {'repo': 'shop-ops-orders', 'database': 'orders'},
            'billing': {'repo': 'shop-ops-billing', 'database': 'orders'},
        }, repo_prefix='shop-ops-'),
        env_reg=SHOPOPS_ENV,
        github=StandOps(),
        base_branch='master',
        branch_fmt='task/{task}',
        tag_prefix='v',
        default_env='stage',
        repos_root=str(ROOT / 'repos'),
        state_dir=str(ROOT / '.run'),
    )

