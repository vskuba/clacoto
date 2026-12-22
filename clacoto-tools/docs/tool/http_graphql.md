# HTTP GraphQL — post a query, parse a document, read an SDL schema, extract operations from JS

> Send a GraphQL query without shell quoting, inspect a schema file offline, and pull operation texts out of JavaScript.

Search: post graphql query without escaping, parse graphql document offline, read graphql sdl schema, extract graphql operations from javascript, graphql introspection disabled

## 1. What it is for

Four modules share the GraphQL text work. `http_graphql` posts a query and returns the parsed
answer, including `errors` as data. `http_graphql_document` parses a document into operations,
fragments, variables, and literals without `graphql-core`. `http_graphql_schema` reads an SDL
file and finds a mutation or type. `http_graphql_script` pulls operation texts from a JS file,
leaving interpolation chunks as placeholders.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql https://api.example/graphql '{ viewer { login } }' -H "Authorization: Bearer $TOKEN"
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_document schema.graphql
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_schema schema.graphql --find account
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_schema schema.graphql --show updateAccount --depth 2
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_script src/client.js
```

`http_graphql` accepts `--vars '{"id": 42}'`. The schema tool takes `--depth` for input types.
The script tool prints operations with their file and line.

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
  decide whether the error means a bad field or a real server fault.
- The document parser is syntactic. It does not check variable declarations or duplicate
  aliases; use `http_graphql_drift` for semantic checks against a schema.
- A schema file can lag behind the server. A `Cannot query field` answer means the file is
  stale or the server is older.
- JS extraction is regex-based. A backtick inside quotes or a multiline interpolation can
  shift line numbers, though the query text is still extracted.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          66064d1c
http_graphql  7478b940  unverified
http_graphql_document 34f21c83  unverified
http_graphql_schema 2cb4c125  unverified
http_graphql_script de5f20a2  unverified
-->
