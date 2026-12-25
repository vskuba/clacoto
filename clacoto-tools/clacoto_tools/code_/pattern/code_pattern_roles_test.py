"""Tests for `code_pattern_roles`: shape resolution and the three signature drifts on snippets.

The fixtures prove the questions the role model answers: a voter pair — a strategy the
detector fires with high confidence but no context holds it (`strategy_without_context`);
an events class that subscribes and notifies but never unsubscribes
(`observer_without_unsubscribe`, an optional role whose absence is itself the drift); a class
the container config declares a factory while the code creates nothing
(`factory_config_contradicts`, a `contradiction` drift). Completeness counts required roles;
a dialect is measured against its parent shape; a shape without a check keeps the carrier-only
fallback. No live code is read: everything is own snippets in temporary files.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.code_tree import code_tree_facts  # noqa: E402
from clacoto_tools.code_.pattern.code_pattern import code_pattern_detect, CodePatternCtx  # noqa: E402
from clacoto_tools.code_.pattern.code_pattern import code_pattern_texts  # noqa: E402
from clacoto_tools.code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG  # noqa: E402
from clacoto_tools.code_.pattern.code_pattern_roles import (  # noqa: E402
    CODE_PATTERN_ROLES_SHAPE_CHECKS, CODE_PATTERN_ROLES_SHAPES, code_pattern_roles_check, code_pattern_roles_resolve)

PHP_FIXTURE = '''<?php
interface ShippingStrategy { public function cost(float $w): float; }

class OrderEvents {
    private array $listeners = [];
    public function subscribe(callable $l): void { $this->listeners[] = $l; }
    public function notify(string $e): void { foreach ($this->listeners as $l) { $l($e); } }
}

class ReportFactory { public function help(): string { return 'no creation here'; } }

interface AccessVoterInterface { public function vote(array $user): bool; }
class PdfVoter implements AccessVoterInterface { public function vote(array $user): bool { return true; } }
class ZipVoter implements AccessVoterInterface { public function vote(array $user): bool { return false; } }
'''

CONFIG_FIXTURE = '''services:
  App\\Report:
    factory: ['App\\ReportFactory', create]
'''


@pytest.fixture()
def verdicts(tmp_path: Path) -> list:
    root = tmp_path
    (root / 'src' / 'App').mkdir(parents=True)
    (root / 'src' / 'App' / 'app.php').write_text(PHP_FIXTURE, encoding='utf-8')
    (root / 'config').mkdir()
    (root / 'config' / 'services.yaml').write_text(CONFIG_FIXTURE, encoding='utf-8')
    return _verdicts(root)


def test_an_instance_without_a_class_stands_for_its_file(tmp_path):
    """A pattern found in plain functions has no class: its carrier role names the file, the check does not crash."""
    (tmp_path / 'a.py').write_text('def run():\n    return 1\n', encoding='utf-8')
    facts = code_tree_facts([str(tmp_path)])
    ctx = CodePatternCtx(facts, code_pattern_texts(facts))
    inst = {'file': 'a.py', 'line': 1, 'classes': [], 'funcs': [], 'cues': [], 'evidence': []}
    shapes = [one['id'] for one in CODE_PATTERN_CATALOG]
    found = [code_pattern_roles_check(one, {'id': one, **inst}, ctx) for one in shapes]
    assert any(sym['symbol'] == 'a.py' for one in found for role in one['roles'] for sym in role['symbols'])


def test_resolve_dialect_to_parent_shape():
    """A dialect is measured against its parent shape; every catalog id resolves to a shape."""
    assert code_pattern_roles_resolve('strategy_via_tagged_services') == 'strategy'
    assert code_pattern_roles_resolve('factory_via_di_container') == 'factory_method'
    assert code_pattern_roles_resolve('observer_via_listeners') == 'observer'
    assert code_pattern_roles_resolve('memento_via_snapshots') == 'memento'
    assert code_pattern_roles_resolve('strategy') == 'strategy'
    assert CODE_PATTERN_ROLES_SHAPES['chain_of_responsibility'] == 'chain_of_responsibility'
    for entry in CODE_PATTERN_CATALOG:  # every catalog id resolves to a known shape
        assert code_pattern_roles_resolve(entry['id'])


def test_strategy_without_context(verdicts):
    """A voter pair the detector fires with confidence, yet no context holds it — the drift."""
    hits = [(inst, v) for inst, v in verdicts
            if v['shape'] == 'strategy' and 'strategy_without_context' in
            [drift['id'] for drift in v['drifts']]]
    assert len(hits) == 2, 'both voters: an interchangeable algorithm nobody holds'
    inst, verdict = hits[0]
    assert inst['confidence'] == 'medium', 'the detector itself is not suspicious'
    by_role = {role['role']: role for role in verdict['roles']}
    assert by_role['contract']['found'] and by_role['implementations']['found']
    assert not by_role['context']['found']
    assert by_role['context']['symbols'] == [] and by_role['context']['expect']
    drift = [d for d in verdict['drifts'] if d['id'] == 'strategy_without_context'][0]
    assert drift['kind'] == 'absent' and drift['evidence']['file'] == str(inst['file'])
    assert verdict['completeness'] == 67  # contract and implementations, two of three


def test_observer_without_unsubscribe(verdicts):
    """An optional role whose absence is itself a named drift: subscribe and notify, never detach."""
    hits = [(inst, v) for inst, v in verdicts
            if v['shape'] == 'observer' and 'observer_without_unsubscribe' in
            [drift['id'] for drift in v['drifts']]]
    assert len(hits) == 1
    _, verdict = hits[0]
    by_role = {role['role']: role for role in verdict['roles']}
    assert by_role['subscription']['found'] and by_role['notification']['found']
    assert not by_role['unsubscribe']['found'] and not by_role['unsubscribe']['required']
    assert verdict['completeness'] == 100, 'an optional role is not measured by completeness'


def test_factory_config_contradicts(verdicts):
    """The container config declares a factory, the code creates nothing — a contradiction drift."""
    hits = [(inst, v) for inst, v in verdicts if inst['id'] == 'factory_via_di_container']
    assert len(hits) == 1
    inst, verdict = hits[0]
    assert _v_ids(verdict) == ['factory_config_contradicts']
    drift = verdict['drifts'][0]
    assert drift['kind'] == 'contradiction'
    assert 'services.yaml' in str(drift['evidence']), 'evidence names the config file'
    assert inst['confidence'] == 'high', 'the config cue reads as strong to the detector'


def test_verdict_shape_is_json_stable(verdicts):
    """A verdict survives JSON round-trip and carries completeness in percent, 0 to 100."""
    for _, verdict in verdicts:
        assert json.loads(json.dumps(verdict)) == verdict
    assert 0 <= verdicts[0][1]['completeness'] <= 100


def test_carrier_only_fallback_for_unknown_shape():
    """Every catalog shape has a check; an id the catalog does not know keeps the carrier role."""
    ctx = SimpleNamespace(classes={'PdfVoter': {'name': 'PdfVoter', 'file': 'a.php', 'line': 3}})
    assert all(code_pattern_roles_resolve(entry['id']) in CODE_PATTERN_ROLES_SHAPE_CHECKS
               for entry in CODE_PATTERN_CATALOG)
    inst = {'id': 'not_in_the_catalog', 'file': 'a.php', 'line': 3, 'classes': ['PdfVoter'], 'funcs': []}
    verdict = code_pattern_roles_check('not_in_the_catalog', inst, ctx)
    assert verdict['shape'] == 'not_in_the_catalog'
    assert verdict['completeness'] == 100 and not verdict['drifts']
    assert verdict['roles'][0]['role'] == 'carrier' and verdict['roles'][0]['found']
    json.dumps(verdict)


def _verdicts(root: Path) -> list:
    """Every detector instance of the root with its role verdict — `[(instance, verdict)]`."""
    paths = [str(p) for p in sorted(root.rglob('*')) if p.is_file() and p.suffix == '.php']
    facts = code_tree_facts(paths)
    texts = code_pattern_texts(facts)
    ctx = CodePatternCtx(facts, texts)
    return [(inst, code_pattern_roles_check(inst['id'], inst, ctx))
            for inst in code_pattern_detect(facts, texts)['instances']]


def _v_ids(verdict) -> list:
    return [drift['id'] for drift in verdict['drifts']]
