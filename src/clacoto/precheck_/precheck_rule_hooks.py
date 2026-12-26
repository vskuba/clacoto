"""The `hooks` precheck rule: one check, one answer.

Search: hooks precheck rule, registered hooks run on a made-up event.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_hooks import deploy_hooks
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_hooks(base: Path, going) -> list[dict]:
    """The hook wiring, run: every registered hook called once on a made-up event, the registry against the files.

    Search: hooks precheck rule, deploy precheck hooks check.

    ⚠ Like `smoke`, applicability depends on the **repository**, not the change: any checkout with
    `hooks/hooks.json` — the layer, a Claude Code plugin of a project — is checked, elsewhere the
    line says so in one note.
    """
    return deploy_hooks(base)

