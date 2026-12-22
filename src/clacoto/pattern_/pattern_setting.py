"""The setting pattern: every package declares its knobs once in `settings_/settings.py`.

Search: setting declaration, ConfigSetting records, setting owner, setting default, setting read,
one settings file per package, settings key uniqueness.

Documentation: pattern_lint

The kind is the declaration file `settings_/settings.py` of a package (and a Python file that
calls `ConfigSetting(...)` outside it, so the placement rule can name the stray call). Records
are read from the syntax tree, never by importing the checked package.
"""
from __future__ import annotations

import ast
import io
import json
import os
import re
import tokenize
from pathlib import Path

_SETTING_KEY_SHAPE = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$')
_SETTING_KINDS = ('bool', 'int', 'float', 'enum', 'text', 'json')
_SETTING_POSITIONAL = ('key', 'label', 'kind', 'default', 'help')
_SETTING_FIELDS = ('key', 'label', 'kind', 'default', 'help', 'bounds', 'choices', 'owner')
_SETTING_READERS = ('.html', '.js', '.mjs', '.ts', '.tsx', '.jsx', '.vue', '.svelte')


def pattern_setting_match(path) -> bool:
    """True for a package settings file or a Python file calling `ConfigSetting(...)`.

    Search: is this a setting declaration, match setting kind, find settings file.
    """
    spot = Path(path)
    if spot.suffix != '.py' or _pattern_setting_is_test(spot):
        return False
    if _pattern_setting_is_settings_file(spot):
        return True
    try:
        text = spot.read_text(encoding='utf-8')
    except OSError:
        return False
    if not re.search(r'\bConfigSetting\s*\(', text):
        return False
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    return any(isinstance(node, ast.Call)
               and _pattern_setting_call_name(node) == 'ConfigSetting'
               for node in ast.walk(tree))


def pattern_setting_place(path) -> list:
    """`ConfigSetting(...)` calls live only in the package-root `settings_/settings.py`.

    Search: setting declaration place, ConfigSetting outside settings file, one settings file.
    """
    spot = Path(path)
    if _pattern_setting_is_test(spot):
        return []
    out = []
    for call in _pattern_setting_calls(spot):
        allowed = (_pattern_setting_is_settings_file(spot)
                   and (spot.parent.parent / '__init__.py').is_file())
        if allowed:
            continue
        key = _pattern_setting_call_key(call)
        if _pattern_setting_is_settings_file(spot):
            found = f'ConfigSetting({key}) in {_pattern_setting_rel(spot)} outside a package root'
        else:
            found = f'ConfigSetting({key}) in {_pattern_setting_rel(spot)}'
        out.append(_pattern_setting_finding(
            call.lineno,
            'ConfigSetting(...) only in settings_/settings.py at a package root',
            found))
    return out


def pattern_setting_key(path) -> list:
    """Each key is a lowercase dotted name and appears once in the package and its base.

    Search: setting key shape, duplicate setting key, setting key across base.
    """
    spot = Path(path)
    if not _pattern_setting_is_settings_file(spot):
        return []
    root = _pattern_setting_root(spot)
    records = _pattern_setting_records(spot)
    out = []
    seen = {}
    for path_one in _pattern_setting_settings_files(root):
        for record in _pattern_setting_records(path_one):
            key, line = record['key'], record['line']
            if not isinstance(key, str) or not key:
                out.append(_pattern_setting_finding(
                    line, 'a literal setting key', 'missing or non-literal key'))
                continue
            if not _SETTING_KEY_SHAPE.match(key):
                out.append(_pattern_setting_finding(
                    line, 'a lowercase dotted key <section>.<name>', f'key {key}'))
            if key in seen:
                out.append(_pattern_setting_finding(
                    line, f'one declaration of key {key}',
                    f'key {key} already declared at {_pattern_setting_rel(seen[key])}'))
            else:
                seen[key] = path_one
    base_files, missing_base = _pattern_setting_base_files(root)
    if missing_base:
        if records:
            out.append(_pattern_setting_finding(
                1, 'base checkout settings files (set CLACOTO_ROOT)',
                'base checkout not found for this plugin'))
    else:
        base_seen = {}
        for path_one in base_files:
            for record in _pattern_setting_records(path_one):
                key, line = record['key'], record['line']
                base_seen.setdefault(key, (path_one, line))
        for record in records:
            key, line = record['key'], record['line']
            if key in base_seen:
                base_path, base_line = base_seen[key]
                out.append(_pattern_setting_finding(
                    line, f'key {key} not declared in the package base',
                    f'key {key} already declared in base at '
                    f'{_pattern_setting_rel(base_path)}:{base_line}'))
    return out


