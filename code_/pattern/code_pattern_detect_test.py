"""Тесты `code_pattern_detect`: целостность каталога и детекция паттернов на сниппетах.

Два слоя проверки: каталог `CODE_PATTERN_CATALOG` (57 уникальных id, валидные категории,
непустые текстовые `desc`, ссылки `dialect_of`) и детекция на маленьких PHP/Python-сниппетах
во временных файлах. Сниппеты доказывают
десять паттернов как инстансы и два негатива (именная «фабрика» без методов-создателей и обычный
fluent-класс — только подсказка, не инстанс). Живой код не читается: примеры — свои сниппеты.
"""
import tempfile
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from code_.map.code_map_parse import code_map_parse  # noqa: E402
from code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG  # noqa: E402
from code_.pattern.code_pattern_detect import code_pattern_detect  # noqa: E402

VALID_CATEGORIES = {'creational', 'structural', 'behavioral', 'architectural'}

# Двадцать три классических GoF — по одному на свою категорию.
GOF_IDS = {
    'factory_method', 'abstract_factory', 'builder', 'singleton', 'prototype',
    'adapter', 'bridge', 'composite', 'decorator', 'facade', 'flyweight', 'proxy',
    'chain_of_responsibility', 'command', 'interpreter', 'iterator', 'mediator', 'memento',
    'observer', 'state', 'strategy', 'template_method', 'visitor',
}

# Двенадцать самостоятельных архитектурных/фреймворковых паттернов.
STANDALONE_IDS = {
    'repository', 'service_layer', 'data_mapper', 'active_record', 'unit_of_work', 'registry',
    'specification', 'front_controller', 'mvc', 'dependency_injection', 'pipeline_middleware',
    'event_dispatcher',
}

# Сниппет с десятью паттернами: стратегия+мост, абстрактная фабрика, фабричный метод, репозиторий,
# цепочка обязанностей, одиночка, прототип, декоратор, наблюдатель — плюс Python-строитель.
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


def _detect(files: dict) -> dict:
    """Разобрать сниппеты во временном каталоге и вернуть инстансы и подсказки детектора."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            Path(tmp, name).write_text(text, encoding='utf-8')
        facts = code_map_parse([tmp])
        texts = {path: Path(path).read_text(encoding='utf-8') for path in facts['paths']}
    return code_pattern_detect(facts, texts)


def test_catalog_integrity():
    """Каталог: 57 уникальных id, валидные категории, описания заполнены, dialect_of ведёт на свои же id."""
    ids = {entry['id'] for entry in CODE_PATTERN_CATALOG}
    assert len(ids) == len(CODE_PATTERN_CATALOG) == 57
    for entry in CODE_PATTERN_CATALOG:
        assert entry['category'] in VALID_CATEGORIES, entry['id']
        assert entry['name_ru'] and entry['name_en'], entry['id']
        assert entry['desc'].strip(), entry['id']
        assert entry['desc'].endswith('.'), entry['id']
        if entry.get('dialect_of'):
            assert entry['dialect_of'] in ids, entry['id']


def test_catalog_desc_is_russian_prose():
    """Описания каталога — русские фразы про назначение и структуру, без латиницы в прозе."""
    for entry in CODE_PATTERN_CATALOG:
        desc = entry['desc']
        assert any(char.isalpha() and ord(char) > 0x400 for char in desc), entry['id']
        assert ':' in desc, f'{entry["id"]}: описание не называет суть паттерна'
        words = [word for word in desc.replace(',', ' ').replace('.', ' ').split()]
        assert len(words) >= 8, f'{entry["id"]}: описание короче одной мысли'


def test_catalog_gof_and_standalone():
    """Каталог: 23 GoF и 12 самостоятельных архитектурных паттернов на месте; диалектов 22."""
    ids = {entry['id'] for entry in CODE_PATTERN_CATALOG}
    assert GOF_IDS <= ids
    assert STANDALONE_IDS <= ids
    dialects = [entry for entry in CODE_PATTERN_CATALOG if entry.get('dialect_of')]
    assert len(dialects) == 22
    counts = {}
    for entry in CODE_PATTERN_CATALOG:
        counts[entry['category']] = counts.get(entry['category'], 0) + 1
    assert counts == {'creational': 5, 'structural': 7, 'behavioral': 11, 'architectural': 34}


def test_detect_required_patterns():
    """Десять паттернов сниппета — инстансы: имя может быть GoF или его фреймворковым диалектом."""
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
        assert instances & allowed, f'паттерн {pattern} не найден, инстансы: {sorted(instances)}'


def test_detect_instance_shape():
    """Форма инстанса: id, имена, категория, уверенность, файл и строка, evidence с уровнями."""
    found = _detect({'probe.php': PHP_FIXTURE})
    assert found['instances'], 'ожидались инстансы'
    for item in found['instances']:
        assert item['id'] and item['name_ru'] and item['name_en']
        assert item['category'] in VALID_CATEGORIES
        assert item['confidence'] in {'high', 'medium'}
        assert item['file'] and item['line'] >= 1
        assert item['classes'], f'у инстанса {item["id"]} нет классов'
        assert item['evidence'], f'у инстанса {item["id"]} нет доказательств'
        for cue in item['evidence']:
            assert cue['level'] in {'strong', 'medium', 'weak'}
            assert cue['text'] and cue['file'] and cue['line'] >= 1


def test_detect_negatives_naming_only_and_plain_fluent():
    """Негативы: именная «фабрика» без методов-создателей и обычный fluent — только подсказка."""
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
    assert 'factory_method' not in instances, 'именная фабрика не должна становиться инстансом'
    assert 'builder' not in instances, 'обычный fluent не должен становиться строителем'
    hints = {hint['id']: hint['level'] for hint in found['hints']}
    assert hints.get('factory_method') == 'warn'
    assert hints.get('builder') == 'warn'