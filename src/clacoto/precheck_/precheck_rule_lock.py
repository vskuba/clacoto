"""The `lock` precheck rule: one check, one answer.

Search: lock precheck rule, pinned dependencies drift.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_lock import deploy_lock_drift
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_lock(base: Path, going) -> list[dict]:
    """Pinned dependencies: a dep declaration that moved without the lock, or a lock without the export.

    Search: lock precheck rule, deploy precheck lock check.

    ⚠ Like `plugin`, applicability depends on the **repository**, not the change: the check runs
    where dependency declarations live (pyproject.toml / setup.py / requirements*.txt) and is
    skipped with a note elsewhere. The drift check (`deploy_.deploy_lock`) compares the dep-bearing
    content against the base ref itself, so the code-only `going` selection is not used.
    """
    return deploy_lock_drift(base, base_ref=precheck_base.precheck_base_base_ref(base))

