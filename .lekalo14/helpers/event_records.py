"""Event declarations, write sites and named kinds of one Python file.

Search: event_records validator, check event_records, event_records helper
"""
import ast
import functools

_WRITES = ('clacoto_journal_append', 'tool_usage_log', 'tests_seam_emit',
           '_clacoto_tests_emit', 'clacoto_tests_seam_record')
_BARE = {'find': 'tool.find', 'run': 'tool.run', 'recipe': 'tool.recipe',
         'find_docs': 'tool.find_docs'}


def event_records(file, kinds=frozenset()):
    """Read one file's EventRecord declarations, write sites and the literals equal to a kind.
    
    A file whose text names none of them is not parsed: most files know nothing of events.
    
    Search: event_records validator, check event_records, event_records helper
    """
    return _scan(str(file.path), file.anywhere, frozenset(kinds))


@functools.cache
def _scan(path, text, kinds):
    if not any(name in text for name in ('EventRecord', *_WRITES, *kinds)):
        return {'declarations': (), 'sites': (), 'literals': ()}
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return {'declarations': (), 'sites': (), 'literals': ()}
    parts = path.replace('\\', '/').split('/')
    is_event = len(parts) >= 2 and parts[-2] == 'event_' and parts[-1] == 'event.py'
    is_journal = parts[-1] == 'clacoto_journal.py'
    constants = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) \
                and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str):
            constants[node.targets[0].id] = node.value.value
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    functions = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[node.name] = node
    declarations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) \
                or node.func.id != 'EventRecord':
            continue
        kind = _keyword_string(node, 'kind')
        if not kind:
            continue
        fields = set()
        fields_node = _keyword(node, 'fields')
        if isinstance(fields_node, (ast.Tuple, ast.List)):
            for field_call in fields_node.elts:
                if isinstance(field_call, ast.Call) and isinstance(field_call.func, ast.Name) \
                        and field_call.func.id == 'EventField':
                    name = _keyword_string(field_call, 'name')
                    if name:
                        fields.add(name)
        declarations.append({'line': node.lineno, 'kind': kind, 'fields': frozenset(fields)})
    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) \
                or node.func.id not in _WRITES:
            continue
        kind = _resolve(node.args[0], constants) if node.args else None
        if node.func.id == 'tool_usage_log':
            kind = _BARE.get(kind or '') or kind
        if not kind or '.' not in kind:
            continue
        keys = None
        if node.func.id == 'tool_usage_log':
            keys = tuple(keyword.arg for keyword in node.keywords
                         if keyword.arg and keyword.arg not in ('kind', 'project', 'path'))
        elif len(node.args) > 1:
            keys = _payload_keys(node.args[1], node, parents, functions)
        sites.append({'line': node.lineno, 'kind': kind,
                      'keys': None if keys is None else tuple(keys)})
    literals = ()
    if not is_event and not is_journal:
        literals = tuple({item.value for item in ast.walk(tree)
                          if isinstance(item, ast.Constant)
                          and isinstance(item.value, str) and item.value in kinds})
    return {'declarations': tuple(declarations), 'sites': tuple(sites),
            'literals': literals}


def _keyword(call, name):
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _keyword_string(call, name):
    value = _keyword(call, name)
    if value is None and name == 'name' and call.args \
            and isinstance(call.args[0], ast.Constant) \
            and isinstance(call.args[0].value, str):
        return call.args[0].value
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    return None


def _resolve(node, constants):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    return None


def _payload_keys(node, call, parents, functions):
    if isinstance(node, ast.Dict):
        return [key.value for key in node.keys
                if isinstance(key, ast.Constant) and isinstance(key.value, str)]
    if isinstance(node, ast.Name):
        scope = _enclosing_function(call, parents)
        if scope is not None:
            found = None
            for statement in ast.walk(scope):
                if isinstance(statement, ast.Assign) and statement.lineno < call.lineno \
                        and any(isinstance(target, ast.Name) and target.id == node.id
                                for target in statement.targets):
                    if isinstance(statement.value, ast.Dict):
                        found = _payload_keys(statement.value, call, parents, functions)
                    elif isinstance(statement.value, ast.Call) \
                            and isinstance(statement.value.func, ast.Name):
                        helper = functions.get(statement.value.func.id)
                        if helper is not None:
                            found = _return_keys(helper)
            return found
        return None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        helper = functions.get(node.func.id)
        return _return_keys(helper) if helper is not None else None
    return None


def _return_keys(function):
    if function is None:
        return None
    for node in ast.walk(function):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            return [key.value for key in node.value.keys
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)]
    return None


def _enclosing_function(node, parents):
    current = parents.get(node)
    while current is not None:
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current
        current = parents.get(current)
    return None
