"""
GraphQL operation drift against the schema: match requests from JS with SDL/introspection offline.

Search: graphql drift after a schema rename, check js queries against graphql schema offline, renamed fields caught in queries
Documentation: http_graphql_drift

A schema renames things (`apm` → `payment_providers`, `DepositAmountRuleInput` →
`PaymentProviderAmountRuleInput`), and e2e quietly carries the old names until the first
`Cannot query field` on a run. This module takes requests from JS code
(`http_graphql_script`), the schema — from an SDL file or a pre-downloaded introspection
JSON (it does not touch the network), and answers with a list of divergences: fields,
arguments, types, fields of input literals, variable types — with `file:line`, the path
from the operation to the field, and the closest-by-spelling name from the schema.

    python -m http_.http_graphql_drift test_data/graphql --schema schema.graphql
    python -m http_.http_graphql_drift tests/ --schema introspection.json --json

⚠ The schema is brought by the caller: a live crawl for it does not belong here. `${…}`
spots from JS count as opaque and are not checked; enum values and the optionality of
input fields are not matched (see clacoto-tools/docs/tool/http_graphql_drift.md).
"""
import argparse
import difflib
import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path

from clacoto_tools.http_.http_graphql_document import (GraphQLField, GraphQLFragmentSpread,
                                         GraphQLInlineFragment, GraphQLOperationError,
                                         http_graphql_document_line, http_graphql_document_parse)
from clacoto_tools.http_.http_graphql_script import http_graphql_script_operations
from clacoto_tools.http_.http_graphql_schema import (http_graphql_schema_parse,
                                       http_graphql_schema_from_introspection)

HTTP_GRAPHQL_DRIFT_ROOTS = {'query': 'Query', 'mutation': 'Mutation',
                            'subscription': 'Subscription'}
HTTP_GRAPHQL_DRIFT_BUILTINS = {'Int', 'Float', 'String', 'Boolean', 'ID'}
HTTP_GRAPHQL_DRIFT_INTERP_PREFIX = '_interp_'
HTTP_GRAPHQL_DRIFT_JS_EXTS = {'.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx'}
HTTP_GRAPHQL_DRIFT_GRAPHQL_EXTS = {'.graphql', '.gql'}
HTTP_GRAPHQL_DRIFT_SKIP_DIRS = {'node_modules', '.git', 'dist', 'build', 'vendor'}


@dataclass
class GraphQLDriftProblem:
    """One divergence: the kind (`field|argument|type|input field|variable type|variable|fragment|parse`)."""
    kind: str
    file: str
    line: int
    operation: str
    path: str
    message: str
    suggestion: str = ''

    def to_dict(self) -> dict:
        return asdict(self)


def http_graphql_drift_schema_load(path: str) -> tuple[dict, dict]:
    """
    Read the schema offline: SDL `.graphql` or introspection JSON → (types, roots).

    Search: load graphql schema from sdl or introspection json, read the schema offline, types and roots from a schema file

    Returns:
        (`{name: {kind, fields, values}}` from `http_graphql_schema_parse`,
        `{'query': 'Query', …}` — from the `schema` block, if the file has one).
    """
    text = Path(path).read_text(encoding='utf-8')
    stripped = text.lstrip()
    if stripped.startswith('{') and ('__schema' in text or '__type' in text or 'data' in text):
        sdl = http_graphql_schema_from_introspection(stripped)
    else:
        sdl = text
    roots = {}
    block = re.search(r'\bschema\s*\{([^}]*)\}', sdl)
    if block:
        roots = {key.lower(): name for key, name in
                 re.findall(r'(query|mutation|subscription)\s*:\s*(\w+)', block.group(1))}
    return http_graphql_schema_parse(sdl), roots


def http_graphql_drift_collect(paths: list) -> tuple[list, list]:
    """
    Gather operations and fragments from files and directories (recursively, read-only).

    Search: gather graphql operations from files, collect queries and fragments recursively, all graphql in a repository

    JS is pulled through `http_graphql_script` (template strings, tags, literals),
    `.graphql` is parsed as a whole document.

    Returns:
        (`operations`, `fragments`) — with filled `.file` and positions.
    """
    operations, fragments = [], []
    for path in paths:
        for file in _source_files(Path(path)):
            if file.suffix.lower() in HTTP_GRAPHQL_DRIFT_GRAPHQL_EXTS:
                try:
                    ops, frags = http_graphql_document_parse(file.read_text(encoding='utf-8'))
                except GraphQLOperationError:
                    continue
                for item in ops + frags:
                    item.file = str(file)
                operations += ops
                fragments += frags
            else:
                items = http_graphql_script_operations(file.read_text(encoding='utf-8'),
                                                      str(file))
                operations += [i for i in items if i.kind != 'fragment']
                fragments += [i for i in items if i.kind == 'fragment']
    return operations, fragments


