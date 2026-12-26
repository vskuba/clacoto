"""The `lekalo14` precheck rule: one check, one answer.

Search: lekalo14 precheck rule, declared patterns validators exceptions.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_lekalo14 import (deploy_lekalo14_command, deploy_lekalo14_faults,
                                              deploy_lekalo14_run)
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP

def precheck_rule_lekalo14(base: Path, going) -> list[dict]:
    """The declared patterns, validators, exceptions and debt: whole tree, every fault stops.

    Search: lekalo14 precheck rule, deploy precheck lekalo14 check.

    ⚠ The check runs without `--base`: the exceptions and the debt live in `.lekalo14`, so a
    fault the repository still carries stops the land. A repository that never had `.lekalo14`
    skips with a note; one that had it on the base and lost it is stopped, or deleting the
    folder would pass as silence.
    The run and its journal event are `deploy_lekalo14`.
    """
    if not (base / '.lekalo14').is_dir():
        if precheck_base.precheck_base_show(base, '.lekalo14'):
            return [{'check': 'lekalo14', 'level': DEPLOY_PRECHECK_STOP, 'where': '.lekalo14:1',
                     'what': 'the folder with the rules is gone: put it back'}]
        return [precheck_base.precheck_base_note('lekalo14', 'no .lekalo14 folder — skipped')]
    if not deploy_lekalo14_command():
        return [{'check': 'lekalo14', 'level': DEPLOY_PRECHECK_STOP, 'where': '.lekalo14:1',
                 'what': 'lekalo14 is not installed: run `uv pip install -r requirements-dev.txt` '
                             'in the core checkout'}]
    done = deploy_lekalo14_run(base, 'land')
    if done.returncode == 0:
        return []
    found = [{'check': 'lekalo14', 'level': DEPLOY_PRECHECK_STOP, 'where': place, 'what': what}
             for place, what in deploy_lekalo14_faults(done.stdout)]
    return found or [{'check': 'lekalo14', 'level': DEPLOY_PRECHECK_STOP, 'where': '.lekalo14:1',
                      'what': (done.stderr or done.stdout).strip()[-300:] or 'no answer'}]