def pattern_setting_fields(path) -> list:
    """Every record fills label, help and owner.

    Search: setting fields, setting label help owner, missing setting metadata.
    """
    spot = Path(path)
    if not _pattern_setting_is_settings_file(spot):
        return []
    out = []
    for record in _pattern_setting_records(spot):
        missing = []
        for field in ('label', 'help', 'owner'):
            value = record.get(field)
            if not isinstance(value, str) or not value.strip():
                missing.append(field)
        if missing:
            out.append(_pattern_setting_finding(
                record['line'],
                'label, help and owner filled on every setting',
                f"key {record['key']} missing: {', '.join(missing)}"))
    return out


def pattern_setting_default(path) -> list:
    """The literal default fits its kind, bounds and choices.

    Search: setting default type, setting bounds, setting choices, default fits declaration.
    """
    spot = Path(path)
    if not _pattern_setting_is_settings_file(spot):
        return []
    out = []
    for record in _pattern_setting_records(spot):
        line, key = record['line'], record['key']
        kind = record.get('kind')
        if not isinstance(kind, str) or kind not in _SETTING_KINDS:
            out.append(_pattern_setting_finding(
                line, f'key {key} has a known kind', f'kind {kind!r}'))
            continue
        if 'default' not in record or not record.get('default_literal'):
            out.append(_pattern_setting_finding(
                line, f'key {key} has a literal default',
                f"default {record.get('default')!r} is not a literal"))
            continue
        default = record['default']
        if not _pattern_setting_default_fits(kind, default):
            out.append(_pattern_setting_finding(
                line, f'key {key} default {default!r} fits kind {kind}',
                f'default {default!r} does not fit kind {kind}'))
        if 'bounds' in record:
            bounds = record.get('bounds')
            if not record.get('bounds_literal') or not _pattern_setting_bounds(bounds):
                out.append(_pattern_setting_finding(
                    line, f'key {key} has literal bounds (low, high)',
                    f'bounds {bounds!r}'))
            elif isinstance(default, (int, float)) and not isinstance(default, bool):
                if not bounds[0] <= default <= bounds[1]:
                    out.append(_pattern_setting_finding(
                        line, f'key {key} default {default!r} inside bounds {list(bounds)}',
                        f'default {default!r} is outside {list(bounds)}'))
        if 'choices' in record:
            choices = record.get('choices')
            if not record.get('choices_literal') or not _pattern_setting_choices(choices):
                out.append(_pattern_setting_finding(
                    line, f'key {key} has literal choices',
                    f'choices {choices!r}'))
            elif default not in choices:
                out.append(_pattern_setting_finding(
                    line, f'key {key} default {default!r} in choices {list(choices)}',
                    f'default {default!r} is not a choice'))
        if kind == 'enum' and 'choices' not in record:
            out.append(_pattern_setting_finding(
                line, f'key {key} enum choices', 'missing choices'))
    return out


