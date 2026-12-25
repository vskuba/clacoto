"""
Role model of catalog shapes: which roles a pattern expects, who fills them, what is missing.

Search: pattern roles of an instance, completeness and drifts, strategy without a context, factory contradicting config, observer without unsubscribe
Documentation: code_pattern

    from clacoto_tools.code_.pattern.code_pattern_roles import code_pattern_roles_check, code_pattern_roles_resolve

    verdict = code_pattern_roles_check('strategy_via_tagged_services', instance, ctx)
    verdict['roles']        # role, expectation, filling symbols with file:line — or the gap
    verdict['drifts']       # named deviations from the catalog shape, with kind and evidence
    verdict['completeness'] # percent of required roles filled

The detector answers "is this a strategy?"; the role model asks the next question — "what
kind of strategy". The catalog shape of a pattern is a set of roles: context, contract,
implementations for a strategy; factory, creator, product for a factory method; subscription,
notification, unsubscribe for an observer. A role is filled when the analyzed tree contains
the symbol that fills it — the role line carries the symbol with its file and line; a gap
carries the expectation instead. Missing a role is an `absent` drift; roles that contradict
each other (the container config declares a factory, the code creates nothing) is a
`contradiction` drift — the sharper signal for the next step.

A dialect inherits its parent's roles: `strategy_via_tagged_services` is measured against the
`strategy` shape (`dialect_of` in `code_pattern_catalog`). Patterns with no role check of
their own keep a single `carrier` role — the instance lands in the inventory, its shape is
not judged. Role markers are read over the instance's own regions plus the tree the parse
knows — the same facts the detector saw, nothing beyond them.
"""
import re

from clacoto_tools.code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG

# Dialect → parent shape: from the catalog, one pass; a pattern without `dialect_of` is its own shape.
CODE_PATTERN_ROLES_SHAPES = {entry['id']: entry['dialect_of'] or entry['id'] for entry in CODE_PATTERN_CATALOG}

# Markers the role model needs and the detector's cues do not carry: the unsubscribe half of an
# observer, the "pass to next" link of a chain, the lazy control of a proxy, the shared pool of a
# flyweight, the singleton guard. Detection asks "does the pattern fire"; the role model checks
# the catalog shape — the expectations are narrower, so the regexes live here.
CODE_PATTERN_ROLES_UNSUBSCRIBE = re.compile(r'unsubscribe|detach|removeEventListener|removeListener|'
                                   r'removesEventListener|removeSubscriber|remove_?listener|unregister|'
                                   r'\boff\s*\(', re.I)
CODE_PATTERN_ROLES_SUBSCRIBE = re.compile(r'subscribe|addEventListener|addListener|registerListener|'
                                 r'register_listener|EventSubscriberInterface|getSubscribedEvents|'
                                 r'getSubscribingMethods|AsEventListener|->on\(|\.on\(', re.I)
CODE_PATTERN_ROLES_NOTIFY = re.compile(r'->\s*(?:notify|emit|publish|dispatch|fire|dispatchEvent)\s*\(|'
                              r'\b(?:notify|dispatch|emit|publish|fire|dispatchEvent)\s*\(|'
                              r'event_dispatcher|EventDispatcherInterface')
CODE_PATTERN_ROLES_PASSTHRU = re.compile(r'this->next|self\.next|\bnext_handler\b|call_next|setNext\(|set_next\(|'
                                r'with_next|next_middleware|\$next\s*\(|\bnext\s*=|->next\(')
CODE_PATTERN_ROLES_SENDER = re.compile(r'->\s*(?:dispatch|handle|execute|publish|send)\s*\(|command_bus|message_bus|'
                              r'MessageBusInterface|AsMessageHandler')
CODE_PATTERN_ROLES_LAZY = re.compile(r'\?\?=|\bis\s+None\b|===?\s*null\b|lazy')
CODE_PATTERN_ROLES_POOL = re.compile(r'cache|pool|intern|shared|@lru_cache|functools\.cache|@cache\b|'
                            r'_instances?\s*=|instances?\s*=\s*[\[{]', re.I)
CODE_PATTERN_ROLES_SINGLETON = re.compile(r'static\s+(?:\??[A-Z]\w*\s+)?\$?_?instance|_instance\s*=\s*(?:None|null)|'
                                r'@lru_cache|functools\.cache|@cache\b', re.I)
CODE_PATTERN_ROLES_CLONE = re.compile(r'__clone|__copy__|__deepcopy__|\bclone\s+\$|\bcopy\.copy\b|\bdeepcopy\(')
CODE_PATTERN_ROLES_ABSTRACT_HOOK = re.compile(r'@abstractmethod|abstract\s+(?:public\s+)?function')
CODE_PATTERN_ROLES_CONTAINER_MARKER = re.compile(r'autowire\s*:|resource\s*:|#\[Autoconfigure|container\s*->\s*get\(|'
                                        r'Autowire\(|service_locator')
CODE_PATTERN_ROLES_CLI_PARSE = re.compile(r'argparse|ArgumentParser|\bsys\.argv\b|\bargv\b|getopt')

# Role checks by shape id — the parent of a dialect; every entry fills roles (and may add drifts).
CODE_PATTERN_ROLES_SHAPE_CHECKS = {}


def code_pattern_roles_resolve(pattern_id: str) -> str:
    """The catalog shape a fired pattern is measured against — the dialect resolves to its parent.

    Search: pattern dialect to parent shape, which roles does a dialect inherit
    """
    return CODE_PATTERN_ROLES_SHAPES.get(pattern_id, pattern_id)


def code_pattern_roles_check(pattern_id: str, inst: dict, ctx) -> dict:
    """Fill the catalog roles of one detected instance and name its drifts.

    Search: roles of a pattern instance with symbols, completeness percent, drifts with evidence

    Args:
        pattern_id: the fired catalog id of the instance (a dialect id is fine).
        inst: the detector instance dict — `classes`, `funcs`, `evidence`, `file`, `line`.
        ctx: the detector context (`CodePatternCtx`) over the same facts and texts.

    Returns:
        dict: `shape` (the resolved parent id), `roles` — one line per expected role
        (`role`, `expect`, `required`, `found`, `symbols`), `drifts` — named gaps and
        contradictions, `completeness` — percent of required roles that are filled.
    """
    shape = code_pattern_roles_resolve(pattern_id)
    check = CODE_PATTERN_ROLES_SHAPE_CHECKS.get(shape, _code_pattern_roles_roles_carrier_only)
    roles, extra = check(ctx, inst)
    drifts = list(extra)
    for role in roles:
        if role['found']:
            continue
        if role['required'] or role.get('drift'):
            # A missing required role always drifts; a missing optional one drifts only when the
            # absence is itself a named deviation from the catalog shape (observer's unsubscribe).
            drifts.append(_code_pattern_roles_drift(role.get('drift') or
                                f"{shape}_without_{role['role'].replace(' ', '_')}", 'absent',
                                 f'role «{role["role"]}» is not filled — expected: {role["expect"]}',
                                 [{'file': inst['file'], 'line': inst['line']}]))
    required = [role for role in roles if role['required']]
    complete = sum(1 for role in required if role['found'])
    return {'shape': shape, 'roles': roles, 'drifts': drifts,
            'completeness': round(100 * complete / len(required)) if required else 100}


