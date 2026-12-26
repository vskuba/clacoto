"""The unreleased_version_has_entry release rule: one specification, findings when it does not hold.

Search: unreleased_version_has_entry rule, deploy lint unreleased_version_has_entry, release rule unreleased_version_has_entry.
Documentation: deploy_lint
"""
from clacoto_tools.git_.git_ref import git_ref_snapshot
import re
from clacoto.release_rule_.release_part_packages import _lint_changelog_files, _lint_changelog_target, _lint_file_mentions, _lint_packages
from clacoto.release_rule_.release_part_base import _lint_finding, _lint_relative, _lint_version_key, _lint_versions_equal

def release_rule_changelog_entry(context):
    """Search: unreleased_version_has_entry rule, deploy lint unreleased_version_has_entry."""
    root = context['repo']
    found = []
    tags = sorted(ref[len('refs/tags/'):] for ref in git_ref_snapshot(root)
                  if ref.startswith('refs/tags/'))
    changelog = _lint_changelog_files(root)
    for package, name, current, tag_pattern in _lint_packages(root):
        versions = []
        for tag in tags:
            match = re.fullmatch(tag_pattern, tag)
            if match:
                key = _lint_version_key(match.group(1))
                if key is not None:
                    versions.append((key, match.group(1), tag))
        if not versions or not current:
            continue
        newest = max(versions, key=lambda one: one[0])
        if _lint_versions_equal(newest[1], current):
            continue
        if not changelog:
            continue
        token = re.compile(r'(?<![\w.])' + re.escape(current) + r'(?![\w.])')
        if any(_lint_file_mentions(one, token) for one in changelog):
            continue
        target = _lint_changelog_target(changelog, root)
        found.append(_lint_finding(
            _lint_relative(root, target),
            f"package {name!r} version {current} differs from its newest tag "
            f"{newest[2]} and no changelog or release entry names {current}",
            f"add an entry for {current} to {target.name}"))
    return found
