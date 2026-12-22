"""
A GraphQL document: parse a query's text into a structure without graphql-core.

Search: parse a graphql document without graphql core, graphql query text into a structure, operations and fragments from query text
Documentation: http_graphql

A query can be checked against a schema only once the tree is pulled out of the text:
fields, aliases, arguments, fragments and variables — with positions, so the report can
name the line. Pulling `graphql-core` in for this is too heavy a dependency for what is
needed (parsing only), so here is a small tokenizer + recursive descent: it holds queries,
fragments (named and inline), variables with defaults, literals (nested objects and
lists), skips directives, and reads block strings from triple quotes.

Positions in nodes — offsets in the document's text; the line is counted by
`http_graphql_document_line(text, pos)`.

⚠ The parsing is formal-syntactic: the module does not check semantics (`$v` without a
declaration, duplicate aliases) — that is `http_graphql_drift`'s work.
"""
from dataclasses import dataclass, field as _dc_field
import re

HTTP_GRAPHQL_DOCUMENT_TOKEN_RE = re.compile(r'''
    (?P<ws>[\s,]+)
  | (?P<comment>\#[^\n]*)
  | (?P<spread>\.\.\.)
  | (?P<string>"""(?:[^"]|"(?!"""))*"""|"(?:[^"\\\n]|\\[^\n])*")
  | (?P<number>-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)
  | (?P<var>\$[_A-Za-z\u00a0-\uffff][\w\u00a0-\uffff]*)
  | (?P<name>[_A-Za-z\u00a0-\uffff][\w\u00a0-\uffff]*)
  | (?P<punct>[{}()\[\]:!@=&|])
''', re.X)

HTTP_GRAPHQL_DOCUMENT_KEYWORDS = ('query', 'mutation', 'subscription', 'fragment')
HTTP_GRAPHQL_DOCUMENT_INTERP_RE = re.compile(r'_interp_\d+_')


class GraphQLOperationError(ValueError):
    """The text does not parse as a GraphQL document; `.pos` — the spot of the error."""

    def __init__(self, message: str, pos: int = 0):
        super().__init__(message)
        self.pos = pos


# ------------------------------------------------------------- the document's structure

@dataclass
class GraphQLValue:
    """An argument's value: kind ∈ scalar|enum|variable|list|object; items — the content."""
    kind: str
    value: object = None
    items: list = _dc_field(default_factory=list)
    pos: int = 0


@dataclass
class GraphQLArgument:
    name: str
    value: GraphQLValue
    pos: int = 0


@dataclass
class GraphQLField:
    name: str
    alias: str = ''
    args: list = _dc_field(default_factory=list)
    selections: list = _dc_field(default_factory=list)
    pos: int = 0

    @property
    def response_name(self) -> str:
        return self.alias or self.name


@dataclass
class GraphQLFragmentSpread:
    name: str
    pos: int = 0


@dataclass
class GraphQLInlineFragment:
    type_name: str = ''
    selections: list = _dc_field(default_factory=list)
    pos: int = 0


@dataclass
class GraphQLVariable:
    name: str
    type: str = ''
    default: GraphQLValue | None = None
    pos: int = 0


@dataclass
class GraphQLOperation:
    """One document: kind ∈ query|mutation|subscription|fragment."""
    kind: str
    name: str = ''
    type_name: str = ''                      # only for kind == 'fragment'
    variables: list = _dc_field(default_factory=list)
    selections: list = _dc_field(default_factory=list)
    pos: int = 0                             # the start's offset in .text
    text: str = ''
    file: str = ''
    parse_error: str = ''

    @property
    def line(self) -> int:
        """The line number (1-based) of the operation's start in its .text."""
        return self.text.count('\n', 0, self.pos) + 1


# ------------------------------------------------------------- public parsing

def http_graphql_document_parse(text: str) -> tuple[list, list]:
    """
    Parse the document's text into (operations, fragments) — nodes with positions in the text.

    Search: parse graphql text into operations and fragments, graphql query to nodes with positions, build a graphql ast from text

    Args:
        text: the content of `query X { ... }` (several definitions in a row are fine).

    Raises:
        GraphQLOperationError: the syntax did not line up; `.pos` — the offset in the text.
    """
    tokens = _tokenize(text)
    parser = _Parser(tokens, text)
    return parser.document()


def http_graphql_document_line(text: str, pos: int) -> int:
    """The line number (1-based) for the offset pos in text.

    Search: line number for an offset in text, where in the file is this graphql position, offset to line for reports
    """
    return text.count('\n', 0, pos) + 1


# ------------------------------------------------------------------ details

