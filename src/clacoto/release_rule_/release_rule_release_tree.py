"""The release_tree_clean release rule: one specification, findings when it does not hold.

Search: release_tree_clean rule, deploy lint release_tree_clean, release rule release_tree_clean.
Documentation: deploy_lint
"""
from clacoto_tools.git_.git_command import git_command_ask
from clacoto_tools.git_.git_ref import git_ref_default_branch, git_ref_is_ancestor
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_release_tree(context):
    """Nothing uncommitted and nothing unpushed when a release is cut.
    Search: release_rule_release_tree release rule, deploy lint release_rule_release_tree.
    """
    root = context['repo']
    try:
        dirty = git_command_ask(root, 'status', '--porcelain')
    except Exception:                                # noqa: BLE001 — not a git repo: silent
        return []
    if not dirty:
        dirty = ''
    found = []
    if dirty:
        lines = [one for one in dirty.splitlines() if one.strip()]
        found.append(_lint_finding(
            str(root), f'{len(lines)} file(s) are uncommitted: {lines[0]}',
            'commit the working tree before releasing'))
    try:
        default = git_ref_default_branch(root)
    except Exception:                                # noqa: BLE001 — no default branch to compare
        default = ''
    if default:
        try:
            head = git_command_ask(root, 'rev-parse', 'HEAD')
            upstream = git_command_ask(root, 'rev-parse', f'origin/{default}')
        except Exception:                            # noqa: BLE001 — no upstream: nothing to compare
            head, upstream = '', ''
        if head and upstream and not git_ref_is_ancestor(root, head, upstream):
            found.append(_lint_finding(
                str(root),
                f'HEAD {head[:12]} has commits not pushed: origin/{default} is at '
                f'{upstream[:12]}',
                f'push the default branch before releasing'))
    return found
