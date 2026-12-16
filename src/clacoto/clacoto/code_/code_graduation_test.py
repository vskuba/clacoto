"""Checks for `code_graduation`: the measured verdict and the cheap candidate note.

The report is fed an explicit inventory and journal so no real catalog or machine journal
is touched: the thresholds, the base → edge blocker and the synthetic-drop are proven on
fixtures. The base declares no domain now, so each check runs against a synthetic
declaration — the report machinery is tested, not any particular domain.

Search: code_graduation tests, graduation readiness fixtures.
"""
import pytest
import textwrap

from clacoto.clacoto.code_ import code_graduation as cg
from clacoto.clacoto.code_ import code_domain as cdom

# A synthetic domain over the two whole packages the fixtures create; the names stand in
# for any future incubating domain and match no real base package.
FAKE_DOMAINS = {'demo': {'packages': ('demo_', 'demo2_'), 'skills': (), 'hooks': ()}}



def test_ready_when_thresholds_met_and_no_base_edge(tmp_path):
    """Enough public functions and live runs, zero base → domain sites: READY."""
    _file(tmp_path, 'src/clacoto/demo_/m0.py', 'def f0() -> None:\n    return None\n')
    report = cg.code_graduation_report(
        tmp_path, events=_runs('demo_', 12, synthetic=3), inventory=_inventory('demo_', 20))

    row = next(one for one in report if one['domain'] == 'demo')
    assert row['functions'] == 20
    assert row['runs'] == 12                       # the 3 synthetic runs are not usage
    assert row['base_sites'] == 0
    assert row['ready'] is True and row['blockers'] == []


def test_base_edge_blocks_graduation(tmp_path):
    """A base package reading the domain is the decisive blocker, whatever the counts."""
    _file(tmp_path, 'src/clacoto/demo2_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo2_.demo_tool import demo_tool\n')
    report = cg.code_graduation_report(
        tmp_path, events=_runs('demo2_', 30), inventory=_inventory('demo2_', 30))

    row = next(one for one in report if one['domain'] == 'demo')
    assert row['base_sites'] == 1
    assert row['ready'] is False
    assert any('base -> domain' in b for b in row['blockers'])


def test_thresholds_block_when_short(tmp_path):
    """Too few functions or runs: not ready, the shortfall named in the blockers."""
    _file(tmp_path, 'src/clacoto/demo_/m0.py', 'def f0() -> None:\n    return None\n')
    report = cg.code_graduation_report(
        tmp_path, events=_runs('demo_', 2), inventory=_inventory('demo_', 3))

    row = next(one for one in report if one['domain'] == 'demo')
    assert row['ready'] is False
    assert any('public functions' in b for b in row['blockers'])
    assert any('live runs' in b for b in row['blockers'])


def test_candidates_one_line_per_ready_domain_and_failure_soft(tmp_path, monkeypatch):
    """The cheap note names ready domains only, names no extension, and never raises."""
    _file(tmp_path, 'src/clacoto/demo_/m0.py', 'def f0() -> None:\n    return None\n')
    monkeypatch.setattr(cg, 'code_graduation_report',
                        lambda root='.': [{'domain': 'demo', 'functions': 20,
                                           'runs': 12, 'ready': True},
                                          {'domain': 'other', 'functions': 1,
                                           'runs': 0, 'ready': False}])
    lines = cg.code_graduation_candidates(tmp_path)
    assert len(lines) == 1 and 'demo' in lines[0] and 'clacoto-' not in lines[0]

    def _boom(root='.'):
        raise RuntimeError('boom')
    monkeypatch.setattr(cg, 'code_graduation_report', _boom)
    assert cg.code_graduation_candidates(tmp_path) == []


def test_format_names_the_verdict_and_the_debt(tmp_path):
    """The report text carries the verdict, the counts and the base → domain edge."""
    _file(tmp_path, 'src/clacoto/demo2_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo2_.demo_tool import demo_tool\n')
    text = cg.code_graduation_format(cg.code_graduation_report(
        tmp_path, events=_runs('demo2_', 30), inventory=_inventory('demo2_', 30)))
    assert 'demo: NOT READY' in text
    assert 'image_ -> demo2_' in text
    assert f'>= {cdom.CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS} public functions' in text


def test_report_is_empty_when_the_declaration_is_empty(tmp_path, monkeypatch):
    """No declared domain, no rows: the graduation report of a base with no domain is empty."""
    monkeypatch.setattr(cdom, 'CODE_DOMAINS', {})
    monkeypatch.setattr(cg, 'CODE_DOMAINS', {})
    assert cg.code_graduation_report(tmp_path, events=[], inventory=[]) == []


def test_graduation_ignores_test_file_edges(tmp_path):
    """A base test reaching the domain is not debt: only production base → domain sites block."""
    _file(tmp_path, 'src/clacoto/demo2_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film_test.py',
          'from clacoto.demo2_.demo_tool import demo_tool\n')
    report = cg.code_graduation_report(
        tmp_path, events=_runs('demo2_', 12), inventory=_inventory('demo2_', 20))

    row = next(one for one in report if one['domain'] == 'demo')
    assert row['base_sites'] == 0
    assert row['ready'] is True


def _file(root, name, code):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')


def _inventory(pkg, count):
    return [{'kind': 'func', 'where': f'src/clacoto/{pkg}/m{i}.py', 'name': f'f{i}'}
            for i in range(count)]


def _runs(pkg, count, synthetic=0):
    live = [{'kind': 'run', 'name': f'clacoto.{pkg}.m{i}', 't': 1,
             'session': 'real-session', 'cwd': '/tmp/proj'} for i in range(count)]
    fake = [{'kind': 'run', 'name': f'clacoto.{pkg}.m{i}', 't': 1, 'synthetic': True,
             'session': 'continuous-x', 'cwd': '/tmp/proj'} for i in range(synthetic)]
    return live + fake


@pytest.fixture(autouse=True)
def _synthetic_declaration(monkeypatch):
    """The report loop reads `cg.CODE_DOMAINS`; the classifier functions read `cdom`'s."""
    monkeypatch.setattr(cdom, 'CODE_DOMAINS', FAKE_DOMAINS)
    monkeypatch.setattr(cg, 'CODE_DOMAINS', FAKE_DOMAINS)
