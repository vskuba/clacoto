"""The release_lists_not_orphaned release rule: one specification, findings when it does not hold.

Search: release_lists_not_orphaned rule, deploy lint release_lists_not_orphaned, release rule release_lists_not_orphaned.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_RELEASE_DIR, _ship_read_release
from clacoto.release_rule_.release_rule_generation import DEPLOY_LINT_INTERMEDIATE, _lint_release_lock_held
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_release_lists(context):
    """Search: release_lists_not_orphaned rule, deploy lint release_lists_not_orphaned."""
    data = context['data']
    directory = data / DEPLOY_SHIP_RELEASE_DIR
    found = []
    try:
        files = sorted(directory.glob('*.json'))
    except OSError as bad:
        return [_lint_finding(str(directory), f'cannot read release lists: {bad}',
                              'make the release directory readable')]
    held = _lint_release_lock_held(data)
    for path in files:
        payload = _ship_read_release(path)
        if not isinstance(payload, dict):
            found.append(_lint_finding(
                str(path), 'release list is unreadable JSON',
                'repair or remove the unreadable release list'))
            continue
        result = str(payload.get('result') or '')
        if result in DEPLOY_LINT_INTERMEDIATE and not held and not context.get('release_live'):
            found.append(_lint_finding(
                str(path),
                f"release list {payload.get('stamp', path.stem)!r} is left in {result!r} "
                'without a living release process',
                'resume the release with deploy_ship --resume, or mark the list failed'))
    return found
