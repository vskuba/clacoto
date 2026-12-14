"""
Schema model: scenarios from entry points, action steps over entities, data passing by keys.

There are no functions in the model — they dissolve: a call to an own function is expanded in place (with its
conditions), only **actions** go outside:

| step | what it is | how we know |
|-----|---------|---------------|
| `external` | call to an external system | an argument is an address (`/api/...`, `http…`) or a constant with it; `fetch`, `requests` … |
| `db` | storage write | `flush`, `persist`, `commit`, `save` … (`CODE_MAP_MODEL_DB`) |
| `queue` | message to a queue | `publish`, `dispatch` … (`CODE_MAP_MODEL_QUEUE`) |
| `key` | write/read of a data key `x['k']` | keys one scenario writes and another reads |
| `throw` | exception | a throw; `caught` — whether intercepted on the way to the entry |
| `drop` | check result dropped | a call to an own function returning `bool` as a statement |

An entry point is a public function that nobody from the parsed code calls (it is called
by the framework: controller, consumer, CLI). A scenario without a single action does not go onto the schema — except
one that only reads input data: its finding (`code_map_check`) is needed.

⚠ Call resolution is by name: `$this->x()` — the own class, and within it — the nearest by file
(same class names in different namespaces), then the ancestor chain (`extends` from
the parsed code); `$this->api->x()` — the class whose name appears in the receiver (`api` ⊂ `ApiManager`);
a single function with that name — it, not the one declared inside another function.
Unresolved — foreign code (framework, library): it becomes a step only if it is an action.
"""
import re
from collections import defaultdict

from clacoto.code_.map.code_map_check import CODE_MAP_CHECK_INPUT
from clacoto.code_.map.code_map_parse import CODE_MAP_PARSE_HTTP, CODE_MAP_PARSE_URL

# Storage-write calls; the receiver refines where the name is too generic.
CODE_MAP_MODEL_DB = {'flush', 'persist', 'commit', 'save', 'saveAll', 'bulk_create', 'executeStatement',
                     'insert', 'upsert', 'executemany'}
CODE_MAP_MODEL_QUEUE = {'publish', 'basic_publish', 'dispatch', 'send_message', 'sendMessage', 'enqueue',
                        'produce'}
CODE_MAP_MODEL_HTTP = {'fetch', 'urlopen', 'curl_exec', 'request', 'get', 'post', 'put', 'patch', 'delete'}
CODE_MAP_MODEL_CHECK_NAME = re.compile(r'^(validate|verify|check|is|has|can)[A-Z_]')
CODE_MAP_MODEL_CTOR = ('__construct', '__init__', 'constructor')
# Call expansion depth: deeper — the schema is unreadable, and cycles break earlier.
CODE_MAP_MODEL_DEPTH = 8