# --- role lines and finders --------------------------------------------------------------------

def _code_pattern_roles_symbol(inst: dict) -> str:
    """The class an instance stands for; a pattern made of functions alone stands for its file."""
    return next(iter(inst['classes']), '') or inst['file']


def _code_pattern_roles_role(name, expect, symbols, required=True, drift=''):
    """One role line: name, expectation, the symbols that fill it (empty list — the role is open)."""
    return {'role': name, 'expect': expect, 'required': required, 'found': bool(symbols),
            'symbols': symbols, 'drift': drift}


def _code_pattern_roles_drift(drift_id, kind, text, evidence):
    """A named deviation from the catalog shape: `absent` role or `contradiction` of roles.

    Evidence — the single spot the drift points at: a symbol/cue dict or a list, whose first
    item is taken; the stored shape is always one dict with `file` and `line`.
    """
    spot = evidence[0] if isinstance(evidence, (list, tuple)) else evidence
    return {'id': drift_id, 'kind': kind, 'text': text,
            'evidence': spot if isinstance(spot, dict) else {'symbol': str(spot)}}


def _code_pattern_roles_one(symbol):
    """A single optional symbol as a list — a miss stays an empty list, never [None]."""
    return [symbol] if symbol else []


def _code_pattern_roles_cls(ctx, name):
    """A class of the tree by name, or None."""
    return ctx.classes.get(name)


def _code_pattern_roles_carrier(ctx, inst):
    """The carrier class of an instance: the first listed entity the tree knows, or the anchor."""
    for name in inst['classes']:
        if name in ctx.classes:
            return ctx.classes[name]
    return None


def _code_pattern_roles_classes(ctx, inst):
    """All entity classes of an instance that the tree knows."""
    return [ctx.classes[name] for name in inst['classes'] if name in ctx.classes]


def _code_pattern_roles_syms(ctx, names):
    """Tree class names as symbols, skipping names the parse does not know."""
    return [_code_pattern_roles_sym(ctx.classes[name]) for name in names if name in ctx.classes]


def _code_pattern_roles_sym(cls, line=0):
    """A class as a role-filling symbol, optionally at a marker line inside it."""
    return {'symbol': cls['name'], 'file': cls['file'], 'line': line or cls['line']}


def _code_pattern_roles_method_sym(cls, name):
    """A class member as a symbol: `Class::method` at the class declaration."""
    return {'symbol': f"{cls['name']}::{name}", 'file': cls['file'], 'line': cls['line']}


def _code_pattern_roles_dep_sym(holder, dep):
    """A typed dependency as a symbol: the dependency's name at the holder's line."""
    return {'symbol': dep, 'file': holder['file'], 'line': holder['line'], 'via': holder['name']}


def _code_pattern_roles_region_sym(cls, marker, label):
    """The first place a marker fires inside a class region — the symbol is the marker's meaning."""
    match = marker.search(cls['region'])
    if not match:
        return None
    line = cls['line'] + cls['region'][:match.start()].count('\n')
    return {'symbol': label, 'file': cls['file'], 'line': line}


def _code_pattern_roles_cue_sym(inst, *words):
    """Evidence-backed symbol: the first cue whose text contains all the given words, or None."""
    for cue in inst['evidence']:
        if all(word.lower() in cue['text'].lower() for word in words):
            return {'symbol': cue['text'][:60], 'file': cue['file'], 'line': cue['line']}
    return None


def _code_pattern_roles_cue_has(inst, *words):
    """Whether any evidence cue carries all the words — detection saw the sign, trust it."""
    return any(all(word.lower() in cue['text'].lower() for word in words) for cue in inst['evidence'])


def _code_pattern_roles_holders(ctx, contract, exclude=()):
    """Classes holding `contract` as a typed dependency and not implementing it (that reads as a decorator)."""
    implementors = ctx.implementors(contract)
    return [cls for name, cls in sorted(ctx.classes.items())
            if contract in ctx.typed_deps(cls) and contract not in cls['parents']
            and name not in implementors and name not in exclude]


def _code_pattern_roles_contract_of(ctx, inst, carrier):
    """The contract of an instance: a listed or inherited entity that reads as a contract."""
    for name in inst['classes'][1:]:
        if ctx.contract(name) or name in ctx.interfaces:
            return name
    for name in (carrier['parents'] if carrier else []):
        if ctx.contract(name) or name in ctx.interfaces:
            return name
    for cls in _code_pattern_roles_classes(ctx, inst):
        for dep in sorted(ctx.typed_deps(cls)):
            if len(ctx.implementors(dep)) >= 2 and dep != cls['name']:
                return dep
    return ''


# --- shape checks: roles (plus extra drifts) per catalog shape -----------------------------------

def _code_pattern_roles_roles_carrier_only(ctx, inst):
    """Fallback: the instance carries something the tree knows — the shape itself is not judged."""
    carrier = _code_pattern_roles_carrier(ctx, inst)
    symbols = ([_code_pattern_roles_sym(carrier)] if carrier else
               [{'symbol': inst['funcs'][0], 'file': inst['file'], 'line': inst['line']}] if inst['funcs'] else
               [{'symbol': _code_pattern_roles_symbol(inst), 'file': inst['file'], 'line': inst['line']}])
    return [_code_pattern_roles_role('carrier', 'the class or function the instance stands on', symbols)], []


