"""
Каталог архитектурных паттернов — данные для детектора `code_pattern_detect`: 57 записей,
23 из них GoF и 34 — их диалекты и каркасные роли (Symfony-теги, DI-контейнер, слои).

Запись каталога — паспорт паттерна, не правило поиска: `signatures` описывают, как паттерн
выглядит в Python и в PHP (подсказки с уверенностью `strong`/`medium`/`weak`), а `confidence_notes`
говорит, где детектор обычно ошибается. Ищут по полям: `id` стабилен и попадает в отчёты,
`name_ru` — подпись на странице, `category` — группа, `dialect_of` — GoF-родитель диалекта.

⚠ Каталог сам по себе ничего не ищет: решения — в `code_pattern_detect`, и там подсказки
каталога превращаются в проверяемые признаки. Менять `id` нельзя — по ним живут отчёты и тесты.
"""

# Паспорт паттерна: id, имена, группа, родитель-диалект, подсказки языков, заметки об уверенности.
CODE_PATTERN_CATALOG = [

    # Создающие (5): как рождается объект — прямо, через фабричный метод, иерархией фабрик, пошаговой сборкой, клонированием или одним общим экземпляром.
    {
        'id': 'factory_method', 'name_en': 'Factory Method', 'name_ru': 'Фабричный метод',
        'category': 'creational', 'dialect_of': None,
        'signatures': [
            {'py': 'def create_/make_/build_<X>(kind=None) returning an instance chosen from subclasses of a common base; ABC with @abstractmethod create()', 'php': 'abstract class with abstract create()/factoryMethod(); class *Factory with create(): ProductInterface', 'confidence': 'medium'},
            {'py': 'factory dispatch dict {kind: Subclass} + a single create function', 'php': 'class named *Factory whose method returns a concrete class implementing a product interface', 'confidence': 'medium'},
            {'py': 'classmethod on the base constructing and returning self-subclass instances', 'php': "static factory method on the product interface's hierarchy", 'confidence': 'weak'},
        ],
        'confidence_notes': 'Naming *Factory and create_/make_ prefixes are strong; a bare function returning an object is weak (ubiquitous).',
    },
    {
        'id': 'abstract_factory', 'name_en': 'Abstract Factory', 'name_ru': 'Абстрактная фабрика',
        'category': 'creational', 'dialect_of': None,
        'signatures': [
            {'py': 'class with >=2 create_* methods whose results share one interface family (e.g. create_button/create_checkbox -> WidgetInterface)', 'php': 'one factory class constructing >=2 related product interfaces; product interfaces grouped by family', 'confidence': 'medium'},
            {'py': 'ABC named Abstract*Factory with >=2 concrete subclasses', 'php': 'interface *FactoryInterface with >=2 implementations, each returning a product family', 'confidence': 'strong'},
            {'py': 'family-selection parameter (style/theme) switching whole product sets in one factory', 'php': 'factory method parameter selecting a family of related objects', 'confidence': 'medium'},
        ],
        'confidence_notes': "The 'families' relation is the hard part: require >=2 product interfaces produced by one factory. Naming alone is weak.",
    },
    {
        'id': 'builder', 'name_en': 'Builder', 'name_ru': 'Строитель',
        'category': 'creational', 'dialect_of': None,
        'signatures': [
            {'py': 'class *Builder with >=3 fluent methods `def with_x(self) -> Self: ...; return self` and a terminal build()', 'php': 'class *Builder with >=2 setters ending `return $this;` plus a build()/getResult() returning the product', 'confidence': 'strong'},
            {'py': 'staged construction: separate step methods each returning self, final product only at build()', 'php': 'fluent interface: chained setter calls, product materialized at the end', 'confidence': 'medium'},
            {'py': 'telescoping-constructor alternative: dataclass with many optional kwargs (weaker Builder flavor)', 'php': 'static build(...) with many named parameters', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Fluent `return $this` alone is medium (common in any fluent API); *Builder naming + build() terminal is strong.',
    },
    {
        'id': 'prototype', 'name_en': 'Prototype', 'name_ru': 'Прототип',
        'category': 'creational', 'dialect_of': None,
        'signatures': [
            {'py': 'def __copy__/__deepcopy__ defined on a class; clone() method returning a duplicated instance', 'php': 'public function __clone() magic method; `clone $obj` expression', 'confidence': 'strong'},
            {'py': 'registry of prototype instances cloned by key (copy.copy(reg[key]))', 'php': 'static array of prototypes + clone-on-request factory method', 'confidence': 'medium'},
            {'py': 'deep-copy used to duplicate a configured template object', 'php': 'clone then mutate properties of a template instance', 'confidence': 'weak'},
        ],
        'confidence_notes': '__clone()/__copy__ are strong; generic copy usage is weak (too common).',
    },
    {
        'id': 'singleton', 'name_en': 'Singleton', 'name_ru': 'Одиночка',
        'category': 'creational', 'dialect_of': None,
        'signatures': [
            {'py': 'classmethod get_instance()/instance() caching into a class attr _instance; __new__ override guarding one instance; metaclass enforcing single instantiation', 'php': 'private static ?self $instance = null + public static function getInstance(): self; often private __construct', 'confidence': 'strong'},
            {'py': 'module-level instance used as the shared object (idiomatic Python singleton)', 'php': 'static property accessed directly without a getter (weaker flavor)', 'confidence': 'medium'},
            {'py': '@lru_cache-wrapped accessor function returning one shared object', 'php': 'static factory caching one instance in a static property', 'confidence': 'medium'},
        ],
        'confidence_notes': 'getInstance/static $instance are strong; module-level instance is medium (idiomatic but not explicit); bare global is weak.',
    },

    # Структурные (7): как из частей собирается больше — обёртка одного интерфейса другим, мост между двумя иерархиями, дерево, кеш общих объектов, ленивый доступ.
    {
        'id': 'adapter', 'name_en': 'Adapter', 'name_ru': 'Адаптер',
        'category': 'structural', 'dialect_of': None,
        'signatures': [
            {'py': 'class *Adapter implementing a target Protocol/ABC while holding an adapted object (self._adaptee) and forwarding/converting calls', 'php': 'class *Adapter implements TargetInterface, constructor takes an external/SDK type and translates calls to it', 'confidence': 'strong'},
            {'py': "wrapper class whose public API differs from the wrapped object's API (signature/shape conversion)", 'php': 'infrastructure adapter implementing a domain port and wrapping a third-party client', 'confidence': 'medium'},
            {'py': 'delegation via __getattr__ to an inner object with name mapping (ambiguous with Proxy)', 'php': '__call/__get forwarding with argument adaptation', 'confidence': 'weak'},
        ],
        'confidence_notes': "*Adapter naming strong; 'implements interface X + holds type Y' is the real structural cue (medium). __getattr__ forwarding alone is ambiguous with Proxy.",
    },
    {
        'id': 'bridge', 'name_en': 'Bridge', 'name_ru': 'Мост',
        'category': 'structural', 'dialect_of': None,
        'signatures': [
            {'py': 'abstraction class holding an attribute typed to an implementation interface, set via constructor; two orthogonal hierarchies (Abstraction subclasses x Implementer subclasses)', 'php': "abstract class with a protected property typed to an interface + >=2 classes implementing that interface, independent of the abstraction's subclass tree", 'confidence': 'medium'},
            {'py': 'naming *Abstraction/*Implementation or documented intent', 'php': 'naming Abstraction/Implementation or Implementor', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Weakest GoF to detect: pure structure. Require composition-of-interface + two independent hierarchies; naming alone is weak.',
    },
    {
        'id': 'composite', 'name_en': 'Composite', 'name_ru': 'Композит',
        'category': 'structural', 'dialect_of': None,
        'signatures': [
            {'py': 'abstract Component base with a `children` list and add()/append() accepting the same base type; classes named *Node/*Leaf/*Composite', 'php': 'one interface implemented by both container and leaf; container has add(ComponentInterface $c); recursive render/evaluate over children', 'confidence': 'strong'},
            {'py': 'method recursing over self.children calling the same method on each child', 'php': 'tree-walking method calling $child->sameMethod() polymorphically', 'confidence': 'medium'},
            {'py': 'menu/org-chart/AST-style nested node dataclasses with uniform children field', 'php': 'Category/Item or Node/Leaf pair sharing an interface', 'confidence': 'medium'},
        ],
        'confidence_notes': 'children + add(same-interface) is strong; plain recursive traversal is medium (any tree matches).',
    },
    {
        'id': 'decorator', 'name_en': 'Decorator', 'name_ru': 'Декоратор',
        'category': 'structural', 'dialect_of': None,
        'signatures': [
            {'py': 'class whose __init__ takes the decorated type and implements the same Protocol/ABC; wraps self._wrapped and forwards + adds behavior', 'php': 'class implements the same interface as its wrapped property; constructor typed to that interface; class named *Decorator', 'confidence': 'strong'},
            {'py': 'functools.wraps-style stacking wrappers (caching/retry/logging) around a component', 'php': 'Symfony services.yaml `decorator:` key wrapping a service of the same type', 'confidence': 'medium'},
            {'py': 'wrapper adding cross-cutting behavior (timing, validation) around an interface-typed field', 'php': 'decorating service injecting the decorated interface and calling it inside its own methods', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Constructor-of-same-interface + same-interface implementation is strong; Symfony `decorator:` key is a very strong framework cue; pass-through alone is ambiguous with Proxy/Adapter.',
    },
    {
        'id': 'facade', 'name_en': 'Facade', 'name_ru': 'Фасад',
        'category': 'structural', 'dialect_of': None,
        'signatures': [
            {'py': 'class/module *Facade (or api.py) whose methods each delegate to >=2 distinct collaborators with minimal logic; hides subsystem complexity behind a simple API', 'php': 'class injecting >=3 services whose methods mostly forward to them; Facade-suffixed class', 'confidence': 'medium'},
            {'py': 'single import surface aggregating several submodules (one-call convenience layer)', 'php': 'single service used by controllers instead of the underlying subsystems', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Hardest to separate from Service Layer: require delegation-dominance (short methods, many outbound calls, little own logic). Naming alone is weak-medium.',
    },
    {
        'id': 'flyweight', 'name_en': 'Flyweight', 'name_ru': 'Лёгкий объект (Flyweight)',
        'category': 'structural', 'dialect_of': None,
        'signatures': [
            {'py': 'keyed instance cache in a factory: `if key not in cache: cache[key] = X(key); return cache[key]`; @lru_cache on a constructor; interning of repeated values', 'php': 'static array cache inside a factory method returning existing instances for repeated keys', 'confidence': 'medium'},
            {'py': 'immutable shared value objects reused across many contexts (explicit design note/docstring)', 'php': 'shared value-object registry reused by many consumers', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Keyed cache + reuse is medium; bare @lru_cache is weak (memoization everywhere); strong only with explicit shared-immutable-type intent.',
    },
    {
        'id': 'proxy', 'name_en': 'Proxy', 'name_ru': 'Прокси (Заместитель)',
        'category': 'structural', 'dialect_of': None,
        'signatures': [
            {'py': 'wrapper implementing the same Protocol that lazily instantiates the real subject: `if self._real is None: self._real = Real(...)`', 'php': 'class implementing the same interface holding a lazily created property; *Proxy naming; Doctrine proxy classes', 'confidence': 'strong'},
            {'py': '__getattr__ forwarding with added control (permission check, lazy load, remote call)', 'php': '__get/__call magic forwarding to an inner subject with access control', 'confidence': 'medium'},
            {'py': 'remote/lazy facade over an expensive object (virtual proxy)', 'php': 'lazy property via __get instantiating on first access', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Lazy-init of same-typed subject is strong; __getattr__/__call forwarding is medium and ambiguous with Decorator (Proxy = control/laziness, Decorator = added behavior) — disambiguate by whether behavior is added or just deferred.',
    },

    # Поведенческие (11): как объекты делят работу — цепочка обработчиков, команда, грамматика, перебор, координатор, снимок состояния, подписка, переходы состояний, взаимозаменяемые алгоритмы…
    {
        'id': 'chain_of_responsibility', 'name_en': 'Chain of Responsibility', 'name_ru': 'Цепочка обязанностей',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'abstract Handler with a next/set_next pointer, or a handlers list looped with early return: `for h in self.handlers: r = h.handle(ctx); if r: return r`', 'php': 'PSR-15 MiddlewareInterface::process(RequestInterface, RequestHandlerInterface); handler with private ?HandlerInterface $next', 'confidence': 'strong'},
            {'py': 'middleware tuples in framework app config processed in order', 'php': 'Symfony kernel.register()/listener priority chains', 'confidence': 'medium'},
            {'py': 'ordered list of validator/transformer callables each passing context onward', 'php': '$stack->push() chains', 'confidence': 'medium'},
        ],
        'confidence_notes': 'PSR-15 and explicit next-pointers are strong; generic ordered-handler loops are medium (also match Pipeline — they overlap by design).',
    },
    {
        'id': 'command', 'name_en': 'Command', 'name_ru': 'Команда',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'class *Command (or with execute()) encapsulating one action; dispatcher calls command.execute(); handler handle(self, command)', 'php': 'class implementing CommandInterface with __invoke()/execute(); Symfony Console command with #[AsCommand]; Messenger message + handler', 'confidence': 'strong'},
            {'py': 'command object passed across layers instead of a direct method call (request object style)', 'php': 'message class + #[AsMessageHandler] handler pair', 'confidence': 'medium'},
            {'py': 'undo-friendly: command stores enough state to be re-executed/reverted', 'php': 'command carrying its own parameters, no ambient state', 'confidence': 'weak'},
        ],
        'confidence_notes': '*Command + execute()/__invoke is strong; Symfony message+handler pair is strong; a bare execute() method is weak (common verb).',
    },
    {
        'id': 'interpreter', 'name_en': 'Interpreter', 'name_ru': 'Интерпретатор',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'expression-node class hierarchy with evaluate(ctx)/interpret(); recursive evaluation over nested dataclasses/tuples; small DSL parser producing objects', 'php': 'Node interface with interpret(Context); chain of expression classes; tokenizer+parser producing an object tree', 'confidence': 'medium'},
            {'py': 'grammar-like recursive descent over a fixed node set with per-node-type handling', 'php': 'per-type interpret() switch/poly Dispatch', 'confidence': 'medium'},
        ],
        'confidence_notes': 'evaluate/interpret on a node hierarchy is medium; strong only with a documented grammar/DSL. Any AST-like code matches — filter by recursion + per-node dispatch.',
    },
    {
        'id': 'iterator', 'name_en': 'Iterator', 'name_ru': 'Итератор',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'class implementing __iter__/__next__ (explicit cursor); generator function (yield) as the iteration idiom', 'php': 'implements Iterator / IteratorAggregate; `yield` inside a method; custom collection with current()/next()', 'confidence': 'medium'},
            {'py': 'custom collection class separating traversal from storage', 'php': 'class named *Iterator or a dedicated traversal object', 'confidence': 'strong'},
        ],
        'confidence_notes': "Explicit Iterator interface / *Iterator naming is strong; bare `yield` is weak-medium (ubiquitous idiom — report as 'iterator-style', not a design decision).",
    },
    {
        'id': 'mediator', 'name_en': 'Mediator', 'name_ru': 'Посредник',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': "central class holding references to >=2 colleague objects and routing their interactions; colleagues don't reference each other (coupling-graph heuristic)", 'php': 'Mediator/Bus class injected with many services that coordinate them; Symfony MessageBus/EventDispatcher as hub', 'confidence': 'medium'},
            {'py': 'naming *Mediator/*Bus/*Coordinator', 'php': 'naming Mediator/Bus/Hub', 'confidence': 'strong'},
            {'py': 'pub/sub bus object where components publish and the bus routes to subscribers', 'php': 'message bus routing commands to handlers', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Structural cue (one-to-many coupling, peers decoupled) is medium; naming is strong. Hard to distinguish from Facade/Observer — Mediator = bidirectional coordination.',
    },
    {
        'id': 'memento', 'name_en': 'Memento', 'name_ru': 'Снимок (Memento)',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'save_state()/restore_state() pair; __getstate__/__setstate__; history list of snapshot dataclasses (undo/redo)', 'php': 'Snapshot class with immutable fields + restore(); __set_state; undo stacks', 'confidence': 'strong'},
            {'py': 'dataclass named *Snapshot/*Memento capturing object state; originator rebuilds from it', 'php': 'value-object snapshot passed back to the originator', 'confidence': 'medium'},
            {'py': 'deep-copied state stored before mutation for rollback', 'php': 'clone stored as a checkpoint', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Named save/restore or Snapshot+restore is strong; __getstate__/__setstate__ is medium (pickle uses it too); bare deep-copy is weak.',
    },
    {
        'id': 'observer', 'name_en': 'Observer', 'name_ru': 'Наблюдатель',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'add_listener/subscribe + notify/emit/_fire iterating a callbacks list; signals library (blinker, django.dispatch)', 'php': 'Symfony #[AsEventListener] / EventSubscriberInterface::getSubscribedEvents(); PSR-14 ListenerInterface __invoke(Event); Dispatcher attach/notify', 'confidence': 'strong'},
            {'py': 'event-emitter class with a subscribers dict keyed by event name', 'php': 'kernel.event_dispatcher with event->method maps', 'confidence': 'medium'},
            {'py': 'state-change hook invoking registered callbacks (publish/subscribe flavor)', 'php': 'domain events dispatched after aggregate change', 'confidence': 'medium'},
        ],
        'confidence_notes': 'attach/notify pairs and Symfony listener attributes are strong; a bare callbacks list is medium (also matches Strategy registries).',
    },
    {
        'id': 'state', 'name_en': 'State', 'name_ru': 'Состояние',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'State base class with >=2 subclasses + a context holding self._state and delegating methods; transitions dict {State.A: {action: State.B}}', 'php': 'StateInterface implemented by >=2 state classes; context with setState(); PHP 8.1 enum with transition methods; Symfony Workflow component', 'confidence': 'strong'},
            {'py': 'Enum state field with can_transition_to()/allowed_next map', 'php': 'enum + const TRANSITIONS map or Workflow YAML/dsl config', 'confidence': 'strong'},
            {'py': 'status field driving a big if/elif dispatch (weaker State flavor)', 'php': '$status switch in one class', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Context-field-of-state-interface + >=2 impls is strong; enum+explicit transitions is strong in modern code; bare status+if/elif is weak (procedural state).',
    },
    {
        'id': 'strategy', 'name_en': 'Strategy', 'name_ru': 'Стратегия',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'context class storing an interface/Protocol-typed strategy param (self._strategy) with >=2 interchangeable implementations selected at runtime', 'php': 'constructor param typed to an interface with >=2 implementations; class named *Strategy; #[AutoconfigureTag]/#[TaggedIterator] collection injection', 'confidence': 'strong'},
            {'py': 'registry dict {name: algorithm_class} + resolver picking one by key', 'php': 'tagged services indexed by a `key`/`type` tag attribute', 'confidence': 'medium'},
            {'py': 'strategy passed as a callable/parameter with a default (weaker flavor)', 'php': 'strategy service injected with an alias per case', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Interface + >=2 impls + context holding the interface is strong; tagged services are a very strong Symfony cue; a strategy param with a default is medium.',
    },
    {
        'id': 'template_method', 'name_en': 'Template Method', 'name_ru': 'Шаблонный метод',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'ABC with a concrete skeleton method calling >=2 abstract hook methods (def run(self): self.validate(); return self._process()); subclasses override hooks', 'php': 'abstract class with a concrete (often final) template method calling abstract methods; subclasses with parent:: calls', 'confidence': 'strong'},
            {'py': 'base class defining the algorithm order, hooks named *_step/validate/process overridden below', 'php': 'abstract Symfony controller/command base with overridable steps', 'confidence': 'medium'},
            {'py': 'super() calls inside an overriding method preserving the base skeleton', 'php': 'parent::method() calls inside overrides', 'confidence': 'weak'},
        ],
        'confidence_notes': 'One concrete orchestrator + >=2 abstract hooks is strong; a single overridable method is weak (any inheritance matches).',
    },
    {
        'id': 'visitor', 'name_en': 'Visitor', 'name_ru': 'Посетитель',
        'category': 'behavioral', 'dialect_of': None,
        'signatures': [
            {'py': 'element classes with accept(visitor) calling visitor.visit_<typename>(self); a Visitor class with visit_x per element type (double dispatch)', 'php': 'accept(VisitorInterface $v) on elements; Visitor with visitFoo(Foo $foo) per class', 'confidence': 'strong'},
            {'py': 'isinstance-dispatch chain over a fixed type set (Visitor-like alternative without double dispatch)', 'php': 'per-type handling switch/match over element classes', 'confidence': 'medium'},
            {'py': 'new operations added as separate visit_* methods without touching element classes', 'php': 'operations grouped in a visitor service', 'confidence': 'medium'},
        ],
        'confidence_notes': 'accept + visit_* naming is strong; isinstance chains are medium (Visitor-like but not classic double dispatch).',
    },

    # Архитектурные и фреймворковые (34): диалекты GoF и каркасные роли — Symfony-теги и конфиг, слой репозиториев и сервисов, DI-контейнер, конвейер middleware.
    {
        'id': 'repository', 'name_en': 'Repository', 'name_ru': 'Репозиторий',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'class *Repository with find/get/all/save/delete methods returning domain objects, hiding the data store (SQLAlchemy repo wrapping a session)', 'php': 'Symfony: class extending ServiceEntityRepository or named *Repository injected into services; *RepositoryInterface + implementation', 'confidence': 'strong'},
            {'py': 'no raw SQL/ORM queries outside repository classes (layering check)', 'php': 'repositories autowired into services; entities free of query logic', 'confidence': 'medium'},
            {'py': 'collection-like API: __iter__/filter semantics over stored objects', 'php': 'findBy*/findOneBy* magic methods (Doctrine)', 'confidence': 'medium'},
        ],
        'confidence_notes': "Naming + CRUD verb set is strong; 'queries only inside repos' is a strong layering signal; a data-access class with a different name is medium.",
    },
    {
        'id': 'service_layer', 'name_en': 'Service Layer', 'name_ru': 'Сервисный слой',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'class *Service whose __init__ injects >=2 collaborators (repos/clients) and whose methods orchestrate business logic without SQL/HTTP', 'php': 'autowired *Service in services.yaml with constructor-hinted dependencies; app-layer service namespace', 'confidence': 'strong'},
            {'py': 'thin orchestration: calls repositories/clients, no persistence details, returns DTOs/domain objects', 'php': 'service method = validate -> call repos -> map -> return DTO', 'confidence': 'medium'},
            {'py': 'one service per use case/feature area (naming by domain)', 'php': 'services grouped by domain in src/Service or src/App', 'confidence': 'medium'},
        ],
        'confidence_notes': '*Service naming is strong but FP-prone (god-services); require injected-collaborator count >=2 and absence of data-access code to score high.',
    },
    {
        'id': 'data_mapper', 'name_en': 'Data Mapper', 'name_ru': 'Маппер данных (Data Mapper)',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': '*Mapper class with static from_row/to_entity/map() converting between two representations (row<->object, DTO<->domain)', 'php': 'Mapper with mapRow(object $row): Entity; Doctrine-style hydration of entities from rows', 'confidence': 'strong'},
            {'py': 'conversion methods paired (from_X + to_X) between a storage shape and a domain shape', 'php': 'static fromArray/toArray or createFromRow pairs', 'confidence': 'medium'},
            {'py': 'domain objects carry no persistence knowledge (mapper does it)', 'php': 'entities are plain data; mappers in Infrastructure layer', 'confidence': 'medium'},
        ],
        'confidence_notes': '*Mapper naming + conversion pairs is strong; bare from_/to_ constructors are medium (also value objects/Factories).',
    },
    {
        'id': 'active_record', 'name_en': 'Active Record', 'name_ru': 'Активная запись',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'model class inheriting an ORM base (django.db.models.Model, SQLAlchemy declarative) that persists itself; model holds queries/save()', 'php': 'Laravel Eloquent-style $model->save(); Doctrine entity with persistence logic on the entity (Active Record flavor)', 'confidence': 'strong'},
            {'py': 'save()/delete()/fresh() methods on the model itself', 'php': 'model with instance persistence methods, no separate repository', 'confidence': 'medium'},
            {'py': 'query scoping methods on the model (active_records style filters)', 'php': 'static scope/query-builder methods on the model', 'confidence': 'weak'},
        ],
        'confidence_notes': 'ORM-base inheritance is strong in framework contexts; model-with-save() is medium; conflicts with Repository — detect which persistence style dominates.',
    },
    {
        'id': 'unit_of_work', 'name_en': 'Unit of Work', 'name_ru': 'Единица работы (Unit of Work)',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'class with register_new/register_dirty/commit/flush tracking a batch of changes and committing atomically; `with uow:` context manager committing on exit', 'php': 'manager wrapping Doctrine flush() + transaction; UnitOfWork-named class; Symfony command/service wrapping an atomic batch', 'confidence': 'strong'},
            {'py': 'SQLAlchemy session-as-UoW: changes accumulated, single commit at boundary', 'php': 'transaction-wrapped flush of multiple aggregates', 'confidence': 'medium'},
            {'py': 'identity/tracking map of loaded aggregates inside the UoW', 'php': 'identity map of managed entities', 'confidence': 'weak'},
        ],
        'confidence_notes': 'commit/flush + change registers is strong; context-managed transactions are medium; a single commit call without tracking is weak.',
    },
    {
        'id': 'registry', 'name_en': 'Registry', 'name_ru': 'Реестр',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'module/class with a dict mapping string keys->classes/callables plus register()/get(); decorator-based auto-registration (@register appending to a dict); metaclass registry', 'php': 'class with an array $registry + register()/get(); service registry compiled from container tags', 'confidence': 'strong'},
            {'py': 'plugin discovery: entries added at import time via decorators', 'php': 'tagged services collected by a compiler pass into a keyed registry', 'confidence': 'medium'},
            {'py': 'bare dict lookup without register/get API (weak flavor)', 'php': 'static array map', 'confidence': 'weak'},
        ],
        'confidence_notes': 'register+get pair over a dict is strong; decorator/metaclass auto-registration is strong; a bare config dict is weak.',
    },
    {
        'id': 'front_controller', 'name_en': 'Front Controller', 'name_ru': 'Передовой контроллер (Front Controller)',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'single app object/ASGI-WSGI callable dispatching all requests (FastAPI app, a router mapping paths->handlers); central dispatch(request)', 'php': 'Symfony Kernel/index.php front controller; router with route->controller map; single entry script', 'confidence': 'medium'},
            {'py': 'custom dispatch(request) with a route table and one handler chain', 'php': 'one public entry point forwarding to a controller resolver', 'confidence': 'strong'},
            {'py': 'framework detection (FastAPI/Django present) implies embedded Front Controller', 'php': 'symfony/framework-bundle in composer.json', 'confidence': 'weak'},
        ],
        'confidence_notes': "Frameworks embed it — detect as 'framework detected' (weak alone); a hand-rolled dispatch(request) with a route table is strong.",
    },
    {
        'id': 'mvc', 'name_en': 'MVC', 'name_ru': 'MVC (модель-представление-контроллер)',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': "Controller/View classes + Models + template rendering (render(request, 'template.html', context)); Flask/Django project structure", 'php': 'Symfony src/Controller/ + templates/ + entities; controller returning a rendered response', 'confidence': 'strong'},
            {'py': 'controller class calling a service and rendering/serializing (separation of request handling from logic)', 'php': 'controller thin, delegating to services, returning Template/JSON response', 'confidence': 'medium'},
            {'py': 'view functions/templates decoupled from data logic', 'php': 'twig templates separated from PHP logic', 'confidence': 'weak'},
        ],
        'confidence_notes': "Controller/ + templates/ directory structure is strong; thin-controller-delegates is medium; a bare 'view function' is weak.",
    },
    {
        'id': 'dependency_injection', 'name_en': 'Dependency Injection', 'name_ru': 'Внедрение зависимостей (DI)',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': '__init__ with >=2 typed parameters without defaults, stored to attributes (constructor injection); type-annotated constructor params', 'php': 'constructor property promotion / hinted args; autowired services in services.yaml; #[Autowired]', 'confidence': 'medium'},
            {'py': 'DI framework usage: dependency-injector Container/Provider, FastAPI Depends, pytest fixtures', 'php': 'container config files, autowire/#[Autoconfigure] attributes', 'confidence': 'strong'},
            {'py': 'dependencies passed as parameters instead of imported/globally constructed (no internal `new`/instantiation)', 'php': 'no `new` inside the class; deps arrive via constructor/setter', 'confidence': 'medium'},
        ],
        'confidence_notes': "Container/autowiring config is strong; multi-param constructor injection is medium-strong (common style anyway — combine with 'no internal instantiation' to raise confidence).",
    },
    {
        'id': 'specification', 'name_en': 'Specification', 'name_ru': 'Спецификация',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'class *Spec/*Specification with is_satisfied_by(obj)/matches(obj) returning bool; composable combinators (And/Or/Not specs, __and__/__or__ operators)', 'php': 'SpecificationInterface with isSatisfiedBy($candidate): bool; composite spec with and()/or()', 'confidence': 'strong'},
            {'py': 'specs used in filtering/query building (spec list combined to select objects)', 'php': 'specs composed into queries/filters', 'confidence': 'medium'},
            {'py': 'bare is_valid()/check() predicates (weak flavor)', 'php': 'boolean predicate methods', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Predicate naming (is_satisfied_by/isSatisfiedBy) + composability is strong; bare is_valid() is weak (ubiquitous).',
    },
    {
        'id': 'pipeline_middleware', 'name_en': 'Pipeline / Middleware', 'name_ru': 'Конвейер / Middleware',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'middleware list in app config, each `async def mw(request, call_next)`; chain of callables passing a context through (next(request)); decorator-style stacking', 'php': 'PSR-15 middleware stack, $stack->push(); Symfony kernel.request listeners as middleware', 'confidence': 'strong'},
            {'py': "ordered transforms each receiving the previous stage's output (functional pipeline flavor)", 'php': 'handler pipelines wrapping the next handler', 'confidence': 'medium'},
            {'py': 'generic next-chain without framework signature (overlaps Chain of Responsibility)', 'php': 'middleware without PSR-15 typing', 'confidence': 'medium'},
        ],
        'confidence_notes': 'call_next signature (FastAPI/Starlette) and PSR-15 are strong; generic next-chains are medium and overlap with CoR — report both or pick by framework.',
    },
    {
        'id': 'event_dispatcher', 'name_en': 'Event Dispatcher', 'name_ru': 'Диспетчер событий',
        'category': 'architectural', 'dialect_of': None,
        'signatures': [
            {'py': 'Dispatcher class with subscribe/publish/dispatch over named events; signals module; pub/sub bus object', 'php': 'Symfony kernel events (#[AsEventListener], getSubscribedEvents() event->method maps); PSR-14 EventDispatcherInterface', 'confidence': 'strong'},
            {'py': 'event name constants + a dispatch call separating emitters from handlers', 'php': 'event classes in Event/ namespace + dispatcher injection', 'confidence': 'medium'},
            {'py': 'bare callback list without a dispatcher object (weak flavor)', 'php': 'array of listeners iterated manually', 'confidence': 'weak'},
        ],
        'confidence_notes': 'subscribe/dispatch pair and Symfony event maps are strong; bare callbacks are medium/weak.',
    },
    {
        'id': 'factory_via_di_container', 'name_en': 'Factory via DI Container', 'name_ru': 'Фабрика через DI-контейнер',
        'category': 'architectural', 'dialect_of': 'factory_method',
        'signatures': [
            {'py': 'provider module with create_x(container/config) functions wired into a container (dependency-injector Provider, FastAPI dependency factory)', 'php': "services.yaml `factory: ['App\\Factory', 'create']` or an #[Autoconfigure]d factory class registered as a service", 'confidence': 'strong'},
            {'py': 'factory functions taking the container as a parameter and returning configured products', 'php': 'factory service resolving arguments and returning instances', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Container config keys (`factory:`, Provider) are strong; factory-function naming is medium.',
    },
    {
        'id': 'strategy_via_tagged_services', 'name_en': 'Strategy via Tagged Services', 'name_ru': 'Стратегия через теги сервисов',
        'category': 'architectural', 'dialect_of': 'strategy',
        'signatures': [
            {'py': 'registry dict {name: strategy_class} + resolver picking one by key (Python flavor of tagged selection)', 'php': "class with #[AutoconfigureTag('app.strategy')] or a tag attribute carrying `type`/`key`; #[TaggedIterator('app.strategy')] collection injected into the context", 'confidence': 'strong'},
            {'py': 'strategy selected by config value looked up in a mapping', 'php': 'tag attributes used to index tagged services (compiler pass or TaggedIterator)', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Tag attributes with keys are a very strong Symfony cue; keyed registry is medium.',
    },
    {
        'id': 'observer_via_listeners', 'name_en': 'Observer via Listeners', 'name_ru': 'Наблюдатель через слушателей',
        'category': 'architectural', 'dialect_of': 'observer',
        'signatures': [
            {'py': 'signals library usage (blinker, django.dispatch, pytest hooksdk) — sender.connect/receiver(signal)', 'php': 'class with #[AsEventListener(event: ..., method: ...)] or EventSubscriberInterface; ListenerInterface __invoke typed to an event class', 'confidence': 'strong'},
            {'py': 'custom listener registration API (on_event/subscribe)', 'php': 'PSR-14 listeners with __invoke(Event $e)', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Framework attributes/signals imports are strong; custom listener APIs are medium.',
    },
    {
        'id': 'command_via_handlers', 'name_en': 'Command via Handlers', 'name_ru': 'Команда через обработчики',
        'category': 'architectural', 'dialect_of': 'command',
        'signatures': [
            {'py': 'handler registry dispatching handle(command)/__invoke per command (command bus flavor)', 'php': 'message/Command class + #[AsMessageHandler] handler, or handler named *Handler with __invoke(CreateOrder $cmd)', 'confidence': 'strong'},
            {'py': 'one handler class per command type, resolved by type', 'php': 'handlers collected by tag and routed by message type', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Message+handler pairing is strong; *Handler naming alone is medium.',
    },
    {
        'id': 'state_via_enum_transitions', 'name_en': 'State via Enums + Transitions', 'name_ru': 'Состояние через enum и переходы',
        'category': 'architectural', 'dialect_of': 'state',
        'signatures': [
            {'py': 'class State(str, Enum) with a TRANSITIONS dict or can_transition_to(); transitions library usage', 'php': 'PHP 8.1 enum implementing a state interface with transitions(): array; Symfony Workflow YAML/dsl config', 'confidence': 'strong'},
            {'py': 'enum members + an explicit allowed-transitions mapping validated on change', 'php': 'enum cases + a const map of allowed next states', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Enum + explicit transition map / Workflow config is strong; a bare enum status field is weak.',
    },
    {
        'id': 'template_method_via_abstract_base', 'name_en': 'Template Method via Abstract Base', 'name_ru': 'Шаблонный метод через абстрактную базу',
        'category': 'architectural', 'dialect_of': 'template_method',
        'signatures': [
            {'py': 'ABC base with a concrete template + abstract steps consumed by >=2 subclasses (base controller/parser/handler)', 'php': 'abstract base class with a final template method; abstract Symfony controller/command base with hooks', 'confidence': 'strong'},
            {'py': 'base class defining order of steps, subclasses fill in named hooks', 'php': 'abstract base with protected abstract step methods', 'confidence': 'medium'},
        ],
        'confidence_notes': '>=2 subclasses overriding distinct hooks is strong; a single abstract base is medium.',
    },
    {
        'id': 'adapter_via_wrappers', 'name_en': 'Adapter via Wrappers', 'name_ru': 'Адаптер через обёртки',
        'category': 'architectural', 'dialect_of': 'adapter',
        'signatures': [
            {'py': 'wrapper class converting one interface to another (client adapter around requests/httpx exposing a domain port)', 'php': 'infrastructure adapter implementing a domain interface and wrapping an external SDK/client', 'confidence': 'medium'},
            {'py': 'port/adapter layering: domain interface in domain/, implementing wrapper in infrastructure/', 'php': 'domain port + infrastructure adapter implementing it (hexagonal flavor)', 'confidence': 'strong'},
        ],
        'confidence_notes': 'Interface + wrapper + external dependency is medium-strong; explicit hexagonal layering is strong.',
    },
    {
        'id': 'decorator_via_decoration', 'name_en': 'Decorator via Decoration', 'name_ru': 'Декоратор через Decoration',
        'category': 'architectural', 'dialect_of': 'decorator',
        'signatures': [
            {'py': 'functools.wraps-style wrapper or class stacking behaviors (caching/retry/logging) around a component', 'php': 'Symfony services.yaml `decorator:` key wrapping a service of the same type', 'confidence': 'medium'},
            {'py': 'cross-cutting concerns applied as composable layers', 'php': 'decorating services chaining the decorated service', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Symfony `decorator:` key is a very strong cue; wraps-style stacking is medium.',
    },
    {
        'id': 'facade_via_thin_delegation', 'name_en': 'Facade via Thin Delegation', 'name_ru': 'Фасад через тонкое делегирование',
        'category': 'architectural', 'dialect_of': 'facade',
        'signatures': [
            {'py': 'thin module/class exposing a simple API over multiple subsystems (api.py aggregating services); methods short and delegating', 'php': 'facade service injecting >=3 collaborators and forwarding; used by controllers instead of subsystems', 'confidence': 'medium'},
            {'py': 'single convenience entry point hiding >=2 submodules', 'php': 'one service replacing direct subsystem calls', 'confidence': 'weak'},
        ],
        'confidence_notes': "Delegation-dominance is medium; easily confused with Service Layer — require 'simple API over several subsystems'.",
    },
    {
        'id': 'proxy_via_lazy_wrapper', 'name_en': 'Proxy via Lazy Wrapper', 'name_ru': 'Прокси через ленивую обёртку',
        'category': 'architectural', 'dialect_of': 'proxy',
        'signatures': [
            {'py': 'lazy-loading wrapper: lazy relation, LazyObject, property instantiating the real subject on first access', 'php': 'Doctrine proxy / lazy property via __get instantiating on first access', 'confidence': 'medium'},
            {'py': 'wrapper deferring expensive construction or adding access control around the same interface', 'php': 'lazy service/property with the same interface', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Lazy-init pattern is medium-strong; __get/__getattr__ forwarding is medium (ambiguous with Decorator).',
    },
    {
        'id': 'composite_via_tree_nodes', 'name_en': 'Composite via Tree Nodes', 'name_ru': 'Композит через узлы дерева',
        'category': 'architectural', 'dialect_of': 'composite',
        'signatures': [
            {'py': 'node class with children of the same interface + a recursive method (menu tree, org chart, AST nodes)', 'php': 'Category/Item or Node/Leaf tree sharing a NodeInterface; recursive rendering', 'confidence': 'medium'},
            {'py': 'uniform children field across node types', 'php': 'container and leaf implement the same interface', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Same-type children + recursion is medium-strong; naming is weak.',
    },
    {
        'id': 'builder_via_fluent_setters', 'name_en': 'Builder via Fluent Setters', 'name_ru': 'Строитель через fluent-сеттеры',
        'category': 'architectural', 'dialect_of': 'builder',
        'signatures': [
            {'py': 'fluent with_*/setter methods returning self, ending in build()/result()', 'php': 'chained setters returning $this (fluent interface), build() producing the product', 'confidence': 'strong'},
            {'py': 'staged construction with validation across fields before build', 'php': 'fluent setter chain with a terminal build/getResult', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Fluent chain + build() is strong; a bare fluent setter is medium (also just a fluent API, not necessarily Builder).',
    },
    {
        'id': 'singleton_via_static_instance', 'name_en': 'Singleton via Static Instance', 'name_ru': 'Одиночка через статический экземпляр',
        'category': 'architectural', 'dialect_of': 'singleton',
        'signatures': [
            {'py': 'module-level instance or get_instance() classmethod caching one object', 'php': 'getInstance() with a static $instance property, private constructor', 'confidence': 'strong'},
            {'py': 'shared config/connection object accessed globally', 'php': 'static accessor returning a cached instance', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Same as GoF singleton; module-level instance is medium (idiomatic Python).',
    },
    {
        'id': 'prototype_via_clone', 'name_en': 'Prototype via Clone', 'name_ru': 'Прототип через clone',
        'category': 'architectural', 'dialect_of': 'prototype',
        'signatures': [
            {'py': 'copy.copy/deepcopy or clone() on a configured model/template object', 'php': '`clone` keyword, __clone() magic method; clone-then-mutate of a template', 'confidence': 'strong'},
            {'py': 'template objects duplicated per request with tweaks', 'php': 'prototype registry cloned per use', 'confidence': 'medium'},
        ],
        'confidence_notes': 'clone/__clone is strong; generic copy is weak.',
    },
    {
        'id': 'iterator_via_generators', 'name_en': 'Iterator via Generators', 'name_ru': 'Итератор через генераторы',
        'category': 'architectural', 'dialect_of': 'iterator',
        'signatures': [
            {'py': 'generator function (yield) as the iteration idiom over a collection', 'php': 'yield / IteratorAggregate in a collection class; custom traversal via generators', 'confidence': 'weak'},
            {'py': 'lazy sequence production separating traversal from storage', 'php': 'IteratorAggregate hiding the internal structure', 'confidence': 'medium'},
        ],
        'confidence_notes': "Weak-medium: generators are idiomatic, not a design decision — report as 'iterator-style' unless a dedicated traversal object exists.",
    },
    {
        'id': 'cor_via_middleware_stack', 'name_en': 'Chain of Responsibility via Middleware Stack', 'name_ru': 'Цепочка обязанностей через стек middleware',
        'category': 'architectural', 'dialect_of': 'chain_of_responsibility',
        'signatures': [
            {'py': 'middleware tuple/list processed in order with short-circuit (Starlette/FastAPI middleware)', 'php': 'PSR-15 stack, $stack->push(); Symfony kernel events with priority ordering', 'confidence': 'strong'},
            {'py': 'ordered handlers each able to terminate the chain', 'php': 'middleware returning a response or delegating to $handler->handle()', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Same as GoF CoR; framework middleware stacks are strong.',
    },
    {
        'id': 'mediator_via_bus', 'name_en': 'Mediator via Bus', 'name_ru': 'Посредник через шину',
        'category': 'architectural', 'dialect_of': 'mediator',
        'signatures': [
            {'py': 'event/message bus object decoupling components (publish/route, no direct peer references)', 'php': 'Symfony MessageBus/EventDispatcher as mediator hub; command bus routing to handlers', 'confidence': 'medium'},
            {'py': 'components interact only through the bus (coupling-graph check)', 'php': 'bus injected instead of direct service-to-service calls', 'confidence': 'medium'},
        ],
        'confidence_notes': 'A bus object with publish/route is medium; framework buses are strong but also match Observer/Command — disambiguate by directionality.',
    },
    {
        'id': 'memento_via_snapshots', 'name_en': 'Memento via Snapshots', 'name_ru': 'Снимок (Memento) через snapshots',
        'category': 'architectural', 'dialect_of': 'memento',
        'signatures': [
            {'py': 'snapshot dataclass + undo/redo stack; state captured before mutation and restored on rollback', 'php': 'Snapshot value object with restore(); undo stack of immutable snapshots', 'confidence': 'medium'},
            {'py': 'checkpoint objects stored in a history list', 'php': 'clone-based checkpoints', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Same as GoF memento; undo/redo stacks are a strong contextual cue.',
    },
    {
        'id': 'visitor_via_double_dispatch', 'name_en': 'Visitor via Double Dispatch', 'name_ru': 'Посетитель через double dispatch',
        'category': 'architectural', 'dialect_of': 'visitor',
        'signatures': [
            {'py': 'accept(visitor) method on elements or an isinstance-dispatch chain over a fixed type set', 'php': 'accept(VisitorInterface) on elements + visitX() per element class', 'confidence': 'strong'},
            {'py': 'new operations added as separate visit_* without touching elements', 'php': 'visitor service handling each element type', 'confidence': 'medium'},
        ],
        'confidence_notes': 'accept/visit naming is strong; isinstance chains are medium.',
    },
    {
        'id': 'interpreter_via_expression_trees', 'name_en': 'Interpreter via Expression Trees', 'name_ru': 'Интерпретатор через деревья выражений',
        'category': 'architectural', 'dialect_of': 'interpreter',
        'signatures': [
            {'py': 'node-class AST with evaluate(); recursive evaluation over nested expression objects; DSL parser output', 'php': 'expression-node interface with interpret(Context); parser producing a node tree', 'confidence': 'medium'},
            {'py': 'per-node-type evaluation without a visitor (self-recursive evaluate)', 'php': 'interpret() per node class', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Medium: any AST-like code matches; require a fixed node set + recursive evaluation to score high.',
    },
    {
        'id': 'bridge_via_split', 'name_en': 'Bridge via Abstraction/Implementation Split', 'name_ru': 'Мост через разделение абстракции и реализации',
        'category': 'architectural', 'dialect_of': 'bridge',
        'signatures': [
            {'py': 'abstraction holding an implementation-interface-typed attribute; two orthogonal hierarchies evolving independently', 'php': 'abstract class with an interface-typed protected property + >=2 implementers, independent of the abstraction tree', 'confidence': 'medium'},
            {'py': 'naming Abstraction/Implementation/Implementor or documented intent', 'php': 'same naming', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Weakest detection: require composition-of-interface + two independent hierarchies; naming alone is weak.',
    },
    {
        'id': 'flyweight_via_shared_cache', 'name_en': 'Flyweight via Shared Cache', 'name_ru': 'Flyweight через общий кэш',
        'category': 'architectural', 'dialect_of': 'flyweight',
        'signatures': [
            {'py': 'keyed instance cache / interning: @lru_cache on a constructor or a module-level dict returning shared instances', 'php': 'static array cache in a factory returning existing instances for repeated keys', 'confidence': 'medium'},
            {'py': 'immutable shared value objects reused across contexts', 'php': 'shared value-object registry', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Keyed cache + reuse is medium; bare memoization is weak.',
    },
]
