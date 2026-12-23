"""Tests for the cannot-fail good sample."""

from calc import calc_add


def test_add():
    """Adding works."""
    assert calc_add(1, 2) == 3
