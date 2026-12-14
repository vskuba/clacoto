"""
Pattern composition flowchart: Mermaid for the instance card of the `code_pattern` report.

A detector instance (`code_pattern_detect`) is a list of classes and evidence; by class names a person
does not see **who is who**. The schema draws exactly that: `flowchart LR` with a node per class, a subtitle
"role: …" inside the node and edges with the link meaning — the context holds the contract, the contract is implemented
by implementations, the factory creates the product, the chain goes "next". Roles come from parsing:
carrier — the first class of the instance, contract — a class with the `Interface` suffix or with ≥2 implementations,
implementations — descendants of the contract from parse facts (lineage from `implements`, as the caller passes it).

Link kinds are fixed per pattern (see `CODE_PATTERN_RENDER_FAMILY` and thresholds below); for a kind without
a special map — a common breakdown: instance classes in evidence order, role "member".

`<pre class="mermaid">` on the page is drawn by the browser; static block rendering — in the tree JS
(`code_map_render_tree`), node colors — the same CSS variables of both themes as code_map schemas.
"""
from collections import OrderedDict

# Directive per schema: htmlLabels — so `<br/>` in a node label becomes a second line (with
# `securityLevel:'strict'` html labels are off globally, the per-schema directive brings them back).
CODE_PATTERN_RENDER_INIT = '%%{init: {"flowchart": {"htmlLabels": true}, "themeVariables": {"fontSize": "13px"}}}%%'

# Node roles in words (subtitle in the label) and their colors: classes `pctx/pcontract/pimpl/ppart`
# match the code_map palette (entry/cond/fn/ext), the JS recolor takes the same CSS variables.
CODE_PATTERN_RENDER_ROLES = {'context': 'context', 'contract': 'contract', 'impl': 'implementations',
                             'factory': 'factory', 'product': 'product', 'builder': 'builder',
                             'class': 'class', 'instance': 'instance', 'subject': 'publisher',
                             'listener': 'listener', 'handler': 'handler', 'wrapper': 'wrapper',
                             'target': 'source', 'repo': 'repository', 'entity': 'entity',
                             'base': 'base class', 'override': 'descendant', 'member': 'member',
                             'command': 'command', 'registry': 'registry'}
_CODE_PATTERN_RENDER_CLASS_OF = {}
for _role, _cls in (('context', 'pctx'), ('factory', 'pctx'), ('builder', 'pctx'), ('wrapper', 'pctx'),
                    ('subject', 'pctx'), ('base', 'pctx'), ('class', 'pctx'), ('repo', 'pctx'),
                    ('contract', 'pcontract'), ('product', 'pcontract'), ('target', 'pcontract'),
                    ('entity', 'pcontract'), ('impl', 'pimpl'), ('override', 'pimpl'),
                    ('listener', 'pimpl'), ('handler', 'pimpl'), ('instance', 'ppart'),
                    ('member', 'ppart'), ('command', 'pctx'), ('registry', 'pctx')):
    _CODE_PATTERN_RENDER_CLASS_OF[_role] = _cls
CODE_PATTERN_RENDER_CLASSES = ('  classDef pctx fill:#e8f0fc,stroke:#1f5fbf,color:#0d2a55,stroke-width:2px\n'
                               '  classDef pcontract fill:#fff8e1,stroke:#9a6700,color:#3d2a00\n'
                               '  classDef pimpl fill:#f6f7f9,stroke:#5a6573,color:#17202b\n'
                               '  classDef ppart fill:#eef7ee,stroke:#2e7d32,color:#123d14\n')

# Pattern → carrier role: carrier --edge--> contract (+ dashed "implementations" to descendants).
CODE_PATTERN_RENDER_FAMILY = {'strategy': 'context', 'strategy_via_tagged_services': 'context',
                              'factory_method': 'factory', 'abstract_factory': 'factory',
                              'factory_via_di_container': 'factory', 'builder': 'builder',
                              'builder_via_fluent_setters': 'builder', 'decorator': 'wrapper',
                              'decorator_via_decoration': 'wrapper', 'proxy': 'wrapper',
                              'proxy_via_lazy_wrapper': 'wrapper', 'adapter': 'wrapper',
                              'adapter_via_wrappers': 'wrapper', 'bridge': 'wrapper',
                              'bridge_via_split': 'wrapper', 'observer': 'subject',
                              'observer_via_listeners': 'subject', 'event_dispatcher': 'subject',
                              'mediator': 'subject', 'mediator_via_bus': 'subject'}
