"""Tests for the cannot-fail good sample."""

import pytest

from calc import calc_add, calc_boom


def test_helper():
    """A local helper asserts."""
    _checks()


def test_raises():
    """pytest.raises counts as an assertion."""
    with pytest.raises(ValueError):
        calc_boom()


def test_mock():
    """mock.assert_* counts as an assertion. no-assert"""
    _Mock().assert_called_once()


def test_conditional_ran():
    """The conditional assertion runs."""
    if True:
        assert calc_add(1, 2) == 3


def test_two_assertions():
    """One assertion is outside the condition."""
    value = calc_add(1, 2)
    if value:
        assert value == 3
    assert value > 0


def _checks():
    """Local asserting helper."""
    assert calc_add(2, 3) == 5


class _Mock:
    """Small mock with an assert method."""

    def assert_called_once(self):
        """Assertion-like method."""
        return True
