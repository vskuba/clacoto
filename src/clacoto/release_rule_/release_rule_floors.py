"""The floors_cover_pins release rule: one specification, findings when it does not hold.

Search: floors_cover_pins rule, deploy lint floors_cover_pins, release rule floors_cover_pins.
Documentation: deploy_lint
"""
from clacoto.release_rule_.release_part_pins import _lint_floor_declarations, _lint_locked_package_versions
from clacoto.release_rule_.release_part_base import _lint_finding, _lint_version_key

def release_rule_floors(context):
    """Search: floors_cover_pins rule, deploy lint floors_cover_pins."""
    root = context['repo']
    floors = _lint_floor_declarations(root)
    pinned = _lint_locked_package_versions(root)
    found = []
    for package, version in sorted(pinned.items()):
        for floor, value, relative in floors.get(package, []):
            low = _lint_version_key(floor)
            high = _lint_version_key(version)
            if low is None or high is None:
                found.append(_lint_finding(
                    relative,
                    f"cannot compare {package} floor {floor} with pinned release {version}",
                    'declare full numeric versions for the floor and the locked package'))
                continue
            if low < high:
                found.append(_lint_finding(
                    relative,
                    f"{package} floor {floor} is lower than the pinned release {version}",
                    f"raise the {package} floor to >={version} and regenerate the lock"))
    return found