def _code_pattern_roles_check_factory(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    factory = [_code_pattern_roles_sym(carrier)] if carrier else []
    creators = ctx.methods_named(carrier, r'^(create|make|build|new)[A-Z_(]?') if carrier else []
    products = sorted(ctx.new_exprs(carrier)) if carrier else []
    creator = [_code_pattern_roles_method_sym(carrier, name) for name in creators] or _code_pattern_roles_syms(ctx, products) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'factory method')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'creates products'))
    product = _code_pattern_roles_syms(ctx, products) or _code_pattern_roles_syms(ctx, inst['classes'][1:])
    roles = [_code_pattern_roles_role('factory', 'a class that owns product creation', factory),
             _code_pattern_roles_role('creator', 'a method that creates or picks a product, or instantiation in the class', creator),
             _code_pattern_roles_role('product', 'a product the factory instantiates or returns', product, required=False)]
    extra = []
    if inst['id'] == 'factory_via_di_container' and not creators and not products:
        config = next((cue for cue in inst['evidence']
                       if 'service factory in container config' in cue['text']),
                      {'symbol': 'container config', 'file': inst['file'], 'line': inst['line']})
        extra.append(_code_pattern_roles_drift('factory_config_contradicts', 'contradiction',
                            'the container config declares this class a factory, but the code creates nothing: '
                            'neither a creation method nor an instantiated product', [config]))
    return roles, extra


def _code_pattern_roles_check_abstract_factory(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    contract = next((name for name in inst['classes'] if 'factory' in name.lower()
                     and len(ctx.implementors(name)) >= 2), carrier['name'] if carrier else '')
    implementors = sorted(ctx.implementors(contract)) if contract else []
    creators = ctx.methods_named(carrier, r'^(create|make|build|new)[A-Z_(]?') if carrier else []
    family = _code_pattern_roles_syms(ctx, implementors) or ([_code_pattern_roles_method_sym(carrier, name) for name in creators]
                                          if len(creators) >= 2 else [])
    roles = [_code_pattern_roles_role('factory contract', 'a factory interface or base with two or more implementations',
                   _code_pattern_roles_syms(ctx, [contract])),
             _code_pattern_roles_role('product families', 'the family members — implementations or two factory methods', family)]
    return roles, []


def _code_pattern_roles_check_builder(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    steps = []
    if carrier:
        step = _code_pattern_roles_region_sym(carrier, re.compile(r'return\s+(?:\$this|self)\s*[;,)]'), 'fluent step')
        mutators = ctx.methods_named(carrier, r'^(with|set|add|and|use|to|when)[A-Z_]?')
        steps = _code_pattern_roles_one(step) or [_code_pattern_roles_method_sym(carrier, name) for name in mutators]
    terminal = ctx.methods_named(carrier, r'^(build|make|get_result|getResult|result)$') if carrier else []
    product = sorted(ctx.new_exprs(carrier)) if carrier else []
    roles = [_code_pattern_roles_role('builder', 'the class that assembles the product', [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('assembly steps', 'step methods that return the builder (fluent) or configure parts', steps),
             _code_pattern_roles_role('terminal assembly', 'a build/getResult method that materializes the product',
                   [_code_pattern_roles_method_sym(carrier, terminal[0])] if carrier and terminal else [],
                   required=False, drift='builder_without_terminal'),
             _code_pattern_roles_role('product', 'a product the builder instantiates', _code_pattern_roles_syms(ctx, product), required=False)]
    return roles, []


def _code_pattern_roles_check_prototype(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    clone = (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, CODE_PATTERN_ROLES_CLONE, 'clone')) if carrier else []) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'cloning'))
    return [_code_pattern_roles_role('prototype', 'the class created by copy', [_code_pattern_roles_sym(carrier)] if carrier else []),
            _code_pattern_roles_role('clone', 'a clone/copy hook or cloning call — the copy is the creation way', clone)], []


def _code_pattern_roles_check_singleton(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    guard = (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, CODE_PATTERN_ROLES_SINGLETON, 'single instance guard')) if carrier else []) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'module variable')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'one instance'))
    access = [_code_pattern_roles_method_sym(carrier, name) for name in
              (ctx.methods_named(carrier, r'^(get_instance|getInstance|instance|shared|sharedInstance)$')
               if carrier else [])] or \
        (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, CODE_PATTERN_ROLES_SINGLETON, 'static access')) if carrier else [])
    roles = [_code_pattern_roles_role('single instance', 'a static field, a module variable or a cache holds the one instance',
                   guard),
             _code_pattern_roles_role('global access', 'getInstance()/instance() or the module import reaches it', access,
                   required=False)]
    return roles, []


def _code_pattern_roles_check_adapter(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    contract = next((name for name in (carrier['parents'] if carrier else [])
                     if name in ctx.interfaces or ctx.contract(name)), '')
    deps = sorted(ctx.typed_deps(carrier)) if carrier else []
    roles = [_code_pattern_roles_role('adapter', 'the class that translates one interface into another',
                   [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('target contract', 'the interface the adapter implements',
                   [_code_pattern_roles_sym(_code_pattern_roles_cls(ctx, contract))] if contract in ctx.classes else [], required=False),
             _code_pattern_roles_role('adaptee', 'the wrapped foreign object (typed dependency, or the forwarding the cues saw)',
                   [_code_pattern_roles_dep_sym(carrier, dep) for dep in deps] or
                   _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'foreign type')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'forwarding')), required=False)]
    return roles, []


def _code_pattern_roles_check_bridge(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    contract = next((dep for dep in (sorted(ctx.typed_deps(carrier)) if carrier else [])
                     if len(ctx.implementors(dep)) >= 2), '') or \
        (inst['classes'][1] if len(inst['classes']) > 1 else '')
    implementors = sorted(ctx.implementors(contract)) if contract else []
    refined = sorted(ctx.implementors(carrier['name'])) if carrier else []
    roles = [_code_pattern_roles_role('abstraction', 'the side that refines and delegates to implementations',
                   [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('implementor contract', 'a side interface with two or more implementations',
                   _code_pattern_roles_syms(ctx, [contract])),
             _code_pattern_roles_role('implementations', 'the side classes the abstraction switches between',
                   _code_pattern_roles_syms(ctx, implementors) or _code_pattern_roles_syms(ctx, inst['classes'][1:]) or
                   _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'independent hierarchies'))),
             _code_pattern_roles_role('refined abstractions', 'subclasses refining the abstraction side',
                   _code_pattern_roles_syms(ctx, refined), required=False)]
    return roles, []


def _code_pattern_roles_check_composite(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    parts = sorted(ctx.implementors(carrier['name'])) if carrier else []
    children = ctx.methods_named(carrier, r'^(add|remove|child|children|get_children|getChildren|add_child)') \
        if carrier else []
    roles = [_code_pattern_roles_role('component', 'the tree base both leaves and composites share',
                   [_code_pattern_roles_sym(carrier)] if carrier else _code_pattern_roles_syms(ctx, inst['classes'][:1])),
             _code_pattern_roles_role('parts', 'leaves and composites under the shared base',
                   _code_pattern_roles_syms(ctx, parts) or _code_pattern_roles_syms(ctx, inst['classes'][1:]) or
                   _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'substitute each other'))),
             _code_pattern_roles_role('children', 'a method that adds or holds children',
                   [_code_pattern_roles_method_sym(carrier, name) for name in children] if carrier else [],
                   drift='composite_without_children')]
    return roles, []


