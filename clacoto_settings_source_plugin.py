"""Test-only discovery of the core's `clacoto.settings` entry points in a source checkout.

A pytest run in a checkout does not install the base distribution, so importlib metadata has no
`clacoto.settings` entry points. The installed package does; this plugin reads the same
declarations from `pyproject.toml` and registers their rows for each test, matching production.

Search: source checkout settings entry point plugin, register core settings rows in tests.
Documentation: docs_blocks
"""
import importlib
import tomllib
from pathlib import Path

import pytest

from clacoto_tools.config_.config_setting import ConfigSetting, config_setting_register


def _settings_rows():
    data = tomllib.loads((Path(__file__).resolve().parent / 'pyproject.toml').read_text(
        encoding='utf-8'))
    entries = data.get('project', {}).get('entry-points', {}).get('clacoto.settings', {})
    rows = []
    for value in entries.values():
        module_name, _, function_name = str(value).partition(':')
        function = getattr(importlib.import_module(module_name), function_name)
        answer = function()
        for row in answer.get('settings') or []:
            rows.append(ConfigSetting.from_dict(row))
    return rows


@pytest.fixture(autouse=True)
def clacoto_settings_source_registration():
    """The core settings rows an installed base would expose through entry-point metadata."""
    config_setting_register(_settings_rows())
    yield
