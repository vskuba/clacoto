"""The contract a package's hook declaration must keep, proved before the suite ships it.

Search: hook contract check, prove hook records, HOOKS contract test

`hook_contract_check(records)` answers the findings of a declaration, [] when it keeps the
contract: `run` imports and is callable, `kind` and `budget_ms` are known, a `gate` has a
valve or says why not (an `asks` reason), and `name` is unique per event. The core runs it on
its own `HOOKS`; an add-on calls it from its test over its own list — the same proof for
every package.

Documentation: hook_records
"""
import importlib

_HOOK_CONTRACT_KINDS = ('gate', 'show', 'record')
_HOOK_CONTRACT_BUDGET_MAX = 60000


def hook_contract_check(records) -> list:
    """The findings of a hook declaration; [] — the contract is kept.

    Search: check hook records contract, HOOKS findings, gate valve or reason

    Args:
        records: the package's `HOOKS` list (or any list of hook records).

    Returns:
        list[str]: one finding per broken rule, in declaration order.
    """
    findings = []
    seen = set()
    for record in records or []:
        name = getattr(record, 'name', '') or '?'
        for event in getattr(record, 'events', ()) or ():
            if (name, event) in seen:
                findings.append(f"hook '{name}': event '{event}' is declared twice")
            seen.add((name, event))
        run = str(getattr(record, 'run', '') or '')
        module, _, func = run.partition(':')
        try:
            target = getattr(importlib.import_module(module), func)
        except Exception as bad:                                       # noqa: BLE001 — one finding, the rest go on
            findings.append(f"hook '{name}': run {run!r} does not import: {bad}")
        else:
            if not callable(target):
                findings.append(f"hook '{name}': run {run!r} is not callable")
        kind = getattr(record, 'kind', '')
        if kind not in _HOOK_CONTRACT_KINDS:
            findings.append(f"hook '{name}': kind {kind!r} is not one of "
                            f"{', '.join(_HOOK_CONTRACT_KINDS)}")
        budget = getattr(record, 'budget_ms', None)
        if isinstance(budget, bool) or not isinstance(budget, (int, float)) \
                or not 0 < budget <= _HOOK_CONTRACT_BUDGET_MAX:
            findings.append(f"hook '{name}': budget_ms {budget!r} is not a number in "
                            f"(0, {_HOOK_CONTRACT_BUDGET_MAX}]")
        if kind == 'gate' and not getattr(record, 'valve', '') and not getattr(record, 'asks', ''):
            findings.append(f"hook '{name}': a hook that stops needs a valve or a reason in 'asks'")
    return findings