def _code_pattern_roles_check_decorator(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    contract = _code_pattern_roles_contract_of(ctx, inst, carrier)
    wrapped = [_code_pattern_roles_dep_sym(cls, dep) for cls in _code_pattern_roles_classes(ctx, inst)
               for dep in sorted(ctx.typed_deps(cls)) if dep == contract]
    if not wrapped and contract in ctx.classes:
        wrapped = [_code_pattern_roles_sym(ctx.classes[contract])]
    config_wraps = ctx.config_refs(carrier['name'], 'decorator') if carrier else []
    if config_wraps and not wrapped:
        wraps = config_wraps[0].get('wraps') or 'decorates:'
        wrapped = [{'symbol': wraps, 'file': config_wraps[0]['file'], 'line': config_wraps[0]['line']}]
    roles = [_code_pattern_roles_role('wrapper', 'the class extending/decorating another', [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('contract', 'the interface both wrapper and wrapped implement',
                   _code_pattern_roles_syms(ctx, [contract]) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'same interface'))),
             _code_pattern_roles_role('wrapped instance', 'a dependency or `decorates:` reference to the wrapped one',
                   wrapped or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'wrapped')))]
    return roles, []


def _code_pattern_roles_check_facade(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    deps = sorted(ctx.typed_deps(carrier)) if carrier else []
    receivers = sorted(ctx.call_receivers(carrier) - {'self', 'static'}) if carrier else []
    roles = [_code_pattern_roles_role('facade', 'the one entry point over the subsystem', [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('subsystem', 'the collaborators the facade delegates to (typed dependencies)',
                   (([_code_pattern_roles_dep_sym(carrier, dep) for dep in deps] or
                     [{'symbol': name, 'file': carrier['file'], 'line': carrier['line']} for name in receivers])
                    if carrier else []) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'unites')))]
    return roles, []


def _code_pattern_roles_check_flyweight(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    pool = (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, CODE_PATTERN_ROLES_POOL, 'shared pool')) if carrier else []) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'shared instance')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'interning'))
    reuse = (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, re.compile(r'\[\s*\$\w+\s*\]|\w+\[\s*\w+\s*\]|\.get\(|setdefault'),
                               'reuse by key')) if carrier else []) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'interning')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'shared instance'))
    roles = [_code_pattern_roles_role('shared pool', 'a cache/pool where the shared state lives', pool),
             _code_pattern_roles_role('reuse by key', 'the same object comes back for the same key', reuse)]
    return roles, []


def _code_pattern_roles_check_proxy(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    contract = next((name for name in (carrier['parents'] if carrier else [])
                     if name in ctx.interfaces or ctx.contract(name)), '')
    deps = sorted(ctx.typed_deps(carrier)) if carrier else []
    roles = [_code_pattern_roles_role('proxy', 'the class standing in for another', [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('contract', 'the interface the proxy shares with its target',
                   _code_pattern_roles_syms(ctx, [contract]), required=False),
             _code_pattern_roles_role('target', 'the controlled dependency the proxy hands out',
                   [_code_pattern_roles_dep_sym(carrier, dep) for dep in deps] or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'holds target'))),
             _code_pattern_roles_role('lazy control', 'a null/lazy check around target creation',
                   (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, CODE_PATTERN_ROLES_LAZY, 'lazy control')) if carrier else []) or
                   _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'lazy initialization')),
                   required=False, drift='proxy_without_lazy')]
    return roles, []


def _code_pattern_roles_check_parameter_object(ctx, inst):
    """Parameter object: a small data carrier of related values, read by a consumer.

    The carrier bundles the values as fields or constructor parameters; a consumer — a class that
    holds it as a dependency or a function it is passed to — reads them from there. A carrier with
    no consumer at all is dead weight, so that missing consumer is the one drift this shape names.
    """
    carrier = _code_pattern_roles_carrier(ctx, inst)
    holders = sorted({holder['name'] for holder in _code_pattern_roles_holders(ctx, carrier['name'])}) if carrier else []
    roles = [_code_pattern_roles_role('fields', 'the related values the carrier bundles as fields or constructor parameters',
                   [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('consumer', 'a function or class that receives the object and reads its values',
                   _code_pattern_roles_syms(ctx, holders) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'parameter object')) or
                   _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'bundles')),
                   required=False, drift='parameter_object_without_consumer')]
    return roles, []


def _code_pattern_roles_check_registry(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    store = (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, re.compile(r'=\s*(?:\[\]|\{\})|ServiceLocator|service_locator|'
                                                  r'findTaggedServiceIds|tagged_iterator|tagged_selector'),
                             'keyed storage')) if carrier else []) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'constant')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'service locator')) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'entity storage'))
    lookup = [_code_pattern_roles_method_sym(carrier, name) for name in
              (ctx.methods_named(carrier, r'^(register|add|get|has|find|all|remove|unregister)')
               if carrier else [])] or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'tag keys')) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'registry by key')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'keys'))
    roles = [_code_pattern_roles_role('store', 'keyed storage — an array, dict or locator that keeps the entities', store),
             _code_pattern_roles_role('lookup', 'register/get/has — the entities are reached by name', lookup)]
    return roles, []


