"""Compat proof: released add-ons still import the old `gate` addresses.

Search: gate address compat test, old claude_hook_gate names, alias module import test.
Documentation: claude_hook_policy
"""
import importlib
import warnings

from clacoto.hook_.claude_hook import claude_hook_answer as new_answer
from clacoto.hook_.claude_hook import claude_hook_policy as new_policy


def test_old_policy_address_answers_with_the_new_module():
    """`gate.claude_hook_gate` imports the canonical policy module, old names included."""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        old = importlib.import_module('clacoto.hook_.claude_hook.gate.claude_hook_gate')
    assert old is new_policy
    for name in ('off', 'command_valve', 'spot', 'noted', 'note', 'asked', 'remember',
                 'forget'):
        old_name = f'claude_hook_gate_{name}'
        assert getattr(old, old_name) is getattr(new_policy, f'claude_hook_policy_{name}')


def test_old_answer_address_answers_with_the_new_module():
    """`gate.claude_hook_gate_answer` imports the canonical answer module, old names too."""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        old = importlib.import_module('clacoto.hook_.claude_hook.gate.claude_hook_gate_answer')
    assert old is new_answer
    assert old.claude_hook_gate_answer is new_answer.claude_hook_answer
    assert (old.claude_hook_gate_answer_failure_widget
            is new_answer.claude_hook_answer_failure_widget)


def test_old_names_work_from_the_old_address(monkeypatch):
    """The names add-ons actually use work through the old address, not only by identity."""
    monkeypatch.delenv('CLAUDE_GATE_DEPLOY_PASS', raising=False)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        old = importlib.import_module('clacoto.hook_.claude_hook.gate.claude_hook_gate')
    assert old.claude_hook_gate_off('CLAUDE_GATE_DEPLOY_PASS', command='echo hi') is False
    assert old.claude_hook_gate_off('CLAUDE_GATE_DEPLOY_PASS',
                                   command='CLAUDE_GATE_DEPLOY_PASS=1 echo hi') is True
