"""Shared synthetic multi-plugin git repositories for the deploy_place test family.

Search: multi plugin synthetic repository, alpha beta plugins fixture, package subfolder repo.
Documentation: deploy_integrate
"""
import json
import subprocess
from pathlib import Path

_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


def _multi_plugin_commit(repo, message='initial'):
    """Commit the whole synthetic repository with the test identity."""
    env = {**__import__('os').environ, **_IDENTITY}
    subprocess.run(['git', '-C', str(repo), 'add', '-A'], check=True, env=env)
    subprocess.run(['git', '-C', str(repo), 'commit', '-q', '-m', message], check=True, env=env)


def _multi_plugin_repo(tmp_path, name='plugins'):
    """A git repository with root marketplace and two plugin packages, `alpha` and `beta`.

    Search: multi plugin synthetic repository, alpha beta plugin packages fixture.

    Each package carries `pyproject.toml`, `.claude-plugin/plugin.json`,
    `hooks/hooks.json`, `src/` and `.clacoto/dsh.json`; the git root carries the
    marketplace listing both package sources and root-level repository files.
    """
    repo = Path(tmp_path) / name
    repo.mkdir(parents=True, exist_ok=True)
    (repo / 'README.md').write_text('# plugins\n', encoding='utf-8')
    (repo / '.gitignore').write_text('__pycache__/\n', encoding='utf-8')
    marketplace = repo / '.claude-plugin'
    marketplace.mkdir(parents=True, exist_ok=True)
    (marketplace / 'marketplace.json').write_text(json.dumps({
        'name': 'plugins-market',
        'plugins': [{'name': 'alpha', 'source': './alpha'},
                    {'name': 'beta', 'source': './beta'}],
    }, indent=2) + '\n', encoding='utf-8')
    for plugin in ('alpha', 'beta'):
        package = repo / plugin
        (package / '.claude-plugin').mkdir(parents=True, exist_ok=True)
        (package / 'pyproject.toml').write_text(
            f'[project]\nname = "{plugin}"\nversion = "0.1.0"\n'
            f'dependencies = []\n', encoding='utf-8')
        (package / '.claude-plugin' / 'plugin.json').write_text(json.dumps({
            'name': plugin, 'version': '0.1.0',
        }, indent=2) + '\n', encoding='utf-8')
        (package / 'hooks').mkdir(parents=True, exist_ok=True)
        (package / 'hooks' / 'hooks.json').write_text('{"hooks": {}}\n', encoding='utf-8')
        (package / 'src').mkdir(parents=True, exist_ok=True)
        (package / 'src' / f'{plugin}.py').write_text(
            f'VALUE = "{plugin}"\n', encoding='utf-8')
        (package / '.clacoto').mkdir(parents=True, exist_ok=True)
        (package / '.clacoto' / 'dsh.json').write_text('{}\n', encoding='utf-8')
    subprocess.run(['git', '-C', str(repo), 'init', '-q', '-b', 'master'], check=True)
    _multi_plugin_commit(repo)
    return repo
