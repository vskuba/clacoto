"""Checks for deploy_profile: the token fill, the argv shape and the env drop."""
import pytest

from clacoto.deploy_.deploy_profile import (DEPLOY_PROFILE_ENV_DROP, deploy_profile_command,
                                            deploy_profile_env)


def test_deploy_profile_command_string_runs_through_bash():
    """A shell string becomes a bash -c argv with its tokens filled."""
    argv = deploy_profile_command('PYTHONPATH=src:. {python} -m tool {repo}',
                                  {'python': '/usr/bin/python3', 'repo': '/repo'})
    assert argv == ['bash', '-c', 'PYTHONPATH=src:. /usr/bin/python3 -m tool /repo']


def test_deploy_profile_command_list_fills_every_entry():
    """An argv list runs as it stands, each entry token-filled."""
    fill = {'python': 'py', 'repo': '/repo', 'worktree': '/wt', 'layer_src': '/layer/src'}
    assert deploy_profile_command(['{python}', '{repo} {worktree}', '{layer_src}'], fill) == [
        'py', '/repo /wt', '/layer/src']


def test_deploy_profile_command_keeps_other_braces():
    """A command carrying its own braces survives — no str.format field crash."""
    argv = deploy_profile_command("awk '{print $1}' {repo}", {'repo': '/repo'})
    assert argv[2] == "awk '{print $1}' /repo"


def test_deploy_profile_command_refuses_other_types():
    """A number is neither a string nor a list — the command is refused."""
    with pytest.raises(RuntimeError):
        deploy_profile_command(42, {})


def test_deploy_profile_env_drops_the_redirecting_variables(monkeypatch):
    """PYTHONPATH/PYTHONHOME/VIRTUAL_ENV and PYTEST_* are dropped; the rest stays."""
    for name in DEPLOY_PROFILE_ENV_DROP:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('PYTHONPATH', '/elsewhere')
    monkeypatch.setenv('PYTHONHOME', '/elsewhere/home')
    monkeypatch.setenv('VIRTUAL_ENV', '/elsewhere/venv')
    monkeypatch.setenv('PYTEST_ADDOPTS', '-x')
    monkeypatch.setenv('PATH', '/usr/bin')
    env = deploy_profile_env()
    assert 'PYTHONPATH' not in env and 'PYTHONHOME' not in env
    assert 'VIRTUAL_ENV' not in env and 'PYTEST_ADDOPTS' not in env
    assert env['PATH'] == '/usr/bin'


def test_deploy_profile_env_keeps_the_callers_own_settings(monkeypatch):
    """A caller setting that is not a drop candidate reaches the command untouched."""
    monkeypatch.setenv('LC_ALL', 'C')
    assert deploy_profile_env()['LC_ALL'] == 'C'