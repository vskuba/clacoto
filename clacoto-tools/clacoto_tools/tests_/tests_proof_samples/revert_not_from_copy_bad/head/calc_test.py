"""Tests for the not-from-copy revert sample."""

import os
import sys

sys.path.insert(0, os.environ['TESTS_PROOF_SAMPLE_ORIGIN'])
from calc import calc_limit


def test_limit_below():
    """The limit below the threshold works."""
    assert calc_limit(3) == 3


def test_limit_above():
    """The fixed threshold is loaded from the original checkout."""
    assert calc_limit(20) == 5
