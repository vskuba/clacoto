"""The `isolation` precheck rule: one check, one answer.

Search: isolation precheck rule, base isolation in conftest.
Documentation: deploy_precheck
"""
from clacoto_tools.tests_.tests_isolation_adopt import tests_isolation_adopt_drift
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_isolation(base: Path, going) -> list[dict]:
    """The base isolation adopted by the repo conftest: a suite must not run on the real home.

    Search: isolation precheck rule, deploy precheck isolation check.

    ⚠ Like `docs`, applicability depends on the **repository**, not the change: the check reads
    the root conftest of any repo and says so in a note where there is no pytest suite at all.
    A declaration hidden inside `try:`/`if:` is `stop`: exactly on the machine where the base is
    not installed such a conftest skips the isolation silently, and the suite runs against the
    real home with a green report. The rule lives with the isolation itself, in
    `tests_.tests_isolation_adopt`; a suite whose conftest does not load the plugin cannot start
    — the declaration fails at conftest import.
    """
    return tests_isolation_adopt_drift(base)

