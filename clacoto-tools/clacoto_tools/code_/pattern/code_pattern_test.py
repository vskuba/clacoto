"""Tests for `code_pattern_detect`: catalog integrity and pattern detection on snippets.

Two check layers: the `CODE_PATTERN_CATALOG` catalog (58 unique ids, valid categories,
non-empty text `desc`, `dialect_of` links) and detection on small PHP/Python snippets
in temporary files. The snippets prove
ten patterns as instances and two negatives (a named "factory" without creator methods and a plain
fluent class — only a hint, not an instance). No live code is read: examples are own snippets.
"""
import tempfile
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.code_tree import code_tree_facts  # noqa: E402
from clacoto_tools.code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG  # noqa: E402
from clacoto_tools.code_.pattern.code_pattern import code_pattern_detect  # noqa: E402

VALID_CATEGORIES = {'creational', 'structural', 'behavioral', 'architectural'}

# Twenty-three classic GoF — one per its category.
GOF_IDS = {
    'factory_method', 'abstract_factory', 'builder', 'singleton', 'prototype',
    'adapter', 'bridge', 'composite', 'decorator', 'facade', 'flyweight', 'proxy',
    'chain_of_responsibility', 'command', 'interpreter', 'iterator', 'mediator', 'memento',
    'observer', 'state', 'strategy', 'template_method', 'visitor',
}

# Thirteen standalone patterns beyond the GoF classics.
STANDALONE_IDS = {
    'repository', 'service_layer', 'data_mapper', 'active_record', 'unit_of_work', 'registry',
    'specification', 'front_controller', 'mvc', 'dependency_injection', 'pipeline_middleware',
    'event_dispatcher', 'parameter_object',
}

# Snippet with ten patterns: strategy+bridge, abstract factory, factory method, repository,
# chain of responsibility, singleton, prototype, decorator, observer — plus a Python builder.
PHP_FIXTURE = '''<?php
interface ShipmentStrategy { public function cost(float $w): float; }
class FlatRate implements ShipmentStrategy {
    public function cost(float $w): float { return 5.0; }
}
class Weighted implements ShipmentStrategy {
    public function cost(float $w): float { return $w * 2.0; }
}
class ShippingCalculator {
    private ShipmentStrategy $strategy;
    public function __construct(ShipmentStrategy $strategy) { $this->strategy = $strategy; }
    public function quote(float $w): float { return $this->strategy->cost($w); }
}

interface UiFactory { public function createButton(): string; }
class ButtonFactory implements UiFactory {
    public function createButton(): string { return 'button'; }
}
class CheckBoxFactory implements UiFactory {
    public function createButton(): string { return 'checkbox'; }
}

class ShipmentFactory {
    public function createFlat(): ShipmentStrategy { return new FlatRate(); }
    public function createWeighted(): ShipmentStrategy { return new Weighted(); }
}

class OrderRepository {
    private array $rows = [];
    public function save(object $order): void { $this->rows[] = $order; }
    public function find(int $id): ?object { return $this->rows[$id] ?? null; }
    public function all(): array { return $this->rows; }
}

class DiscountHandler {
    private ?DiscountHandler $next = null;
    public function setNext(DiscountHandler $next): void { $this->next = $next; }
    public function handle(float $sum): float {
        if ($this->next !== null) { return $this->next->handle($sum); }
        return $sum;
    }
}

class Logger {
    private static ?Logger $instance = null;
    public static function getInstance(): Logger {
        if (self::$instance === null) { self::$instance = new Logger(); }
        return self::$instance;
    }
}

class ReportPrototype {
    private string $title = 'report';
    public function __clone() { $this->title = 'copy of ' . $this->title; }
    public function getTitle(): string { return $this->title; }
}

interface ReportDecorator { public function render(): string; }
class PlainReport implements ReportDecorator {
    public function render(): string { return 'plain'; }
}
class WrappedReport implements ReportDecorator {
    private ReportDecorator $inner;
    public function __construct(ReportDecorator $inner) { $this->inner = $inner; }
    public function render(): string { return '[' . $this->inner->render() . ']'; }
}

class EventBus {
    private array $listeners = [];
    public function subscribe(string $event, callable $listener): void { $this->listeners[$event][] = $listener; }
    public function notify(string $event, $payload): void {
        foreach ($this->listeners[$event] ?? [] as $listener) { $listener($payload); }
    }
}
'''

PY_FIXTURE = '''class QueryBuilder:
    def __init__(self):
        self._parts = []

    def select(self, *columns):
        self._parts.append('SELECT ' + ', '.join(columns))
        return self

    def where(self, condition):
        self._parts.append('WHERE ' + condition)
        return self

    def order_by(self, column):
        self._parts.append('ORDER BY ' + column)
        return self

    def build(self):
        return ' '.join(self._parts)
'''


