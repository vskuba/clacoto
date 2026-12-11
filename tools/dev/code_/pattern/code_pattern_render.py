"""
Блок-схема состава паттерна: Mermaid для карточки инстанса отчёта `code_pattern`.

Инстанс детектора (`code_pattern_detect`) — это список классов и улик; человек по именам классов
не видит, **кто кем является**. Схема это и рисует: `flowchart LR` с узлом на класс, подзаголовком
«роль: …» внутри узла и рёбрами со смыслом связи — контекст держит контракт, контракт реализован
реализациями, фабрика создаёт продукт, цепочка идёт «следующий». Роли берутся из разбора:
носитель — первый класс инстанса, контракт — класс с суффиксом `Interface` или с ≥2 реализациями,
реализации — потомки контракта из фактов разбора (род с `implements`, какой передаёт вызывающий).

Виды связей фиксированы на паттерн (см. `CODE_PATTERN_RENDER_FAMILY` и пороги ниже); для вида без
особой карты — общая разборка: классы инстанса по порядку улик, роль «участник».

`<pre class="mermaid">` на странице рисует браузер; рендер статичных блоков — в JS дерева
(`code_map_render_tree`), цвета узлов — те же CSS-переменные обеих тем, что и у схем code_map.
"""
from collections import OrderedDict

# Директива на схему: htmlLabels — чтобы `<br/>` в подписи узла стал второй строкой (при
# `securityLevel:'strict'` глобально html-подписи выключены, директива на схему их возвращает).
CODE_PATTERN_RENDER_INIT = '%%{init: {"flowchart": {"htmlLabels": true}, "themeVariables": {"fontSize": "13px"}}}%%'

# Роли узлов словами (подзаголовок в подписи) и их цвета: классы `pctx/pcontract/pimpl/ppart`
# совпадают с палитрой code_map (entry/cond/fn/ext), JS-перекраска берёт те же CSS-переменные.
CODE_PATTERN_RENDER_ROLES = {'context': 'контекст', 'contract': 'контракт', 'impl': 'реализации',
                             'factory': 'фабрика', 'product': 'продукт', 'builder': 'строитель',
                             'class': 'класс', 'instance': 'экземпляр', 'subject': 'издатель',
                             'listener': 'слушатель', 'handler': 'обработчик', 'wrapper': 'обёртка',
                             'target': 'источник', 'repo': 'репозиторий', 'entity': 'сущность',
                             'base': 'базовый класс', 'override': 'наследник', 'member': 'участник',
                             'command': 'команда', 'registry': 'реестр'}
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

# Паттерн → роль носителя: носитель --ребро--> контракт (+ пунктир «реализации» на потомков).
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
# Вид без контракта: второй класс — вот кто (обёртка переводит источник, издатель будит слушателей).
_CODE_PATTERN_RENDER_OTHER_ROLE = {'wrapper': 'target', 'subject': 'listener', 'factory': 'product',
                                   'builder': 'product', 'context': 'member'}
# Метка главного ребра по роли носителя; у адаптера/декоратора — по id, у стратегии — из улик.
_CODE_PATTERN_RENDER_EDGE = {'context': 'держит', 'factory': 'создаёт', 'builder': 'собирает',
                             'subject': 'уведомляет', 'wrapper': 'оборачивает'}
_CODE_PATTERN_RENDER_EDGE_BY_ID = {'adapter': 'переводит', 'adapter_via_wrappers': 'переводит',
                                   'bridge': 'переводит', 'bridge_via_split': 'переводит',
                                   'proxy': 'оборачивает', 'proxy_via_lazy_wrapper': 'оборачивает'}
