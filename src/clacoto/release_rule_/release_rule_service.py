"""ServiceRecord literals read without importing the service module.

Search: release lint service records, ServiceRecord literal, service declaration parsing.
Documentation: deploy_lint
"""
from clacoto_tools.file_.file_walk import file_walk
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
from pathlib import Path
import ast
import dataclasses
from clacoto.release_rule_.release_rule_base import _lint_prune_source

_LINT_SERVICE_FIELDS = tuple(field.name for field in dataclasses.fields(ServiceRecord))

_LINT_SERVICE_UNREADABLE = object()

def _lint_service_files(root):
    return [path for path in file_walk(root, suffixes=('.py',), prune=_lint_prune_source)
            if path.name == 'service.py' and path.parent.name == 'service_']

def _lint_service_objects(path):
    """A `ServiceRecord(...)` call per record, with its fields parsed from the AST."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    except (OSError, SyntaxError, UnicodeError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _lint_service_call_name(node.func):
            continue
        row = {'line': node.lineno}
        for field in _LINT_SERVICE_FIELDS:
            row[field] = None
        for index, arg in enumerate(node.args):
            if index < len(_LINT_SERVICE_FIELDS):
                row[_LINT_SERVICE_FIELDS[index]] = _lint_service_literal(arg)
        extras = []
        for keyword in node.keywords:
            if keyword.arg in _LINT_SERVICE_FIELDS:
                row[keyword.arg] = _lint_service_literal(keyword.value)
            else:
                extras.append(keyword.arg)
        if len(node.args) > len(_LINT_SERVICE_FIELDS):
            extras.append(f'{len(node.args) - len(_LINT_SERVICE_FIELDS)} positional argument(s)')
        unreadable = [field for field in _LINT_SERVICE_FIELDS
                      if row[field] is _LINT_SERVICE_UNREADABLE]
        if unreadable:
            out.append((row, None, 'unreadable value for ' + ', '.join(unreadable)))
            continue
        if extras:
            out.append((row, None, f'unknown field(s): {", ".join(extras)}'))
            continue
        fields = {field: row[field] for field in _LINT_SERVICE_FIELDS
                  if row[field] is not None}
        try:
            out.append((row, ServiceRecord(**fields), ''))
        except Exception as err:  # noqa: BLE001 — a broken record is a finding
            out.append((row, None, str(err)))
    return out

def _lint_service_call_name(func):
    if isinstance(func, ast.Name):
        return func.id == 'ServiceRecord'
    if isinstance(func, ast.Attribute):
        return func.attr == 'ServiceRecord'
    return False

def _lint_service_literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return _LINT_SERVICE_UNREADABLE

def _lint_service_records(path):
    """Read every ServiceRecord literal without importing the service module.

    Returns `(rows, error)`: each row carries `name`, `file`, `record` and, for a broken
    one, `error`. An unreadable value is a finding, never dropped from the record.
    """
    rows = []
    for row, record, error in _lint_service_objects(path):
        entry = {
            'name': row['name'] if isinstance(row.get('name'), str) else '<unreadable>',
            'file': str(path), 'record': record,
        }
        if error:
            entry['error'] = f'service record cannot be loaded: {error}'
        rows.append(entry)
    if not rows:
        return [], 'service file declares no ServiceRecord'
    broken = [row for row in rows if row.get('record') is None]
    return rows, '; '.join(one['error'] for one in broken) if broken else ''