def code_map_model(facts: dict) -> dict:
    """
    Build scenarios and data passing from `code_map_parse` facts.

    Returns:
        {'scenarios': [{'id', 'label', 'file', 'line', 'steps': [step]}],
         'keys': {key: {'write': [ref], 'read': [ref], 'family', 'name'}},  — passed between scenarios
         'endpoints': {address: [ref]}}
        Step: {'kind', 'label', 'file', 'line', 'conds', 'caught', 'via', …}; a key step also has
        'op', 'safe', 'family' and the marks 'input' (is it input data) / 'shared' (the key
        is passed to another scenario); ref: {'scenario', 'file', 'line'}.
    """
    funcs = facts['funcs']
    by_name = defaultdict(list)
    for func in funcs:
        by_name[func['name']].append(func)
    resolve = _Resolver(by_name, facts.get('consts') or {}, facts.get('classes') or {})
    called = {callee['id'] for func in funcs for event in func['events'] if event['kind'] == 'call'
              for callee in [resolve.callee(func, event)] if callee}
    scenarios = []
    for func in funcs:
        # A function declared inside another is a detail of its body, not an entry: it is called by the one
        # it lies in, and nobody comes into it from outside.
        if not func['public'] or func['outer'] or func['name'] in CODE_MAP_MODEL_CTOR or func['id'] in called:
            continue
        steps = _code_map_model_steps(func, resolve, [], False, set(), 0)
        scenarios.append({'id': func['id'], 'label': _code_map_model_label(func), 'file': func['file'],
                          'line': func['line'], 'steps': steps})
    keys = _code_map_model_keys(scenarios)
    shared = {(refs['family'], refs['name']) for refs in keys.values()}
    for scenario in scenarios:
        for step in scenario['steps']:
            if step['kind'] == 'key':
                step['input'] = bool(CODE_MAP_CHECK_INPUT.search(step['family']))
                step['shared'] = (step['family'], step['label']) in shared
    # Onto the schema — scenarios with an action: external system, storage, queue, exception, dropped
    # check or a key passed to another scenario. A request body builder (only key writes
    # into its own array) is not a scenario but a detail of a foreign call. Reading input data is an action:
    # not showing it means losing the finding about an unvalidated key (`code_map_check`).
    scenarios = [scenario for scenario in scenarios if any(_code_map_model_action(step)
                                                           for step in scenario['steps'])]
    entries = {scenario['id'] for scenario in scenarios}
    return {'scenarios': scenarios, 'keys': keys, 'endpoints': _code_map_model_endpoints(scenarios),
            'funcs': [_code_map_model_digest(func, resolve, entries) for func in funcs]}


def _code_map_model_digest(func, resolve, entries) -> dict:
    """Logic of one function without expansion: direct actions and calls to own functions.

    From this the file and folder schemas are built (`code_map_render_file` / `_dir`): there it matters
    what each function does itself and whom it calls, not the end-to-end path from the entry.
    """
    acts = []
    for event in func['events']:
        kind = event['kind']
        cond = event['conds'][-1] if event['conds'] else ''
        here = {'line': event['line'], 'cond': cond, 'conds': list(event['conds'])}
        if kind == 'call':
            callee = resolve.callee(func, event)
            if callee is not None:
                acts.append(dict(here, kind='call', target=callee['id'], label=callee['name']))
                if not event['used'] and (callee['returns'].lstrip('?') == 'bool'
                                          or CODE_MAP_MODEL_CHECK_NAME.match(callee['name'])):
                    acts.append(dict(here, kind='drop', label=callee['name']))
                continue
            effect = _code_map_model_effect(event, func, resolve)
            if effect:
                acts.append(dict(here, **effect))
        elif kind == 'key':
            key = event['key']
            if key.startswith('@'):
                key = _code_map_model_const(key, resolve, func['cls'])
            acts.append(dict(here, kind='key', label=key, op=event['op'],
                             family=_code_map_model_family(event.get('base_var', ''))))
        elif kind == 'throw':
            acts.append(dict(here, kind='throw', label=event['name'] or 'exception'))
        elif kind == 'ret' and event.get('items'):
            acts.append(dict(here, kind='table', label=str(event['items'])))
    return {'id': func['id'], 'name': func['name'], 'cls': func['cls'], 'kw': func.get('kw') or 'class', 'file': func['file'], 'line': func['line'],
            'entry': func['id'] in entries, 'public': func['public'], 'acts': acts,
            'end': func.get('end') or func['line']}