_CODE_PATTERN_RENDER_SINGLETON = ('singleton', 'singleton_via_static_instance')
_CODE_PATTERN_RENDER_CHAIN = ('chain_of_responsibility', 'pipeline_middleware', 'cor_via_middleware_stack')
_CODE_PATTERN_RENDER_TEMPLATE = ('template_method', 'template_method_via_abstract_base')
# Что такое одинокий класс вида без карты — ключ роли, чтобы узел не звался «участник» всегда.
_CODE_PATTERN_RENDER_SINGLE_ROLE = {'command': 'command', 'command_via_handlers': 'command',
                                    'registry': 'registry'}


def code_pattern_render_diagram(instance: dict, facts: dict = None) -> str:
    """
    Нарисовать состав инстанса паттерна текстом Mermaid (`flowchart LR`): узел на класс,
    подзаголовок «роль: …», рёбра со смыслом (держит/создаёт/реализации/следующий …).

    Ищут словами: блок-схема паттерна; нарисовать паттерн; диаграмма инстанса; mermaid паттернов;
    diagram of pattern; pattern composition.

    Args:
        instance: инстанс `code_pattern_detect` (id, classes, evidence, name_ru).
        facts: факты разбора с полем `classes` {имя: [предки]} — по ним видно реализации
            контракта; пусто — схема без узлов реализаций (что удалось отнести только инстансу).

    Returns:
        Текст схемы (`flowchart LR` …), пустая строка — если рисовать нечего.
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
                edges.append((contract, name, 'dashed', 'слушатели' if carrier_role == 'subject' else 'реализации'))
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
        edges.append((classes[0], inst, '', 'единственный экземпляр'))
    elif pid in _CODE_PATTERN_RENDER_CHAIN:
        for name in classes:
            node(name, 'handler')
        edges += [(a, b, '', 'следующий') for a, b in zip(classes, classes[1:])]
    elif pid in _CODE_PATTERN_RENDER_TEMPLATE:
        base = node(classes[0], 'base')
        for name in impls(classes[0]) or [c for c in classes[1:]]:
            node(name, 'override')
            edges.append((base, name, '', 'шаблон'))
    elif pid == 'repository':
        repo = node(classes[0], 'repo')
        entity = classes[1] if len(classes) > 1 else \
            classes[0][:-len('Repository')] if classes[0].endswith('Repository') else ''
        if entity and entity != classes[0]:
            node(entity, 'entity')
            edges.append((repo, entity, '', 'читает/пишет'))
    else:
        for name in classes:
            node(name, _CODE_PATTERN_RENDER_SINGLE_ROLE.get(pid, 'member') if len(classes) == 1 else 'member')
        for index, (a, b) in enumerate(zip(classes, classes[1:])):
            cue = cues[index] if index < len(cues) else {}
            edges.append((a, b, '', _code_pattern_render_cue_label([cue], instance, '')))

    ids = {name: f'n{index}' for index, name in enumerate(nodes)}
    lines = [CODE_PATTERN_RENDER_INIT, 'flowchart LR']
    for name, role in nodes.items():
        lines.append(f'  {ids[name]}["{_code_pattern_render_label(name)}<br/>роль: {CODE_PATTERN_RENDER_ROLES[role]}"]')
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
    """Метка ребра из улик: первая структурная подсказка без собственных имён, без слова-паттерна.

    «стратегия внедряется конструктором — алгоритм меняется на входе» → «внедряется конструктором»:
    берётся первая часть до « — », она же вся, если в ней нет заглавных (имена классов — не метка),
    и снимается первое слово, когда оно — имя паттерна.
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
    """Рёбра без повторов (узор «носитель → контракт» мог лечь дважды из разных веток)."""
    seen, rows = set(), []
    for edge in edges:
        if edge[0] == edge[1] or edge[:2] in seen:
            continue
        seen.add(edge[:2])
        rows.append(edge)
    return rows


def _code_pattern_render_label(text: str) -> str:
    """Подпись для Mermaid: без символов, ломающих синтаксис (`"`, `|`, `[`, `<`, `>` кроме br)."""
    for char in ('"', '|', '[', ']', '<', '>', '{', '}', '('):
        text = text.replace(char, ' ')
    return ' '.join(text.split())