def _code_pattern_roles_check_chain(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    handlers = [cls for cls in _code_pattern_roles_classes(ctx, inst)
                if ctx.methods_named(cls, r'^(handle|process|execute|intercept)$')]
    passing = []
    for cls in _code_pattern_roles_classes(ctx, inst):
        sym = _code_pattern_roles_region_sym(cls, CODE_PATTERN_ROLES_PASSTHRU, 'passes to next')
        if sym:
            passing = [sym]
            break
    if not passing and len(inst['classes']) >= 2 and any(
            name_a in ctx.classes and name_b in ctx.classes and name_a != name_b and
            set(ctx.classes[name_a]['parents']) & set(ctx.classes[name_b]['parents'])
            for name_a in inst['classes'] for name_b in inst['classes']):
        passing = _code_pattern_roles_syms(ctx, inst['classes'][:2])
    if not passing:
        passing = _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'handlers of one contract')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'stack')) or \
            _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'sorted by priority'))
    roles = [_code_pattern_roles_role('handlers', 'classes with handle/process that receive the request',
                   [_code_pattern_roles_sym(cls) for cls in handlers] or [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('passing', 'the request travels on: a next reference, a stack call, or two+ handlers of one contract',
                   passing, drift='chain_without_passing')]
    return roles, []


def _code_pattern_roles_check_command(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    action = ctx.methods_named(carrier, r'^(execute|run|handle|__invoke)$') if carrier else []
    message = _code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, re.compile(r'__construct\s*\([^)]*\$|def __init__\(self, [a-z]'),
                               'message parameters')) if carrier else []
    sender = []
    for cls in sorted(ctx.classes.values(), key=lambda c: c['name']):
        if cls['name'] in inst['classes']:
            continue
        sym = _code_pattern_roles_region_sym(cls, CODE_PATTERN_ROLES_SENDER, 'sender')
        if sym:
            sender = [sym]
            break
    sender = sender or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'sender')) or \
        [_code_pattern_roles_method_sym(carrier, name) for name in
         (ctx.methods_named(carrier, r'^(publish|dispatch|send)$') if carrier else [])]
    roles = [_code_pattern_roles_role('action', 'the object whose execute/handle encapsulates the request',
                   [_code_pattern_roles_method_sym(carrier, action[0])] if action else [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('sender', 'something dispatches the command: an invoker, bus or publisher apart from the action',
                   sender or ([_code_pattern_roles_method_sym(carrier, name) for name in
                               (ctx.methods_named(carrier, r'^(publish|dispatch|send)$') if carrier else [])]
                              if carrier and action else []), drift='command_without_sender'),
             _code_pattern_roles_role('receiver', 'the receiver the command acts through (typed dependency)',
                   [_code_pattern_roles_dep_sym(carrier, dep) for dep in sorted(ctx.typed_deps(carrier))] if carrier else [],
                   required=False)]
    return roles, []


def _code_pattern_roles_check_interpreter(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    nodes = ctx.methods_named(carrier, r'^(interpret|evaluate|eval|parse)$') if carrier else []
    siblings = [name for name, other in sorted(ctx.classes.items())
                if carrier and name != carrier['name']
                and ctx.methods_named(other, r'^(interpret|evaluate|eval|parse)$')]
    tree = _code_pattern_roles_syms(ctx, sorted(siblings)[:6]) or \
        (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, re.compile(r'isinstance\(|switch\s*\(|match\s*\('), 'dispatch by type'))
         if carrier else [])
    roles = [_code_pattern_roles_role('node', 'a grammar node that interprets or evaluates itself',
                   [_code_pattern_roles_method_sym(carrier, nodes[0])] if nodes else [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('tree', 'sibling nodes or dispatch by type — the grammar has more than one node', tree)]
    return roles, []


def _code_pattern_roles_check_iterator(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    called = _code_pattern_roles_cue_has(inst, 'called from')
    cursor = [_code_pattern_roles_sym(carrier)] if carrier else (
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'generator')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'called from')) or
        ([{'symbol': inst['file'], 'file': inst['file'], 'line': inst['line']}] if called else []))
    producers = [cls for name, cls in sorted(ctx.classes.items())
                 if carrier and (carrier['name'] in ctx.new_exprs(cls) or carrier['name'] in ctx.typed_deps(cls))]
    roles = [_code_pattern_roles_role('cursor', 'the iteration cursor — next/iter or a generator',
                   cursor or [_code_pattern_roles_method_sym(carrier, name) for name in
                              (ctx.methods_named(carrier, r'^__iter__$|^__next__$|^next$|^items$|^keys$')
                               if carrier else [])]),
             _code_pattern_roles_role('aggregate', 'something produces or holds the cursor (a class, a call site)',
                   [_code_pattern_roles_sym(cls) for cls in producers[:4]] or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'called from')), required=False)]
    return roles, []


def _code_pattern_roles_check_mediator(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    colleagues = sorted((ctx.typed_deps(carrier) | ctx.call_receivers(carrier)) - {'self', 'static'}) \
        if carrier else []
    roles = [_code_pattern_roles_role('mediator', 'the coordinator that stands between colleagues',
                   [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('colleagues', 'two or more collaborators it calls itself',
                   [_code_pattern_roles_dep_sym(carrier, dep) for dep in colleagues])]
    return roles, []


def _code_pattern_roles_check_memento(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    getters = ctx.methods_named(carrier, r'^(get_state|getState|snapshot|save_state)$') if carrier else []
    setters = ctx.methods_named(carrier, r'^(set_state|setState|restore|load_state)$') if carrier else []
    transfer = [_code_pattern_roles_method_sym(carrier, getters[0])] if getters else []
    transfer += [_code_pattern_roles_method_sym(carrier, setters[0])] if setters else []
    roles = [_code_pattern_roles_role('snapshot', 'a class carrying the state that can be handed out',
                   [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('transfer', 'both halves: a getter that captures and a setter that restores the state',
                   transfer or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'state snapshot')))]
    return roles, []


def _code_pattern_roles_check_observer(ctx, inst):
    classes = _code_pattern_roles_classes(ctx, inst)
    own = {cls['name'] for cls in classes}
    subscribe = []
    for cls in classes:
        subscribe = _code_pattern_roles_one(_code_pattern_roles_region_sym(cls, CODE_PATTERN_ROLES_SUBSCRIBE, 'subscription'))
        if subscribe:
            break
    subscribe = subscribe or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'subscription')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'listener:')) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'subscriber')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'subscribers'))
    notify = []
    for cls in classes:
        notify = _code_pattern_roles_one(_code_pattern_roles_region_sym(cls, CODE_PATTERN_ROLES_NOTIFY, 'notification'))
        if notify:
            break
    notify = notify or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'notification')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'broadcasts'))
    # The subject: a class of the instance that both registers and notifies, or one elsewhere in the tree.
    subjects = [cls for cls in classes
                if CODE_PATTERN_ROLES_SUBSCRIBE.search(cls['region']) and CODE_PATTERN_ROLES_NOTIFY.search(cls['region'])] or \
        [cls for name, cls in sorted(ctx.classes.items())
         if name not in own and CODE_PATTERN_ROLES_SUBSCRIBE.search(cls['region']) and CODE_PATTERN_ROLES_NOTIFY.search(cls['region'])]
    listeners = [cls for name, cls in sorted(ctx.classes.items()) if name not in own and
                 cls['name'].lower().endswith(('listener', 'subscriber', 'observer'))]
    unsubscribe = []
    for cls in classes + subjects:
        unsubscribe = _code_pattern_roles_one(_code_pattern_roles_region_sym(cls, CODE_PATTERN_ROLES_UNSUBSCRIBE, 'unsubscribe'))
        if unsubscribe:
            break
    roles = [_code_pattern_roles_role('subscription', 'listeners are registered: subscribe/addEventListener/tags', subscribe),
             _code_pattern_roles_role('notification', 'the event goes out: notify/emit/dispatch', notify),
             _code_pattern_roles_role('subject', 'the class listeners attach to (or the dispatcher that plays its part)',
                   [_code_pattern_roles_sym(cls) for cls in subjects[:3]] or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'broadcasts')),
                   required=False, drift='observer_without_subject'),
             _code_pattern_roles_role('listeners', 'classes that react to the event',
                   [_code_pattern_roles_sym(cls) for cls in listeners[:6]] or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'subscribers')), required=False),
             _code_pattern_roles_role('unsubscribe', 'a way to detach: unsubscribe/detach/removeListener', unsubscribe,
                   required=False, drift='observer_without_unsubscribe')]
    return roles, []


