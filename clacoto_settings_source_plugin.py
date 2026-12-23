"""Test-only discovery of the core's `clacoto.settings` entry points in a source checkout.

A pytest run in a checkout does not install the base distribution, so importlib metadata has no
`clacoto.settings` entry points. The installed package does; this plugin reads the same
declarations from `pyproject.toml` and registers their rows for each test, matching production.

Search: source checkout settings entry point plugin, register core settings rows in tests.
Documentation: docs_blocks
"""
from pathlib import Path

import pytest

from clacoto_tools.config_.config_setting import (config_setting_register,
                                                   config_setting_source_rows)


@pytest.fixture(autouse=True)
def clacoto_settings_source_registration():
    """The core settings rows an installed base would expose through entry-point metadata.

    Search: source checkout settings rows fixture, register settings rows for tests.
    """
    config_setting_register(_settings_rows())
    yield


def _settings_rows():
    return config_setting_source_rows(Path(__file__).resolve().parent)


# The test sandbox sweep runs in `pytest_cmdline_main`, before the per-test fixture, and asks the
# store for its keep knobs; register the source rows at import so that early read sees them.
config_setting_register(_settings_rows())
