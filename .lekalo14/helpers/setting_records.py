"""The ConfigSetting records of one Python file, read from its syntax tree.

Search: setting_records validator, check setting_records, setting_records helper
"""
import ast
import functools

_POSITIONAL = ('key', 'label', 'kind', 'default', 'help')
_FIELDS = ('key', 'label', 'kind', 'default', 'help', 'bounds', 'choices', 'owner')


def setting_records(file):
    """Read every ConfigSetting call in one file as a record of its fields and lines.
    
    Search: setting_records validator, check setting_records, setting_records helper
    """
    return _records(file.path, file.anywhere)


@functools.cache
def _records(path, text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return ()
    rows = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else (
            func.attr if isinstance(func, ast.Attribute) else '')
        if name != 'ConfigSetting':
            continue
        fields = {}
        for index, argument in enumerate(node.args):
            if index < len(_POSITIONAL):
                fields[_POSITIONAL[index]] = argument
        for keyword in node.keywords:
            if keyword.arg in _FIELDS:
                fields[keyword.arg] = keyword.value
        record = {'line': node.lineno, 'present': tuple(fields), 'key': None}
        for field in _FIELDS:
            record[field] = None
            record[f'{field}_literal'] = False
        for field, argument in fields.items():
            ok, value = _literal(argument)
            record[field] = value if ok else None
            record[f'{field}_literal'] = ok
        rows.append(record)
    return tuple(rows)


def _literal(node):
    try:
        return True, ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError):
        return False, None