def http_graphql_drift_check_js(js_text: str, types: dict, roots: dict | None = None,
                                file: str = '') -> list:
    """
    Check JS text against the schema: gather operations and match them in one call.

    Search: check js text against a graphql schema, collect and match queries from one js file, which fields in this js broke

    If no template string is found, the text is tried as a bare GraphQL document.
    """
    items = http_graphql_script_operations(js_text, file)
    if not items:
        try:
            operations, fragments = http_graphql_document_parse(js_text)
        except GraphQLOperationError as exc:
            return [GraphQLDriftProblem('parse', file,
                                        http_graphql_document_line(js_text, exc.pos), '', '',
                                        str(exc))]
        items = operations + fragments
    fragments = [op for op in items if op.kind == 'fragment']
    return http_graphql_drift_check([op for op in items if op.kind != 'fragment'],
                                    fragments, types, roots)


def http_graphql_drift_check(operations: list, fragments: list, types: dict,
                             roots: dict | None = None) -> list:
    """
    Match the gathered operations against the schema types; return a list of `GraphQLDriftProblem`.

    Search: match operations against schema types, list of drift problems after a rename, which queries the schema breaks

    Fragments are checked once by their declaration, spreads — by presence; fragment
    cycles do not run infinite this way.
    """
    ctx = _Ctx(types, {**HTTP_GRAPHQL_DRIFT_ROOTS, **(roots or {})},
               {f.name: f for f in fragments if f.name})
    problems = []
    for operation in operations:
        _operation_check(operation, ctx, problems)
    for fragment in fragments:
        _fragment_check(fragment, ctx, problems)
    problems.sort(key=lambda p: (p.file, p.line, p.kind))
    return problems


def main() -> None:
    """CLI: python -m http_.http_graphql_drift SOURCE… --schema FILE [--json] [--limit N]

    Search: graphql drift check from the command line, check queries against schema as cli, run schema drift scan with json output
    """
    parser = argparse.ArgumentParser(description='GraphQL operation drift against the schema')
    parser.add_argument('sources', nargs='+', help='JS files, .graphql or directories')
    parser.add_argument('--schema', required=True,
                        help='schema.graphql or introspection-result JSON')
    parser.add_argument('--json', action='store_true', help='problems as a JSON list')
    parser.add_argument('--limit', type=int, default=10, help='lines in the human-readable output')
    arguments = parser.parse_args()
    types, roots = http_graphql_drift_schema_load(arguments.schema)
    operations, fragments = http_graphql_drift_collect(arguments.sources)
    problems = http_graphql_drift_check(operations, fragments, types, roots)
    if arguments.json:
        print(json.dumps([problem.to_dict() for problem in problems], ensure_ascii=False,
                         indent=1))
    else:
        print(_digest(problems, operations, arguments.limit))
    raise SystemExit(1 if problems else 0)


# ------------------------------------------------------------------ details

class _Ctx:
    """The check's cache: schema types, roots and the fragment registry for the whole run."""

    def __init__(self, types: dict, roots: dict, fragments: dict):
        self.types = types
        self.roots = roots
        self.fragments = fragments
        self.checked_fragments = set()


def _operation_check(operation, ctx: _Ctx, problems: list) -> None:
    if operation.parse_error:
        _add(problems, 'parse', operation, operation.pos, operation.name or operation.kind,
             '', operation.parse_error)
        return
    root = ctx.roots.get(operation.kind)
    if root not in ctx.types:
        _add(problems, 'type', operation, operation.line, operation.name or operation.kind, '',
             f'the schema has no root type {root!r} for {operation.kind}')
        return
    variables = {v.name: v for v in operation.variables}
    for variable in operation.variables:
        _type_known(variable.type, ctx, problems, operation, variable.pos,
                    f'the type of variable ${variable.name}', path=operation.name or operation.kind)
    _selections_walk(operation.selections, root, operation.name or operation.kind,
                     ctx, variables, operation, problems)


def _fragment_check(fragment, ctx: _Ctx, problems: list) -> None:
    if fragment.parse_error:
        _add(problems, 'parse', fragment, fragment.pos, fragment.name or 'fragment', '',
             fragment.parse_error)
        return
    if not fragment.name or fragment.name in ctx.checked_fragments:
        return
    ctx.checked_fragments.add(fragment.name)
    if _opaque(fragment.type_name):
        return
    if _type_known(fragment.type_name, ctx, problems, fragment, fragment.pos,
                   f'the type of fragment {fragment.name}', path=f'fragment {fragment.name}') is None:
        return
    _selections_walk(fragment.selections, fragment.type_name, f'fragment {fragment.name}',
                     ctx, {}, fragment, problems)