class _Parser:
    """A recursive descent over the token list; a node's position is its first token's pos."""

    def __init__(self, tokens: list, text: str):
        self._tokens = tokens
        self._text = text
        self._at = 0

    # -- document

    def document(self) -> tuple[list, list]:
        operations, fragments = [], []
        while True:
            token = self._peek()
            if token is None:
                break
            if token[0] == 'punct' and token[1] == '{':
                operations.append(self.operation('query', token[2]))
                continue
            if token[0] == 'string':      # a description before the definition — not part of the query
                self._at += 1
                continue
            if token[0] != 'name':
                raise GraphQLOperationError('an operation definition was expected', token[2])
            keyword = token[1]
            if keyword not in HTTP_GRAPHQL_DOCUMENT_KEYWORDS:
                raise GraphQLOperationError(f'not an operation definition: {keyword!r}', token[2])
            self._at += 1
            if keyword == 'fragment':
                fragments.append(self.fragment(token[2]))
            else:
                operations.append(self.operation(keyword, token[2]))
        return operations, fragments

    def operation(self, kind: str, pos: int) -> GraphQLOperation:
        operation = GraphQLOperation(kind=kind, pos=pos, text=self._text)
        token = self._peek()
        if token and token[0] == 'name' and token[1] not in ('on',):
            operation.name = self._name()
        while self._interp():                       # `query X ${appended} {` — the name is already eaten
            pass
        if self._punct('('):
            while not self._punct(')'):
                token = self._next()
                if token[0] != 'var':
                    raise GraphQLOperationError('a variable was expected', token[2])
                self._expect_punct(':')
                type_name = self.type()
                default = self.value() if self._punct('=') else None
                operation.variables.append(GraphQLVariable(name=token[1][1:], type=type_name,
                                                          default=default, pos=token[2]))
                if not self._peek():
                    raise GraphQLOperationError('an unclosed variable list', len(self._text))
        self._directives()
        operation.selections = self.selections()
        return operation

    def fragment(self, pos: int) -> GraphQLOperation:
        operation = GraphQLOperation(kind='fragment', pos=pos, text=self._text)
        operation.name = self._name()
        if not self._keyword('on'):
            raise GraphQLOperationError('the fragment is missing on', pos)
        operation.type_name = self._name()
        self._directives()
        operation.selections = self.selections()
        return operation

    # -- body

    def selections(self) -> list:
        self._expect_punct('{')
        items = []
        while not self._punct('}'):
            token = self._peek()
            if token is None:
                raise GraphQLOperationError('an unclosed selection', len(self._text))
            if token[0] == 'string':      # a description string before a field — not a selection
                self._at += 1
                continue
            if token[0] == 'spread':
                self._at += 1
                items.append(self._fragment_part(token[2]))
                continue
            if token[0] != 'name':
                raise GraphQLOperationError(f'stray {token[1]!r} in the selection', token[2])
            items.append(self._field())
        return items

    def selections_rest(self) -> list:
        """A selection whose `{` is already taken off."""
        self._at -= 1
        return self.selections()

    def value(self) -> GraphQLValue:
        token = self._peek()
        if token is None:
            raise GraphQLOperationError('the value was not found', len(self._text))
        kind, raw, pos = token
        if kind == 'var':
            self._at += 1
            return GraphQLValue(kind='variable', value=raw[1:], pos=pos)
        if kind == 'punct' and raw == '[':
            self._at += 1
            items = []
            while not self._punct(']'):
                items.append(self.value())
            return GraphQLValue(kind='list', items=items, pos=pos)
        if kind == 'punct' and raw == '{':
            self._at += 1
            items = []
            while not self._punct('}'):
                key_pos = self._peek()[2] if self._peek() else len(self._text)
                name = self._name()
                self._expect_punct(':')
                items.append(GraphQLArgument(name=name, value=self.value(), pos=key_pos))
            return GraphQLValue(kind='object', items=items, pos=pos)
        self._at += 1
        if kind == 'string':
            return GraphQLValue(kind='scalar', value=_unquote(raw), pos=pos)
        if kind == 'number':
            return GraphQLValue(kind='scalar', value=float(raw) if '.' in raw or 'e' in raw.lower()
                                else int(raw), pos=pos)
        if kind == 'name':
            if raw in ('true', 'false', 'null'):
                scalar = {'true': True, 'false': False, 'null': None}[raw]
                return GraphQLValue(kind='scalar', value=scalar, pos=pos)
            return GraphQLValue(kind='enum', value=raw, pos=pos)
        raise GraphQLOperationError(f'the value was not recognized: {raw!r}', pos)

    def type(self) -> str:
        """`[Foo!]!` → a string of the `[Foo!]!` shape."""
        if self._punct('['):
            inner = self.type()
            self._expect_punct(']')
            base = f'[{inner}]'
        else:
            base = self._name()
        return base + ('!' if self._punct('!') else '')

    # -- the token stream and the helpers

    def _peek(self) -> tuple | None:
        return self._tokens[self._at] if self._at < len(self._tokens) else None

    def _next(self) -> tuple:
        token = self._peek()
        if token is None:
            raise GraphQLOperationError('the document ran out', len(self._text))
        self._at += 1
        return token

    def _keyword(self, word: str) -> bool:
        token = self._peek()
        if token and token[0] == 'name' and token[1] == word:
            self._at += 1
            return True
        return False

    def _interp(self) -> bool:
        """Skip the token `http_graphql_script` replaced `${…}` with."""
        token = self._peek()
        if token and token[0] == 'name' and HTTP_GRAPHQL_DOCUMENT_INTERP_RE.match(token[1]):
            self._at += 1
            return True
        return False

    def _punct(self, char: str) -> bool:
        token = self._peek()
        if token and token[0] == 'punct' and token[1] == char:
            self._at += 1
            return True
        return False

    def _expect_punct(self, char: str) -> None:
        if not self._punct(char):
            token = self._peek()
            raise GraphQLOperationError(f'{char!r} was expected', token[2] if token else len(self._text))

    def _name(self) -> str:
        token = self._peek()
        if not token or token[0] != 'name':
            raise GraphQLOperationError('a name was expected', token[2] if token else len(self._text))
        self._at += 1
        return token[1]

    def _fragment_part(self, pos: int):
        token = self._peek()
        if token is None or (token[0] == 'punct' and token[1] == '{'):
            return GraphQLInlineFragment(type_name='', selections=self.selections(), pos=pos)
        if token[0] == 'name' and token[1] == 'on':
            self._at += 1
            return GraphQLInlineFragment(type_name=self._name(),
                                         selections=self.selections(), pos=pos)
        self._directives()
        return GraphQLFragmentSpread(name=self._name(), pos=pos)

    def _field(self) -> GraphQLField:
        token = self._next()
        field = GraphQLField(name=token[1], pos=token[2])
        if self._punct(':'):
            field.alias = field.name
            field.name = self._name()
        if self._punct('('):
            while not self._punct(')'):
                arg_pos = self._peek()[2] if self._peek() else len(self._text)
                name = self._name()
                self._expect_punct(':')
                field.args.append(GraphQLArgument(name=name, value=self.value(), pos=arg_pos))
                if not self._peek():
                    raise GraphQLOperationError('unclosed arguments', len(self._text))
        self._directives()
        if self._punct('{'):
            field.selections = self.selections_rest()
        return field

    def _directives(self) -> None:
        while self._punct('@'):
            self._name()
            if self._punct('('):
                depth = 1
                while depth:
                    token = self._next()
                    if token[0] == 'punct':
                        depth += token[1] == '('
                        depth -= token[1] == ')'


