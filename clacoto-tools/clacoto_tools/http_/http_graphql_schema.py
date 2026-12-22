"""
A GraphQL schema from an SDL file: what mutations and queries can do, without introspection.

Search: graphql schema from an sdl file, what can this mutation do without introspection, find the mutation name in a schema
Documentation: http_graphql

Servers close introspection (`introspection disabled`), and guessing mutation names by
trying them through is an evening. If a client or server source with `schema.graphql` lies
nearby, the whole schema is already on disk: this module parses it (without `graphql-core`,
with one regex over blocks) and answers the questions "which mutations exist", "what does
`deleteX` have in its arguments", "what is `FooInput` made of".

    python -m http_.http_graphql_schema schema.graphql                       # mutations and queries
    python -m http_.http_graphql_schema schema.graphql --find cascad         # substring search
    python -m http_.http_graphql_schema schema.graphql --show createClearer  # signature + input types

⚠ The schema file can lag behind the server: check the file's commit date and a trial query
(`Cannot query field` — the field is not on the server).
"""
import argparse
import json
import re
from pathlib import Path

HTTP_GRAPHQL_SCHEMA_BLOCK_RE = re.compile(
    r'^\s*(extend\s+)?(type|input|interface|enum|union|scalar)\s+(\w+)([^{\n]*)(?:\{|$)', re.M)
HTTP_GRAPHQL_SCHEMA_FIELD_RE = re.compile(
    r'(\w+)\s*(?:\(([^)]*)\))?\s*:\s*([^\s@=][^=\n@]*)')
HTTP_GRAPHQL_SCHEMA_ROOTS = ('Query', 'Mutation', 'Subscription')
HTTP_GRAPHQL_SCHEMA_INTROSPECTION_BUILTINS = {'Int', 'Float', 'String', 'Boolean', 'ID'}


def http_graphql_schema_parse(sdl: str) -> dict:
    """
    Parse SDL text into a dictionary of types.

    Search: parse graphql sdl into types, schema text to a dict of types, read an sdl file

    Args:
        sdl: the `schema.graphql` content.

    Returns:
        `{name: {'kind': 'type'|'input'|'enum'|..., 'fields': {field: {'args': {name: type},
        'type': type}}, 'values': [enum values]}}`. Descriptions and comments are dropped.
    """
    text = re.sub(r'"""(?:.|\n)*?"""', '', sdl)
    text = re.sub(r'^\s*"(?:[^"\\\n]|\\.)*"\s*$', '', text, flags=re.M)
    text = re.sub(r'#[^\n]*', '', text)
    types = {}
    for match in HTTP_GRAPHQL_SCHEMA_BLOCK_RE.finditer(text):
        _extend, kind, name, _rest = match.groups()
        entry = types.setdefault(name, {'kind': kind, 'fields': {}, 'values': []})
        if not match.group(0).rstrip().endswith('{'):
            continue
        body = _http_graphql_schema_body(text, match.end())
        if kind == 'enum':
            entry['values'] += re.findall(r'\w+', body)
            continue
        for field in HTTP_GRAPHQL_SCHEMA_FIELD_RE.finditer(body):
            fname, args, ftype = field.groups()
            entry['fields'][fname] = {'args': _http_graphql_schema_args(args or ''),
                                      'type': ftype.strip().rstrip(',')}
    return types


def http_graphql_schema_find(types: dict, text: str, roots: tuple = HTTP_GRAPHQL_SCHEMA_ROOTS) -> list:
    """
    A substring search (case-insensitive): root types' fields and the types themselves.

    Search: search the graphql schema by substring, what fields match this word, find the mutation or type in a schema

    Returns:
        Strings like `Mutation.deleteClearer(clearerUuid: ID!): Clearer` and `input ManualCascadingInput`.
    """
    needle = text.lower()
    found = []
    for root in roots:
        for fname, field in types.get(root, {}).get('fields', {}).items():
            if needle in fname.lower():
                found.append(f'{root}.{_http_graphql_schema_signature(fname, field)}')
    for name, entry in types.items():
        if name not in roots and needle in name.lower():
            found.append(f'{entry["kind"]} {name}')
    return found


