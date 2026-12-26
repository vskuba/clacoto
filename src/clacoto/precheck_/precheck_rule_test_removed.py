"""The `test_removed` precheck rule: one check, one answer.

Search: test_removed precheck rule, test disappeared without Removes test.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_test_removed import deploy_test_removed_findings
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_test_removed(base: Path, going) -> list[dict]:
    """A test that disappeared from the head without a commit message naming it.

    Search: test_removed precheck rule, deploy precheck test_removed check.

    ⚠ The check is universal and always looks at the diff against the selected base: a
    removed test is not a house rule of the layer, it is a sign that work landed earlier was
    silently taken back. The commit messages of the range are read from git, so the landing
    runs the same check from its clean detached worktree.
    """
    return deploy_test_removed_findings(base, base=precheck_base.precheck_base_base_ref(base))