def _tokenize(text: str) -> list:
    tokens, pos = [], 0
    while pos < len(text):
        match = HTTP_GRAPHQL_DOCUMENT_TOKEN_RE.match(text, pos)
        if not match:
            raise GraphQLOperationError(
                f'the symbol was not parsed: {text[pos:pos + 12]!r}', pos)
        pos = match.end()
        if match.lastgroup not in ('ws', 'comment'):
            tokens.append((match.lastgroup, match.group(), match.start()))
    return tokens


def _unquote(raw: str) -> str:
    if raw.startswith('"""'):
        return raw[3:-3].replace('\\"""', '"""')
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t', 'r': '\r', 'b': '\b',
                                       'f': '\f', '"': '"', '/': '/', '\\': '\\'
                                       }.get(m.group(1), m.group(1))
                  if m.group(1) != 'u' else chr(int(m.group(0)[2:], 16)), raw[1:-1])


if __name__ == '__main__':
    import argparse
    import sys

    _P = argparse.ArgumentParser(description='parse a GraphQL document by structure')
    _P.add_argument('file', nargs='?', help='a .graphql file; without it — stdin')
    _C = _P.parse_args()
    _text = sys.stdin.read() if not _C.file else open(_C.file, encoding='utf-8').read()
    try:
        _ops, _frags = http_graphql_document_parse(_text)
    except GraphQLOperationError as exc:
        raise SystemExit(f'error on line {http_graphql_document_line(_text, exc.pos)}: {exc}')
    for _op in _ops + _frags:
        print(f'{_op.kind} {_op.name} (line {_op.line}, '
              f'fields {len(_op.selections)}, variables {len(_op.variables)})')