def _code_pattern_roles_check_state(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    contract = next((parent for parent in (carrier['parents'] if carrier else [])
                     if len(ctx.implementors(parent)) >= 2), '')
    implementors = sorted(ctx.implementors(contract)) if contract else []
    named_states = [name for name, cls in sorted(ctx.classes.items())
                    if cls['name'].lower().endswith('state') and (not carrier or name != carrier['name'])]
    enum_cases = bool(re.search(r'enum\s+\w+|[Cc]ase\s+\w+\s*=', carrier['region'])) if carrier else False
    states_symbols = _code_pattern_roles_syms(ctx, implementors) or _code_pattern_roles_syms(ctx, named_states[:6]) or \
        ([{'symbol': 'enum cases', 'file': carrier['file'], 'line': carrier['line']}] if enum_cases else []) or \
        [_code_pattern_roles_sym(carrier)] if carrier else []
    transitions = ctx.methods_named(carrier, r'^(set_state|setState|transition|changeState|next|allow|can)$') \
        if carrier else []
    trans_symbols = [_code_pattern_roles_method_sym(carrier, name) for name in transitions] or \
        (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, re.compile(r'transition|allowed'), 'transitions'))
         if carrier and re.search(r'transition|allowed', carrier['region']) else [])
    holders = _code_pattern_roles_holders(ctx, contract) if contract else []
    roles = [_code_pattern_roles_role('states', 'the interchangeable states — implementations of one state contract or enum cases',
                   states_symbols),
             _code_pattern_roles_role('transitions', 'setState/transition, or allowed transitions on the enum', trans_symbols),
             _code_pattern_roles_role('context', 'the owner whose state switches (holds the state contract or calls setState)',
                   [_code_pattern_roles_sym(cls) for cls in holders[:4]] or
                   ([_code_pattern_roles_dep_sym(carrier, dep) for dep in sorted(ctx.typed_deps(carrier))][:2] if carrier else []),
                   required=False)]
    return roles, []


def _code_pattern_roles_check_strategy(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    held = [name for name in inst['classes'][1:] if len(ctx.implementors(name)) >= 2]
    contract = (held[0] if held else
                next((parent for parent in (carrier['parents'] if carrier else [])
                      if len(ctx.implementors(parent)) >= 2), '') or _code_pattern_roles_contract_of(ctx, inst, carrier))
    implementors = sorted(ctx.implementors(contract)) if contract else []
    contexts = _code_pattern_roles_holders(ctx, contract) if contract else []
    if not contexts and contract:
        if inst['id'] == 'strategy_via_tagged_services' or _code_pattern_roles_cue_has(inst, 'tag key'):
            contexts = [_code_pattern_roles_sym(carrier)] if carrier else []
        else:
            contexts = [cls for cls in _code_pattern_roles_classes(ctx, inst)
                        if cls['name'] not in implementors and CODE_PATTERN_ROLES_NOTIFY.search(cls['region'])][:2]
    roles = [_code_pattern_roles_role('contract', 'the interchangeable-algorithm interface',
                   _code_pattern_roles_syms(ctx, [contract]) or ([{'symbol': contract, 'file': inst['file'], 'line': inst['line']}]
                                              if contract else [])),
             _code_pattern_roles_role('implementations', 'two or more implementations the context switches between',
                   _code_pattern_roles_syms(ctx, implementors) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'framework contract'))),
             _code_pattern_roles_role('context', 'the class that holds the contract as its collaborator',
                   [_code_pattern_roles_sym(cls) for cls in contexts[:4]], drift='strategy_without_context')]
    return roles, []


def _code_pattern_roles_check_template_method(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    base = ctx.classes.get(inst['classes'][0]) if inst['classes'] else None
    parent_call = _code_pattern_roles_region_sym(carrier, re.compile(r'parent::(?!__construct\b)\w+\s*\('), 'skeleton call') \
        if carrier else None
    descendants = sorted(ctx.implementors(base['name'])) if base else []
    base_symbol = [_code_pattern_roles_sym(base)] if base else []
    if parent_call and carrier:
        # The `parent::` dialect: the carrier completes the skeleton of a base — the base may live in the tree.
        ancestors = [name for name in carrier['parents'] if name in ctx.classes]
        if ancestors:
            base_symbol = [_code_pattern_roles_sym(ctx.classes[ancestors[0]])]
            descendants = sorted(ancestors)
        else:
            descendants = [carrier['name']]
    skeleton = _code_pattern_roles_one(_code_pattern_roles_region_sym(base or carrier, CODE_PATTERN_ROLES_ABSTRACT_HOOK, 'abstract hooks')
                    if (base or carrier) else None) or ([parent_call] if parent_call else []) or base_symbol
    roles = [_code_pattern_roles_role('base', 'the class carrying the fixed skeleton of steps', base_symbol),
             _code_pattern_roles_role('skeleton', 'the algorithm that calls the hooks (abstract steps or `parent::` into it)',
                   skeleton),
             _code_pattern_roles_role('descendants', 'classes that complete the skeleton steps',
                   (_code_pattern_roles_syms(ctx, descendants) or
                    [{'symbol': name, 'file': inst['file'], 'line': inst['line']}
                     for name in descendants if name not in ctx.classes][:6]))]
    return roles, []


def _code_pattern_roles_check_visitor(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    elements = [cls for name, cls in sorted(ctx.classes.items()) if ctx.methods_named(cls, r'^accept')]
    visitors = [cls for cls in _code_pattern_roles_classes(ctx, inst) if ctx.methods_named(cls, r'^visit')] or \
        [cls for name, cls in sorted(ctx.classes.items()) if ctx.methods_named(cls, r'^visit')]
    dispatch = []
    for cls in elements:
        dispatch = _code_pattern_roles_one(_code_pattern_roles_region_sym(cls, re.compile(r'->\s*visit\w*\s*\(|\.visit\w*\(|visitor\.\w+\('),
                                      'double dispatch'))
        if dispatch:
            break
    roles = [_code_pattern_roles_role('elements', 'classes with accept(visitor) — the visited side',
                   [_code_pattern_roles_sym(cls) for cls in elements[:6]]),
             _code_pattern_roles_role('operation', 'the visitor class with visit_* methods per element',
                   [_code_pattern_roles_sym(cls) for cls in visitors[:6]]),
             _code_pattern_roles_role('double dispatch', 'accept calls back into the visitor', dispatch, required=False)]
    return roles, []


def _code_pattern_roles_check_repository(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    crud = ctx.methods_named(carrier, r'^(save|persist|find|get|all|add|remove|delete|update|flush|query|count)$') \
        if carrier else []
    entity = ''
    if carrier:
        for suffix in ('Repository', 'Repo', 'Table'):
            if carrier['name'].endswith(suffix):
                entity = carrier['name'][:-len(suffix)]
                break
    deps = sorted(ctx.typed_deps(carrier)) if carrier else []
    entity_symbols = _code_pattern_roles_syms(ctx, [entity]) if entity else \
        [{'symbol': dep, 'file': carrier['file'], 'line': carrier['line']}
         for dep in deps if dep.lower() not in ('array', 'dict', 'object')] if carrier else []
    contract = next((name for name in (carrier['parents'] if carrier else [])
                     if name in ctx.interfaces or ctx.contract(name)), '')
    roles = [_code_pattern_roles_role('repository', 'the class between the domain and the store',
                   [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('storage access', 'save/find/delete — the store is reached through it',
                   ([_code_pattern_roles_method_sym(carrier, name) for name in crud[:4]] if crud else
                    _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'CRUD set')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'orm repository base')))
                   if carrier else []),
             _code_pattern_roles_role('entity', 'the thing stored (a type the methods speak of)', entity_symbols, required=False),
             _code_pattern_roles_role('contract', 'the repository interface an application layer can replace',
                   _code_pattern_roles_syms(ctx, [contract]) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'framework contract')), required=False)]
    return roles, []


