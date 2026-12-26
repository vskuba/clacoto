"""The `conflict` precheck rule: one check, one answer.

Search: conflict precheck rule, merge markers left in files.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_conflict import deploy_conflict_findings
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_conflict(base: Path, going) -> list[dict]:
    """A merge left half-done: markers in the files, unmerged paths in the index.

    Search: conflict precheck rule, deploy precheck conflict check.

    ⚠⚠ One of the checks that stay on **every** repository — see `DEPLOY_PRECHECK_CONVENTIONS`
    for the half skipped outside the ecosystem. A conflict marker is not a style rule of the
    layer: it is a template that renders `<<<<<<<` and a module that does not import, and the
    file leaves with the deploy either way.

    ⚠ The file list is the departing set **without** the code filter: a marker in a `.html` or a
    `.md` deploys just as broken as one in a `.py`, and `going` — built for the code checks —
    does not carry it. `--whole` hands None: every path the index tracks.
    """
    return deploy_conflict_findings(base,
                                    files=None if going is None
                                    else precheck_base.precheck_base_changed(base, suffixes=()))

