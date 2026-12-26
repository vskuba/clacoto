"""The version_agrees release rule: one specification, findings when it does not hold.

Search: version_agrees rule, deploy lint version_agrees, release rule version_agrees.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_version import deploy_version_places
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_versions_equal

def release_rule_versions(context):
    """Search: version_agrees rule, deploy lint version_agrees."""
    root = context['repo']
    places = deploy_version_places(root)
    groups = {}
    for one in places:
        groups.setdefault(one['package'], []).append(one)
    found = []
    for package, rows in sorted(groups.items()):
        known = [one for one in rows if one['version']]
        if not known:
            continue
        expected = known[0]
        for one in known[1:]:
            if _lint_versions_equal(one['version'], expected['version']):
                continue
            found.append(_lint_finding(
                one['file'],
                f"{package} version {one['version']} differs from {expected['version']} "
                f"in {expected['file']}",
                'make every declaration of this package carry the same version'))
    return found
