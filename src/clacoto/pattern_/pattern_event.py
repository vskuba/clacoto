"""The event pattern: one frozen `EventRecord` per journal kind, checked when written.

Search: check event record, event_/event.py layout, journal kind declared, event field
absent, duplicate event record, written but not declared, declared but never written.

Documentation: pattern_lint

The kind is a package's `event_/event.py` (and any Python file that declares an
`EventRecord` or writes a journal kind through `clacoto_journal_append`,
`tool_usage_log` or a tests-seam emit). The rules read the declarations and the write
sites by `ast`, never import them: a kind written but not declared, one declared but
never written, a literal payload field the record does not know, a kind declared twice
and a record outside `event_/event.py` are all stops. `clacoto_journal_append` does the
runtime half — it marks every envelope `ok` / `mismatch` / `undeclared` against its
record; this lint is the source half.
"""
from __future__ import annotations

import ast
from pathlib import Path

from clacoto.pattern_.pattern_lint import _pattern_lint_finding, _pattern_lint_files, \
    _pattern_lint_repo_root

_EVENT_WRITE_FUNCTIONS = ('clacoto_journal_append', 'tool_usage_log', 'tests_seam_emit',
                          '_clacoto_tests_emit', 'clacoto_tests_seam_record')
_EVENT_BARE_KINDS = {'find': 'tool.find', 'run': 'tool.run', 'recipe': 'tool.recipe',
                     'find_docs': 'tool.find_docs'}
_EVENT_SCAN_CACHE = {}


def pattern_event_match(path) -> bool:
    """True for an `event_/event.py` file, a file declaring an `EventRecord`, or a writer.

    Search: is this an event file, match event_/event.py, match journal writer.
    """
    spot = Path(path)
    if spot.suffix != '.py' or spot.name.endswith('_test.py') or spot.parent.name == 'pattern_':
        return False
    if spot.parent.name == 'event_' and spot.name == 'event.py':
        return True
    if spot.name == 'clacoto_journal.py':
        return False
    try:
        text = spot.read_text(encoding='utf-8')
    except OSError:
        return False
    return ('EventRecord(' in text or 'clacoto_journal_append(' in text
            or 'tool_usage_log(' in text or 'tests_seam_emit(' in text)


def pattern_event_place(path) -> list:
    """A record is declared only in the package's `event_/event.py`.

    Search: event record place, event_/event.py only, record declared outside.
    """
    spot = Path(path)
    out = []
    for declaration in _pattern_event_declarations_in(spot):
        if spot.parent.name != 'event_' or spot.name != 'event.py':
            out.append(_pattern_lint_finding(
                declaration['line'],
                f"event '{declaration['kind']}' declared in event_/event.py",
                f"event '{declaration['kind']}' declared in {spot.name}",
                'move the record to the package event_/event.py'))
    return out


def pattern_event_unique(path) -> list:
    """Each kind is declared once across the repository.

    Search: event record declared twice, duplicate journal kind declaration.
    """
    spot = Path(path)
    seen = {}
    out = []
    for declaration in _pattern_event_scan(_pattern_event_root(spot))['declarations']:
        kind = declaration['kind']
        if kind in seen:
            if Path(declaration['file']) == spot:
                out.append(_pattern_lint_finding(
                    declaration['line'],
                    f"event '{kind}' declared once",
                    f"event '{kind}' declared {seen[kind] + 2} times",
                    'keep one EventRecord per kind'))
            seen[kind] += 1
        else:
            seen[kind] = 0
    return out


def pattern_event_declared(path) -> list:
    """A kind written in this file has a declaration somewhere in the repository.

    Search: journal kind written not declared, write site without event record.
    """
    spot = Path(path)
    kinds = {one['kind'] for one in
             _pattern_event_scan(_pattern_event_root(spot))['declarations']}
    out = []
    for site in _pattern_event_sites_in(spot):
        if site['kind'] not in kinds:
            out.append(_pattern_lint_finding(
                site['line'],
                f"event '{site['kind']}' declared in event_/event.py",
                f"event '{site['kind']}' written here, not declared",
                'declare the kind in the package event_/event.py'))
    return out


