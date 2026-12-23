"""Tests for the weakened good sample."""

from calc import calc_add, calc_old_func


def test_add():
    """Adding works."""
    assert calc_add(1, 2) == 3


def test_old():
    """The old function works."""
    assert calc_old_func(1) == 1
