"""The `plugin` precheck rule: one check, one answer.

Search: plugin precheck rule, plugin manifest hooks skills.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_plugin import deploy_plugin_manifest_check
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_plugin(base: Path, going) -> list[dict]:
    """Plugin manifests: parse and agree by name, hook entries point at real files, skills have frontmatter.

    Search: plugin precheck rule, deploy precheck plugin check.

    ⚠ Like `smoke`, applicability depends on the **repository**, not the change: the check runs on
    any repo with a `.claude-plugin/plugin.json` — the layer itself included — and elsewhere is
    skipped with a note. The version-bump half asks git for the changed files and the upstream
    version itself; `going` (code files only) would miss `.json` and `.md` changes under the plugin dirs.
    """
    return deploy_plugin_manifest_check(base)

