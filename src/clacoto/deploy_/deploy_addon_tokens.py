"""Give installed add-ons their API tokens in the release step that installs them.

Search: add-on tokens on release, issue token for installed add-ons, removed add-on loses token,
reconcile addon token files.

Documentation: deploy_ship

The add-ons installed in a release environment are the distributions that register the
`clacoto.extensions` entry-point group. The step that makes a generation current discovers
them in that environment and reconciles the token files: every present add-on gets
`~/.local/state/<add-on>/token` (0600, a valid existing file is kept), every removed add-on
loses its stored hash, its file and its registered jobs. Human tokens (no token file) are never touched.
"""
import json
from pathlib import Path

from clacoto.deploy_.deploy_command import deploy_command_run, deploy_command_tail
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.job_.job_store import job_store_update
from clacoto.token_.token_issue import token_issue_addon_reconcile

# The child prints one JSON list of installed add-on ids from the target environment.
DEPLOY_ADDON_TOKENS_DISCOVER = (
    'import json\n'
    'from clacoto.clacoto.clacoto_extensions import clacoto_extensions_installed\n'
    "print(json.dumps([row['id'] for row in clacoto_extensions_installed()]))\n"
)
# The core's own events go through the same API; the core token lives beside the add-ons'.
DEPLOY_ADDON_TOKENS_CORE_NAME = 'clacoto'


def deploy_addon_tokens_apply(addons, state_home='', path='', jobs_path='') -> dict:
    """Reconcile token files for the given add-on ids (sorted); returns the reconcile answer.

    Search: add-on token reconcile, apply add-on tokens.
    """
    present = {str(one) for one in addons or [] if str(one)}
    present.add(DEPLOY_ADDON_TOKENS_CORE_NAME)
    answer = token_issue_addon_reconcile(sorted(present), path=path, state_home=state_home)
    if answer['dropped']:
        _deploy_addon_jobs_drop(answer['dropped'], jobs_path)
    return answer


def deploy_addon_tokens_sync(env_python, timeout=30.0, log=None, state_home='', path='') -> dict:
    """Discover the add-ons of one release environment and reconcile their tokens.

    Search: sync add-on tokens for release environment, discover installed add-ons and token them.

    Args:
        env_python: the interpreter of the installed generation.
        timeout: the discovery command ceiling, seconds.
        log: optional DeployCommandLog.
        state_home: the state folder for tests; empty — `~/.local/state`.
        path: the token store path for tests; empty — the real store.

    Returns:
        dict: `{ok, error, issued, kept, dropped}`; a failed discovery is `ok: False` with
        the reason in `error` (never raises).
    """
    answer = {'ok': False, 'error': '', 'issued': [], 'kept': [], 'dropped': []}
    if not env_python or not Path(env_python).is_file():
        answer['error'] = 'release environment interpreter is missing'
        return answer
    done = deploy_command_run(
        [str(env_python), '-c', DEPLOY_ADDON_TOKENS_DISCOVER],
        cwd=str(Path(env_python).resolve().parent.parent), env=deploy_profile_env(),
        timeout=timeout, log=log, display='discover installed add-ons')
    if done.get('timeout'):
        answer['error'] = f'add-on discovery timed out after {timeout:g} s'
        return answer
    if done.get('rc') != 0:
        answer['error'] = 'add-on discovery failed: ' + (
            deploy_command_tail(done.get('out'), 1) or f'rc {done.get("rc")}')
        return answer
    lines = [one for one in str(done.get('out') or '').splitlines() if one.strip()]
    try:
        addons = json.loads(lines[-1]) if lines else None
    except ValueError:
        addons = None
    if not isinstance(addons, list):
        answer['error'] = 'add-on discovery returned no JSON list'
        return answer
    return deploy_addon_tokens_apply(addons, state_home=state_home, path=path)


def _deploy_addon_jobs_drop(owners, jobs_path='') -> None:
    """Remove the registered jobs of removed add-ons; without a token they would not run anyway."""
    def change(records):
        gone = [owner for owner in owners if records.pop(owner, None) is not None]
        return gone, bool(gone)

    try:
        job_store_update(change, jobs_path or None)
    except (ValueError, OSError):
        pass
