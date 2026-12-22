"""Run a repository profile command: token fill, argv shape, sanitized environment.

Search: run a profile command, profile command tokens, sanitized check environment,
dsh.json precheck command, profile command argv fill
Documentation: deploy_integrate

A repository's check profile (`<repo>/.clacoto/dsh.json`, keys `precheck`, `lint`, `test`,
`smoke`) carries its commands as a shell string or an argv list. This module is the one place
that turns such a command into a runnable argv — with the path tokens substituted — and builds
the environment it runs in: the caller's environment without the variables that would redirect
the command or answer as the caller. Two consumers sit here: the integration loop
(`deploy_integrate`) runs the profile's checks before a landing, and the deploy gate
(`claude_hook_gate_deploy`) runs the `precheck` command in-process. The profile reader stays in
`deploy_integrate` — the format lives in one place.

The tokens a caller fills are `{python}`, `{repo}`, `{worktree}`, `{layer_src}` and
`{regen_python}` (the interpreter that runs the tree's own generators); every other brace in
the command is left alone, so a shell command may carry its own (`awk ...`).
"""
import os
import sys

from clacoto_tools.config_.config_env import config_env_injected

# Inherited variables that must not leak into a profile command: a PYTHONPATH pointing at
# another checkout makes the suite collect the wrong modules. A command that needs one sets
# it explicitly itself (a shell assignment or `env`), which the drop does not touch.
DEPLOY_PROFILE_ENV_DROP = ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV')
DEPLOY_PROFILE_ENV_DROP_PREFIXES = ('PYTEST_',)


def deploy_profile_command(cmd, fill: dict) -> list:
    """A profile command as argv: a string runs through `bash -c`, a list runs as it stands.

    Search: profile command to argv, bash -c command fill, argv list token fill

    ⚠ Substitution by token replacement, not `str.format`: a shell command may carry its own
    braces (`awk '{print $1}'`), and `format` would read them as fields and crash.
    """
    if isinstance(cmd, str):
        return ['bash', '-c', _fill(cmd, fill)]
    if isinstance(cmd, list):
        return [_fill(str(one), fill) for one in cmd]
    raise RuntimeError(f'a profile command must be a string or an argv list, '
                       f'got {type(cmd).__name__}')


def deploy_profile_env() -> dict:
    """The caller's environment without the variables that would redirect or answer as the caller.

    Search: sanitized check environment, drop PYTHONPATH env, clean subprocess environment

    `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTEST_*` are dropped: an inherited
    `PYTHONPATH` pointing at another checkout makes the suite collect the wrong modules.
    On top go the names the env registry declares (`config_env_injected`): a project runner
    exports the project label and the service settings into every command it launches, and a
    check belongs to the tree under test — a foreign `CLACOTO_NAME` would label the journal
    the check writes, a foreign `OPENSEARCH_STRATEGY` would answer where the check expects a
    missing setting. A command that needs one of them sets it explicitly itself — a shell
    assignment (`PYTHONPATH=src:. ...`) or an `env` wrapper — and that setting is untouched.
    """
    injected = set(config_env_injected())
    return {key: value for key, value in os.environ.items()
            if key not in DEPLOY_PROFILE_ENV_DROP
            and not key.startswith(DEPLOY_PROFILE_ENV_DROP_PREFIXES)
            and key not in injected}


def deploy_profile_fill_token(name: str, fill: dict) -> str:
    """The token value for a profile command; `{regen_python}` is this process's interpreter.

    Search: profile token value, regen python interpreter, dsh.json command tokens

    A caller builds its own path/repo tokens and asks this function only for the tokens it
    cannot know itself — the interpreter that runs the tree's generators must be the one the
    integration loop runs on (the layer defaults' `{python}` comes from the MAIN checkout, but
    a generator subprocess needs the interpreter that carries this process's own imports).
    An unknown token answers '' — the caller decides what a missing value means.
    """
    if name == 'regen_python':
        return sys.executable or 'python3'
    return str(fill.get(name, ''))


def _fill(text: str, fill: dict) -> str:
    """Substitute the `{python}`/`{repo}`/`{worktree}`/`{layer_src}`/`{regen_python}` tokens; other braces stay."""
    values = {**fill, 'regen_python': deploy_profile_fill_token('regen_python', fill)}
    for key, value in values.items():
        text = text.replace('{' + key + '}', str(value))
    return text
