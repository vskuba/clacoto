"""The `smoke` precheck rule: one check, one answer.

Search: smoke precheck rule, live entry points broken.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_smoke import deploy_smoke
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_smoke(base: Path, going) -> list[dict]:
    """The live entry points of the layer: `bin/cct`, the session table, the hooks, the imports.

    Search: smoke precheck rule, deploy precheck smoke check.

    ⚠ The only check whose applicability depends on the **repository**, not the change: the
    smoke runs when the pushed repo is the clacoto layer itself (structural signs inside it),
    and is skipped with a note elsewhere — the selection of departing files does not touch it.
    """
    return deploy_smoke(base)

