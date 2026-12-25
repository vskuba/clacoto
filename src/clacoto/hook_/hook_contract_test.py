"""Tests for the hook declaration contract, and the core's own HOOKS against it.

Search: hook contract tests, core HOOKS contract test, gate valve or asks contract
"""
import sys

import pytest

from clacoto.hook_.hook import HOOKS
from clacoto.hook_.hook_contract import hook_contract_check
from clacoto.hook_.hook_record import HookRecord


def test_the_core_hooks_keep_the_contract():
    """The core's HOOKS pass the contract: every run imports, every gate has a valve."""
    assert hook_contract_check(HOOKS) == []


def test_a_run_that_does_not_import_or_is_not_callable_is_a_finding():
    """A missing module, a missing function and a non-callable answer are findings."""
    assert hook_contract_check([_record(run='no_such_module:demo_run')])
    assert hook_contract_check([_record(run='clacoto.hook_.hook_contract:no_such_fn')])
    assert hook_contract_check([_record(run='clacoto.hook_.hook_contract:_HOOK_CONTRACT_KINDS')])


def test_kind_and_budget_must_be_known():
    """An unknown kind and a budget outside (0, 60000] are findings (HookRecord already enforces these)."""
    import types

    def raw(**overrides):
        fields = {'name': 'demo', 'events': ('Stop',), 'kind': 'record',
                  'run': 'clacoto.hook_.hook_contract:hook_contract_check',
                  'budget_ms': 100, 'valve': '', 'asks': '', 'package': 'demo'}
        fields.update(overrides)
        return types.SimpleNamespace(**fields)

    assert hook_contract_check([_record(kind='gate', valve='DEMO_PASS')]) == []
    assert hook_contract_check([raw(kind='gate')])                     # a gate without valve or asks
    assert hook_contract_check([raw(kind='odd')])
    assert hook_contract_check([raw(budget_ms=0)])
    assert hook_contract_check([raw(budget_ms=-5)])
    assert hook_contract_check([raw(budget_ms=True)])
    assert hook_contract_check([raw(budget_ms=60001)])
    assert hook_contract_check([raw(budget_ms=60000)]) == []


def test_a_gate_needs_a_valve_or_a_reason():
    """A gate with neither a valve nor an `asks` reason is a finding; either one answers."""
    assert hook_contract_check([_record(kind='gate')])
    assert hook_contract_check([_record(kind='gate', valve='DEMO_PASS')]) == []
    assert hook_contract_check([_record(kind='gate', asks='search first')]) == []


def test_a_name_is_unique_per_event_only():
    """The same name at two events is fine; the same (name, event) twice is a finding."""
    assert hook_contract_check([_record(events=('Stop',)), _record(events=('PreToolUse',))]) == []
    assert hook_contract_check([_record(), _record()])


def test_no_records_is_no_findings():
    """An empty declaration keeps the contract vacuously."""
    assert hook_contract_check([]) == []
    assert hook_contract_check(None) == []


def _record(**overrides):
    fields = {'name': 'demo', 'events': ('Stop',), 'kind': 'record',
              'run': 'clacoto.hook_.hook_contract:hook_contract_check', 'package': 'demo'}
    fields.update(overrides)
    return HookRecord(**fields)