def pattern_setting_owner(path) -> list:
    """The owner file exists in the same package and carries the key as one whole string literal.

    Search: setting owner file, owner key literal, setting owner exists, key glued from parts,
    owner outside package.
    """
    spot = Path(path)
    if not _pattern_setting_is_settings_file(spot):
        return []
    out = []
    for record in _pattern_setting_records(spot):
        line, key = record['line'], record['key']
        owner = record.get('owner')
        if not isinstance(owner, str) or not owner.strip():
            out.append(_pattern_setting_finding(
                line, f'key {key} has an owner file', 'owner is empty'))
            continue
        owner_path = _pattern_setting_owner_path(spot, owner)
        if owner_path is None:
            out.append(_pattern_setting_finding(
                line, f'key {key} owner file {owner} exists in the same package',
                f'owner {owner} not found in the package of the settings file'))
            continue
        if not _pattern_setting_key_literal(owner_path, key):
            out.append(_pattern_setting_finding(
                line, f"key {key} stands in {owner} as one whole string literal",
                f'key {key} not found as one whole string literal in {owner}'))
    return out


def pattern_setting_copy(path) -> list:
    """No reader writes the declared default a second time as a fallback.

    Search: setting default copied at read, fallback default, or-ed setting fallback.
    """
    spot = Path(path)
    if not _pattern_setting_is_settings_file(spot):
        return []
    root = _pattern_setting_root(spot)
    declared = {record['key'] for record in _pattern_setting_records(spot)
                if isinstance(record['key'], str) and record['key']}
    out = []
    for reader, tree, constants in _pattern_setting_reader_trees(root):
        for call in _pattern_setting_get_calls(tree):
            key = _pattern_setting_call_read_key(call, constants)
            if key not in declared:
                continue
            if _pattern_setting_call_has_default(call):
                out.append(_pattern_setting_finding(
                    call.lineno,
                    f'key {key} read without a fallback default',
                    f'default fallback at read of {key} in {_pattern_setting_rel(reader)}'))
            if _pattern_setting_call_or_fallback(call, tree):
                out.append(_pattern_setting_finding(
                    call.lineno,
                    f'key {key} read without an or-ed fallback',
                    f'or fallback at read of {key} in {_pattern_setting_rel(reader)}'))
    return out


def pattern_setting_unused(path) -> list:
    """At least one file outside the settings file and tests reads the key.

    Search: unused setting, setting nobody reads, setting reader exists.
    """
    spot = Path(path)
    if not _pattern_setting_is_settings_file(spot):
        return []
    root = _pattern_setting_root(spot)
    declared = [record['key'] for record in _pattern_setting_records(spot)
                if isinstance(record['key'], str) and record['key']]
    read = _pattern_setting_read_keys(root, set(declared))
    out = []
    for record in _pattern_setting_records(spot):
        key, line = record['key'], record['line']
        if not isinstance(key, str) or not key or key in read:
            continue
        out.append(_pattern_setting_finding(
            line, f'a reader of key {key} outside settings_/settings.py and tests',
            f'no reader of key {key}'))
    return out


PATTERN = {
    'entity': 'setting',
    'page': 'pattern_setting',
    'match': pattern_setting_match,
    'rules': {
        'setting_place': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_setting_place},
        'setting_key': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_setting_key},
        'setting_fields': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_setting_fields},
        'setting_default': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_setting_default},
        'setting_owner': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_setting_owner},
        'setting_copy': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_setting_copy},
        'setting_unused': {
            'level': 'look', 'checked': 'lint', 'run': pattern_setting_unused},
    },
}


def _pattern_setting_is_test(path) -> bool:
    spot = Path(path)
    return (spot.name.endswith('_test.py') or spot.name.startswith('test_')
            or 'tests' in spot.parts)


def _pattern_setting_is_settings_file(path) -> bool:
    spot = Path(path)
    return (spot.name == 'settings.py' and spot.parent.name == 'settings_'
            and not _pattern_setting_is_test(spot))


def _pattern_setting_settings_files(root) -> list:
    from clacoto.pattern_.pattern_lint import _pattern_lint_files
    return [path for path in _pattern_lint_files(Path(root))
            if _pattern_setting_is_settings_file(path)]


def _pattern_setting_root(path) -> Path:
    from clacoto.pattern_.pattern_lint import _pattern_lint_repo_root
    return _pattern_lint_repo_root(path)