def test_catalog_integrity():
    """Catalog: 58 unique ids, valid categories, descriptions filled, dialect_of leads to own ids."""
    ids = {entry['id'] for entry in CODE_PATTERN_CATALOG}
    assert len(ids) == len(CODE_PATTERN_CATALOG) == 58
    for entry in CODE_PATTERN_CATALOG:
        assert entry['category'] in VALID_CATEGORIES, entry['id']
        assert entry['name_ru'] and entry['name_en'], entry['id']
        assert entry['desc'].strip(), entry['id']
        assert entry['desc'].endswith('.'), entry['id']
        if entry.get('dialect_of'):
            assert entry['dialect_of'] in ids, entry['id']


def test_catalog_desc_is_english_prose():
    """Catalog descriptions — English phrases about purpose and structure, no Cyrillic in the prose."""
    for entry in CODE_PATTERN_CATALOG:
        desc = entry['desc']
        assert not any(char.isalpha() and ord(char) > 0x400 for char in desc), entry['id']
        assert ':' in desc, f'{entry["id"]}: the description does not name the pattern essence'
        words = [word for word in desc.replace(',', ' ').replace('.', ' ').split()]
        assert len(words) >= 8, f'{entry["id"]}: the description is shorter than one thought'


def test_catalog_gof_and_standalone():
    """Catalog: 23 GoF, 22 dialects and 13 standalone patterns in place."""
    ids = {entry['id'] for entry in CODE_PATTERN_CATALOG}
    assert GOF_IDS <= ids
    assert STANDALONE_IDS <= ids
    dialects = [entry for entry in CODE_PATTERN_CATALOG if entry.get('dialect_of')]
    assert len(dialects) == 22
    counts = {}
    for entry in CODE_PATTERN_CATALOG:
        counts[entry['category']] = counts.get(entry['category'], 0) + 1
    assert counts == {'creational': 5, 'structural': 8, 'behavioral': 11, 'architectural': 34}


def test_detect_required_patterns():
    """The ten snippet patterns are instances: the name may be GoF or its framework dialect."""
    found = _detect({'probe.php': PHP_FIXTURE, 'query_builder.py': PY_FIXTURE})
    instances = {item['id'] for item in found['instances']}
    required = {
        'factory_method': {'factory_method', 'factory_via_di_container'},
        'abstract_factory': {'abstract_factory'},
        'builder': {'builder', 'builder_via_fluent_setters'},
        'singleton': {'singleton', 'singleton_via_static_instance'},
        'strategy': {'strategy', 'strategy_via_tagged_services'},
        'observer': {'observer', 'observer_via_listeners'},
        'decorator': {'decorator', 'decorator_via_decoration'},
        'repository': {'repository'},
        'chain_of_responsibility': {'chain_of_responsibility', 'cor_via_middleware_stack'},
        'prototype': {'prototype', 'prototype_via_clone'},
    }
    for pattern, allowed in required.items():
        assert instances & allowed, f'pattern {pattern} not found, instances: {sorted(instances)}'


def test_detect_instance_shape():
    """Instance shape: id, names, category, confidence, file and line, evidence with levels."""
    found = _detect({'probe.php': PHP_FIXTURE})
    assert found['instances'], 'instances expected'
    for item in found['instances']:
        assert item['id'] and item['name_ru'] and item['name_en']
        assert item['category'] in VALID_CATEGORIES
        assert item['confidence'] in {'high', 'medium'}
        assert item['file'] and item['line'] >= 1
        assert item['classes'], f'instance {item["id"]} has no classes'
        assert item['evidence'], f'instance {item["id"]} has no evidence'
        for cue in item['evidence']:
            assert cue['level'] in {'strong', 'medium', 'weak'}
            assert cue['text'] and cue['file'] and cue['line'] >= 1


def test_detect_negatives_naming_only_and_plain_fluent():
    """Negatives: a named "factory" without creator methods and a plain fluent — only a hint."""
    found = _detect({'neg.php': '''<?php
class InvoiceFactory {
    public function total(): float { return 0.0; }
}
class AppConfig {
    public function debug(): self { return $this; }
    public function verbose(): self { return $this; }
}
'''})
    instances = {item['id'] for item in found['instances']}
    assert 'factory_method' not in instances, 'a named factory must not become an instance'
    assert 'builder' not in instances, 'a plain fluent must not become a builder'
    hints = {hint['id']: hint['level'] for hint in found['hints']}
    assert hints.get('factory_method') == 'warn'
    assert hints.get('builder') == 'warn'


def _detect(files: dict) -> dict:
    """Parse snippets in a temporary directory and return detector instances and hints."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            Path(tmp, name).write_text(text, encoding='utf-8')
        facts = code_tree_facts([tmp])
        texts = {path: Path(path).read_text(encoding='utf-8') for path in facts['paths']}
    return code_pattern_detect(facts, texts)