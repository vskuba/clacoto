"""The core package's working checks: search, hook, memory and journal answers.

Search: core package checks, cct find empty project, hook event answer, search memory check,
statistics journal check.

Registry: clacoto.check_.checks:CHECKS
Documentation: deploy_ship
"""
from clacoto_tools.check_.checks_record import CheckRecord

_HOOK_EVENT = (
    '{"session_id":"release-check","cwd":"/tmp","hook_event_name":"UserPromptSubmit",'
    '"prompt":"release check"}'
)

CHECKS = [
    CheckRecord(
        name='find-empty',
        command='cct find "release check probe"',
        timeout=20.0,
        expect='Search:',
    ),
    CheckRecord(
        name='hook-event',
        command='cct clacoto.clacoto.clacoto_hook UserPromptSubmit',
        timeout=15.0,
        stdin=_HOOK_EVENT,
    ),
    CheckRecord(
        name='search-memory',
        command=('cct find --note "release check marker" '
                 '"Kind: own-code\nDo: wrote release check marker"'),
        timeout=15.0,
        expect='Trusted record written',
    ),
    CheckRecord(
        name='statistics-journal',
        command='cct usage --json',
        timeout=15.0,
        expect='version',
    ),
]