def _pattern_setting_rel(path, root=None) -> str:
    spot = Path(path)
    base = Path(root) if root is not None else _pattern_setting_root(spot)
    try:
        return str(spot.resolve().relative_to(base.resolve()))
    except ValueError:
        return str(spot)


def _pattern_setting_finding(line, expected, found, file=None) -> dict:
    from clacoto.pattern_.pattern_lint import _pattern_lint_finding
    row = _pattern_lint_finding(line, expected, found)
    if file is not None:
        row['file'] = file
    return row


def _pattern_setting_calls(path) -> list:
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    except (OSError, SyntaxError):
        return []
    return [node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and _pattern_setting_call_name(node) == 'ConfigSetting']


def _pattern_setting_call_name(node) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ''


def _pattern_setting_call_key(call) -> str:
    for keyword in call.keywords:
        if keyword.arg == 'key':
            ok, value = _pattern_setting_literal(keyword.value)
            return repr(value) if ok else '<non-literal>'
    if call.args:
        ok, value = _pattern_setting_literal(call.args[0])
        return repr(value) if ok else '<non-literal>'
    return '<missing>'


def _pattern_setting_records(path) -> list:
    out = []
    for call in _pattern_setting_calls(path):
        record = {'line': call.lineno, 'call': call, 'key': None}
        for name, node in _pattern_setting_call_fields(call).items():
            ok, value = _pattern_setting_literal(node)
            record[name] = value if ok else None
            record[f'{name}_literal'] = ok
        if 'key' not in record:
            record['key'] = None
        out.append(record)
    return out


def _pattern_setting_call_fields(call) -> dict:
    fields = {}
    for index, node in enumerate(call.args):
        if index < len(_SETTING_POSITIONAL):
            fields[_SETTING_POSITIONAL[index]] = node
    for keyword in call.keywords:
        if keyword.arg in _SETTING_FIELDS:
            fields[keyword.arg] = keyword.value
    return fields


def _pattern_setting_literal(node):
    try:
        return True, ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError):
        return False, None


def _pattern_setting_default_fits(kind: str, value) -> bool:
    if kind == 'bool':
        return isinstance(value, bool)
    if kind == 'int':
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == 'float':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == 'enum':
        return isinstance(value, str)
    if kind == 'text':
        return isinstance(value, str)
    if kind == 'json':
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            return False
        return True
    return False


def _pattern_setting_bounds(value) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == 2
            and all(isinstance(one, (int, float)) and not isinstance(one, bool)
                    for one in value) and value[0] <= value[1])


def _pattern_setting_choices(value) -> bool:
    return isinstance(value, (list, tuple)) and all(isinstance(one, str) for one in value)


def _pattern_setting_owner_path(settings_path, owner: str) -> Path | None:
    spot = Path(settings_path)
    package_root = spot.parent.parent.resolve()
    owner_path = Path(owner)
    if owner_path.is_absolute():
        return None
    candidate = (package_root / owner_path).resolve()
    try:
        candidate.relative_to(package_root)
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    return candidate


def _pattern_setting_key_literal(owner_path, key: str) -> bool:
    spot = Path(owner_path)
    try:
        text = spot.read_text(encoding='utf-8')
    except OSError:
        return False
    if spot.suffix == '.py':
        try:
            tokens = tokenize.generate_tokens(io.StringIO(text).readline)
            for token in tokens:
                if token.type != tokenize.STRING:
                    continue
                try:
                    if ast.literal_eval(token.string) == key:
                        return True
                except (ValueError, SyntaxError):
                    continue
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return False
        return False
    return bool(re.search(r'([\'"])' + re.escape(key) + r'\1', text))


def _pattern_setting_reader_trees(root) -> list:
    from clacoto.pattern_.pattern_lint import _pattern_lint_files
    out = []
    for path in _pattern_lint_files(Path(root)):
        spot = Path(path)
        if spot.suffix != '.py' or _pattern_setting_is_test(spot):
            continue
        if _pattern_setting_is_settings_file(spot):
            continue
        try:
            text = spot.read_text(encoding='utf-8')
        except OSError:
            continue
        if 'config_setting_get' not in text and 'config_setting_state' not in text:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        out.append((spot, tree, _pattern_setting_constants(tree)))
    return out