def _selections_walk(selections: list, type_name: str, path: str, ctx: _Ctx,
                     variables: dict, operation, problems: list) -> None:
    entry = ctx.types.get(type_name)
    if entry is None and type_name in HTTP_GRAPHQL_DRIFT_BUILTINS:
        entry = {'kind': 'scalar', 'fields': {}}     # a scalar: any field is an error
    if entry is None:
        return
    for selection in selections:
        if isinstance(selection, GraphQLField):
            _field_check(selection, entry, type_name, path, ctx, variables, operation, problems)
        elif isinstance(selection, GraphQLInlineFragment):
            condition = selection.type_name or type_name
            if _opaque(condition) or _type_known(condition, ctx, problems, operation,
                                                selection.pos, 'the inline fragment condition',
                                                path=path) is None:
                continue
            _selections_walk(selection.selections, condition, path, ctx, variables,
                             operation, problems)
        elif isinstance(selection, GraphQLFragmentSpread):
            if _opaque(selection.name) or selection.name in ctx.fragments:
                continue
            _add(problems, 'fragment', operation, selection.pos,
                 operation.name or operation.kind, path,
                 f'fragment {selection.name} is declared nowhere')


def _field_check(field: GraphQLField, entry: dict, type_name: str, path: str, ctx: _Ctx,
                 variables: dict, operation, problems: list) -> None:
    if field.name == '__typename' or _opaque(field.name):
        return
    if entry['kind'] in ('union', 'enum', 'scalar'):
        _add(problems, 'field', operation, field.pos, operation.name or operation.kind,
             f'{path}.{field.response_name}',
             f'field {field.name!r} cannot be selected from {entry["kind"]} {type_name}')
        return
    fields = entry['fields']
    if field.name not in fields:
        _add(problems, 'field', operation, field.pos, operation.name or operation.kind,
             f'{path}.{field.response_name}',
             f'{type_name} has no field {field.name!r}', _suggest(field.name, fields))
        return
    definition = fields[field.name]
    for argument in field.args:
        if argument.name in definition['args']:
            _value_check(argument.value, definition['args'][argument.name],
                         f'{path}.{field.response_name}({argument.name})', ctx, variables,
                         operation, argument.pos, problems)
        else:
            _add(problems, 'argument', operation, argument.pos, operation.name or operation.kind,
                 f'{path}.{field.response_name}({argument.name})',
                 f'{type_name}.{field.name} has no argument {argument.name!r}',
                 _suggest(argument.name, definition['args']))
    returned = _base(definition['type'])
    if _opaque(returned) or not field.selections:
        return
    if _type_known(returned, ctx, problems, operation, field.pos,
                   f'the return type of field {field.name}', path=path) is None:
        return
    _selections_walk(field.selections, returned, f'{path}.{field.response_name}', ctx,
                     variables, operation, problems)


def _value_check(value, expected: str, path: str, ctx: _Ctx, variables: dict,
                 operation, pos: int, problems: list) -> None:
    if _opaque(expected) or not expected:
        return
    if value.kind == 'variable':
        variable = variables.get(value.value)
        if variable is None:
            _add(problems, 'variable', operation, value.pos, operation.name or operation.kind,
                 path, f'variable ${value.value} is not declared')
            return
        if _opaque(_base(variable.type)):
            return
        reason = _variable_compatible(variable, expected)
        if reason:
            _add(problems, 'variable type', operation, value.pos,
                 operation.name or operation.kind, path,
                 f'${variable.name}: {variable.type} against {expected} — {reason}',
                 _suggest(_base(variable.type), ctx.types))
        return
    if _opaque(_base(expected)):
        return
    entry = ctx.types.get(_base(expected))
    if value.kind == 'list':
        item_type = expected[1:-1] if expected.startswith('[') else expected
        for item in value.items:
            _value_check(item, item_type, path, ctx, variables, operation, item.pos, problems)
        return
    if value.kind == 'object':
        if entry is None:
            return
        if entry['kind'] != 'input':
            _add(problems, 'type', operation, pos, operation.name or operation.kind, path,
                 f'the literal {path} is applied to a non-input type ({entry["kind"]} {_base(expected)})')
            return
        for item in value.items:
            if _opaque(item.name):
                continue
            if item.name not in entry['fields']:
                _add(problems, 'input field', operation, item.pos,
                     operation.name or operation.kind, f'{path}.{item.name}',
                     f'{entry["kind"]} {_base(expected)} has no field {item.name!r}',
                     _suggest(item.name, entry['fields']))
            else:
                _value_check(item.value, entry['fields'][item.name]['type'],
                             f'{path}.{item.name}', ctx, variables, operation, item.pos,
                             problems)


