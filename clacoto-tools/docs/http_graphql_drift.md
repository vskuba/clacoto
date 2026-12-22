# http_graphql_drift — drift of GraphQL operations from JS against the schema, offline

> The e2e repository's queries live in JS template strings, the schema lives on the server.
> The server renames `apm` → `paymentProviders`, changes `DepositAmountRuleInput`
> to `PaymentProviderAmountRuleInput` — and a run crashes a week later on the first
> `Cannot query field`. The tool matches the query text against an SDL file (or a
> pre-downloaded introspection JSON) before any run and emits `file:line`,
> the path from the operation to the field and the nearest name from the schema. It does not touch the network.

## 1. Calls

| Call | For what |
|-------|----------|
| `http_graphql_drift_schema_load(path)` | a schema from a file (SDL `.graphql` or introspection JSON) → (`types`, `roots`) |
| `http_graphql_drift_collect(paths)` | from files and directories collect (`operations`, `fragments`); JS through `http_graphql_script`, `.graphql` — as a document |
| `http_graphql_drift_check(operations, fragments, types, roots=None)` | matching → a list of `GraphQLDriftProblem` |
| `http_graphql_drift_check_js(js_text, types, roots=None, file='')` | one whole JS text; without templates it is tried as a bare GraphQL document |
| `http_graphql_schema_from_introspection(json)` | a helper in `http_graphql_schema`: introspection JSON → SDL text, so that afterward one lives on SDL |

```python
types, roots = http_graphql_drift_schema_load('schema.graphql')
operations, fragments = http_graphql_drift_collect(['test_data/graphql'])
for problem in http_graphql_drift_check(operations, fragments, types, roots):
    print(problem.file, problem.line, problem.kind, problem.path, problem.suggestion)
```

CLI — `python3 -m clacoto_tools.http_.http_graphql_drift SOURCES… --schema FILE [--json] [--limit N]`;
a human-readable digest or a JSON list, exit code 1 — there are problems.
Directories are walked recursively, `node_modules`, `.git`, `dist`, `build`, `vendor`
and `*.min.js` are skipped.

## 2. What counts as a problem

| `kind` | about what |
|--------|---------|
| `field` | the field is not in the type (or a field is selected from a scalar/union) |
| `argument` | the field has no such argument |
| `type` | a type (of a variable, a return, an inline condition) is unknown to the schema |
| `input field` | in an `input:` literal the field is not in the input type |
| `variable type` | a variable's type does not pass into an argument (`Int!` against `String!`, null against `!`) |
| `variable` | a `$`-variable is used but not declared in the operation |
| `fragment` | a `...spread` onto a fragment that is declared nowhere |
| `parse` | the query text did not parse — the report does not go silent but names the place |

`GraphQLDriftProblem`: `kind, file, line, operation, path, message, suggestion` —
`path` leads from the operation's name through fields to the place (`createX.createX.apm`),
`suggestion` — the nearest name from the schema (`difflib`, case-insensitive; a pure
shortening of a name is trimmed, on a rename that is usually another type).
Fragments are checked by declaration once, spreads — only for presence,
therefore fragment cycles do not make the report endless.

## 3. Interpolations

`${…}` in template strings is replaced with the token `_interp_N_` and in all checks
is considered opaque: a field, name, type or value from an interpolation is not checked
and not scolded. Everything around it is checked.

## 4. Limitations

- Variables declared by separate JS objects (`graphqlVariables.js`) are not
  visible: only the types from the operation's own signature are matched.
- The membership of enum values and the mandatory-ness of input-literal fields are not
  checked — only field names and variable-type compatibility.
- A multiline `${ … }` inside a query can shift the line numbering inside
  that query (the operation count and the file do not lie).
- `apm` → `payment_providers` will give no hint: the names are far apart,
  `difflib` is more honest than an invented hint — the `suggestion` field is simply empty.
- Custom root names are taken from the SDL `schema {…}` block or from
  `queryType`/`mutationType` of introspection; without them — Query/Mutation/Subscription.

## 5. Tests

`clacoto_tools/http_/http_graphql_document_test.py` — text parsing; `http_graphql_script_test.py` —
dredging from JS; `clacoto_tools/http_/http_graphql_drift_test.py` — matching, regressions on
real "before" queries from the e2e repository's history (the rename of the `apm` field
and of the `DepositAmountRuleInput` input type); `http_graphql_schema_test.py` — the introspection
converter. Launch: `PYTHONPATH=<repository> pytest clacoto_tools/http_/ -q`.