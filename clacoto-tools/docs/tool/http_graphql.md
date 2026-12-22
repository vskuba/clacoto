# HTTP GraphQL — post a query, parse a document, read an SDL schema, extract operations from JS

> Send a GraphQL query without shell quoting, inspect a schema file offline, and pull operation texts out of JavaScript.

Search: post graphql query without escaping, parse graphql document offline, read graphql sdl schema, extract graphql operations from javascript, graphql introspection disabled

## 1. What it is for

Four modules share the GraphQL text work. `http_graphql` posts a query and returns the parsed
answer, including `errors` as data. `http_graphql_document` parses a document into operations,
fragments, variables, and literals without `graphql-core`. `http_graphql_schema` reads an SDL
file and finds a mutation or type. `http_graphql_script` pulls operation texts from a JS file,
leaving interpolation chunks as placeholders.

`http_graphql_post` answers `{data, errors, raw}` — `errors` is an empty list on a clean
answer, and an HTTP error whose body is JSON containing `errors` (a field the server does not
know) arrives as a value, not as an exception; an unreachable endpoint or a non-JSON body is a
`ValueError` with the first 200 characters of the text. The parser's nodes carry their offset in
the text (`.line`, or `http_graphql_document_line`), an alias lives in `GraphQLField.alias` with
`response_name` naming the answer's key, and argument values are `scalar`, `enum`, `variable`,
`list` or `object`; directives are read past and kept nowhere.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql https://api.example/graphql '{ viewer { login } }' -H "Authorization: Bearer $TOKEN"
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_document schema.graphql
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_schema schema.graphql --find account
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_schema schema.graphql --show updateAccount --depth 2
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_script src/client.js
```

`http_graphql` accepts `--vars '{"id": 42}'` and a repeatable `-H "Name: value"`; it prints `data` (cut to 4000 characters) and exits 4 when the answer came back with `errors`. The schema tool takes `--depth` for input types (2 by default) and without `--find` or `--show` prints the root types with their field names. The script tool prints one line per operation — `file:line  kind name` — and names a parse failure on that line. From Python, `http_graphql_schema_from_introspection` turns a saved introspection answer (the whole reply, `data`, or `__schema` itself) into SDL text offline, which is what feeds `http_graphql_schema_parse` when the server gives JSON only.

## 3. Worked example

When introspection is disabled but a schema file is checked in, read it offline before probing
the server:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_schema schema.graphql --show createOrder
```

The output gives the field signature and its input types. Then post a trial query with
`http_graphql`; a schema error comes back in `errors` as a normal value, not as a crash.

## 4. Known problems

- `http_graphql` does not treat GraphQL `errors` as exceptions. Read the returned dict and
  decide whether the error means a bad field or a real server fault. The CLI signals them by
  exit code 4, so a script that ignores the code reads an empty `data` as success.
- The document parser is syntactic. It does not check variable declarations or duplicate
  aliases; use `http_graphql_drift` for semantic checks against a schema.
- The SDL reader is one regex over blocks. Descriptions and comments are dropped, an
  `extend type` merges into the type of the same name, and an argument whose default is an
  object literal is skipped rather than split into two arguments.
- **A default value is not part of a field's type.** Arg defaults and input-field defaults are
  stripped at parse (`limit: Int = 2` becomes `type: Int`), so `--show` names the nested type and
  expands it as usual.
- A schema file can lag behind the server. A `Cannot query field` answer means the file is
  stale or the server is older.
- JS extraction is regex-based. A backtick that sits inside a quoted string pairs with the
  wrong one and shifts what counts as a template string; interpolations themselves keep their
  line breaks when masked, so they do not move the numbering.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b1472e2c
http_graphql  7478b940
http_graphql_document 34f21c83
http_graphql_schema 2cb4c125
http_graphql_script de5f20a2
-->