def _variable_compatible(variable, expected: str) -> str:
    """Why the variable's type does not pass into the `expected` argument; '' — compatible."""
    def walk(var_t: str, arg_t: str) -> str:
        if arg_t.endswith('!'):
            if var_t.endswith('!'):
                return walk(var_t[:-1], arg_t[:-1])
            if variable.default is not None:
                return walk(var_t, arg_t[:-1])
            return 'the argument wants a non-null type, the variable allows null'
        if var_t.endswith('!'):
            return walk(var_t[:-1], arg_t)
        if arg_t.startswith('['):
            if not var_t.startswith('['):
                return 'the argument is a list, the variable is not'
            return walk(var_t[1:-1], arg_t[1:-1])
        if var_t.startswith('['):
            return 'the variable is a list, the argument is not'
        return '' if var_t == arg_t else 'different base types'

    return walk(variable.type, expected)


def _type_known(type_str: str, ctx: _Ctx, problems: list, operation, pos: int,
                what: str, path: str) -> str | None:
    """Check that the string's base type exists in the schema; return its name or None."""
    base = _base(type_str)
    if _opaque(base) or base in HTTP_GRAPHQL_DRIFT_BUILTINS or base in ctx.types:
        return base
    _add(problems, 'type', operation, pos, operation.name or operation.kind, path,
         f'{what}: type {base!r} is unknown to the schema', _suggest(base, ctx.types))
    return None


def _add(problems: list, kind: str, operation, pos: int, operation_name: str, path: str,
         message: str, suggestion: str = '') -> None:
    problems.append(GraphQLDriftProblem(
        kind=kind, file=operation.file, line=_operation_line(operation, pos),
        operation=operation_name, path=path, message=message, suggestion=suggestion))


def _operation_line(operation, pos: int) -> int:
    return operation.text.count('\n', 0, min(pos, len(operation.text))) + 1


def _suggest(name: str, candidates) -> str:
    """The closest-by-spelling name from the schema; an empty line — if there is nothing similar."""
    names = list(candidates)
    for needle, pool in ((name, names),
                         (name.lower(), {c.lower(): c for c in names}),
                         (name.replace('_', '').lower(),
                          {c.replace('_', '').lower(): c for c in names})):
        keys = list(pool) if isinstance(pool, dict) else pool
        found = difflib.get_close_matches(needle, keys, n=5, cutoff=0.6)
        # a clean shortening of the name is almost always a different type; on a rename
        # a candidate that does not sit inside the original name is more useful
        better = [c for c in found if c.casefold() not in needle.casefold()
                  and needle.casefold() not in c.casefold()]
        if better:
            return pool[better[0]] if isinstance(pool, dict) else better[0]
        if found:
            return pool[found[0]] if isinstance(pool, dict) else found[0]
    return ''


def _opaque(name: str) -> bool:
    return bool(name) and name.startswith(HTTP_GRAPHQL_DRIFT_INTERP_PREFIX)


def _base(type_str: str) -> str:
    return re.sub(r'[\[\]!\s]', '', type_str)


def _source_files(path: Path) -> list:
    if path.is_file():
        return [path]
    found = []
    for candidate in sorted(path.rglob('*')):
        if any(part in HTTP_GRAPHQL_DRIFT_SKIP_DIRS for part in candidate.relative_to(path).parts):
            continue
        if candidate.is_file() and candidate.suffix.lower() in (
                HTTP_GRAPHQL_DRIFT_JS_EXTS | HTTP_GRAPHQL_DRIFT_GRAPHQL_EXTS) \
                and not candidate.name.endswith('.min.js'):
            found.append(candidate)
    return found


def _digest(problems: list, operations: list, limit: int) -> str:
    files = len({p.file for p in problems})
    lines = [f'operations checked: {len(operations)}, problems: {len(problems)}'
             + (f' in {files} files' if problems else '')]
    lines += [f'{p.file}:{p.line}  {p.kind}  {p.path or p.operation}  {p.message}'
              + (f' (hint: {p.suggestion})' if p.suggestion else '')
              for p in problems[:limit]]
    if len(problems) > limit:
        lines.append(f'… another {len(problems) - limit}')
    return '\n'.join(lines)


if __name__ == '__main__':
    main()