def http_graphql_schema_show(types: dict, name: str, depth: int = 2) -> str:
    """
    A root field's description (`createClearer`) or a type's (`ClearerInput`) with input types expanded.

    Search: describe a graphql root field or type, expand input types of a mutation, what does this api field take

    Args:
        name: a Query/Mutation field's name or a type.
        depth: how many levels to expand nested input/enum.

    Raises:
        KeyError: the schema has neither such a field nor such a type.
    """
    for root in HTTP_GRAPHQL_SCHEMA_ROOTS:
        field = types.get(root, {}).get('fields', {}).get(name)
        if field:
            lines = [f'{root}.{_http_graphql_schema_signature(name, field)}']
            seen = set()
            for tname in [*field['args'].values(), field['type']]:
                lines += _http_graphql_schema_expand(types, _http_graphql_schema_base(tname),
                                                     depth, seen)
            return '\n'.join(lines)
    if name in types:
        return '\n'.join(_http_graphql_schema_expand(types, name, depth, set()))
    raise KeyError(f'the schema has neither field {name!r} nor type {name!r}')


def http_graphql_schema_from_introspection(introspection: dict | str) -> str:
    """
    From an introspection result (an `{__schema{…}}` answer or a JSON file) build SDL text.

    Search: sdl text from introspection result, introspection json to graphql file, dump the live schema to text

    Needed when a server with open introspection gives the schema as JSON only, while the
    pipeline downstream lives on SDL (`http_graphql_schema_parse`, `http_graphql_drift`);
    offline, without touching the network — an already downloaded file is converted.

    Args:
        introspection: a dict or a JSON string: the whole answer, `data`, or `__schema` itself.

    Returns:
        SDL text: a `schema {…}` block with the roots, then the types (service `__*` and
        builtin scalars are omitted).

    Raises:
        ValueError: the JSON has no `__schema` — this is not an introspection result.
    """
    raw = json.loads(introspection) if isinstance(introspection, str) else introspection
    schema = _introspection_schema(raw)
    lines = []
    roots = {}
    for key, attribute in (('query', 'queryType'), ('mutation', 'mutationType'),
                           ('subscription', 'subscriptionType')):
        if schema.get(attribute):
            roots[key] = schema[attribute]['name']
    if roots:
        lines.append('schema {' + ''.join(f' {key}: {name}' for key, name in roots.items())
                     + ' }')
    for entry in schema.get('types') or []:
        lines += _introspection_type_block(entry)
    return '\n'.join(lines) + '\n'


# ------------------------------------------------------------------- private functions

def _introspection_schema(raw: dict) -> dict:
    """Pull `__schema` out of the answer: whole, from `data`, or `__schema` itself."""
    candidates = (raw, raw.get('data'), (raw.get('data') if isinstance(raw.get('data'), dict)
                                         else raw).get('__schema'), raw.get('__schema'))
    for node in candidates:
        if isinstance(node, dict) and '__schema' in node:
            return node['__schema']
    raise ValueError('the passed JSON has no __schema — it is not an introspection result')


def _introspection_type_ref(ref: dict) -> str:
    """`{'kind': 'NON_NULL', 'ofType': …}` → `Foo!`; recursively over ofType."""
    if not ref:
        return ''
    kind, inner = ref.get('kind'), ref.get('ofType')
    if kind == 'NON_NULL':
        return _introspection_type_ref(inner) + '!'
    if kind == 'LIST':
        return f'[{_introspection_type_ref(inner)}]'
    return ref.get('name') or ''


def _introspection_field_line(field: dict, input_style: bool = False) -> str:
    """An SDL line for a field: `name(args): Type`; for input — without arguments."""
    args = ''
    if not input_style and field.get('args'):
        rendered = []
        for arg in field['args']:
            piece = f"{arg['name']}: {_introspection_type_ref(arg['type'])}"
            if arg.get('defaultValue') is not None:
                piece += f" = {arg['defaultValue']}"
            rendered.append(piece)
        args = f"({', '.join(rendered)})"
    return f"{field['name']}{args}: {_introspection_type_ref(field['type'])}"


