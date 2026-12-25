"""Tests for `code_refactor_report`: the plans as text a human reads and as JSON a machine reads.

The fixture family (a Python over-stuffed function, a PHP strategy pair and an observer, a
TypeScript singleton) goes through the report: the text report opens with the header, names
every plan by its id with its pattern, its evidence spot, the interfaces and the risk line;
the JSON report is the report dict itself — parseable, and stable for the same input (two
runs, the same text).
"""
import json
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.code_refactor_plan import code_refactor_plan_report  # noqa: E402
from clacoto_tools.code_.code_refactor_report import (  # noqa: E402
    CODE_REFACTOR_REPORT_SHOW_LIMIT, code_refactor_report_json, code_refactor_report_text)

FIXTURE = '''<?php
interface ShippingStrategy { public function cost(float $w): float; }

class OrderEvents {
    private array $listeners = [];
    public function subscribe(callable $l): void { $this->listeners[] = $l; }
    public function notify(string $e): void { foreach ($this->listeners as $l) { $l($e); } }
}

interface AccessVoterInterface { public function vote(array $user): bool; }
class PdfVoter implements AccessVoterInterface { public function vote(array $user): bool { return true; } }
class ZipVoter implements AccessVoterInterface { public function vote(array $user): bool { return false; } }
'''


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    (tmp_path / 'App').mkdir()
    (tmp_path / 'App' / 'app.php').write_text(FIXTURE, encoding='utf-8')
    return tmp_path


def test_text_report_reads_as_ranked_plans(root):
    """The header, then one block per plan: id, kind, pattern, evidence, interfaces, risk."""
    text = code_refactor_report_text(code_refactor_plan_report([root]))
    assert text.startswith('Pattern proposals —')
    assert 'plans' in text.splitlines()[1] and 'verdict:' in text.splitlines()[1]
    assert 'P-01' in text and 'P-02' in text
    assert '[smell]' in text or '[drift]' in text
    assert 'pattern:' in text and 'reuse:' in text and 'risk:' in text
    assert 'tests first:' in text and 'steps:' in text


def test_text_report_shows_top_n_and_counts_the_rest():
    """The text report shows the top ten ranked plans and counts the rest; JSON keeps every plan."""
    plans = [_plan(f'P-{i:02d}') for i in range(1, 13)]
    report = _report(plans)
    text = code_refactor_report_text(report)
    assert sum(1 for line in text.splitlines() if line.startswith('P-')) == CODE_REFACTOR_REPORT_SHOW_LIMIT
    assert f'{len(plans) - CODE_REFACTOR_REPORT_SHOW_LIMIT} more plans' in text
    assert '--all' in text
    parsed = json.loads(code_refactor_report_json(report))
    assert len(parsed['plans']) == len(plans)
    assert sum(1 for line in code_refactor_report_text(report, show=None).splitlines()
               if line.startswith('P-')) == len(plans)


def test_leave_as_is_plan_renders_its_verdict():
    """A leave plan carries its marker; a plan without a reuse list says `new seam`."""
    report = _report([_plan('P-01'), _plan('P-02', verdict='leave_as_is', reuse=[])])
    text = code_refactor_report_text(report)
    assert text.count('[leave as is]') == 1
    assert 'no existing device — a new seam' in text
    assert 'verdict: 1 propose, 1 leave as is' in text


def test_json_report_is_the_report_dict_and_is_stable(root):
    """Two runs over the same tree give byte-identical JSON — diffs stay meaningful."""
    first = code_refactor_report_json(code_refactor_plan_report([root]))
    second = code_refactor_report_json(code_refactor_plan_report([root]))
    assert first == second
    parsed = json.loads(first)
    assert parsed['plans'] and parsed['counts']['plans'] == len(parsed['plans'])
    plan = parsed['plans'][0]
    assert {'id', 'kind', 'pattern', 'rung', 'verdict', 'files', 'interfaces', 'tests_first',
            'steps', 'risk'} <= set(plan)


def test_empty_tree_yields_an_empty_but_valid_report(tmp_path):
    """A folder without parseable code still gives a report — zero plans, no crash."""
    (tmp_path / 'notes').mkdir()
    (tmp_path / 'notes' / 'readme.txt').write_text('nothing to parse', encoding='utf-8')
    report = code_refactor_plan_report([tmp_path])
    assert report['plans'] == [] and report['counts']['plans'] == 0
    assert code_refactor_report_text(report).startswith('Pattern proposals —')
    assert json.loads(code_refactor_report_json(report))['plans'] == []


def _plan(plan_id: str, kind: str = 'drift', verdict: str = 'propose', reuse=None) -> dict:
    """One synthetic plan — the report shape without the fixture family behind it."""
    return {'id': plan_id, 'kind': kind, 'title': f'{plan_id} plan', 'source': {},
            'evidence': [], 'pattern': {'id': 'service_layer', 'name_en': 'Service Layer',
                                        'why': 'one service per capability'},
            'rung': 'service_layer', 'verdict': verdict,
            'reuse': reuse if reuse is not None else [
                {'symbol': 'ReportService', 'file': 'App/app.php', 'line': 1}],
            'files': ['App/app.php'], 'interfaces': ['collaborators — injected services'],
            'tests_first': ['A test for the role — fails while it is missing.'],
            'steps': ['Write the failing test first.', 'Add the interfaces.', 'Wire the seam.'],
            'risk': {'level': 'medium', 'notes': 'the plan completes the shape'},
            'value': 2, 'risk_score': 7}


def _report(plans: list) -> dict:
    """A report dict around the synthetic plans — counts computed the way the planner computes them."""
    counts = {'plans': len(plans), 'by_kind': {'smell': 0, 'drift': 0},
              'by_risk': {'low': 0, 'medium': 0, 'high': 0},
              'by_verdict': {'propose': 0, 'leave_as_is': 0}}
    for plan in plans:
        counts['by_kind'][plan['kind']] += 1
        counts['by_risk'][plan['risk']['level']] += 1
        counts['by_verdict'][plan['verdict']] += 1
    return {'label': 'tmp', 'files': 1, 'langs': ['php'], 'plans': plans, 'counts': counts}