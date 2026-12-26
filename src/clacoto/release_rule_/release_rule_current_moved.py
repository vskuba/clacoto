"""The current_moved_only_by_release release rule: one specification, findings when it does not hold.

Search: current_moved_only_by_release rule, deploy lint current_moved_only_by_release, release rule current_moved_only_by_release.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_CURRENT_LINK, DEPLOY_SHIP_RELEASE_DIR, DEPLOY_SHIP_VENVS_DIR, _ship_read_release
from clacoto.release_rule_.release_rule_generation import _lint_current_generation_stamp, _lint_release_lock_held
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_current_moved(context):
    """`current` was moved only by a release: its list is live, or a release is in flight.
    Search: release_rule_current_moved release rule, deploy lint release_rule_current_moved.
    """
    data = context['data']
    stamp = _lint_current_generation_stamp(data)
    if not stamp:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK),
            'venvs/current is not a relative link to a generation',
            'point venvs/current at a release generation')]
    path = data / DEPLOY_SHIP_RELEASE_DIR / f'{stamp}.json'
    payload = _ship_read_release(path)
    if not payload:
        return [_lint_finding(
            str(path), f'no release list for the current generation {stamp!r}',
            'the link was moved by hand, or by an old hook: release once so the list '
            'carries the generation')]
    result = str(payload.get('result') or '')
    if result == 'live' or (result == 'checked' and _lint_release_lock_held(data)):
        return []
    if result == 'checked':
        return [_lint_finding(
            str(path),
            f'current generation {stamp!r} has release result "checked" without a living '
            'release process — a finished release does not leave current on itself',
            'release again, so current returns to a live generation')]
    return [_lint_finding(
        str(path),
        f'current generation {stamp!r} has release result '
        f'{payload.get("result")!r}, not live — a finished release does not leave '
        'current on itself',
        'release again, so current returns to a live generation')]
