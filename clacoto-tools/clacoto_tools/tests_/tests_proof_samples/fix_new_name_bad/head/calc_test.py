"""Tests for the new-name fix bad sample."""

import calc


def test_old():
    """The old name works."""
    assert calc.calc_old(1) == 1


def test_added():
    """The new name only works on the new code."""
    assert calc.calc_added(1) == 2
