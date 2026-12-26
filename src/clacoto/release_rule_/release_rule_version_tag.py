"""The declared_version_has_tag release rule: one specification, findings when it does not hold.

Search: declared_version_has_tag rule, deploy lint declared_version_has_tag, release rule declared_version_has_tag.
Documentation: deploy_lint
"""
from clacoto_tools.git_.git_ref import git_ref_snapshot
import re
from clacoto.release_rule_.release_rule_packages import _lint_packages
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_versions_equal

def release_rule_version_tag(context):
    """Every declared version has its git tag, on the package's own tag pattern.
    Search: release_rule_version_tag release rule, deploy lint release_rule_version_tag.
    """
    root = context['repo']
    tags = sorted(ref[len('refs/tags/'):] for ref in git_ref_snapshot(root)
                  if ref.startswith('refs/tags/'))
    if not tags:
        return []
    found = []
    for _package, name, current, pattern in _lint_packages(root):
        if not current:
            continue
        for tag in tags:
            match = re.fullmatch(pattern, tag)
            if match and _lint_versions_equal(match.group(1), current):
                break
        else:
            found.append(_lint_finding(
                'pyproject.toml',
                f'package {name!r} declares version {current} with no tag {pattern} '
                'for it in this repository',
                f'tag version {current} on the landed commit'))
    return found