def _pattern_setting_constants(tree) -> dict:
    raw = {}
    for node in getattr(tree, 'body', ()):
        targets = []
        value = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if value is None:
            continue
        ok, literal = _pattern_setting_literal(value)
        if not ok or not isinstance(literal, str):
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                raw[target.id] = literal
    out = dict(raw)
    for _round in range(4):
        changed = False
        for node in getattr(tree, 'body', ()):
            value = None
            targets = []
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


def _pattern_setting_get_calls(tree) -> list:
    names = {'config_setting_get'} | _pattern_setting_get_wrappers(tree)
    return [node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and _pattern_setting_call_name(node) in names]


def _pattern_setting_get_wrappers(tree) -> set:
    """Functions of the file that hand their first argument to `config_setting_get` as the key."""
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
                        and _pattern_setting_call_name(call) in names \
                        and isinstance(call.args[0], ast.Name) and call.args[0].id == first:
                    names.add(function.name)
                    grown = True
                    break
    return names - {'config_setting_get'}


def _pattern_setting_state_calls(tree) -> list:
    return [node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and _pattern_setting_call_name(node) == 'config_setting_state']


def _pattern_setting_state_keys(call, constants: dict) -> list:
    if not call.args:
        return []
    arg = call.args[0]
    if isinstance(arg, (ast.Tuple, ast.List)):
        return [one.value for one in arg.elts
                if isinstance(one, ast.Constant) and isinstance(one.value, str)]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return [arg.value]
    if isinstance(arg, ast.Name):
        value = constants.get(arg.id)
        return [value] if isinstance(value, str) else []
    return []


def _pattern_setting_arg_key(call, constants: dict):
    if not call.args:
        return None
    arg = call.args[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    if isinstance(arg, ast.Name):
        return constants.get(arg.id)
    return None


def _pattern_setting_call_read_key(call, constants: dict):
    return _pattern_setting_arg_key(call, constants)


def _pattern_setting_call_has_default(call) -> bool:
    return any(keyword.arg == 'default' for keyword in call.keywords)


def _pattern_setting_call_or_fallback(call, tree) -> bool:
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


def _pattern_setting_read_keys(root, declared: set) -> set:
    from clacoto.pattern_.pattern_lint import _pattern_lint_files
    read = set()
    for _reader, tree, constants in _pattern_setting_reader_trees(root):
        for call in _pattern_setting_get_calls(tree):
            key = _pattern_setting_call_read_key(call, constants)
            if isinstance(key, str):
                read.add(key)
        for call in _pattern_setting_state_calls(tree):
            read.update(_pattern_setting_state_keys(call, constants))
    for path in _pattern_lint_files(Path(root)):
        spot = Path(path)
        if _pattern_setting_is_test(spot) or _pattern_setting_is_settings_file(spot):
            continue
        if spot.suffix.lower() not in _SETTING_READERS:
            continue
        try:
            text = spot.read_text(encoding='utf-8')
        except OSError:
            continue
        for key in declared:
            if re.search(r'([\'"])' + re.escape(key) + r'\1', text):
                read.add(key)
    return read


def _pattern_setting_base_files(root) -> tuple:
    from clacoto.pattern_.pattern_lint import _pattern_lint_json
    root = Path(root)
    manifest, _error = _pattern_lint_json(root / '.claude-plugin' / 'plugin.json')
    if not isinstance(manifest, dict):
        return [], False
    if manifest.get('name') == 'clacoto':
        return [], False
    dependencies = manifest.get('dependencies')
    if not isinstance(dependencies, list) or 'clacoto@clacoto' not in dependencies:
        return [], False
    base = os.environ.get('CLACOTO_ROOT', '').strip()
    if not base:
        return [], True
    files = _pattern_setting_settings_files(Path(base))
    if not files:
        return [], True
    return files, False
