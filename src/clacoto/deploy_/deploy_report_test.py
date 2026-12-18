"""Tests for `deploy_report`: the finding vocabulary, the report renderer, the historical addresses.

The renderer is a leaf of the deploy package — the smoke and hooks CLIs import it without
touching `deploy_precheck`; these tests pin the rendering itself and that the precheck
module still serves every name at its old address.
"""
import clacoto.deploy_.deploy_precheck as pc
from clacoto.deploy_.deploy_report import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_ORDER,
                                           DEPLOY_PRECHECK_SHOW, DEPLOY_PRECHECK_STOP,
                                           deploy_report_format, deploy_report_stopped)


def test_stopped_counts_only_stop_findings():
    """Only `stop` entries hold the deploy; `look` and check messages are out of the count."""
    assert deploy_report_stopped([
        {'check': 'js', 'level': DEPLOY_PRECHECK_STOP},
        {'check': 'dead', 'level': DEPLOY_PRECHECK_LOOK},
        {'check': 'migrations', 'level': ''},
    ]) == 1
    assert deploy_report_stopped([]) == 0


def test_format_empty_means_checks_passed():
    """No findings — the report says the checks passed, not an empty string."""
    assert deploy_report_format([]) == 'Pre-deploy checks passed.'


def test_format_sections_follow_the_declared_order():
    """Sections follow `DEPLOY_PRECHECK_ORDER`, not the order the findings arrived in."""
    found = [{'check': 'keys', 'level': DEPLOY_PRECHECK_LOOK, 'where': 'c.py:1',
              'what': 'a key vanished'},
             {'check': 'js', 'level': DEPLOY_PRECHECK_STOP, 'where': 'a.js:2',
              'what': 'does not parse'}]
    out = deploy_report_format(found)
    assert out.index('js —') < out.index('keys —')
    assert '✗ Deploy is held: 1 stop findings' in out


def test_format_caps_findings_at_show():
    """More than `show` findings of one check — the rest is named by a count."""
    found = [{'check': 'dead', 'level': DEPLOY_PRECHECK_LOOK, 'where': f'{i}.py',
              'what': 'dead'} for i in range(DEPLOY_PRECHECK_SHOW + 2)]
    out = deploy_report_format(found)
    assert '… and 2 more' in out


def test_precheck_keeps_the_historical_addresses():
    """The public names stay at `deploy_precheck` — the same objects, not copies."""
    assert pc.deploy_precheck_format is deploy_report_format
    assert pc.deploy_precheck_stopped is deploy_report_stopped
    assert pc.DEPLOY_PRECHECK_STOP is DEPLOY_PRECHECK_STOP
    assert pc.DEPLOY_PRECHECK_LOOK is DEPLOY_PRECHECK_LOOK
    assert pc.DEPLOY_PRECHECK_ORDER is DEPLOY_PRECHECK_ORDER
    assert pc.DEPLOY_PRECHECK_SHOW is DEPLOY_PRECHECK_SHOW
