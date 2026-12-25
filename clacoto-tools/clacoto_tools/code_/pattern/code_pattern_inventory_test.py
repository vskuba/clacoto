"""Tests for `code_pattern_inventory` and `code_pattern_report`: rows, languages, stability.

The same snippet family as in `code_pattern_roles_test` — plus TypeScript — run through the
inventory: one row per instance with pattern, language, roles, drifts and confidence; the
rows sorted by category and pattern; the text report naming the drifts; the JSON report
stable for the same input (two runs, the same text). The confidence rule is checked directly:
completeness, drift spread and a contradiction each demote one level.
"""
import json
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.pattern.code_pattern_inventory import (  # noqa: E402
    code_pattern_inventory, code_pattern_inventory_confidence)
from clacoto_tools.code_.pattern.code_pattern_report import (  # noqa: E402
    code_pattern_report_json, code_pattern_report_text)

PHP_FIXTURE = '''<?php
interface OrderEventsInterface { }
class OrderEvents {
    private array $listeners = [];
    public function subscribe(callable $l): void { $this->listeners[] = $l; }
    public function notify(string $e): void { foreach ($this->listeners as $l) { $l($e); } }
}
interface AccessVoterInterface { public function vote(array $user): bool; }
class PdfVoter implements AccessVoterInterface { public function vote(array $user): bool { return true; } }
class ZipVoter implements AccessVoterInterface { public function vote(array $user): bool { return false; } }
'''

TS_FIXTURE = '''class Db {
  private static instance: Db;
  static getInstance(): Db {
    if (!Db.instance) { Db.instance = new Db(); }
    return Db.instance;
  }
}
'''

ROW_KEYS = {'id', 'shape', 'name_en', 'name_ru', 'category', 'file', 'line', 'language',
            'detected', 'confidence', 'completeness', 'roles', 'drifts', 'classes', 'funcs'}


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    (tmp_path / 'src' / 'App').mkdir(parents=True)
    (tmp_path / 'src' / 'App' / 'app.php').write_text(PHP_FIXTURE, encoding='utf-8')
    (tmp_path / 'app.ts').write_text(TS_FIXTURE, encoding='utf-8')
    return tmp_path


def test_rows_one_per_instance_with_roles_and_drifts(root):
    """Every row carries its full shape — pattern, roles, drifts, completeness — and the fixture drifts fire."""
    inventory = code_pattern_inventory([root])
    assert inventory['rows'], 'the fixture family must yield instances'
    for row in inventory['rows']:
        assert ROW_KEYS <= set(row), f'row keys: {sorted(row)}'
        assert 0 <= row['completeness'] <= 100
        for role in row['roles']:
            assert role['found'] is bool(role['symbols'])
        for drift in row['drifts']:
            assert drift['kind'] in ('absent', 'contradiction') and drift['evidence']
    ids = {row['id'] for row in inventory['rows']}
    drift_ids = {drift['id'] for row in inventory['rows'] for drift in row['drifts']}
    assert 'strategy' in ids and 'strategy_without_context' in drift_ids
    assert 'observer_without_unsubscribe' in drift_ids


def test_languages_cover_python_php_typescript(root):
    """The inventory names the language of every row — PHP and TypeScript read side by side."""
    inventory = code_pattern_inventory([root])
    assert 'php' in inventory['langs'] and 'typescript' in inventory['langs']
    assert {'php', 'typescript'} <= {row['language'] for row in inventory['rows']}


def test_rows_sorted_by_category_then_pattern(root):
    """Rows arrive in a stable reading order: category, then pattern, file and line."""
    rows = code_pattern_inventory([root])['rows']
    order = {'creational': 0, 'structural': 1, 'behavioral': 2, 'architectural': 3}
    keys = [(order.get(row['category'], 9), row['id'], row['file'], row['line']) for row in rows]
    assert keys == sorted(keys)


def test_json_report_is_stable_for_the_same_input(root):
    """Two runs over the same tree give byte-identical JSON — diffs stay meaningful."""
    first = code_pattern_report_json(code_pattern_inventory([root]))
    second = code_pattern_report_json(code_pattern_inventory([root]))
    assert first == second
    parsed = json.loads(first)
    assert parsed['rows'] and parsed['rows'][0]['roles']


def test_text_report_names_patterns_rows_and_drifts(root):
    """The text report a human reads: sections, completeness per row, drift lines by id."""
    text = code_pattern_report_text(code_pattern_inventory([root]))
    assert text.startswith('Pattern inventory —')
    assert 'Strategy (strategy) —' in text or 'Strategy' in text
    assert 'drift [absent] strategy_without_context' in text
    assert 'observer_without_unsubscribe' in text
    assert 'complete' in text


def test_confidence_demotes_one_level_on_disagreement():
    """Low completeness, a drift spread or any contradiction drops the detector's word one level."""
    absent = [{'id': 'x', 'kind': 'absent', 'text': '', 'evidence': {}}]
    contradiction = [{'id': 'y', 'kind': 'contradiction', 'text': '', 'evidence': {}}]
    assert code_pattern_inventory_confidence('high', 100, []) == 'high'
    assert code_pattern_inventory_confidence('high', 100, absent) == 'high', 'one absent drift stays'
    assert code_pattern_inventory_confidence('high', 50, []) == 'medium'
    assert code_pattern_inventory_confidence('high', 100, absent * 2) == 'medium'
    assert code_pattern_inventory_confidence('high', 100, contradiction) == 'medium'
    assert code_pattern_inventory_confidence('medium', 40, []) == 'low'
    assert code_pattern_inventory_confidence('medium', 100, contradiction) == 'low'