def _introspection_type_block(entry: dict) -> list:
    """An SDL block of one introspected type; empty — if there is nothing to print."""
    kind, name = entry.get('kind'), entry.get('name')
    if not name or name.startswith('__') or name in HTTP_GRAPHQL_SCHEMA_INTROSPECTION_BUILTINS:
        return []
    head, body = [], []
    if entry.get('description'):
        head.append(f'"""{entry["description"]}"""')
    if kind == 'SCALAR':
        return [*head, f'scalar {name}']
    if kind == 'ENUM':
        return [*head, f'enum {name} {{',
                *[f"  {value['name']}" for value in entry.get('enumValues') or []], '}']
    if kind == 'UNION':
        members = ' | '.join(m['name'] for m in entry.get('possibleTypes') or [])
        return [*head, f'union {name} = {members}'] if members else []
    interfaces = entry.get('interfaces') or []
    tail = ' implements ' + ' & '.join(i['name'] for i in interfaces) if interfaces else ''
    prefix = {'INPUT_OBJECT': 'input', 'OBJECT': 'type'}.get(kind, kind.lower())
    for field in entry.get('fields') or entry.get('inputFields') or []:
        body.append(f"  {_introspection_field_line(field, kind == 'INPUT_OBJECT')}")
    return [*head, f'{prefix} {name}{tail} {{', *body, '}']


def _http_graphql_schema_body(text: str, start: int) -> str:
    """A block's body from the position after `{` to the matching `}`."""
    level = 1
    for index in range(start, len(text)):
        level += (text[index] == '{') - (text[index] == '}')
        if not level:
            return text[start:index]
    return text[start:]


def _http_graphql_schema_args(raw: str) -> dict:
    """`a: ID!, b: [String!] = []` → `{'a': 'ID!', 'b': '[String!]'}`."""
    args = {}
    for part in re.split(r',(?![^\[]*\])', raw.replace('\n', ' ')):
        if '{' in part or '}' in part:      # an object literal in the default — not two arguments
            continue
        if ':' in part:
            key, value = part.split(':', 1)
            args[key.strip()] = value.split('=')[0].strip()
    return args


def _http_graphql_schema_signature(name: str, field: dict) -> str:
    args = ', '.join(f'{key}: {value}' for key, value in field['args'].items())
    return f'{name}({args}): {field["type"]}' if args else f'{name}: {field["type"]}'


def _http_graphql_schema_base(type_name: str) -> str:
    """`[Foo!]!` → `Foo`."""
    return re.sub(r'[\[\]!]', '', type_name)


def _http_graphql_schema_expand(types: dict, name: str, depth: int, seen: set,
                                indent: str = '  ') -> list:
    """Lines with input/type fields or enum values; what was already shown is not repeated."""
    entry = types.get(name)
    if not entry or name in seen or entry['kind'] == 'scalar':
        return []
    seen.add(name)
    if entry['kind'] == 'enum':
        return [f'{indent}enum {name}: {" | ".join(entry["values"])}']
    lines = [f'{indent}{entry["kind"]} {name}']
    for fname, field in entry['fields'].items():
        lines.append(f'{indent}  {_http_graphql_schema_signature(fname, field)}')
    if depth > 0 and entry['kind'] == 'input':
        for field in entry['fields'].values():
            lines += _http_graphql_schema_expand(types, _http_graphql_schema_base(field['type']),
                                                 depth - 1, seen, indent + '  ')
    return lines


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description='a GraphQL schema from an SDL file')
    _P.add_argument('file', help='a path to schema.graphql')
    _P.add_argument('--find', default='', help='a substring in a Query/Mutation field or type name')
    _P.add_argument('--show', default='', help='a field or a type: the signature and input types')
    _P.add_argument('--depth', type=int, default=2, help='the depth of expanding input types')
    _C = _P.parse_args()
    _types = http_graphql_schema_parse(Path(_C.file).read_text(encoding='utf-8'))
    if _C.show:
        try:
            print(http_graphql_schema_show(_types, _C.show, _C.depth))
        except KeyError as exc:
            raise SystemExit(f'error: {exc.args[0]}')
    elif _C.find:
        print('\n'.join(http_graphql_schema_find(_types, _C.find)) or 'nothing found')
    else:
        for _root in HTTP_GRAPHQL_SCHEMA_ROOTS:
            _names = sorted(_types.get(_root, {}).get('fields', {}))
            if _names:
                print(f'{_root} ({len(_names)}): {" ".join(_names)}')
