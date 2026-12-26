"""The previous_generation_complete release rule: one specification, findings when it does not hold.

Search: previous_generation_complete rule, deploy lint previous_generation_complete, release rule previous_generation_complete.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_RELEASE_DIR, DEPLOY_SHIP_VENVS_DIR, _ship_current_release
from clacoto.release_rule_.release_part_generation import _lint_generation_findings
from clacoto.release_rule_.release_part_base import _lint_finding

def release_rule_previous_generation(context):
    """Search: previous_generation_complete rule, deploy lint previous_generation_complete."""
    data = context['data']
    payload = _ship_current_release(data)
    if not payload:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list records a previous generation',
            'release the repository once so a rollback generation is recorded')]
    previous = str(payload.get('previous') or '')
    source = data / DEPLOY_SHIP_RELEASE_DIR / f'{payload.get("stamp", "")}.json'
    if not previous:
        return [_lint_finding(
            str(source), 'the current release list names no previous generation',
            'switch a release so the replaced generation is recorded as previous')]
    generation = data / DEPLOY_SHIP_VENVS_DIR / previous
    if not generation.is_dir() or generation.is_symlink():
        return [_lint_finding(
            str(generation), f'previous generation {previous} is missing',
            'keep the previous generation beside current so rollback is possible')]
    return _lint_generation_findings(generation, previous, str(generation), require_list=False)
