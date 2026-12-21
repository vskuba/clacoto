"""Checks for deploy_profile: the token fill, the argv shape and the env drop."""
import pytest

from clacoto.deploy_.deploy_profile import (DEPLOY_PROFILE_ENV_DROP, deploy_profile_command,
                                            deploy_profile_env, deploy_profile_fill_token)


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


def test_deploy_profile_env_drops_the_callers_project_environment(monkeypatch):
    """The identity and service settings a foreign project exports do not reach the checks.

    A consumer runner exports the project label and registry service settings into every
    command it launches; the journal a check writes and the settings a check looks for belong
    to the tree under test, not to whoever started the landing.
    """
    for name in ('CLACOTO_NAME', 'PROJECT_AI_NAME', 'OPENSEARCH_STRATEGY'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('CLACOTO_NAME', 'shop-api')
    monkeypatch.setenv('PROJECT_AI_NAME', 'shop-api')
    monkeypatch.setenv('OPENSEARCH_STRATEGY', 'launcher-strategy')
    env = deploy_profile_env()
    assert 'CLACOTO_NAME' not in env and 'PROJECT_AI_NAME' not in env
    assert 'OPENSEARCH_STRATEGY' not in env

def test_regen_python_token_is_this_process_interpreter():
    """`{regen_python}` fills without the caller knowing it: the running interpreter itself."""
    import sys
    assert deploy_profile_fill_token('regen_python', {}) == sys.executable
    assert deploy_profile_command('{regen_python} -m mod', {})[2] == f'{sys.executable} -m mod'
    argv = deploy_profile_command(['{regen_python}', '--version'], {})
    assert argv[0] == sys.executable


def test_fill_prefers_the_callers_token_and_answers_unknown_with_empty():
    """A caller that fills `regen_python` itself wins; an unknown token is ''."""
    assert deploy_profile_fill_token('repo', {'repo': '/r'}) == '/r'
    assert deploy_profile_fill_token('nope', {}) == ''
    argv = deploy_profile_command('{repo} {mystery}', {'repo': '/r'})
    assert argv[2] == '/r {mystery}'      # unknown braces stay untouched in the fill path