def pattern_event_unwritten(path) -> list:
    """A kind declared in this file is written somewhere in the repository.

    Search: event record declared never written, journal kind without a writer.
    """
    spot = Path(path)
    if spot.parent.name != 'event_' or spot.name != 'event.py':
        return []
    scan = _pattern_event_scan(_pattern_event_root(spot))
    written = {one['kind'] for one in scan['sites']}
    written.update(scan['literals'])
    out = []
    for declaration in _pattern_event_declarations_in(spot):
        if declaration['kind'] not in written:
            out.append(_pattern_lint_finding(
                declaration['line'],
                f"event '{declaration['kind']}' written somewhere",
                f"event '{declaration['kind']}' declared, never written",
                'add the writer, or drop the record'))
    return out


def pattern_event_fields(path) -> list:
    """A literal payload field at a write site in this file is in the kind's record.

    Search: event field absent from record, literal payload field, journal field typo.
    """
    spot = Path(path)
    records = {}
    for declaration in _pattern_event_scan(_pattern_event_root(spot))['declarations']:
        records.setdefault(declaration['kind'], declaration['fields'])
    out = []
    for site in _pattern_event_sites_in(spot):
        fields = records.get(site['kind'])
        if fields is None or site.get('keys') is None:
            continue
        for key in site['keys']:
            if key not in fields:
                out.append(_pattern_lint_finding(
                    site['line'],
                    f"field '{key}' in the record for '{site['kind']}'",
                    f"field '{key}' written, not in the record",
                    'add the field to the EventRecord, or fix the typo'))
    return out


PATTERN = {
    'entity': 'event',
    'page': 'pattern_event',
    'match': pattern_event_match,
    'rules': {
        'event_place': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_event_place},
        'event_unique': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_event_unique},
        'event_declared': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_event_declared},
        'event_unwritten': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_event_unwritten},
        'event_fields': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_event_fields},
    },
}


def _pattern_event_root(path) -> Path:
    """The repository root for a file, falling back to its own folder."""
    return _pattern_lint_repo_root(Path(path))


def _pattern_event_scan(root) -> dict:
    """Every declaration, write site and kind literal in the repository, cached.

    Search: scan event declarations and write sites, event lint repository scan.
    """
    root = Path(root)
    files = [one for one in _pattern_lint_files(root) if one.suffix == '.py']
    snapshot = {}
    for spot in files:
        try:
            snapshot[str(spot)] = spot.stat().st_mtime_ns
        except OSError:
            snapshot[str(spot)] = 0
    cached = _EVENT_SCAN_CACHE.get(str(root))
    if cached and cached['snapshot'] == snapshot:
        return cached
    declarations, sites, literals = [], [], set()
    for spot in files:
        tree = _pattern_event_tree(spot)
        if tree is None:
            continue
        declarations.extend(_pattern_event_declarations_in_tree(tree, spot))
        sites.extend(_pattern_event_sites_in_tree(tree, spot))
        if spot.name != 'clacoto_journal.py' and not (spot.parent.name == 'event_'
                                                      and spot.name == 'event.py'):
            literals.update(one.value for one in ast.walk(tree)
                            if isinstance(one, ast.Constant) and isinstance(one.value, str)
                            and '.' in one.value)
    scan = {'snapshot': snapshot, 'declarations': declarations, 'sites': sites,
            'literals': literals}
    _EVENT_SCAN_CACHE.clear()
    _EVENT_SCAN_CACHE[str(root)] = scan
    return scan


def _pattern_event_tree(path):
    """Parse a Python file; None when unreadable or not valid Python."""
    try:
        return ast.parse(Path(path).read_text(encoding='utf-8'))
    except (OSError, SyntaxError, ValueError):
        return None


def _pattern_event_declarations_in(path) -> list:
    """The `EventRecord` declarations of one file."""
    tree = _pattern_event_tree(path)
    return [] if tree is None else _pattern_event_declarations_in_tree(tree, Path(path))


