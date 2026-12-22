# http_graphql_drift — drift of GraphQL operations from JS against the schema, offline

> Match operations embedded in JS template strings against an SDL file or introspection JSON before any run, and report `file:line` with the path and nearest schema name.

Search: graphql operation drift offline, js template graphql against schema, cannot query field before run, graphql schema introspection to sdl, drift problem file line suggestion

## 1. What it is for

The e2e repository's queries live in JS template strings, and the schema lives on the server. The
server renames a field or changes an input type, and a run crashes a week later on the first
`Cannot query field`. This tool matches query text against a schema file before any run and
reports the file, line, path from the operation to the field, and the nearest name from the
schema. It does not touch the network. The general GraphQL client is `http_graphql`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_drift test_data/graphql --schema schema.graphql
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_graphql_drift src --schema introspection.json --json --limit 50
```

Sources are JS files (`.js`, `.mjs`, `.cjs`, `.jsx`, `.ts`, `.tsx`), `.graphql`/`.gql` files, or
directories; `--schema` is required and names either an SDL file or an introspection dump (a JSON
starting with `{` that mentions `__schema`, `__type` or `data`). Directories are walked recursively;
`node_modules`, `.git`, `dist`, `build`, `vendor`, and `*.min.js` are skipped. Exit code 1 means
there are problems. `--json` prints a list; `--limit` (10 by default) caps the human-readable
lines, which start with `operations checked: N, problems: M in K files`.

## 3. Calls

| Call | For what |
|------|----------|
| `http_graphql_drift_schema_load(path)` | a schema from SDL `.graphql` or introspection JSON to `(types, roots)` |
| `http_graphql_drift_collect(paths)` | collect `(operations, fragments)` from files and directories; JS through `http_graphql_script`, `.graphql` as a document |
| `http_graphql_drift_check(operations, fragments, types, roots=None)` | matching to a list of `GraphQLDriftProblem` |
| `http_graphql_drift_check_js(js_text, types, roots=None, file='')` | one JS text; without templates it is tried as a bare GraphQL document |
| `http_graphql_schema_from_introspection(json)` | introspection JSON to SDL text in `http_graphql_schema` |

```python
from clacoto_tools.http_.http_graphql_drift import (
    http_graphql_drift_check, http_graphql_drift_collect, http_graphql_drift_schema_load,
)

types, roots = http_graphql_drift_schema_load('schema.graphql')
operations, fragments = http_graphql_drift_collect(['test_data/graphql'])
for problem in http_graphql_drift_check(operations, fragments, types, roots):
    print(problem.file, problem.line, problem.kind, problem.path, problem.suggestion)
```

## 4. What counts as a problem

| `kind` | About what |
|--------|------------|
| `field` | the field is not in the type, or a field is selected from a scalar, enum or union |
| `argument` | the field has no such argument |
| `type` | a type of a variable, return, or inline condition is unknown to the schema |
| `input field` | a field in an `input:` literal is not in the input type |
| `variable type` | a variable's type does not pass into an argument (`Int!` against `String!`, null against `!`) |
| `variable` | a `$`-variable is used but not declared in the operation |
| `fragment` | a `...spread` onto a fragment declared nowhere |
| `parse` | the query text did not parse; the report names the place |

`GraphQLDriftProblem` has `kind`, `file`, `line`, `operation`, `path`, `message`, and `suggestion`.
`path` leads from the operation's name through fields to the place. `suggestion` is the nearest
name from the schema (difflib, case-insensitive); a pure shortening of a name is trimmed, because
on a rename that is usually another type. Fragments are checked by declaration once, and
spreads only for presence, so fragment cycles do not make the report endless. `__typename` is
never scolded. A `parse` problem ends that operation there: nothing inside a query that did not
parse is matched, which is why a `$variable` written outside an argument value arrives as
`parse`, not as `variable`.

## 5. Interpolations

`${...}` in template strings is replaced with `_interp_N_` and treated as opaque in all checks.
A field, name, type, or value from an interpolation is not checked and not scolded. Everything
around it is checked.

## 6. Limitations

- Variables declared in separate JS objects (`graphqlVariables.js`) are not visible; only types
  from the operation's own signature are matched.
- Membership of enum values and mandatory-ness of input-literal fields are not checked, only
  field names and variable-type compatibility.
- A multiline `${ ... }` keeps its line breaks when masked, so it does not move the numbering; a
  backtick sitting inside a quoted string is what pairs wrong and shifts lines.
- An unparseable `.graphql` file is dropped in silence: the scan names neither the file nor a
  problem for it. A query in JS that does not parse does get a `parse` line.
- A distant rename such as `apm` to `payment_providers` gives no hint; `suggestion` is empty
  rather than an invented hint.
- Custom root names come from the SDL `schema {...}` block or introspection `queryType` /
  `mutationType`; without them, Query, Mutation, and Subscription are assumed.

## 7. Tests

`http_graphql_document_test.py` covers text parsing; `http_graphql_script_test.py` covers
dredging from JS; `http_graphql_drift_test.py` covers matching and regressions on real before
queries; `http_graphql_schema_test.py` covers the introspection converter. Run them from the
repository root:

```bash
PYTHONPATH=clacoto-tools python -m pytest clacoto-tools/clacoto_tools/http_/ -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ad5b5268
http_graphql_drift 29d64eb7
-->
