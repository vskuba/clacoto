"""Tests for the cannot-fail bad sample."""

from calc import calc_add


def test_no_assertion():
    """The test never asserts. no-assert"""
    calc_add(1, 2)


def test_constant_true():
    """The constant assertion is always true."""
    assert True


def test_constant_text():
    """The text assertion is always true."""
    assert 'text'


def test_constant_tuple():
    """The tuple assertion is always true."""
    a = 1
    b = 2
    assert (a, b)


def test_same_expression():
    """Both sides are the same expression."""
    x = calc_add(1, 2)
    assert x == x


def test_after_return():
    """The assertion follows an unconditional return."""
    return
    assert calc_add(1, 2) == 3


def test_conditional_if():
    """The only assertion is in a false if."""
    if False:
        assert calc_add(1, 2) == 3


def test_conditional_except():
    """The only assertion is in an except that never runs the assert."""
    try:
        result = calc_add(1, 2)
    except ZeroDivisionError:
        assert result == 3
