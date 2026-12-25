"""
Catalog of architectural patterns — data for the `code_pattern_detect` detector: 58 entries,
23 of them GoF and 35 — their dialects and framework roles (Symfony tags, DI container, layers).

Search: catalog of architectural design patterns, GoF and standalone dialects, category signatures confidence notes and one phrase descriptions
Documentation: code_pattern

A catalog entry is a pattern passport, not a search rule: `signatures` describe how the pattern
looks in Python and in PHP (cues with `strong`/`medium`/`weak` confidence), and `confidence_notes`
says where the detector usually errs. Search by fields: `id` is stable and goes into reports,
`name_ru` — the page label, `category` — the group, `dialect_of` — the GoF parent of a dialect,
`desc` — a one-two phrase pattern description: the report shows it as the title tooltip of the ⓘ icon.

⚠ The catalog itself searches nothing: decisions live in `code_pattern_detect`, where catalog cues
turn into verifiable signs. `id` must not change — reports and tests live by them.
"""

# Pattern passport: id, names, group, dialect parent, description, language cues, confidence notes.
CODE_PATTERN_CATALOG = [

    # Creational (5): how an object is born — directly, via a factory method, a factory hierarchy, step-by-step assembly, cloning or one shared instance.
    {
        'id': 'factory_method', 'name_en': 'Factory Method', 'name_ru': 'Factory Method',
        'category': 'creational', 'dialect_of': None,
        'desc': 'Object creation is delegated to a separate method instead of a direct constructor call: the base class declares the creation way, and the subclass decides which exact class to instantiate. The creation point is separated from the concrete class — a new product is added without editing client code.',
        'signatures': [
            {'py': 'def create_/make_/build_<X>(kind=None) returning an instance chosen from subclasses of a common base; ABC with @abstractmethod create()', 'php': 'abstract class with abstract create()/factoryMethod(); class *Factory with create(): ProductInterface', 'confidence': 'medium'},
            {'py': 'factory dispatch dict {kind: Subclass} + a single create function', 'php': 'class named *Factory whose method returns a concrete class implementing a product interface', 'confidence': 'medium'},
            {'py': 'classmethod on the base constructing and returning self-subclass instances', 'php': "static factory method on the product interface's hierarchy", 'confidence': 'weak'},
        ],
        'confidence_notes': 'Naming *Factory and create_/make_ prefixes are strong; a bare function returning an object is weak (ubiquitous).',
    },
    {
        'id': 'abstract_factory', 'name_en': 'Abstract Factory', 'name_ru': 'Abstract Factory',
        'category': 'creational', 'dialect_of': None,
        'desc': 'A factory of whole families of related objects: the interface promises several create_* methods, and concrete factories implement families (for example, a button+checkbox of one theme). Switching the factory changes the whole product family without touching the client.',
        'signatures': [
            {'py': 'class with >=2 create_* methods whose results share one interface family (e.g. create_button/create_checkbox -> WidgetInterface)', 'php': 'one factory class constructing >=2 related product interfaces; product interfaces grouped by family', 'confidence': 'medium'},
            {'py': 'ABC named Abstract*Factory with >=2 concrete subclasses', 'php': 'interface *FactoryInterface with >=2 implementations, each returning a product family', 'confidence': 'strong'},
            {'py': 'family-selection parameter (style/theme) switching whole product sets in one factory', 'php': 'factory method parameter selecting a family of related objects', 'confidence': 'medium'},
        ],
        'confidence_notes': "The 'families' relation is the hard part: require >=2 product interfaces produced by one factory. Naming alone is weak.",
    },
    {
        'id': 'builder', 'name_en': 'Builder', 'name_ru': 'Builder',
        'category': 'creational', 'dialect_of': None,
        'desc': 'Step-by-step assembly of a complex object is separated from its representation: the builder accumulates parts through a setter chain, and the result is returned by a terminal build(). The same step sequence yields different configurations or representations of the object.',
        'signatures': [
            {'py': 'class *Builder with >=3 fluent methods `def with_x(self) -> Self: ...; return self` and a terminal build()', 'php': 'class *Builder with >=2 setters ending `return $this;` plus a build()/getResult() returning the product', 'confidence': 'strong'},
            {'py': 'staged construction: separate step methods each returning self, final product only at build()', 'php': 'fluent interface: chained setter calls, product materialized at the end', 'confidence': 'medium'},
            {'py': 'telescoping-constructor alternative: dataclass with many optional kwargs (weaker Builder flavor)', 'php': 'static build(...) with many named parameters', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Fluent `return $this` alone is medium (common in any fluent API); *Builder naming + build() terminal is strong.',
    },
    {
        'id': 'prototype', 'name_en': 'Prototype', 'name_ru': 'Prototype',
        'category': 'creational', 'dialect_of': None,
        'desc': 'Instead of a constructor — copying a prototype: the object can clone itself, a configured instance is obtained by copying a blank. Helps when construction is expensive or the original state must be preserved.',
        'signatures': [
            {'py': 'def __copy__/__deepcopy__ defined on a class; clone() method returning a duplicated instance', 'php': 'public function __clone() magic method; `clone $obj` expression', 'confidence': 'strong'},
            {'py': 'registry of prototype instances cloned by key (copy.copy(reg[key]))', 'php': 'static array of prototypes + clone-on-request factory method', 'confidence': 'medium'},
            {'py': 'deep-copy used to duplicate a configured template object', 'php': 'clone then mutate properties of a template instance', 'confidence': 'weak'},
        ],
        'confidence_notes': '__clone()/__copy__ are strong; generic copy usage is weak (too common).',
    },
    {
        'id': 'singleton', 'name_en': 'Singleton', 'name_ru': 'Singleton',
        'category': 'creational', 'dialect_of': None,
        'desc': 'One class instance per application, accessible from anywhere: the class itself guards uniqueness — a private constructor and a static getInstance() with an instance cache. Needed for shared resources: connections, configuration, a journal.',
        'signatures': [
            {'py': 'classmethod get_instance()/instance() caching into a class attr _instance; __new__ override guarding one instance; metaclass enforcing single instantiation', 'php': 'private static ?self $instance = null + public static function getInstance(): self; often private __construct', 'confidence': 'strong'},
            {'py': 'module-level instance used as the shared object (idiomatic Python singleton)', 'php': 'static property accessed directly without a getter (weaker flavor)', 'confidence': 'medium'},
            {'py': '@lru_cache-wrapped accessor function returning one shared object', 'php': 'static factory caching one instance in a static property', 'confidence': 'medium'},
        ],
        'confidence_notes': 'getInstance/static $instance are strong; module-level instance is medium (idiomatic but not explicit); bare global is weak.',
    },

    # Structural (8): how parts assemble into more — wrapping one interface with another, a bridge between two hierarchies, a tree, a cache of shared objects, lazy access, related values bundled into one carrier.
    {
        'id': 'adapter', 'name_en': 'Adapter', 'name_ru': 'Adapter',
        'category': 'structural', 'dialect_of': None,
        'desc': 'One interface is translated into another expected by the client: the adapter wraps a foreign class or SDK and forwards calls with name and type conversion. Foreign code becomes usable without editing either the client or the library.',
        'signatures': [
            {'py': 'class *Adapter implementing a target Protocol/ABC while holding an adapted object (self._adaptee) and forwarding/converting calls', 'php': 'class *Adapter implements TargetInterface, constructor takes an external/SDK type and translates calls to it', 'confidence': 'strong'},
            {'py': "wrapper class whose public API differs from the wrapped object's API (signature/shape conversion)", 'php': 'infrastructure adapter implementing a domain port and wrapping a third-party client', 'confidence': 'medium'},
            {'py': 'delegation via __getattr__ to an inner object with name mapping (ambiguous with Proxy)', 'php': '__call/__get forwarding with argument adaptation', 'confidence': 'weak'},
        ],
        'confidence_notes': "*Adapter naming strong; 'implements interface X + holds type Y' is the real structural cue (medium). __getattr__ forwarding alone is ambiguous with Proxy.",
    },
    {
        'id': 'bridge', 'name_en': 'Bridge', 'name_ru': 'Bridge',
        'category': 'structural', 'dialect_of': None,
        'desc': 'The abstraction is separated from the implementation: two independent hierarchies — abstractions and implementors — are linked by composition (a reference attribute to an interface), not inheritance. Both sides extend separately, without a Cartesian product of classes.',
        'signatures': [
            {'py': 'abstraction class holding an attribute typed to an implementation interface, set via constructor; two orthogonal hierarchies (Abstraction subclasses x Implementer subclasses)', 'php': "abstract class with a protected property typed to an interface + >=2 classes implementing that interface, independent of the abstraction's subclass tree", 'confidence': 'medium'},
            {'py': 'naming *Abstraction/*Implementation or documented intent', 'php': 'naming Abstraction/Implementation or Implementor', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Weakest GoF to detect: pure structure. Require composition-of-interface + two independent hierarchies; naming alone is weak.',
    },
    {
        'id': 'composite', 'name_en': 'Composite', 'name_ru': 'Composite',
        'category': 'structural', 'dialect_of': None,
        'desc': 'A tree of uniform objects: both leaves and containers implement one interface, the container holds children of the same type and recursively calls the same method on them. The client works the same way with a single element and with a whole subtree.',
        'signatures': [
            {'py': 'abstract Component base with a `children` list and add()/append() accepting the same base type; classes named *Node/*Leaf/*Composite', 'php': 'one interface implemented by both container and leaf; container has add(ComponentInterface $c); recursive render/evaluate over children', 'confidence': 'strong'},
            {'py': 'method recursing over self.children calling the same method on each child', 'php': 'tree-walking method calling $child->sameMethod() polymorphically', 'confidence': 'medium'},
            {'py': 'menu/org-chart/AST-style nested node dataclasses with uniform children field', 'php': 'Category/Item or Node/Leaf pair sharing an interface', 'confidence': 'medium'},
        ],
        'confidence_notes': 'children + add(same-interface) is strong; plain recursive traversal is medium (any tree matches).',
    },
    {
        'id': 'decorator', 'name_en': 'Decorator', 'name_ru': 'Decorator',
        'category': 'structural', 'dialect_of': None,
        'desc': 'The object is wrapped keeping its interface: the decorator implements the same contract, holds the wrapped instance and adds behavior before or after delegation. Wrappers stack, behavior is added at runtime, not by inheritance.',
        'signatures': [
            {'py': 'class whose __init__ takes the decorated type and implements the same Protocol/ABC; wraps self._wrapped and forwards + adds behavior', 'php': 'class implements the same interface as its wrapped property; constructor typed to that interface; class named *Decorator', 'confidence': 'strong'},
            {'py': 'functools.wraps-style stacking wrappers (caching/retry/logging) around a component', 'php': 'Symfony services.yaml `decorator:` key wrapping a service of the same type', 'confidence': 'medium'},
            {'py': 'wrapper adding cross-cutting behavior (timing, validation) around an interface-typed field', 'php': 'decorating service injecting the decorated interface and calling it inside its own methods', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Constructor-of-same-interface + same-interface implementation is strong; Symfony `decorator:` key is a very strong framework cue; pass-through alone is ambiguous with Proxy/Adapter.',
    },
    {
        'id': 'facade', 'name_en': 'Facade', 'name_ru': 'Facade',
        'category': 'structural', 'dialect_of': None,
        'desc': 'A simple interface to a subsystem with many classes: facade methods delegate to several participants and carry almost no logic of their own. The client depends on one entry point, not a dozen subsystem classes.',
        'signatures': [
            {'py': 'class/module *Facade (or api.py) whose methods each delegate to >=2 distinct collaborators with minimal logic; hides subsystem complexity behind a simple API', 'php': 'class injecting >=3 services whose methods mostly forward to them; Facade-suffixed class', 'confidence': 'medium'},
            {'py': 'single import surface aggregating several submodules (one-call convenience layer)', 'php': 'single service used by controllers instead of the underlying subsystems', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Hardest to separate from Service Layer: require delegation-dominance (short methods, many outbound calls, little own logic). Naming alone is weak-medium.',
    },
    {
        'id': 'flyweight', 'name_en': 'Flyweight', 'name_ru': 'Flyweight',
        'category': 'structural', 'dialect_of': None,
        'desc': 'Shared objects are reused across many contexts: small instances are kept in a cache by key and returned as the same object, mutable state is moved outside. Saves memory when there are thousands of repeats.',
        'signatures': [
            {'py': 'keyed instance cache in a factory: `if key not in cache: cache[key] = X(key); return cache[key]`; @lru_cache on a constructor; interning of repeated values', 'php': 'static array cache inside a factory method returning existing instances for repeated keys', 'confidence': 'medium'},
            {'py': 'immutable shared value objects reused across many contexts (explicit design note/docstring)', 'php': 'shared value-object registry reused by many consumers', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Keyed cache + reuse is medium; bare @lru_cache is weak (memoization everywhere); strong only with explicit shared-immutable-type intent.',
    },
    {
        'id': 'proxy', 'name_en': 'Proxy', 'name_ru': 'Proxy',
        'category': 'structural', 'dialect_of': None,
        'desc': 'A substitute with the same interface as the real object: it controls access — lazily creates the subject on first access, checks permissions or routes calls over the network. The client does not notice it talks to a substitute, not the object itself.',
        'signatures': [
            {'py': 'wrapper implementing the same Protocol that lazily instantiates the real subject: `if self._real is None: self._real = Real(...)`', 'php': 'class implementing the same interface holding a lazily created property; *Proxy naming; Doctrine proxy classes', 'confidence': 'strong'},
            {'py': '__getattr__ forwarding with added control (permission check, lazy load, remote call)', 'php': '__get/__call magic forwarding to an inner subject with access control', 'confidence': 'medium'},
            {'py': 'remote/lazy facade over an expensive object (virtual proxy)', 'php': 'lazy property via __get instantiating on first access', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Lazy-init of same-typed subject is strong; __getattr__/__call forwarding is medium and ambiguous with Decorator (Proxy = control/laziness, Decorator = added behavior) — disambiguate by whether behavior is added or just deferred.',
    },
    {
        'id': 'parameter_object', 'name_en': 'Parameter Object', 'name_ru': 'Parameter Object',
        'category': 'structural', 'dialect_of': None,
        'desc': 'A parameter object: several related values travel together as one small data carrier instead of a long parameter list — the values become its fields and the callee reads them from there. The signature stays short and stable as values are added, reordered or removed.',
        'signatures': [
            {'py': 'dataclass or NamedTuple bundling >=4 related values, passed as one argument; a function whose __init__ takes a single options/params object instead of many positional args', 'php': 'small class with >=4 promoted readonly properties and few methods, passed as a single argument; *Params/*Options/*Request naming', 'confidence': 'medium'},
            {'py': 'constructor or function taking one *Options/*Params/*Request object that groups the values', 'php': 'constructor with >=4 promoted properties and no behavior beyond accessors, named *Params/*Request/*Query', 'confidence': 'weak'},
        ],
        'confidence_notes': 'An explicit carrier of >=4 values with few methods is medium; call-site bundling alone is weak. Distinguish from a rich domain object (which carries behavior) and a value object (compared by value, not passed to shrink a signature).',
    },

    # Behavioral (11): how objects share work — a handler chain, a command, a grammar, iteration, a coordinator, a state snapshot, subscription, state transitions, interchangeable algorithms…
    {
        'id': 'chain_of_responsibility', 'name_en': 'Chain of Responsibility', 'name_ru': 'Chain of Responsibility',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'A request travels along a handler chain: each link either takes the request or passes it on via a next pointer or a middleware stack. The sender does not know who handles it — links are rearranged and removed on the fly.',
        'signatures': [
            {'py': 'abstract Handler with a next/set_next pointer, or a handlers list looped with early return: `for h in self.handlers: r = h.handle(ctx); if r: return r`', 'php': 'PSR-15 MiddlewareInterface::process(RequestInterface, RequestHandlerInterface); handler with private ?HandlerInterface $next', 'confidence': 'strong'},
            {'py': 'middleware tuples in framework app config processed in order', 'php': 'Symfony kernel.register()/listener priority chains', 'confidence': 'medium'},
            {'py': 'ordered list of validator/transformer callables each passing context onward', 'php': '$stack->push() chains', 'confidence': 'medium'},
        ],
        'confidence_notes': 'PSR-15 and explicit next-pointers are strong; generic ordered-handler loops are medium (also match Pipeline — they overlap by design).',
    },
    {
        'id': 'command', 'name_en': 'Command', 'name_ru': 'Command',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'A request is packed into an object: the command carries the action and parameters, and the caller just pulls execute(), not knowing the receiver. A command is easy to log, queue, cancel or execute later.',
        'signatures': [
            {'py': 'class *Command (or with execute()) encapsulating one action; dispatcher calls command.execute(); handler handle(self, command)', 'php': 'class implementing CommandInterface with __invoke()/execute(); Symfony Console command with #[AsCommand]; Messenger message + handler', 'confidence': 'strong'},
            {'py': 'command object passed across layers instead of a direct method call (request object style)', 'php': 'message class + #[AsMessageHandler] handler pair', 'confidence': 'medium'},
            {'py': 'undo-friendly: command stores enough state to be re-executed/reverted', 'php': 'command carrying its own parameters, no ambient state', 'confidence': 'weak'},
        ],
        'confidence_notes': '*Command + execute()/__invoke is strong; Symfony message+handler pair is strong; a bare execute() method is weak (common verb).',
    },
    {
        'id': 'interpreter', 'name_en': 'Interpreter', 'name_ru': 'Interpreter',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'A grammar as a class hierarchy: each expression tree node knows how to evaluate itself via evaluate/interpret, evaluation recurses over children. Fits small DSLs and boolean expressions.',
        'signatures': [
            {'py': 'expression-node class hierarchy with evaluate(ctx)/interpret(); recursive evaluation over nested dataclasses/tuples; small DSL parser producing objects', 'php': 'Node interface with interpret(Context); chain of expression classes; tokenizer+parser producing an object tree', 'confidence': 'medium'},
            {'py': 'grammar-like recursive descent over a fixed node set with per-node-type handling', 'php': 'per-type interpret() switch/poly Dispatch', 'confidence': 'medium'},
        ],
        'confidence_notes': 'evaluate/interpret on a node hierarchy is medium; strong only with a documented grammar/DSL. Any AST-like code matches — filter by recursion + per-node dispatch.',
    },
    {
        'id': 'iterator', 'name_en': 'Iterator', 'name_ru': 'Iterator',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'Sequential access to collection elements without exposing its representation: the iterator holds the traversal cursor, traversal is separated from storage. In Python it is __iter__/__next__ or a generator, in PHP — the Iterator interface.',
        'signatures': [
            {'py': 'class implementing __iter__/__next__ (explicit cursor); generator function (yield) as the iteration idiom', 'php': 'implements Iterator / IteratorAggregate; `yield` inside a method; custom collection with current()/next()', 'confidence': 'medium'},
            {'py': 'custom collection class separating traversal from storage', 'php': 'class named *Iterator or a dedicated traversal object', 'confidence': 'strong'},
        ],
        'confidence_notes': "Explicit Iterator interface / *Iterator naming is strong; bare `yield` is weak-medium (ubiquitous idiom — report as 'iterator-style', not a design decision).",
    },
    {
        'id': 'mediator', 'name_en': 'Mediator', 'name_ru': 'Mediator',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'Object communication is centralized: colleagues do not reference each other directly but interact through a mediator (a bus, a dispatcher) that routes the exchange. The "everyone with everyone" web of links collapses into one coordinating node.',
        'signatures': [
            {'py': "central class holding references to >=2 colleague objects and routing their interactions; colleagues don't reference each other (coupling-graph heuristic)", 'php': 'Mediator/Bus class injected with many services that coordinate them; Symfony MessageBus/EventDispatcher as hub', 'confidence': 'medium'},
            {'py': 'naming *Mediator/*Bus/*Coordinator', 'php': 'naming Mediator/Bus/Hub', 'confidence': 'strong'},
            {'py': 'pub/sub bus object where components publish and the bus routes to subscribers', 'php': 'message bus routing commands to handlers', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Structural cue (one-to-many coupling, peers decoupled) is medium; naming is strong. Hard to distinguish from Facade/Observer — Mediator = bidirectional coordination.',
    },
    {
        'id': 'memento', 'name_en': 'Memento', 'name_ru': 'Memento',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'A state snapshot without breaking encapsulation: the memento stores the object state but does not expose its contents outside, and the originator restores from it. The basis of undo/redo and change rollback.',
        'signatures': [
            {'py': 'save_state()/restore_state() pair; __getstate__/__setstate__; history list of snapshot dataclasses (undo/redo)', 'php': 'Snapshot class with immutable fields + restore(); __set_state; undo stacks', 'confidence': 'strong'},
            {'py': 'dataclass named *Snapshot/*Memento capturing object state; originator rebuilds from it', 'php': 'value-object snapshot passed back to the originator', 'confidence': 'medium'},
            {'py': 'deep-copied state stored before mutation for rollback', 'php': 'clone stored as a checkpoint', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Named save/restore or Snapshot+restore is strong; __getstate__/__setstate__ is medium (pickle uses it too); bare deep-copy is weak.',
    },
    {
        'id': 'observer', 'name_en': 'Observer', 'name_ru': 'Observer',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'Event subscription: the subject keeps a list of observers and walks them in notify on change, subscription — via subscribe or listener registration. The publisher does not know the consumers: new subscribers are added without editing it.',
        'signatures': [
            {'py': 'add_listener/subscribe + notify/emit/_fire iterating a callbacks list; signals library (blinker, django.dispatch)', 'php': 'Symfony #[AsEventListener] / EventSubscriberInterface::getSubscribedEvents(); PSR-14 ListenerInterface __invoke(Event); Dispatcher attach/notify', 'confidence': 'strong'},
            {'py': 'event-emitter class with a subscribers dict keyed by event name', 'php': 'kernel.event_dispatcher with event->method maps', 'confidence': 'medium'},
            {'py': 'state-change hook invoking registered callbacks (publish/subscribe flavor)', 'php': 'domain events dispatched after aggregate change', 'confidence': 'medium'},
        ],
        'confidence_notes': 'attach/notify pairs and Symfony listener attributes are strong; a bare callbacks list is medium (also matches Strategy registries).',
    },
    {
        'id': 'state', 'name_en': 'State', 'name_ru': 'State',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'Behavior depends on state via delegation: the context holds a reference to a state object (a state interface), and a transition swaps the object instead of if/elif by status. The state machine becomes explicit classes or an enum with a transition map.',
        'signatures': [
            {'py': 'State base class with >=2 subclasses + a context holding self._state and delegating methods; transitions dict {State.A: {action: State.B}}', 'php': 'StateInterface implemented by >=2 state classes; context with setState(); PHP 8.1 enum with transition methods; Symfony Workflow component', 'confidence': 'strong'},
            {'py': 'Enum state field with can_transition_to()/allowed_next map', 'php': 'enum + const TRANSITIONS map or Workflow YAML/dsl config', 'confidence': 'strong'},
            {'py': 'status field driving a big if/elif dispatch (weaker State flavor)', 'php': '$status switch in one class', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Context-field-of-state-interface + >=2 impls is strong; enum+explicit transitions is strong in modern code; bare status+if/elif is weak (procedural state).',
    },
    {
        'id': 'strategy', 'name_en': 'Strategy', 'name_ru': 'Strategy',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'A family of interchangeable algorithms behind a common contract: the context holds a reference to the contract and calls it, not knowing the concrete implementation. The algorithm changes at the input or in config without editing the context.',
        'signatures': [
            {'py': 'context class storing an interface/Protocol-typed strategy param (self._strategy) with >=2 interchangeable implementations selected at runtime', 'php': 'constructor param typed to an interface with >=2 implementations; class named *Strategy; #[AutoconfigureTag]/#[TaggedIterator] collection injection', 'confidence': 'strong'},
            {'py': 'registry dict {name: algorithm_class} + resolver picking one by key', 'php': 'tagged services indexed by a `key`/`type` tag attribute', 'confidence': 'medium'},
            {'py': 'strategy passed as a callable/parameter with a default (weaker flavor)', 'php': 'strategy service injected with an alias per case', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Interface + >=2 impls + context holding the interface is strong; tagged services are a very strong Symfony cue; a strategy param with a default is medium.',
    },
    {
        'id': 'template_method', 'name_en': 'Template Method', 'name_ru': 'Template Method',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'The algorithm skeleton is fixed in the base class: the template method sets the step order and calls abstract hooks that subclasses fill with their own. The common order is not duplicated, only the step filling changes.',
        'signatures': [
            {'py': 'ABC with a concrete skeleton method calling >=2 abstract hook methods (def run(self): self.validate(); return self._process()); subclasses override hooks', 'php': 'abstract class with a concrete (often final) template method calling abstract methods; subclasses with parent:: calls', 'confidence': 'strong'},
            {'py': 'base class defining the algorithm order, hooks named *_step/validate/process overridden below', 'php': 'abstract Symfony controller/command base with overridable steps', 'confidence': 'medium'},
            {'py': 'super() calls inside an overriding method preserving the base skeleton', 'php': 'parent::method() calls inside overrides', 'confidence': 'weak'},
        ],
        'confidence_notes': 'One concrete orchestrator + >=2 abstract hooks is strong; a single overridable method is weak (any inheritance matches).',
    },
    {
        'id': 'visitor', 'name_en': 'Visitor', 'name_ru': 'Visitor',
        'category': 'behavioral', 'dialect_of': None,
        'desc': 'Operations over an object structure via double dispatch: elements accept a visitor accept(visitor), and the visitor carries a separate visit_* method per element type. New operations are added without editing element classes.',
        'signatures': [
            {'py': 'element classes with accept(visitor) calling visitor.visit_<typename>(self); a Visitor class with visit_x per element type (double dispatch)', 'php': 'accept(VisitorInterface $v) on elements; Visitor with visitFoo(Foo $foo) per class', 'confidence': 'strong'},
            {'py': 'isinstance-dispatch chain over a fixed type set (Visitor-like alternative without double dispatch)', 'php': 'per-type handling switch/match over element classes', 'confidence': 'medium'},
            {'py': 'new operations added as separate visit_* methods without touching element classes', 'php': 'operations grouped in a visitor service', 'confidence': 'medium'},
        ],
        'confidence_notes': 'accept + visit_* naming is strong; isinstance chains are medium (Visitor-like but not classic double dispatch).',
    },

    # Architectural and framework (34): GoF dialects and framework roles — Symfony tags and config, a repository and service layer, DI container, a middleware pipeline.
    {
        'id': 'repository', 'name_en': 'Repository', 'name_ru': 'Repository',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'A layer isolating the domain from storage: the repository gives collection-style access to aggregates (find/save/delete), hiding SQL or ORM behind a contract. Business code does not know where the data lives — in Postgres or in memory.',
        'signatures': [
            {'py': 'class *Repository with find/get/all/save/delete methods returning domain objects, hiding the data store (SQLAlchemy repo wrapping a session)', 'php': 'Symfony: class extending ServiceEntityRepository or named *Repository injected into services; *RepositoryInterface + implementation', 'confidence': 'strong'},
            {'py': 'no raw SQL/ORM queries outside repository classes (layering check)', 'php': 'repositories autowired into services; entities free of query logic', 'confidence': 'medium'},
            {'py': 'collection-like API: __iter__/filter semantics over stored objects', 'php': 'findBy*/findOneBy* magic methods (Doctrine)', 'confidence': 'medium'},
        ],
        'confidence_notes': "Naming + CRUD verb set is strong; 'queries only inside repos' is a strong layering signal; a data-access class with a different name is medium.",
    },
    {
        'id': 'service_layer', 'name_en': 'Service Layer', 'name_ru': 'Service Layer',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'Application logic between presentation and domain: the service injects participants (repositories, clients) and orchestrates a use case, never touching SQL/HTTP itself. One service per capability, controllers call it.',
        'signatures': [
            {'py': 'class *Service whose __init__ injects >=2 collaborators (repos/clients) and whose methods orchestrate business logic without SQL/HTTP', 'php': 'autowired *Service in services.yaml with constructor-hinted dependencies; app-layer service namespace', 'confidence': 'strong'},
            {'py': 'thin orchestration: calls repositories/clients, no persistence details, returns DTOs/domain objects', 'php': 'service method = validate -> call repos -> map -> return DTO', 'confidence': 'medium'},
            {'py': 'one service per use case/feature area (naming by domain)', 'php': 'services grouped by domain in src/Service or src/App', 'confidence': 'medium'},
        ],
        'confidence_notes': '*Service naming is strong but FP-prone (god-services); require injected-collaborator count >=2 and absence of data-access code to score high.',
    },
    {
        'id': 'data_mapper', 'name_en': 'Data Mapper', 'name_ru': 'Data Mapper',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'Explicit conversion of two representations: the mapper has method pairs from_row/to_entity, and domain objects know nothing about persistence. The storage schema does not leak into the model and vice versa.',
        'signatures': [
            {'py': '*Mapper class with static from_row/to_entity/map() converting between two representations (row<->object, DTO<->domain)', 'php': 'Mapper with mapRow(object $row): Entity; Doctrine-style hydration of entities from rows', 'confidence': 'strong'},
            {'py': 'conversion methods paired (from_X + to_X) between a storage shape and a domain shape', 'php': 'static fromArray/toArray or createFromRow pairs', 'confidence': 'medium'},
            {'py': 'domain objects carry no persistence knowledge (mapper does it)', 'php': 'entities are plain data; mappers in Infrastructure layer', 'confidence': 'medium'},
        ],
        'confidence_notes': '*Mapper naming + conversion pairs is strong; bare from_/to_ constructors are medium (also value objects/Factories).',
    },
    {
        'id': 'active_record', 'name_en': 'Active Record', 'name_ru': 'Active Record',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'The model can save itself: the class inherits an ORM base and carries save()/delete() and query methods. Fast in development but ties the domain to the storage way — the antonym of repository and data mapper.',
        'signatures': [
            {'py': 'model class inheriting an ORM base (django.db.models.Model, SQLAlchemy declarative) that persists itself; model holds queries/save()', 'php': 'Laravel Eloquent-style $model->save(); Doctrine entity with persistence logic on the entity (Active Record flavor)', 'confidence': 'strong'},
            {'py': 'save()/delete()/fresh() methods on the model itself', 'php': 'model with instance persistence methods, no separate repository', 'confidence': 'medium'},
            {'py': 'query scoping methods on the model (active_records style filters)', 'php': 'static scope/query-builder methods on the model', 'confidence': 'weak'},
        ],
        'confidence_notes': 'ORM-base inheritance is strong in framework contexts; model-with-save() is medium; conflicts with Repository — detect which persistence style dominates.',
    },
    {
        'id': 'unit_of_work', 'name_en': 'Unit of Work', 'name_ru': 'Unit of Work',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'One transactional contour for a batch of changes: the unit of work tracks new and dirty objects and atomically commits everything with commit/flush at the boundary. Multi-table operations either pass whole or not at all.',
        'signatures': [
            {'py': 'class with register_new/register_dirty/commit/flush tracking a batch of changes and committing atomically; `with uow:` context manager committing on exit', 'php': 'manager wrapping Doctrine flush() + transaction; UnitOfWork-named class; Symfony command/service wrapping an atomic batch', 'confidence': 'strong'},
            {'py': 'SQLAlchemy session-as-UoW: changes accumulated, single commit at boundary', 'php': 'transaction-wrapped flush of multiple aggregates', 'confidence': 'medium'},
            {'py': 'identity/tracking map of loaded aggregates inside the UoW', 'php': 'identity map of managed entities', 'confidence': 'weak'},
        ],
        'confidence_notes': 'commit/flush + change registers is strong; context-managed transactions are medium; a single commit call without tracking is weak.',
    },
    {
        'id': 'registry', 'name_en': 'Registry', 'name_ru': 'Registry',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'A shared "key — object" storage: a dict with a register()/get() pair, often with auto-registration by a decorator or metaclass. Implementations are found by name without hardcoded if branches.',
        'signatures': [
            {'py': 'module/class with a dict mapping string keys->classes/callables plus register()/get(); decorator-based auto-registration (@register appending to a dict); metaclass registry', 'php': 'class with an array $registry + register()/get(); service registry compiled from container tags', 'confidence': 'strong'},
            {'py': 'plugin discovery: entries added at import time via decorators', 'php': 'tagged services collected by a compiler pass into a keyed registry', 'confidence': 'medium'},
            {'py': 'bare dict lookup without register/get API (weak flavor)', 'php': 'static array map', 'confidence': 'weak'},
        ],
        'confidence_notes': 'register+get pair over a dict is strong; decorator/metaclass auto-registration is strong; a bare config dict is weak.',
    },
    {
        'id': 'front_controller', 'name_en': 'Front Controller', 'name_ru': 'Front Controller',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'A single entry point for all requests: one object or script accepts the call and routes it to a handler itself by a route table. Cross-cutting concerns — security, routing — are attached in one place.',
        'signatures': [
            {'py': 'single app object/ASGI-WSGI callable dispatching all requests (FastAPI app, a router mapping paths->handlers); central dispatch(request)', 'php': 'Symfony Kernel/index.php front controller; router with route->controller map; single entry script', 'confidence': 'medium'},
            {'py': 'custom dispatch(request) with a route table and one handler chain', 'php': 'one public entry point forwarding to a controller resolver', 'confidence': 'strong'},
            {'py': 'framework detection (FastAPI/Django present) implies embedded Front Controller', 'php': 'symfony/framework-bundle in composer.json', 'confidence': 'weak'},
        ],
        'confidence_notes': "Frameworks embed it — detect as 'framework detected' (weak alone); a hand-rolled dispatch(request) with a route table is strong.",
    },
    {
        'id': 'mvc', 'name_en': 'MVC', 'name_ru': 'MVC (model-view-controller)',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'Separation of request handling, data and display: the controller accepts the request and calls the model or a service, the view renders the response. The layers live in separate folders and change independently.',
        'signatures': [
            {'py': "Controller/View classes + Models + template rendering (render(request, 'template.html', context)); Flask/Django project structure", 'php': 'Symfony src/Controller/ + templates/ + entities; controller returning a rendered response', 'confidence': 'strong'},
            {'py': 'controller class calling a service and rendering/serializing (separation of request handling from logic)', 'php': 'controller thin, delegating to services, returning Template/JSON response', 'confidence': 'medium'},
            {'py': 'view functions/templates decoupled from data logic', 'php': 'twig templates separated from PHP logic', 'confidence': 'weak'},
        ],
        'confidence_notes': "Controller/ + templates/ directory structure is strong; thin-controller-delegates is medium; a bare 'view function' is weak.",
    },
    {
        'id': 'dependency_injection', 'name_en': 'Dependency Injection', 'name_ru': 'Dependency Injection (DI)',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'Dependencies are not created inside the class but arrive from outside: the constructor accepts typed parameters and just stores them, the container assembles the graph. The class becomes replaceable and testable — dependencies are swapped with fixtures.',
        'signatures': [
            {'py': '__init__ with >=2 typed parameters without defaults, stored to attributes (constructor injection); type-annotated constructor params', 'php': 'constructor property promotion / hinted args; autowired services in services.yaml; #[Autowired]', 'confidence': 'medium'},
            {'py': 'DI framework usage: dependency-injector Container/Provider, FastAPI Depends, pytest fixtures', 'php': 'container config files, autowire/#[Autoconfigure] attributes', 'confidence': 'strong'},
            {'py': 'dependencies passed as parameters instead of imported/globally constructed (no internal `new`/instantiation)', 'php': 'no `new` inside the class; deps arrive via constructor/setter', 'confidence': 'medium'},
        ],
        'confidence_notes': "Container/autowiring config is strong; multi-param constructor injection is medium-strong (common style anyway — combine with 'no internal instantiation' to raise confidence).",
    },
    {
        'id': 'specification', 'name_en': 'Specification', 'name_ru': 'Specification',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'A business rule as a verifiable predicate: the specification answers is_satisfied_by(candidate) and composes from simple ones via And/Or/Not. The same specifications check objects and build query filters.',
        'signatures': [
            {'py': 'class *Spec/*Specification with is_satisfied_by(obj)/matches(obj) returning bool; composable combinators (And/Or/Not specs, __and__/__or__ operators)', 'php': 'SpecificationInterface with isSatisfiedBy($candidate): bool; composite spec with and()/or()', 'confidence': 'strong'},
            {'py': 'specs used in filtering/query building (spec list combined to select objects)', 'php': 'specs composed into queries/filters', 'confidence': 'medium'},
            {'py': 'bare is_valid()/check() predicates (weak flavor)', 'php': 'boolean predicate methods', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Predicate naming (is_satisfied_by/isSatisfiedBy) + composability is strong; bare is_valid() is weak (ubiquitous).',
    },
    {
        'id': 'pipeline_middleware', 'name_en': 'Pipeline / Middleware', 'name_ru': 'Pipeline / Middleware',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'Request processing by a pipeline of layers: each stage receives the context, does its part and calls the next — before the nested layer or after it. Logging, security and transactions are attached as layers without editing the core.',
        'signatures': [
            {'py': 'middleware list in app config, each `async def mw(request, call_next)`; chain of callables passing a context through (next(request)); decorator-style stacking', 'php': 'PSR-15 middleware stack, $stack->push(); Symfony kernel.request listeners as middleware', 'confidence': 'strong'},
            {'py': "ordered transforms each receiving the previous stage's output (functional pipeline flavor)", 'php': 'handler pipelines wrapping the next handler', 'confidence': 'medium'},
            {'py': 'generic next-chain without framework signature (overlaps Chain of Responsibility)', 'php': 'middleware without PSR-15 typing', 'confidence': 'medium'},
        ],
        'confidence_notes': 'call_next signature (FastAPI/Starlette) and PSR-15 are strong; generic next-chains are medium and overlap with CoR — report both or pick by framework.',
    },
    {
        'id': 'event_dispatcher', 'name_en': 'Event Dispatcher', 'name_ru': 'Event Dispatcher',
        'category': 'architectural', 'dialect_of': None,
        'desc': 'A separate event delivery node: dispatch(event) finds subscribers by event type or name and calls their handlers. Publishers and subscribers do not know each other — only the dispatcher links them.',
        'signatures': [
            {'py': 'Dispatcher class with subscribe/publish/dispatch over named events; signals module; pub/sub bus object', 'php': 'Symfony kernel events (#[AsEventListener], getSubscribedEvents() event->method maps); PSR-14 EventDispatcherInterface', 'confidence': 'strong'},
            {'py': 'event name constants + a dispatch call separating emitters from handlers', 'php': 'event classes in Event/ namespace + dispatcher injection', 'confidence': 'medium'},
            {'py': 'bare callback list without a dispatcher object (weak flavor)', 'php': 'array of listeners iterated manually', 'confidence': 'weak'},
        ],
        'confidence_notes': 'subscribe/dispatch pair and Symfony event maps are strong; bare callbacks are medium/weak.',
    },
    {
        'id': 'factory_via_di_container', 'name_en': 'Factory via DI Container', 'name_ru': 'Factory via DI Container',
        'category': 'architectural', 'dialect_of': 'factory_method',
        'desc': 'A factory method by container means: instead of a class create(), the product is made by a factory specified with the factory: key in services.yaml or by a Provider. Object assembly rules live in config, the client gets the product by type.',
        'signatures': [
            {'py': 'provider module with create_x(container/config) functions wired into a container (dependency-injector Provider, FastAPI dependency factory)', 'php': "services.yaml `factory: ['App\\Factory', 'create']` or an #[Autoconfigure]d factory class registered as a service", 'confidence': 'strong'},
            {'py': 'factory functions taking the container as a parameter and returning configured products', 'php': 'factory service resolving arguments and returning instances', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Container config keys (`factory:`, Provider) are strong; factory-function naming is medium.',
    },
    {
        'id': 'strategy_via_tagged_services', 'name_en': 'Strategy via Tagged Services', 'name_ru': 'Strategy via Tagged Services',
        'category': 'architectural', 'dialect_of': 'strategy',
        'desc': 'Strategy via tagged services: implementations are marked with a keyed tag, and the container hands the context the whole selection (TaggedIterator) — the choice is by the key from config. A new strategy is a new class with a tag, no resolver edits.',
        'signatures': [
            {'py': 'registry dict {name: strategy_class} + resolver picking one by key (Python flavor of tagged selection)', 'php': "class with #[AutoconfigureTag('app.strategy')] or a tag attribute carrying `type`/`key`; #[TaggedIterator('app.strategy')] collection injected into the context", 'confidence': 'strong'},
            {'py': 'strategy selected by config value looked up in a mapping', 'php': 'tag attributes used to index tagged services (compiler pass or TaggedIterator)', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Tag attributes with keys are a very strong Symfony cue; keyed registry is medium.',
    },
    {
        'id': 'observer_via_listeners', 'name_en': 'Observer via Listeners', 'name_ru': 'Observer via Listeners',
        'category': 'architectural', 'dialect_of': 'observer',
        'desc': 'Observer via framework listeners: subscription is not a manual subscribe but #[AsEventListener] attributes or a subscriber class with getSubscribedEvents. The framework binds event and handler.',
        'signatures': [
            {'py': 'signals library usage (blinker, django.dispatch, pytest hooksdk) — sender.connect/receiver(signal)', 'php': 'class with #[AsEventListener(event: ..., method: ...)] or EventSubscriberInterface; ListenerInterface __invoke typed to an event class', 'confidence': 'strong'},
            {'py': 'custom listener registration API (on_event/subscribe)', 'php': 'PSR-14 listeners with __invoke(Event $e)', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Framework attributes/signals imports are strong; custom listener APIs are medium.',
    },
    {
        'id': 'command_via_handlers', 'name_en': 'Command via Handlers', 'name_ru': 'Command via Handlers',
        'category': 'architectural', 'dialect_of': 'command',
        'desc': 'Command via message handlers: the message class is separated from the #[AsMessageHandler] handler, the messenger bus routes the message by type. The command can be delivered asynchronously or with a retry.',
        'signatures': [
            {'py': 'handler registry dispatching handle(command)/__invoke per command (command bus flavor)', 'php': 'message/Command class + #[AsMessageHandler] handler, or handler named *Handler with __invoke(CreateOrder $cmd)', 'confidence': 'strong'},
            {'py': 'one handler class per command type, resolved by type', 'php': 'handlers collected by tag and routed by message type', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Message+handler pairing is strong; *Handler naming alone is medium.',
    },
    {
        'id': 'state_via_enum_transitions', 'name_en': 'State via Enums + Transitions', 'name_ru': 'State via Enums + Transitions',
        'category': 'architectural', 'dialect_of': 'state',
        'desc': 'State via enum and explicit transitions: the state is an enum value, and allowed transitions lie in a TRANSITIONS map or Workflow configuration. Invalid transitions are cut off at the data level, not by code branches.',
        'signatures': [
            {'py': 'class State(str, Enum) with a TRANSITIONS dict or can_transition_to(); transitions library usage', 'php': 'PHP 8.1 enum implementing a state interface with transitions(): array; Symfony Workflow YAML/dsl config', 'confidence': 'strong'},
            {'py': 'enum members + an explicit allowed-transitions mapping validated on change', 'php': 'enum cases + a const map of allowed next states', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Enum + explicit transition map / Workflow config is strong; a bare enum status field is weak.',
    },
    {
        'id': 'template_method_via_abstract_base', 'name_en': 'Template Method via Abstract Base', 'name_ru': 'Template Method via Abstract Base',
        'category': 'architectural', 'dialect_of': 'template_method',
        'desc': 'Template method via an abstract base: the abstract class carries a concrete skeleton method and abstract hooks filled by at least two subclasses. Framework base controllers and commands are built exactly this way.',
        'signatures': [
            {'py': 'ABC base with a concrete template + abstract steps consumed by >=2 subclasses (base controller/parser/handler)', 'php': 'abstract base class with a final template method; abstract Symfony controller/command base with hooks', 'confidence': 'strong'},
            {'py': 'base class defining order of steps, subclasses fill in named hooks', 'php': 'abstract base with protected abstract step methods', 'confidence': 'medium'},
        ],
        'confidence_notes': '>=2 subclasses overriding distinct hooks is strong; a single abstract base is medium.',
    },
    {
        'id': 'adapter_via_wrappers', 'name_en': 'Adapter via Wrappers', 'name_ru': 'Adapter via Wrappers',
        'category': 'architectural', 'dialect_of': 'adapter',
        'desc': 'Adapter via a wrapper in the infrastructure layer: the domain interface is implemented by a class wrapping an external SDK or client — a port/adapter of hexagonal architecture. The domain does not see the third-party library, it is replaceable.',
        'signatures': [
            {'py': 'wrapper class converting one interface to another (client adapter around requests/httpx exposing a domain port)', 'php': 'infrastructure adapter implementing a domain interface and wrapping an external SDK/client', 'confidence': 'medium'},
            {'py': 'port/adapter layering: domain interface in domain/, implementing wrapper in infrastructure/', 'php': 'domain port + infrastructure adapter implementing it (hexagonal flavor)', 'confidence': 'strong'},
        ],
        'confidence_notes': 'Interface + wrapper + external dependency is medium-strong; explicit hexagonal layering is strong.',
    },
    {
        'id': 'decorator_via_decoration', 'name_en': 'Decorator via Decoration', 'name_ru': 'Decorator via Decoration',
        'category': 'architectural', 'dialect_of': 'decorator',
        'desc': 'Decorator by framework means: the decorates: key in services.yaml wraps a service with another service of the same type, calling the original inside. Caching or logging is attached to a service without touching its consumers.',
        'signatures': [
            {'py': 'functools.wraps-style wrapper or class stacking behaviors (caching/retry/logging) around a component', 'php': 'Symfony services.yaml `decorator:` key wrapping a service of the same type', 'confidence': 'medium'},
            {'py': 'cross-cutting concerns applied as composable layers', 'php': 'decorating services chaining the decorated service', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Symfony `decorator:` key is a very strong cue; wraps-style stacking is medium.',
    },
    {
        'id': 'facade_via_thin_delegation', 'name_en': 'Facade via Thin Delegation', 'name_ru': 'Facade via Thin Delegation',
        'category': 'architectural', 'dialect_of': 'facade',
        'desc': 'Facade via thin delegation: a class or module with short methods gives one simple API over several subsystems, holding almost no logic. It differs from a service layer by having no business rules — only a convenient entry point.',
        'signatures': [
            {'py': 'thin module/class exposing a simple API over multiple subsystems (api.py aggregating services); methods short and delegating', 'php': 'facade service injecting >=3 collaborators and forwarding; used by controllers instead of subsystems', 'confidence': 'medium'},
            {'py': 'single convenience entry point hiding >=2 submodules', 'php': 'one service replacing direct subsystem calls', 'confidence': 'weak'},
        ],
        'confidence_notes': "Delegation-dominance is medium; easily confused with Service Layer — require 'simple API over several subsystems'.",
    },
    {
        'id': 'proxy_via_lazy_wrapper', 'name_en': 'Proxy via Lazy Wrapper', 'name_ru': 'Proxy via Lazy Wrapper',
        'category': 'architectural', 'dialect_of': 'proxy',
        'desc': 'Proxy via a lazy wrapper: a wrapper of the same interface postpones creating the expensive subject until first access (a lazy property, LazyObject, a Doctrine proxy). The expensive object is paid for only on real use.',
        'signatures': [
            {'py': 'lazy-loading wrapper: lazy relation, LazyObject, property instantiating the real subject on first access', 'php': 'Doctrine proxy / lazy property via __get instantiating on first access', 'confidence': 'medium'},
            {'py': 'wrapper deferring expensive construction or adding access control around the same interface', 'php': 'lazy service/property with the same interface', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Lazy-init pattern is medium-strong; __get/__getattr__ forwarding is medium (ambiguous with Decorator).',
    },
    {
        'id': 'composite_via_tree_nodes', 'name_en': 'Composite via Tree Nodes', 'name_ru': 'Composite via Tree Nodes',
        'category': 'architectural', 'dialect_of': 'composite',
        'desc': 'Composite via tree nodes: the node class has children of the same interface and a recursive traversal method. Menu, category and AST trees are built alike and processed by the same code.',
        'signatures': [
            {'py': 'node class with children of the same interface + a recursive method (menu tree, org chart, AST nodes)', 'php': 'Category/Item or Node/Leaf tree sharing a NodeInterface; recursive rendering', 'confidence': 'medium'},
            {'py': 'uniform children field across node types', 'php': 'container and leaf implement the same interface', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Same-type children + recursion is medium-strong; naming is weak.',
    },
    {
        'id': 'builder_via_fluent_setters', 'name_en': 'Builder via Fluent Setters', 'name_ru': 'Builder via Fluent Setters',
        'category': 'architectural', 'dialect_of': 'builder',
        'desc': 'Builder via a fluent setter chain: with_*/set_* methods return themselves, the product is returned by a terminal build()/result(). Without a terminal assembler it is just a fluent API, not a builder.',
        'signatures': [
            {'py': 'fluent with_*/setter methods returning self, ending in build()/result()', 'php': 'chained setters returning $this (fluent interface), build() producing the product', 'confidence': 'strong'},
            {'py': 'staged construction with validation across fields before build', 'php': 'fluent setter chain with a terminal build/getResult', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Fluent chain + build() is strong; a bare fluent setter is medium (also just a fluent API, not necessarily Builder).',
    },
    {
        'id': 'singleton_via_static_instance', 'name_en': 'Singleton via Static Instance', 'name_ru': 'Singleton via Static Instance',
        'category': 'architectural', 'dialect_of': 'singleton',
        'desc': 'Singleton via a static instance: a static $instance field with getInstance() and a private constructor, in Python — a module-level object. In container environments it is often redundant: services are singletons anyway.',
        'signatures': [
            {'py': 'module-level instance or get_instance() classmethod caching one object', 'php': 'getInstance() with a static $instance property, private constructor', 'confidence': 'strong'},
            {'py': 'shared config/connection object accessed globally', 'php': 'static accessor returning a cached instance', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Same as GoF singleton; module-level instance is medium (idiomatic Python).',
    },
    {
        'id': 'prototype_via_clone', 'name_en': 'Prototype via Clone', 'name_ru': 'Prototype via Clone',
        'category': 'architectural', 'dialect_of': 'prototype',
        'desc': 'Prototype via clone: the clone keyword with __clone() in PHP or copy/deepcopy of a configured blank in Python. Copying an already configured object is cheaper and safer than rebuilding from scratch.',
        'signatures': [
            {'py': 'copy.copy/deepcopy or clone() on a configured model/template object', 'php': '`clone` keyword, __clone() magic method; clone-then-mutate of a template', 'confidence': 'strong'},
            {'py': 'template objects duplicated per request with tweaks', 'php': 'prototype registry cloned per use', 'confidence': 'medium'},
        ],
        'confidence_notes': 'clone/__clone is strong; generic copy is weak.',
    },
    {
        'id': 'iterator_via_generators', 'name_en': 'Iterator via Generators', 'name_ru': 'Iterator via Generators',
        'category': 'architectural', 'dialect_of': 'iterator',
        'desc': 'Iterator via generators: instead of an iterator class — a generator function with yield or IteratorAggregate inside the collection. Lazy traversal without laying the whole list out in memory; more a language idiom than a solution.',
        'signatures': [
            {'py': 'generator function (yield) as the iteration idiom over a collection', 'php': 'yield / IteratorAggregate in a collection class; custom traversal via generators', 'confidence': 'weak'},
            {'py': 'lazy sequence production separating traversal from storage', 'php': 'IteratorAggregate hiding the internal structure', 'confidence': 'medium'},
        ],
        'confidence_notes': "Weak-medium: generators are idiomatic, not a design decision — report as 'iterator-style' unless a dedicated traversal object exists.",
    },
    {
        'id': 'cor_via_middleware_stack', 'name_en': 'Chain of Responsibility via Middleware Stack', 'name_ru': 'Chain of Responsibility via Middleware Stack',
        'category': 'architectural', 'dialect_of': 'chain_of_responsibility',
        'desc': 'Chain of responsibility via a middleware stack: a PSR-15 stack or framework middleware where each stage calls the nested handler or breaks the chain. The request pipeline is assembled in config and executed in order.',
        'signatures': [
            {'py': 'middleware tuple/list processed in order with short-circuit (Starlette/FastAPI middleware)', 'php': 'PSR-15 stack, $stack->push(); Symfony kernel events with priority ordering', 'confidence': 'strong'},
            {'py': 'ordered handlers each able to terminate the chain', 'php': 'middleware returning a response or delegating to $handler->handle()', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Same as GoF CoR; framework middleware stacks are strong.',
    },
    {
        'id': 'mediator_via_bus', 'name_en': 'Mediator via Bus', 'name_ru': 'Mediator via Bus',
        'category': 'architectural', 'dialect_of': 'mediator',
        'desc': 'Mediator via a bus: instead of direct service-to-service calls — MessageBus/EventDispatcher, components communicate by messages through it. The link graph flattens, the bus is the only coordinating node.',
        'signatures': [
            {'py': 'event/message bus object decoupling components (publish/route, no direct peer references)', 'php': 'Symfony MessageBus/EventDispatcher as mediator hub; command bus routing to handlers', 'confidence': 'medium'},
            {'py': 'components interact only through the bus (coupling-graph check)', 'php': 'bus injected instead of direct service-to-service calls', 'confidence': 'medium'},
        ],
        'confidence_notes': 'A bus object with publish/route is medium; framework buses are strong but also match Observer/Command — disambiguate by directionality.',
    },
    {
        'id': 'memento_via_snapshots', 'name_en': 'Memento via Snapshots', 'name_ru': 'Memento via Snapshots',
        'category': 'architectural', 'dialect_of': 'memento',
        'desc': 'Snapshot via immutable snapshots: the state is frozen into a value object and restored by a restore() method, checkpoints lie in a history stack. This is how undo/redo and transaction rollback work.',
        'signatures': [
            {'py': 'snapshot dataclass + undo/redo stack; state captured before mutation and restored on rollback', 'php': 'Snapshot value object with restore(); undo stack of immutable snapshots', 'confidence': 'medium'},
            {'py': 'checkpoint objects stored in a history list', 'php': 'clone-based checkpoints', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Same as GoF memento; undo/redo stacks are a strong contextual cue.',
    },
    {
        'id': 'visitor_via_double_dispatch', 'name_en': 'Visitor via Double Dispatch', 'name_ru': 'Visitor via Double Dispatch',
        'category': 'architectural', 'dialect_of': 'visitor',
        'desc': 'Visitor via double dispatch: the element calls visitor.visit_x(self) from accept(), operations are gathered on the visitor side. An isinstance chain is the same idea without the classic double call.',
        'signatures': [
            {'py': 'accept(visitor) method on elements or an isinstance-dispatch chain over a fixed type set', 'php': 'accept(VisitorInterface) on elements + visitX() per element class', 'confidence': 'strong'},
            {'py': 'new operations added as separate visit_* without touching elements', 'php': 'visitor service handling each element type', 'confidence': 'medium'},
        ],
        'confidence_notes': 'accept/visit naming is strong; isinstance chains are medium.',
    },
    {
        'id': 'interpreter_via_expression_trees', 'name_en': 'Interpreter via Expression Trees', 'name_ru': 'Interpreter via Expression Trees',
        'category': 'architectural', 'dialect_of': 'interpreter',
        'desc': 'Interpreter via an expression tree: an AST of node classes with evaluate() is computed recursively, text parsing produces the tree object. Interpretation is a tree walk with evaluation at each node.',
        'signatures': [
            {'py': 'node-class AST with evaluate(); recursive evaluation over nested expression objects; DSL parser output', 'php': 'expression-node interface with interpret(Context); parser producing a node tree', 'confidence': 'medium'},
            {'py': 'per-node-type evaluation without a visitor (self-recursive evaluate)', 'php': 'interpret() per node class', 'confidence': 'medium'},
        ],
        'confidence_notes': 'Medium: any AST-like code matches; require a fixed node set + recursive evaluation to score high.',
    },
    {
        'id': 'bridge_via_split', 'name_en': 'Bridge via Abstraction/Implementation Split', 'name_ru': 'Bridge via Abstraction/Implementation Split',
        'category': 'architectural', 'dialect_of': 'bridge',
        'desc': 'Bridge via separation of abstraction and implementation: the abstraction holds a reference to the implementation interface, the two hierarchies live and extend independently. Hard to detect: often only the Abstraction/Implementation naming gives it away.',
        'signatures': [
            {'py': 'abstraction holding an implementation-interface-typed attribute; two orthogonal hierarchies evolving independently', 'php': 'abstract class with an interface-typed protected property + >=2 implementers, independent of the abstraction tree', 'confidence': 'medium'},
            {'py': 'naming Abstraction/Implementation/Implementor or documented intent', 'php': 'same naming', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Weakest detection: require composition-of-interface + two independent hierarchies; naming alone is weak.',
    },
    {
        'id': 'flyweight_via_shared_cache', 'name_en': 'Flyweight via Shared Cache', 'name_ru': 'Flyweight via Shared Cache',
        'category': 'architectural', 'dialect_of': 'flyweight',
        'desc': 'Flyweight via a shared cache: lru_cache or a dict cache by key returns the same immutable instance instead of new objects. Saves memory on mass repeats — symbols, reference books, strings.',
        'signatures': [
            {'py': 'keyed instance cache / interning: @lru_cache on a constructor or a module-level dict returning shared instances', 'php': 'static array cache in a factory returning existing instances for repeated keys', 'confidence': 'medium'},
            {'py': 'immutable shared value objects reused across contexts', 'php': 'shared value-object registry', 'confidence': 'weak'},
        ],
        'confidence_notes': 'Keyed cache + reuse is medium; bare memoization is weak.',
    },
]
