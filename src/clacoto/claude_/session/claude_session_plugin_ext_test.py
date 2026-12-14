"""The session tools bind the harness extension as a real module global.

A module-level `__getattr__` does not serve the module's own global lookups, so a lazy
shim left `claude_plugin_ext` undefined inside the functions and the session table died
with NameError. The name must be in the module namespace right after import.
"""
import importlib

import pytest


@pytest.mark.parametrize('name', ['claude_session_tokens', 'claude_session_switch', 'claude_session_live'])
def test_plugin_ext_is_a_module_global(name):
    module = importlib.import_module(f'clacoto.claude_.session.{name}')
    assert 'claude_plugin_ext' in vars(module)
    assert module.claude_plugin_ext is not None
