"""Tests for the days after which a thing reads as unused.

Search: unused days settings tests.
"""
import pytest

from clacoto.settings_.settings import SETTINGS
from clacoto.tool_.tool_unused import (TOOL_UNUSED_DAYS, TOOL_UNUSED_DAYS_SETTINGS,
                                      tool_unused_days)


def test_the_declared_defaults_are_the_ones_in_use():
    """The settings page and the reader name the same four numbers."""
    declared = {one.key: one.default for one in SETTINGS if one.key.startswith('unused.')}
    assert declared == {TOOL_UNUSED_DAYS_SETTINGS[kind]: days for kind, days in TOOL_UNUSED_DAYS.items()}
    assert tool_unused_days() == TOOL_UNUSED_DAYS


@pytest.mark.parametrize('stored, read', [(30, 30), (0, 1), (99999, 3650), ('junk', 45)])
def test_a_stored_number_is_kept_inside_the_bounds(monkeypatch, stored, read):
    """A number of the person's own is used; a broken one falls to the default."""
    monkeypatch.setattr('clacoto.tool_.tool_unused.config_setting_get', lambda key: stored)
    assert tool_unused_days()['project'] == read
