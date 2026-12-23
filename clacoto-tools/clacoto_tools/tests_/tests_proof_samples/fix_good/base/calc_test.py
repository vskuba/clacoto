"""Tests for the fix good sample."""

from calc import calc_limit


def test_limit_below():
    """The limit below the threshold works."""
    assert calc_limit(3) == 3