def _pattern_event_declarations_in_tree(tree, path) -> list:
    """One row per `EventRecord(...)` call: file, line, kind, the declared field names."""
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (isinstance(node.func, ast.Name) and node.func.id == 'EventRecord'):
            continue
        kind = _pattern_event_str(node, 'kind')
        if not kind:
            continue
        fields = set()
        fields_node = _pattern_event_keyword(node, 'fields')
        if isinstance(fields_node, (ast.Tuple, ast.List)):
            for field_call in fields_node.elts:
                if isinstance(field_call, ast.Call) and isinstance(field_call.func, ast.Name) \
                        and field_call.func.id == 'EventField':
                    name = _pattern_event_str(field_call, 'name')
                    if name:
                        fields.add(name)
        out.append({'file': str(path), 'line': node.lineno, 'kind': kind,
                    'fields': fields})
    return out


def _pattern_event_keyword(call, name):
    """The value node of one keyword argument, or None."""
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _pattern_event_str(call, name):
    """The string constant of one keyword argument, or the first positional when named."""
    value = _pattern_event_keyword(call, name)
    if value is None and name == 'name' and call.args \
            and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    return None


def _pattern_event_sites_in(path) -> list:
    """The journal write sites of one file."""
    tree = _pattern_event_tree(path)
    return [] if tree is None else _pattern_event_sites_in_tree(tree, Path(path))


def _pattern_event_sites_in_tree(tree, path) -> list:
    """One row per journal write call: file, line, kind, literal payload keys (or None)."""
    constants = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) \
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            constants[node.targets[0].id] = node.value.value
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    functions = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[node.name] = node
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) \
                or node.func.id not in _EVENT_WRITE_FUNCTIONS:
            continue
        kind = _pattern_event_resolve(node.args[0], constants) if node.args else None
        if node.func.id == 'tool_usage_log':
            kind = _EVENT_BARE_KINDS.get(kind or '') or kind
        if not kind or '.' not in kind:
            continue
        keys = None
        if node.func.id == 'tool_usage_log':
            keys = [keyword.arg for keyword in node.keywords
                    if keyword.arg and keyword.arg not in ('kind', 'project', 'path')]
        elif len(node.args) > 1:
            keys = _pattern_event_payload_keys(node.args[1], node, parents, functions)
        out.append({'file': str(path), 'line': node.lineno, 'kind': kind, 'keys': keys})
    return out


def _pattern_event_resolve(node, constants):
    """A literal kind or a module-level string constant; None otherwise."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    return None


def _pattern_event_payload_keys(node, call, parents, functions):
    """Literal keys of a payload dict, resolved one step through a variable or helper.

    Search: payload keys at write site, resolve payload dict through variable.
    """
    if isinstance(node, ast.Dict):
        return [key.value for key in node.keys
                if isinstance(key, ast.Constant) and isinstance(key.value, str)]
    if isinstance(node, ast.Name):
        scope = _pattern_event_enclosing_function(call, parents)
        if scope is not None:
            found = None
            for statement in ast.walk(scope):
                if isinstance(statement, ast.Assign) and statement.lineno < call.lineno \
                        and any(isinstance(target, ast.Name) and target.id == node.id
                                for target in statement.targets):
                    if isinstance(statement.value, ast.Dict):
                        found = _pattern_event_payload_keys(statement.value, call,
                                                            parents, functions)
                    elif isinstance(statement.value, ast.Call) \
                            and isinstance(statement.value.func, ast.Name):
                        helper = functions.get(statement.value.func.id)
                        if helper is not None:
                            found = _pattern_event_return_keys(helper)
            return found
        return None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        helper = functions.get(node.func.id)
        return _pattern_event_return_keys(helper) if helper is not None else None
    return None


def _pattern_event_return_keys(function):
    """The literal keys of the dict a function returns, or None."""
    if function is None:
        return None
    for node in ast.walk(function):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            return [key.value for key in node.value.keys
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)]
    return None


def _pattern_event_enclosing_function(node, parents):
    """The nearest enclosing function definition of a node, or None."""
    current = parents.get(node)
    while current is not None:
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current
        current = parents.get(current)
    return None
