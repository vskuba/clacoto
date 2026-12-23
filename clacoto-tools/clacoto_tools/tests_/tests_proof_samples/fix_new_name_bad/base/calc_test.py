"""Tests for the new-name fix bad sample."""

from calc import calc_old


def test_old():
    """The old name works."""
    assert calc_old(1) == 1
