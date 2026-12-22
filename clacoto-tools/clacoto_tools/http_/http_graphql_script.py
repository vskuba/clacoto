"""
GraphQL operations from a JS file: gather queries from template strings, tags and literals.

Search: graphql queries hidden in js files, pull queries from template strings and tags, operations inside a front end repository
Documentation: http_graphql

In e2e repositories queries live not in `.graphql` but in JS: `export const q =
"query title in a template string"`, `gql` with a tag, sometimes a plain string
`"query …"`. This module pulls out their texts with a binding to the file and line — from
there the text goes into `http_graphql_document` / `http_graphql_drift`.

Interpolations `${…}` are cut out into unparsable chunks and replaced with a token
`_interp_N_`: the query's syntax does not break from it, and the schema check treats such
a spot as opaque and raises no false errors.

⚠ Template strings are searched with a regex: a string with a back tick inside quotes or a
multiline interpolation `${ … }` may shift the lines inside a query — for e2e repositories
this is rare, but the line numbering lies then.
"""
import re
from pathlib import Path

from clacoto_tools.http_.http_graphql_document import GraphQLOperation, GraphQLOperationError, \
    http_graphql_document_parse

HTTP_GRAPHQL_SCRIPT_TEMPLATE_RE = re.compile(r'`(?:[^`\\]|\\.)*`')
HTTP_GRAPHQL_SCRIPT_QUOTED_RE = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')
HTTP_GRAPHQL_SCRIPT_START_RE = re.compile(
    r'^\s*(query|mutation|subscription|fragment)\b(?:\s+([A-Za-z_]\w*))?')
HTTP_GRAPHQL_SCRIPT_INTERP_RE = re.compile(r'\$\{')


def http_graphql_script_operations(js_text: str, file: str = '') -> list:
    """
    Pull GraphQL operations (and fragments) out of JS text: the texts with the file and line.

    Search: extract graphql from js text, queries from template strings with lines, find graphql inside js files

    Args:
        js_text: the file's whole content.
        file: the path for the report; not written into the text.

    Returns:
        `GraphQLOperation` with `.text` = the query's text (with a padding indent up to
        the file's line) and `.parse_error` if the body did not parse.
    """
    found = []
    for regex, offset in ((HTTP_GRAPHQL_SCRIPT_TEMPLATE_RE, 1), (HTTP_GRAPHQL_SCRIPT_QUOTED_RE, 1)):
        for match in regex.finditer(js_text):
            body = match.group(0)[offset:-1]
            start = HTTP_GRAPHQL_SCRIPT_START_RE.match(body)
            if not start:
                continue
            found.extend(_operations_from_body(body, start.group(1), start.group(2) or '',
                                               js_text, match.start() + offset, file))
    return found


def http_graphql_script_operations_from_path(path: str) -> list:
    """The same for a file on disk; reads only the content, writes nothing.

    Search: extract graphql from a js file path, read only collect operations, queries of one file on disk
    """
    return http_graphql_script_operations(Path(path).read_text(encoding='utf-8'), str(path))


# ------------------------------------------------------------------ details

def _operations_from_body(body: str, keyword: str, name: str, js_text: str, body_at: int,
                          file: str) -> list:
    """Parse one query body; we translate positions into file lines with padding of \\n."""
    masked = _interpolations_mask(body)
    combined = '\n' * js_text.count('\n', 0, body_at) + masked
    try:
        operations, fragments = http_graphql_document_parse(combined)
    except GraphQLOperationError as exc:
        return [GraphQLOperation(kind=keyword, name=name, text=combined, pos=exc.pos, file=file,
                                 parse_error=str(exc))]
    for item in operations + fragments:
        item.file = file
    return operations + fragments


def _interpolations_mask(body: str) -> str:
    """`${ … }` → `_interp_N_` (keeping the line breaks inside the interpolation)."""
    parts, count, pos = [], 0, 0
    while True:
        hit = HTTP_GRAPHQL_SCRIPT_INTERP_RE.search(body, pos)
        if not hit:
            parts.append(body[pos:])
            break
        end = _block_end(body, hit.end())
        count += 1
        chunk = body[hit.start():end]
        parts.append(body[pos:hit.start()] + '\n' * chunk.count('\n') + f'_interp_{count}_')
        pos = end
    return ''.join(parts)


def _block_end(body: str, start: int) -> int:
    """The position after the interpolation's closing `}`; we count `{` nested."""
    level = 1
    for index in range(start, len(body)):
        level += (body[index] == '{') - (body[index] == '}')
        if not level:
            return index + 1
    return len(body)


if __name__ == '__main__':
    import argparse

    _P = argparse.ArgumentParser(description='gather GraphQL operations from JS')
    _P.add_argument('file', help='a JS file')
    _C = _P.parse_args()
    for _op in http_graphql_script_operations_from_path(_C.file):
        _state = f" — did not parse: {_op.parse_error}" if _op.parse_error else ''
        print(f'{_op.file}:{_op.line}  {_op.kind} {_op.name or "(no name)"}{_state}')
