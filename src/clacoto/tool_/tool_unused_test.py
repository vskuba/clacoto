"""Tests for the days after which a thing reads as unused.

Search: unused days settings tests.
"""
import pytest

from clacoto.settings_.settings import SETTINGS
from clacoto.tool_.tool_unused import TOOL_UNUSED_DAYS, tool_unused_days


def test_the_declared_defaults_are_the_ones_in_use():
    """The settings page and the reader name the same four numbers."""
    declared = {one.key: one.default for one in SETTINGS if one.key.startswith('unused.')}
    assert declared == {f'unused.{kind}_days': days for kind, days in TOOL_UNUSED_DAYS.items()}
    assert tool_unused_days() == TOOL_UNUSED_DAYS


@pytest.mark.parametrize('stored, read', [(30, 30), (0, 1), (99999, 3650), ('junk', 45)])
def test_a_stored_number_is_kept_inside_the_bounds(monkeypatch, stored, read):
    """A number of the person's own is used; a broken one falls to the default."""
    monkeypatch.setattr('clacoto.tool_.tool_unused.config_setting_get', lambda key: stored)
    assert tool_unused_days()['project'] == read


def test_new_improved_and_recipe_have_a_number_each(monkeypatch):
    """Three settings: changing one badge's days leaves the others alone; a lost one defaults."""
    from clacoto.tool_ import tool_stats_changes as changes
    assert changes.tool_stats_changes_badge_days() == {
        'new': 7, 'improved': 7, 'recipe': 7, 'candidate_processed': 7, 'proposal_processed': 7,
        'error_processed': 7, 'event_processed': 7}
    monkeypatch.setattr(changes, 'config_setting_get',
                        {'badges.new_days': 14, 'badges.improved_days': 0,
                         'badges.recipe_new_days': 21}.get)
    assert changes.tool_stats_changes_badge_days() == {
        'new': 14, 'improved': 1, 'recipe': 21, 'candidate_processed': 7, 'proposal_processed': 7,
        'error_processed': 7, 'event_processed': 7}
    monkeypatch.setattr(changes, 'config_setting_get', {'badges.new_days': 9}.get)
    assert changes.tool_stats_changes_badge_days() == {
        'new': 9, 'improved': 7, 'recipe': 7, 'candidate_processed': 7, 'proposal_processed': 7,
        'error_processed': 7, 'event_processed': 7}
