"""Tests for the unproven fix bad sample."""

from calc import calc_limit


def test_limit_below():
    """The limit below the threshold works."""
    assert calc_limit(3) == 3


def test_limit_above_is_not_checked():
    """A nearby value passes on both codes."""
    assert calc_limit(7) == 7
