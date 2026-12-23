"""Where a project reads its settings keys, including the fallbacks at each read.

Search: setting_reads validator, check setting_reads, setting_reads helper
"""
import ast
import functools
import re

_READER_SUFFIXES = ('.html', '.js', '.mjs', '.ts', '.tsx', '.jsx', '.vue', '.svelte')

# One answer per project root and declared set for the life of this module;
# the engine loads helpers fresh for each check, so nothing survives into
# the next check.
_CACHE = {}


def setting_reads(file, declared):
    """Return the get-call reads and all read keys of the project for the declared keys.

    Search: setting_reads validator, check setting_reads, setting_reads helper
    """
    declared = tuple(sorted(key for key in declared if isinstance(key, str) and key))
    key = (str(file.root.resolve()), declared)
    if key not in _CACHE:
        _CACHE[key] = _reads(file, declared)
    return _CACHE[key]


def _reads(file, declared):
    reads, keys = [], set()
    for rel in file.files('**/*.py'):
        if _hidden(rel) or _test(rel) or _settings_file(rel):
            continue
        text = file.open(rel).anywhere
        if 'config_setting_get' not in text and 'config_setting_state' not in text:
            continue
        data = _reader_data(rel, text)
        reads.extend(data['reads'])
        keys.update(read['key'] for read in data['reads'])
        keys.update(data['state_keys'])
    for suffix in _READER_SUFFIXES:
        for rel in file.files(f'**/*{suffix}'):
            if _hidden(rel) or _test(rel) or _settings_file(rel):
                continue
            text = file.open(rel).anywhere
            for key in declared:
                if re.search(r'([\'"])' + re.escape(key) + r'\1', text):
                    keys.add(key)
    return {'reads': tuple(reads), 'read_keys': tuple(sorted(keys))}


def _hidden(rel):
    return any(part.startswith('.') for part in rel.split('/'))


def _test(rel):
    parts = rel.split('/')
    name = parts[-1]
    return name.endswith('_test.py') or name.startswith('test_') or 'tests' in parts


def _settings_file(rel):
    parts = rel.split('/')
    return len(parts) >= 2 and parts[-1] == 'settings.py' and parts[-2] == 'settings_'


@functools.cache
def _reader_data(path, text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return {'reads': (), 'state_keys': ()}
    constants = _constants(tree)
    get_calls = _get_calls(tree)
    reads = []
    for call in get_calls:
        key = _arg_key(call, constants)
        if not isinstance(key, str):
            continue
        reads.append({'path': path, 'line': call.lineno, 'key': key,
                      'default': any(keyword.arg == 'default' for keyword in call.keywords),
                      'or': _or_fallback(call, tree)})
    state_keys = []
    for call in _state_calls(tree):
        state_keys.extend(_state_keys(call, constants))
    return {'reads': tuple(reads), 'state_keys': tuple(state_keys)}


def _constants(tree):
    raw = {}
    for node in getattr(tree, 'body', ()):
        targets, value = [], None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if value is None:
            continue
        ok, literal = _literal(value)
        if not ok or not isinstance(literal, str):
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                raw[target.id] = literal
    out = dict(raw)
    for _round in range(4):
        changed = False
        for node in getattr(tree, 'body', ()):
            targets, value = [], None
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign):
                targets, value = [node.target], node.value
            if isinstance(value, ast.Name) and value.id in out:
                for target in targets:
                    if isinstance(target, ast.Name) and target.id not in out:
                        out[target.id] = out[value.id]
                        changed = True
        if not changed:
            break
    return out


def _literal(node):
    try:
        return True, ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError):
        return False, None


def _call_name(node):
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ''


def _get_calls(tree):
    names = {'config_setting_get'} | _wrappers(tree)
    return [node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and _call_name(node) in names]


def _wrappers(tree):
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                 and node.args.args]
    names = {'config_setting_get'}
    grown = True
    while grown:
        grown = False
        for function in functions:
            if function.name in names:
                continue
            first = function.args.args[0].arg
            for call in ast.walk(function):
                if isinstance(call, ast.Call) and call.args \
                        and _call_name(call) in names \
                        and isinstance(call.args[0], ast.Name) \
                        and call.args[0].id == first:
                    names.add(function.name)
                    grown = True
                    break
    return names - {'config_setting_get'}


def _state_calls(tree):
    return [node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and _call_name(node) == 'config_setting_state']


def _state_keys(call, constants):
    if not call.args:
        return []
    argument = call.args[0]
    if isinstance(argument, (ast.Tuple, ast.List)):
        return [one.value for one in argument.elts
                if isinstance(one, ast.Constant) and isinstance(one.value, str)]
    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
        return [argument.value]
    if isinstance(argument, ast.Name):
        value = constants.get(argument.id)
        return [value] if isinstance(value, str) else []
    return []


def _arg_key(call, constants):
    if not call.args:
        return None
    argument = call.args[0]
    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
        return argument.value
    if isinstance(argument, ast.Name):
        return constants.get(argument.id)
    return None


def _or_fallback(call, tree):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    current = call
    while current in parents:
        parent = parents[current]
        if isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.Or):
            return True
        if isinstance(parent, (ast.Call, ast.Attribute, ast.Subscript)):
            current = parent
            continue
        break
    return False
