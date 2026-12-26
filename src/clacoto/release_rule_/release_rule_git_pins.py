"""The git_pins_agree release rule: one specification, findings when it does not hold.

Search: git_pins_agree rule, deploy lint git_pins_agree, release rule git_pins_agree.
Documentation: deploy_lint
"""
import re
from clacoto.release_rule_.release_part_pins import _lint_git_pin_records, _lint_no_emit_packages
from clacoto.release_rule_.release_part_base import _lint_finding, _lint_unique_findings

def release_rule_git_pins(context):
    """Search: git_pins_agree rule, deploy lint git_pins_agree."""
    root = context['repo']
    records, errors = _lint_git_pin_records(root)
    omitted = _lint_no_emit_packages(root)
    found = [error for error in errors]
    by_name = {}
    for one in records:
        by_name.setdefault(one['name'], []).append(one)
        if not re.fullmatch(r'[0-9a-fA-F]{40}', one['rev']):
            found.append(_lint_finding(
                one['file'],
                f"git dependency {one['name']} is pinned to {one['rev'] or 'no commit'}, "
                'not a full 40-character commit',
                'pin the git dependency to a full 40-character commit'))
    for name, rows in sorted(by_name.items()):
        sources = {one['source'] for one in rows}
        if not sources & {'pyproject', 'lock', 'pinned'}:
            continue
        revs = sorted({one['rev'] for one in rows if one['rev']})
        for source, relative in (('pyproject', 'pyproject.toml'),
                                 ('lock', 'uv.lock'),
                                 ('pinned', 'requirements-pinned.txt')):
            if source == 'pinned' and name in omitted:
                continue
            if not any(one['source'] == source for one in rows):
                found.append(_lint_finding(
                    relative,
                    f"git dependency {name} is not named in {relative}",
                    f'pin {name} in {relative} and keep the commit equal to the other two files'))
        if len(revs) > 1:
            for one in rows:
                if one['rev'] in revs and one['rev'] != revs[0]:
                    found.append(_lint_finding(
                        one['file'],
                        f"git dependency {name} names commit {one['rev']}, "
                        f"while another file names {revs[0]}",
                        'name the same full commit in pyproject, uv.lock and '
                        'requirements-pinned.txt'))
    return _lint_unique_findings(found)