# Kind without a contract: the second class — who it is (the wrapper adapts the source, the publisher wakes listeners).
_CODE_PATTERN_RENDER_OTHER_ROLE = {'wrapper': 'target', 'subject': 'listener', 'factory': 'product',
                                   'builder': 'product', 'context': 'member'}
# Main edge label by carrier role; for adapter/decorator — by id, for strategy — from evidence.
_CODE_PATTERN_RENDER_EDGE = {'context': 'holds', 'factory': 'creates', 'builder': 'assembles',
                             'subject': 'notifies', 'wrapper': 'wraps'}
_CODE_PATTERN_RENDER_EDGE_BY_ID = {'adapter': 'adapts', 'adapter_via_wrappers': 'adapts',
                                   'bridge': 'adapts', 'bridge_via_split': 'adapts',
                                   'proxy': 'wraps', 'proxy_via_lazy_wrapper': 'wraps'}
_CODE_PATTERN_RENDER_SINGLETON = ('singleton', 'singleton_via_static_instance')
_CODE_PATTERN_RENDER_CHAIN = ('chain_of_responsibility', 'pipeline_middleware', 'cor_via_middleware_stack')
_CODE_PATTERN_RENDER_TEMPLATE = ('template_method', 'template_method_via_abstract_base')
# What a lone class of a mapless kind is — a role key, so the node is not always called "member".
_CODE_PATTERN_RENDER_SINGLE_ROLE = {'command': 'command', 'command_via_handlers': 'command',
                                    'registry': 'registry'}


