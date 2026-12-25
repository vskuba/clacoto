"""The universal tools package's working check: the settings store answers in a fresh home.

Search: tools package check, settings store working check.

Registry: clacoto_tools.check_.checks:CHECKS
Documentation: check_package_check
"""
from clacoto_tools.check_.checks_record import CheckRecord

CHECKS = [
    CheckRecord(
        name='settings',
        command='cct settings',
        timeout=15.0,
        expect='memory.similarity',
    ),
]
