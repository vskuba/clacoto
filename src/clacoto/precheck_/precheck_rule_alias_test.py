"""Tests for the `alias` precheck rule — offline.

Search: alias precheck rule tests.
Documentation: deploy_precheck
"""

import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import clacoto.deploy_.deploy_precheck as pc
from clacoto.deploy_.deploy_precheck import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_STOP,
                                     deploy_precheck, deploy_precheck_format,
                                     deploy_precheck_stopped, deploy_precheck_main)
from clacoto.deploy_.deploy_report import DEPLOY_PRECHECK_ORDER
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_rules import PRECHECK_RULES
from clacoto.precheck_.precheck_base_test import _git
from clacoto.precheck_.precheck_rule_alias import precheck_rule_alias
import types

def test_alias_wall_holds_the_deploy_on_a_fake_clock(monkeypatch):
    """`alias` is clean today, and one day past the earliest row date it stops with a wall.

    The registry is fully dated (wave 3 of the temporary-code sweep), so this proves the other
    half of that work: a passed `remove_after` is not a note, it is a stop — "remove it or push
    the date". The clock is faked rather than a row edited, because the rows must not move for a
    test; the check under test reads the date, it does not write one.
    """
    import datetime
    from clacoto.clacoto import clacoto_alias as ca

    root = Path(__file__).resolve().parents[3]
    assert [one for one in precheck_rule_alias(root, lambda *a: None)
            if one['level'] == DEPLOY_PRECHECK_STOP] == []           # today: nothing is due

    class _ClockDate:
        @classmethod
        def today(cls):
            return datetime.date(2027, 1, 16)

    monkeypatch.setattr(ca, 'datetime', types.SimpleNamespace(date=_ClockDate))
    past = [one for one in precheck_rule_alias(root, lambda *a: None)
            if one['level'] == DEPLOY_PRECHECK_STOP]
    assert past, 'a row past its remove_after did not hold the deploy'
    assert all(one['check'] == 'alias' for one in past)
    assert all('past its remove_after' in one['what'] for one in past)
    assert '2027-01-15' in past[0]['what']