def code_pattern_render_diagram(instance: dict, facts: dict = None) -> str:
    """
    Draw the pattern instance composition as Mermaid text (`flowchart LR`): a node per class,
    subtitle "role: …", edges with meaning (holds/creates/implementations/next …).

    Search: pattern flowchart; draw a pattern; instance diagram; mermaid patterns;
    diagram of pattern; pattern composition.

    Args:
        instance: a `code_pattern_detect` instance (id, classes, evidence, name_ru).
        facts: parse facts with the `classes` field {name: [ancestors]} — by them the contract
            implementations are visible; empty — a schema without implementation nodes (what could be attributed to the instance only).

    Returns:
        Schema text (`flowchart LR` …), an empty string if there is nothing to draw.
    """
    classes = [name for name in dict.fromkeys(instance.get('classes') or []) if name]
    if not classes:
        return ''
    parents = (facts or {}).get('classes') or {}

    def impls(base: str) -> list:
        return sorted(name for name, ps in parents.items() if base in (ps or ()) and name not in classes)

    nodes: 'OrderedDict' = OrderedDict()
    edges = []

    def node(name: str, role: str):
        if name not in nodes:
            nodes[name] = role
        return name

    pid = instance.get('id', '')
    cues = instance.get('evidence') or []
    contract = next((name for name in classes
                     if name.endswith('Interface') or len(impls(name)) >= 2), '')
    if pid in CODE_PATTERN_RENDER_FAMILY:
        carrier_role = CODE_PATTERN_RENDER_FAMILY[pid]
        rest = [name for name in classes if name != contract]
        if contract:
            carrier = node(rest[0] if rest else classes[0], carrier_role)
            node(contract, 'contract')
            base_label = _CODE_PATTERN_RENDER_EDGE_BY_ID.get(pid, _CODE_PATTERN_RENDER_EDGE[carrier_role])
            label = (_code_pattern_render_cue_label(cues, instance, base_label)
                     if carrier_role == 'context' else base_label)
            edges.append((carrier, contract, '', label))
            for name in impls(contract):
                node(name, 'listener' if carrier_role == 'subject' else 'impl')
                edges.append((contract, name, 'dashed', 'listeners' if carrier_role == 'subject' else 'implementations'))
            for name in rest[1:]:
                node(name, 'member')
        elif len(classes) > 1:
            carrier = node(classes[0], carrier_role)
            for name in classes[1:]:
                node(name, _CODE_PATTERN_RENDER_OTHER_ROLE[carrier_role])
                edges.append((carrier, name, '', _CODE_PATTERN_RENDER_EDGE.get(carrier_role, '')))
        elif pid == 'observer_via_listeners':
            node(classes[0], 'listener')
        else:
            node(classes[0], carrier_role)
    elif pid in _CODE_PATTERN_RENDER_SINGLETON:
        node(classes[0], 'class')
        inst = f'{classes[0]}::instance'
        node(inst, 'instance')
        edges.append((classes[0], inst, '', 'single instance'))
    elif pid in _CODE_PATTERN_RENDER_CHAIN:
        for name in classes:
            node(name, 'handler')
        edges += [(a, b, '', 'next') for a, b in zip(classes, classes[1:])]
    elif pid in _CODE_PATTERN_RENDER_TEMPLATE:
        base = node(classes[0], 'base')
        for name in impls(classes[0]) or [c for c in classes[1:]]:
            node(name, 'override')
            edges.append((base, name, '', 'template'))
    elif pid == 'repository':
        repo = node(classes[0], 'repo')
        entity = classes[1] if len(classes) > 1 else \
            classes[0][:-len('Repository')] if classes[0].endswith('Repository') else ''
        if entity and entity != classes[0]:
            node(entity, 'entity')
            edges.append((repo, entity, '', 'reads/writes'))
    else:
        for name in classes:
            node(name, _CODE_PATTERN_RENDER_SINGLE_ROLE.get(pid, 'member') if len(classes) == 1 else 'member')
        for index, (a, b) in enumerate(zip(classes, classes[1:])):
            cue = cues[index] if index < len(cues) else {}
            edges.append((a, b, '', _code_pattern_render_cue_label([cue], instance, '')))

    ids = {name: f'n{index}' for index, name in enumerate(nodes)}
    lines = [CODE_PATTERN_RENDER_INIT, 'flowchart LR']
    for name, role in nodes.items():
        lines.append(f'  {ids[name]}["{_code_pattern_render_label(name)}<br/>role: {CODE_PATTERN_RENDER_ROLES[role]}"]')
    for src, dst, style, label in _code_pattern_render_unique(edges):
        text = _code_pattern_render_label(label)
        if style == 'dashed':
            arrow = f'-.{text}.->' if text and ' ' not in text else f'- "{text}" .->'
        else:
            arrow = f'-- "{text}" -->' if text else '-->'
        lines.append(f'  {ids[src]} {arrow} {ids[dst]}')
    lines.append(CODE_PATTERN_RENDER_CLASSES.rstrip('\n'))
    for name, role in nodes.items():
        lines.append(f'  class {ids[name]} {_CODE_PATTERN_RENDER_CLASS_OF[role]}')
    return '\n'.join(lines) + '\n'


def _code_pattern_render_cue_label(cues: list, instance: dict, default: str) -> str:
    """Edge label from evidence: the first structural cue without proper names, without the pattern word.

    "strategy injected via constructor — the algorithm changes at the input" → "injected via constructor":
    the first part before " — " is taken, or the whole if it has no capitals (class names are not a label),
    and the first word is removed when it is the pattern name.
    """
    head_word = (instance.get('name_ru', '').split() or [''])[0].lower()
    for cue in cues:
        head = cue.get('text', '').split(' — ')[0].split('(')[0].strip()
        words = head.split()
        if len(words) >= 2 and all(not word[:1].isupper() for word in words):
            if words[0].lower() == head_word:
                words = words[1:]
            return ' '.join(words)[:56]
    return default


def _code_pattern_render_unique(edges: list) -> list:
    """Edges without repeats (the "carrier → contract" pattern could land twice from different branches)."""
    seen, rows = set(), []
    for edge in edges:
        if edge[0] == edge[1] or edge[:2] in seen:
            continue
        seen.add(edge[:2])
        rows.append(edge)
    return rows


def _code_pattern_render_label(text: str) -> str:
    """Label for Mermaid: without characters breaking the syntax (`"`, `|`, `[`, `<`, `>` except br)."""
    for char in ('"', '|', '[', ']', '<', '>', '{', '}', '('):
        text = text.replace(char, ' ')
    return ' '.join(text.split())