def _code_pattern_roles_check_service_layer(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    api = [_code_pattern_roles_method_sym(carrier, name) for name in carrier['method_names'][:6]] if carrier else \
        ([{'symbol': name, 'file': inst['file'], 'line': inst['line']} for name in inst['funcs'][:6]] or
         [{'symbol': _code_pattern_roles_symbol(inst), 'file': inst['file'], 'line': inst['line']}])
    deps = sorted(ctx.typed_deps(carrier)) if carrier else []
    collaborators = [_code_pattern_roles_dep_sym(carrier, dep) for dep in deps] if len(deps) >= 2 else \
        (([] if carrier else _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'return data')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'coordinates'))))
    roles = [_code_pattern_roles_role('api', 'the service functions or methods the outside calls', api),
             _code_pattern_roles_role('collaborators', 'the work is shared: two typed dependencies (or data operations at module level)',
                   collaborators, drift='service_layer_without_collaborators')]
    return roles, []


def _code_pattern_roles_check_data_mapper(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    pair = (ctx.methods_named(carrier, r'^(from|to|map|hydrate)[A-Z_(]') or
            ctx.methods_named(carrier, r'row|entity|domain|record|model|data')) if carrier else []
    roles = [_code_pattern_roles_role('mapper', 'the class moving data between shapes', [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('conversion', 'from_*/to_* — both halves of the translation',
                   [_code_pattern_roles_method_sym(carrier, name) for name in pair[:4]] if pair else
                   _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'paired conversions')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'mapping rows')))]
    return roles, []


def _code_pattern_roles_check_active_record(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    persistence = ctx.methods_named(carrier, r'^(save|persist|insert|update|delete|destroy)$') if carrier else []
    roles = [_code_pattern_roles_role('record', 'the domain object that stores itself', [_code_pattern_roles_sym(carrier)] if carrier else []),
             _code_pattern_roles_role('storage access', 'save/delete — the object reaches the store itself',
                   ([_code_pattern_roles_method_sym(carrier, name) for name in persistence] if persistence else
                    _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'model itself')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'orm base')))
                   if carrier else [])]
    return roles, []


def _code_pattern_roles_check_unit_of_work(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    tracking = ctx.methods_named(carrier, r'^(register_new|register_clean|register_dirty|register_removed|'
                                          r'commit|rollback|__enter__|track)$') if carrier else []
    commit = ctx.methods_named(carrier, r'^(commit|flush|rollback)$') if carrier else []
    roles = [_code_pattern_roles_role('registry of changes', 'new/dirty/removed objects are tracked before they go out',
                   ([_code_pattern_roles_method_sym(carrier, name) for name in tracking] if tracking else
                    _code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, re.compile(r'__enter__|__exit__|ContextDecorator'),
                                     'change scope')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'work boundary')))
                   if carrier else []),
             _code_pattern_roles_role('commit', 'commit/flush — tracked changes go to the store as one unit',
                   ([_code_pattern_roles_method_sym(carrier, name) for name in commit] if commit else
                    _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'atomically'))) if carrier else [])]
    return roles, []


def _code_pattern_roles_check_front_controller(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    entry = [_code_pattern_roles_method_sym(carrier, name)
             for name in (ctx.methods_named(carrier, r'^(main|dispatch|run|boot|handle|index|__main__)$')
                          if carrier else [])] or \
        [{'symbol': name, 'file': inst['file'], 'line': inst['line']}
         for name in inst['funcs'] if name in ('main', 'cli', 'run')][:1] or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'single entry')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'entry point')) or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'cli entry')) or ([_code_pattern_roles_sym(carrier)] if carrier else [])
    routing = [_code_pattern_roles_method_sym(carrier, name)
               for name in (ctx.methods_named(carrier, r'^(dispatch|route|run|execute|main)$')
                            if carrier else [])] or \
        _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'routing')) or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'argparse')) or \
        (_code_pattern_roles_one(_code_pattern_roles_region_sym(carrier, CODE_PATTERN_ROLES_CLI_PARSE, 'request parsing')) if carrier else []) or \
        ([{'symbol': 'argument parsing', 'file': inst['file'], 'line': inst['line']}]
         if _code_pattern_roles_cue_has(inst, 'argument parsing') else [])
    controllers = [cls for name, cls in sorted(ctx.classes.items()) if name.lower().endswith('controller')]
    roles = [_code_pattern_roles_role('entry', 'the single point every request comes through', entry),
             _code_pattern_roles_role('routing', 'the request is parsed and sent on (dispatch, routes, or CLI arguments)', routing,
                   drift='front_controller_without_routing'),
             _code_pattern_roles_role('controllers', 'the front the controller dispatches to',
                   [_code_pattern_roles_sym(cls) for cls in controllers[:6]], required=False)]
    return roles, []