class _Resolver:
    """Resolution of a call to an own function and of constants to values."""

    def __init__(self, by_name: dict, consts: dict, classes: dict):
        self.by_name, self.consts, self.classes = by_name, consts, classes

    def callee(self, caller: dict, event: dict):
        candidates = self.by_name.get(event['name']) or []
        if not candidates:
            return None
        recv = event.get('recv') or ''
        if recv in ('parent', 'super') or recv.startswith(('parent::', 'super')):
            return None                                # a parent class is not an own method
        if recv in ('$this', 'self', 'static', 'this') or recv.startswith(('self::', 'static::')):
            # Own class, and within it — the nearest by file: `ApiManager` in its own namespace and `ApiManager`
            # next door are different classes (02.12 took the first encountered). No own one — an ancestor
            # (`extends` from the parsed code); no ancestor either — let it stay foreign: an inherited
            # builder getter is not the namesake method of a neighbour (02.12 this way builders "walked" in Payco).
            own = [func for func in candidates if func['cls'] == caller['cls']]
            return self._near(own or self._inherited(caller, candidates), caller)
        if not recv:                                   # a bare function call
            inner = [func for func in candidates if func['outer'] == caller['id']]
            if inner:
                return inner[0]                        # declared inside this very function — it, not the namesake
            plain = [func for func in candidates if not func['cls'] and not func['outer']]
            return plain[0] if len(plain) == 1 else None
        # ⚠ A method of a foreign object — only if the receiver name names a class (`$this->apiManager`
        # → `ApiManager`): `$apiResponse->getPaymentStatus()` is not the status provider with the same name.
        tail = re.split(r'->|\.|::', recv)[-1].lstrip('$_').replace('_', '').lower()
        hits = [func for func in candidates if func['cls'] and tail and tail in func['cls'].lower()]
        # Different classes under one receiver — not our choice; namesakes of one name in different files — yes.
        return self._near(hits, caller) if len({func['cls'] for func in hits}) <= 1 else None

    def _near(self, funcs: list, caller: dict):
        """Among namesakes — the own one: same file, then same namespace; not found — the first."""
        if len(funcs) <= 1:
            return funcs[0] if funcs else None
        for group in ([func for func in funcs if func['file'] == caller['file']],
                      [func for func in funcs if func.get('ns') and func['ns'] == caller.get('ns')]):
            if group:
                return group[0]
        return funcs[0]

    def _inherited(self, caller: dict, candidates: list) -> list:
        """Ancestor methods along the `extends` chain; deeper than the parsed code — empty."""
        seen, queue = {caller['cls']}, list(self.classes.get(caller['cls'], ()))
        while queue:
            cls = queue.pop(0)
            if cls in seen:
                continue
            seen.add(cls)
            hits = [func for func in candidates if func['cls'] == cls]
            if hits:
                return hits
            queue += list(self.classes.get(cls, ()))
        return []

    def const(self, text: str, cls: str) -> str:
        """Constant value by reference `self::K`, `self.K`, `Cls::K`, `Cls.K` or bare `K`."""
        text = text.lstrip('@')
        names = [text, text.replace('::', '.')]
        if cls:
            own = re.sub(r'^(?:self|static|this)(::|\.)', cls + r'\1', text)
            names += [own, own.replace('::', '.')]
        for name in names:
            if name in self.consts:
                return self.consts[name]
        short = re.split(r'::|\.', text)[-1]
        hits = [value for key, value in self.consts.items() if re.split(r'::|\.', key)[-1] == short]
        return hits[0] if len(hits) == 1 else ''


def _code_map_model_steps(func, resolve, conds, caught, stack, depth) -> list:
    steps, stack = [], stack | {func['id']}
    last_throw = None
    for event in func['events']:
        here = {'file': func['file'], 'line': event['line'], 'conds': conds + event['conds'],
                'caught': caught or event['caught'], 'via': func['id']}
        kind = event['kind']
        if kind == 'throw':
            last_throw = event['line']
            steps.append(dict(here, kind='throw', label=event['name'] or 'exception'))
        elif kind == 'key':
            key = event['key']
            if key.startswith('@'):
                key = _code_map_model_const(key, resolve, func['cls'])
            steps.append(dict(here, kind='key', label=key, op=event['op'], safe=event['safe'],
                              family=_code_map_model_family(event.get('base_var', ''))))
        elif kind == 'call':
            callee = resolve.callee(func, event)
            if callee is not None and callee['id'] not in stack and depth < CODE_MAP_MODEL_DEPTH:
                if not event['used'] and (callee['returns'].lstrip('?') == 'bool'
                                          or CODE_MAP_MODEL_CHECK_NAME.match(callee['name'])):
                    steps.append(dict(here, kind='drop', label=callee['name'], target=callee['id'],
                                      target_file=callee['file'], target_line=callee['line']))
                steps += _code_map_model_steps(callee, resolve, here['conds'], here['caught'], stack, depth + 1)
                continue
            if callee is None:
                step = _code_map_model_effect(event, func, resolve)
                if step:
                    steps.append(dict(here, **step))
        elif kind == 'new' and event['line'] == last_throw:
            continue
    return steps


