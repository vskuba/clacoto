"""The current_generation_complete release rule: one specification, findings when it does not hold.

Search: current_generation_complete rule, deploy lint current_generation_complete, release rule current_generation_complete.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_CURRENT_LINK, DEPLOY_SHIP_RELEASE_DIR, DEPLOY_SHIP_VENVS_DIR
from pathlib import Path
import os
from clacoto.release_rule_.release_rule_generation import _lint_generation_findings
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_current_generation(context):
    """Search: current_generation_complete rule, deploy lint current_generation_complete."""
    data = context['data']
    current = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK
    if not current.is_symlink():
        return [_lint_finding(
            str(current), f'{current} is not a symlink to a generation',
            'point venvs/current at a complete release generation with a relative link')]
    raw = os.readlink(current)
    normalized = os.path.normpath(raw)
    parts = Path(normalized).parts
    if os.path.isabs(raw) or len(parts) != 1 or parts[0] in ('.', '..'):
        return [_lint_finding(
            str(current), f'{current} is a link to {raw!r}, not a relative generation name',
            'make venvs/current a relative link to a generation beside it')]
    stamp = parts[0]
    generation = data / DEPLOY_SHIP_VENVS_DIR / stamp
    if not generation.is_dir() or generation.is_symlink():
        return [_lint_finding(
            str(generation), f'generation {stamp} named by venvs/current is missing',
            'point venvs/current at a complete generation')]
    found = _lint_generation_findings(generation, stamp, str(current), require_list=True)
    release = generation / '.clacoto-release.json'
    payload = context.get('current_release')
    if release.is_file() and not payload:
        found.append(_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list is readable for the active generation',
            'release the repository once so venvs/current has a release list'))
    elif payload and str(payload.get('stamp') or '') != stamp:
        found.append(_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR / f'{stamp}.json'),
            f'current release list carries stamp {payload.get("stamp")!r}, not {stamp!r}',
            'release the repository once so the list matches the active generation'))
    return found
