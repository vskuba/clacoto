"""Tests for the weakened bad sample."""

import pytest

from calc import calc_add, calc_boom, calc_sub


def test_assertion_removed():
    """The assertion is checked."""
    assert calc_add(1, 2) == 3


def test_remove_me():
    """The removed test runs add."""
    assert calc_add(2, 3) == 5


def test_skip_added():
    """The skip sample starts without a skip."""
    assert calc_add(4, 1) == 5


def test_expected_changed():
    """The expected value is checked."""
    assert calc_sub(5, 2) == 3


def test_loosened_in():
    """Exact comparison with in."""
    assert calc_add(1, 2) == 3


def test_loosened_ge():
    """Exact comparison with greater or equal."""
    assert calc_add(2, 2) == 4


def test_loosened_truth():
    """Exact comparison with a truth check."""
    assert calc_add(0, 0) == 0


def test_loosened_raises():
    """The exception type is exact."""
    with pytest.raises(ValueError):
        calc_boom()
