"""The `memory` precheck rule: one check, one answer.

Search: memory precheck rule, suite memory headroom, tests.memory journal.
Documentation: deploy_precheck
"""
import re
from clacoto.clacoto.clacoto_journal import clacoto_journal_events
from clacoto.deploy_.deploy_integrate import (DEPLOY_INTEGRATE_LAYER_DEFAULTS,
                                              deploy_integrate_profile)
from clacoto_tools.config_.config_root import config_root_main_root
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_MEMORY_RATIO

def precheck_rule_memory(base: Path, going) -> list[dict]:
    """Suite memory headroom: the last full run's peak against the configured memory cap —

    Search: memory precheck rule, deploy precheck memory check.
    a `look` past 85 %, never a stop.

    ⚠ Like `smoke`, a fact of the machine and the settings rather than the change: the number
    is the `tests.memory` journal event the isolation plugin writes (worker peaks summed); the
    cap is a `MemoryMax` named by the profile's test command when it has one, otherwise the
    `tests.memory_limit_mb` setting (env > setting > repo pyproject > default). No cap and no
    full-suite record yet — an honest note, not a verdict.
    """
    from clacoto_tools.tests_.tests_budget import tests_budget_memory_mib

    check = 'memory'
    main = config_root_main_root(Path(base).resolve())
    profile = deploy_integrate_profile(main)
    command = str(profile.get('test') or DEPLOY_INTEGRATE_LAYER_DEFAULTS.get('test', ''))
    limit_mib = _memory_limit_mib(command) or float(tests_budget_memory_mib(cwd=str(base)))
    if not limit_mib:
        return [precheck_base.precheck_base_note(check, 'the test command names no MemoryMax — no headroom to measure')]
    events = [one for one in clacoto_journal_events('tests.memory')
              if str((one.get('payload') or {}).get('repo') or '') == main.name
              or str(one.get('project') or '') == main.name
              or str(one.get('cwd') or '') == str(main)]
    payload = None
    for event in reversed(events):                         # the load answers oldest first
        one = event.get('payload') or {}
        if str(one.get('suite') or 'full') != 'partial':  # the era without the key ran the full suite
            payload = one
            break
    if payload is None:
        return [precheck_base.precheck_base_note(check, f'no full-suite memory record in the journal yet — cap {limit_mib:.0f} '
                             f'MiB, nothing measured to compare against')]
    workers = payload.get('workers') or {}
    peak = float(payload.get('total_mib')
                 or (sum(float(one) for one in workers.values()) if workers else 0)
                 or payload.get('peak') or 0)
    if peak <= 0:
        return [precheck_base.precheck_base_note(check, 'the last memory record carries no peak — nothing to compare against')]
    notes = [] if payload.get('total_mib') else \
        [precheck_base.precheck_base_note(check, 'a record of the older era: the total was summed here from its per-worker peaks')]
    share = peak / limit_mib
    if share <= DEPLOY_PRECHECK_MEMORY_RATIO:
        return notes
    return notes + [{'check': check, 'level': DEPLOY_PRECHECK_LOOK, 'where': '',
                     'what': f'the last full suite peak {peak:.0f} MiB took {share:.0%} of the '
                             f'{limit_mib:.0f} MiB cap — move a heavy bench out of the default run '
                             f'or raise the cap before the next run meets the wall'}]

def _memory_limit_mib(command: str) -> float:
    """The `MemoryMax=` of the test command in MiB; systemd spells it bare (bytes) or with a
    K/M/G suffix; no such setting in the line — 0.
    """
    found = re.search(r'MemoryMax=(\d+)([KMG]?)', command)
    if not found:
        return 0.0
    return int(found.group(1)) * {'': 1 / 1048576, 'K': 1 / 1024, 'M': 1.0, 'G': 1024.0}[found.group(2)]

