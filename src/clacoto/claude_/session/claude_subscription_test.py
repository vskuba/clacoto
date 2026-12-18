"""Checks for claude_subscription: the weekly-reset drift sign of one account.

Covers: a hours-long shift of the weekly reset is one account, a gap in days is another;
an empty/zero/non-numeric reset matches nothing; the drift is the caller's parameter and
its edge is exclusive. The cases the dsh saving and the session rate readers each carried
a copy of, ported once with the drift as a parameter.
"""
from clacoto.claude_.session.claude_subscription import claude_subscription_same

# The tolerance the readers keep: hours of drift — still the same account, days — another.
DRIFT = 4 * 3600


def test_same_matches_drift_not_gaps():
    """A hours-long shift of the weekly reset is one account; a gap in days is another."""
    assert claude_subscription_same('1795777200', '1795780800', DRIFT)     # a case from life: a one-hour shift
    assert claude_subscription_same(1795777200, '1795777200', DRIFT)       # a number and a string
    assert not claude_subscription_same('1795777200', str(1795777200 + 86400), DRIFT)
    assert not claude_subscription_same('1795777200', str(1795777200 + 3 * 86400), DRIFT)


def test_empty_or_zero_reset_matches_nothing():
    """An empty/zero reset is "account unknown", not a reset — it never matches."""
    assert not claude_subscription_same('', '', DRIFT)
    assert not claude_subscription_same('', '1795777200', DRIFT)
    assert not claude_subscription_same(None, '1795777200', DRIFT)
    assert not claude_subscription_same(0, 0, DRIFT)


def test_non_numeric_reset_matches_nothing():
    """A value that is not a number parses to nothing and never matches."""
    assert not claude_subscription_same('soon', '1795777200', DRIFT)
    assert not claude_subscription_same('1795777200', 'soon', DRIFT)


def test_drift_is_the_callers_parameter():
    """The tolerance is passed, not hard-coded: a tighter drift splits what a wider one joins."""
    left, right = '1795777200', str(1795777200 + 3600)
    assert claude_subscription_same(left, right, 4 * 3600)
    assert not claude_subscription_same(left, right, 1800)


def test_drift_edge_is_exclusive():
    """A difference of exactly the drift is already another account — strictly less passes."""
    assert not claude_subscription_same('1795777200', str(1795777200 + DRIFT), DRIFT)
    assert claude_subscription_same('1795777200', str(1795777200 + DRIFT - 1), DRIFT)