"""Step `lock`: the rules of `.lekalo14` compared with the commit this machine runs.

Search: check lost lekalo14 rules before release, consent of a release asked early.
Documentation: pipeline
"""
import shlex

from clacoto.deploy_.deploy_lekalo14 import deploy_lekalo14_command, deploy_lekalo14_lock
from clacoto.deploy_.deploy_ship_release import _ship_live_commit
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_lock(run) -> str:
    """A broken rule stops; a lost rule is a question to a person and goes to `run.consent`.

    Search: lekalo14 check step of a release.
    """
    if not (run.package / '.lekalo14').is_dir():
        return 'no .lekalo14 folder'
    live = _ship_live_commit(run.data_dir, run.main, run.claude_home)
    if not live:
        return 'nothing of this repository is live yet'
    if not deploy_lekalo14_command():
        raise PipelineStop('lekalo14 is not installed beside this python: uv pip install -r requirements-dev.txt')
    release = ' '.join(shlex.quote(one) for one in (str(run.main), *run.refs)) + ('' if run.refs else ' --resume')
    lock = deploy_lekalo14_lock(run.package, run.data_dir, run.main.name, live,
                                f'cct deploy_.deploy_ship {release} --push', 'check')
    if lock.consent:
        run.consent = lock.tail
        return 'a person is asked for consent: see below'
    if lock.fault:
        raise PipelineStop(lock.fault, lock.tail)
    return 'the lock is open: rules are lost and only shown' if lock.passed else f'no rule is lost since {lock.base[:12]}'