def _code_map_model_effect(event, func, resolve) -> dict:
    """A step from a foreign code call if it is an action over an entity; otherwise empty."""
    name, recv = event['name'], event.get('recv') or ''
    for arg in event.get('args') or []:
        value = arg.strip('\'"') if arg[:1] in '\'"' else resolve.const(arg, func['cls'])
        if value and CODE_MAP_PARSE_URL.match(value):
            return {'kind': 'external', 'label': value.rstrip('/').split('/')[-1] or value, 'url': value}
    if name in CODE_MAP_MODEL_DB:
        return {'kind': 'db', 'label': name, 'recv': recv}
    if name in CODE_MAP_MODEL_QUEUE:
        return {'kind': 'queue', 'label': name, 'recv': recv}
    if name in CODE_MAP_MODEL_HTTP and (name in ('fetch', 'urlopen', 'curl_exec')
                                        or CODE_MAP_PARSE_HTTP.search(recv)):
        return {'kind': 'external', 'label': f'{recv}.{name}' if recv else name, 'url': ''}
    return {}


def _code_map_model_action(step) -> bool:
    """For such a step the scenario goes onto the schema: any action, a key to another scenario, an input read."""
    return (step['kind'] != 'key' or step['shared']
            or step['op'] == 'read' and CODE_MAP_CHECK_INPUT.search(step['family']) is not None)


def _code_map_model_keys(scenarios) -> dict:
    """Keys one scenario writes and another reads — data passed between them.

    ⚠ A key is a pair (variable family, name): `threeD` in the request body (`$data[…]`) and in the response
    (`$response[…]`) are different data with one name, no link between them. That is why in dicts
    and checks the key lives as a pair; on the schema the name stays short, and the same name in two
    families is shown with the family prefix — otherwise they are indistinguishable.
    """
    found = defaultdict(lambda: {'write': [], 'read': []})
    for scenario in scenarios:
        for step in scenario['steps']:
            if step['kind'] == 'key':
                found[(step['family'], step['label'])][step['op']].append(
                    {'scenario': scenario['id'], 'file': step['file'], 'line': step['line'], 'safe': step['safe']})
    pairs = {}
    for (family, key), refs in found.items():
        writers = {ref['scenario'] for ref in refs['write']}
        readers = {ref['scenario'] for ref in refs['read']}
        if writers and readers - writers:
            pairs[(family, key)] = dict(refs, family=family, name=key)
    names = defaultdict(set)
    for (family, key) in pairs:
        names[key].add(family)
    return {(key if len(names[key]) == 1 else f'{family}:{key}'): refs for (family, key), refs in pairs.items()}


def _code_map_model_const(key: str, resolve, cls: str) -> str:
    """Constant key `@Cls::NAME` / `@Cls.NAME` → its value; not resolved — the short name."""
    return resolve.const(key, cls) or re.split(r'::|\.', key[1:])[-1]


def _code_map_model_family(base: str) -> str:
    """Variable family of a key: `$extra`, `$payment->getExtra()`, `self.extra` → `extra`."""
    head = re.sub(r'\[.*$', '', base)
    words = re.findall(r'[A-Za-z_]\w*', head)
    word = words[-1] if words else head
    return re.sub(r'^get(?=[A-Z_])', '', word).lstrip('_').lower()


def _code_map_model_endpoints(scenarios) -> dict:
    found = defaultdict(list)
    for scenario in scenarios:
        for step in scenario['steps']:
            if step['kind'] == 'external':
                found[step.get('url') or step['label']].append(
                    {'scenario': scenario['id'], 'file': step['file'], 'line': step['line']})
    return dict(found)


def _code_map_model_label(func) -> str:
    return f"{func['cls']}.{func['name']}" if func['cls'] else func['name']