def _code_pattern_roles_check_mvc(ctx, inst):
    controllers = [cls for name, cls in sorted(ctx.classes.items()) if name.lower().endswith('controller')]
    models = [cls for name, cls in sorted(ctx.classes.items())
              if ctx.methods_named(cls, r'^(save|validate|hydrate|to_array|toArray)$')
              and not name.lower().endswith(('controller', 'repository', 'mapper'))]
    views = [path for path in ctx.facts.get('paths') or [] if path.endswith(('.twig', '.html', '.phtml', '.vue'))]
    models_open = _code_pattern_roles_cue_has(inst, 'models:') and 'domain without' in ' '.join(
        cue['text'] for cue in inst['evidence']).lower()
    roles = [_code_pattern_roles_role('controller', 'classes that take the request and pick the answer',
                   [_code_pattern_roles_sym(cls) for cls in controllers[:6]] or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'controllers:'))),
             _code_pattern_roles_role('model', 'domain classes with behavior (save/validate), not rows',
                   [_code_pattern_roles_sym(cls) for cls in models[:6]] or
                   (_code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'models:')) if _code_pattern_roles_cue_has(inst, 'models:') and not models_open else []),
                   drift='mvc_without_models'),
             _code_pattern_roles_role('view', 'templates the controllers render',
                   [{'symbol': 'templates', 'file': views[0], 'line': 1}] if views else [], required=False)]
    return roles, []


def _code_pattern_roles_check_dependency_injection(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    typed = sorted(ctx.typed_deps(carrier)) if carrier else []
    injected = [cls for cls in ctx.classes.values() if ctx.typed_deps(cls)]
    container = []
    for cls in sorted(ctx.classes.values(), key=lambda c: c['name']):
        container = _code_pattern_roles_one(_code_pattern_roles_region_sym(cls, CODE_PATTERN_ROLES_CONTAINER_MARKER, 'container wiring'))
        if container:
            break
    container = container or _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'container markers')) or \
        ([{'symbol': 'container config', 'file': ctx.configs[0]['file'], 'line': ctx.configs[0]['line']}]
         if ctx.configs else [])
    typed_symbols = [_code_pattern_roles_dep_sym(carrier, dep) for dep in typed] or \
        ([{'symbol': f'{len(injected)} classes with typed constructors', 'file': inst['file'],
           'line': inst['line']}] if injected else [])
    roles = [_code_pattern_roles_role('typed constructors', 'collaborators arrive through typed constructor parameters',
                   typed_symbols),
             _code_pattern_roles_role('container', 'who assembles the graph: container config, autowiring or a locator', container,
                   drift='dependency_injection_without_container')]
    return roles, []


def _code_pattern_roles_check_specification(ctx, inst):
    carrier = _code_pattern_roles_carrier(ctx, inst)
    predicate = ctx.methods_named(carrier, r'^(is_satisfied_by|isSatisfiedBy|satisfies|matches|is_met|isMet|check)$') \
        if carrier else []
    composition = ctx.methods_named(carrier, r'^(and_|or_|not_|all_of|any_of|__and__|__or__|__invert__|'
                                             r'andX|orX|notX)$') if carrier else []
    holders = [cls for name, cls in sorted(ctx.classes.items())
               if inst['classes'] and inst['classes'][0] in ctx.typed_deps(cls)] if carrier else []
    roles = [_code_pattern_roles_role('predicate', 'the rule answers yes/no about a candidate',
                   [_code_pattern_roles_method_sym(carrier, predicate[0])] if predicate else
                   [_code_pattern_roles_sym(carrier)] if carrier else _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'boolean predicate'))),
             _code_pattern_roles_role('composition', 'rules combine: and/or/not (or combinators)',
                   ([_code_pattern_roles_method_sym(carrier, name) for name in composition] if composition else
                    _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'combination'))) if carrier else
                   _code_pattern_roles_one(_code_pattern_roles_cue_sym(inst, 'combination'))),
             _code_pattern_roles_role('candidate', 'the code that applies the rule (holds the specification)',
                   [_code_pattern_roles_sym(cls) for cls in holders[:4]], required=False)]
    return roles, []


CODE_PATTERN_ROLES_SHAPE_CHECKS.update({
    'factory_method': _code_pattern_roles_check_factory, 'abstract_factory': _code_pattern_roles_check_abstract_factory,
    'builder': _code_pattern_roles_check_builder, 'prototype': _code_pattern_roles_check_prototype, 'singleton': _code_pattern_roles_check_singleton,
    'adapter': _code_pattern_roles_check_adapter, 'bridge': _code_pattern_roles_check_bridge, 'composite': _code_pattern_roles_check_composite,
    'decorator': _code_pattern_roles_check_decorator, 'facade': _code_pattern_roles_check_facade, 'flyweight': _code_pattern_roles_check_flyweight,
    'proxy': _code_pattern_roles_check_proxy, 'parameter_object': _code_pattern_roles_check_parameter_object, 'registry': _code_pattern_roles_check_registry,
    'chain_of_responsibility': _code_pattern_roles_check_chain, 'pipeline_middleware': _code_pattern_roles_check_chain,
    'command': _code_pattern_roles_check_command, 'interpreter': _code_pattern_roles_check_interpreter, 'iterator': _code_pattern_roles_check_iterator,
    'mediator': _code_pattern_roles_check_mediator, 'memento': _code_pattern_roles_check_memento, 'observer': _code_pattern_roles_check_observer,
    'event_dispatcher': _code_pattern_roles_check_observer, 'state': _code_pattern_roles_check_state, 'strategy': _code_pattern_roles_check_strategy,
    'template_method': _code_pattern_roles_check_template_method, 'visitor': _code_pattern_roles_check_visitor,
    'repository': _code_pattern_roles_check_repository, 'service_layer': _code_pattern_roles_check_service_layer,
    'data_mapper': _code_pattern_roles_check_data_mapper, 'active_record': _code_pattern_roles_check_active_record,
    'unit_of_work': _code_pattern_roles_check_unit_of_work, 'front_controller': _code_pattern_roles_check_front_controller,
    'mvc': _code_pattern_roles_check_mvc, 'dependency_injection': _code_pattern_roles_check_dependency_injection,
    'specification': _code_pattern_roles_check_specification,
})
